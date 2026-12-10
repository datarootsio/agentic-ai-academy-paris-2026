"""Postgres access for hybrid retrieval.

Provides a lazily-created connection pool and a small SQL loader that reads the
shared statements under the repo's ``db/sql`` directory (the same files used by
the ingestion scripts).

Authentication mirrors the scripts: use ``PGPASSWORD`` when set, otherwise fetch
an Azure AD access token via the ``az`` CLI. AAD tokens expire (~60-75 min), so
the token is cached for a shorter window and the pool is rebuilt when a fresh
token is issued. Existing Postgres connections stay valid past token expiry
(the token is only checked at connect time); only newly opened connections need
the refreshed credential. Setting ``PGPASSWORD`` sidesteps this entirely.
"""

from __future__ import annotations

import subprocess
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

import psycopg
from psycopg_pool import ConnectionPool

from app.config import PostgresSettings, get_settings


SQL_DIR = Path(__file__).resolve().parents[3] / "db" / "sql"
AZURE_POSTGRES_TOKEN_RESOURCE = "https://ossrdbms-aad.database.windows.net"
TOKEN_CACHE_SECONDS = 50 * 60  # refresh comfortably before the ~60 min expiry


@lru_cache(maxsize=64)
def load_sql(name: str) -> str:
    """Read a statement from db/sql (cached for the process lifetime)."""

    return (SQL_DIR / name).read_text(encoding="utf-8")


class Database:
    """Owns a Postgres connection pool with AAD-token-aware credentials."""

    def __init__(self, settings: PostgresSettings) -> None:
        self._settings = settings
        self._lock = threading.Lock()
        self._pool: ConnectionPool | None = None
        self._pool_password: str | None = None
        self._token: str | None = None
        self._token_expires_at: float = 0.0

    def _resolve_password(self) -> str:
        if self._settings.password is not None:
            return self._settings.password.get_secret_value()

        now = time.monotonic()
        if self._token is None or now >= self._token_expires_at:
            self._token = self._fetch_aad_token()
            self._token_expires_at = now + TOKEN_CACHE_SECONDS

        return self._token

    @staticmethod
    def _fetch_aad_token() -> str:
        return subprocess.check_output(
            [
                "az",
                "account",
                "get-access-token",
                "--resource",
                AZURE_POSTGRES_TOKEN_RESOURCE,
                "--query",
                "accessToken",
                "--output",
                "tsv",
            ],
            text=True,
        ).strip()

    def _build_pool(self, password: str) -> ConnectionPool:
        conninfo = psycopg.conninfo.make_conninfo(
            host=self._settings.host or "",
            port=self._settings.port,
            dbname=self._settings.database,
            user=self._settings.user or "",
            password=password,
            sslmode="require",
            connect_timeout=20,
        )
        pool = ConnectionPool(
            conninfo,
            min_size=1,
            max_size=8,
            max_lifetime=TOKEN_CACHE_SECONDS,
            open=True,
            name="candy-hybrid",
        )
        return pool

    def _get_pool(self) -> ConnectionPool:
        password = self._resolve_password()
        with self._lock:
            if self._pool is None or password != self._pool_password:
                if self._pool is not None:
                    self._pool.close()
                self._pool = self._build_pool(password)
                self._pool_password = password
            return self._pool

    @contextmanager
    def connection(self) -> Iterator[psycopg.Connection]:
        pool = self._get_pool()
        with pool.connection() as conn:
            yield conn

    def close(self) -> None:
        with self._lock:
            if self._pool is not None:
                self._pool.close()
                self._pool = None
                self._pool_password = None


@lru_cache(maxsize=1)
def get_database() -> Database:
    return Database(get_settings().postgres)
