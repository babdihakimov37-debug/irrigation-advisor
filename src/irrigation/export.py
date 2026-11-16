"""Frozen, citable snapshot of the collected data (CSV.gz + SHA256SUMS + attribution README)."""
from __future__ import annotations

import gzip
import hashlib
import io
from pathlib import Path

import psycopg

from .config import ATTRIBUTION, ATTRIBUTION_ERA5

TABLES = {
    "hourly_forecasts": "SELECT s.name AS site, h.* FROM hourly_forecasts h JOIN collection_runs r USING (run_id) JOIN sites s ON s.site_id = r.site_id ORDER BY h.run_id, h.valid_time_utc",
    "collection_runs": "SELECT s.name AS site, r.* FROM collection_runs r JOIN sites s USING (site_id) ORDER BY r.run_id",
    "later_estimates": "SELECT s.name AS site, l.* FROM later_estimates l JOIN sites s USING (site_id) ORDER BY s.name, l.target_date, l.source_model",
    "daily_features": "SELECT s.name AS site, f.* FROM daily_features f JOIN sites s USING (site_id) ORDER BY s.name, f.target_date, f.horizon_code",
    "recommendations": "SELECT s.name AS site, r.* FROM recommendations r JOIN sites s USING (site_id) ORDER BY s.name, r.target_date, r.basis",
}


def export_snapshot(conn: psycopg.Connection, out_dir: Path) -> dict[str, str]:
    import csv
    out_dir.mkdir(parents=True, exist_ok=True)
    sums: dict[str, str] = {}
    for name, sql in TABLES.items():
        rows = conn.execute(sql).fetchall()
        buf = io.StringIO()
        if rows:
            w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()), lineterminator="\n")
            w.writeheader()
            for r in rows:
                w.writerow({k: ("" if v is None else v) for k, v in r.items()})
        raw = buf.getvalue().encode()
        path = out_dir / f"{name}.csv.gz"
        with open(path, "wb") as fh, gzip.GzipFile(fileobj=fh, mode="wb", mtime=0) as gz:   # mtime=0: reproducible bytes
            gz.write(raw)
        sums[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    (out_dir / "SHA256SUMS").write_text("".join(f"{h}  {n}\n" for n, h in sums.items()), encoding="utf-8")
    (out_dir / "README.md").write_text(
        "# Data snapshot\n\nCollected by this project's own collector from the Open-Meteo API.\n\n"
        f"- {ATTRIBUTION}\n- {ATTRIBUTION_ERA5}\n\nVerify with `sha256sum -c SHA256SUMS`.\n", encoding="utf-8")
    return sums
