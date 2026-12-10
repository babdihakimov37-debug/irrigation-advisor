"""Local web API + dashboard (FastAPI). Binds to 127.0.0.1 by default; no authentication is needed because nothing
leaves the machine, and no secret exists anywhere in the project. `create_app` accepts a fetcher and a clock so the
whole chain (collect -> store -> features -> rules -> API) can be tested without the internet.
"""
from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Literal

import numpy as np
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from . import __version__, advise, collector, openmeteo, queries, stats
from .config import Settings
from .db import connect
from .rules import RuleInputs, RuleParams, decide
from .study import StudyConfig, load_study
from .timeutil import local_date, utc_now

WEB_DIR = Path(__file__).parent / "web"
Fetcher = Callable[..., openmeteo.FetchOutcome]


class PreviewIn(BaseModel):
    """What-if input: a day's ET0, rain and the three soil-moisture layers (m3/m3, at the cutoff)."""
    et0_mm_day: float = Field(ge=0, le=100)
    precip_mm: float = Field(ge=0, le=1000)
    soil_moisture: list[float] = Field(min_length=3, max_length=3)
    age_hours: float = Field(default=0.0, ge=0, le=720)

    def validate_soil(self) -> None:
        if any(not (0.0 <= v <= 1.0) for v in self.soil_moisture):
            raise HTTPException(422, "soil_moisture values are volumetric fractions between 0 and 1")


class CollectIn(BaseModel):
    site: str | None = Field(default=None, max_length=40)


def _decision_json(d, params: RuleParams) -> dict:
    return {"recommendation": d.recommendation, "reason_code": d.reason_code, "theta_rz": d.theta_rz, "dr0_mm": d.dr0_mm,
            "etc_mm": d.etc_mm, "pe_mm": d.pe_mm, "dr1_mm": d.dr1_mm, "dr1_no_rain_mm": d.dr1_no_rain_mm, "raw_mm": params.raw_mm,
            "detail": d.detail}


