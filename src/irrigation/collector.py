"""Collection pipeline: fetch -> keep raw -> validate -> persist (atomically) -> log, for one site and slot."""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

import psycopg
from psycopg.types.json import Jsonb

from . import openmeteo
from .config import ATTRIBUTION, Settings
from .rawstore import save_raw
from .timeutil import floor_minute, utc_now
from .validation import HOURLY_VARIABLES, Issue, ResponseValidationError, validate_response

log = logging.getLogger("irrigation.collector")
Fetcher = Callable[..., openmeteo.FetchOutcome]

_RUN_COLS = (
    "site_id, endpoint, requested_at_utc, received_at_utc, request_url, params_json, model, attempts, "
    "http_status, status, error_message, response_sha256, raw_path, n_rows, n_missing_values, "
    "n_rejected_values, code_version, attribution"
)


@dataclass
class CollectionResult:
    site: str
    status: str  # ok | partial | failed | duplicate
    run_id: int | None = None
    http_status: int | None = None
    n_rows: int = 0
    n_issues: int = 0
    message: str = ""

    @property
    def success(self) -> bool:
        return self.status in ("ok", "partial")


def _insert_run(conn, **v) -> int | None:
    row = conn.execute(
        f"INSERT INTO collection_runs ({_RUN_COLS}) VALUES "
        "(%(site_id)s,'forecast',%(slot)s,%(received)s,%(url)s,%(params)s,%(model)s,%(attempts)s,"
        "%(http)s,%(status)s,%(error)s,%(sha)s,%(raw_path)s,%(n_rows)s,%(n_missing)s,%(n_rejected)s,"
        "%(code)s,%(attr)s) ON CONFLICT (site_id, endpoint, requested_at_utc) DO NOTHING RETURNING run_id",
        v,
    ).fetchone()
    return row["run_id"] if row else None


def _insert_issues(conn, run_id: int, issues: list[Issue]) -> None:
    if not issues:
        return
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO data_quality_issues (run_id, issue_type, variable, valid_time_utc, value, detail, rejected) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s)",
            [(run_id, i.issue_type, i.variable, i.valid_time_utc, i.value, i.detail, i.rejected) for i in issues],
        )


def _record_failure(conn, base: dict, message: str, issue_type: str, variable: str | None = None) -> int | None:
    """A failed run is still a logged run (with its reason); earlier data are untouched."""
    with conn.transaction():
        run_id = _insert_run(conn, **{**base, "status": "failed", "error": message[:2000]})
        if run_id is not None:
            _insert_issues(conn, run_id, [Issue(issue_type, variable, None, None, message[:2000], True)])
    return run_id


