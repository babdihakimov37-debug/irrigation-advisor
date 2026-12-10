"""CP4: API + dashboard (T11 end-to-end with a new record) on SYNTHETIC data; no internet."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from helpers import make_fetcher, to_bytes
from irrigation import advise, features, openmeteo
from irrigation.api import create_app
from irrigation.study import load_study

UTC = timezone.utc


@pytest.fixture(scope="module")
def ready_db(study_db):
    conn, settings, study = study_db
    advise.run_advise(conn, settings, study, datetime(2026, 12, 8, 7, tzinfo=UTC))
    return conn, settings, study


def client(settings, study, now, fetcher=openmeteo.fetch, reports_dir=Path("/nonexistent")):
    return TestClient(create_app(settings, fetcher, lambda: now, study, reports_dir))


@pytest.fixture()
def api(ready_db):
    _, settings, study = ready_db
    return client(settings, study, datetime(2026, 11, 20, 12, 30, tzinfo=UTC))


def test_dashboard_and_health(api):
    page = api.get("/")
    assert page.status_code == 200 and "Weather-based irrigation advisor" in page.text and "Open-Meteo" in page.text
    h = api.get("/api/health").json()
    assert h["status"] == "ok" and h["snapshots"] > 0 and h["recommendations"] > 0


def test_sites_and_ruleset(api):
    assert [s["name"] for s in api.get("/api/sites").json()] == ["Fergana", "Gulistan", "Samarkand", "Urgench"]
    r = api.get("/api/ruleset").json()
    assert r["taw_mm"] == pytest.approx(65.0) and r["raw_mm"] == pytest.approx(35.75) and "not calibrated" in r["note"]
    assert api.get("/api/ruleset", params={"version": "v9"}).status_code == 404


def test_study_and_forecast_series_with_provenance(api, ready_db):
    study = ready_db[2]
    st = api.get("/api/study").json()
    assert st["start"] == study.start.isoformat() and st["end"] == study.end.isoformat() and st["min_usable_site_days"] == study.min_usable_site_days
    f = api.get("/api/forecast/gulistan", params={"hours": 48}).json()
    snap = f["snapshot"]
    assert f["site"] == "Gulistan" and len(snap["response_sha256"]) == 64 and snap["received_at_utc"] <= "2026-11-20T12:30:00+00:00"
    assert 0 < len(f["hours"]) <= 48 and {"et0_fao_evapotranspiration", "precipitation", "soil_moisture_0_to_7cm"} <= set(f["hours"][0])
    assert api.get("/api/forecast/Atlantis").status_code == 404
    assert api.get("/api/forecast/Fergana", params={"hours": 0}).status_code == 422


def test_data_log_lists_every_run_with_values_and_issues(api):
    s = api.get("/api/runs/summary").json()
    assert s["runs"] == s["ok"] + s["partial"] + s["failed"] and s["forecast_rows"] > 0 and s["slots"]
    assert all(1 <= x["sites"] <= 4 for x in s["slots"])
    page = api.get("/api/runs", params={"site": "samarkand", "endpoint": "forecast", "limit": 5}).json()
    assert page["total"] >= len(page["runs"]) > 0 and all(r["site"] == "Samarkand" and r["endpoint"] == "forecast" for r in page["runs"])
    times = [r["requested_at_utc"] for r in page["runs"]]
    assert times == sorted(times, reverse=True)
    d = api.get(f"/api/runs/{page['runs'][0]['run_id']}").json()
    assert d["run"]["site"] == "Samarkand" and len(d["hours"]) == d["run"]["n_rows"] and isinstance(d["issues"], list)
    assert api.get("/api/runs/999999999").status_code == 404
    assert api.get("/api/runs", params={"status": "weird"}).status_code == 422
    assert api.get("/api/runs", params={"site": "Atlantis"}).status_code == 404


def test_history_replays_stored_recommendations_per_day(api):
    h = api.get("/api/history").json()
    assert h["basis"] == "forecast" and h["days"]
    dates = [d["date"] for d in h["days"]]
    assert dates == sorted(dates) and dates[0] >= h["start"]
    day = h["days"][-1]
    stored = api.get("/api/recommendations", params={"target_date": day["date"]}).json()
    assert {r["site"]: r["recommendation"] for r in stored} == {k: v["recommendation"] for k, v in day["sites"].items()}
    assert api.get("/api/history", params={"basis": "weird"}).status_code == 422


def test_data_log_filters_by_local_date_and_archive_model(api):
    every = api.get("/api/runs", params={"limit": 500}).json()["runs"]
    day = every[-1]["requested_at_utc"]                       # oldest run; its local day in Asia/Tashkent (UTC+5)
    local_day = (datetime.fromisoformat(day) + timedelta(hours=5)).date().isoformat()
    one = api.get("/api/runs", params={"date_from": local_day, "date_to": local_day, "limit": 500}).json()
    assert 0 < one["total"] < len(every)
    assert all((datetime.fromisoformat(r["requested_at_utc"]) + timedelta(hours=5)).date().isoformat() == local_day
               for r in one["runs"])
    arch = api.get("/api/runs", params={"endpoint": "archive", "model": "best_match", "limit": 500}).json()
    assert arch["runs"] and all(r["endpoint"] == "archive" and r["model"] == "best_match" for r in arch["runs"])
    assert api.get("/api/runs", params={"date_from": "2026-12-05", "date_to": "2026-12-01"}).status_code == 422
    assert api.get("/api/runs", params={"date_from": "not-a-date"}).status_code == 422


def test_preview_returns_decision_with_numbers(api):
    dry = api.post("/api/preview", json={"et0_mm_day": 3.0, "precip_mm": 0, "soil_moisture": [0.1, 0.1, 0.1]}).json()
    assert dry["recommendation"] == "CONSIDER IRRIGATION" and dry["dr1_mm"] >= dry["raw_mm"]
    wet = api.post("/api/preview", json={"et0_mm_day": 1.3, "precip_mm": 0, "soil_moisture": [0.27, 0.26, 0.25]}).json()
    assert wet["recommendation"] == "POSTPONE IRRIGATION" and wet["reason_code"] == "ADEQUATE_MOISTURE"


@pytest.mark.parametrize("body", [
    {"et0_mm_day": -1, "precip_mm": 0, "soil_moisture": [0.2, 0.2, 0.2]},
    {"et0_mm_day": 2, "precip_mm": 0, "soil_moisture": [0.2, 0.2]},
    {"et0_mm_day": 2, "precip_mm": 0, "soil_moisture": [0.2, 0.2, 7]},
    {"et0_mm_day": "abc", "precip_mm": 0, "soil_moisture": [0.2, 0.2, 0.2]},
    {"precip_mm": 0, "soil_moisture": [0.2, 0.2, 0.2]},
])
def test_preview_rejects_invalid_input(api, body):
    assert api.post("/api/preview", json=body).status_code == 422


def test_implausible_but_well_formed_input_goes_to_review_not_error(api):
    r = api.post("/api/preview", json={"et0_mm_day": 40, "precip_mm": 0, "soil_moisture": [0.2, 0.2, 0.2]})
    assert r.status_code == 200 and r.json()["reason_code"] == "IMPLAUSIBLE" and r.json()["recommendation"] == "REVIEW FIELD CONDITIONS"


def test_stored_recommendations_and_detail_with_provenance(api):
    lst = api.get("/api/recommendations", params={"target_date": "2026-11-25"}).json()
    assert [r["site"] for r in lst] == ["Fergana", "Gulistan", "Samarkand", "Urgench"] and all(r["basis"] == "forecast" for r in lst)
    d = api.get("/api/recommendations/fergana/2026-11-25").json()
    assert d["site"] == "Fergana" and d["inputs_json"]["params"]["kc"] == 0.4
    p = d["provenance"]
    assert p["endpoint"] == "forecast" and len(p["response_sha256"]) == 64 and "CC BY 4.0" in p["attribution"]
    assert datetime.fromisoformat(p["received_at_utc"]) <= datetime(2026, 11, 24, 13, tzinfo=UTC)       # received before the cutoff
    assert api.get("/api/recommendations", params={"target_date": "2030-01-01"}).json() == []


def test_not_found_and_bad_input_errors(api):
    assert api.get("/api/recommendations/Atlantis/2026-11-25").status_code == 404
    assert api.get("/api/recommendations/Fergana/2031-01-01").status_code == 404
    assert api.get("/api/recommendations/Fergana/not-a-date").status_code == 422
    assert api.get("/api/recommendations", params={"basis": "guess"}).status_code == 422
    assert api.get("/api/live/Atlantis").status_code == 404
    assert api.post("/api/collect", json={"site": "Atlantis"}).status_code == 404


def test_live_advice_uses_newest_snapshot_and_flags_staleness(ready_db):
    _, settings, study = ready_db
    fresh = client(settings, study, datetime(2026, 11, 20, 12, 30, tzinfo=UTC)).get("/api/live/Fergana").json()
    assert fresh["target_date"] == "2026-11-21" and fresh["stored"] is False and fresh["recommendation"]
    assert fresh["reason_code"] != "STALE" and fresh["snapshot_received_at_utc"].startswith("2026-11-20T12:05")
    stale = client(settings, study, datetime(2026, 11, 20, 20, 0, tzinfo=UTC)).get("/api/live/Fergana").json()
    assert stale["reason_code"] == "STALE" and stale["recommendation"] == "REVIEW FIELD CONDITIONS"
    none = client(settings, study, datetime(2026, 11, 1, 12, 0, tzinfo=UTC)).get("/api/live/Fergana").json()
    assert none["reason_code"] == "MISSING" and none["snapshot_run_id"] is None


def test_quality_agreement_and_model_comparison(ready_db, tmp_path):
    _, settings, study = ready_db
    c = client(settings, study, datetime(2026, 12, 8, 7, tzinfo=UTC), reports_dir=tmp_path)
    q = c.get("/api/quality").json()
    assert q["usable_site_days"] > 0 and q["target_usable_site_days"] == 48 and q["runs"]["stored"] > 0
    a = c.get("/api/agreement").json()
    assert a["n"] >= 70 and 0 <= a["ci95"][0] <= a["agreement"] <= a["ci95"][1] <= 1
    assert c.get("/api/model-comparison").status_code == 404
    (tmp_path / "results.json").write_text(json.dumps({
        "mode": "development", "holdout_name": "validation", "holdout_n": 8, "data_sha256": "x" * 64,
        "models": {"holdout": {"persistence": {"mae": 0.2}}, "cv": {}},
        "q2_temperature_hypothesis": {"T_mm_per_day": 0.3, "primary": {"p_value": 0.01, "ci95": [0.1, 0.4], "block_days": 3}}}))
    m = c.get("/api/model-comparison").json()
    assert m["models"]["persistence"]["mae"] == 0.2 and m["q2"]["p_value"] == 0.01


def test_end_to_end_new_record_to_recommendation(conn, settings):
    """T11: a NEW record enters through the API, is stored with provenance, becomes a feature and a recommendation, and is served."""
    from synth import _payload
    study = load_study()
    sites = {(round(float(s["latitude"]), 4), round(float(s["longitude"]), 4)): s for s in conn.execute("SELECT * FROM sites").fetchall()}
    clock = {"now": datetime(2026, 11, 19, 12, 5, tzinfo=UTC)}

    def responder(n, p):
        site = sites[(round(float(p["latitude"]), 4), round(float(p["longitude"]), 4))]
        body = _payload(site, datetime(2026, 11, 18, tzinfo=UTC), 96, openmeteo_vars(), 1.0, ("e2e",))
        return 200, to_bytes(body), clock["now"]

    from irrigation.validation import HOURLY_VARIABLES
    openmeteo_vars = lambda: HOURLY_VARIABLES                                   # noqa: E731
    fetcher = make_fetcher(responder)
    c = TestClient(create_app(settings, fetcher, lambda: clock["now"], study, Path("/nonexistent")))
    assert conn.execute("SELECT count(*) AS n FROM collection_runs").fetchone()["n"] == 0
    res = c.post("/api/collect").json()
    assert [r["status"] for r in res] == ["ok"] * 4
    again = c.post("/api/collect").json()
    assert [r["status"] for r in again] == ["duplicate"] * 4 and len(fetcher.calls) == 4          # idempotent slot
    live = c.get("/api/live/Fergana").json()                                                       # before the cutoff: live preview only
    assert live["snapshot_run_id"] == res[0]["run_id"] and live["recommendation"] and live["reason_code"] != "MISSING"
    assert c.get("/api/recommendations/Fergana/2026-11-20").status_code == 404                     # nothing stored before the cutoff
    clock["now"] = datetime(2026, 11, 19, 13, 10, tzinfo=UTC)                                      # cutoff has passed
    done = c.post("/api/advise").json()
    assert done["features_inserted"] > 0 and done["forecast"] > 0
    stored = c.get("/api/recommendations/Fergana/2026-11-20").json()
    assert stored["basis"] == "forecast" and stored["run_id"] == res[0]["run_id"]
    assert stored["recommendation"] == live["recommendation"]
    sha = stored["provenance"]["response_sha256"]
    run = conn.execute("SELECT * FROM collection_runs WHERE run_id=%s", (stored["run_id"],)).fetchone()
    assert sha == run["response_sha256"] and run["received_at_utc"] <= datetime(2026, 11, 19, 13, tzinfo=UTC)
    assert Path(settings.raw_dir, run["raw_path"]).exists() or Path(run["raw_path"]).exists()
