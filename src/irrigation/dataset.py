"""Analysis dataset: leakage-safe features (stored snapshot before the cutoff) joined with the later archived value (target).

Only data written by this project's own collector is used. The target y is the later-version ET0 of the target day
(archive, best_match); y_era5 is the ERA5 (0.25°) value used by robustness check RC2.
"""
from __future__ import annotations

import math

import pandas as pd
import psycopg

from .rules import RuleParams, root_zone_theta
from .study import StudyConfig

FEATURE_COLS = ["temp_mean_c", "temp_max_c", "temp_min_c", "rh_mean_pct", "wind_mean_ms", "precip_mm",
                "shortwave_sum_whm2", "theta_rz"]
REQUIRED = [*FEATURE_COLS, "et0_forecast_mm_day", "et0_prev_day_mm", "y"]

_SQL = """
SELECT s.name AS site, f.target_date AS date, f.horizon_code AS horizon, f.run_id, f.age_hours, f.usable,
       f.temp_mean_c, f.temp_max_c, f.temp_min_c, f.rh_mean_pct, f.wind_mean_ms, f.precip_mm, f.shortwave_sum_whm2,
       f.et0_forecast_mm_day, f.et0_prev_day_mm, f.sm_0_7_cutoff, f.sm_7_28_cutoff, f.sm_28_100_cutoff,
       f.n_valid_et0, f.n_valid_precip, f.n_valid_soil,
       l.et0_mm_day AS y, l.n_valid_hours_et0 AS y_n_valid, l.precip_mm AS later_precip_mm,
       l.sm_0_7_cutoff AS later_sm_0_7, l.sm_7_28_cutoff AS later_sm_7_28, l.sm_28_100_cutoff AS later_sm_28_100,
       e.et0_mm_day AS y_era5
FROM daily_features f
JOIN sites s USING (site_id)
LEFT JOIN later_estimates l ON l.site_id=f.site_id AND l.target_date=f.target_date AND l.source_model='best_match'
LEFT JOIN later_estimates e ON e.site_id=f.site_id AND e.target_date=f.target_date AND e.source_model='era5'
WHERE f.horizon_code = %s
ORDER BY s.name, f.target_date
"""


def load_dataset(conn: psycopg.Connection, study: StudyConfig, horizon: str = "H1", zr_m: float = 0.5,
                 include_test: bool = False) -> pd.DataFrame:
    """Rows inside the study window with a split label. The test partition is excluded unless include_test is True,
    so exploratory work physically cannot touch it."""
    df = pd.DataFrame(conn.execute(_SQL, (horizon,)).fetchall())
    if df.empty:
        return pd.DataFrame(columns=["site", "date", "split", "model_ready", *FEATURE_COLS, "y"])
    df["date"] = pd.to_datetime(df["date"]).dt.date
    for c in df.columns:
        if c not in ("site", "date", "horizon", "usable"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
    sm = df[["sm_0_7_cutoff", "sm_7_28_cutoff", "sm_28_100_cutoff"]]
    df["theta_rz"] = [root_zone_theta(tuple(r), zr_m) if not any(pd.isna(r)) else float("nan") for r in sm.to_numpy()]
    df["split"] = [study.split_of(d) for d in df["date"]]
    df["model_ready"] = (df["usable"].astype(bool) & (df["y_n_valid"].fillna(0) >= 22) & df[REQUIRED].notna().all(axis=1)
                         & df["split"].isin(["train", "validation", "test"]))
    if not include_test:
        df = df[df["split"] != "test"]
    return df.reset_index(drop=True)


def required_counts(study: StudyConfig, partitions: tuple[str, ...]) -> tuple[int, int, int]:
    """Approved coverage target translated to the partitions being analysed (ADR-009).

    The approved target (>= 24 of 27 dates per site, >= 96 of 108 site-days) is a *coverage* requirement over the
    whole window. Development mode may only look at train + validation (19 planned dates, never the test dates),
    so the same coverage share is applied to the planned dates of those partitions:
    required = ceil(target / planned_dates_in_window x planned_dates_in_partitions).
    Returns (planned dates in the partitions, required dates per site, required site-days in total)."""
    n_window = len(study.target_dates)
    planned = sum(1 for d in study.target_dates if study.split_of(d) in partitions)
    per_site = math.ceil(study.min_dates_per_site * planned / n_window - 1e-9)
    total = math.ceil(study.min_usable_site_days * planned / n_window - 1e-9)
    return planned, per_site, total


def sufficiency(df: pd.DataFrame, study: StudyConfig, partitions: tuple[str, ...] = ("train", "validation")) -> dict:
    """Is there enough of the planned data to analyse the given partitions?

    Thresholds are the approved coverage target scaled to the planned dates of `partitions` (see `required_counts`).
    Only model-ready rows of those partitions count."""
    planned, need_site, need_total = required_counts(study, partitions)
    ready = df[df["model_ready"] & df["split"].isin(partitions)] if len(df) else df
    per_site = ready.groupby("site")["date"].nunique().to_dict() if len(ready) else {}
    ok_total = len(ready) >= need_total
    ok_sites = bool(per_site) and all(v >= need_site for v in per_site.values())
    return {"partitions": list(partitions), "planned_dates": planned,
            "usable_site_days": int(len(ready)), "required_total": need_total,
            "per_site_dates": {k: int(v) for k, v in per_site.items()}, "required_per_site": need_site,
            "approved_target": {"dates_per_site": study.min_dates_per_site, "site_days": study.min_usable_site_days,
                                "window_dates": len(study.target_dates)},
            "sufficient": bool(ok_total and ok_sites)}
