"""Retrieval of collected records (read-only queries used by the CLI and the tests)."""
from __future__ import annotations

import psycopg


def list_runs(conn: psycopg.Connection, limit: int = 20) -> list[dict]:
    return conn.execute(
        "SELECT r.run_id, s.name AS site, r.requested_at_utc, r.received_at_utc, r.status, r.http_status, "
        "r.n_rows, r.n_missing_values, r.n_rejected_values, r.attempts, r.model "
        "FROM collection_runs r JOIN sites s USING (site_id) ORDER BY r.run_id DESC LIMIT %s",
        (limit,),
    ).fetchall()


def get_run(conn: psycopg.Connection, run_id: int) -> dict | None:
    return conn.execute(
        "SELECT r.*, s.name AS site, s.grid_latitude, s.grid_longitude, s.grid_elevation_m "
        "FROM collection_runs r JOIN sites s USING (site_id) WHERE r.run_id=%s",
        (run_id,),
    ).fetchone()


def latest_run(conn: psycopg.Connection, site_name: str, stored_only: bool = True) -> dict | None:
    row = conn.execute(
        "SELECT r.run_id FROM collection_runs r JOIN sites s USING (site_id) "
        "WHERE lower(s.name)=lower(%s) AND (NOT %s OR r.status IN ('ok','partial')) "
        "ORDER BY r.received_at_utc DESC NULLS LAST, r.run_id DESC LIMIT 1",
        (site_name, stored_only),
    ).fetchone()
    return get_run(conn, row["run_id"]) if row else None


def get_hourly(conn: psycopg.Connection, run_id: int, limit: int | None = None, from_time=None) -> list[dict]:
    return conn.execute(
        "SELECT * FROM hourly_forecasts WHERE run_id=%s AND (%s::timestamptz IS NULL OR valid_time_utc >= %s) "
        "ORDER BY valid_time_utc LIMIT %s",
        (run_id, from_time, from_time, limit),
    ).fetchall()


def get_issues(conn: psycopg.Connection, run_id: int) -> list[dict]:
    return conn.execute(
        "SELECT issue_type, variable, valid_time_utc, value, detail, rejected "
        "FROM data_quality_issues WHERE run_id=%s ORDER BY issue_id",
        (run_id,),
    ).fetchall()


def counts(conn: psycopg.Connection) -> dict:
    return conn.execute(
        "SELECT (SELECT count(*) FROM collection_runs) AS runs, "
        "(SELECT count(*) FROM collection_runs WHERE status IN ('ok','partial')) AS stored_runs, "
        "(SELECT count(*) FROM collection_runs WHERE status='failed') AS failed_runs, "
        "(SELECT count(*) FROM hourly_forecasts) AS hourly_rows, "
        "(SELECT count(*) FROM data_quality_issues) AS issues"
    ).fetchone()
