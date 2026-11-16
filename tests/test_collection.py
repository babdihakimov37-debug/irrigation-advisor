"""Integration tests against a real PostgreSQL 16 (isolated schema): persistence, provenance, duplicates, failures."""
import gzip
from datetime import datetime, timezone

import psycopg
import pytest

from helpers import build_response, deep, make_fetcher, ok_responder, to_bytes
from irrigation import collector, repository, verify
from irrigation.config import ATTRIBUTION
from irrigation.validation import ValidatedResponse

UTC = timezone.utc
SLOT = datetime(2026, 11, 16, 12, 5, tzinfo=UTC)


def site(conn, name="Fergana"):
    return conn.execute("SELECT * FROM sites WHERE name=%s", (name,)).fetchone()


# ---------------------------------------------------------------- valid input + persistence/provenance
def test_new_record_is_saved_and_retrievable_with_provenance(conn, settings):  # CP1 checks 1 + 3
    res = collector.collect_site(conn, site(conn), settings, SLOT, make_fetcher(ok_responder()))
    assert res.status == "ok" and res.n_rows == 96

    run = repository.latest_run(conn, "fergana")                     # retrieval through the repository layer
    assert run["run_id"] == res.run_id and run["status"] == "ok"
    assert run["requested_at_utc"] == SLOT and run["received_at_utc"] is not None
    assert run["code_version"] == settings.code_version
    assert run["attribution"] == ATTRIBUTION and "open-meteo.com" in run["attribution"]
    assert len(run["response_sha256"]) == 64 and run["endpoint"] == "forecast" and run["http_status"] == 200
    assert run["params_json"]["timezone"] == "UTC" and "et0_fao_evapotranspiration" in run["params_json"]["hourly"]
    assert run["grid_elevation_m"] == 483.0                           # grid cell stored from the response

    rows = repository.get_hourly(conn, run["run_id"])
    assert len(rows) == 96 and rows[0]["valid_time_utc"] < rows[-1]["valid_time_utc"]
    assert rows[12]["temperature_2m"] is not None
    assert verify.verify_run(conn, settings.raw_dir, run["run_id"]).ok


def test_raw_response_is_kept_and_matches_hash(conn, settings):
    res = collector.collect_site(conn, site(conn), settings, SLOT, make_fetcher(ok_responder()))
    run = repository.get_run(conn, res.run_id)
    raw = gzip.open(settings.raw_dir / run["raw_path"]).read()
    import hashlib
    assert hashlib.sha256(raw).hexdigest() == run["response_sha256"]
    assert (settings.raw_dir / "manifest.jsonl").read_text().count(run["response_sha256"]) == 1


def test_collect_all_covers_all_four_sites(conn, settings):
    fetcher = make_fetcher(ok_responder())
    results = collector.collect_all(conn, settings, SLOT, fetcher=fetcher)
    assert [r.site for r in results] == ["Fergana", "Gulistan", "Samarkand", "Urgench"]
    assert all(r.status == "ok" for r in results)
    assert repository.counts(conn)["hourly_rows"] == 4 * 96
    assert sorted({(p["latitude"], p["longitude"]) for p in fetcher.calls}) == sorted(
        [(40.38, 71.78), (40.49, 68.78), (39.65, 66.96), (41.55, 60.63)])


def test_unknown_site_name_is_an_error(conn, settings):
    with pytest.raises(ValueError, match="unknown"):
        collector.collect_all(conn, settings, SLOT, site_names=["Tokyo"], fetcher=make_fetcher(ok_responder()))


