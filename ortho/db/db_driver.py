"""The seam between :class:`storage.Storage` and a concrete database.

Everything above this seam is one set of SQL written for PostgreSQL (``$1``
placeholders). A driver runs it, and hides what differs: how arrays and
timestamps are bound, how schema and migrations are applied, and the two SQL
fragments below that have no common spelling.
"""

from __future__ import annotations

import abc
from typing import Any, AsyncContextManager, List, Optional


class Queries(abc.ABC):
    """Runs SQL. Lists and aware datetimes may be passed as arguments as they are."""

    @abc.abstractmethod
    async def fetch(self, sql: str, *args) -> List[dict]:
        """All rows."""

    @abc.abstractmethod
    async def execute(self, sql: str, *args) -> int:
        """Run a write; return the number of affected rows."""

    @abc.abstractmethod
    async def executemany(self, sql: str, rows: List[tuple]) -> None: ...

    async def fetchrow(self, sql: str, *args) -> Optional[dict]:
        rows = await self.fetch(sql, *args)
        return rows[0] if rows else None

    async def fetchval(self, sql: str, *args) -> Any:
        row = await self.fetchrow(sql, *args)
        return next(iter(row.values())) if row else None


class Driver(Queries):
    """A connected database. ``execute``/``executemany`` commit by themselves; a
    write that returns rows (``RETURNING``) must run inside :meth:`transaction`."""

    # FROM/WHERE producing (saints s, je.value): one row per date in feast_day,
    # skipping legacy values that aren't a JSON array.
    FEAST_DATES_SQL: str

    @staticmethod
    @abc.abstractmethod
    def in_array(param: str, pg_type: str) -> str:
        """SQL testing membership in an array argument: ``"x " + in_array("$1", "bigint")``."""

    @abc.abstractmethod
    def transaction(self) -> AsyncContextManager[Queries]:
        """Commit on success, roll back on any error. Not re-entrant: inside it,
        use only the yielded :class:`Queries`."""

    @abc.abstractmethod
    async def apply_schema(self) -> None: ...

    @abc.abstractmethod
    async def close(self) -> None: ...
