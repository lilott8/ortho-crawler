"""Self-check for shared storage and the saint ledger, through their interfaces.
Offline. Run: ./.venv/bin/python test_saint_ledger.py
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from datetime import date, datetime, timezone

from config import Corrections, DatabaseConfig
from notifications import run_daily_notifications
from saint_ledger import Claim, SaintLedger
from storage import create_storage


async def fresh():
    path = os.path.join(tempfile.mkdtemp(), "t.db")
    db = await create_storage(DatabaseConfig(backend="sqlite", path=path))
    await db.apply_schema()
    return db


async def source(db, name):
    return (await db.upsert_source(name, "x", None, False)).source_id


async def feast(db, saint_id):
    raw = await db.driver.fetchval("SELECT feast_day FROM saints WHERE id = $1", saint_id)
    return json.loads(raw) if raw else None


async def follow(db, user_id, saint_id):
    await db.driver.execute("INSERT INTO users (id) VALUES ($1) ON CONFLICT DO NOTHING", user_id)
    await db.driver.execute(
        "INSERT INTO follows (user_id, target_type, target_id) VALUES ($1, 'saint', $2)",
        user_id, saint_id)


async def test_failed_transaction_leaves_nothing_behind():
    db = await fresh()
    try:
        async with db.driver.transaction() as q:
            await q.execute("INSERT INTO tags (name) VALUES ($1)", "half")
            raise RuntimeError("boom")
    except RuntimeError:
        pass
    await db.upsert_saint("Someone")          # an unrelated write commits
    assert await db.driver.fetch("SELECT name FROM tags") == []
    await db.close()


async def test_correction_survives_every_later_source():
    """Corrections used to hold only until the next source wrote its claims."""
    db = await fresh()
    wiki, cal = await source(db, "wikipedia"), await source(db, "orthocal_slavic")
    sid = await db.upsert_saint_by_qid("Q1", "Saint One")
    ledger = SaintLedger(db, Corrections(feast={"Q1": ["11-13"]}, feast_remove={"Q1": ["12-25"]}))
    await ledger.contribute(sid, wiki, 100, feast_day=Claim(["05-05", "12-25"]))
    assert await feast(db, sid) == ["11-13", "05-05"]
    await ledger.contribute(sid, cal, 150, feast_day=Claim(["12-25"]))
    assert await feast(db, sid) == ["11-13", "05-05"]
    await db.close()


async def test_withdrawn_correction_stops_applying():
    db = await fresh()
    wiki = await source(db, "wikipedia")
    sid = await db.upsert_saint_by_qid("Q1", "Saint One")
    await SaintLedger(db, Corrections(feast={"Q1": ["11-13"]})).contribute(
        sid, wiki, 100, feast_day=Claim(["05-05"]))
    await SaintLedger(db, Corrections()).contribute(sid, wiki, 100, feast_day=Claim(["05-05"]))
    assert await feast(db, sid) == ["05-05"]
    await db.close()


async def test_contribute_touches_only_named_fields():
    db = await fresh()
    wiki = await source(db, "wikipedia")
    sid = await db.upsert_saint_by_qid("Q1", "Saint One")
    ledger = SaintLedger(db)
    await ledger.contribute(sid, wiki, 100, feast_day=Claim(["05-05", "05-05"]),
                            bio=Claim(["Bio."], "CC-BY-SA-4.0", "credit"))
    await ledger.contribute(sid, wiki, 100, bio=Claim([]))
    assert await feast(db, sid) == ["05-05"], "unmentioned field kept, duplicates folded"
    row = await db.driver.fetchrow("SELECT bio_text, bio_license FROM saints")
    assert row == {"bio_text": None, "bio_license": None}
    try:
        await ledger.contribute(sid, wiki, 100, feest_day=Claim(["05-05"]))
    except ValueError:
        pass
    else:
        raise AssertionError("an unknown field must be refused")
    await db.close()


async def test_removed_feast_no_longer_notifies():
    db = await fresh()
    wiki = await source(db, "wikipedia")
    sid = await db.upsert_saint_by_qid("Q1", "Saint One")
    await follow(db, 1, sid)
    await SaintLedger(db).contribute(sid, wiki, 100, feast_day=Claim(["05-05", "12-25"]))
    assert await db.sync_recurring_events() == 2
    await SaintLedger(db, Corrections(feast_remove={"Q1": ["12-25"]})).apply_corrections()
    assert (await run_daily_notifications(db, today=date(2027, 12, 25)))["sent"] == 0
    assert (await run_daily_notifications(db, today=date(2027, 5, 5)))["sent"] == 1
    await db.close()


async def test_notified_once_per_utc_day():
    db = await fresh()
    today = datetime.now(timezone.utc).date()
    wiki = await source(db, "wikipedia")
    sid = await db.upsert_saint_by_qid("Q1", "Saint One")
    await follow(db, 1, sid)
    await SaintLedger(db).contribute(sid, wiki, 100, feast_day=Claim([today.strftime("%m-%d")]))
    first, again = [await run_daily_notifications(db, today=today) for _ in range(2)]
    assert (first["sent"], again["sent"], again["skipped"]) == (1, 0, 1)
    event = (await db.due_recurring_events(today.strftime("%m-%d")))[0]["id"]
    assert not await db.already_notified(1, event, "2020-01-01")
    await db.close()


async def test_merge_after_a_notification_was_sent():
    db = await fresh()
    cal = await source(db, "orthocal_slavic")
    winner = await db.upsert_saint_by_qid("Q1", "Mary of Egypt")
    loser = await db.upsert_saint("Ven. Mary of Egypt")
    await follow(db, 1, loser)
    ledger = SaintLedger(db)
    await ledger.contribute(loser, cal, 150, feast_day=Claim(["04-01"]))
    assert (await run_daily_notifications(db, today=date(2027, 4, 1)))["sent"] == 1
    assert await ledger.merge("Ven. Mary of Egypt", winner) is True
    assert await db.get_followers("saint", winner) == [1]
    await db.close()


async def test_page_round_trip():
    """Arrays and timestamps go through the driver, not the queries."""
    from mediawiki import PageContent
    db = await fresh()
    await db.mark_seen([{"pageid": 7, "title": "T", "url": "u", "namespace": 0,
                         "categories": ["Saints"]}])
    assert (await db.get_crawl_state([7, 8]))[7] == {"revid": None, "last_crawled": None}
    await db.store_page(PageContent(7, "T", 0, "u", 42, "text", "2024-01-02T03:04:05Z"),
                        ["Category:Saints"], ["a/b.png"])
    state = await db.get_crawl_state([7, 8])
    assert list(state) == [7] and state[7]["revid"] == 42
    assert state[7]["last_crawled"].tzinfo is not None
    await db.mark_removed([7], datetime.now(timezone.utc))
    assert await db.get_unseen_active(datetime.now(timezone.utc)) == []
    await db.close()


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            asyncio.run(test())
    print("saint ledger self-check OK")