# ---------------------------------------------------------------- invalid input
def test_invalid_values_rejected_logged_and_valid_rows_still_saved(conn, settings):  # CP1 check 2
    def mutate(p):
        p["hourly"]["relative_humidity_2m"][4] = 130
        p["hourly"]["precipitation"][5] = -2
        p["hourly"]["temperature_2m"][6] = "n/a"
    res = collector.collect_site(conn, site(conn), settings, SLOT, make_fetcher(ok_responder(mutate)))
    assert res.status == "partial" and res.n_issues == 3

    rows = repository.get_hourly(conn, res.run_id)
    assert len(rows) == 96
    assert rows[4]["relative_humidity_2m"] is None and rows[5]["precipitation"] is None and rows[6]["temperature_2m"] is None
    assert rows[3]["relative_humidity_2m"] is not None                      # neighbours untouched
    issues = repository.get_issues(conn, res.run_id)
    assert {(i["variable"], i["issue_type"]) for i in issues} == {
        ("relative_humidity_2m", "out_of_range"), ("precipitation", "out_of_range"), ("temperature_2m", "non_numeric")}
    assert all(i["rejected"] for i in issues)
    run = repository.get_run(conn, res.run_id)
    assert run["status"] == "partial" and run["n_rejected_values"] == 3


def test_structurally_invalid_response_stores_nothing_but_logs_failure(conn, settings):
    def mutate(p):
        p["hourly"]["precipitation"].pop()
    res = collector.collect_site(conn, site(conn), settings, SLOT, make_fetcher(ok_responder(mutate)))
    assert res.status == "failed" and "length" in res.message
    assert repository.counts(conn)["hourly_rows"] == 0
    run = repository.get_run(conn, res.run_id)
    assert run["status"] == "failed" and run["error_message"] and run["raw_path"]   # raw body still kept as evidence
    assert repository.get_issues(conn, res.run_id)[0]["issue_type"] == "structural"


def test_non_json_body_is_a_logged_failure(conn, settings):
    res = collector.collect_site(conn, site(conn), settings, SLOT, make_fetcher(lambda n, p: (200, b"<html>oops</html>")))
    assert res.status == "failed" and repository.counts(conn)["failed_runs"] == 1


# ---------------------------------------------------------------- duplicates / idempotence
def test_same_slot_twice_does_not_duplicate_or_call_api_again(conn, settings):  # proposal test T4
    fetcher = make_fetcher(ok_responder())
    first = collector.collect_site(conn, site(conn), settings, SLOT, fetcher)
    second = collector.collect_site(conn, site(conn), settings, SLOT, fetcher)
    assert second.status == "duplicate" and second.run_id == first.run_id
    assert len(fetcher.calls) == 1
    c = repository.counts(conn)
    assert c["runs"] == 1 and c["hourly_rows"] == 96


def test_next_slot_is_a_new_snapshot_and_old_one_stays_retrievable(conn, settings):
    f = make_fetcher(ok_responder())
    a = collector.collect_site(conn, site(conn), settings, SLOT, f)
    b = collector.collect_site(conn, site(conn), settings, datetime(2026, 11, 16, 13, 5, tzinfo=UTC), f)
    assert a.run_id != b.run_id
    assert len(repository.get_hourly(conn, a.run_id)) == 96 and len(repository.get_hourly(conn, b.run_id)) == 96


# ---------------------------------------------------------------- failures (HTTP / network / database)
def test_http_500_is_logged_and_earlier_data_remain(conn, settings):  # proposal test T5
    good = collector.collect_site(conn, site(conn), settings, SLOT, make_fetcher(ok_responder()))
    bad = collector.collect_site(conn, site(conn), settings, datetime(2026, 11, 16, 13, 5, tzinfo=UTC),
                                 make_fetcher(lambda n, p: (500, b'{"error":true,"reason":"boom"}')))
    assert bad.status == "failed" and bad.http_status == 500
    run = repository.get_run(conn, bad.run_id)
    assert run["status"] == "failed" and run["http_status"] == 500 and "boom" in run["error_message"]
    assert repository.get_issues(conn, bad.run_id)[0]["issue_type"] == "http_error"
    assert len(repository.get_hourly(conn, good.run_id)) == 96           # earlier data intact
    assert repository.latest_run(conn, "Fergana")["run_id"] == good.run_id  # failed run is not "latest stored"


def test_network_error_is_logged_without_receipt_time(conn, settings):
    res = collector.collect_site(conn, site(conn), settings, SLOT, make_fetcher(lambda n, p: TimeoutError("timed out")))
    assert res.status == "failed"
    run = repository.get_run(conn, res.run_id)
    assert run["received_at_utc"] is None and "timed out" in run["error_message"]
    assert repository.get_issues(conn, res.run_id)[0]["issue_type"] == "network_error"


