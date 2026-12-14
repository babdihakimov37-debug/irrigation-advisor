"""Command line interface:  python -m irrigation <command>   (or the `irrigation` script after pip install -e .)"""
from __future__ import annotations

import argparse
import json
import logging
import signal
import sys
import threading
from datetime import datetime
from pathlib import Path

import psycopg

from . import __version__, archive, collector, db, openmeteo, queries, rebuild, repository, scheduler, verify
from .config import ATTRIBUTION, Settings
from .study import load_study
from .timeutil import to_local, utc_now
from .validation import HOURLY_VARIABLES, ResponseValidationError, validate_response


def _fmt(dt: datetime | None) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%SZ") if dt else "-"


def _connect(settings: Settings):
    try:
        return db.connect(settings.database_url)
    except psycopg.OperationalError as exc:
        print(f"ERROR: cannot connect to the database ({settings.database_url.split('@')[-1]}).\n"
              f"       Is PostgreSQL running?  Try: docker compose up -d db\n       {exc}", file=sys.stderr)
        raise SystemExit(2)


def cmd_init_db(args, settings: Settings) -> int:
    with _connect(settings) as conn:
        applied, n_sites = db.init_db(conn)
    print(f"migrations applied now: {', '.join(applied) if applied else 'none (already up to date)'}")
    print(f"sites inserted now: {n_sites} (4 study sites expected in total)")
    return 0


def cmd_collect(args, settings: Settings) -> int:
    slot = datetime.fromisoformat(args.slot) if args.slot else None
    if slot is not None and slot.tzinfo is None:
        print("ERROR: --slot must include a UTC offset, e.g. 2026-11-16T12:05:00+00:00", file=sys.stderr)
        return 2
    with _connect(settings) as conn:
        try:
            results = collector.collect_all(conn, settings, slot, args.site or None)
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
    for r in results:
        extra = f"run {r.run_id}, {r.n_rows} hourly rows, {r.n_issues} quality issues" if r.success else r.message
        print(f"{r.site:<10} {r.status:<9} {extra}")
    return 0 if any(r.success or r.status == "duplicate" for r in results) else 1


def cmd_run(args, settings: Settings) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    with _connect(settings) as conn:  # fail fast if DB is down / not initialised
        db.init_db(conn)
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    print("collector running: hourly :05 collect, :20/:35 recover, daily 07:00Z archive. Ctrl+C to stop.")
    scheduler.run_forever(settings, stop, run_now=not args.wait)
    return 0


def cmd_runs(args, settings: Settings) -> int:
    with _connect(settings) as conn:
        rows = repository.list_runs(conn, args.limit)
        c = repository.counts(conn)
    print(f"{'run':>5} {'site':<10} {'slot (UTC)':<21} {'received (UTC)':<21} {'status':<8} {'http':>4} "
          f"{'rows':>5} {'miss':>5} {'rej':>4} {'try':>3}")
    for r in rows:
        print(f"{r['run_id']:>5} {r['site']:<10} {_fmt(r['requested_at_utc']):<21} {_fmt(r['received_at_utc']):<21} "
              f"{r['status']:<8} {r['http_status'] or '-':>4} {r['n_rows']:>5} {r['n_missing_values']:>5} "
              f"{r['n_rejected_values']:>4} {r['attempts']:>3}")
    print(f"\ntotals: {c['runs']} runs ({c['stored_runs']} stored, {c['failed_runs']} failed), "
          f"{c['hourly_rows']} hourly rows, {c['issues']} quality issues")
    return 0


