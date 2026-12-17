"""Async PostgreSQL access primitives.

Repositories depend on tiny structural protocols (:class:`Database` and
:class:`QueryExecutor`) rather than on a concrete pool, which keeps SQL
adapters deterministic and testable offline. No connection is opened at import
time; pools are created lazily on first use and can be closed during shutdown.
"""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, Protocol, runtime_checkable

import psycopg
from psycopg_pool import AsyncConnectionPool

from convai.errors import ConfigurationError
from convai.settings import Settings, get_settings

Params = tuple[Any, ...] | dict[str, Any] | None


@runtime_checkable
class QueryExecutor(Protocol):
    async def execute(self, query: str, params: Params = None) -> int: ...
    async def fetchone(self, query: str, params: Params = None) -> tuple[Any, ...] | None: ...
    async def fetchall(self, query: str, params: Params = None) -> list[tuple[Any, ...]]: ...


@runtime_checkable
class Database(Protocol):
    def transaction(self) -> Any: ...
    def advisory_lock(self, lock_id: int) -> Any: ...


class _PsycopgSession:
    """Runs parameterized statements on one psycopg connection/cursor."""

    def __init__(self, connection: Any) -> None:
        self._connection = connection

    async def execute(self, query: str, params: Params = None) -> int:
        async with self._connection.cursor() as cursor:
            await cursor.execute(query, params)
            rowcount = getattr(cursor, "rowcount", None)
            if rowcount is None or rowcount < 0:
                return 0
            return int(rowcount)

    async def fetchone(self, query: str, params: Params = None) -> tuple[Any, ...] | None:
        async with self._connection.cursor() as cursor:
            await cursor.execute(query, params)
            row = await cursor.fetchone()
        return tuple(row) if row is not None else None

    async def fetchall(self, query: str, params: Params = None) -> list[tuple[Any, ...]]:
        async with self._connection.cursor() as cursor:
            await cursor.execute(query, params)
            rows = await cursor.fetchall()
        return [tuple(row) for row in rows]


def _validate_dsn(dsn: str) -> str:
    cleaned = str(dsn or "").strip()
    if not cleaned or "replace_with" in cleaned.lower():
        raise ConfigurationError("POSTGRES_DB_URL is required for database operations")
    return cleaned


class PostgresDatabase:
    """Lazy pooled PostgreSQL database used by API/worker/console processes."""

    def __init__(
        self,
        dsn: str,
        *,
        min_size: int = 1,
        max_size: int = 10,
        open_timeout: float = 10.0,
        connect_timeout: int = 10,
    ) -> None:
        self._dsn = _validate_dsn(dsn)
        if min_size < 0 or max_size < 1 or min_size > max_size:
            raise ValueError("Invalid database pool size configuration")
        self._min_size = min_size
        self._max_size = max_size
        self._open_timeout = open_timeout
        self._connect_timeout = connect_timeout
        self._pool: AsyncConnectionPool | None = None
        self._lock = asyncio.Lock()
        self._closed = False

    @property
    def is_open(self) -> bool:
        return self._pool is not None and not self._closed

    async def open(self) -> None:
        await self._ensure_pool()

    async def _ensure_pool(self) -> AsyncConnectionPool:
        if self._closed:
            raise ConfigurationError("Database pool has been closed")
        if self._pool is not None:
            return self._pool
        async with self._lock:
            if self._pool is not None:
                return self._pool
            pool = AsyncConnectionPool(
                conninfo=self._dsn,
                min_size=self._min_size,
                max_size=self._max_size,
                open=False,
                kwargs={"connect_timeout": self._connect_timeout},
                name="convai-pool",
            )
            await pool.open(wait=True, timeout=self._open_timeout)
            self._pool = pool
        return self._pool

    async def close(self) -> None:
        self._closed = True
        pool, self._pool = self._pool, None
        if pool is not None:
            await pool.close()

    @asynccontextmanager
    async def lifespan(self) -> AsyncIterator[PostgresDatabase]:
        await self.open()
        try:
            yield self
        finally:
            await self.close()

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[_PsycopgSession]:
        pool = await self._ensure_pool()
        async with pool.connection() as connection:
            async with connection.transaction():
                yield _PsycopgSession(connection)

    @asynccontextmanager
    async def advisory_lock(self, lock_id: int) -> AsyncIterator[None]:
        pool = await self._ensure_pool()
        async with pool.connection() as connection:
            async with connection.cursor() as cursor:
                await cursor.execute("SELECT pg_advisory_lock(%s)", (int(lock_id),))
            await connection.commit()
            try:
                yield
            finally:
                try:
                    async with connection.cursor() as cursor:
                        await cursor.execute("SELECT pg_advisory_unlock(%s)", (int(lock_id),))
                    await connection.commit()
                except Exception:  # pragma: no cover - connection already broken
                    # A broken connection releases its session lock on the server.
                    pass


class DirectAsyncDatabase:
    """Opens one autocommit connection per operation.

    Used by legacy compatibility facades and small scripts so they share the
    same repository SQL while preserving their historical per-call connection
    behavior. Long-running services should use :class:`PostgresDatabase`.
    """

    def __init__(
        self,
        dsn: str,
        *,
        autocommit: bool = True,
        connect_timeout: int = 10,
    ) -> None:
        self._dsn = _validate_dsn(dsn)
        self._autocommit = autocommit
        self._connect_timeout = connect_timeout

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[_PsycopgSession]:
        connection = await psycopg.AsyncConnection.connect(
            self._dsn,
            autocommit=self._autocommit,
            connect_timeout=self._connect_timeout,
        )
        async with connection:
            yield _PsycopgSession(connection)

    @asynccontextmanager
    async def advisory_lock(self, lock_id: int) -> AsyncIterator[None]:
        connection = await psycopg.AsyncConnection.connect(
            self._dsn,
            autocommit=True,
            connect_timeout=self._connect_timeout,
        )
        async with connection:
            async with connection.cursor() as cursor:
                await cursor.execute("SELECT pg_advisory_lock(%s)", (int(lock_id),))
            try:
                yield
            finally:
                try:
                    async with connection.cursor() as cursor:
                        await cursor.execute("SELECT pg_advisory_unlock(%s)", (int(lock_id),))
                except Exception:  # pragma: no cover - connection already broken
                    pass


def database_from_settings(
    settings: Settings | None = None, *, pooled: bool = True
) -> PostgresDatabase | DirectAsyncDatabase:
    """Build a database adapter from validated settings without connecting."""
    settings = settings or get_settings()
    dsn = settings.postgres_db_url
    if not pooled:
        return DirectAsyncDatabase(dsn)
    return PostgresDatabase(
        dsn,
        min_size=settings.db_pool_min_size,
        max_size=settings.db_pool_max_size,
    )


__all__ = [
    "Database",
    "DirectAsyncDatabase",
    "Params",
    "PostgresDatabase",
    "QueryExecutor",
    "database_from_settings",
]
