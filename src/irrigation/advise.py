"""Turn feature rows / later estimates into stored recommendations (forecast basis and later-version basis)."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Sequence

import psycopg
from psycopg.types.json import Jsonb

from .config import Settings
from .rules import Decision, RuleInputs, RuleParams, decide, inputs_dict
from .timeutil import utc_now


def load_params(conn: psycopg.Connection, version: str = "v1") -> RuleParams:
    row = conn.execute("SELECT * FROM ruleset_parameters WHERE ruleset_version=%s", (version,)).fetchone()
    if row is None:
        raise ValueError(f"unknown ruleset_version {version!r}")
    return RuleParams.from_row(row)


def inputs_from_feature(row: dict) -> RuleInputs:
    return RuleInputs(
        et0_mm_day=row["et0_forecast_mm_day"], precip_mm=row["precip_mm"],
        sm=(row["sm_0_7_cutoff"], row["sm_7_28_cutoff"], row["sm_28_100_cutoff"]),
        n_valid_et0=row["n_valid_et0"], n_valid_precip=row["n_valid_precip"], n_valid_soil=row["n_valid_soil"],
        age_hours=row["age_hours"])


def inputs_from_later(row: dict) -> RuleInputs:
    """Later-version inputs: archive ET0/precipitation for D and soil moisture at the cutoff hour; never stale."""
    n = row["n_valid_hours_et0"]
    sm = (row["sm_0_7_cutoff"], row["sm_7_28_cutoff"], row["sm_28_100_cutoff"])
    return RuleInputs(et0_mm_day=row["et0_mm_day"], precip_mm=row["precip_mm"], sm=sm, n_valid_et0=n,
                      n_valid_precip=24 if row["precip_mm"] is not None else 0,
                      n_valid_soil=24 if all(v is not None for v in sm) else 0, age_hours=0.0)


def store(conn: psycopg.Connection, site_id: int, target_date: date, horizon: str, basis: str, params: RuleParams,
          inp: RuleInputs, dec: Decision, run_id: int | None) -> bool:
    cur = conn.execute(
        "INSERT INTO recommendations (site_id, target_date, horizon_code, ruleset_version, basis, recommendation,"
        " reason_code, theta_rz, dr0_mm, etc_mm, pe_mm, dr1_mm, dr1_no_rain_mm, raw_mm, run_id, inputs_json)"
        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
        (site_id, target_date, horizon, params.ruleset_version, basis, dec.recommendation, dec.reason_code,
         dec.theta_rz, dec.dr0_mm, dec.etc_mm, dec.pe_mm, dec.dr1_mm, dec.dr1_no_rain_mm,
         dec.raw_mm if dec.decided else None, run_id,
         Jsonb({**inputs_dict(inp, params), "detail": dec.detail})))
    return cur.rowcount == 1


def generate_recommendations(conn: psycopg.Connection, settings: Settings, ruleset: str = "v1",
                             now: datetime | None = None, source_model: str = "best_match") -> dict[str, int]:
    """Forecast-basis recommendations for every H1 feature row, later-version-basis for every later estimate.

    A site-day whose cutoff has passed but that has no snapshot at all gets a MISSING recommendation, so the
    absence of data is itself an (honest) output."""
    now = now or utc_now()
    params = load_params(conn, ruleset)
    n = {"forecast": 0, "later_version": 0, "missing": 0}
    for row in conn.execute("SELECT * FROM daily_features WHERE horizon_code='H1' ORDER BY site_id, target_date").fetchall():
        inp = inputs_from_feature(row)
        if store(conn, row["site_id"], row["target_date"], "H1", "forecast", params, inp, decide(inp, params), row["run_id"]):
            n["forecast"] += 1
    for row in conn.execute("SELECT * FROM later_estimates WHERE source_model=%s ORDER BY site_id, target_date",
                            (source_model,)).fetchall():
        inp = inputs_from_later(row)
        if store(conn, row["site_id"], row["target_date"], "H1", "later_version", params, inp, decide(inp, params), row["run_id"]):
            n["later_version"] += 1
    return n


def add_missing_days(conn: psycopg.Connection, study_dates: Sequence[date], now: datetime, ruleset: str = "v1") -> int:
    """MISSING recommendations for (site, day) whose H1 cutoff passed without any usable snapshot row."""
    from .features import cutoff_utc
    params = load_params(conn, ruleset)
    added = 0
    for site in conn.execute("SELECT site_id FROM sites").fetchall():
        for d in study_dates:
            if cutoff_utc(d, "H1") > now:
                continue
            have = conn.execute("SELECT 1 FROM daily_features WHERE site_id=%s AND target_date=%s AND horizon_code='H1'",
                                (site["site_id"], d)).fetchone()
            if have:
                continue
            inp = RuleInputs(None, None, (None, None, None), 0, 0, 0, None)
            added += store(conn, site["site_id"], d, "H1", "forecast", params, inp, decide(inp, params), None)
    return added
