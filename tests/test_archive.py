"""Later-version retrieval (archive endpoint): estimates, pending days, idempotence, immutability, failures."""
from datetime import date, datetime, timezone

import psycopg
import pytest

from helpers import archive_or_forecast_responder, make_fetcher, to_bytes
from irrigation import archive, repository
from irrigation.study import load_study

UTC = timezone.utc
STUDY = load_study()
NOW = datetime(2026, 11, 19, 7, 0, tzinfo=UTC)          # 12:00 Tashkent on 19 Nov -> pending days 16, 17, 18


def later(conn, model="best_match"):
    return conn.execute(
        "SELECT s.name, l.* FROM later_estimates l JOIN sites s USING (site_id) WHERE source_model=%s "
        "ORDER BY s.site_id, l.target_date", (model,)).fetchall()


def test_pending_days_start_at_study_start_and_end_yesterday(conn):
    sid = conn.execute("SELECT site_id FROM sites WHERE name='Fergana'").fetchone()["site_id"]
    assert archive.pending_dates(conn, sid, "best_match", date(2026, 11, 19), STUDY, 10) == [
        date(2026, 11, 16), date(2026, 11, 17), date(2026, 11, 18)]
    assert archive.pending_dates(conn, sid, "best_match", date(2026, 11, 16), STUDY, 10) == []   # nothing before start


def test_complete_days_become_estimates_with_known_values(conn, settings):
    f = make_fetcher(archive_or_forecast_responder(), )
    res = archive.collect_later(conn, settings, STUDY, NOW, models=("best_match",), fetcher=f)
    assert [r.status for r in res] == ["ok"] * 4
    rows = later(conn)
    assert len(rows) == 12 and {r["target_date"] for r in rows} == {date(2026, 11, 16), date(2026, 11, 17), date(2026, 11, 18)}
    r = rows[0]
    assert r["et0_mm_day"] == pytest.approx(2.4) and r["temp_mean_c"] == pytest.approx(8.0)
    assert r["precip_mm"] == pytest.approx(12.0) and r["shortwave_sum_whm2"] == pytest.approx(2400.0)
    assert (r["sm_0_7_cutoff"], r["sm_7_28_cutoff"], r["sm_28_100_cutoff"]) == (0.27, 0.26, 0.25)
    assert r["n_valid_hours_et0"] == 24 and r["retrieved_at_utc"] is not None
    p = f.calls[0]                                                      # request: whole UTC days D-1 .. D
    assert p["start_date"] == "2026-11-15" and p["end_date"] == "2026-11-18" and p["timezone"] == "UTC"
    assert p["models"] == "best_match"
    run = repository.get_run(conn, r["run_id"])
    assert run["endpoint"] == "archive" and run["status"] == "ok" and "3 new" in run["note"]


def test_era5_land_uses_only_et0_and_temperature(conn, settings):
    f = make_fetcher(archive_or_forecast_responder())
    archive.collect_later(conn, settings, STUDY, NOW, models=("era5_land",), fetcher=f)
    assert set(f.calls[0]["hourly"].split(",")) == {"temperature_2m", "et0_fao_evapotranspiration"}
    rows = later(conn, "era5_land")
    assert len(rows) == 12 and rows[0]["precip_mm"] is None and rows[0]["et0_mm_day"] == pytest.approx(2.4)
    run = repository.get_run(conn, rows[0]["run_id"])
    assert "ERA5" in run["attribution"] and run["model"] == "era5_land"


