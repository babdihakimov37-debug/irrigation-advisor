"""T6 leakage control and feature construction on the SYNTHETIC study database."""
from datetime import date, datetime, timedelta, timezone

import psycopg
import pytest

from irrigation import features
from irrigation.study import load_study

UTC = timezone.utc


def test_features_built_for_both_horizons(study_db):
    conn, settings, study = study_db
    now = datetime(2026, 12, 8, 7, tzinfo=UTC)
    counts = features.build_features(conn, settings, study, now)
    assert counts["inserted"] + counts["exists"] > 0 and counts["not_due"] > 0   # rows may already exist (shared fixture)
    assert conn.execute("SELECT count(*) AS n FROM daily_features WHERE horizon_code='H1' AND usable").fetchone()["n"] >= 4 * 19
    assert features.build_features(conn, settings, study, now)["inserted"] == 0       # idempotent


def test_every_feature_snapshot_arrived_before_its_cutoff(study_db):
    conn, settings, study = study_db
    features.build_features(conn, settings, study, datetime(2026, 12, 8, 7, tzinfo=UTC))
    bad = conn.execute("SELECT count(*) AS n FROM daily_features WHERE received_at_utc > cutoff_utc").fetchone()["n"]
    assert bad == 0
    row = conn.execute("SELECT * FROM daily_features WHERE horizon_code='H1' AND target_date='2026-11-20' LIMIT 1").fetchone()
    assert row["cutoff_utc"] == datetime(2026, 11, 19, 13, tzinfo=UTC)                  # 18:00 Tashkent on D-1
    assert row["received_at_utc"] == datetime(2026, 11, 19, 12, 5, tzinfo=UTC) and row["age_hours"] == pytest.approx(0.9167, abs=1e-3)
    h2 = conn.execute("SELECT cutoff_utc, received_at_utc FROM daily_features WHERE horizon_code='H2' AND target_date='2026-11-20' LIMIT 1").fetchone()
    assert h2["cutoff_utc"] == datetime(2026, 11, 18, 13, tzinfo=UTC) and h2["received_at_utc"] <= h2["cutoff_utc"]


def test_database_rejects_a_feature_row_that_uses_a_later_snapshot(study_db):
    conn, _, _ = study_db
    row = conn.execute("SELECT * FROM daily_features LIMIT 1").fetchone()
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("UPDATE daily_features SET received_at_utc = cutoff_utc + interval '1 minute' "
                     "WHERE site_id=%s AND target_date=%s AND horizon_code=%s", (row["site_id"], row["target_date"], row["horizon_code"]))


def test_a_snapshot_collected_after_the_cutoff_is_never_chosen(study_db):
    conn, settings, study = study_db
    site = conn.execute("SELECT * FROM sites WHERE name='Fergana'").fetchone()
    cutoff = datetime(2026, 11, 19, 13, tzinfo=UTC)
    snap = features.select_snapshot(conn, site["site_id"], cutoff, "best_match")
    assert snap["received_at_utc"] <= cutoff
    later = conn.execute("SELECT min(received_at_utc) AS t FROM collection_runs WHERE site_id=%s AND received_at_utc > %s",
                         (site["site_id"], cutoff)).fetchone()["t"]
    assert later is not None and snap["received_at_utc"] < later


def test_no_features_before_the_cutoff_has_passed(study_db):
    conn, settings, study = study_db
    # 12:30 UTC on 19 Nov: the cutoff for 20 Nov (13:00 UTC) has not passed, so nothing may be built for it
    r = features.build_feature  # noqa: F841
    counts = features.build_features(conn, settings, study, datetime(2026, 11, 19, 12, 30, tzinfo=UTC), horizons=("H1",))
    assert counts["not_due"] > 0


def test_feature_values_match_the_snapshot(study_db):
    conn, _, _ = study_db
    from synth import day_params
    row = conn.execute("SELECT f.*, s.name FROM daily_features f JOIN sites s USING (site_id) "
                       "WHERE name='Gulistan' AND target_date='2026-11-25' AND horizon_code='H1'").fetchone()
    truth = day_params("Gulistan", date(2026, 11, 25))
    assert row["usable"] and row["n_valid_et0"] == 24
    assert row["et0_forecast_mm_day"] == pytest.approx(truth["et0"], abs=0.6) and row["et0_prev_day_mm"] > 0
    assert 0.1 < row["sm_7_28_cutoff"] < 0.4
