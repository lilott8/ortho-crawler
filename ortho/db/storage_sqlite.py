"""SQLite driver (aiosqlite, SQLite 3.35 or newer for RETURNING).

SQLite has no array type, so lists are stored as JSON arrays, and timestamps are
kept as ISO-8601 UTC strings.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import List

import aiosqlite

from ortho.config import DatabaseConfig
from ortho.db.db_driver import Driver, Queries
from ortho.db.storage import schema_path

log = logging.getLogger("ortho_scraper.storage.sqlite")


def _sql(sql: str) -> str:
    """PostgreSQL's ``$1`` placeholders are ``?1`` here."""
    return re.sub(r"\$(\d+)", r"?\1", sql)


def _bind(value):
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, (list, tuple)):
        return json.dumps(value)
    return value


class _SqliteQueries(Queries):
    """Runs statements on the connection; whoever opened the transaction commits."""

    def __init__(self, conn: aiosqlite.Connection):
        self._conn = conn

    async def fetch(self, sql: str, *args) -> List[dict]:
        async with self._conn.execute(_sql(sql), [_bind(a) for a in args]) as cur:
            return [dict(r) for r in await cur.fetchall()]

    async def execute(self, sql: str, *args) -> int:
        async with self._conn.execute(_sql(sql), [_bind(a) for a in args]) as cur:
            return cur.rowcount

    async def executemany(self, sql: str, rows: List[tuple]) -> None:
        await self._conn.executemany(_sql(sql), [[_bind(a) for a in r] for r in rows])


class SqliteDriver(_SqliteQueries, Driver):
    FEAST_DATES_SQL = """FROM saints s, json_each(s.feast_day) je
                         WHERE s.feast_day IS NOT NULL AND json_valid(s.feast_day)"""

    def __init__(self, conn: aiosqlite.Connection):
        super().__init__(conn)
        # One connection, so one transaction at a time.
        self._lock = asyncio.Lock()

    @classmethod
    async def connect(cls, cfg: DatabaseConfig) -> "SqliteDriver":
        # Create the parent directory so a configured path like "~/ortho/data.db"
        # works even on first run.
        parent = os.path.dirname(cfg.path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        conn = await aiosqlite.connect(cfg.path)
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA journal_mode=WAL")
        await conn.execute("PRAGMA foreign_keys=ON")
        log.info("Connected to SQLite database %r.", cfg.path)
        return cls(conn)

    @staticmethod
    def in_array(param: str, pg_type: str) -> str:
        return f"IN (SELECT value FROM json_each({param}))"

    @asynccontextmanager
    async def transaction(self):
        async with self._lock:
            try:
                await self._conn.execute("BEGIN")
                yield _SqliteQueries(self._conn)
            except BaseException:
                await self._conn.rollback()
                raise
            await self._conn.commit()

    async def execute(self, sql: str, *args) -> int:
        async with self.transaction() as q:
            return await q.execute(sql, *args)

    async def executemany(self, sql: str, rows: List[tuple]) -> None:
        async with self.transaction() as q:
            await q.executemany(sql, rows)

    async def close(self) -> None:
        await self._conn.close()

    async def apply_schema(self) -> None:
        with open(schema_path("schema.sqlite.sql"), "r", encoding="utf-8") as fh:
            ddl = fh.read()
        async with self._lock:
            # Migrate pre-removed_at databases first: the schema's partial index
            # references removed_at, so the column must exist before it runs.
            async with self._conn.execute("PRAGMA table_info(pages)") as cur:
                cols = {row[1] for row in await cur.fetchall()}
            if cols and "removed_at" not in cols:
                await self._conn.execute("ALTER TABLE pages ADD COLUMN removed_at TEXT")
            if cols and "media_paths" not in cols:
                await self._conn.execute(
                    "ALTER TABLE pages ADD COLUMN media_paths TEXT NOT NULL DEFAULT '[]'")
            if cols and "contributors" not in cols:
                await self._conn.execute(
                    "ALTER TABLE pages ADD COLUMN contributors TEXT NOT NULL DEFAULT '[]'")
            if cols and "attribution" not in cols:
                await self._conn.execute("ALTER TABLE pages ADD COLUMN attribution TEXT")
            # saints.qid must exist before the schema's saints_qid_idx runs.
            async with self._conn.execute("PRAGMA table_info(saints)") as cur:
                saint_cols = {row[1] for row in await cur.fetchall()}
            if saint_cols and "qid" not in saint_cols:
                await self._conn.execute("ALTER TABLE saints ADD COLUMN qid TEXT")
            if saint_cols and "description" not in saint_cols:
                await self._conn.execute("ALTER TABLE saints ADD COLUMN description TEXT")
            if saint_cols and "merged_into" not in saint_cols:
                await self._conn.execute(
                    "ALTER TABLE saints ADD COLUMN merged_into INTEGER REFERENCES saints(id)")
            # saint_claims gained `value` in its UNIQUE key. A pre-existing ledger
            # with the old 3-column key must be rebuilt — it's a derived ledger,
            # so re-ingest repopulates it.
            async with self._conn.execute("PRAGMA table_info(saint_claims)") as cur:
                sc_exists = bool(await cur.fetchall())
            if sc_exists and not await self._unique_covers_value("saint_claims"):
                log.warning("Rebuilding saint_claims for multi-valued UNIQUE key "
                            "(derived ledger; re-ingest repopulates).")
                await self._conn.execute("DROP TABLE saint_claims")
            # Icons refactor: drop the old-shape icon layer (rendition model + m2m
            # links + tags). No migration — disabled-by-default layer, no prod data.
            # Guarded by the old column so it fires once. favorites FKs icons, so it
            # goes too (empty); the schema recreates it.
            async with self._conn.execute("PRAGMA table_info(icons)") as cur:
                icon_cols = {row[1] for row in await cur.fetchall()}
            if icon_cols and "image_source_id" in icon_cols:
                log.warning("Dropping old-shape icon layer for the renditions refactor "
                            "(no prod data; recreated fresh).")
                for tbl in ("favorites", "icon_saints", "icon_tags", "icons"):
                    await self._conn.execute(f"DROP TABLE IF EXISTS {tbl}")
            await self._conn.executescript(ddl)
            await self._conn.commit()
        log.info("Schema ensured.")

    async def _unique_covers_value(self, table: str) -> bool:
        """True if some UNIQUE index on ``table`` includes the ``value`` column."""
        async with self._conn.execute(f"PRAGMA index_list({table})") as cur:
            indexes = await cur.fetchall()
        for idx in indexes:
            if not idx["unique"]:
                continue
            async with self._conn.execute(f"PRAGMA index_info({idx['name']})") as c2:
                cols = {r["name"] for r in await c2.fetchall()}
            if "value" in cols:
                return True
        return False
