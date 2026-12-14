"""Collection pipeline: fetch -> keep raw -> validate -> persist (atomically) -> log, per site and slot.

One code path serves the live forecast collector, the daily archive (later-version) collector and the offline
`rebuild` (which replays stored raw responses through `persist_body`).
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Callable, Sequence

import psycopg
from psycopg.types.json import Jsonb

from . import openmeteo
from .config import ATTRIBUTION, ATTRIBUTION_ERA5, Settings
from .later import update_later_estimates
from .rawstore import log_failure, save_raw
from .timeutil import floor_minute, utc_now
from .validation import HOURLY_VARIABLES, Issue, ResponseValidationError, validate_response

log = logging.getLogger("irrigation.collector")
Fetcher = Callable[..., openmeteo.FetchOutcome]

FORECAST, ARCHIVE = "forecast", "archive"
HOURLY_TABLE = {FORECAST: "hourly_forecasts", ARCHIVE: "hourly_archive"}

_RUN_COLS = (
    "site_id, endpoint, requested_at_utc, received_at_utc, request_url, params_json, model, attempts, "
    "http_status, status, error_message, response_sha256, raw_path, n_rows, n_missing_values, "
    "n_rejected_values, code_version, attribution"
)


@dataclass
class CollectionResult:
    site: str
    status: str  # ok | partial | failed | duplicate | skipped
    run_id: int | None = None
    http_status: int | None = None
    n_rows: int = 0
    n_issues: int = 0
    message: str = ""

    @property
    def success(self) -> bool:
        return self.status in ("ok", "partial")


@dataclass
class Job:
    """One request to one endpoint for one site and nominal slot."""
    site: dict
    endpoint: str
    model: str
    slot: datetime
    url: str
    params: dict
    variables: tuple[str, ...] = HOURLY_VARIABLES
    target_dates: list[date] = field(default_factory=list)  # archive: days we hope to complete

    @property
    def attribution(self) -> str:
        return ATTRIBUTION_ERA5 if self.model.startswith("era5") else ATTRIBUTION

    @property
    def raw_kind(self) -> str:
        return self.endpoint if self.endpoint == FORECAST else f"{self.endpoint}-{self.model}"


def _insert_run(conn, **v) -> int | None:
    row = conn.execute(
        f"INSERT INTO collection_runs ({_RUN_COLS}) VALUES "
        "(%(site_id)s,%(endpoint)s,%(slot)s,%(received)s,%(url)s,%(params)s,%(model)s,%(attempts)s,"
        "%(http)s,%(status)s,%(error)s,%(sha)s,%(raw_path)s,%(n_rows)s,%(n_missing)s,%(n_rejected)s,"
        "%(code)s,%(attr)s) ON CONFLICT (site_id, endpoint, model, requested_at_utc) DO NOTHING RETURNING run_id",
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


def _base(job: Job, code_version: str, received, attempts: int, url: str, http, sha=None, raw_path=None) -> dict:
    return dict(
        site_id=job.site["site_id"], endpoint=job.endpoint, slot=job.slot, received=received, url=url,
        params=Jsonb(job.params), model=job.model, attempts=attempts, http=http, status="failed", error=None,
        sha=sha, raw_path=raw_path, n_rows=0, n_missing=0, n_rejected=0, code=code_version, attr=job.attribution,
    )


def persist_body(conn: psycopg.Connection, job: Job, base: dict, body: bytes, name: str) -> CollectionResult:
    """Validate a received (HTTP 200) body and store it atomically. Used by live collection and by rebuild."""
    # Step 1 - structure check. A broken response is logged as a failed run and nothing else is stored.
    try:
        payload = json.loads(body)
        validated = validate_response(payload, job.variables, float(job.site["latitude"]), float(job.site["longitude"]))
    except (json.JSONDecodeError, ResponseValidationError) as exc:
        msg = f"invalid response: {exc}"
        rid = _record_failure(conn, base, msg, "structural")
        log.warning("%s: %s", name, msg)
        return CollectionResult(name, "failed", rid, 200, message=msg)

    # Step 2 - one transaction: the run row, all hourly rows and all quality issues are saved together or not at all,
    # so the database never holds a half-stored snapshot.
    table = HOURLY_TABLE[job.endpoint]
    try:
        with conn.transaction():
            run_id = _insert_run(
                conn, **{**base, "status": validated.status, "n_rows": len(validated.rows),
                         "n_missing": validated.n_missing, "n_rejected": validated.n_rejected}
            )
            if run_id is None:  # lost a race with a concurrent identical slot
                return CollectionResult(name, "duplicate", message="slot already collected concurrently")
            cols = ("run_id", "valid_time_utc") + tuple(job.variables)
            with conn.cursor() as cur:
                cur.executemany(
                    f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))})",
                    [(run_id, r["valid_time_utc"]) + tuple(r[v] for v in job.variables) for r in validated.rows],
                )
            _insert_issues(conn, run_id, validated.issues)
            if job.endpoint == FORECAST:
                conn.execute(
                    "UPDATE sites SET grid_latitude=%s, grid_longitude=%s, grid_elevation_m=%s, grid_updated_at_utc=%s "
                    "WHERE site_id=%s",
                    (validated.grid_latitude, validated.grid_longitude, validated.elevation_m, base["received"],
                     job.site["site_id"]),
                )
            else:
                accepted, pending = update_later_estimates(
                    conn, job.site["site_id"], run_id, job.model, validated.rows, base["received"], job.target_dates)
                note = f"later estimates: {len(accepted)} new"
                if pending:
                    note += f"; pending (incomplete): {', '.join(d.isoformat() for d in pending)}"
                conn.execute("UPDATE collection_runs SET note=%s WHERE run_id=%s", (note, run_id))
    except psycopg.Error as exc:  # whole snapshot rolled back; log the failure separately
        msg = f"database error, snapshot rolled back: {exc}"
        rid = _record_failure(conn, base, msg, "structural")
        log.error("%s: %s", name, msg)
        return CollectionResult(name, "failed", rid, 200, message=msg)

    log.info("%s: %s run %s %s, %d rows, %d issues", name, job.endpoint, run_id, validated.status,
             len(validated.rows), len(validated.issues))
    return CollectionResult(name, validated.status, run_id, 200, len(validated.rows), len(validated.issues))


def run_job(conn: psycopg.Connection, job: Job, settings: Settings, fetcher: Fetcher = openmeteo.fetch,
            sleep: Callable[[float], None] = time.sleep) -> CollectionResult:
    name = job.site["name"]
    existing = conn.execute(
        "SELECT run_id FROM collection_runs WHERE site_id=%s AND endpoint=%s AND model=%s AND requested_at_utc=%s",
        (job.site["site_id"], job.endpoint, job.model, job.slot),
    ).fetchone()
    if existing:
        return CollectionResult(name, "duplicate", existing["run_id"],
                                message=f"slot {job.slot:%Y-%m-%d %H:%M}Z already collected (run {existing['run_id']}); "
                                        "no API call made")

    outcome = fetcher(job.url, job.params, settings, sleep=sleep)
    base = _base(job, settings.code_version, outcome.received_at, outcome.attempts, outcome.request_url,
                 outcome.status_code)

    if outcome.body is None:
        msg = outcome.error or "no response"
        rid = _record_failure(conn, base, f"no response after {outcome.attempts} attempt(s): {msg}", "network_error")
        log_failure(settings.raw_dir, name, job.slot, {
            "endpoint": job.endpoint, "model": job.model, "received_at_utc": None,  # no response was received
            "request_url": outcome.request_url, "params": job.params, "http_status": None,
            "attempts": outcome.attempts, "code_version": settings.code_version, "error": msg[:2000]})
        log.warning("%s: network failure: %s", name, msg)
        return CollectionResult(name, "failed", rid, None, message=msg)

    # keep every response we actually received (also error bodies) - provenance first
    meta = {
        "endpoint": job.endpoint, "model": job.model, "received_at_utc": outcome.received_at.isoformat(),
        "request_url": outcome.request_url, "params": job.params, "http_status": outcome.status_code,
        "attempts": outcome.attempts, "code_version": settings.code_version,
        "target_dates": [d.isoformat() for d in job.target_dates],
    }
    raw_path, sha = save_raw(settings.raw_dir, name, job.slot, outcome.body, job.raw_kind, meta)
    base.update(sha=sha, raw_path=raw_path)

    if outcome.status_code != 200:
        detail = outcome.body[:300].decode("utf-8", "replace")
        msg = f"HTTP {outcome.status_code} after {outcome.attempts} attempt(s): {detail}"
        rid = _record_failure(conn, base, msg, "http_error")
        log.warning("%s: %s", name, msg)
        return CollectionResult(name, "failed", rid, outcome.status_code, message=msg)

    return persist_body(conn, job, base, outcome.body, name)


# ----------------------------------------------------------------------------- forecast (hourly slots)
def forecast_job(site: dict, settings: Settings, slot: datetime) -> Job:
    return Job(site=site, endpoint=FORECAST, model=settings.model_label, slot=slot, url=settings.forecast_url,
               params=openmeteo.build_params_for_site(site, settings))


def collect_site(conn: psycopg.Connection, site: dict, settings: Settings, slot: datetime | None = None,
                 fetcher: Fetcher = openmeteo.fetch, sleep: Callable[[float], None] = time.sleep) -> CollectionResult:
    slot = floor_minute(slot or utc_now())
    return run_job(conn, forecast_job(site, settings, slot), settings, fetcher, sleep)


def _select_sites(conn, site_names: Sequence[str] | None) -> list[dict]:
    sites = conn.execute("SELECT * FROM sites ORDER BY site_id").fetchall()
    if site_names:
        wanted = {n.lower() for n in site_names}
        sites = [s for s in sites if s["name"].lower() in wanted]
        unknown = wanted - {s["name"].lower() for s in sites}
        if unknown:
            raise ValueError(f"unknown site(s): {', '.join(sorted(unknown))}")
    return sites


def collect_all(conn: psycopg.Connection, settings: Settings, slot: datetime | None = None,
                site_names: list[str] | None = None, fetcher: Fetcher = openmeteo.fetch,
                sleep: Callable[[float], None] = time.sleep) -> list[CollectionResult]:
    """Collect every (selected) site for one slot, pausing between calls to respect rate limits."""
    slot = floor_minute(slot or utc_now())
    results = []
    for i, site in enumerate(_select_sites(conn, site_names)):
        if i and settings.request_delay_s > 0:
            sleep(settings.request_delay_s)
        results.append(collect_site(conn, site, settings, slot, fetcher, sleep))
    return results


def collect_missing(conn: psycopg.Connection, settings: Settings, hour_start: datetime, now: datetime | None = None,
                    fetcher: Fetcher = openmeteo.fetch, sleep: Callable[[float], None] = time.sleep
                    ) -> list[CollectionResult]:
    """Recovery: collect (at `now`) only the sites that have no stored snapshot in the hour starting hour_start."""
    now = floor_minute(now or utc_now())
    results = []
    for site in _select_sites(conn, None):
        have = conn.execute(
            "SELECT 1 FROM collection_runs WHERE site_id=%s AND endpoint='forecast' AND model=%s "
            "AND status IN ('ok','partial') AND requested_at_utc >= %s AND requested_at_utc < %s",
            (site["site_id"], settings.model_label, hour_start, hour_start + timedelta(hours=1))).fetchone()
        if have:
            continue
        if results and settings.request_delay_s > 0:
            sleep(settings.request_delay_s)
        results.append(collect_site(conn, site, settings, now, fetcher, sleep))
    return results