def test_database_error_rolls_back_the_whole_snapshot(conn, settings, monkeypatch):
    """Validation passes but PostgreSQL rejects a row (CHECK) -> no partial snapshot may remain."""
    def lying_validator(payload, variables, lat, lon):
        v = collector_validate(payload, variables, lat, lon)
        v.rows[50]["et0_fao_evapotranspiration"] = 99.0               # violates CHECK (0..5)
        return v
    collector_validate = collector.validate_response
    monkeypatch.setattr(collector, "validate_response", lying_validator)
    res = collector.collect_site(conn, site(conn), settings, SLOT, make_fetcher(ok_responder()))
    assert res.status == "failed" and "rolled back" in res.message
    assert repository.counts(conn)["hourly_rows"] == 0
    assert repository.get_run(conn, res.run_id)["status"] == "failed"


# ---------------------------------------------------------------- database integrity rules
def test_forecast_rows_are_append_only(conn, settings):
    res = collector.collect_site(conn, site(conn), settings, SLOT, make_fetcher(ok_responder()))
    with pytest.raises(psycopg.Error, match="append-only"):
        conn.execute("UPDATE hourly_forecasts SET temperature_2m = 0 WHERE run_id=%s", (res.run_id,))
    with pytest.raises(psycopg.Error, match="append-only"):
        conn.execute("DELETE FROM hourly_forecasts WHERE run_id=%s", (res.run_id,))
    with pytest.raises(psycopg.Error, match="append-only"):
        conn.execute("TRUNCATE hourly_forecasts")
    assert repository.counts(conn)["hourly_rows"] == 96


def test_database_check_constraints_block_bad_rows_even_without_python(conn, settings):
    res = collector.collect_site(conn, site(conn), settings, SLOT, make_fetcher(ok_responder()))
    for column, value in [("relative_humidity_2m", 150), ("precipitation", -1), ("soil_moisture_0_to_7cm", 2)]:
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(f"INSERT INTO hourly_forecasts (run_id, valid_time_utc, {column}) VALUES (%s, %s, %s)",
                         (res.run_id, datetime(2030, 1, 1, tzinfo=UTC), value))


def test_stored_run_without_provenance_is_impossible(conn):
    s = site(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("INSERT INTO collection_runs (site_id, endpoint, requested_at_utc, request_url, params_json, status,"
                     " code_version, attribution) VALUES (%s,'forecast',%s,'u','{}','ok','v','a')", (s["site_id"], SLOT))
    with pytest.raises(psycopg.errors.CheckViolation):   # failed run must say why
        conn.execute("INSERT INTO collection_runs (site_id, endpoint, requested_at_utc, request_url, params_json, status,"
                     " code_version, attribution) VALUES (%s,'forecast',%s,'u','{}','failed','v','a')", (s["site_id"], SLOT))


def test_run_with_data_cannot_be_deleted(conn, settings):
    res = collector.collect_site(conn, site(conn), settings, SLOT, make_fetcher(ok_responder()))
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        conn.execute("DELETE FROM collection_runs WHERE run_id=%s", (res.run_id,))


def test_four_sites_seeded_once_with_valid_coordinates(conn):
    from irrigation.db import seed_sites
    assert seed_sites(conn) == 0                                         # idempotent
    names = [r["name"] for r in conn.execute("SELECT name FROM sites ORDER BY site_id")]
    assert names == ["Fergana", "Gulistan", "Samarkand", "Urgench"]


# ---------------------------------------------------------------- provenance verification detects tampering
def test_verify_detects_modified_raw_file(conn, settings):
    res = collector.collect_site(conn, site(conn), settings, SLOT, make_fetcher(ok_responder()))
    run = repository.get_run(conn, res.run_id)
    with gzip.open(settings.raw_dir / run["raw_path"], "wb") as fh:
        fh.write(b'{"tampered": true}')
    result = verify.verify_run(conn, settings.raw_dir, res.run_id)
    assert not result.ok and any(name.startswith("raw file SHA-256") and not ok for name, ok, _ in result.checks)
