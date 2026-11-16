"""Unit tests: local-day aggregation conventions (proposal test T3 boundaries, gap scaling)."""
from datetime import date, datetime, timedelta, timezone

from irrigation.aggregate import MIN_VALID_HOURS, aggregate_day, day_hours_utc, soil_at

UTC = timezone.utc


def hours_for(d, **const):
    return {t: dict(const) for t in day_hours_utc(d)}


def test_local_day_is_24_hours_starting_at_local_midnight():
    hrs = day_hours_utc(date(2026, 11, 17))
    assert len(hrs) == 24 and hrs[0] == datetime(2026, 11, 16, 19, 0, tzinfo=UTC)   # 00:00 Tashkent
    assert hrs[-1] == datetime(2026, 11, 17, 18, 0, tzinfo=UTC)                     # 23:00 Tashkent


def test_hour_just_outside_the_local_day_is_not_counted():
    d = date(2026, 11, 17)
    hours = hours_for(d, et0_fao_evapotranspiration=0.1)
    hours[datetime(2026, 11, 16, 18, 0, tzinfo=UTC)] = {"et0_fao_evapotranspiration": 9.0}   # 23:00 local on D-1
    hours[datetime(2026, 11, 17, 19, 0, tzinfo=UTC)] = {"et0_fao_evapotranspiration": 9.0}   # 00:00 local on D+1
    agg = aggregate_day(hours, d)
    assert agg.n_valid["et0_fao_evapotranspiration"] == 24 and abs(agg.et0_sum - 2.4) < 1e-9


def test_means_max_min_and_sums():
    d = date(2026, 11, 17)
    hours = {t: {"temperature_2m": float(i), "precipitation": 0.5, "relative_humidity_2m": 60.0}
             for i, t in enumerate(day_hours_utc(d))}
    agg = aggregate_day(hours, d)
    assert agg.temp_mean == 11.5 and agg.temp_max == 23.0 and agg.temp_min == 0.0
    assert abs(agg.precip_sum - 12.0) < 1e-9 and agg.rh_mean == 60.0


def test_partial_day_is_gap_scaled_and_completeness_threshold_is_22():
    d = date(2026, 11, 17)
    hours = hours_for(d, et0_fao_evapotranspiration=0.1)
    for t in day_hours_utc(d)[:2]:
        hours[t] = {"et0_fao_evapotranspiration": None}
    agg = aggregate_day(hours, d)
    assert agg.n_valid["et0_fao_evapotranspiration"] == 22 and abs(agg.et0_sum - 2.4) < 1e-9
    assert agg.complete(("et0_fao_evapotranspiration",), MIN_VALID_HOURS)
    hours[day_hours_utc(d)[2]] = {"et0_fao_evapotranspiration": None}                # 21 valid hours
    assert not aggregate_day(hours, d).complete(("et0_fao_evapotranspiration",), MIN_VALID_HOURS)


def test_empty_day_has_no_values():
    agg = aggregate_day({}, date(2026, 11, 17))
    assert agg.et0_sum is None and agg.temp_mean is None and agg.n_valid["precipitation"] == 0


def test_soil_at_instant():
    when = datetime(2026, 11, 16, 13, 0, tzinfo=UTC)
    hours = {when: {"soil_moisture_0_to_7cm": 0.3, "soil_moisture_7_to_28cm": 0.2, "soil_moisture_28_to_100cm": None}}
    assert soil_at(hours, when) == (0.3, 0.2, None) and soil_at(hours, when + timedelta(hours=1)) == (None, None, None)
