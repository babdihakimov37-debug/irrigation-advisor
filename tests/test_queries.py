"""Checkpoint 2 monitoring queries S1, S2, S6 and data-target progress on constructed (synthetic) data."""
from datetime import date, datetime, timedelta, timezone

import pytest

from helpers import build_response, make_fetcher, ok_responder, to_bytes
from irrigation import collector, queries
from irrigation.study import load_study

UTC = timezone.utc
STUDY = load_study()
START = datetime(2026, 11, 15, 0, 0, tzinfo=UTC)          # fixture covers UTC 15 Nov 00:00 .. 18 Nov 23:00


def fergana(conn):
    return conn.execute("SELECT * FROM sites WHERE name='Fergana'").fetchone()


def snap(conn, settings, slot, mutate=None, received=None, ok=True):
    def responder(n, p):
        payload = build_response(p["latitude"], p["longitude"], start=START)
        if mutate:
            mutate(payload)
        return (200, to_bytes(payload), received) if received else (200, to_bytes(payload))
    f = make_fetcher(responder if ok else (lambda n, p: (500, b'{"error":true}')))
    return collector.collect_site(conn, fergana(conn), settings, slot, f, sleep=lambda s: None)


def rows(conn, settings, qid, **kw):
    return [r for r in queries.run_query(conn, qid, STUDY, settings, **kw) if r.get("site", "Fergana") == "Fergana"]


def test_s1_counts_hours_with_a_stored_snapshot_per_local_day(conn, settings):
    # local day 18 Nov = UTC 17 Nov 19:00 .. 18 Nov 18:00 ; 3 good snapshots (one hour has a failure then a retry)
    snap(conn, settings, datetime(2026, 11, 17, 19, 5, tzinfo=UTC))
    snap(conn, settings, datetime(2026, 11, 17, 20, 5, tzinfo=UTC), ok=False)                 # failed attempt
    snap(conn, settings, datetime(2026, 11, 17, 20, 20, tzinfo=UTC))                          # recovered in the same hour
    snap(conn, settings, datetime(2026, 11, 17, 21, 5, tzinfo=UTC))
    r = rows(conn, settings, "S1", start=date(2026, 11, 18), end=date(2026, 11, 18))[0]
    assert (r["expected"], r["collected"], r["failed_attempts"]) == (24, 3, 1)
    assert float(r["completeness_pct"]) == pytest.approx(12.5)


def test_s1_has_a_row_per_site_and_day_even_without_data(conn, settings):
    out = queries.run_query(conn, "S1", STUDY, settings, start=date(2026, 11, 16), end=date(2026, 11, 17))
    assert len(out) == 4 * 2 and all(r["collected"] == 0 for r in out)


def test_s2_usable_when_fresh_complete_and_soil_present(conn, settings):
    snap(conn, settings, datetime(2026, 11, 15, 12, 5, tzinfo=UTC), received=datetime(2026, 11, 15, 12, 5, 20, tzinfo=UTC))
    r = rows(conn, settings, "S2", start=date(2026, 11, 16), end=date(2026, 11, 16))[0]
    assert r["usable"] is True and r["n_et0"] == 24 and r["n_soil"] == 24 and r["soil_at_cutoff"] is True
    assert float(r["age_hours"]) == pytest.approx(0.91, abs=0.01)                             # 13:00 - 12:05:20


def test_s2_uses_latest_snapshot_not_after_cutoff(conn, settings):
    a = snap(conn, settings, datetime(2026, 11, 15, 11, 5, tzinfo=UTC), received=datetime(2026, 11, 15, 11, 5, tzinfo=UTC))
    b = snap(conn, settings, datetime(2026, 11, 15, 12, 5, tzinfo=UTC), received=datetime(2026, 11, 15, 12, 5, tzinfo=UTC))
    late = snap(conn, settings, datetime(2026, 11, 15, 13, 5, tzinfo=UTC), received=datetime(2026, 11, 15, 13, 5, tzinfo=UTC))
    r = rows(conn, settings, "S2", start=date(2026, 11, 16), end=date(2026, 11, 16))[0]
    assert r["run_id"] == b.run_id and late.run_id not in (r["run_id"],)                     # leakage guard


def test_s2_stale_snapshot_is_not_usable(conn, settings):
    snap(conn, settings, datetime(2026, 11, 15, 5, 5, tzinfo=UTC), received=datetime(2026, 11, 15, 5, 5, tzinfo=UTC))
    r = rows(conn, settings, "S2", start=date(2026, 11, 16), end=date(2026, 11, 16))[0]
    assert r["run_id"] is not None and float(r["age_hours"]) > 6 and r["usable"] is False


def test_s2_missing_snapshot_is_not_usable(conn, settings):
    r = rows(conn, settings, "S2", start=date(2026, 11, 16), end=date(2026, 11, 16))[0]
    assert r["run_id"] is None and r["usable"] is False


def test_s2_missing_soil_at_cutoff_is_not_usable(conn, settings):
    def mutate(p):                                       # cutoff hour 13:00 UTC on 15 Nov is index 13
        p["hourly"]["soil_moisture_7_to_28cm"][13] = None
    snap(conn, settings, datetime(2026, 11, 15, 12, 5, tzinfo=UTC), mutate, received=datetime(2026, 11, 15, 12, 5, tzinfo=UTC))
    r = rows(conn, settings, "S2", start=date(2026, 11, 16), end=date(2026, 11, 16))[0]
    assert r["soil_at_cutoff"] is False and r["usable"] is False


