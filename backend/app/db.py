from contextlib import contextmanager

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pymongo import MongoClient

from .config import Settings
from .timing import timed


class Databases:
    def __init__(self, settings: Settings):
        # Pool opens lazily so a stopped server gives a clear error per request
        self.pg = ConnectionPool(
            settings.pg_dsn,
            min_size=1,
            max_size=settings.pg_pool_max,
            # No server-side prepared statements: after five runs PostgreSQL may switch a prepared search to a
            # generic plan that ignores the values (a broad text count went from 54 ms to 5 s on 1M)
            kwargs={'row_factory': dict_row, 'prepare_threshold': None},
            open=False,
        )
        self.mongo_client = MongoClient(settings.mongo_uri, serverSelectionTimeoutMS=5000, tz_aware=True)
        self.mongo = self.mongo_client[settings.mongo_db]
        self.pg_wait_seconds = settings.pg_wait_seconds

    def open(self) -> None:
        self.pg.open(wait=False)

    def close(self) -> None:
        self.pg.close()
        self.mongo_client.close()

    @contextmanager
    def transaction(self):
        # One connection and one transaction; commits on success, rolls back on error
        with self.pg.connection(timeout=self.pg_wait_seconds) as conn:
            with conn.transaction():
                yield conn


def pg_execute(conn, sql: str, params=None):
    with timed('pg'):
        return conn.execute(sql, params)


def pg_one(conn, sql: str, params=None):
    with timed('pg'):
        return conn.execute(sql, params).fetchone()
