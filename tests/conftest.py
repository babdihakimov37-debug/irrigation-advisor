import os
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
