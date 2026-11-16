"""Validation of an Open-Meteo hourly forecast response.

Two levels:
* structural problems (no 'hourly', length mismatch, unparsable/duplicate times, wrong time zone,
  grid cell far from the requested site, API error body) -> ResponseValidationError -> run is 'failed'
  and NOTHING is written to hourly_forecasts;
* value problems (non-numeric, out of physical range) -> that single value is rejected (stored as NULL),
  logged in data_quality_issues, and the run becomes 'partial'. No imputation is ever done.

Missing values (JSON null) are stored as NULL and counted, not treated as errors.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping, Sequence

from .timeutil import parse_api_time


@dataclass(frozen=True)
class Rule:
    low: float
    high: float
    unit: str


# Physical plausibility limits (hourly values). Mirrored by CHECK constraints in migrations/001_init.sql.
RULES: dict[str, Rule] = {
    "temperature_2m": Rule(-60.0, 60.0, "°C"),
    "relative_humidity_2m": Rule(0.0, 100.0, "%"),
    "wind_speed_10m": Rule(0.0, 100.0, "m/s"),
    "precipitation": Rule(0.0, 500.0, "mm"),
    "shortwave_radiation": Rule(0.0, 1500.0, "W/m²"),
    "et0_fao_evapotranspiration": Rule(0.0, 5.0, "mm"),
    "soil_moisture_0_to_7cm": Rule(0.0, 1.0, "m³/m³"),
    "soil_moisture_7_to_28cm": Rule(0.0, 1.0, "m³/m³"),
    "soil_moisture_28_to_100cm": Rule(0.0, 1.0, "m³/m³"),
}
HOURLY_VARIABLES: tuple[str, ...] = tuple(RULES)
MAX_GRID_OFFSET_DEG = 1.0  # sanity bound between requested coordinates and returned grid cell


class ResponseValidationError(Exception):
    """The response as a whole is unusable (structural problem)."""


@dataclass(frozen=True)
class Issue:
    issue_type: str  # out_of_range | non_numeric | all_null_variable | structural | http_error | network_error
    variable: str | None
    valid_time_utc: datetime | None
    value: str | None
    detail: str
    rejected: bool


@dataclass
class ValidatedResponse:
    grid_latitude: float
    grid_longitude: float
    elevation_m: float | None
    rows: list[dict[str, Any]]
    issues: list[Issue] = field(default_factory=list)
    n_missing: int = 0
    n_rejected: int = 0

    @property
    def status(self) -> str:
        return "partial" if self.issues else "ok"


def _number(value: Any) -> tuple[float | None, str | None]:
    """Return (number, problem). problem is None for valid numbers and for JSON null."""
    if value is None:
        return None, None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None, "non_numeric"
    f = float(value)
    if math.isnan(f) or math.isinf(f):
        return None, "non_numeric"
    return f, None


def _coord(payload: Mapping[str, Any], key: str, lo: float, hi: float) -> float:
    value, problem = _number(payload.get(key))
    if value is None or problem or not (lo <= value <= hi):
        raise ResponseValidationError(f"'{key}' missing or outside {lo}..{hi}: {payload.get(key)!r}")
    return value


def validate_response(
    payload: Any,
    variables: Sequence[str] = HOURLY_VARIABLES,
    expected_lat: float | None = None,
    expected_lon: float | None = None,
) -> ValidatedResponse:
    if not isinstance(payload, dict):
        raise ResponseValidationError("response is not a JSON object")
    if payload.get("error"):
        raise ResponseValidationError(f"API reported an error: {payload.get('reason', 'no reason given')}")

    lat = _coord(payload, "latitude", -90, 90)
    lon = _coord(payload, "longitude", -180, 180)
    if expected_lat is not None and abs(lat - expected_lat) > MAX_GRID_OFFSET_DEG:
        raise ResponseValidationError(f"grid latitude {lat} too far from requested {expected_lat}")
    if expected_lon is not None and abs(lon - expected_lon) > MAX_GRID_OFFSET_DEG:
        raise ResponseValidationError(f"grid longitude {lon} too far from requested {expected_lon}")
    elevation, _ = _number(payload.get("elevation"))

    offset, _ = _number(payload.get("utc_offset_seconds"))
    if offset is not None and offset != 0:
        raise ResponseValidationError(f"expected UTC times (utc_offset_seconds=0), got {offset}")

    hourly = payload.get("hourly")
    if not isinstance(hourly, dict):
        raise ResponseValidationError("'hourly' block missing")
    times_raw = hourly.get("time")
    if not isinstance(times_raw, list) or not times_raw:
        raise ResponseValidationError("'hourly.time' missing or empty")

    try:
        times = [parse_api_time(t) for t in times_raw]
    except (ValueError, TypeError) as exc:
        raise ResponseValidationError(f"unparsable timestamp in hourly.time: {exc}") from exc
    if any(t.minute or t.second for t in times):
        raise ResponseValidationError("hourly.time contains non-hourly timestamps")
    if any(b <= a for a, b in zip(times, times[1:])):
        raise ResponseValidationError("hourly.time is not strictly increasing (duplicates or disorder)")

    for var in variables:
        if var not in hourly:
            raise ResponseValidationError(f"requested variable '{var}' missing from response")
        if not isinstance(hourly[var], list) or len(hourly[var]) != len(times):
            raise ResponseValidationError(
                f"variable '{var}' has length "
                f"{len(hourly[var]) if isinstance(hourly[var], list) else 'n/a'}, expected {len(times)}"
            )

    rows: list[dict[str, Any]] = [{"valid_time_utc": t} for t in times]
    issues: list[Issue] = []
    n_missing = 0
    n_rejected = 0

    for var in variables:
        rule = RULES[var]
        null_count = 0
        for row, t, raw in zip(rows, times, hourly[var]):
            number, problem = _number(raw)
            if raw is None:
                null_count += 1
                n_missing += 1
                row[var] = None
            elif problem:
                n_rejected += 1
                row[var] = None
                issues.append(Issue("non_numeric", var, t, repr(raw), "value is not a finite number", True))
            elif not (rule.low <= number <= rule.high):
                n_rejected += 1
                row[var] = None
                issues.append(
                    Issue("out_of_range", var, t, repr(number),
                          f"outside plausible range {rule.low}..{rule.high} {rule.unit}", True)
                )
            else:
                row[var] = number
        if null_count == len(times):
            issues.append(
                Issue("all_null_variable", var, None, None,
                      "all hourly values are null (the selected model may not provide this variable)", False)
            )

    return ValidatedResponse(lat, lon, elevation, rows, issues, n_missing, n_rejected)
