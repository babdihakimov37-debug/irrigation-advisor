"""Predictors for day-ahead ET0 (proposal Section 7): persistence, Linear Regression, Random Forest and the provider's own
ET0 forecast. Validation: forward-chaining (rolling-origin) CV on training+validation dates with a 1-day embargo.
Metrics: MAE, RMSE, R2, relative MAE, each with a moving-block-bootstrap 95% interval over dates.
"""
from __future__ import annotations

import hashlib
import pickle
from dataclasses import dataclass
from typing import Callable, Sequence

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression

from .stats import date_block_bootstrap, percentile_ci

# Inputs of LR and RF. The provider's ET0 forecast is deliberately NOT a feature: it is a separate comparator.
FEATURES = ["temp_mean_c", "temp_max_c", "temp_min_c", "rh_mean_pct", "wind_mean_ms", "precip_mm",
            "shortwave_sum_whm2", "theta_rz"]
PREDICTORS = ("persistence", "linear_regression", "random_forest", "provider_forecast")
# Random Forest search space: 2 x 3 x 2 = 12 settings; shallow trees and larger leaves limit overfitting on few dates
RF_GRID = [{"n_estimators": n, "max_depth": d, "min_samples_leaf": leaf}
           for n in (100, 200) for d in (3, 6, None) for leaf in (1, 3)]
SEED = 20261116


def metrics(y: Sequence[float], yhat: Sequence[float]) -> dict:
    """MAE (typical error, mm/day), RMSE (punishes big misses), R2 (share of variance explained) and
    relative MAE (MAE / mean ET0, so errors can be compared with the size of the target)."""
    y, yhat = np.asarray(y, float), np.asarray(yhat, float)
    err = yhat - y
    mae = float(np.mean(np.abs(err)))
    sst = float(np.sum((y - y.mean()) ** 2))
    return {"mae": mae, "rmse": float(np.sqrt(np.mean(err ** 2))),
            "r2": float(1 - np.sum(err ** 2) / sst) if sst > 0 else float("nan"),
            "rel_mae": float(mae / y.mean()) if y.mean() else float("nan"), "n": int(len(y))}


def metrics_with_ci(dates, y, yhat, block_len: int = 3, resamples: int = 2000, seed: int = SEED) -> dict:
    base = metrics(y, yhat)
    arrays = {"y": np.asarray(y, float), "p": np.asarray(yhat, float)}
    out = dict(base)
    for name in ("mae", "rmse", "r2", "rel_mae"):
        boot = date_block_bootstrap(dates, arrays, lambda a, n=name: metrics(a["y"], a["p"])[n], resamples, block_len, seed)
        out[f"{name}_ci95"] = list(percentile_ci(boot))
    return out


def design(df: pd.DataFrame, sites: Sequence[str]) -> np.ndarray:
    """Feature matrix: weather/soil features + site indicators (first site is the reference level)."""
    X = df[FEATURES].to_numpy(float)
    dummies = np.column_stack([(df["site"] == s).to_numpy(float) for s in list(sites)[1:]]) if len(sites) > 1 else np.empty((len(df), 0))
    return np.hstack([X, dummies])


@dataclass
class Fitted:
    name: str
    predict: Callable[[pd.DataFrame], np.ndarray]
    artefact_sha256: str
    params: dict


def fit_predictor(name: str, train: pd.DataFrame, sites: Sequence[str], rf_params: dict | None = None, seed: int = SEED) -> Fitted:
    """Fit one of the four predictors on training rows only. The two reference predictors need no fitting:
    persistence = "tomorrow's ET0 equals today's"; provider_forecast = Open-Meteo's own ET0 forecast."""
    if name == "persistence":
        return Fitted(name, lambda d: d["et0_prev_day_mm"].to_numpy(float), hashlib.sha256(b"persistence").hexdigest(), {})
    if name == "provider_forecast":
        return Fitted(name, lambda d: d["et0_forecast_mm_day"].to_numpy(float), hashlib.sha256(b"provider").hexdigest(), {})
    X, y = design(train, sites), train["y"].to_numpy(float)
    if name == "linear_regression":
        model = LinearRegression().fit(X, y)
        params = {"coef": model.coef_.round(6).tolist(), "intercept": round(float(model.intercept_), 6)}
    elif name == "random_forest":
        params = dict(rf_params or RF_GRID[0])
        model = RandomForestRegressor(random_state=seed, n_jobs=1, **params).fit(X, y)
    else:
        raise ValueError(f"unknown predictor {name!r}")
    return Fitted(name, lambda d, m=model: m.predict(design(d, sites)), hashlib.sha256(pickle.dumps(model)).hexdigest(), params)


def forward_chaining_folds(dates: Sequence, min_train: int = 8, test_size: int = 2, embargo: int = 1) -> list[tuple[list, list]]:
    """Expanding-window folds over sorted unique dates: train | embargo | test. No test date precedes a train date."""
    # Example with 12 dates, min_train=8, test_size=2, embargo=1: train d1-d8 | skip d9 | test d10-d11.
    # The embargo day stops a model from benefiting from the strong similarity of neighbouring days.
    ds = sorted(set(dates))
    folds, t = [], min_train
    while t + embargo + test_size <= len(ds):
        folds.append((ds[:t], ds[t + embargo:t + embargo + test_size]))
        t += test_size
    return folds


def cross_validate(df: pd.DataFrame, name: str, sites: Sequence[str], folds, rf_params: dict | None = None) -> pd.DataFrame:
    """Out-of-fold predictions of one predictor over forward-chaining folds."""
    parts = []
    for train_dates, test_dates in folds:
        tr, te = df[df["date"].isin(train_dates)], df[df["date"].isin(test_dates)]
        if tr.empty or te.empty:
            continue
        fitted = fit_predictor(name, tr, sites, rf_params)
        parts.append(te.assign(yhat=fitted.predict(te)))
    return pd.concat(parts) if parts else df.iloc[0:0].assign(yhat=[])


def tune_random_forest(df: pd.DataFrame, sites: Sequence[str], folds) -> tuple[dict, list[dict]]:
    """Grid search scored by CV MAE (tuning uses only the forward-chaining folds of train+validation dates)."""
    rows = []
    for params in RF_GRID:
        oof = cross_validate(df, "random_forest", sites, folds, params)
        rows.append({**params, "cv_mae": metrics(oof["y"], oof["yhat"])["mae"] if len(oof) else float("nan"), "n": len(oof)})
    scored = [r for r in rows if not np.isnan(r["cv_mae"])]
    best = min(scored, key=lambda r: (r["cv_mae"], r["n_estimators"])) if scored else rows[0]
    return {k: best[k] for k in ("n_estimators", "max_depth", "min_samples_leaf")}, rows


def dataset_sha256(df: pd.DataFrame) -> str:
    cols = ["site", "date", "y", "et0_prev_day_mm", "et0_forecast_mm_day", *FEATURES]
    payload = df.sort_values(["site", "date"])[cols].round(9).to_csv(index=False).encode()
    return hashlib.sha256(payload).hexdigest()
