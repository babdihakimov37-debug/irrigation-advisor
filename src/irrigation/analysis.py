"""Checkpoint 3 orchestrator: EDA, Q2 hypothesis, baseline + 2 models, robustness, decision output.

Gate: analysis refuses to run on less data than the approved plan (>= 96 usable site-days, >= 24 dates per site).
The test partition (dates in config/study.json) is never loaded unless final=True, and a final evaluation is logged and may be run once.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg
from psycopg.types.json import Jsonb

from . import models as M
from . import robustness as R
from . import stats as S
from .advise import load_params
from .config import Settings
from .dataset import load_dataset, sufficiency
from .study import StudyConfig


class InsufficientData(RuntimeError):
    pass


class FinalAlreadyRun(RuntimeError):
    pass


def _sites(df: pd.DataFrame) -> list[str]:
    return sorted(df["site"].unique())


def eda(ready: pd.DataFrame) -> dict:
    cols = ["y", "et0_forecast_mm_day", *M.FEATURES]
    desc = ready[cols].describe().round(4).to_dict()
    per_site = ready.groupby("site")["y"].agg(["count", "mean", "std", "min", "max"]).round(4).to_dict("index")
    corr = {c: S.spearman_with_ci(ready[c], ready["y"], ready["date"], resamples=1000) for c in
            ("temp_mean_c", "shortwave_sum_whm2", "rh_mean_pct", "wind_mean_ms", "theta_rz", "et0_forecast_mm_day")}
    ols = S.ols_hac(ready, "y", ["temp_mean_c", "shortwave_sum_whm2", "rh_mean_pct", "wind_mean_ms"])
    return {"describe": desc, "per_site": per_site, "spearman_with_target": corr, "ols_hac": ols}


def evaluate_models(train: pd.DataFrame, holdout: pd.DataFrame | None, sites, folds, rf_params: dict, seed: int) -> dict:
    out = {"cv": {}, "holdout": {}}
    oof_all = []
    for name in M.PREDICTORS:
        oof = M.cross_validate(train, name, sites, folds, rf_params if name == "random_forest" else None)
        if len(oof):
            out["cv"][name] = M.metrics_with_ci(oof["date"], oof["y"], oof["yhat"], seed=seed, resamples=1000)
            oof_all.append(oof.assign(predictor=name))
    oof_df = pd.concat(oof_all) if oof_all else pd.DataFrame()
    fitted = {n: M.fit_predictor(n, train, sites, rf_params if n == "random_forest" else None) for n in M.PREDICTORS}
    pred = {}
    if holdout is not None and len(holdout):
        for n, f in fitted.items():
            yhat = f.predict(holdout)
            pred[n] = yhat
            out["holdout"][n] = M.metrics_with_ci(holdout["date"], holdout["y"], yhat, seed=seed, resamples=1000)
    return {"results": out, "oof": oof_df, "fitted": fitted, "holdout_pred": pred}


def store_predictions(conn: psycopg.Connection, holdout: pd.DataFrame, pred: dict, fitted: dict, data_hash: str, horizon: str = "H1") -> int:
    site_ids = {r["name"]: r["site_id"] for r in conn.execute("SELECT site_id, name FROM sites").fetchall()}
    n = 0
    for name, yhat in pred.items():
        version = f"{name}-{data_hash[:12]}"
        for (_, r), v in zip(holdout.iterrows(), yhat):
            n += conn.execute(
                "INSERT INTO predictions (site_id, target_date, horizon_code, model_name, model_version, predicted_et0_mm_day,"
                " split_label, artefact_sha256) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                (site_ids[r["site"]], r["date"], horizon, name, version, float(v), r["split"], fitted[name].artefact_sha256)).rowcount
    return n


def run_analysis(conn: psycopg.Connection, settings: Settings, study: StudyConfig, out_dir: Path, final: bool = False,
                 force_final: bool = False, make_figures: bool = True, rc3_reps: int = 200) -> dict:
    """Run the whole analysis. Raises InsufficientData / FinalAlreadyRun instead of producing misleading output."""
    df = load_dataset(conn, study, "H1", include_test=final)
    # development: train + validation only (test dates are never loaded); final: all three partitions (ADR-009)
    suff = sufficiency(df, study, ("train", "validation", "test") if final else ("train", "validation"))
    if not suff["sufficient"]:
        raise InsufficientData(f"not enough usable data for the approved analysis plan: {json.dumps(suff)}")
    sites = _sites(df)
    ready = df[df["model_ready"]]
    dev = ready[ready["split"].isin(["train", "validation"])]
    train_part = ready[ready["split"] == "train"]
    valid_part = ready[ready["split"] == "validation"]
    test_part = ready[ready["split"] == "test"]
    data_hash = M.dataset_sha256(ready if final else dev)
    seed = study.bootstrap_seed
    folds = M.forward_chaining_folds(dev["date"].tolist(), min_train=min(8, max(3, dev["date"].nunique() // 2)))

    result: dict = {"generated_for": "UDE5014CM CP3", "study": {"start": str(study.start), "end": str(study.end)},
                    "sufficiency": suff, "data_sha256": data_hash, "code_version": settings.code_version,
                    "split_counts": ready.groupby("split").size().to_dict(), "mode": "final_test" if final else "development"}
    result["eda"] = eda(dev)
    result["q2_temperature_hypothesis"] = S.q2_temperature_hypothesis(
        dev.rename(columns={"temp_mean_c": "temp", "y": "et0"}), study.bootstrap_block_days, study.bootstrap_resamples, seed)
    best_rf, grid = M.tune_random_forest(dev, sites, folds)
    result["random_forest_tuning"] = {"chosen": best_rf, "grid": grid}

    holdout = test_part if final else valid_part
    if final:
        prior = conn.execute("SELECT count(*) AS n FROM evaluation_log WHERE kind='final_test'").fetchone()["n"]
        if prior and not force_final:
            raise FinalAlreadyRun("the test partition was already evaluated once; use --force-final to repeat (it is logged)")
        if holdout.empty:
            raise InsufficientData(f"the test partition ({study.test[0]}..{study.test[1]}) has no model-ready rows yet")
        train_fit = dev
    else:
        train_fit = train_part if len(train_part) else dev
    ev = evaluate_models(train_fit, holdout, sites, folds, best_rf, seed)
    result["models"] = ev["results"]
    result["holdout_name"] = "test" if final else "validation"
    result["holdout_n"] = int(len(holdout))
    result["high_temperature_errors"] = R.high_temperature_errors(
        ev["oof"].merge(dev[["site", "date"]].drop_duplicates(), on=["site", "date"]) if len(ev["oof"]) else ev["oof"])

    params = load_params(conn, "v1")
    outcomes = R.rule_outcomes(dev, params)
    result["decision_output"] = {
        "ruleset": "v1", "n": int(len(outcomes)), "agreement_forecast_vs_later": R.agreement(outcomes),
        "forecast_classes": outcomes["forecast"].value_counts().to_dict() if len(outcomes) else {},
        "later_classes": outcomes["later"].value_counts().to_dict() if len(outcomes) else {},
        "dr1_forecast_vs_later_mae_mm": float((outcomes["dr1_forecast"] - outcomes["dr1_later"]).abs().mean()) if len(outcomes) else None}
    agree_arr = {"a": (outcomes["forecast"] == outcomes["later"]).to_numpy(float)} if len(outcomes) else None
    if agree_arr is not None:
        boot = S.date_block_bootstrap(outcomes["date"].to_numpy(), agree_arr, lambda a: a["a"].mean(), 1000,
                                      study.bootstrap_block_days, seed)
        result["decision_output"]["agreement_ci95"] = list(S.percentile_ci(boot))

    result["robustness"] = {
        "RC1_horizon_H2": R.rc1_horizon(load_dataset(conn, study, "H2", include_test=False)
                                        .pipe(lambda d: d[d["split"].isin(["train", "validation"])]), sites, best_rf),
        "RC2_era5_target": R.rc2_era5(dev, sites, best_rf),
        "RC3_missing_data": R.rc3_missing_data(dev, sites, reps=rc3_reps, seed=seed),
        "rule_sensitivity": R.rule_sensitivity(dev, params)}

    if final:
        with conn.transaction():
            conn.execute("INSERT INTO evaluation_log (kind, data_sha256, n_test_rows, code_version, forced, results_json) "
                         "VALUES ('final_test', %s, %s, %s, %s, %s)",
                         (data_hash, int(len(test_part)), settings.code_version, bool(force_final), Jsonb(result["models"]["holdout"])))
    if len(holdout):
        result["predictions_stored"] = store_predictions(conn, holdout, ev["holdout_pred"], ev["fitted"], data_hash)

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "results.json").write_text(json.dumps(result, indent=2, default=_json_default), encoding="utf-8")
    (out_dir / "summary.md").write_text(summary_markdown(result), encoding="utf-8")
    if make_figures:
        from .figures import make_all
        result["figures"] = make_all(dev, ev["oof"], result, out_dir / "figures")
    return result


def _json_default(o):
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (date,)):
        return o.isoformat()
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)


def _f(x, nd=3):
    return "n/a" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x:.{nd}f}"


def summary_markdown(r: dict) -> str:
    q2 = r["q2_temperature_hypothesis"]
    lines = [f"# Checkpoint 3 results ({r['mode']})", "",
             f"Data: {r['sufficiency']['usable_site_days']} usable site-days; dataset SHA-256 `{r['data_sha256'][:16]}…`; code `{r['code_version'][:10]}`.", "",
             "## Q2 temperature hypothesis (moving-block bootstrap over dates)",
             f"T = {_f(q2['T_mm_per_day'])} mm/day ({_f(q2['effect_pct_of_low_day_mean'], 1)} % of low-temperature-day mean); "
             f"95 % CI [{_f(q2['primary']['ci95'][0])}, {_f(q2['primary']['ci95'][1])}]; one-sided p = {_f(q2['primary']['p_value'], 4)} "
             f"-> {q2['decision_alpha_0.05']}. Effective sample size ≈ {_f(q2['effective_sample_size_dates'], 1)} dates "
             f"(lag-1 autocorrelation {_f(q2['lag1_autocorr_daily_mean_et0'])}).", "",
             f"## Predictors ({r['holdout_name']} holdout, n={r['holdout_n']})", "| predictor | MAE | RMSE | R2 |", "|---|---|---|---|"]
    table = r["models"]["holdout"] or r["models"]["cv"]
    for n, m in table.items():
        lines.append(f"| {n} | {_f(m['mae'])} [{_f(m['mae_ci95'][0])}, {_f(m['mae_ci95'][1])}] | {_f(m['rmse'])} | {_f(m['r2'])} |")
    d = r["decision_output"]
    lines += ["", "## Decision output (rules v1)", f"Forecast-basis vs later-version-basis agreement: {_f(d['agreement_forecast_vs_later'])} "
              f"(n={d['n']}, CI {d.get('agreement_ci95')}).", "", "Assumptions (Kc, Zr, soil texture, p) are starting values, not calibrated; see the sensitivity table in results.json.", ""]
    return "\n".join(lines)
