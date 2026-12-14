"""Objective O2: an offline rebuild from raw files + manifest reproduces the table checksums."""
import gzip
from datetime import datetime, timedelta, timezone

import pytest

from helpers import archive_or_forecast_responder, make_fetcher
from irrigation import archive, collector, rebuild
from irrigation.rawstore import manifest_entries
from irrigation.study import load_study

UTC = timezone.utc


def populate(conn, settings):
    f = make_fetcher(archive_or_forecast_responder())
    for hour in (10, 11, 12):                                                   # three hourly snapshots, all sites
        collector.collect_all(conn, settings, datetime(2026, 11, 18, hour, 5, tzinfo=UTC), fetcher=f)
    archive.collect_later(conn, settings, load_study(), datetime(2026, 11, 19, 7, 0, tzinfo=UTC),
                          models=("best_match", "era5"), fetcher=f)


def test_manifest_carries_everything_needed_to_rebuild(conn, settings):
    populate(conn, settings)
    entries = manifest_entries(settings.raw_dir)
    assert len(entries) == 12 + 8                                              # 12 forecast + 4 best_match + 4 era5
    meta = entries[0]["meta"]
    for key in ("endpoint", "model", "received_at_utc", "request_url", "params", "http_status", "attempts", "code_version"):
        assert key in meta


def test_rebuild_reproduces_checksums(conn, settings, make_conn):
    populate(conn, settings)
    original = rebuild.table_checksums(conn)
    assert original["hourly_forecasts"][0] == 12 * 96 and original["later_estimates"][0] == 24

    fresh = make_conn()
    summary = rebuild.rebuild_from_raw(fresh, settings.raw_dir)
    assert summary.replayed == 20 and not summary.corrupt and not summary.failed
    assert rebuild.table_checksums(fresh) == original


def test_rebuild_is_idempotent(conn, settings, make_conn):
    populate(conn, settings)
    fresh = make_conn()
    rebuild.rebuild_from_raw(fresh, settings.raw_dir)
    before = rebuild.table_checksums(fresh)
    again = rebuild.rebuild_from_raw(fresh, settings.raw_dir)
    assert again.replayed == 0 and again.duplicates == 20 and rebuild.table_checksums(fresh) == before


def test_checksum_changes_when_data_change(conn, settings):
    populate(conn, settings)
    a = rebuild.table_checksums(conn)
    f = make_fetcher(archive_or_forecast_responder())
    collector.collect_all(conn, settings, datetime(2026, 11, 18, 13, 5, tzinfo=UTC), fetcher=f)
    assert rebuild.table_checksums(conn)["hourly_forecasts"] != a["hourly_forecasts"]


def test_tampered_raw_file_is_detected_and_not_replayed(conn, settings, make_conn):
    populate(conn, settings)
    victim = manifest_entries(settings.raw_dir)[0]["path"]
    with gzip.open(settings.raw_dir / victim, "wb") as fh:
        fh.write(b'{"tampered": true}')
    fresh = make_conn()
    summary = rebuild.rebuild_from_raw(fresh, settings.raw_dir)
    assert summary.corrupt == [victim] and summary.replayed == 19


def test_failed_http_responses_are_not_replayed(conn, settings, make_conn):
    collector.collect_all(conn, settings, datetime(2026, 11, 18, 10, 5, tzinfo=UTC),
                          fetcher=make_fetcher(lambda n, p: (500, b'{"error":true}')))
    fresh = make_conn()
    summary = rebuild.rebuild_from_raw(fresh, settings.raw_dir)
    assert summary.replayed == 0 and summary.skipped == 4


def test_failed_requests_survive_a_rebuild(conn, settings, make_conn):
    """O1/O2 (fixed 2026-12-11): HTTP errors and network failures are logged runs after a rebuild too."""
    from irrigation.openmeteo import FetchOutcome
    slot = datetime(2026, 11, 18, 10, 5, tzinfo=UTC)
    collector.collect_all(conn, settings, slot, fetcher=make_fetcher(lambda n, p: (500, b'{"error":true}')))

    def timeout(url, params, settings, sleep=None):
        return FetchOutcome(body=None, status_code=None, attempts=3, received_at=None, request_url=url,
                            error="ReadTimeout")
    collector.collect_all(conn, settings, slot.replace(hour=11), fetcher=timeout)
    fresh = make_conn()
    summary = rebuild.rebuild_from_raw(fresh, settings.raw_dir)
    assert summary.replayed == 0 and summary.failures_logged == 8
    rows = fresh.execute("SELECT status, http_status FROM collection_runs ORDER BY requested_at_utc").fetchall()
    assert [r["status"] for r in rows] == ["failed"] * 8
    assert [r["http_status"] for r in rows] == [500] * 4 + [None] * 4
    assert rebuild.rebuild_from_raw(fresh, settings.raw_dir).failures_logged == 0     # idempotent
