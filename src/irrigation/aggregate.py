"""Hourly -> local-day aggregation, shared by forecast features and later-version estimates.

Convention (same as the provider's own daily values): local day D = the 24 hourly timestamps labelled
00:00 ... 23:00 Asia/Tashkent, i.e. UTC [D-1 19:00, D 19:00). A day with 22 or 23 valid hours is allowed
(proposal rule R0); its sums are gap-scaled (mean of valid hours x 24) and n_valid is always stored.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Mapping

from .timeutil import local_day_bounds_utc

MIN_VALID_HOURS = 22
SOIL_VARS = ("soil_moisture_0_to_7cm", "soil_moisture_7_to_28cm", "soil_moisture_28_to_100cm")
Hours = Mapping[datetime, Mapping[str, "float | None"]]


def day_hours_utc(d: date) -> list[datetime]:
    start, _ = local_day_bounds_utc(d)
    return [start + timedelta(hours=i) for i in range(24)]


@dataclass
class DayAggregate:
    day: date
    n_valid: dict[str, int] = field(default_factory=dict)
    temp_mean: float | None = None
    temp_max: float | None = None
    temp_min: float | None = None
    rh_mean: float | None = None
    wind_mean: float | None = None
    precip_sum: float | None = None
    shortwave_sum: float | None = None
    et0_sum: float | None = None

    def complete(self, variables: tuple[str, ...], minimum: int = MIN_VALID_HOURS) -> bool:
        return all(self.n_valid.get(v, 0) >= minimum for v in variables)


def _values(hours: Hours, times: list[datetime], var: str) -> list[float]:
    out = []
    for t in times:
        row = hours.get(t)
        v = None if row is None else row.get(var)
        if v is not None:
            out.append(float(v))
    return out


def aggregate_day(hours: Hours, d: date) -> DayAggregate:
    times = day_hours_utc(d)
    agg = DayAggregate(d)
    series = {v: _values(hours, times, v) for v in (
        "temperature_2m", "relative_humidity_2m", "wind_speed_10m", "precipitation",
        "shortwave_radiation", "et0_fao_evapotranspiration")}
    agg.n_valid = {k: len(v) for k, v in series.items()}
    def mean(v):
        return sum(v) / len(v) if v else None

    def scaled_sum(v):
        return mean(v) * 24 if v else None

    t = series["temperature_2m"]
    agg.temp_mean, agg.temp_max, agg.temp_min = mean(t), (max(t) if t else None), (min(t) if t else None)
    agg.rh_mean = mean(series["relative_humidity_2m"])
    agg.wind_mean = mean(series["wind_speed_10m"])
    agg.precip_sum = scaled_sum(series["precipitation"])
    agg.shortwave_sum = scaled_sum(series["shortwave_radiation"])
    agg.et0_sum = scaled_sum(series["et0_fao_evapotranspiration"])
    return agg


def soil_at(hours: Hours, when: datetime) -> tuple[float | None, float | None, float | None]:
    """Soil moisture of the three layers at one instant (e.g. the 18:00 local cutoff = 13:00 UTC)."""
    row = hours.get(when) or {}
    return tuple(row.get(v) for v in SOIL_VARS)  # type: ignore[return-value]