def collect_site(
    conn: psycopg.Connection,
    site: dict,
    settings: Settings,
    slot: datetime | None = None,
    fetcher: Fetcher = openmeteo.fetch,
    sleep: Callable[[float], None] = time.sleep,
) -> CollectionResult:
    name = site["name"]
    slot = floor_minute(slot or utc_now())

    existing = conn.execute(
        "SELECT run_id, status FROM collection_runs WHERE site_id=%s AND endpoint='forecast' AND requested_at_utc=%s",
        (site["site_id"], slot),
    ).fetchone()
    if existing:
        return CollectionResult(name, "duplicate", existing["run_id"],
                                message=f"slot {slot:%Y-%m-%d %H:%M}Z already collected (run {existing['run_id']}); no API call made")

    params = openmeteo.build_params_for_site(site, settings)
    outcome = fetcher(settings.forecast_url, params, settings, sleep=sleep)
    base = dict(
        site_id=site["site_id"], slot=slot, received=outcome.received_at, url=outcome.request_url,
        params=Jsonb(params), model=settings.model_label, attempts=outcome.attempts,
        http=outcome.status_code, status="failed", error=None, sha=None, raw_path=None,
        n_rows=0, n_missing=0, n_rejected=0, code=settings.code_version, attr=ATTRIBUTION,
    )

    if outcome.body is None:
        msg = outcome.error or "no response"
        rid = _record_failure(conn, base, f"no response after {outcome.attempts} attempt(s): {msg}", "network_error")
        log.warning("%s: network failure: %s", name, msg)
        return CollectionResult(name, "failed", rid, None, message=msg)

    # keep every response we actually received (also error bodies) - provenance first
    raw_path, sha = save_raw(settings.raw_dir, name, slot, outcome.body)
    base.update(sha=sha, raw_path=raw_path)

    if outcome.status_code != 200:
        detail = outcome.body[:300].decode("utf-8", "replace")
        msg = f"HTTP {outcome.status_code} after {outcome.attempts} attempt(s): {detail}"
        rid = _record_failure(conn, base, msg, "http_error")
        log.warning("%s: %s", name, msg)
        return CollectionResult(name, "failed", rid, outcome.status_code, message=msg)

    try:
        payload = json.loads(outcome.body)
        validated = validate_response(payload, HOURLY_VARIABLES, float(site["latitude"]), float(site["longitude"]))
    except (json.JSONDecodeError, ResponseValidationError) as exc:
        msg = f"invalid response: {exc}"
        rid = _record_failure(conn, base, msg, "structural")
        log.warning("%s: %s", name, msg)
        return CollectionResult(name, "failed", rid, 200, message=msg)

    try:
        with conn.transaction():
            run_id = _insert_run(
                conn, **{**base, "status": validated.status, "n_rows": len(validated.rows),
                         "n_missing": validated.n_missing, "n_rejected": validated.n_rejected}
            )
            if run_id is None:  # lost a race with a concurrent identical slot
                return CollectionResult(name, "duplicate", message="slot already collected concurrently")
            cols = ("run_id", "valid_time_utc") + HOURLY_VARIABLES
            with conn.cursor() as cur:
                cur.executemany(
                    f"INSERT INTO hourly_forecasts ({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))})",
                    [(run_id, r["valid_time_utc"]) + tuple(r[v] for v in HOURLY_VARIABLES) for r in validated.rows],
                )
            _insert_issues(conn, run_id, validated.issues)
            conn.execute(
                "UPDATE sites SET grid_latitude=%s, grid_longitude=%s, grid_elevation_m=%s, grid_updated_at_utc=%s "
                "WHERE site_id=%s",
                (validated.grid_latitude, validated.grid_longitude, validated.elevation_m, outcome.received_at,
                 site["site_id"]),
            )
    except psycopg.Error as exc:  # whole snapshot rolled back; log the failure separately
        msg = f"database error, snapshot rolled back: {exc}"
        rid = _record_failure(conn, base, msg, "structural")
        log.error("%s: %s", name, msg)
        return CollectionResult(name, "failed", rid, 200, message=msg)

    log.info("%s: run %s %s, %d rows, %d issues", name, run_id, validated.status, len(validated.rows),
             len(validated.issues))
    return CollectionResult(name, validated.status, run_id, 200, len(validated.rows), len(validated.issues))


def collect_all(
    conn: psycopg.Connection,
    settings: Settings,
    slot: datetime | None = None,
    site_names: list[str] | None = None,
    fetcher: Fetcher = openmeteo.fetch,
    sleep: Callable[[float], None] = time.sleep,
) -> list[CollectionResult]:
    """Collect every (selected) site for one slot, pausing between calls to respect rate limits."""
    slot = floor_minute(slot or utc_now())
    sites = conn.execute("SELECT * FROM sites ORDER BY site_id").fetchall()
    if site_names:
        wanted = {n.lower() for n in site_names}
        sites = [s for s in sites if s["name"].lower() in wanted]
        unknown = wanted - {s["name"].lower() for s in sites}
        if unknown:
            raise ValueError(f"unknown site(s): {', '.join(sorted(unknown))}")
    results = []
    for i, site in enumerate(sites):
        if i and settings.request_delay_s > 0:
            sleep(settings.request_delay_s)
        results.append(collect_site(conn, site, settings, slot, fetcher, sleep))
    return results
