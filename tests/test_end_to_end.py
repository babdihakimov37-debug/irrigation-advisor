"""Clean-checkout workflow through the public CLI: init-db -> collect (live HTTP, mock server) -> show -> verify.

This reproduces the Checkpoint 1 live demonstration with a local stand-in for the API (tests only)."""
import pytest

from helpers import MockServer, build_response, to_bytes
from irrigation.cli import main


def test_cli_collect_show_verify_flow(schema_url, tmp_path, monkeypatch, capsys):
    _, url = schema_url
    with MockServer(lambda n, q: (200, to_bytes(build_response(float(q["latitude"]), float(q["longitude"]))))) as srv:
        for k, v in {"DATABASE_URL": url, "OPEN_METEO_URL": srv.url, "RAW_DIR": str(tmp_path / "raw"),
                     "REQUEST_DELAY_S": "0", "CODE_VERSION": "e2e-test"}.items():
            monkeypatch.setenv(k, v)
        assert main(["init-db"]) == 0
        assert main(["collect", "--site", "Samarkand", "--slot", "2026-11-16T12:05:00+00:00"]) == 0
        out = capsys.readouterr().out
        assert "Samarkand" in out and "ok" in out and "96 hourly rows" in out

        assert main(["show", "--site", "Samarkand", "--all", "--hours", "3"]) == 0
        shown = capsys.readouterr().out
        assert "site=Samarkand" in shown and "sha256" in shown and "Open-Meteo.com" in shown and "e2e-test" in shown

        assert main(["verify", "--site", "Samarkand"]) == 0
        assert "PROVENANCE OK" in capsys.readouterr().out
        assert main(["status"]) == 0
        assert "Samarkand" in capsys.readouterr().out
        # same slot again: idempotent, no second API call
        calls_before = len(srv.requests)
        assert main(["collect", "--site", "Samarkand", "--slot", "2026-11-16T12:05:00+00:00"]) == 0
        assert len(srv.requests) == calls_before and "duplicate" in capsys.readouterr().out


def test_cli_rejects_naive_slot_and_unknown_site(schema_url, monkeypatch, tmp_path):
    _, url = schema_url
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("RAW_DIR", str(tmp_path))
    assert main(["init-db"]) == 0
    assert main(["collect", "--slot", "2026-11-16T12:05:00"]) == 2
    assert main(["collect", "--site", "Atlantis"]) == 2


def test_show_with_no_data_is_a_clear_error(schema_url, monkeypatch, tmp_path, capsys):
    _, url = schema_url
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("RAW_DIR", str(tmp_path))
    main(["init-db"])
    assert main(["show"]) == 1 and "No stored record" in capsys.readouterr().err
