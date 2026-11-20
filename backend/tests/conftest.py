import os
import sys
import uuid
from pathlib import Path

import psycopg
import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
load_dotenv(BACKEND / '.env')

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

TEST_DSN = os.environ.get('CHESSMASTER_TEST_PG_DSN', '').strip()
TEST_PREFIX = 'tst_'


def _settings(dsn: str, wait: float = 10.0) -> Settings:
    return Settings(
        pg_dsn=dsn,
        mongo_uri=os.environ.get('CHESSMASTER_MONGO_URI', 'mongodb://localhost:27017'),
        mongo_db=os.environ.get('CHESSMASTER_TEST_MONGO_DB', 'chessmaster_backend_test'),
        session_days=7,
        cookie_secure=False,
        pg_pool_max=5,
        pg_wait_seconds=wait,
    )


@pytest.fixture
def offline_client():
    # App with an unreachable database, for tests that never touch it
    app = create_app(_settings('host=127.0.0.1 port=1 dbname=none user=none connect_timeout=1', wait=1.0))
    with TestClient(app) as client:
        yield client


@pytest.fixture(scope='session')
def test_dsn():
    if not TEST_DSN:
        pytest.skip('CHESSMASTER_TEST_PG_DSN is not set')
    try:
        with psycopg.connect(TEST_DSN, connect_timeout=3) as conn:
            conn.execute('SELECT 1 FROM app_session LIMIT 1')
    except psycopg.Error as exc:
        pytest.skip(f'Test database not ready: {exc.__class__.__name__}')
    return TEST_DSN


@pytest.fixture
def client(test_dsn):
    app = create_app(_settings(test_dsn))
    with TestClient(app) as c:
        yield c


@pytest.fixture
def make_username(test_dsn):
    created = []

    def factory() -> str:
        name = TEST_PREFIX + uuid.uuid4().hex[:12]
        created.append(name)
        return name

    yield factory
    # Remove only the accounts this test created; sessions cascade
    if created:
        with psycopg.connect(test_dsn) as conn:
            conn.execute('DELETE FROM users WHERE lower(username) = ANY(%s)', ([n.lower() for n in created],))


@pytest.fixture
def db_conn(test_dsn):
    with psycopg.connect(test_dsn, autocommit=True) as conn:
        yield conn
