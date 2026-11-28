"""Robustness checks RC1-RC3, rule-parameter sensitivity and the high-temperature subgroup error analysis."""
from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd

from . import models as M
from .rules import RuleInputs, RuleParams, decide, class_without_rain  # noqa: F401  (class_without_rain re-exported for tests)
from .stats import percentile_ci


def _cv_table(df: pd.DataFrame, sites, y_col: str = "y", names=M.PREDICTORS, rf_params=None) -> dict:
    d = df.assign(y=df[y_col]).dropna(subset=["y"])
    folds = M.forward_chaining_folds(d["date"].tolist(), min_train=min(8, max(3, d["date"].nunique() // 2)))
    out = {}
    for n in names:
        oof = M.cross_validate(d, n, sites, folds, rf_params if n == "random_forest" else None)
        out[n] = M.metrics(oof["y"], oof["yhat"]) if len(oof) else {"mae": float("nan"), "n": 0}
    return out


def rc1_horizon(df_h2: pd.DataFrame, sites, rf_params=None) -> dict:
    """RC1: the same comparison with a two-day-ahead snapshot (cutoff on D-2)."""
    ready = df_h2[df_h2["model_ready"]]
    return {"n": int(len(ready)), "cv_metrics": _cv_table(ready, sites, rf_params=rf_params) if len(ready) else {}}


def rc2_era5(df: pd.DataFrame, sites, rf_params=None) -> dict:
    """RC2: evaluate against the ERA5 (0.25°) ET0 as an alternative reference."""
    ready = df[df["model_ready"] & df["y_era5"].notna()]
    return {"n": int(len(ready)), "cv_metrics": _cv_table(ready, sites, "y_era5", rf_params=rf_params) if len(ready) else {}}


def rc3_missing_data(df: pd.DataFrame, sites, levels=(0.05, 0.10, 0.20), reps: int = 200, seed: int = M.SEED) -> dict:
    """RC3: randomly mask 5/10/20 % of weather feature values, median-impute (train medians), winsorise at 1/99 %,
    and re-score Linear Regression (closed-form least squares, so 200 repetitions stay fast). Reports the mean CV MAE
    with a 95 % interval over repetitions."""
    ready = df[df["model_ready"]].reset_index(drop=True)
    if ready.empty:
        return {}
    dates = ready["date"].to_numpy()
    folds = M.forward_chaining_folds(ready["date"].tolist(), min_train=min(8, max(3, ready["date"].nunique() // 2)))
    X0 = ready[M.FEATURES].to_numpy(float)
    dummies = np.column_stack([(ready["site"] == s).to_numpy(float) for s in list(sites)[1:]]) if len(sites) > 1 else np.empty((len(ready), 0))
    y = ready["y"].to_numpy(float)
    fold_idx = [(np.flatnonzero(np.isin(dates, tr)), np.flatnonzero(np.isin(dates, te))) for tr, te in folds]
    fold_idx = [(a, b) for a, b in fold_idx if len(a) and len(b)]

    def cv_mae(X: np.ndarray) -> float:
        errs = []
        for tr, te in fold_idx:
            Xtr, Xte = X[tr].copy(), X[te].copy()
            med = np.nanmedian(Xtr, axis=0)
            lo, hi = np.nanpercentile(Xtr, [1, 99], axis=0)
            for A in (Xtr, Xte):
                bad = np.isnan(A)
                A[bad] = np.take(med, np.nonzero(bad)[1])
            Xtr, Xte = np.clip(Xtr, lo, hi), np.clip(Xte, lo, hi)
            A = np.hstack([np.ones((len(tr), 1)), Xtr, dummies[tr]])
            beta, *_ = np.linalg.lstsq(A, y[tr], rcond=None)
            pred = np.hstack([np.ones((len(te), 1)), Xte, dummies[te]]) @ beta
            errs.append(np.abs(pred - y[te]))
        return float(np.concatenate(errs).mean()) if errs else float("nan")

    rng = np.random.default_rng(seed)
    out = {"baseline_no_masking_mae": cv_mae(X0)}
    for lvl in levels:
        maes = []
        for _ in range(reps):
            X = X0.copy()
            X[rng.random(X.shape) < lvl] = np.nan
            maes.append(cv_mae(X))
        maes = np.array([m for m in maes if not np.isnan(m)])
        lo, hi = percentile_ci(maes) if len(maes) else (float("nan"),) * 2
        out[f"mask_{int(lvl * 100)}pct"] = {"mean_mae": float(maes.mean()) if len(maes) else float("nan"), "ci95": [lo, hi], "reps": int(len(maes))}
    return out


def later_inputs(row: pd.Series) -> RuleInputs:
    sm = (row["later_sm_0_7"], row["later_sm_7_28"], row["later_sm_28_100"])
    ok = not any(pd.isna(v) for v in sm)
    return RuleInputs(None if pd.isna(row["y"]) else float(row["y"]),
                      None if pd.isna(row["later_precip_mm"]) else float(row["later_precip_mm"]),
                      tuple(None if pd.isna(v) else float(v) for v in sm), int(row["y_n_valid"]) if not pd.isna(row["y_n_valid"]) else 0,
                      24 if not pd.isna(row["later_precip_mm"]) else 0, 24 if ok else 0, 0.0)


def forecast_inputs(row: pd.Series) -> RuleInputs:
    return RuleInputs(float(row["et0_forecast_mm_day"]), float(row["precip_mm"]),
                      (float(row["sm_0_7_cutoff"]), float(row["sm_7_28_cutoff"]), float(row["sm_28_100_cutoff"])),
                      int(row["n_valid_et0"]), int(row["n_valid_precip"]), int(row["n_valid_soil"]), float(row["age_hours"]))


def rule_outcomes(df: pd.DataFrame, params: RuleParams) -> pd.DataFrame:
    """Recommendation on forecast-basis and later-version-basis inputs for every model-ready row."""
    rows = []
    for _, r in df[df["model_ready"]].iterrows():
        f, l = decide(forecast_inputs(r), params), decide(later_inputs(r), params)
        rows.append({"site": r["site"], "date": r["date"], "forecast": f.recommendation, "later": l.recommendation,
                     "forecast_reason": f.reason_code, "later_reason": l.reason_code, "dr1_forecast": f.dr1_mm, "dr1_later": l.dr1_mm})
    return pd.DataFrame(rows)


def agreement(outcomes: pd.DataFrame) -> float:
    return float((outcomes["forecast"] == outcomes["later"]).mean()) if len(outcomes) else float("nan")


SENSITIVITY = {
    "kc": [0.30, 0.40, 0.50],
    "zr_m": [0.40, 0.50, 0.60],
    "p_depletion": [0.45, 0.55, 0.65],
    "soil": [("sandy loam", 0.20, 0.08), ("loam", 0.25, 0.12), ("clay loam", 0.30, 0.15)],
}


def rule_sensitivity(df: pd.DataFrame, base: RuleParams) -> list[dict]:
    """One-at-a-time variation of the assumed parameters; shows how decisions respond (assumptions are not tuned)."""
    out = []
    ref = rule_outcomes(df, base)
    for key, values in SENSITIVITY.items():
        for v in values:
            if key == "soil":
                label, fc, wp = v
                p = replace(base, theta_fc=fc, theta_wp=wp)
                setting = label
            else:
                p = replace(base, **{key: v})
                setting = v
            o = rule_outcomes(df, p)
            if o.empty:
                continue
            out.append({"parameter": key, "setting": setting,
                        "share_consider": float((o["later"] == "CONSIDER IRRIGATION").mean()),
                        "share_postpone": float((o["later"] == "POSTPONE IRRIGATION").mean()),
                        "share_review": float((o["later"] == "REVIEW FIELD CONDITIONS").mean()),
                        "agreement_forecast_vs_later": agreement(o),
                        "same_later_class_as_v1": float((o["later"].to_numpy() == ref["later"].to_numpy()).mean()) if len(ref) == len(o) else float("nan")})
    return out


def high_temperature_errors(oof: pd.DataFrame, quantile: float = 0.75) -> dict:
    """Error analysis on the hottest days (pooled upper quartile of daily mean temperature) vs the rest."""
    if oof.empty:
        return {}
    cut = oof["temp_mean_c"].quantile(quantile)
    out = {"threshold_temp_mean_c": float(cut)}
    for name, g in oof.groupby("predictor"):
        hi, lo = g[g["temp_mean_c"] >= cut], g[g["temp_mean_c"] < cut]
        out[name] = {"mae_hot": float((hi["yhat"] - hi["y"]).abs().mean()) if len(hi) else float("nan"), "n_hot": int(len(hi)),
                     "bias_hot": float((hi["yhat"] - hi["y"]).mean()) if len(hi) else float("nan"),
                     "mae_other": float((lo["yhat"] - lo["y"]).abs().mean()) if len(lo) else float("nan"), "n_other": int(len(lo))}
    return out
