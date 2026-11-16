"""UTC <-> Asia/Tashkent helpers and collection-slot arithmetic.

Everything is stored in UTC. Tashkent is UTC+5 all year (no daylight saving), but
conversions go through zoneinfo so the rule is explicit and testable.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

TASHKENT = ZoneInfo("Asia/Tashkent")
UTC = timezone.utc
COLLECTION_MINUTE = 5  # collector runs at minute 05 of every hour


def utc_now() -> datetime:
    return datetime.now(UTC)


def ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        raise ValueError("naive datetime not allowed; timestamps must be timezone-aware")
    return dt.astimezone(UTC)


def floor_minute(dt: datetime) -> datetime:
    return ensure_utc(dt).replace(second=0, microsecond=0)


def to_local(dt: datetime) -> datetime:
    return ensure_utc(dt).astimezone(TASHKENT)


def local_date(dt: datetime) -> date:
    """Local (Asia/Tashkent) calendar day of a UTC instant."""
    return to_local(dt).date()


def local_day_bounds_utc(d: date) -> tuple[datetime, datetime]:
    """[start, end) of a local calendar day expressed in UTC."""
    start = datetime.combine(d, time(0, 0), tzinfo=TASHKENT).astimezone(UTC)
    end = datetime.combine(d + timedelta(days=1), time(0, 0), tzinfo=TASHKENT).astimezone(UTC)
    return start, end


def parse_api_time(text: str) -> datetime:
    """Parse an Open-Meteo hourly timestamp. We request timezone=UTC, so naive text means UTC."""
    if not isinstance(text, str):
        raise ValueError(f"timestamp must be a string, got {type(text).__name__}")
    s = text.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def current_slot(now: datetime, minute: int = COLLECTION_MINUTE) -> datetime:
    """Most recent scheduled slot (hh:05) that is <= now."""
    now = ensure_utc(now)
    slot = now.replace(minute=minute, second=0, microsecond=0)
    if slot > now:
        slot -= timedelta(hours=1)
    return slot


def next_slot(now: datetime, minute: int = COLLECTION_MINUTE) -> datetime:
    """First scheduled slot (hh:05) strictly after now."""
    now = ensure_utc(now)
    slot = now.replace(minute=minute, second=0, microsecond=0)
    if slot <= now:
        slot += timedelta(hours=1)
    return slot
