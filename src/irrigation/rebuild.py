"""Offline rebuild of the database from the raw-response files + manifest, and table checksums (objective O2)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import psycopg

from .collector import Job, _base, persist_body
from .rawstore import manifest_entries, read_raw, sha256_hex
from .validation import HOURLY_VARIABLES

CHECKSUM_TABLES = ("hourly_forecasts", "hourly_archive", "later_estimates")


@dataclass
class RebuildSummary:
    replayed: int = 0
    duplicates: int = 0
    skipped: int = 0
    corrupt: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)


def rebuild_from_raw(conn: psycopg.Connection, raw_dir: Path) -> RebuildSummary:
    """Replay every stored 200-response through the same validation/persistence code as live collection."""
    out = RebuildSummary()
    sites = {s["name"]: s for s in conn.execute("SELECT * FROM sites")}
    entries = [e for e in manifest_entries(raw_dir) if e.get("meta")]
    entries.sort(key=lambda e: (e["meta"]["received_at_utc"], e["path"]))
    seen: set[str] = set()
    for e in entries:
        meta = e["meta"]
        if e["path"] in seen:
            continue
        seen.add(e["path"])
        site = sites.get(e["site"])
        if site is None or meta.get("http_status") != 200:
            out.skipped += 1
            continue
        body = read_raw(raw_dir, e["path"])
        if sha256_hex(body) != e["sha256"]:
            out.corrupt.append(e["path"])
            continue
        params = meta["params"]
        job = Job(site=site, endpoint=meta["endpoint"], model=meta["model"],
                  slot=datetime.fromisoformat(e["slot_utc"]), url=meta["request_url"], params=params,
                  variables=tuple(params["hourly"].split(",")) if params.get("hourly") else HOURLY_VARIABLES,
                  target_dates=[date.fromisoformat(d) for d in meta.get("target_dates", [])])
        exists = conn.execute(
            "SELECT 1 FROM collection_runs WHERE site_id=%s AND endpoint=%s AND model=%s AND requested_at_utc=%s",
            (site["site_id"], job.endpoint, job.model, job.slot)).fetchone()
        if exists:
            out.duplicates += 1
            continue
        base = _base(job, meta["code_version"], datetime.fromisoformat(meta["received_at_utc"]), meta["attempts"],
                     meta["request_url"], 200, e["sha256"], e["path"])
        res = persist_body(conn, job, base, body, e["site"])
        if res.success:
            out.replayed += 1
        else:
            out.failed.append(f"{e['path']}: {res.message}")
    return out


_COLS = {
    "hourly_forecasts": HOURLY_VARIABLES,
    "hourly_archive": HOURLY_VARIABLES,
}


def table_checksums(conn: psycopg.Connection) -> dict[str, tuple[int, str]]:
    """(row count, md5) per data table, independent of surrogate ids (run_id) so a rebuilt copy compares equal."""
    out: dict[str, tuple[int, str]] = {}
    for table, cols in _COLS.items():
        values = ", ".join(f"coalesce(t.{c}::text, '~')" for c in cols)
        sql = (
            "SELECT count(*) AS n, md5(coalesce(string_agg(x.row_text, E'\\n' ORDER BY x.row_text), '')) AS h FROM ("
            f" SELECT concat_ws('|', s.name, r.endpoint, r.model, extract(epoch FROM r.requested_at_utc)::text,"
            f" extract(epoch FROM r.received_at_utc)::text, r.response_sha256, extract(epoch FROM t.valid_time_utc)::text,"
            f" {values}) AS row_text FROM {table} t JOIN collection_runs r USING (run_id) JOIN sites s USING (site_id)) x")
        row = conn.execute(sql).fetchone()
        out[table] = (row["n"], row["h"])
    row = conn.execute(
        "SELECT count(*) AS n, md5(coalesce(string_agg(x.t, E'\\n' ORDER BY x.t), '')) AS h FROM ("
        " SELECT concat_ws('|', s.name, l.target_date::text, l.source_model, extract(epoch FROM l.retrieved_at_utc)::text,"
        " l.et0_mm_day::text, coalesce(l.temp_mean_c::text,'~'), coalesce(l.precip_mm::text,'~'),"
        " coalesce(l.sm_0_7_cutoff::text,'~'), l.n_valid_hours_et0::text) AS t"
        " FROM later_estimates l JOIN sites s USING (site_id)) x").fetchone()
    out["later_estimates"] = (row["n"], row["h"])
    return out