def test_incomplete_recent_day_stays_pending_then_completes_next_day(conn, settings):
    # archive only has data until 06:00 UTC on 18 Nov -> local day 18 (ends 19:00 UTC on 18 Nov) is incomplete
    stale = lambda params: {"last_valid": datetime(2026, 11, 18, 6, 0, tzinfo=UTC)}
    archive.collect_later(conn, settings, STUDY, NOW, models=("best_match",),
                          fetcher=make_fetcher(archive_or_forecast_responder(stale)))
    assert {r["target_date"] for r in later(conn)} == {date(2026, 11, 16), date(2026, 11, 17)}
    run = conn.execute("SELECT note FROM collection_runs WHERE endpoint='archive' ORDER BY run_id LIMIT 1").fetchone()
    assert "pending" in run["note"] and "2026-11-18" in run["note"]

    # next day: data are complete -> only the missing day is added, existing estimates are not duplicated
    f2 = make_fetcher(archive_or_forecast_responder())
    archive.collect_later(conn, settings, STUDY, datetime(2026, 11, 20, 7, 0, tzinfo=UTC), models=("best_match",), fetcher=f2)
    assert len(later(conn)) == 16                                       # 8 old + days 18 and 19 for 4 sites
    d18 = [r for r in later(conn) if r["target_date"] == date(2026, 11, 18)]
    assert len(d18) == 4 and f2.calls[0]["start_date"] == "2026-11-17" and f2.calls[0]["end_date"] == "2026-11-19"


def test_nothing_pending_means_no_api_call(conn, settings):
    archive.collect_later(conn, settings, STUDY, NOW, models=("best_match",), fetcher=make_fetcher(archive_or_forecast_responder()))
    f = make_fetcher(archive_or_forecast_responder())
    res = archive.collect_later(conn, settings, STUDY, datetime(2026, 11, 19, 8, 0, tzinfo=UTC), models=("best_match",), fetcher=f)
    assert all(r.status == "skipped" for r in res) and f.calls == []


def test_same_slot_twice_is_idempotent(conn, settings):
    stale = lambda params: {"last_valid": datetime(2026, 11, 17, 3, 0, tzinfo=UTC)}      # nothing completes
    f = make_fetcher(archive_or_forecast_responder(stale))
    archive.collect_later(conn, settings, STUDY, NOW, models=("best_match",), fetcher=f)
    again = archive.collect_later(conn, settings, STUDY, NOW, models=("best_match",), fetcher=f)
    assert all(r.status == "duplicate" for r in again) and len(f.calls) == 4


def test_later_estimates_are_immutable(conn, settings):
    archive.collect_later(conn, settings, STUDY, NOW, models=("best_match",), fetcher=make_fetcher(archive_or_forecast_responder()))
    with pytest.raises(psycopg.Error, match="append-only"):
        conn.execute("UPDATE later_estimates SET et0_mm_day = 0")
    with pytest.raises(psycopg.Error, match="append-only"):
        conn.execute("DELETE FROM later_estimates")
    with pytest.raises(psycopg.Error, match="append-only"):
        conn.execute("UPDATE hourly_archive SET temperature_2m = 0")


def test_archive_http_error_is_logged_and_changes_nothing(conn, settings):
    res = archive.collect_later(conn, settings, STUDY, NOW, models=("best_match",),
                                fetcher=make_fetcher(lambda n, p: (500, b'{"error":true,"reason":"down"}')))
    assert all(r.status == "failed" for r in res) and later(conn) == []
    assert conn.execute("SELECT count(*) AS n FROM collection_runs WHERE endpoint='archive' AND status='failed'").fetchone()["n"] == 4


def test_invalid_archive_values_are_rejected_not_stored(conn, settings):
    bad = lambda params: {"relative_humidity_2m": 140.0}
    res = archive.collect_later(conn, settings, STUDY, NOW, models=("best_match",),
                                fetcher=make_fetcher(archive_or_forecast_responder(bad)))
    assert res[0].status == "partial" and res[0].n_issues > 0
    assert later(conn)[0]["rh_mean_pct"] is None                       # rejected values never enter an estimate


def test_unknown_archive_model_rejected(conn, settings):
    with pytest.raises(ValueError, match="unknown archive model"):
        archive.collect_later(conn, settings, STUDY, NOW, models=("gfs",), fetcher=make_fetcher(archive_or_forecast_responder()))
