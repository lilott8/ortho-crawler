"""Self-check for what the newer crawlers store. Offline, on SQLite."""

from __future__ import annotations

import asyncio
import os
import tempfile

from ortho.config import DatabaseConfig
from ortho.db.storage import create_storage


async def run(db) -> None:
    first = (await db.upsert_source("patristic.io", "", None, False)).source_id
    second = (await db.upsert_source("ccel.org", "", None, False)).source_id

    async def said():
        return [(r["source"], r["locator"], r["kind"], r["value"]) for r in await db.source_records()]

    person, link = ("person", {"name": "Basil", "born": "0330"}), ("link", {"kind": "taught", "to": "Évagre"})
    await db.replace_source_records(first, "a", [person, link], "Somebody")
    await db.replace_source_records(first, "b", [person, ("person", {"born": "0330", "name": "Basil"})], "Somebody")
    await db.replace_source_records(second, "a", [person], "CCEL", "CC0-1.0")
    both = [("patristic.io", "a", *person), ("patristic.io", "a", *link), ("patristic.io", "b", *person)]
    assert await said() == [("ccel.org", "a", *person)] + both, "the same fact twice on a page is one"
    rows = await db.source_records()
    assert [r["license"] for r in rows] == ["CC0-1.0", "unknown", "unknown", "unknown"]
    assert all(r["attribution"] and r["observed_at"] for r in rows)

    for bad in ({"attribution": ""}, {"attribution": "x", "license": ""}):
        try:
            await db.replace_source_records(first, "a", [link], **bad)
        except Exception:
            pass
        else:
            raise AssertionError(f"must be refused: {bad}")
    assert (await said())[1:] == both, "what was there stays"

    await db.replace_source_records(first, "a", [link], "Somebody")
    await db.replace_source_records(first, "b", [], "Somebody")
    assert await said() == [("ccel.org", "a", *person), ("patristic.io", "a", *link)]


async def main() -> None:
    with tempfile.TemporaryDirectory() as d:
        db = await create_storage(DatabaseConfig(backend="sqlite", path=os.path.join(d, "t.sqlite")))
        try:
            await db.apply_schema()
            await run(db)
        finally:
            await db.close()


if __name__ == "__main__":
    asyncio.run(main())
    print("source record self-check OK")
