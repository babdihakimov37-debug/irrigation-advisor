"""Automatic operation: jobs run at their minutes, catch up once on start, recover failures, survive errors."""
import threading
from datetime import datetime, timedelta, timezone

from helpers import build_response, make_fetcher, ok_responder, to_bytes
from irrigation import collector, scheduler
from irrigation.config import Settings

UTC = timezone.utc


def at(h, m, s=0, d=16):
    return datetime(2026, 11, d, h, m, s, tzinfo=UTC)


def test_next_at_minutes_is_strictly_after_now():
    assert scheduler.next_at_minutes(at(12, 3), (5,)) == at(12, 5)
    assert scheduler.next_at_minutes(at(12, 5), (5,)) == at(13, 5)
    assert scheduler.next_at_minutes(at(12, 5, 30), (20, 35)) == at(12, 20)
    assert scheduler.next_at_minutes(at(12, 36), (20, 35)) == at(13, 20)
    assert scheduler.next_at_minutes(at(23, 40), (5,)) == at(0, 5, d=17)


def test_next_daily():
    assert scheduler.next_daily(at(6, 59), 7, 0) == at(7, 0)
    assert scheduler.next_daily(at(7, 0), 7, 0) == at(7, 0, d=17)
    assert scheduler.next_daily(at(23, 0), 7, 0) == at(7, 0, d=17)


def test_default_entries_cover_collect_recover_archive_advise():
    names = {e.name: e for e in scheduler.default_entries()}
    assert set(names) == {"collect", "recover", "archive", "advise-am", "advise-cutoff"}
    assert names["archive"].due(at(8, 0)) == at(7, 0, d=17)               # 12:00 Asia/Tashkent daily
    assert names["advise-cutoff"].due(at(12, 0)) == at(13, 10)            # just after the 18:00 Tashkent cutoff


def test_run_forever_orders_jobs_by_time_and_catches_up_once(monkeypatch):
    clock = {"now": at(12, 3)}
    log = []

    class FakeStop(threading.Event):
        def wait(self, timeout=None):
            clock["now"] += timedelta(minutes=timeout / 60 if timeout and timeout < 60 else 30)
            return self.is_set()

    stop = FakeStop()

    def make(name):
        def action(settings, when):
            log.append((name, when))
            if len(log) >= 5:
                stop.set()
        return action

    entries = [scheduler.Entry("collect", lambda n: scheduler.next_at_minutes(n, (5,)), make("collect")),
               scheduler.Entry("recover", lambda n: scheduler.next_at_minutes(n, (20, 35)), make("recover"))]
    monkeypatch.setattr(scheduler, "run_once_safe", lambda s, slot: log.append(("catchup", slot)))
    scheduler.run_forever(Settings(), stop, run_now=True, now_fn=lambda: clock["now"], entries=entries)
    assert log[0] == ("catchup", at(11, 5))
    assert log[1:5] == [("collect", at(12, 5)), ("recover", at(12, 20)), ("recover", at(12, 35)), ("collect", at(13, 5))]


def test_a_failing_job_never_kills_the_service(caplog):
    s = Settings(database_url="postgresql://x:y@127.0.0.1:1/none?connect_timeout=1")
    scheduler.run_once_safe(s, at(12, 5))
    assert "job collect failed" in caplog.text


def test_recover_collects_only_sites_that_failed(conn, settings):
    slot = at(12, 5)
    broken = {"Samarkand"}
    def first(n, p):
        return (500, b'{"error":true}') if (p["latitude"], p["longitude"]) == (39.65, 66.96) else (200, to_bytes(build_response(p["latitude"], p["longitude"])))
    collector.collect_all(conn, settings, slot, fetcher=make_fetcher(first), sleep=lambda s: None)
    f = make_fetcher(ok_responder())
    res = collector.collect_missing(conn, settings, at(12, 0), now=at(12, 20), fetcher=f)
    assert [r.site for r in res] == ["Samarkand"] and res[0].status == "ok" and len(f.calls) == 1
    assert collector.collect_missing(conn, settings, at(12, 0), now=at(12, 35), fetcher=f) == []   # nothing left to do
    stored = conn.execute("SELECT count(*) AS n FROM collection_runs WHERE status IN ('ok','partial')").fetchone()["n"]
    failed = conn.execute("SELECT count(*) AS n FROM collection_runs WHERE status='failed'").fetchone()["n"]
    assert (stored, failed) == (4, 1)                                       # the failed attempt stays logged
