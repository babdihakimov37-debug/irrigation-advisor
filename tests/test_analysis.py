"""Models, robustness, analysis orchestration, 'test partition touched once' and exports - SYNTHETIC data."""
import json
from datetime import datetime, timezone

import numpy as np
import pytest

from irrigation import advise, analysis as analysis_mod, export, features, models as M, robustness as R
from irrigation.analysis import FinalAlreadyRun, InsufficientData, run_analysis
from irrigation.dataset import load_dataset, required_counts, sufficiency
from irrigation.study import load_study

UTC = timezone.utc
NOW = datetime(2026, 12, 13, 7, tzinfo=UTC)


@pytest.fixture(scope="module")
def prepared(study_db):
    conn, settings, study = study_db
    features.build_features(conn, settings, study, datetime(2026, 12, 8, 7, tzinfo=UTC))
    return conn, settings, study


def test_metrics_are_correct():
    m = M.metrics([1, 2, 3], [1, 2, 5])
    assert m["mae"] == pytest.approx(2 / 3) and m["rmse"] == pytest.approx(np.sqrt(4 / 3)) and m["r2"] == pytest.approx(1 - 4 / 2)


def test_forward_chaining_never_trains_on_the_future():
    for train, test in M.forward_chaining_folds(list(range(30)), min_train=8, test_size=3, embargo=1):
        assert max(train) + 1 < min(test)                      # at least the embargo day between


def test_dataset_is_ready_and_sufficient(prepared):
    conn, _, study = prepared
    df = load_dataset(conn, study)
    s = sufficiency(df, study)
    assert s["sufficient"] and s["usable_site_days"] >= 70 and set(df["split"]) <= {"train", "validation", "embargo"}
    assert not df[df["split"] == "embargo"]["model_ready"].any()


def test_required_counts_translate_the_approved_target_to_each_mode():
    study = load_study()                                   # approved plan: 27 dates, >= 24 per site, >= 96 site-days
    assert len(study.target_dates) == 27
    assert required_counts(study, ("train", "validation")) == (19, 17, 68)            # development: 19 planned dates
    assert required_counts(study, ("train", "validation", "test")) == (25, 23, 89)    # final: embargo days excluded


def test_real_thresholds_are_reachable_in_development_mode(prepared):
    # Defect (ADR-009): the gate used the whole-window target (96 / 24) on train + validation only, where at most
    # 19 dates x 4 sites = 76 site-days exist, so the real analysis could never run.
    conn, _, _ = prepared
    df = load_dataset(conn, load_study())
    s = sufficiency(df, load_study())
    assert s["sufficient"], s
    assert s["required_total"] <= s["planned_dates"] * 4


def test_insufficient_data_is_refused_with_the_real_thresholds(prepared, tmp_path, monkeypatch):
    conn, settings, _ = prepared
    real = load_study()
    df = load_dataset(conn, real)
    only_train = df[df["date"] < real.validation[0]]       # 15 of 19 planned dates -> below the 17 required per site
    assert not sufficiency(only_train, real)["sufficient"]
    monkeypatch.setattr(analysis_mod, "load_dataset", lambda *a, **k: only_train.copy())
    with pytest.raises(InsufficientData, match="not enough usable data"):
        run_analysis(conn, settings, real, tmp_path)


def test_analysis_runs_and_writes_reports(prepared, tmp_path):
    conn, settings, study = prepared
    r = run_analysis(conn, settings, study, tmp_path, rc3_reps=20)
    assert r["mode"] == "development" and r["holdout_name"] == "validation" and r["holdout_n"] >= 8
    q2 = r["q2_temperature_hypothesis"]
    assert q2["T_mm_per_day"] > 0 and q2["primary"]["p_value"] < 0.05                  # the synthetic ET0 truly rises with T
    cv = r["models"]["cv"]
    assert set(cv) == set(M.PREDICTORS)
    assert cv["linear_regression"]["mae"] < cv["persistence"]["mae"]                   # model beats the naive baseline on this data
    assert (tmp_path / "results.json").exists() and "Q2 temperature" in (tmp_path / "summary.md").read_text()
    assert len(r["figures"]) == 7 and all((tmp_path / "figures" / f).stat().st_size > 2000 for f in r["figures"])
    rb = r["robustness"]
    assert rb["RC1_horizon_H2"]["n"] > 0 and rb["RC2_era5_target"]["n"] > 0 and "mask_20pct" in rb["RC3_missing_data"]
    assert len(rb["rule_sensitivity"]) == 12
    assert json.loads((tmp_path / "results.json").read_text())["data_sha256"] == r["data_sha256"]


