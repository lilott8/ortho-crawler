"""Self-check for who is told about a new icon, and how often. Offline.
Run: ./.venv/bin/python -m tests.test_notifications
"""

from __future__ import annotations

import asyncio
import os
import tempfile
from datetime import datetime, timedelta, timezone

from ortho.config import DatabaseConfig
from ortho.app.notifications import ICON_NEWS_DAYS, icon_added, run_daily_notifications
from ortho.saints.saint_ledger import SaintLedger
from ortho.db.storage import IconRow, create_storage

TODAY = datetime.now(timezone.utc).date()


class World:
    def __init__(self, db):
        self.db, self.sent, self.down = db, [], False

    async def setup(self):
        self.source = (await self.db.upsert_source("met_api", "PD", None, False)).source_id
        self.nicholas = await self.db.upsert_saint_by_qid("Q1", "Nicholas")
        self.george = await self.db.upsert_saint_by_qid("Q2", "George")
        for user in (1, 2):
            await self.db.driver.execute("INSERT INTO users (id) VALUES ($1)", user)

    async def follow(self, user, saint):
        await self.db.driver.execute(
            "INSERT INTO follows (user_id, target_type, target_id) VALUES ($1, 'saint', $2)",
            user, saint)

    async def store(self, uri, status="approved"):
        return (await self.db.store_icon(IconRow(
            self.source, uri, uri, status, license="PD", attribution="Met"))).icon_id

    async def icon(self, uri, *saints):
        icon = await self.store(uri)
        for saint in saints:
            await self.db.link_icon_saint(icon, saint)
        await icon_added(self.db, icon)
        return icon

    async def notify(self, days=0):
        """What one pass, ``days`` from now, sends: [(user, icon ids)]."""
        async def dispatch(user, event):
            if self.down:
                raise RuntimeError("down")
            self.sent.append((user, event["icon_ids"]))
        self.sent = []
        await run_daily_notifications(self.db, dispatch, TODAY + timedelta(days=days))
        return self.sent


async def test_one_message_per_user(w):
    await w.follow(1, w.nicholas)
    await w.follow(1, w.george)
    await w.follow(2, w.george)
    both = await w.icon("both", w.nicholas, w.george)
    other = await w.icon("other", w.nicholas)
    assert await w.notify() == [(1, [both, other]), (2, [both])]
    assert await w.notify() == [] and await w.notify(1) == []


async def test_a_missed_day_is_caught_up(w):
    await w.follow(1, w.nicholas)
    icon = await w.icon("a", w.nicholas)
    assert await w.notify(ICON_NEWS_DAYS + 1) == [], "too old to be news"
    assert await w.notify(ICON_NEWS_DAYS) == [(1, [icon])]


async def test_only_news_since_following(w):
    icon = await w.icon("a", w.nicholas)
    await w.db.driver.execute("UPDATE events SET created_at = '2020-01-01 00:00:00' "
                              "WHERE target_id = $1", icon)
    await w.follow(1, w.nicholas)
    assert await w.notify() == []


async def test_linked_later_the_same_day(w):
    icon = await w.icon("a")                                 # approved, saint not found yet
    await w.db.driver.execute("UPDATE events SET created_at = '2020-01-01 00:00:00'")
    await w.follow(1, w.nicholas)
    await icon_added(w.db, icon)
    await w.db.link_icon_saint(icon, w.nicholas)
    assert await w.notify() == [(1, [icon])] and await w.notify() == []


async def test_withdrawn_icon_is_silent_and_never_repeated(w):
    await w.follow(1, w.nicholas)
    icon = await w.icon("a", w.nicholas)
    await w.store("a", "quarantined")
    assert await w.notify() == []
    await w.store("a")
    assert await w.notify() == [(1, [icon])]
    # Approved once more on another day: a new event, but old news to user 1.
    await w.db.record_event("icon", icon, "new_icon_added", (TODAY + timedelta(days=1)).isoformat())
    assert await w.notify(1) == []


async def test_merging_saints_loses_and_repeats_nothing(w):
    jolly = await w.db.upsert_saint("Nicholas of Myra")
    await w.follow(1, jolly)
    icon = await w.icon("a", jolly)
    await SaintLedger(w.db).merge("Nicholas of Myra", w.nicholas)
    assert await w.notify() == [(1, [icon])]
    third = await w.db.upsert_saint("Nikolaos")
    await w.follow(1, third)
    await w.db.link_icon_saint(icon, third)
    await SaintLedger(w.db).merge("Nikolaos", w.nicholas)
    assert await w.notify() == []


async def test_failed_delivery_is_tried_again(w):
    await w.follow(1, w.nicholas)
    icon = await w.icon("a", w.nicholas)
    w.down = True
    try:
        await w.notify()
    except RuntimeError:
        pass
    w.down = False
    assert await w.notify() == [(1, [icon])]


async def run_test(test):
    with tempfile.TemporaryDirectory() as d:
        db = await create_storage(DatabaseConfig(backend="sqlite", path=os.path.join(d, "t.db")))
        await db.apply_schema()
        try:
            world = World(db)
            await world.setup()
            await test(world)
        finally:
            await db.close()


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            asyncio.run(run_test(test))
    print("notifications self-check OK")
