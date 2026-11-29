"""Decide what a GitHub Actions collection run still has to do, using only the committed raw manifest.

Why this exists: every Actions run starts with an empty PostgreSQL, so the database cannot tell it that an earlier
run already collected this hour. GitHub also delays or drops scheduled runs. The workflow therefore fires several
times an hour (and can also be started from outside), and this planner makes the extra triggers safe: it reads
data/raw/manifest.jsonl (already committed by earlier runs) and reports

* which sites still have no forecast snapshot for the current hourly slot (HH:05 UTC), and
* whether the daily later-version (archive) retrieval is still due today (from 07:00 UTC, once per UTC day).

A run whose slot is already complete skips the collection job, so no duplicate raw files are committed. The archive
retrieval rides along with the first run that collects a slot at or after 07:00 UTC (or a manual run), so an
archive-only day (nothing pending yet) never starts extra jobs.
Standard library only (it runs before any dependency is installed):  python -m irrigation.ciplan
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from .sites import SITES

UTC = timezone.utc
ARCHIVE_HOUR_UTC = 7  # the daily archive retrieval is due from this UTC hour (same as the local scheduler, 07:00Z)


def current_slot(now: datetime) -> datetime:
    """Nominal hourly slot of a run: HH:05 UTC of the hour the run executes in (as the workflow has always used)."""
    return now.astimezone(UTC).replace(minute=5, second=0, microsecond=0)


def read_manifest(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue  # a damaged line must not stop collection; rebuild/verify report it separately
    return entries


def _kind(entry: dict) -> str:
    name = entry.get("path", "").rsplit("/", 1)[-1]
    return name.split("_", 1)[0]  # "forecast", "archive-best_match", "archive-era5"


def _slot(entry: dict) -> datetime | None:
    try:
        return datetime.fromisoformat(entry["slot_utc"]).astimezone(UTC)
    except (KeyError, TypeError, ValueError):
        return None


def plan(entries: list[dict], now: datetime, sites: tuple[str, ...] | None = None) -> dict:
    """Return {"slot", "missing_sites", "forecast", "archive"} for a run executing at `now`."""
    sites = sites or tuple(s.name for s in SITES)
    slot = current_slot(now)
    have = {e.get("site") for e in entries if _kind(e) == "forecast" and _slot(e) == slot}
    missing = [s for s in sites if s not in have]
    today = now.astimezone(UTC).date()
    archive_done = any(_kind(e).startswith("archive") and _slot(e) is not None and _slot(e).date() == today
                       for e in entries)
    return {
        "slot": slot.isoformat(),
        "missing_sites": missing,
        "forecast": bool(missing),
        "archive": now.astimezone(UTC).hour >= ARCHIVE_HOUR_UTC and not archive_done,
    }


def main(argv: list[str] | None = None) -> int:
    raw_dir = Path(os.getenv("RAW_DIR", "data/raw"))
    force_archive = os.getenv("FORCE_ARCHIVE", "").lower() == "true"
    result = plan(read_manifest(raw_dir / "manifest.jsonl"), datetime.now(UTC))
    if force_archive:
        result["archive"] = True
    outputs = {
        "slot": result["slot"],
        "sites": " ".join(result["missing_sites"]),
        "forecast": str(result["forecast"]).lower(),
        "archive": str(result["archive"]).lower(),
        "run": str(result["forecast"] or force_archive).lower(),
    }
    for k, v in outputs.items():
        print(f"{k}={v}")
    gh_out = os.getenv("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as fh:
            fh.writelines(f"{k}={v}\n" for k, v in outputs.items())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