def cmd_show(args, settings: Settings) -> int:
    with _connect(settings) as conn:
        run = repository.get_run(conn, args.run_id) if args.run_id else repository.latest_run(conn, args.site)
        if run is None:
            print("No stored record found. Run `python -m irrigation collect` first.", file=sys.stderr)
            return 1
        hours = repository.get_hourly(conn, run["run_id"], args.hours, from_time=utc_now().replace(minute=0, second=0, microsecond=0)
                                      if not args.all else None)
        issues = repository.get_issues(conn, run["run_id"])
    print(f"RECORD run_id={run['run_id']}  site={run['site']}  status={run['status']}")
    print(f"  source        : {run['request_url']}")
    print(f"  model         : {run['model']}   endpoint={run['endpoint']}   attempts={run['attempts']}   http={run['http_status']}")
    print(f"  requested/slot: {_fmt(run['requested_at_utc'])}    received: {_fmt(run['received_at_utc'])}")
    print(f"  sha256        : {run['response_sha256']}")
    print(f"  raw file      : {run['raw_path']}")
    print(f"  code version  : {run['code_version']}")
    print(f"  grid cell     : lat={run['grid_latitude']} lon={run['grid_longitude']} elev={run['grid_elevation_m']} m")
    print(f"  rows          : {run['n_rows']} stored, {run['n_missing_values']} missing, {run['n_rejected_values']} rejected")
    print(f"  attribution   : {ATTRIBUTION}")
    print(f"\n  {'valid time (Tashkent)':<22}{'T °C':>7}{'RH %':>7}{'wind':>7}{'rain':>7}{'SW':>7}{'ET0':>7}{'θ0-7':>7}{'θ7-28':>7}{'θ28-100':>8}")
    f = lambda v, w, p=1: f"{v:>{w}.{p}f}" if v is not None else f"{'-':>{w}}"
    for h in hours:
        print(f"  {to_local(h['valid_time_utc']).strftime('%Y-%m-%d %H:%M'):<22}"
              f"{f(h['temperature_2m'],7)}{f(h['relative_humidity_2m'],7,0)}{f(h['wind_speed_10m'],7)}"
              f"{f(h['precipitation'],7)}{f(h['shortwave_radiation'],7,0)}{f(h['et0_fao_evapotranspiration'],7,2)}"
              f"{f(h['soil_moisture_0_to_7cm'],7,3)}{f(h['soil_moisture_7_to_28cm'],7,3)}{f(h['soil_moisture_28_to_100cm'],8,3)}")
    if issues:
        print(f"\n  quality issues ({len(issues)}):")
        for i in issues[:10]:
            print(f"   - {i['issue_type']} {i['variable'] or ''} {_fmt(i['valid_time_utc'])} value={i['value']} rejected={i['rejected']}: {i['detail']}")
    return 0


def cmd_verify(args, settings: Settings) -> int:
    with _connect(settings) as conn:
        run_id = args.run_id
        if run_id is None:
            row = repository.latest_run(conn, args.site)
            if row is None:
                print("No stored record to verify.", file=sys.stderr)
                return 1
            run_id = row["run_id"]
        res = verify.verify_run(conn, settings.raw_dir, run_id)
    for name, ok, detail in res.checks:
        print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}")
    print("PROVENANCE OK" if res.ok else "PROVENANCE FAILED")
    return 0 if res.ok else 1


def cmd_status(args, settings: Settings) -> int:
    with _connect(settings) as conn:
        c = repository.counts(conn)
        per_site = conn.execute(
            "SELECT s.name, count(r.run_id) FILTER (WHERE r.status IN ('ok','partial')) AS stored, "
            "count(r.run_id) FILTER (WHERE r.status='failed') AS failed, max(r.received_at_utc) AS last "
            "FROM sites s LEFT JOIN collection_runs r USING (site_id) GROUP BY s.site_id, s.name ORDER BY s.site_id"
        ).fetchall()
    print(f"irrigation-advisor {__version__}  |  {c['stored_runs']} stored snapshots, {c['failed_runs']} failed, "
          f"{c['hourly_rows']} hourly rows")
    for s in per_site:
        print(f"  {s['name']:<10} stored={s['stored']:<5} failed={s['failed']:<4} last received: {_fmt(s['last'])}")
    return 0


def cmd_probe(args, settings: Settings) -> int:
    """Live check of the API: which variables does the chosen model really return? (no DB needed)"""
    site = db.SITES[0] if not args.site else next((s for s in db.SITES if s.name.lower() == args.site.lower()), None)
    if site is None:
        print(f"unknown site {args.site!r}", file=sys.stderr)
        return 2
    params = openmeteo.build_params_for_site(site, settings)
    out = openmeteo.fetch(settings.forecast_url, params, settings)
    print(f"GET {out.request_url}\nattempts={out.attempts} http={out.status_code} error={out.error}")
    if out.body is None or out.status_code != 200:
        print((out.body or b"")[:500].decode("utf-8", "replace"))
        return 1
    payload = json.loads(out.body)
    try:
        v = validate_response(payload, HOURLY_VARIABLES, site.latitude, site.longitude)
    except ResponseValidationError as exc:
        print(f"FAIL: {exc}")
        return 1
    print(f"grid cell lat={v.grid_latitude} lon={v.grid_longitude} elevation={v.elevation_m} m; {len(v.rows)} hourly rows")
    bad = [i.variable for i in v.issues if i.issue_type == "all_null_variable"]
    for var in HOURLY_VARIABLES:
        print(f"  {var:<30} {'ALL NULL (not provided by this model)' if var in bad else 'ok'}")
    if args.save:
        path = Path(args.save)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"requested_url": out.request_url, "received_at_utc": out.received_at.isoformat(),
                                    "model": settings.model_label, "all_null_variables": bad,
                                    "units": payload.get("hourly_units"), "attribution": ATTRIBUTION},
                                   indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"probe summary saved to {path}")
    return 1 if bad else 0


