"""Automatic collection loop: runs at hh:05, catches up once at start, survives errors, stops on request."""
import threading
from datetime import datetime, timedelta, timezone

from irrigation import scheduler
from irrigation.config import Settings

UTC = timezone.utc


def test_run_forever_collects_current_slot_then_each_following_slot(monkeypatch):
    clock = {"now": datetime(2026, 11, 16, 12, 3, tzinfo=UTC)}
    slots = []

    class FakeStop(threading.Event):
        def wait(self, timeout=None):          # advance the fake clock instead of sleeping
            clock["now"] += timedelta(minutes=30)
            return self.is_set()

    stop = FakeStop()

    def fake_once(settings, slot):
        slots.append(slot)
        if len(slots) == 3:
            stop.set()

    monkeypatch.setattr(scheduler, "run_once_safe", fake_once)
    scheduler.run_forever(Settings(), stop, run_now=True, now_fn=lambda: clock["now"])
    assert slots == [datetime(2026, 11, 16, 11, 5, tzinfo=UTC),      # catch-up of the slot we are in
                     datetime(2026, 11, 16, 12, 5, tzinfo=UTC),
                     datetime(2026, 11, 16, 13, 5, tzinfo=UTC)]


def test_a_failing_round_never_kills_the_service(caplog):
    # unreachable database -> exception inside the round must be logged, not raised
    s = Settings(database_url="postgresql://x:y@127.0.0.1:1/none?connect_timeout=1")
    scheduler.run_once_safe(s, datetime(2026, 11, 16, 12, 5, tzinfo=UTC))
    assert "collection round failed" in caplog.text
