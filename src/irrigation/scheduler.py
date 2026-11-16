"""Automatic operation: a small cron-like loop (UTC; Asia/Tashkent is UTC+5 with whole-hour offset).

  collect  every hour at :05          forecast snapshots for the four sites
  recover  every hour at :20 and :35  re-collect only the sites whose :05 collection failed
  archive  daily 07:00 UTC (12:00)    later-version (archive) retrieval -> later_estimates
  advise   daily 07:10 and 13:10 UTC  features + stored recommendations (13:10 = just after the 18:00 Tashkent cutoff)
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable

from . import archive, collector
from .config import Settings
from .db import connect
from .study import load_study
from .timeutil import current_slot, ensure_utc, utc_now

log = logging.getLogger("irrigation.scheduler")
Action = Callable[[Settings, datetime], None]


def next_at_minutes(now: datetime, minutes: tuple[int, ...]) -> datetime:
    """First time strictly after `now` whose minute is in `minutes` (every hour)."""
    now = ensure_utc(now)
    base = now.replace(second=0, microsecond=0)
    for step in range(0, 61 * 2):
        cand = base + timedelta(minutes=step)
        if cand.minute in minutes and cand > now:
            return cand
    raise AssertionError("unreachable")


def next_daily(now: datetime, hour: int, minute: int = 0) -> datetime:
    now = ensure_utc(now)
    cand = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return cand if cand > now else cand + timedelta(days=1)


@dataclass(frozen=True)
class Entry:
    name: str
    due: Callable[[datetime], datetime]
    action: Action


def _safe(name: str, fn: Action, settings: Settings, when: datetime) -> None:
    """One job run on a fresh DB connection; never raises (the loop must keep going)."""
    try:
        fn(settings, when)
    except Exception:  # noqa: BLE001 - keep the scheduler alive, log with traceback
        log.exception("job %s failed for %s", name, when)


def run_collect(settings: Settings, slot: datetime) -> None:
    with connect(settings.database_url) as conn:
        for r in collector.collect_all(conn, settings, slot):
            log.info("collect %s %-10s %-9s %s", slot.strftime("%H:%MZ"), r.site, r.status, r.message)


def run_once_safe(settings: Settings, slot: datetime) -> None:
    _safe("collect", run_collect, settings, slot)


def run_recover(settings: Settings, when: datetime) -> None:
    with connect(settings.database_url) as conn:
        hour = when.replace(minute=0, second=0, microsecond=0)
        for r in collector.collect_missing(conn, settings, hour, now=when):
            log.info("recover %-10s %-9s %s", r.site, r.status, r.message)


def run_archive(settings: Settings, when: datetime) -> None:
    with connect(settings.database_url) as conn:
        for r in archive.collect_later(conn, settings, load_study(), now=when):
            log.info("archive %-10s %-9s %s", r.site, r.status, r.message)


def run_advise_job(settings: Settings, when: datetime) -> None:
    from . import advise
    with connect(settings.database_url) as conn:
        log.info("advise %s", advise.run_advise(conn, settings, load_study(), when))


def default_entries() -> list[Entry]:
    return [
        Entry("collect", lambda now: next_at_minutes(now, (5,)), run_collect),
        Entry("recover", lambda now: next_at_minutes(now, (20, 35)), run_recover),
        Entry("archive", lambda now: next_daily(now, 7, 0), run_archive),
        Entry("advise-am", lambda now: next_daily(now, 7, 10), run_advise_job),
        Entry("advise-cutoff", lambda now: next_daily(now, 13, 10), run_advise_job),
    ]


def run_forever(settings: Settings, stop: threading.Event, run_now: bool = False,
                now_fn: Callable[[], datetime] = utc_now, entries: list[Entry] | None = None) -> None:
    entries = entries if entries is not None else default_entries()
    if run_now:
        # catch-up: the slot we are currently in (idempotent - skipped if already collected)
        run_once_safe(settings, current_slot(now_fn()))
    while not stop.is_set():
        now = now_fn()
        when, entry = min(((e.due(now), e) for e in entries), key=lambda x: x[0])
        log.info("next job: %s at %s", entry.name, when.isoformat())
        while not stop.is_set() and now_fn() < when:
            stop.wait(min(30.0, max(0.5, (when - now_fn()).total_seconds())))
        if stop.is_set():
            break
        _safe(entry.name, entry.action, settings, when)
    log.info("scheduler stopped")
