"""PostgreSQL driver (asyncpg)."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import List

import asyncpg

from ortho.config import DatabaseConfig
from ortho.db.db_driver import Driver, Queries
from ortho.db.storage import schema_path

log = logging.getLogger("ortho_scraper.storage.postgres")


def _affected(status: str) -> int:
    """Parse asyncpg's command status ('INSERT 0 5') into the row count."""
    try:
        return int(status.split()[-1])
    except (ValueError, IndexError):
        return 0


class _PostgresQueries(Queries):
    """Over a pool or a single connection: asyncpg gives both the same methods."""

    def __init__(self, target):
        self._target = target

    async def fetch(self, sql: str, *args) -> List[dict]:
        return [dict(r) for r in await self._target.fetch(sql, *args)]

    async def execute(self, sql: str, *args) -> int:
        return _affected(await self._target.execute(sql, *args))

    async def executemany(self, sql: str, rows: List[tuple]) -> None:
        await self._target.executemany(sql, rows)


class PostgresDriver(_PostgresQueries, Driver):
    FEAST_DATES_SQL = """FROM saints s,
                              LATERAL json_array_elements_text(s.feast_day::json) AS je(value)
                         WHERE s.feast_day IS NOT NULL AND left(s.feast_day, 1) = '['"""

    @classmethod
    async def connect(cls, cfg: DatabaseConfig) -> "PostgresDriver":
        pool = await asyncpg.create_pool(
            min_size=cfg.pool_min_size,
            max_size=cfg.pool_max_size,
            **cfg.dsn_kwargs(),
        )
        log.info("Connected to PostgreSQL database %r.", cfg.name)
        return cls(pool)

    @staticmethod
    def in_array(param: str, pg_type: str) -> str:
        return f"= ANY({param}::{pg_type}[])"

    @asynccontextmanager
    async def transaction(self):
        async with self._target.acquire() as conn:
            async with conn.transaction():
                yield _PostgresQueries(conn)

    async def apply_schema(self) -> None:
        with open(schema_path("schema.postgres.sql"), "r", encoding="utf-8") as fh:
            await self._target.execute(fh.read())
        log.info("Schema ensured.")

    async def close(self) -> None:
        await self._target.close()