def test_s2_too_few_valid_hours_is_not_usable(conn, settings):
    def mutate(p):                                       # local day 16 = UTC index 19 .. 42 ; blank 3 ET0 hours
        for i in (20, 21, 22):
            p["hourly"]["et0_fao_evapotranspiration"][i] = None
    snap(conn, settings, datetime(2026, 11, 15, 12, 5, tzinfo=UTC), mutate, received=datetime(2026, 11, 15, 12, 5, tzinfo=UTC))
    r = rows(conn, settings, "S2", start=date(2026, 11, 16), end=date(2026, 11, 16))[0]
    assert r["n_et0"] == 21 and r["usable"] is False


def test_s6_groups_rejected_values(conn, settings):
    def mutate(p):
        p["hourly"]["relative_humidity_2m"][4] = 130
        p["hourly"]["relative_humidity_2m"][5] = 140
        p["hourly"]["precipitation"][6] = -1
    snap(conn, settings, datetime(2026, 11, 15, 12, 5, tzinfo=UTC), mutate)
    out = {(r["issue_type"], r["variable"]): (r["n"], r["rejected"]) for r in queries.run_query(conn, "S6", STUDY, settings)}
    assert out[("out_of_range", "relative_humidity_2m")] == (2, 2) and out[("out_of_range", "precipitation")] == (1, 1)


def test_due_dates_and_progress(conn, settings):
    now = datetime(2026, 11, 18, 13, 30, tzinfo=UTC)
    assert queries.due_target_dates(STUDY, now) == [date(2026, 11, 16), date(2026, 11, 17), date(2026, 11, 18), date(2026, 11, 19)]
    snap(conn, settings, datetime(2026, 11, 15, 12, 5, tzinfo=UTC), received=datetime(2026, 11, 15, 12, 5, tzinfo=UTC))
    p = queries.progress(conn, STUDY, settings, now)
    assert p.due_dates == 4 and p.per_site["Fergana"] == 1 and p.per_site["Urgench"] == 0 and p.total_usable == 1
    assert p.target_total == 96 and p.target_per_site == 24 and not p.per_site_ok


def test_report_text_mentions_all_sections(conn, settings):
    snap(conn, settings, datetime(2026, 11, 15, 12, 5, tzinfo=UTC), received=datetime(2026, 11, 15, 12, 5, tzinfo=UTC))
    text = queries.format_report(conn, STUDY, settings, datetime(2026, 11, 18, 13, 30, tzinfo=UTC))
    for part in ("DATA COLLECTION REPORT", "S1", "S2", "S6", "Fergana", "O1"):
        assert part in text


def test_unknown_query_id_is_rejected(conn, settings):
    with pytest.raises(ValueError, match="unknown query"):
        queries.run_query(conn, "S99", STUDY, settings)


# ---- CP3 queries on the SYNTHETIC study database
def _prep(study_db):
    from datetime import datetime, timezone
    from irrigation import advise, features
    conn, settings, study = study_db
    features.build_features(conn, settings, study, datetime(2026, 12, 8, 7, tzinfo=timezone.utc))
    advise.generate_recommendations(conn, settings)
    return conn, settings, study


def test_s3_forecast_error_per_site(study_db):
    from irrigation.queries import run_query
    conn, settings, study = _prep(study_db)
    rows = run_query(conn, "S3", study, settings)
    assert [r["site"] for r in rows] == ["Fergana", "Gulistan", "Samarkand", "Urgench"]
    assert all(r["n_days"] >= 19 and 0 < float(r["mae_mm"]) < 1.0 and float(r["rmse_mm"]) >= float(r["mae_mm"]) for r in rows)


def test_s4_shares_sum_to_100_per_site_and_basis(study_db):
    from collections import defaultdict
    from irrigation.queries import run_query
    conn, settings, study = _prep(study_db)
    tot = defaultdict(float)
    for r in run_query(conn, "S4", study, settings):
        tot[(r["site"], r["basis"])] += float(r["pct_of_site_basis"])
    assert len(tot) == 8 and all(abs(v - 100) < 0.5 for v in tot.values())


def test_s5_rain_effect_columns(study_db):
    from irrigation.queries import run_query
    conn, settings, study = _prep(study_db)
    rows = run_query(conn, "S5", study, settings)
    assert len(rows) == 4 and all(r["days_where_rain_changed_advice"] <= r["days_with_effective_rain"] <= r["decided_days"] for r in rows)


def test_s7_rolling_mean_is_the_mean_of_three_days(study_db):
    from irrigation.queries import run_query
    conn, settings, study = _prep(study_db)
    rows = [r for r in run_query(conn, "S7", study, settings) if r["site"] == "Fergana"]
    third = rows[2]
    assert float(third["et0_rolling3_mm_day"]) == pytest.approx(sum(float(r["et0_mm_day"]) for r in rows[:3]) / 3, abs=0.002)
    assert rows[0]["change_vs_prev_day"] is None
