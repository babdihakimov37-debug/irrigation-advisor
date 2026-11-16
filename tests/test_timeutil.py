"""Unit tests: UTC <-> Asia/Tashkent conversion, day boundaries and collection-slot arithmetic."""
from datetime import date, datetime, timezone

import pytest

from irrigation.timeutil import (current_slot, ensure_utc, floor_minute, local_date, local_day_bounds_utc,
                                 next_slot, parse_api_time, to_local)

UTC = timezone.utc


def test_tashkent_is_utc_plus_5():
    assert to_local(datetime(2026, 11, 16, 12, 0, tzinfo=UTC)).hour == 17


def test_local_day_boundary_23_00_and_00_00():  # proposal test T3
    assert local_date(datetime(2026, 11, 16, 18, 59, tzinfo=UTC)) == date(2026, 11, 16)   # 23:59 local
    assert local_date(datetime(2026, 11, 16, 19, 0, tzinfo=UTC)) == date(2026, 11, 17)    # 00:00 local


def test_local_day_bounds_are_24h_in_utc():
    start, end = local_day_bounds_utc(date(2026, 11, 17))
    assert start == datetime(2026, 11, 16, 19, 0, tzinfo=UTC) and (end - start).total_seconds() == 86400


def test_parse_api_time_is_utc_and_naive_rejected_elsewhere():
    assert parse_api_time("2026-11-15T07:00") == datetime(2026, 11, 15, 7, 0, tzinfo=UTC)
    with pytest.raises(ValueError):
        ensure_utc(datetime(2026, 11, 15, 7, 0))
    with pytest.raises(ValueError):
        parse_api_time(12345)  # type: ignore[arg-type]


def test_slot_arithmetic():
    now = datetime(2026, 11, 16, 12, 3, 30, tzinfo=UTC)
    assert current_slot(now) == datetime(2026, 11, 16, 11, 5, tzinfo=UTC)
    assert next_slot(now) == datetime(2026, 11, 16, 12, 5, tzinfo=UTC)
    exactly = datetime(2026, 11, 16, 12, 5, tzinfo=UTC)
    assert current_slot(exactly) == exactly and next_slot(exactly) == datetime(2026, 11, 16, 13, 5, tzinfo=UTC)
    assert floor_minute(datetime(2026, 11, 16, 12, 5, 59, 999, tzinfo=UTC)) == exactly
