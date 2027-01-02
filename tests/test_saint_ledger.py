"""Self-check for shared storage and the saint ledger, through their interfaces.
Offline. Run: ./.venv/bin/python -m tests.test_saint_ledger
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from datetime import date, datetime, timedelta, timezone

from ortho.config import Corrections, DatabaseConfig
from ortho.app.notifications import run_daily_notifications
from ortho.saints.feast_days import days_relation, julian_copies, to_julian
from ortho.saints.saint_ledger import Claim, SaintLedger
from ortho.db.storage import create_storage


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


async def test_rows_hold_lists():
    db = await fresh()
    saint = await db.upsert_saint("Mary of Egypt")
    for raw, days in (('["04-01"]', ["04-01"]), (None, []), ("", []), ("null", []),
                      ("04-01", []), ('"04-01"', [])):
        await db.driver.execute("UPDATE saints SET feast_day = $1 WHERE id = $2", raw, saint)
        assert (await db.all_saint_names())[0]["feast_day"] == days, raw
        if raw is not None:
            assert (await db.export_saints())[0]["feast_day"] == days, raw
    assert (await db.all_saint_names())[0]["alt_names"] == []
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


async def test_merged_names_share_one_saint_and_can_be_split():
    db = await fresh()
    wiki, cal = await source(db, "wikipedia"), await source(db, "orthocal_slavic")
    ledger = SaintLedger(db, Corrections(feast_remove={"Q1": ["12-25"]}))
    main = await db.upsert_saint_by_qid("Q1", "Mary of Egypt")
    one, two = await db.upsert_saint("Ven. Mary"), await db.upsert_saint("St Mary")
    await ledger.contribute(main, wiki, 100, feast_day=Claim(["04-03"]))
    await ledger.contribute(one, cal, 150, feast_day=Claim(["04-01", "12-25"]),
                            bio=Claim(["Her life."], "CC", "credit"))
    await ledger.merge("St Mary", one)
    assert await ledger.merge("Ven. Mary", main) is True        # brings "St Mary" along
    # Re-importing finds the same rows, and two names from one source don't overwrite each other.
    assert await db.upsert_saint("St Mary") == two
    await ledger.contribute(two, cal, 150, feast_day=Claim(["04-21"]))
    assert await feast(db, main) == ["04-01", "04-21", "04-03"]
    exported = await db.export_saints()
    assert [s["id"] for s in exported] == [main]
    assert exported[0]["bio_attribution"] == "credit", "credit follows the text"
    assert exported[0]["alt_names"] == ["Ven. Mary", "St Mary"]
    assert (await db.coverage())["saints_total"] == 1
    assert {(c["saint_id"], c["claimed_as"]) for c in await db.feast_day_claims()} == {
        (main, "Mary of Egypt"), (main, "Ven. Mary"), (main, "St Mary")}
    assert await db.sync_recurring_events() == 3

    assert await ledger.split("St Mary") is True and await ledger.split("St Mary") is False
    assert await feast(db, main) == ["04-01", "04-03"] and await feast(db, two) == ["04-21"]
    await db.close()


async def test_days_relation():
    assert [days_relation("05-20", f"05-{d:02}") for d in (20, 19, 18, 9, 8, 7, 6, 5)] == [
        3, 1, 0, 0, 2, 2, 2, 0]
    assert days_relation("12-25", "01-07") == 2 and days_relation("12-31", "01-01") == 1
    every = [(date(2024, 1, 1) + timedelta(days=n)).strftime("%m-%d") for n in range(366)]
    assert all(days_relation(d, j) == 2 for d in every for j in to_julian(d))
    # Close enough to count as evidence, but not proof that one is the other's copy.
    assert days_relation("04-28", "05-12") == 2 and "04-28" not in to_julian("05-12")


async def test_julian_copies():
    def copies(**days):
        return julian_copies([{"source": s, "value": d} for s, ds in days.items() for d in ds])
    assert copies(wikipedia=["01-02", "01-15", "08-01"]) == {"01-15"}       # Seraphim of Sarov
    assert copies(wikipedia=["02-06"], orthocal_greek=["01-24"]) == {"02-06"}       # Xenia
    assert copies(wikipedia=["08-31", "09-13"], orthocal_greek=["09-13"]) == set()  # Aristides
    assert copies(wikipedia=["08-31", "09-13"], curated=["09-13"]) == set()
    assert copies(wikipedia=["12-25", "01-07"]) == {"01-07"}, "around the year's end"
    # February's length differs, so late February has two possible copies.
    assert copies(wikipedia=["02-20", "03-04"]) == {"03-04"}
    assert copies(wikipedia=["02-20", "03-05"]) == {"03-05"}
    assert copies(wikipedia=["02-16", "02-29"]) == {"02-29"}
    assert copies(wikipedia=["05-11", "01-17"]) == set(), "no proof, no change"
    assert copies(curated=["5 May"], wikipedia=["02-30", "05-05"]) == set(), "nonsense is ignored"


async def test_one_date_per_feast():
    """The order sources arrive in doesn't matter, and the evidence going away undoes it."""
    db = await fresh()
    wiki, cal = await source(db, "wikipedia"), await source(db, "orthocal_slavic")
    sid = await db.upsert_saint_by_qid("Q1", "Xenia of Saint Petersburg")
    other = await db.upsert_saint("Blessed Xenia")
    ledger = SaintLedger(db)
    await ledger.contribute(sid, wiki, 100, feast_day=Claim(["02-06"]))
    assert await feast(db, sid) == ["02-06"]
    await ledger.contribute(other, cal, 150, feast_day=Claim(["01-24"]))
    await ledger.merge("Blessed Xenia", sid)
    assert await feast(db, sid) == ["01-24"]
    await ledger.split("Blessed Xenia")
    assert await feast(db, sid) == ["02-06"], "the claim itself was kept"
    await db.close()


async def test_review_of_feasts():
    from main import _suspect_feasts
    from ortho.saints.feast_days import feast_divergences
    def claim(saint_id, name, src, value):
        return {"saint_id": saint_id, "canonical_name": name, "claimed_as": name,
                "source": src, "value": value}
    claims = [
        claim(1, "Jason of Thessalonica", "wikipedia", "05-11"),
        claim(1, "Jason of Thessalonica", "wikipedia", "01-17"),
        claim(2, "Apostles Jason and Sosipater of the Seventy", "orthocal_slavic", "04-28"),
        claim(3, "Xenia", "wikipedia", "02-06"), claim(3, "Xenia", "orthocal_greek", "01-24"),
        claim(4, "Paul IV", "wikipedia", "08-30"),
        claim(5, "Paul and Juliana", "orthocal_greek", "08-17"),
        claim(6, "Ss Alexander, John, Paul", "orthocal_greek", "08-30"),
        claim(7, "Agatha", "wikipedia", "03-01"), claim(7, "Agatha", "orthocal_greek", "02-05")]
    qids = {1: "Q1", 3: "Q3", 4: "Q4", 7: "Q7"}
    assert _suspect_feasts(claims, qids) == [
        ("Jason of Thessalonica", "Q1", "05-11", "04-28",
         "Apostles Jason and Sosipater of the Seventy")]
    assert [d[0] for d in feast_divergences(claims, qids)] == ["Agatha"], "Xenia's is settled"
    confirmed = claims + [claim(1, "Jason of Thessalonica", "curated", "05-11")]
    assert _suspect_feasts(confirmed, qids) == [], "a person has confirmed the date"


async def test_page_round_trip():
    """Arrays and timestamps go through the driver, not the queries."""
    from ortho.net.mediawiki import PageContent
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
