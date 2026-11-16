"""Open-Meteo Weather Forecast API client (no API key needed; fair-use limits respected by the caller)."""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Callable

import requests

from . import __version__
from .config import Settings
from .sites import Site
from .timeutil import utc_now
from .validation import HOURLY_VARIABLES

USER_AGENT = f"irrigation-advisor/{__version__} (UDE5014CM coursework; non-commercial)"
RETRY_STATUS = {429, 500, 502, 503, 504}


@dataclass
class FetchOutcome:
    request_url: str
    attempts: int
    status_code: int | None = None
    body: bytes | None = None
    received_at: datetime | None = None
    error: str | None = None  # set when no HTTP response was obtained at all


def build_params(lat: float, lon: float, settings: Settings) -> dict[str, Any]:
    params: dict[str, Any] = {
        "latitude": lat,
        "longitude": lon,
        "hourly": ",".join(HOURLY_VARIABLES),
        "timezone": "UTC",
        "timeformat": "iso8601",
        "wind_speed_unit": "ms",
        "past_days": settings.past_days,
        "forecast_days": settings.forecast_days,
    }
    if settings.model:
        params["models"] = settings.model
    return params


def build_archive_params(lat: float, lon: float, start: "date", end: "date", model: str,
                         variables: tuple[str, ...]) -> dict[str, Any]:
    """Historical Weather (archive) request: UTC hours for whole UTC days start..end."""
    return {
        "latitude": lat,
        "longitude": lon,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "hourly": ",".join(variables),
        "timezone": "UTC",
        "timeformat": "iso8601",
        "wind_speed_unit": "ms",
        "models": model,
    }


def build_params_for_site(site: Site | dict, settings: Settings) -> dict[str, Any]:
    if isinstance(site, dict):
        return build_params(float(site["latitude"]), float(site["longitude"]), settings)
    return build_params(site.latitude, site.longitude, settings)


def prepared_url(url: str, params: dict[str, Any]) -> str:
    return requests.Request("GET", url, params=params).prepare().url or url


def fetch(
    url: str,
    params: dict[str, Any],
    settings: Settings,
    session: requests.Session | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> FetchOutcome:
    """GET with retries (timeouts, connection errors, 429/5xx) and exponential back-off."""
    sess = session or requests.Session()
    full_url = prepared_url(url, params)
    outcome = FetchOutcome(request_url=full_url, attempts=0)
    max_attempts = max(1, settings.max_retries)

    for attempt in range(1, max_attempts + 1):
        outcome.attempts = attempt
        try:
            resp = sess.get(
                url, params=params, timeout=settings.http_timeout_s, headers={"User-Agent": USER_AGENT}
            )
            outcome.status_code = resp.status_code
            outcome.body = resp.content
            outcome.received_at = utc_now()
            outcome.error = None
            if resp.status_code not in RETRY_STATUS:
                return outcome
        except requests.RequestException as exc:
            outcome.status_code = None
            outcome.body = None
            outcome.received_at = None
            outcome.error = f"{type(exc).__name__}: {exc}"
        if attempt < max_attempts:
            sleep(settings.backoff_base_s * (2 ** (attempt - 1)))
    return outcome
