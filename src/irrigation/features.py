"""Leakage-safe daily features: one row per (site, target day D, horizon) built from ONE stored forecast snapshot.

H1: cutoff 18:00 Asia/Tashkent (13:00 UTC) on D-1.   H2 (robustness): cutoff 18:00 on D-2.
The snapshot used is the latest stored forecast run received at or before the cutoff. Rows are only built after
the cutoff has passed, and the database refuses a row whose snapshot arrived after its cutoff.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Sequence

import psycopg

from .aggregate import MIN_VALID_HOURS, aggregate_day, soil_at
from .config import Settings
from .later import cutoff_hour_utc
from .study import StudyConfig
from .timeutil import local_date, local_day_bounds_utc, utc_now
from .validation import HOURLY_VARIABLES

LEAD_DAYS = {"H1": 1, "H2": 2}
HORIZONS = tuple(LEAD_DAYS)


def cutoff_utc(target_date: date, horizon: str) -> datetime:
    return cutoff_hour_utc(target_date, LEAD_DAYS[horizon])


def select_snapshot(conn: psycopg.Connection, site_id: int, cutoff: datetime, model: str) -> dict | None:
    """Latest stored forecast snapshot received at or before the cutoff (never a later one)."""
    return conn.execute(
        "SELECT run_id, received_at_utc FROM collection_runs WHERE site_id=%s AND endpoint='forecast' AND model=%s "
        "AND status IN ('ok','partial') AND received_at_utc <= %s ORDER BY received_at_utc DESC, run_id DESC LIMIT 1",
        (site_id, model, cutoff)).fetchone()


def snapshot_hours(conn: psycopg.Connection, run_id: int, start: datetime, end: datetime) -> dict[datetime, dict]:
    cols = ", ".join(HOURLY_VARIABLES)
    rows = conn.execute(
        f"SELECT valid_time_utc, {cols} FROM hourly_forecasts WHERE run_id=%s AND valid_time_utc >= %s AND valid_time_utc < %s",
        (run_id, start, end)).fetchall()
    return {r["valid_time_utc"]: r for r in rows}


def compute_feature_row(hours: dict, snap: dict, target_date: date, horizon: str, cutoff: datetime | None = None) -> dict:
    """Turn the hourly values of ONE snapshot into the daily feature row for target day D (pure function, no DB).

    `hours` maps UTC valid time -> hourly values from the chosen snapshot; `snap` holds its run_id and receipt time.
    """
    cutoff = cutoff or cutoff_utc(target_date, horizon)
    day = aggregate_day(hours, target_date)                         # forecast for D, as known at the cutoff
    prev = aggregate_day(hours, target_date - timedelta(days=1))    # D-1 from the same snapshot (persistence baseline)
    sm = soil_at(hours, cutoff)                                     # soil moisture at the cutoff hour (3 layers)
    # count valid hourly soil values per layer for day D; the weakest layer decides (rule R0 needs >= 22 of 24)
    soil_counts = []
    for var in ("soil_moisture_0_to_7cm", "soil_moisture_7_to_28cm", "soil_moisture_28_to_100cm"):
        start, _ = local_day_bounds_utc(target_date)
        soil_counts.append(sum(1 for i in range(24) if (hours.get(start + timedelta(hours=i)) or {}).get(var) is not None))
    n_soil = min(soil_counts)
    # snapshot age at the cutoff in hours; more than 6 h means the data are STALE (rule R0, ADR-011)
    age = (cutoff - snap["received_at_utc"]).total_seconds() / 3600.0
    nv = day.n_valid
    # "usable" = fresh snapshot + enough valid hours + soil moisture present; this flag drives the O1 data target (S2)
    usable = (age <= 6.0 and nv["et0_fao_evapotranspiration"] >= MIN_VALID_HOURS and nv["precipitation"] >= MIN_VALID_HOURS
              and n_soil >= MIN_VALID_HOURS and all(v is not None for v in sm))
    return dict(
        cutoff_utc=cutoff, received_at_utc=snap["received_at_utc"], age_hours=max(age, 0.0), run_id=snap["run_id"],
        n_valid_et0=nv["et0_fao_evapotranspiration"], n_valid_precip=nv["precipitation"], n_valid_soil=n_soil,
        n_valid_temp=nv["temperature_2m"], n_valid_rh=nv["relative_humidity_2m"], n_valid_wind=nv["wind_speed_10m"],
        n_valid_sw=nv["shortwave_radiation"],
        temp_mean_c=day.temp_mean, temp_max_c=day.temp_max, temp_min_c=day.temp_min, rh_mean_pct=day.rh_mean,
        wind_mean_ms=day.wind_mean, precip_mm=day.precip_sum, shortwave_sum_whm2=day.shortwave_sum,
        et0_forecast_mm_day=day.et0_sum, et0_prev_day_mm=prev.et0_sum,
        sm_0_7_cutoff=sm[0], sm_7_28_cutoff=sm[1], sm_28_100_cutoff=sm[2], usable=usable)


_COLUMNS = ("run_id", "cutoff_utc", "received_at_utc", "age_hours", "n_valid_et0", "n_valid_precip", "n_valid_soil",
            "n_valid_temp", "n_valid_rh", "n_valid_wind", "n_valid_sw", "temp_mean_c", "temp_max_c", "temp_min_c",
            "rh_mean_pct", "wind_mean_ms", "precip_mm", "shortwave_sum_whm2", "et0_forecast_mm_day", "et0_prev_day_mm",
            "sm_0_7_cutoff", "sm_7_28_cutoff", "sm_28_100_cutoff", "usable")


def build_feature(conn: psycopg.Connection, site: dict, target_date: date, horizon: str, model: str) -> str:
    """Build one row. Returns 'inserted' | 'exists' | 'no_snapshot'."""
    # rows are never rebuilt: the first row written after the cutoff is the one that was "known at decision time"
    if conn.execute("SELECT 1 FROM daily_features WHERE site_id=%s AND target_date=%s AND horizon_code=%s",
                    (site["site_id"], target_date, horizon)).fetchone():
        return "exists"
    cutoff = cutoff_utc(target_date, horizon)
    snap = select_snapshot(conn, site["site_id"], cutoff, model)
    if snap is None:
        return "no_snapshot"
    day_start, day_end = local_day_bounds_utc(target_date)
    prev_start = day_start - timedelta(days=1)
    # read the snapshot from D-1 (or the cutoff, if earlier) to the end of D: enough for D, D-1 and soil at the cutoff
    hours = snapshot_hours(conn, snap["run_id"], min(cutoff, prev_start), day_end)
    row = compute_feature_row(hours, snap, target_date, horizon)
    # the table's CHECK (received_at_utc <= cutoff_utc) is a second, database-level guard against leakage
    conn.execute(
        f"INSERT INTO daily_features (site_id, target_date, horizon_code, {', '.join(_COLUMNS)}) "
        f"VALUES (%s, %s, %s, {', '.join(['%s'] * len(_COLUMNS))}) ON CONFLICT DO NOTHING",
        (site["site_id"], target_date, horizon) + tuple(row[c] for c in _COLUMNS))
    return "inserted"


def build_features(conn: psycopg.Connection, settings: Settings, study: StudyConfig, now: datetime | None = None,
                   horizons: Sequence[str] = HORIZONS, site_names: Sequence[str] | None = None) -> dict[str, int]:
    """Build every due feature row. A row is built only when its cutoff has already passed (no early peeking)."""
    now = now or utc_now()
    last = max(study.end, local_date(now) + timedelta(days=2))
    sites = conn.execute("SELECT * FROM sites ORDER BY site_id").fetchall()
    if site_names:
        sites = [s for s in sites if s["name"].lower() in {n.lower() for n in site_names}]
    counts = {"inserted": 0, "exists": 0, "no_snapshot": 0, "not_due": 0}
    d = study.start
    while d <= last:
        for horizon in horizons:
            if cutoff_utc(d, horizon) > now:
                counts["not_due"] += len(sites)
                continue
            for site in sites:
                counts[build_feature(conn, site, d, horizon, settings.model_label)] += 1
        d += timedelta(days=1)
    return counts
