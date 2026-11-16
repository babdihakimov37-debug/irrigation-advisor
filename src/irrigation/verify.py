"""Provenance verification: does the stored snapshot still match the raw file and manifest?"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import psycopg

from .rawstore import manifest_entries, read_raw, sha256_hex


@dataclass
class VerifyResult:
    run_id: int
    checks: list[tuple[str, bool, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(c[1] for c in self.checks)


def verify_run(conn: psycopg.Connection, raw_dir: Path, run_id: int) -> VerifyResult:
    res = VerifyResult(run_id)
    run = conn.execute("SELECT * FROM collection_runs WHERE run_id=%s", (run_id,)).fetchone()
    if run is None:
        res.checks.append(("run exists", False, f"no run {run_id}"))
        return res
    res.checks.append(("run exists", True, f"status={run['status']}"))
    prov = bool(run["code_version"] and run["received_at_utc"] and run["request_url"] and run["response_sha256"])
    res.checks.append(("provenance fields set (code version, receipt time, request URL, hash)", prov, ""))

    try:
        body = read_raw(raw_dir, run["raw_path"])
        res.checks.append(("raw file readable", True, run["raw_path"]))
        actual = sha256_hex(body)
        res.checks.append(("raw file SHA-256 equals database hash", actual == run["response_sha256"], actual[:16] + "…"))
    except (OSError, TypeError) as exc:
        res.checks.append(("raw file readable", False, str(exc)))

    entry = next((e for e in manifest_entries(raw_dir) if e["path"] == run["raw_path"]), None)
    res.checks.append(("manifest entry matches hash", bool(entry and entry["sha256"] == run["response_sha256"]), ""))

    n = conn.execute("SELECT count(*) AS n FROM hourly_forecasts WHERE run_id=%s", (run_id,)).fetchone()["n"]
    res.checks.append(("stored hourly row count equals run.n_rows", n == run["n_rows"], f"{n} rows"))
    return res
