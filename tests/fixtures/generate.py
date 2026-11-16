"""Regenerate the committed synthetic fixture:  python tests/fixtures/generate.py"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from helpers import build_response  # noqa: E402

out = Path(__file__).parent / "forecast_fergana_synthetic.json"
out.write_text(json.dumps(build_response(), indent=1), encoding="utf-8")
print("wrote", out)
