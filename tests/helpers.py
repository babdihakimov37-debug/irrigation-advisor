"""Test helpers: SYNTHETIC real-format Open-Meteo responses and a local mock HTTP server.

Everything produced here is a labelled test fixture ("_synthetic": true). It is NEVER written to the
production database/raw folder and is never used for analysis (assessment brief: fixtures for testing only).
"""
from __future__ import annotations

import copy
import json
import math
import threading
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from irrigation.openmeteo import FetchOutcome
from irrigation.timeutil import utc_now
from irrigation.validation import HOURLY_VARIABLES

FIXTURE_DIR = Path(__file__).parent / "fixtures"
UTC = timezone.utc


def build_response(lat: float = 40.38, lon: float = 71.78, start: datetime | None = None, hours: int = 96,
                   elevation: float = 483.0) -> dict:
    """A response in the exact structure returned by api.open-meteo.com/v1/forecast (timezone=UTC)."""
    start = start or datetime(2026, 11, 15, 0, 0, tzinfo=UTC)
    times, cols = [], {v: [] for v in HOURLY_VARIABLES}
    for i in range(hours):
        t = start + timedelta(hours=i)
        times.append(t.strftime("%Y-%m-%dT%H:%M"))
        local_hour = (t.hour + 5) % 24
        sun = max(0.0, math.sin(math.pi * (local_hour - 7) / 10)) if 7 <= local_hour <= 17 else 0.0
        cols["temperature_2m"].append(round(4 + 6 * sun - 2 * (1 - sun), 1))
        cols["relative_humidity_2m"].append(round(85 - 30 * sun, 0))
        cols["wind_speed_10m"].append(round(1.5 + 1.5 * sun, 1))
        cols["precipitation"].append(0.0)
        cols["shortwave_radiation"].append(round(380 * sun, 1))
        cols["et0_fao_evapotranspiration"].append(round(0.12 * sun, 2))
        cols["soil_moisture_0_to_7cm"].append(0.27)
        cols["soil_moisture_7_to_28cm"].append(0.26)
        cols["soil_moisture_28_to_100cm"].append(0.25)
    units = {"time": "iso8601", "temperature_2m": "°C", "relative_humidity_2m": "%", "wind_speed_10m": "m/s",
             "precipitation": "mm", "shortwave_radiation": "W/m²", "et0_fao_evapotranspiration": "mm",
             "soil_moisture_0_to_7cm": "m³/m³", "soil_moisture_7_to_28cm": "m³/m³",
             "soil_moisture_28_to_100cm": "m³/m³"}
    return {
        "_synthetic": True,
        "latitude": round(lat, 4), "longitude": round(lon, 4), "generationtime_ms": 0.42,
        "utc_offset_seconds": 0, "timezone": "GMT", "timezone_abbreviation": "GMT", "elevation": elevation,
        "hourly_units": units, "hourly": {"time": times, **cols},
    }


def load_fixture(name: str = "forecast_fergana_synthetic.json") -> dict:
    return json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))


def to_bytes(payload: dict) -> bytes:
    return json.dumps(payload).encode("utf-8")


def make_fetcher(responder):
    """Fake `openmeteo.fetch`. responder(call_no, params) -> (status, bytes) | Exception. Records calls."""
    calls: list[dict] = []

    def fetcher(url, params, settings, session=None, sleep=None):
        calls.append(params)
        result = responder(len(calls), params)
        url_full = f"{url}?latitude={params['latitude']}&longitude={params['longitude']}"
        if isinstance(result, Exception):
            return FetchOutcome(url_full, 1, None, None, None, f"{type(result).__name__}: {result}")
        status, body = result[0], result[1]
        received = result[2] if len(result) > 2 else utc_now()   # tests can pin the receipt time
        return FetchOutcome(url_full, 1, status, body, received)

    fetcher.calls = calls
    return fetcher


def ok_responder(mutate=None):
    """Returns the synthetic response for the requested coordinates (optionally mutated by `mutate`)."""
    def responder(call_no, params):
        payload = build_response(params["latitude"], params["longitude"])
        if mutate:
            mutate(payload)
        return 200, to_bytes(payload)
    return responder


class MockServer:
    """Local HTTP server standing in for api.open-meteo.com (tests only)."""

    def __init__(self, responder):
        self.requests: list[dict] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
                outer.requests.append(q)
                status, body = responder(len(outer.requests), q)
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.httpd = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}/v1/forecast"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


def deep(payload: dict) -> dict:
    return copy.deepcopy(payload)


def build_archive_response(lat: float, lon: float, start: date, end: date, variables=HOURLY_VARIABLES,
                           last_valid: datetime | None = None, elevation: float = 483.0, **overrides) -> dict:
    """Archive-endpoint response (SYNTHETIC): constant values so daily aggregates are known exactly.
    temp 8.0 C, RH 70, wind 2.0, rain 0.5 mm/h (12 mm/day), SW 100 (2400 Wh/m2/day), ET0 0.1 mm/h (2.4 mm/day)."""
    values = {"temperature_2m": 8.0, "relative_humidity_2m": 70.0, "wind_speed_10m": 2.0, "precipitation": 0.5,
              "shortwave_radiation": 100.0, "et0_fao_evapotranspiration": 0.1, "soil_moisture_0_to_7cm": 0.27,
              "soil_moisture_7_to_28cm": 0.26, "soil_moisture_28_to_100cm": 0.25}
    values.update(overrides)
    times, cols = [], {v: [] for v in variables}
    t = datetime(start.year, start.month, start.day, tzinfo=UTC)
    stop = datetime(end.year, end.month, end.day, 23, tzinfo=UTC)
    while t <= stop:
        times.append(t.strftime("%Y-%m-%dT%H:%M"))
        for v in variables:
            cols[v].append(None if (last_valid is not None and t > last_valid) else values[v])
        t += timedelta(hours=1)
    return {"_synthetic": True, "latitude": round(lat, 4), "longitude": round(lon, 4), "utc_offset_seconds": 0,
            "timezone": "GMT", "elevation": elevation, "hourly": {"time": times, **cols}}


def archive_or_forecast_responder(archive_kwargs=None, forecast_start=None):
    """One responder for both endpoints (archive requests carry start_date/end_date)."""
    archive_kwargs = archive_kwargs or {}

    def responder(call_no, params):
        lat, lon = float(params["latitude"]), float(params["longitude"])
        if "start_date" in params:
            variables = tuple(params["hourly"].split(","))
            kw = archive_kwargs(params) if callable(archive_kwargs) else archive_kwargs
            return 200, to_bytes(build_archive_response(
                lat, lon, date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"]),
                variables, **kw))
        return 200, to_bytes(build_response(lat, lon, start=forecast_start))
    return responder
