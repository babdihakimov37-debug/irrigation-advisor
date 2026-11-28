"""PostgreSQL access: connection, migrations, site seeding."""
from __future__ import annotations

from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from .sites import SITES

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"


def connect(database_url: str, schema: str | None = None) -> psycopg.Connection:
    """Autocommit connection; atomic blocks use `with conn.transaction():`.

    `schema` pins search_path (used by the tests to get an isolated, throw-away schema)."""
    options = f"-c search_path={schema}" if schema else None
    conn = psycopg.connect(database_url, autocommit=True, row_factory=dict_row, options=options)
    # Session time zone is pinned to UTC so timestamptz values and ::date casts do not depend on the server's
    # TimeZone setting (Windows installers default to the OS zone, e.g. Asia/Tashkent; Docker/CI use UTC).
    conn.execute("SET TIME ZONE 'UTC'")
    return conn


def apply_migrations(conn: psycopg.Connection, directory: Path = MIGRATIONS_DIR) -> list[str]:
    """Apply *.sql files in name order, once each. Returns the names applied now."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        " name TEXT PRIMARY KEY, applied_at_utc TIMESTAMPTZ NOT NULL DEFAULT now())"
    )
    done = {r["name"] for r in conn.execute("SELECT name FROM schema_migrations")}
    applied: list[str] = []
    for path in sorted(Path(directory).glob("*.sql")):
        if path.name in done:
            continue
        with conn.transaction():
            conn.execute(path.read_text(encoding="utf-8"))
            conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (path.name,))
        applied.append(path.name)
    return applied


def seed_sites(conn: psycopg.Connection) -> int:
    """Insert the four study sites (idempotent)."""
    n = 0
    for s in SITES:
        cur = conn.execute(
            "INSERT INTO sites (name, region, latitude, longitude, timezone) VALUES (%s,%s,%s,%s,%s) "
            "ON CONFLICT (name) DO NOTHING",
            (s.name, s.region, s.latitude, s.longitude, s.timezone),
        )
        n += cur.rowcount
    return n


def init_db(conn: psycopg.Connection) -> tuple[list[str], int]:
    applied = apply_migrations(conn)
    return applied, seed_sites(conn)