def create_app(settings: Settings | None = None, fetcher: Fetcher = openmeteo.fetch, now_fn: Callable[[], datetime] = utc_now,
               study: StudyConfig | None = None, reports_dir: Path = Path("reports")) -> FastAPI:
    settings = settings or Settings.from_env()
    study = study or load_study()
    app = FastAPI(title="Irrigation advisor", version=__version__,
                  description="Day-ahead irrigation advice from Open-Meteo data (CC BY 4.0). Decision support only; not agronomic advice.")

    def conn():
        return connect(settings.database_url)

    def site_row(c, name: str) -> dict:
        row = c.execute("SELECT * FROM sites WHERE lower(name)=lower(%s)", (name,)).fetchone()
        if row is None:
            raise HTTPException(404, f"unknown site {name!r}")
        return row

    @app.get("/", include_in_schema=False)
    def dashboard():
        return FileResponse(WEB_DIR / "index.html")

    @app.get("/api/health")
    def health():
        with conn() as c:
            n = c.execute("SELECT (SELECT count(*) FROM collection_runs WHERE status IN ('ok','partial')) AS snapshots,"
                          " (SELECT count(*) FROM recommendations) AS recommendations,"
                          " (SELECT max(received_at_utc) FROM collection_runs WHERE status IN ('ok','partial')) AS last_snapshot").fetchone()
        return {"status": "ok", "version": __version__, **n, "server_time_utc": now_fn()}

    @app.get("/api/sites")
    def sites():
        with conn() as c:
            return c.execute("SELECT site_id, name, region, latitude, longitude, timezone FROM sites ORDER BY site_id").fetchall()

    @app.get("/api/study")
    def study_window():
        """Study window and its partitions (config/study.json), for the dashboard timeline."""
        return {"start": study.start, "end": study.end, "train": study.train, "embargo": study.embargo,
                "validation": study.validation, "test": study.test, "min_dates_per_site": study.min_dates_per_site,
                "min_usable_site_days": study.min_usable_site_days, "today_local": local_date(now_fn())}

    @app.get("/api/history")
    def history(basis: Literal["forecast", "later_version"] = "forecast"):
        """Stored day-ahead (H1) recommendations for every target date from the study start, for the dashboard
        timeline. Read-only: it replays what was stored at the time and never recomputes a past decision."""
        with conn() as c:
            rows = c.execute(
                "SELECT s.name AS site, r.target_date, r.recommendation, r.reason_code, r.dr1_mm, r.raw_mm,"
                " cr.received_at_utc AS snapshot_received_at_utc "
                "FROM recommendations r JOIN sites s USING (site_id) LEFT JOIN collection_runs cr ON cr.run_id = r.run_id "
                "WHERE r.basis=%s AND r.horizon_code='H1' AND r.target_date >= %s "
                "ORDER BY r.target_date, s.site_id", (basis, study.start)).fetchall()
        days: dict[str, dict] = {}
        for r in rows:
            days.setdefault(r.pop("target_date").isoformat(), {})[r.pop("site")] = r
        return {"start": study.start, "end": study.end, "basis": basis,
                "days": [{"date": d, "sites": v} for d, v in sorted(days.items())]}

    @app.get("/api/forecast/{site}")
    def forecast(site: str, hours: int = Query(72, ge=1, le=240)):
        """Hourly values of the newest stored forecast snapshot (received <= now) with its provenance."""
        now = now_fn()
        with conn() as c:
            s = site_row(c, site)
            run = c.execute(
                "SELECT run_id, received_at_utc, requested_at_utc, model, response_sha256, code_version, attribution, status, n_rows,"
                " n_missing_values, n_rejected_values FROM collection_runs WHERE site_id=%s AND endpoint='forecast'"
                " AND status IN ('ok','partial') AND received_at_utc <= %s ORDER BY received_at_utc DESC LIMIT 1",
                (s["site_id"], now)).fetchone()
            if run is None:
                raise HTTPException(404, f"no stored forecast for {s['name']} yet")
            rows = c.execute(
                "SELECT valid_time_utc, temperature_2m, precipitation, et0_fao_evapotranspiration, soil_moisture_0_to_7cm,"
                " soil_moisture_7_to_28cm, soil_moisture_28_to_100cm FROM hourly_forecasts"
                " WHERE run_id=%s AND valid_time_utc >= %s ORDER BY valid_time_utc LIMIT %s",
                (run["run_id"], now - timedelta(hours=12), hours)).fetchall()
        return {"site": s["name"], "snapshot": run, "hours": rows}

    RUN_COLS = ("r.run_id, s.name AS site, r.endpoint, r.model, r.requested_at_utc, r.received_at_utc, r.status, r.attempts,"
                " r.http_status, r.n_rows, r.n_missing_values, r.n_rejected_values, r.response_sha256, r.raw_path, r.code_version,"
                " r.error_message, r.note, (SELECT count(*) FROM data_quality_issues q WHERE q.run_id = r.run_id) AS n_issues")

    @app.get("/api/runs/summary")
    def runs_summary():
        """Everything collected so far: totals, and how many sites were stored per hourly forecast slot."""
        with conn() as c:
            totals = c.execute(
                "SELECT count(*) AS runs, count(*) FILTER (WHERE status='ok') AS ok, count(*) FILTER (WHERE status='partial') AS partial,"
                " count(*) FILTER (WHERE status='failed') AS failed, count(*) FILTER (WHERE endpoint='forecast') AS forecast_runs,"
                " count(*) FILTER (WHERE endpoint='archive') AS archive_runs, min(received_at_utc) AS first_received,"
                " max(received_at_utc) AS last_received, count(DISTINCT code_version) AS code_versions FROM collection_runs").fetchone()
            rows = c.execute("SELECT (SELECT count(*) FROM hourly_forecasts) AS forecast_rows, (SELECT count(*) FROM hourly_archive) AS archive_rows,"
                             " (SELECT count(*) FROM data_quality_issues) AS issues").fetchone()
            slots = c.execute(
                "SELECT date_trunc('hour', requested_at_utc) AS slot, count(DISTINCT site_id) AS sites FROM collection_runs"
                " WHERE endpoint='forecast' AND status IN ('ok','partial') GROUP BY 1 ORDER BY 1").fetchall()
        return {**totals, **rows, "sites_total": 4, "slots": slots}

    @app.get("/api/runs")
    def runs(site: str | None = None, endpoint: Literal["forecast", "archive"] | None = None,
             model: str | None = Query(None, max_length=40, description="e.g. best_match or era5"),
             status: Literal["ok", "partial", "failed"] | None = None,
             date_from: date | None = Query(None, description="first local day (Asia/Tashkent) the run was requested"),
             date_to: date | None = Query(None, description="last local day (Asia/Tashkent), inclusive"),
             limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0)):
        """Every collection run (stored snapshot or failed attempt), newest first, with its provenance."""
        if date_from and date_to and date_from > date_to:
            raise HTTPException(422, "date_from must not be after date_to")
        where, args = [], []
        with conn() as c:
            if site:
                where.append("r.site_id=%s"); args.append(site_row(c, site)["site_id"])
            if endpoint:
                where.append("r.endpoint=%s"); args.append(endpoint)
            if model:
                where.append("r.model=%s"); args.append(model)
            if status:
                where.append("r.status=%s"); args.append(status)
            # Local calendar day of the request, so the filter matches what a user in Uzbekistan calls "that day".
            if date_from:
                where.append("(r.requested_at_utc AT TIME ZONE 'Asia/Tashkent')::date >= %s"); args.append(date_from)
            if date_to:
                where.append("(r.requested_at_utc AT TIME ZONE 'Asia/Tashkent')::date <= %s"); args.append(date_to)
            w = (" WHERE " + " AND ".join(where)) if where else ""
            total = c.execute(f"SELECT count(*) AS n FROM collection_runs r{w}", args).fetchone()["n"]
            items = c.execute(f"SELECT {RUN_COLS} FROM collection_runs r JOIN sites s USING (site_id){w}"
                              " ORDER BY r.requested_at_utc DESC, r.run_id DESC LIMIT %s OFFSET %s", [*args, limit, offset]).fetchall()
        return {"total": total, "limit": limit, "offset": offset, "runs": items}

    @app.get("/api/runs/{run_id}")
    def run_detail(run_id: int):
        """One run: provenance, every stored hourly value and every logged quality issue."""
        with conn() as c:
            run = c.execute(f"SELECT {RUN_COLS}, r.request_url, r.attribution FROM collection_runs r JOIN sites s USING (site_id)"
                            " WHERE r.run_id=%s", (run_id,)).fetchone()
            if run is None:
                raise HTTPException(404, f"unknown run {run_id}")
            table = "hourly_forecasts" if run["endpoint"] == "forecast" else "hourly_archive"
            hours = c.execute(
                "SELECT valid_time_utc, temperature_2m, relative_humidity_2m, wind_speed_10m, precipitation, shortwave_radiation,"
                " et0_fao_evapotranspiration, soil_moisture_0_to_7cm, soil_moisture_7_to_28cm, soil_moisture_28_to_100cm"
                f" FROM {table} WHERE run_id=%s ORDER BY valid_time_utc", (run_id,)).fetchall()
            issues = c.execute("SELECT issue_type, variable, valid_time_utc, value, detail, rejected FROM data_quality_issues"
                               " WHERE run_id=%s ORDER BY issue_id", (run_id,)).fetchall()
        return {"run": run, "hours": hours, "issues": issues}

    @app.get("/api/ruleset")
    def ruleset(version: str = "v1"):
        with conn() as c:
            try:
                p = advise.load_params(c, version)
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc
        return {**p.__dict__, "taw_mm": p.taw_mm, "raw_mm": p.raw_mm, "borderline_mm": p.borderline_mm,
                "note": "starting assumptions (early-stage winter wheat, loam); not calibrated"}

    @app.get("/api/recommendations")
    def recommendations(target_date: date | None = None, basis: Literal["forecast", "later_version"] = "forecast",
                        horizon: Literal["H1", "H2"] = "H1", limit: int = Query(200, ge=1, le=1000)):
        with conn() as c:
            if target_date is None:
                row = c.execute("SELECT max(target_date) AS d FROM recommendations WHERE basis=%s AND horizon_code=%s", (basis, horizon)).fetchone()
                target_date = row["d"]
                if target_date is None:
                    return []
            return c.execute(
                "SELECT s.name AS site, r.target_date, r.horizon_code, r.basis, r.ruleset_version, r.recommendation, r.reason_code,"
                " r.theta_rz, r.dr0_mm, r.etc_mm, r.pe_mm, r.dr1_mm, r.dr1_no_rain_mm, r.raw_mm, r.run_id "
                "FROM recommendations r JOIN sites s USING (site_id) WHERE r.target_date=%s AND r.basis=%s AND r.horizon_code=%s "
                "ORDER BY s.site_id LIMIT %s", (target_date, basis, horizon, limit)).fetchall()

    @app.get("/api/recommendations/{site}/{target_date}")
    def recommendation(site: str, target_date: date, basis: Literal["forecast", "later_version"] = "forecast"):
        with conn() as c:
            s = site_row(c, site)
            r = c.execute("SELECT * FROM recommendations WHERE site_id=%s AND target_date=%s AND basis=%s AND horizon_code='H1' "
                          "ORDER BY created_at_utc DESC LIMIT 1", (s["site_id"], target_date, basis)).fetchone()
            if r is None:
                raise HTTPException(404, f"no {basis} recommendation stored for {s['name']} on {target_date}")
            prov = None
            if r["run_id"]:
                prov = c.execute("SELECT run_id, endpoint, model, requested_at_utc, received_at_utc, response_sha256, raw_path, "
                                 "code_version, attribution FROM collection_runs WHERE run_id=%s", (r["run_id"],)).fetchone()
            return {"site": s["name"], **{k: v for k, v in r.items() if k not in ("site_id",)}, "provenance": prov}

    @app.get("/api/live/{site}")
    def live(site: str, target_date: date | None = None):
        """Advice from the newest stored snapshot (default: tomorrow, local calendar)."""
        now = now_fn()
        d = target_date or (local_date(now) + timedelta(days=1))
        with conn() as c:
            s = site_row(c, site)
            res = advise.live_decision(c, s, d, now)
        out = {"site": s["name"], "target_date": d, "basis": "live_preview", "stored": False,
               "snapshot_run_id": res["run_id"], "snapshot_received_at_utc": res["received_at_utc"],
               "now_utc": now, **_decision_json(res["decision"], res["params"])}
        return out

    @app.post("/api/preview")
    def preview(body: PreviewIn):
        body.validate_soil()
        with conn() as c:
            params = advise.load_params(c)
        inp = RuleInputs(body.et0_mm_day, body.precip_mm, tuple(body.soil_moisture), 24, 24, 24, body.age_hours)   # type: ignore[arg-type]
        return {"input": body.model_dump(), **_decision_json(decide(inp, params), params)}

    @app.post("/api/collect")
    def collect(body: CollectIn | None = None):
        """Collect one round now (idempotent per hourly slot) so that a new record can be seen end to end."""
        now = now_fn()
        with conn() as c:
            names = [site_row(c, body.site)["name"]] if body and body.site else None
            results = collector.collect_all(c, settings, slot=now, site_names=names, fetcher=fetcher, sleep=lambda s: None)
        return [{"site": r.site, "status": r.status, "run_id": r.run_id, "message": r.message} for r in results]

    @app.post("/api/advise")
    def advise_now():
        with conn() as c:
            return advise.run_advise(c, settings, study, now_fn())

    @app.get("/api/quality")
    def quality():
        now = now_fn()
        with conn() as c:
            p = queries.progress(c, study, settings, now)
            issues = c.execute("SELECT issue_type, count(*) AS n FROM data_quality_issues GROUP BY issue_type ORDER BY n DESC").fetchall()
            runs = c.execute("SELECT count(*) FILTER (WHERE status IN ('ok','partial')) AS stored, count(*) FILTER (WHERE status='failed') AS failed"
                             " FROM collection_runs").fetchone()
        return {"due_dates": p.due_dates, "usable_site_days": p.total_usable, "slots_checked": p.total_due,
                "target_usable_site_days": p.target_total, "target_dates_per_site": p.target_per_site,
                "usable_by_site": p.per_site, "runs": runs, "issues": issues,
                "target_met": p.total_usable >= p.target_total and p.per_site_ok}

    @app.get("/api/agreement")
    def agreement():
        """How often does advice from the day-ahead forecast equal advice from the later-corrected data? (block bootstrap over dates)."""
        with conn() as c:
            rows = c.execute(
                "SELECT s.name AS site, f.target_date, f.recommendation AS forecast, l.recommendation AS later "
                "FROM recommendations f JOIN recommendations l USING (site_id, target_date, horizon_code, ruleset_version) "
                "JOIN sites s USING (site_id) WHERE f.basis='forecast' AND l.basis='later_version' AND f.horizon_code='H1' "
                "ORDER BY f.target_date, s.site_id").fetchall()
        if not rows:
            return {"n": 0, "agreement": None, "ci95": None, "confusion": {}}
        same = np.array([r["forecast"] == r["later"] for r in rows], float)
        dates = np.array([r["target_date"] for r in rows])
        boot = stats.date_block_bootstrap(dates, {"a": same}, lambda a: a["a"].mean(), 1000, study.bootstrap_block_days, study.bootstrap_seed)
        conf: dict[str, int] = {}
        for r in rows:
            key = f"{r['forecast']} -> {r['later']}"
            conf[key] = conf.get(key, 0) + 1
        return {"n": len(rows), "agreement": float(same.mean()), "ci95": list(stats.percentile_ci(boot)), "confusion": conf,
                "unit": "site-days; block bootstrap over dates"}

    @app.get("/api/model-comparison")
    def model_comparison():
        path = reports_dir / "results.json"
        if not path.is_file():
            raise HTTPException(404, "no analysis results yet: run `python -m irrigation analyze`")
        r = json.loads(path.read_text(encoding="utf-8"))
        return {"mode": r.get("mode"), "holdout": r.get("holdout_name"), "n": r.get("holdout_n"), "data_sha256": r.get("data_sha256"),
                "models": r["models"]["holdout"] or r["models"]["cv"], "q2": r["q2_temperature_hypothesis"]["primary"] | {
                    "T_mm_per_day": r["q2_temperature_hypothesis"]["T_mm_per_day"]}}

    return app
