import os
from pathlib import Path

# tests exercise the ORIGINAL study design (16 Nov-12 Dec); the live window in config/study.json may differ
os.environ.setdefault("STUDY_CONFIG", str(Path(__file__).parent / "fixtures" / "study_original.json"))
import uuid

import psycopg
import pytest

from irrigation import db
from irrigation.config import Settings

BASE_URL = os.getenv("TEST_DATABASE_URL", "postgresql://irrigation:irrigation_local_pw@localhost:5432/irrigation")


@pytest.fixture()
def schema_url():
    """Throw-away schema inside the local PostgreSQL: full isolation between tests, real constraints/triggers."""
    schema = "t_" + uuid.uuid4().hex[:12]
    try:
        admin = psycopg.connect(BASE_URL, autocommit=True)
    except psycopg.OperationalError as exc:
        pytest.skip(f"PostgreSQL not reachable at TEST_DATABASE_URL ({exc}); start it with `docker compose up -d db`")
    admin.execute(f'CREATE SCHEMA "{schema}"')
    sep = "&" if "?" in BASE_URL else "?"
    yield schema, f"{BASE_URL}{sep}options=-c%20search_path%3D{schema}"
    admin.execute(f'DROP SCHEMA "{schema}" CASCADE')
    admin.close()


@pytest.fixture()
def conn(schema_url):
    schema, _ = schema_url
    c = db.connect(BASE_URL, schema=schema)
    db.init_db(c)
    yield c
    c.close()


@pytest.fixture()
def settings(schema_url, tmp_path):
    _, url = schema_url
    return Settings(database_url=url, raw_dir=tmp_path / "raw", request_delay_s=0, backoff_base_s=0,
                    max_retries=3, code_version="test-0000000000000000000000000000000000000000")


@pytest.fixture()
def make_conn():
    """Factory for additional isolated schemas (e.g. to rebuild a database from raw files)."""
    created = []
    admin = psycopg.connect(BASE_URL, autocommit=True)

    def factory():
        schema = "t_" + uuid.uuid4().hex[:12]
        admin.execute(f'CREATE SCHEMA "{schema}"')
        c = db.connect(BASE_URL, schema=schema)
        db.init_db(c)
        created.append((schema, c))
        return c

    yield factory
    for schema, c in created:
        c.close()
        admin.execute(f'DROP SCHEMA "{schema}" CASCADE')
    admin.close()


def _make_study_db(tmp_path_factory, **kw):
    from synth import build_synthetic_study
    schema = "t_study_" + uuid.uuid4().hex[:8]
    try:
        admin = psycopg.connect(BASE_URL, autocommit=True)
    except psycopg.OperationalError as exc:
        pytest.skip(f"PostgreSQL not reachable ({exc})")
    admin.execute(f'CREATE SCHEMA "{schema}"')
    c = db.connect(BASE_URL, schema=schema)
    db.init_db(c)
    sep = "&" if "?" in BASE_URL else "?"
    s = Settings(database_url=f"{BASE_URL}{sep}options=-c%20search_path%3D{schema}", raw_dir=tmp_path_factory.mktemp("raw"),
                 request_delay_s=0, backoff_base_s=0, max_retries=3, code_version="test-" + "0" * 36)
    settings, study = build_synthetic_study(c, s, **kw)
    return admin, schema, c, settings, study


@pytest.fixture(scope="session")
def study_db(tmp_path_factory):
    """SYNTHETIC study database (tests/synth.py): 4 sites, snapshots 14 Nov-4 Dec + archive, built by the real code."""
    admin, schema, c, settings, study = _make_study_db(tmp_path_factory)
    yield c, settings, study
    c.close(); admin.execute(f'DROP SCHEMA "{schema}" CASCADE'); admin.close()


@pytest.fixture()
def study_db_full(tmp_path_factory):
    """SYNTHETIC database that also contains the test partition (7-12 Dec). Function-scoped: tests may consume the 'once' rule."""
    from datetime import date, datetime, timezone
    admin, schema, c, settings, study = _make_study_db(
        tmp_path_factory, last_snapshot_day=date(2026, 12, 12), archive_now=datetime(2026, 12, 13, 7, tzinfo=timezone.utc))
    yield c, settings, study
    c.close(); admin.execute(f'DROP SCHEMA "{schema}" CASCADE'); admin.close()