def test_the_analysis_is_reproducible(prepared, tmp_path):
    conn, settings, study = prepared
    a = run_analysis(conn, settings, study, tmp_path / "a", make_figures=False, rc3_reps=10)
    b = run_analysis(conn, settings, study, tmp_path / "b", make_figures=False, rc3_reps=10)
    assert a["data_sha256"] == b["data_sha256"] and a["models"]["cv"] == b["models"]["cv"]
    assert a["q2_temperature_hypothesis"]["primary"] == b["q2_temperature_hypothesis"]["primary"]


def test_decision_output_and_agreement(prepared):
    conn, _, study = prepared
    df = load_dataset(conn, study)
    out = R.rule_outcomes(df, advise.load_params(conn))
    assert len(out) == int(df["model_ready"].sum()) and 0.0 <= R.agreement(out) <= 1.0
    assert set(out["forecast"]) <= {"CONSIDER IRRIGATION", "POSTPONE IRRIGATION", "REVIEW FIELD CONDITIONS"}


def test_recommendations_are_stored_once_and_immutable(prepared):
    import psycopg
    conn, settings, study = prepared
    n = advise.generate_recommendations(conn, settings)
    assert n["forecast"] > 0 and n["later_version"] > 0
    assert advise.generate_recommendations(conn, settings) == {"forecast": 0, "later_version": 0, "missing": 0}
    with pytest.raises(psycopg.errors.IntegrityConstraintViolation):
        conn.execute("UPDATE recommendations SET recommendation='CONSIDER IRRIGATION'")
    row = conn.execute("SELECT * FROM recommendations WHERE basis='forecast' LIMIT 1").fetchone()
    assert row["ruleset_version"] == "v1" and row["inputs_json"]["params"]["kc"] == 0.4


def test_final_test_is_evaluated_once_and_logged(study_db_full, tmp_path):
    conn, settings, study = study_db_full
    features.build_features(conn, settings, study, NOW)
    r = run_analysis(conn, settings, study, tmp_path / "f1", final=True, make_figures=False, rc3_reps=10)
    assert r["mode"] == "final_test" and r["holdout_name"] == "test" and r["holdout_n"] >= 20
    log = conn.execute("SELECT * FROM evaluation_log").fetchall()
    assert len(log) == 1 and log[0]["forced"] is False and log[0]["n_test_rows"] == r["split_counts"]["test"]
    with pytest.raises(FinalAlreadyRun):
        run_analysis(conn, settings, study, tmp_path / "f2", final=True, make_figures=False, rc3_reps=10)
    run_analysis(conn, settings, study, tmp_path / "f3", final=True, force_final=True, make_figures=False, rc3_reps=10)
    assert [x["forced"] for x in conn.execute("SELECT forced FROM evaluation_log ORDER BY log_id").fetchall()] == [False, True]
    assert conn.execute("SELECT count(*) AS n FROM predictions WHERE split_label='test'").fetchone()["n"] > 0


def test_development_mode_never_stores_test_predictions(prepared, tmp_path):
    conn, settings, study = prepared
    run_analysis(conn, settings, study, tmp_path, make_figures=False, rc3_reps=10)
    assert conn.execute("SELECT count(*) AS n FROM predictions WHERE split_label='test'").fetchone()["n"] == 0


def test_snapshot_export_has_checksums(prepared, tmp_path):
    conn, _, _ = prepared
    sums = export.export_snapshot(conn, tmp_path)
    assert set(sums) == {f"{t}.csv.gz" for t in export.TABLES} and (tmp_path / "SHA256SUMS").exists()
    assert sums == export.export_snapshot(conn, tmp_path / "again")                     # byte-identical when repeated
    assert "CC BY 4.0" in (tmp_path / "README.md").read_text()
