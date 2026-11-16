"""Named SQL queries (sql/S*.sql) and the data-collection progress report built on them."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg

from .config import REPO_ROOT, Settings
from .study import StudyConfig
from .timeutil import local_date

SQL_DIR = REPO_ROOT / "sql"
QUERY_FILES = {
    "S1": "S1_collection_completeness.sql",
    "S2": "S2_snapshot_freshness.sql",
    "S3": "S3_forecast_vs_later.sql",
    "S4": "S4_recommendation_distribution.sql",
    "S5": "S5_rain_term_effect.sql",
    "S6": "S6_quality_issues.sql",
    "S7": "S7_rolling_et0.sql",
}


def run_query(conn: psycopg.Connection, qid: str, study: StudyConfig, settings: Settings,
              start: date | None = None, end: date | None = None, **extra: Any) -> list[dict]:
    qid = qid.upper()
    if qid not in QUERY_FILES:
        raise ValueError(f"unknown query {qid!r}; available: {', '.join(sorted(QUERY_FILES))}")
    path = SQL_DIR / QUERY_FILES[qid]
    if not path.is_file():
        raise ValueError(f"query {qid} is not available in this checkpoint ({path.name} missing)")
    params = {"start": start or study.start, "end": end or study.end, "model": settings.model_label,
              "horizon": "H1", "ruleset": "v1", "source_model": "best_match", **extra}
    return conn.execute(path.read_text(encoding="utf-8"), params).fetchall()


def due_target_dates(study: StudyConfig, now: datetime) -> list[date]:
    """Target dates D whose day-ahead cutoff (13:00 UTC on D-1) has already passed."""
    out = []
    for d in study.target_dates:
        cutoff = datetime.combine(d - timedelta(days=1), datetime.min.time()).replace(hour=13, tzinfo=now.tzinfo)
        if cutoff <= now:
            out.append(d)
    return out


@dataclass
class Progress:
    due_dates: int
    per_site: dict[str, int]           # usable site-days per site
    total_usable: int
    total_due: int
    target_total: int
    target_per_site: int

    @property
    def per_site_ok(self) -> bool:
        return all(v >= self.target_per_site for v in self.per_site.values()) if self.per_site else False


def progress(conn: psycopg.Connection, study: StudyConfig, settings: Settings, now: datetime) -> Progress:
    due = due_target_dates(study, now)
    if not due:
        return Progress(0, {}, 0, 0, study.min_usable_site_days, study.min_dates_per_site)
    rows = run_query(conn, "S2", study, settings, start=due[0], end=due[-1])
    per_site: dict[str, int] = {}
    for r in rows:
        per_site[r["site"]] = per_site.get(r["site"], 0) + (1 if r["usable"] else 0)
    return Progress(len(due), per_site, sum(per_site.values()), len(rows),
                    study.min_usable_site_days, study.min_dates_per_site)


def format_report(conn: psycopg.Connection, study: StudyConfig, settings: Settings, now: datetime) -> str:
    lines: list[str] = []
    c = conn.execute(
        "SELECT count(*) FILTER (WHERE endpoint='forecast' AND status IN ('ok','partial')) AS fc_ok,"
        " count(*) FILTER (WHERE endpoint='forecast' AND status='failed') AS fc_failed,"
        " count(*) FILTER (WHERE endpoint='archive' AND status IN ('ok','partial')) AS ar_ok,"
        " count(*) FILTER (WHERE endpoint='archive' AND status='failed') AS ar_failed,"
        " (SELECT count(*) FROM hourly_forecasts) AS hours_fc, (SELECT count(*) FROM later_estimates) AS later"
        " FROM collection_runs").fetchone()
    lines += ["DATA COLLECTION REPORT  (" + now.strftime("%Y-%m-%d %H:%MZ") + ")", "=" * 64,
              f"forecast snapshots : {c['fc_ok']} stored, {c['fc_failed']} failed  ({c['hours_fc']} hourly rows)",
              f"archive retrievals : {c['ar_ok']} stored, {c['ar_failed']} failed  ({c['later']} later estimates)", ""]

    today = local_date(now)
    s1_end = min(today, study.end)
    lines.append("S1  completeness of hourly snapshots (local days up to today)")
    s1 = run_query(conn, "S1", study, settings, start=study.start, end=max(s1_end, study.start))
    by_site: dict[str, list[dict]] = {}
    for r in s1:
        by_site.setdefault(r["site"], []).append(r)
    for site, rows in by_site.items():
        rows = [r for r in rows if r["local_day"] <= today]
        exp, col = sum(r["expected"] for r in rows), sum(r["collected"] for r in rows)
        low = [f"{r['local_day']:%m-%d}:{r['collected']}/{r['expected']}" for r in rows if r["collected"] < r["expected"]]
        lines.append(f"  {site:<10} {col}/{exp} slots ({100.0 * col / exp if exp else 0:.1f}%)"
                     + (f"   incomplete days: {', '.join(low[:6])}{' ...' if len(low) > 6 else ''}" if low else ""))

    p = progress(conn, study, settings, now)
    lines += ["", "S2  day-ahead data target (usable site-days; usable = fresh snapshot, >=22 valid hours, soil at cutoff)",
              f"  target dates whose cutoff has passed: {p.due_dates} of {len(study.target_dates)}"]
    for site, n in p.per_site.items():
        lines.append(f"  {site:<10} {n}/{p.due_dates} usable   (objective O1: >= {p.target_per_site} of {len(study.target_dates)})")
    lines.append(f"  TOTAL      {p.total_usable}/{p.total_due} usable   (objective O1: >= {p.target_total} of {4 * len(study.target_dates)})")

    lines += ["", "S6  rejected / flagged values"]
    s6 = run_query(conn, "S6", study, settings)
    if not s6:
        lines.append("  none")
    for r in s6[:12]:
        lines.append(f"  {r['site']:<10} {r['issue_type']:<18} {r['variable']:<28} n={r['n']} rejected={r['rejected']}")
    return "\n".join(lines)
