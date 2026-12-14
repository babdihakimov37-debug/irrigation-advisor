"""GitHub Actions planner: extra triggers in the same hour must not collect a slot twice (no database needed)."""
import json
from datetime import datetime, timezone

from irrigation import ciplan
from irrigation.rawstore import save_raw

UTC = timezone.utc
SITES = ("Fergana", "Gulistan", "Samarkand", "Urgench")


def entry(site, slot, kind="forecast"):
    return {"path": f"{site.lower()}/{slot:%Y-%m-%d}/{kind}_{slot:%H%M}Z_abc.json.gz", "site": site,
            "slot_utc": slot.isoformat()}


def test_slot_is_hh05_of_the_hour_the_run_executes_in():
    assert ciplan.current_slot(datetime(2026, 11, 30, 11, 48, 3, tzinfo=UTC)) == datetime(2026, 11, 30, 11, 5, tzinfo=UTC)
    assert ciplan.current_slot(datetime(2026, 11, 30, 11, 2, tzinfo=UTC)) == datetime(2026, 11, 30, 11, 5, tzinfo=UTC)


def test_empty_manifest_collects_every_site():
    p = ciplan.plan([], datetime(2026, 11, 30, 3, 5, tzinfo=UTC), SITES)
    assert p["forecast"] and p["missing_sites"] == list(SITES) and not p["archive"]  # 03Z: archive not due yet


def test_second_trigger_in_the_same_hour_skips():
    slot = datetime(2026, 11, 30, 3, 5, tzinfo=UTC)
    entries = [entry(s, slot) for s in SITES]
    p = ciplan.plan(entries, datetime(2026, 11, 30, 3, 45, tzinfo=UTC), SITES)
    assert not p["forecast"] and p["missing_sites"] == []


def test_partial_slot_collects_only_missing_sites():
    slot = datetime(2026, 11, 30, 3, 5, tzinfo=UTC)
    p = ciplan.plan([entry("Fergana", slot), entry("Urgench", slot)], datetime(2026, 11, 30, 3, 25, tzinfo=UTC), SITES)
    assert p["missing_sites"] == ["Gulistan", "Samarkand"]


def test_previous_hour_does_not_count_and_archive_files_are_not_forecasts():
    prev = datetime(2026, 11, 30, 2, 5, tzinfo=UTC)
    now_slot = datetime(2026, 11, 30, 3, 5, tzinfo=UTC)
    entries = [entry(s, prev) for s in SITES] + [entry(s, now_slot, "archive-era5") for s in SITES]
    assert ciplan.plan(entries, datetime(2026, 11, 30, 3, 6, tzinfo=UTC), SITES)["missing_sites"] == list(SITES)


def test_archive_due_from_07z_once_per_utc_day():
    now = datetime(2026, 12, 2, 9, 25, tzinfo=UTC)
    assert ciplan.plan([], now, SITES)["archive"]
    t = datetime(2026, 12, 2, 8, 27, tzinfo=UTC)
    done = [entry(s, t, k) for s in SITES for k in ciplan.ARCHIVE_KINDS]
    assert not ciplan.plan(done, now, SITES)["archive"]
    # one request timed out (Fergana era5): the next run retries instead of leaving the day incomplete
    assert ciplan.plan([e for e in done if not (e["site"] == "Fergana" and "era5" in e["path"])], now, SITES)["archive"]
    yesterday = [entry("Fergana", datetime(2026, 12, 1, 7, 6, tzinfo=UTC), "archive-best_match")]
    assert ciplan.plan(yesterday, now, SITES)["archive"]


def test_reads_the_real_manifest_format_and_tolerates_a_damaged_line(tmp_path):
    slot = datetime(2026, 11, 30, 3, 5, tzinfo=UTC)
    for s in SITES:
        save_raw(tmp_path, s, slot, b'{"x": 1}', "forecast")
    with open(tmp_path / "manifest.jsonl", "a", encoding="utf-8") as fh:
        fh.write("{not json\n")
    entries = ciplan.read_manifest(tmp_path / "manifest.jsonl")
    assert len(entries) == 4
    assert ciplan.plan(entries, datetime(2026, 11, 30, 3, 50, tzinfo=UTC), SITES)["missing_sites"] == []


def test_main_writes_github_outputs(tmp_path, monkeypatch):
    out = tmp_path / "gh_output"
    monkeypatch.setenv("RAW_DIR", str(tmp_path))
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("FORCE_ARCHIVE", "true")
    assert ciplan.main([]) == 0
    got = dict(line.split("=", 1) for line in out.read_text(encoding="utf-8").splitlines())
    assert got["forecast"] == "true" and got["run"] == "true" and got["archive"] == "true"
    assert got["sites"].split() == list(SITES)
    datetime.fromisoformat(got["slot"])
    json.dumps(got)


def test_an_error_response_does_not_count_as_collected():
    """Fixed 2026-12-11: a stored HTTP 500 body must not stop the :20/:35 triggers retrying that site."""
    slot = datetime(2026, 11, 30, 3, 5, tzinfo=UTC)
    entries = [entry(s, slot) for s in SITES]
    entries[0]["meta"] = {"http_status": 500}
    p = ciplan.plan(entries, datetime(2026, 11, 30, 3, 25, tzinfo=UTC), SITES)
    assert p["forecast"] and p["missing_sites"] == ["Fergana"]
