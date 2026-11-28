"""Daily retrieval of the later source version (Historical Weather / archive endpoint) -> later_estimates.

The archive lags real time (ERA5-family data are published with a delay), so a day is only turned into a
later_estimates row once >= 22 of its 24 hours are present; incomplete days stay pending and are requested
again by the next daily job (rolling look-back window). The retrieval time of the *first complete* answer is
stored with the estimate.
"""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta
from typing import Callable, Sequence

import psycopg

from . import openmeteo
from .collector import ARCHIVE, CollectionResult, Fetcher, Job, _select_sites, run_job
from .config import Settings
from .study import StudyConfig
from .timeutil import floor_minute, local_date, utc_now
from .validation import HOURLY_VARIABLES

# model label -> variables requested. era5 (ERA5 0.25°) is the robustness-check target (RC2; see ADR-008): ET0 and temperature only.
MODEL_VARIABLES: dict[str, tuple[str, ...]] = {
    "best_match": HOURLY_VARIABLES,
    "era5": ("temperature_2m", "et0_fao_evapotranspiration"),
}
DEFAULT_MODELS = ("best_match", "era5")


def pending_dates(conn: psycopg.Connection, site_id: int, model: str, today_local: date,
                  study: StudyConfig, lookback_days: int) -> list[date]:
    first = max(study.start, today_local - timedelta(days=lookback_days))
    last = min(study.end, today_local - timedelta(days=1))
    if first > last:
        return []
    have = {r["target_date"] for r in conn.execute(
        "SELECT target_date FROM later_estimates WHERE site_id=%s AND source_model=%s AND target_date BETWEEN %s AND %s",
        (site_id, model, first, last))}
    return [first + timedelta(days=i) for i in range((last - first).days + 1) if first + timedelta(days=i) not in have]


def archive_job(site: dict, settings: Settings, slot: datetime, model: str, dates: Sequence[date]) -> Job:
    variables = MODEL_VARIABLES[model]
    params = openmeteo.build_archive_params(
        float(site["latitude"]), float(site["longitude"]), min(dates) - timedelta(days=1), max(dates), model, variables)
    return Job(site=site, endpoint=ARCHIVE, model=model, slot=slot, url=settings.archive_url, params=params,
               variables=variables, target_dates=list(dates))


def collect_later(conn: psycopg.Connection, settings: Settings, study: StudyConfig, now: datetime | None = None,
                  models: Sequence[str] = DEFAULT_MODELS, fetcher: Fetcher = openmeteo.fetch,
                  sleep: Callable[[float], None] = time.sleep) -> list[CollectionResult]:
    now = floor_minute(now or utc_now())
    today = local_date(now)
    results: list[CollectionResult] = []
    for model in models:
        if model not in MODEL_VARIABLES:
            raise ValueError(f"unknown archive model {model!r}; choose from {sorted(MODEL_VARIABLES)}")
        for site in _select_sites(conn, None):
            dates = pending_dates(conn, site["site_id"], model, today, study, settings.archive_lookback_days)
            if not dates:
                results.append(CollectionResult(site["name"], "skipped", message=f"{model}: no pending days"))
                continue
            if results and settings.request_delay_s > 0:
                sleep(settings.request_delay_s)
            res = run_job(conn, archive_job(site, settings, now, model, dates), settings, fetcher, sleep)
            res.message = res.message or f"{model}: requested {dates[0]}..{dates[-1]}"
            results.append(res)
    return results
