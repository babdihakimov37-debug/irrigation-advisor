"""Regression: CLI output must not crash on a legacy Windows console code page (found 2026-12-11)."""
import io
import sys

from irrigation.cli import _safe_console


def test_legacy_code_page_does_not_crash_on_theta(monkeypatch):
    raw = io.BytesIO()
    legacy = io.TextIOWrapper(raw, encoding="cp1251")
    monkeypatch.setattr(sys, "stdout", legacy)
    monkeypatch.setattr(sys, "stderr", io.TextIOWrapper(io.BytesIO(), encoding="cp1251"))
    _safe_console()
    print("θ0-7  T °C  ET₀")          # raised UnicodeEncodeError before the fix
    legacy.flush()
    assert raw.getvalue().startswith(b"?0-7")