def cmd_collect_archive(args, settings: Settings) -> int:
    with _connect(settings) as conn:
        models = tuple(args.model) if args.model else archive.DEFAULT_MODELS
        try:
            results = archive.collect_later(conn, settings, load_study(), models=models)
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
    for r in results:
        print(f"{r.site:<10} {r.status:<9} {r.message or ('run %s, %d rows' % (r.run_id, r.n_rows))}")
    return 1 if any(r.status == "failed" for r in results) else 0


def cmd_recover(args, settings: Settings) -> int:
    now = utc_now()
    with _connect(settings) as conn:
        results = collector.collect_missing(conn, settings, now.replace(minute=0, second=0, microsecond=0), now)
    if not results:
        print("nothing to recover: every site has a stored snapshot for this hour")
    for r in results:
        print(f"{r.site:<10} {r.status:<9} {r.message or ('run %s, %d rows' % (r.run_id, r.n_rows))}")
    return 0


def cmd_report(args, settings: Settings) -> int:
    with _connect(settings) as conn:
        print(queries.format_report(conn, load_study(), settings, utc_now()))
    return 0


def cmd_query(args, settings: Settings) -> int:
    with _connect(settings) as conn:
        try:
            rows = queries.run_query(conn, args.id, load_study(), settings)
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
    if not rows:
        print("(no rows)")
        return 0
    cols = list(rows[0])
    print(" | ".join(cols))
    for r in rows[: args.limit]:
        print(" | ".join("" if r[c] is None else str(r[c]) for c in cols))
    if len(rows) > args.limit:
        print(f"... {len(rows) - args.limit} more rows (use --limit)")
    return 0


def cmd_rebuild(args, settings: Settings) -> int:
    with _connect(settings) as conn:
        db.init_db(conn)
        res = rebuild.rebuild_from_raw(conn, settings.raw_dir)
        sums = rebuild.table_checksums(conn)
    print(f"replayed {res.replayed} stored responses, {res.duplicates} already present, {res.skipped} skipped; "
          f"{res.failures_logged} failed requests restored as failed runs")
    for item in res.corrupt:
        print(f"CORRUPT raw file (hash mismatch): {item}")
    for item in res.failed:
        print(f"FAILED: {item}")
    for table, (n, h) in sums.items():
        print(f"{table:<17} rows={n:<8} md5={h}")
    return 1 if res.corrupt or res.failed else 0


def cmd_checksum(args, settings: Settings) -> int:
    with _connect(settings) as conn:
        for table, (n, h) in rebuild.table_checksums(conn).items():
            print(f"{table:<17} rows={n:<8} md5={h}")
    return 0


def cmd_build_features(args, settings: Settings) -> int:
    from . import features
    with _connect(settings) as conn:
        counts = features.build_features(conn, settings, load_study(), utc_now())
    print("features:", ", ".join(f"{k}={v}" for k, v in counts.items()))
    return 0


def cmd_advise(args, settings: Settings) -> int:
    from . import advise, features
    study = load_study()
    with _connect(settings) as conn:
        features.build_features(conn, settings, study, utc_now())
        n = advise.generate_recommendations(conn, settings, args.ruleset)
        n["missing"] = advise.add_missing_days(conn, study.target_dates, utc_now(), args.ruleset)
    print("recommendations stored:", ", ".join(f"{k}={v}" for k, v in n.items()))
    return 0


def cmd_analyze(args, settings: Settings) -> int:
    from .analysis import FinalAlreadyRun, InsufficientData, run_analysis
    study = load_study()
    with _connect(settings) as conn:
        from . import features
        features.build_features(conn, settings, study, utc_now())
        try:
            r = run_analysis(conn, settings, study, Path(args.out), final=args.final, force_final=args.force_final)
        except (InsufficientData, FinalAlreadyRun) as exc:
            print(f"STOP: {exc}", file=sys.stderr)
            return 3
    print(Path(args.out, "summary.md").read_text(encoding="utf-8"))
    print(f"full results: {Path(args.out, 'results.json')}  figures: {len(r.get('figures', []))}")
    return 0


def cmd_export_snapshot(args, settings: Settings) -> int:
    from . import export
    with _connect(settings) as conn:
        sums = export.export_snapshot(conn, Path(args.out))
    for name, h in sums.items():
        print(f"{h}  {name}")
    return 0


