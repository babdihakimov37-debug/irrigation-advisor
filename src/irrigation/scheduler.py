"""Automatic hourly collection at minute 05 (UTC == Asia/Tashkent minutes, offset is whole hours)."""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from typing import Callable

from .collector import collect_all
from .config import Settings
from .db import connect
from .timeutil import current_slot, next_slot, utc_now

log = logging.getLogger("irrigation.scheduler")


def run_once_safe(settings: Settings, slot: datetime) -> None:
    """One collection round on a fresh DB connection; never raises (the loop must keep going)."""
    try:
        with connect(settings.database_url) as conn:
            results = collect_all(conn, settings, slot)
        for r in results:
            log.info("slot %s %-10s %-9s %s", slot.strftime("%H:%MZ"), r.site, r.status, r.message)
    except Exception:  # noqa: BLE001 - keep the scheduler alive, log with traceback
        log.exception("collection round failed for slot %s", slot)


def run_forever(
    settings: Settings,
    stop: threading.Event,
    run_now: bool = False,
    now_fn: Callable[[], datetime] = utc_now,
) -> None:
    if run_now:
        # catch-up: the slot we are currently in (idempotent - skipped if already collected)
        run_once_safe(settings, current_slot(now_fn()))
    while not stop.is_set():
        target = next_slot(now_fn())
        log.info("next collection slot: %s", target.isoformat())
        while not stop.is_set() and now_fn() < target:
            stop.wait(min(30.0, max(0.5, (target - now_fn()).total_seconds())))
        if stop.is_set():
            break
        run_once_safe(settings, target)
    log.info("scheduler stopped")
