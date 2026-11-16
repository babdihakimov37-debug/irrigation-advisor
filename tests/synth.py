"""SYNTHETIC study database for tests of the analysis code (never used for any reported result).

Weather is a deterministic function of (site, day) with a known ET0 formula; each stored forecast snapshot equals the
truth plus seeded noise. Everything is written through the REAL collector / archive code paths, so features, rules and
statistics are exercised on realistically stored data. All values carry "_synthetic": true in the raw files.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import numpy as np

from helpers import make_fetcher, to_bytes
from irrigation import archive, collector
from irrigation.study import StudyConfig, load_study
from irrigation.validation import HOURLY_VARIABLES

UTC = timezone.utc
SITE_PHASE = {"Fergana": 0.0, "Gulistan": 0.6, "Samarkand": 1.2, "Urgench": 1.9}
SITE_TEMP = {"Fergana": 1.0, "Gulistan": 0.0, "Samarkand": -0.5, "Urgench": -2.0}


def _rng(*key) -> np.random.Generator:
    h = hashlib.sha256(repr(key).encode()).digest()
    return np.random.default_rng(int.from_bytes(h[:8], "big"))


def day_params(site: str, d: date, noise: float = 0.0, seed_key=None) -> dict:
    """Daily weather of the local day d (truth when noise == 0)."""
    k = (d - date(2026, 11, 1)).days
    r = _rng("day", site, d)
    t = 5.5 + SITE_TEMP[site] + 3.5 * math.sin(k / 4.0 + SITE_PHASE[site]) + r.normal(0, 1.0)
    sw = 330 + 70 * math.sin(k / 6.0 + 1) + r.normal(0, 30)
    rh = 68 - 2.2 * (t - 5.5) + r.normal(0, 4)
    wind = max(0.3, 2.0 + r.normal(0, 0.8))
    rain = float(r.random() < 0.18) * float(r.choice([1.0, 3.0, 8.0]))
    if noise:
        n = _rng("noise", site, d, seed_key)
        t += n.normal(0, 0.8 * noise); sw *= 1 + n.normal(0, 0.05 * noise); rh += n.normal(0, 3 * noise)
        wind = max(0.3, wind + n.normal(0, 0.4 * noise)); rain = max(0.0, rain * (1 + n.normal(0, 0.2 * noise)))
    et0 = max(0.15, 0.3 + 0.09 * t + 0.0035 * (sw - 300) + 0.05 * wind - 0.006 * (rh - 70) - 0.03 * min(rain, 6))
    soil = 0.21 + 0.04 * math.sin(k / 9.0 + SITE_PHASE[site]) + min(rain, 8) * 0.004
    return {"t": t, "sw": sw, "rh": min(max(rh, 20), 99), "wind": wind, "rain": rain, "et0": et0, "soil": soil}


def _sun(local_hour: int) -> float:
    return max(0.0, math.sin(math.pi * (local_hour - 7) / 10)) if 7 <= local_hour <= 17 else 0.0


_SUN_SUM = sum(_sun(h) for h in range(24))


def hour_values(site: str, t: datetime, noise: float = 0.0, seed_key=None) -> dict:
    local = t + timedelta(hours=5)
    p = day_params(site, local.date(), noise, seed_key)
    s = _sun(local.hour)
    return {
        "temperature_2m": round(p["t"] + 4 * (s - 0.4), 2), "relative_humidity_2m": round(min(99, p["rh"] + 10 * (0.4 - s)), 1),
        "wind_speed_10m": round(p["wind"] * (0.7 + 0.6 * s), 2),
        "precipitation": round(p["rain"] / 4 if 10 <= local.hour < 14 else 0.0, 3),
        "shortwave_radiation": round(p["sw"] * s * 1.0, 1),
        "et0_fao_evapotranspiration": round(p["et0"] * s / _SUN_SUM, 4),
        "soil_moisture_0_to_7cm": round(p["soil"] + 0.01, 4), "soil_moisture_7_to_28cm": round(p["soil"], 4),
        "soil_moisture_28_to_100cm": round(p["soil"] - 0.01, 4)}


def _payload(site_row: dict, start: datetime, hours: int, variables, noise: float, seed_key, scale_et0: float = 1.0) -> dict:
    cols = {v: [] for v in variables}; times = []
    for i in range(hours):
        t = start + timedelta(hours=i)
        vals = hour_values(site_row["name"], t, noise, seed_key)
        vals["et0_fao_evapotranspiration"] = round(vals["et0_fao_evapotranspiration"] * scale_et0, 4)
        times.append(t.strftime("%Y-%m-%dT%H:%M"))
        for v in variables:
            cols[v].append(vals[v])
    return {"_synthetic": True, "latitude": float(site_row["latitude"]), "longitude": float(site_row["longitude"]), "utc_offset_seconds": 0,
            "timezone": "GMT", "elevation": 500.0, "hourly": {"time": times, **cols}}


def build_synthetic_study(conn, settings, study: StudyConfig | None = None, last_snapshot_day: date = date(2026, 12, 5),
                          archive_now: datetime = datetime(2026, 12, 8, 7, tzinfo=UTC)):
    """Snapshots at 12:05 UTC every day (before the 13:00 UTC cutoff) + archive up to 2026-12-08. Returns (settings, study)."""
    study = study or replace(load_study(), min_dates_per_site=12, min_usable_site_days=48)
    settings = replace(settings, archive_lookback_days=60)
    sites = conn.execute("SELECT * FROM sites ORDER BY site_id").fetchall()
    x = study.start - timedelta(days=2)
    while x <= last_snapshot_day - timedelta(days=1):
        slot = datetime(x.year, x.month, x.day, 12, tzinfo=UTC)
        for s in sites:
            body = to_bytes(_payload(s, datetime(x.year, x.month, x.day, tzinfo=UTC) - timedelta(days=1), 96,
                                     HOURLY_VARIABLES, 1.0, ("snap", x)))
            f = make_fetcher(lambda n, p, b=body, r=slot + timedelta(minutes=5): (200, b, r))
            res = collector.collect_site(conn, s, settings, slot, fetcher=f)
            assert res.status == "ok", res
        x += timedelta(days=1)
    by_site = {(round(float(s["latitude"]), 4), round(float(s["longitude"]), 4)): s for s in sites}

    def responder(n, params):
        site = by_site[(round(float(params["latitude"]), 4), round(float(params["longitude"]), 4))]
        variables = tuple(params["hourly"].split(","))
        start = datetime.fromisoformat(params["start_date"]).replace(tzinfo=UTC)
        end = datetime.fromisoformat(params["end_date"]).replace(tzinfo=UTC) + timedelta(hours=23)
        hours = int((end - start).total_seconds() // 3600) + 1
        scale = 0.95 if params.get("models") == "era5_land" else 1.0
        return 200, to_bytes(_payload(site, start, hours, variables, 0.0, None, scale))

    archive.collect_later(conn, settings, study, archive_now, fetcher=make_fetcher(responder))
    return settings, study