def cmd_serve(args, settings: Settings) -> int:
    import uvicorn
    from .api import create_app
    print(f"dashboard: http://{args.host}:{args.port}/   (API docs: /docs)")
    uvicorn.run(create_app(settings), host=args.host, port=args.port, log_level="info")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="irrigation", description="Weather-based irrigation advisor - collection, quality, analysis, application")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="apply migrations and insert the 4 study sites").set_defaults(fn=cmd_init_db)

    c = sub.add_parser("collect", help="collect one round now (all sites or --site)")
    c.add_argument("--site", action="append", help="site name (repeatable)")
    c.add_argument("--slot", help="override nominal slot, ISO time with offset (default: now)")
    c.set_defaults(fn=cmd_collect)

    r = sub.add_parser("run", help="collect automatically every hour at minute 05 (foreground service)")
    r.add_argument("--wait", action="store_true", help="do not collect immediately, wait for the next slot")
    r.set_defaults(fn=cmd_run)

    sub.add_parser("status", help="counts per site").set_defaults(fn=cmd_status)

    l = sub.add_parser("runs", help="list recent collection runs")
    l.add_argument("--limit", type=int, default=20)
    l.set_defaults(fn=cmd_runs)

    s = sub.add_parser("show", help="retrieve a stored record with full provenance")
    s.add_argument("--site", default="Fergana")
    s.add_argument("--run-id", type=int)
    s.add_argument("--hours", type=int, default=12, help="number of hourly rows to print")
    s.add_argument("--all", action="store_true", help="start from the first stored hour instead of the current hour")
    s.set_defaults(fn=cmd_show)

    v = sub.add_parser("verify", help="re-check hash/raw file/manifest/row count of a stored record")
    v.add_argument("--site", default="Fergana")
    v.add_argument("--run-id", type=int)
    v.set_defaults(fn=cmd_verify)

    pr = sub.add_parser("probe", help="live API check: which variables does the model return?")
    pr.add_argument("--site")
    pr.add_argument("--save", help="write a JSON summary to this path (evidence)")
    pr.set_defaults(fn=cmd_probe)
    ca = sub.add_parser("collect-archive", help="retrieve the later source version (archive) -> later_estimates")
    ca.add_argument("--model", action="append", help="best_match (default) and/or era5")
    ca.set_defaults(fn=cmd_collect_archive)

    sub.add_parser("recover", help="collect only sites without a stored snapshot this hour").set_defaults(fn=cmd_recover)
    sub.add_parser("report", help="collection completeness, data-target progress, quality issues").set_defaults(fn=cmd_report)
    q = sub.add_parser("query", help="run a named SQL query (S1..S7)")
    q.add_argument("id")
    q.add_argument("--limit", type=int, default=40)
    q.set_defaults(fn=cmd_query)
    sub.add_parser("rebuild", help="rebuild the database from data/raw (offline) and print table checksums").set_defaults(fn=cmd_rebuild)
    sub.add_parser("checksum", help="print row counts and md5 checksums of the data tables").set_defaults(fn=cmd_checksum)
    bf = sub.add_parser("build-features", help="build leakage-safe daily features (cutoff-passed days only)")
    bf.set_defaults(fn=cmd_build_features)
    ad = sub.add_parser("advise", help="build features and store irrigation recommendations (rules)")
    ad.add_argument("--ruleset", default="v1")
    ad.set_defaults(fn=cmd_advise)
    an = sub.add_parser("analyze", help="run the CP3 analysis (stops if data are insufficient)")
    an.add_argument("--out", default="reports")
    an.add_argument("--final", action="store_true", help="evaluate the test partition (config/study.json) ONCE")
    an.add_argument("--force-final", action="store_true", help="repeat the final evaluation (logged as forced)")
    an.set_defaults(fn=cmd_analyze)
    ex = sub.add_parser("export-snapshot", help="write a frozen CSV.gz snapshot with SHA256SUMS")
    ex.add_argument("--out", default="exports/snapshot")
    ex.set_defaults(fn=cmd_export_snapshot)
    sv = sub.add_parser("serve", help="start the local dashboard + API (default 127.0.0.1:8000)")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8000)
    sv.set_defaults(fn=cmd_serve)
    return p


def _safe_console() -> None:
    """Windows consoles often use a legacy code page (e.g. cp1251) that cannot print θ, ° or ₀; `show` crashed there.
    Replace unprintable characters instead of raising UnicodeEncodeError (found 2026-12-11 while preparing the report)."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and (stream.encoding or "").lower().replace("-", "") != "utf8":
            stream.reconfigure(errors="replace")


def main(argv: list[str] | None = None) -> int:
    _safe_console()
    args = build_parser().parse_args(argv)
    settings = Settings.from_env()
    return args.fn(args, settings)
