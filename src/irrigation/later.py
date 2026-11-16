"""Later-version estimates: turn archive hourly rows into one immutable row per (site, local day, source)."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Mapping, Sequence

import psycopg

from .aggregate import MIN_VALID_HOURS, aggregate_day, soil_at
from .timeutil import local_day_bounds_utc


def cutoff_hour_utc(target_date: date, lead_days: int = 1) -> datetime:
    """18:00 Asia/Tashkent on D-lead == 13:00 UTC (UTC+5, no DST)."""
    start, _ = local_day_bounds_utc(target_date - timedelta(days=lead_days))
    return start + timedelta(hours=18)   # local midnight + 18 h (local day starts 19:00 UTC the evening before)


def update_later_estimates(
    conn: psycopg.Connection,
    site_id: int,
    run_id: int,
    model: str,
    rows: Sequence[Mapping[str, Any]],
    received_at: datetime,
    candidate_dates: Sequence[date],
) -> tuple[list[date], list[date]]:
    """Insert a later_estimates row for each candidate day that is complete. Returns (accepted, pending)."""
    hours = {r["valid_time_utc"]: r for r in rows}
    accepted: list[date] = []
    pending: list[date] = []
    for d in candidate_dates:
        exists = conn.execute(
            "SELECT 1 FROM later_estimates WHERE site_id=%s AND target_date=%s AND source_model=%s",
            (site_id, d, model),
        ).fetchone()
        if exists:
            continue
        agg = aggregate_day(hours, d)
        if not agg.complete(("et0_fao_evapotranspiration",), MIN_VALID_HOURS):
            pending.append(d)
            continue
        sm = soil_at(hours, cutoff_hour_utc(d))
        conn.execute(
            "INSERT INTO later_estimates (site_id, target_date, source_model, run_id, retrieved_at_utc, et0_mm_day,"
            " temp_mean_c, temp_max_c, temp_min_c, rh_mean_pct, wind_mean_ms, precip_mm, shortwave_sum_whm2,"
            " sm_0_7_cutoff, sm_7_28_cutoff, sm_28_100_cutoff, n_valid_hours_et0)"
            " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (site_id, d, model, run_id, received_at, agg.et0_sum, agg.temp_mean, agg.temp_max, agg.temp_min,
             agg.rh_mean, agg.wind_mean, agg.precip_sum, agg.shortwave_sum, sm[0], sm[1], sm[2],
             agg.n_valid["et0_fao_evapotranspiration"]),
        )
        accepted.append(d)
    return accepted, pending
