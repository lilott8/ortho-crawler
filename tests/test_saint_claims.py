"""Self-check for the saint claims ledger + reducer (slice 1).

Offline (no network): drives the SQLite backend through the money paths —
identity by QID, additive bio claim, fail-closed licensing, fact exemption,
needs-review merge. Run: ./.venv/bin/python -m tests.test_saint_claims
"""

from __future__ import annotations

import asyncio
import os
import tempfile

import json
from types import SimpleNamespace

from ortho import ROOT
from ortho.config import (Corrections, DatabaseConfig, HttpConfig, LicensePolicy, SaintsConfig,
                    select_policy)
from ortho.review import curation
from ortho.saints import saint_intake
from ortho.net.http_client import HttpError
from ortho.icons.icon_pipeline import IconPipeline, IconRunStats
from ortho.icons.icon_sources import RawRecord
from ortho.saints.saint_names import build_name_index, match_biblical_title, normalize_name
from ortho.saints.saint_sources import _parse_month_day, fetch_saint_names
from ortho.saints.saint_ledger import (Claim, SaintLedger, materialized_saint_columns,
                          reduce_claims)
from ortho.db.storage import create_storage


def test_reducer_pure():
    # Cleared low-weight bio beats uncleared high-weight bio (fail closed).
    claims = [
        {"field": "bio", "value": "good", "source_id": 1, "weight": 10,
         "license": "CC-BY-SA-4.0", "attribution": "a"},
        {"field": "bio", "value": "unlicensed", "source_id": 2, "weight": 99,
         "license": None, "attribution": None},
        # feast_day is a fact: servable with no license.
        {"field": "feast_day", "value": "11-13", "source_id": 1, "weight": 1,
         "license": None, "attribution": None},
    ]
    winners = reduce_claims(claims)
    assert winners["bio"][0]["value"] == "good", winners
    assert "feast_day" in winners and winners["feast_day"][0]["value"] == "11-13"


def test_multi_valued_reducer():
    # alt_names: union ordered by weight (desc), dedup preserving first occurrence.
    claims = [
        {"field": "alt_names", "value": "Chrysostom", "source_id": 1, "weight": 50,
         "license": None, "attribution": None},
        {"field": "alt_names", "value": "Golden Mouth", "source_id": 2, "weight": 100,
         "license": None, "attribution": None},
        {"field": "alt_names", "value": "Chrysostom", "source_id": 2, "weight": 100,
         "license": None, "attribution": None},   # duplicate from a heavier source
    ]
    cols = materialized_saint_columns(reduce_claims(claims))
    assert json.loads(cols["alt_names"]) == ["Golden Mouth", "Chrysostom"], cols["alt_names"]


async def test_storage():
    tmp = os.path.join(tempfile.mkdtemp(), "t.db")
    db = await create_storage(DatabaseConfig(backend="sqlite", path=tmp))
    await db.apply_schema()

    wiki = await db.upsert_source("wikipedia", "CC-BY-SA-4.0", None, False)
    sketch = await db.upsert_source("sketchy", "unknown", None, True)

    # Identity by QID is idempotent.
    sid = await db.upsert_saint_by_qid("Q43216", "John Chrysostom")
    assert await db.upsert_saint_by_qid("Q43216", "John Chrysostom") == sid

    # Licensed bio materializes; an unlicensed higher-weight bio does NOT win.
    await SaintLedger(db).contribute(
        sid, wiki.source_id, 100, bio=Claim(["Archbishop of Constantinople..."], "CC-BY-SA-4.0", "\"John Chrysostom\", Wikipedia"))
    await SaintLedger(db).contribute(
        sid, sketch.source_id, 999, bio=Claim(["scraped junk"]))
    await SaintLedger(db).contribute(
        sid, wiki.source_id, 100, feast_day=Claim(["11-13"]))

    row = await _saint(db, sid)
    assert row["bio_text"].startswith("Archbishop"), row["bio_text"]
    assert row["bio_license"] == "CC-BY-SA-4.0", row["bio_license"]
    assert row["bio_source_id"] == wiki.source_id
    assert json.loads(row["feast_day"]) == ["11-13"]   # fact, multi-valued JSON array

    # Withdraw the license on the winning bio -> slot clears (fail closed).
    await SaintLedger(db).contribute(
        sid, wiki.source_id, 100, bio=Claim(["Archbishop..."]))
    row = await _saint(db, sid)
    assert row["bio_text"] is None and row["bio_license"] is None, row["bio_text"]

    # needs-review merge: a name-only saint is adopted by a later QID resolve.
    nid = await db.upsert_saint("Mary of Egypt")          # qid NULL
    assert await db.upsert_saint_by_qid("Q236189", "Mary of Egypt") == nid
    merged = await _saint(db, nid)
    assert merged["qid"] == "Q236189", merged["qid"]

    total, with_bio = await db.saint_bio_coverage()
    assert total == 2, total
    assert with_bio == 0, with_bio   # we withdrew Chrysostom's license above

    await db.close()


def test_policy_specificity():
    policies = [
        LicensePolicy(target_type="icon", decision="rejected"),                    # wildcard
        LicensePolicy(target_type="icon", decision="approved", source="iconsaint"),
        LicensePolicy(target_type="saint", decision="approved", source="wikipedia",
                      field="bio"),
    ]
    # Most-specific wins: source-scoped beats the wildcard.
    assert select_policy(policies, "icon", "iconsaint", None).decision == "approved"
    assert select_policy(policies, "icon", "met_api", None).decision == "rejected"
    assert select_policy(policies, "saint", "wikipedia", "bio").decision == "approved"
    assert select_policy(policies, "saint", "wikipedia", "feast_day") is None


async def test_coverage():
    tmp = os.path.join(tempfile.mkdtemp(), "c.db")
    db = await create_storage(DatabaseConfig(backend="sqlite", path=tmp))
    await db.apply_schema()
    await db.upsert_saint_by_qid("Q1", "Resolved Saint")     # has qid
    await db.upsert_saint("Unresolved Saint")                # qid NULL -> needs-review
    c = await db.coverage()
    assert c["saints_total"] == 2 and c["saints_needs_review"] == 1, c
    assert c["icons_total"] == 0 and c["claims_total"] == 0, c
    assert c["saints_with_feast"] == 0, c           # feast coverage is reported
    await db.close()


async def test_icon_saint_linkage():
    """ICONSAINT label resolves to a QID -> linked; no hit -> image kept, link
    left for review (image storage is independent of saint_id)."""
    from ortho.icons import icon_pipeline
    async def fake_resolve(label, http):
        return "Q43216" if "Chrysostom" in label else None
    orig = icon_pipeline.resolve_qid
    icon_pipeline.resolve_qid = fake_resolve
    try:
        tmp = os.path.join(tempfile.mkdtemp(), "i.db")
        db = await create_storage(DatabaseConfig(backend="sqlite", path=tmp))
        await db.apply_schema()
        # Bypass __init__ (which needs a full Config) — wire only what we test.
        # Icons link only to an already-seeded saint — create it first.
        await db.upsert_source("wikipedia", "CC-BY-SA-4.0", None, False)
        await db.upsert_saint_by_qid("Q43216", "John Chrysostom")
        pipe = IconPipeline.__new__(IconPipeline)
        pipe._db = db
        pipe._http = object()
        pipe._saint_cache = {}
        pipe._stats = IconRunStats()

        hit = RawRecord(source="iconsaint", source_record_id="a", title="t",
                        saint_name="John Chrysostom")
        miss = RawRecord(source="iconsaint", source_record_id="b", title="t",
                         saint_name="Nonexistent Person")
        assert await pipe._resolve_saint(hit) is not None
        assert await pipe._resolve_saint(miss) is None        # needs-review, not linked
        assert pipe._stats.saints == 1 and pipe._stats.unresolved == 1
        # Cached None must not re-resolve (the `name in cache` path).
        assert await pipe._resolve_saint(miss) is None
        assert pipe._stats.unresolved == 1
        await db.close()
    finally:
        icon_pipeline.resolve_qid = orig


async def test_multi_valued_storage():
    """Claims on a multi-valued field: union materializes; shrinking the set
    removes values; emptying it clears the column (all via re-ingest)."""
    tmp = os.path.join(tempfile.mkdtemp(), "m.db")
    db = await create_storage(DatabaseConfig(backend="sqlite", path=tmp))
    await db.apply_schema()
    src = await db.upsert_source("wikipedia", "CC-BY-SA-4.0", None, False)
    sid = await db.upsert_saint_by_qid("Q43216", "John Chrysostom")

    await SaintLedger(db).contribute(
        sid, src.source_id, 100, alt_names=Claim(["Chrysostom", "Golden Mouth"]))
    row = await _saint(db, sid)
    assert json.loads(row["alt_names"]) == ["Chrysostom", "Golden Mouth"], row["alt_names"]

    # Re-ingest a smaller set: the dropped alias must disappear.
    await SaintLedger(db).contribute(
        sid, src.source_id, 100, alt_names=Claim(["Chrysostom"]))
    row = await _saint(db, sid)
    assert json.loads(row["alt_names"]) == ["Chrysostom"], row["alt_names"]

    # Empty set clears the column entirely.
    await SaintLedger(db).contribute(
        sid, src.source_id, 100, alt_names=Claim([]))
    row = await _saint(db, sid)
    assert row["alt_names"] is None, row["alt_names"]
    await db.close()


def test_feast_day_parse():
    assert _parse_month_day("13 November") == "11-13"
    assert _parse_month_day("November 13") == "11-13"
    assert _parse_month_day("January 27") == "01-27"
    assert _parse_month_day("29 February") == "02-29"
    assert _parse_month_day("30 February") is None
    assert _parse_month_day("nonsense") is None
    assert _parse_month_day("") is None


def test_guess_saint_name():
    from ortho.icons.icon_sources import guess_saint_name
    assert guess_saint_name("File:Icon of Saint Nicholas.jpg") == "Saint Nicholas"
    assert guess_saint_name("St. George and the Dragon") == "St. George"
    assert guess_saint_name("Random landscape painting.jpg") is None
    assert guess_saint_name(None) is None


async def test_multi_feast_storage():
    """feast_day is multi-valued: several dates materialize as a JSON array, and
    sync_recurring_events expands them into one event per date."""
    tmp = os.path.join(tempfile.mkdtemp(), "f.db")
    db = await create_storage(DatabaseConfig(backend="sqlite", path=tmp))
    await db.apply_schema()
    src = await db.upsert_source("wikipedia", "CC-BY-SA-4.0", None, False)
    sid = await db.upsert_saint_by_qid("Q1", "Twice-Feasted Saint")
    await SaintLedger(db).contribute(
        sid, src.source_id, 100, feast_day=Claim(["11-13", "01-27"]))
    row = await _saint(db, sid)
    assert json.loads(row["feast_day"]) == ["11-13", "01-27"], row["feast_day"]

    assert await db.sync_recurring_events() == 2          # one event per date
    assert len(await db.due_recurring_events("11-13")) == 1
    assert len(await db.due_recurring_events("01-27")) == 1
    await db.close()


async def test_orthodoxwiki_enrichment():
    """OrthodoxWiki bio is a lower-weight enrichment claim: it sits in the ledger
    behind Wikipedia, and only wins the bio slot if Wikipedia's is withdrawn."""
    tmp = os.path.join(tempfile.mkdtemp(), "e.db")
    db = await create_storage(DatabaseConfig(backend="sqlite", path=tmp))
    await db.apply_schema()
    wiki = await db.upsert_source("wikipedia", "CC-BY-SA-4.0", None, False)
    owiki = await db.upsert_source("orthodoxwiki", "CC-BY-SA-2.5", None, False)
    sid = await db.upsert_saint_by_qid("Q43216", "John Chrysostom")
    await SaintLedger(db).contribute(
        sid, wiki.source_id, 100, alt_names=Claim(["Chrysostom"]))
    await SaintLedger(db).contribute(
        sid, wiki.source_id, 100, bio=Claim(["Wikipedia bio."], "CC-BY-SA-4.0", "wp"))

    # The name index (canonical + alias) is how a crawled page finds the saint.
    index = build_name_index(await db.all_saint_names())
    assert index.get(normalize_name("St. John Chrysostom")) == sid   # canonical + honorific
    assert index.get(normalize_name("Chrysostom")) == sid            # alias match

    lead = "John was an Archbishop."
    await SaintLedger(db).contribute(
        sid, owiki.source_id, 50, bio=Claim([lead], "CC-BY-SA-2.5", "ow"))
    row = await _saint(db, sid)
    assert row["bio_text"] == "Wikipedia bio.", row["bio_text"]      # WP outranks
    assert row["bio_source_id"] == wiki.source_id

    # Withdraw Wikipedia's bio -> OrthodoxWiki's enrichment claim takes over.
    await SaintLedger(db).contribute(
        sid, wiki.source_id, 100, bio=Claim([]))
    row = await _saint(db, sid)
    assert row["bio_source_id"] == owiki.source_id, row["bio_source_id"]
    assert "Archbishop" in row["bio_text"], row["bio_text"]
    await db.close()


def test_build_name_index_ambiguous_alias():
    """A name/alias shared by two different saints is dropped from the index
    entirely, not assigned to whichever saint happened to come first — a wrong
    OrthodoxWiki bio attach is worse than a missed match."""
    saints = [
        {"id": 1, "canonical_name": "John Chrysostom", "alt_names": ["John"]},
        {"id": 2, "canonical_name": "John Climacus", "alt_names": ["John"]},
    ]
    index = build_name_index(saints)
    assert "john" not in index, index                  # ambiguous -> dropped
    assert index[normalize_name("John Chrysostom")] == 1
    assert index[normalize_name("John Climacus")] == 2  # own canonical name still matches


def test_own_name_beats_alias():
    index = build_name_index([
        {"id": 1, "canonical_name": "John Climacus", "alt_names": ["John Scholasticus"]},
        {"id": 2, "canonical_name": "John Scholasticus", "alt_names": []}])
    assert index["john scholasticus"] == 2, index


def test_biblical_title():
    index = {"jason": 1, "fortunatus": 2}
    about = {1: "Anatolian saint (Acts of the Apostles)", 2: "Latin poet and bishop"}
    assert match_biblical_title("Apostle Jason", index, about) == 1
    assert match_biblical_title("Apostle Fortunatus", index, about) is None  # another man
    assert match_biblical_title("Apostle Nobody", index, about) is None
    assert match_biblical_title("Jason", index, about) is None               # no title


def test_thin_saints():
    from main import _thin_saints
    saints = [{"qid": q, "canonical_name": q, "bio_text": t} for q, t in
              [("Q1", "short"), ("Q2", "x" * 5000), ("Q3", None), ("Q4", "short"), (None, "")]]
    decisions = {f"saint:Q{n}": {"status": "approved"} for n in (1, 2, 3)}
    assert _thin_saints(saints, decisions) == [(0, "Q3"), (5, "Q1")]


async def test_orthodoxwiki_story_choice():
    """A full OrthodoxWiki story beats Wikipedia, a stub doesn't; the exact title beats
    a looser one; text left by an earlier wrong match goes, but not after an outage."""
    story = "He was a [[bishop]] who healed the sick. " * 40
    http = FakeWiki()
    tmp = os.path.join(tempfile.mkdtemp(), "s.db")
    db = await create_storage(DatabaseConfig(backend="sqlite", path=tmp))
    await db.apply_schema()
    wiki = await db.upsert_source("wikipedia", "CC-BY-SA-4.0", None, False)
    owiki = await db.upsert_source("orthodoxwiki", "CC-BY-SA-2.5", None, False)
    ledger, ids = SaintLedger(db), {}
    for n, name in enumerate(["Jason", "Zeno", "Boniface I"], 1):
        ids[name] = await db.upsert_saint_by_qid(f"Q{n}", name)
        await ledger.contribute(ids[name], wiki.source_id, 100, bio=Claim(
            [f"Wikipedia on {name}, a disciple."], "CC-BY-SA-4.0", "wp"))
    await ledger.contribute(ids["Boniface I"], owiki.source_id, 150, bio=Claim(
        ["Another Boniface."], "CC-BY-SA-2.5", "ow"))
    for n, (title, text) in enumerate([("Jason", "Exact. " + story), ("Apostle Jason", story),
                                       ("Zeno", "Zeno was a bishop."), ("Boniface", story)], 1):
        await db.driver._conn.execute(
            "INSERT INTO pages (pageid, title, url, namespace, content, attribution, categories, "
            "first_seen, last_seen) VALUES (?, ?, 'http://x', 0, ?, 'ow', '[\"Category:Saints\"]', 't', 't')",
            (n, title, text))
    await db.driver._conn.commit()
    cfg = SimpleNamespace(
        scraper=SimpleNamespace(user_agent="t/0.1 (a@b.c)", http=HttpConfig()),
        saints=SaintsConfig(enabled=True), corrections=Corrections(owiki_qid={"Boniface": "Q99"}))

    async def bio(name):
        return (await _saint(db, ids[name]))["bio_text"]
    await db.driver.execute("UPDATE pages SET title = 'Unknown' WHERE pageid = 3")
    for http.failure in (HttpError("down"), {"error": {"code": "internal_api_error_X"}}):
        await saint_intake.run_enrich(cfg, db, http)
        assert await bio("Boniface I") == "Another Boniface."    # outage: nothing removed
    http.failure = None
    await db.driver.execute("UPDATE pages SET title = 'Zeno' WHERE pageid = 3")
    await saint_intake.run_enrich(cfg, db, http)
    assert (await bio("Jason")).startswith("Exact. He was a bishop"), await bio("Jason")
    assert (await bio("Zeno")).startswith("Wikipedia"), await bio("Zeno")
    assert (await bio("Boniface I")).startswith("Wikipedia"), await bio("Boniface I")
    await db.close()


async def test_orthodoxwiki_pages():
    """Which saint a page is about: a person's word, then its number in Wikidata, then its name.
    The others are only sorted, for a person to decide."""
    with tempfile.TemporaryDirectory() as d:
        db = await create_storage(DatabaseConfig(backend="sqlite", path=os.path.join(d, "t.db")))
        await db.apply_schema()
        ids = {name: await db.upsert_saint_by_qid(qid, name) for qid, name in (
            ("Q1", "John Chrysostom"), ("Q2", "Jason"), ("Q3", "Gerasimus of Cephalonia"), ("Q4", "Theology"),
            ("Q5", "Isaac I of Optina"))}
        for name in ("Holy Martyr Pionius (250)", "Pionius of Smyrna"):
            ids[name] = await db.upsert_saint(name)
        ledger = SaintLedger(db)
        orthocal = await db.upsert_source("orthocal_greek", "MIT", None, False)
        await ledger.contribute(ids["Gerasimus of Cephalonia"], orthocal.source_id, 150, feast_day=Claim(["10-20"]))

        async def page(number, title, text="He was a [[bishop]].", category="Category:Saints"):
            await db.driver.execute(
                "INSERT INTO pages (pageid, title, url, namespace, content, attribution, categories, first_seen, last_seen) "
                "VALUES ($1, $2, 'http://x', 0, $3, 'ow', $4, 't', 't')", number, title, text, [category])
        await page(1, "Ioannes Chrysostomos")
        await page(2, "Jason")                          # another Jason, says Wikidata
        await page(3, "Gerasimos of Kephalonia", "He was a monk, commemorated on [[October 20]].")
        await page(4, "Theology", category="Category:Theology")
        await page(8, "Jason (book)", category="Category:Scripture")    # came along with Texts
        await page(5, "Pionius")
        await ledger.contribute(ids["Isaac I of Optina"], orthocal.source_id, 150, alt_names=Claim(["Isaac II of Optina"]))
        await page(6, "Isaac II of Optina", "The second.")
        await page(7, "Isaac I of Optina", "The first.")
        cfg = SimpleNamespace(saints=SaintsConfig(enabled=True, orthodoxwiki_weight=50), corrections=Corrections())
        http = FakeWiki(numbers={1: "Q1", 2: "Q77", 8: "Q2"})

        async def attached():
            await saint_intake.run_enrich(cfg, db, http)
            return {name for name, id_ in ids.items() if id_ in await db.saints_with_claim("bio", owiki)}
        owiki = (await db.upsert_source("orthodoxwiki", "CC-BY-SA-2.5", None, False)).source_id
        assert await attached() == {"John Chrysostom", "Isaac I of Optina"}
        assert (await _saint(db, ids["Isaac I of Optina"]))["bio_text"] == "The first.", "the page of his own name"
        sorted_ = {r["value"]["title"]: r["value"] for r in await db.source_records()}
        assert {t: v["class"] for t, v in sorted_.items() if "Isaac" not in t} == {
            "Ioannes Chrysostomos": "known", "Jason": "new", "Gerasimos of Kephalonia": "likely", "Pionius": "possible"}, sorted_
        assert sorted_["Ioannes Chrysostomos"]["saint"] == "John Chrysostom" and sorted_["Jason"]["item"] == "Q77"

        cfg.corrections = curation.corrections({
            "owiki:Pionius": {"name": "Holy Martyr Pionius (250)"}, "owiki:Gerasimos of Kephalonia": {"qid": "Q3"},
            "owiki:Theology": {"qid": "Q4"}, "owiki:Jason": {"nobody": True}})
        want = {"John Chrysostom", "Holy Martyr Pionius (250)", "Gerasimus of Cephalonia", "Theology", "Isaac I of Optina"}
        assert await attached() == want
        assert "Jason" not in {r["value"]["title"] for r in await db.source_records()}, "nobody, and not asked again"
        await ledger.merge("Holy Martyr Pionius (250)", ids["Pionius of Smyrna"])
        assert await attached() == want - {"Holy Martyr Pionius (250)"} | {"Pionius of Smyrna"}, "follows a join"

        http.failure, http.broken = HttpError("down"), {"P7819"}
        cfg.corrections = Corrections()
        before = await db.source_records()
        assert await attached() == want - {"Holy Martyr Pionius (250)"} | {"Pionius of Smyrna"}, "an outage changes nothing"
        assert await db.source_records() == before
        await db.close()


async def test_description_and_needs_review():
    """description is a core-data fact (servable with no license); the
    needs-review worklist query returns only qid-NULL saints."""
    tmp = os.path.join(tempfile.mkdtemp(), "d.db")
    db = await create_storage(DatabaseConfig(backend="sqlite", path=tmp))
    await db.apply_schema()
    src = await db.upsert_source("wikipedia", "CC-BY-SA-4.0", None, False)
    sid = await db.upsert_saint_by_qid("Q1", "Saint One")
    await SaintLedger(db).contribute(
        sid, src.source_id, 100, description=Claim(["A church father."]))            # no license -> still served (fact)
    row = await _saint(db, sid)
    assert row["description"] == "A church father.", row["description"]

    await db.upsert_saint("Unresolved One")        # qid stays NULL -> needs-review
    names = await db.needs_review_saints(10)
    assert "Unresolved One" in names and "Saint One" not in names, names
    await db.close()


async def test_curated_feast_correction():
    """A curated feast correction is applied at CURATED_WEIGHT: its date sorts
    first (authoritative), additively with any Wikipedia feast."""
    from ortho.config import Corrections
    tmp = os.path.join(tempfile.mkdtemp(), "cf.db")
    db = await create_storage(DatabaseConfig(backend="sqlite", path=tmp))
    await db.apply_schema()
    wiki = await db.upsert_source("wikipedia", "CC-BY-SA-4.0", None, False)
    sid = await db.upsert_saint_by_qid("Q1", "Saint One")
    await SaintLedger(db).contribute(
        sid, wiki.source_id, 100, feast_day=Claim(["05-05"]))

    corr = Corrections(feast={"Q1": ["11-13"]})
    await SaintLedger(db, corr).apply_corrections()
    days = json.loads((await _saint(db, sid))["feast_day"])
    assert days[0] == "11-13", days          # curated first (top weight)
    assert "05-05" in days, days             # additive — Wikipedia date retained
    await db.close()


async def test_merge_saint_by_name_carries_follows():
    """Merging an orthocal row into a real saint must carry its followers.

    `follows.target_id` is polymorphic (saint|icon) so it has no foreign key —
    nothing in the DB stops a merge from orphaning a follow, and the failure is
    silent: notifications.py simply stops matching. Also covers the dedupe path,
    where the user already follows both rows.
    """
    tmp = os.path.join(tempfile.mkdtemp(), "merge.db")
    db = await create_storage(DatabaseConfig(backend="sqlite", path=tmp))
    await db.apply_schema()
    oc = await db.upsert_source("orthocal_slavic", "MIT", None, False)
    winner = await db.upsert_saint_by_qid("Q237583", "Mary of Egypt")
    loser = await db.upsert_saint("Ven. Mary of Egypt")
    other = await db.upsert_saint("Ven. Alypius the Stylite")
    await SaintLedger(db).contribute(
        loser, oc.source_id, 150, feast_day=Claim(["04-01"]))

    async with db.driver._conn.execute("INSERT INTO users (id) VALUES (1)"):
        pass
    for uid, target in ((1, loser), (1, winner), (1, other)):
        async with db.driver._conn.execute(
                "INSERT INTO follows (user_id, target_type, target_id) VALUES (?,'saint',?)",
                (uid, target)):
            pass
    await db.driver._conn.commit()

    assert await SaintLedger(db).merge("Ven. Mary of Egypt", winner) is True
    # Idempotent: nothing left under that name to merge a second time.
    assert await SaintLedger(db).merge("Ven. Mary of Egypt", winner) is False
    # Merging a name onto itself is a no-op, not a self-delete.
    assert await SaintLedger(db).merge("Ven. Alypius the Stylite", other) is False

    async with db.driver._conn.execute(
            "SELECT target_id FROM follows WHERE target_type='saint' ORDER BY target_id") as cur:
        targets = [r["target_id"] for r in await cur.fetchall()]
    assert targets == sorted([winner, other]), targets   # deduped, none orphaned
    async with db.driver._conn.execute(
            "SELECT merged_into, feast_day FROM saints WHERE id = ?", (loser,)) as cur:
        row = await cur.fetchone()
        assert (row["merged_into"], row["feast_day"]) == (winner, None)
    assert loser not in {s["id"] for s in await db.all_saint_names()}
    await db.close()


async def test_export_threshold_admits_qidless_with_feast():
    """A calendar saint has no QID but a real feast day, and must still export —
    gating on `qid` alone would leave ~1600 of them stranded server-side."""
    tmp = os.path.join(tempfile.mkdtemp(), "thresh.db")
    db = await create_storage(DatabaseConfig(backend="sqlite", path=tmp))
    await db.apply_schema()
    oc = await db.upsert_source("orthocal_greek", "MIT", None, False)
    dated = await db.upsert_saint("Ven. Alypius the Stylite")
    await SaintLedger(db).contribute(
        dated, oc.source_id, 150, feast_day=Claim(["11-26"]))
    bare = await db.upsert_saint("A Name And Nothing Else")

    ids = {r["id"] for r in await db.export_saints()}
    assert dated in ids, "qid-less saint with a feast day must export"
    assert bare not in ids, "no identity and no date must still be excluded"
    await db.close()


async def test_feast_correction_remove():
    """A `remove` correction suppresses a specific wrong date contributed by
    another source — the union reducer otherwise can't drop just one value."""
    from ortho.config import Corrections
    tmp = os.path.join(tempfile.mkdtemp(), "cfr.db")
    db = await create_storage(DatabaseConfig(backend="sqlite", path=tmp))
    await db.apply_schema()
    wiki = await db.upsert_source("wikipedia", "CC-BY-SA-4.0", None, False)
    sid = await db.upsert_saint_by_qid("Q1", "Saint One")
    # Wikidata contributed a wrong date alongside a good one.
    await SaintLedger(db).contribute(
        sid, wiki.source_id, 100, feast_day=Claim(["05-05", "12-25"]))

    corr = Corrections(feast_remove={"Q1": ["12-25"]})
    await SaintLedger(db, corr).apply_corrections()
    days = json.loads((await _saint(db, sid))["feast_day"])
    assert days == ["05-05"], days           # wrong date suppressed, good one kept

    # Suppression doesn't touch the curated source's own additions.
    corr2 = Corrections(feast={"Q1": ["11-13"]}, feast_remove={"Q1": ["11-13"]})
    await SaintLedger(db, corr2).apply_corrections()
    days = json.loads((await _saint(db, sid))["feast_day"])
    assert "11-13" in days, days
    await db.close()


def test_corrections_config():
    """Decisions moved out of the config; an old block must not be ignored in silence."""
    from ortho.config import load_config
    p = os.path.join(tempfile.mkdtemp(), "c.conf")

    def load(corrections):
        with open(p, "w") as fh:
            fh.write('scraper { api_url = "https://x/api.php", user_agent = "t (a@b.c)" }\n'
                     'database { backend = "sqlite", path = "x.db" }\n' + corrections)
        return load_config(p).corrections
    assert not load("") and not load("corrections { saint_qid = [], feast = [] }")
    try:
        load('corrections { saint_qid = [], feast = [ { qid = "Q1", days = ["11-13"] } ] }')
    except ValueError as exc:
        assert "decisions.jsonl" in str(exc)
    else:
        raise AssertionError("corrections in the config must be refused")


def test_database_config():
    """A wrong key must not open another database."""
    from ortho.config import load_config
    p = os.path.join(tempfile.mkdtemp(), "c.conf")

    def load(database, **more):
        with open(p, "w") as fh:
            fh.write('scraper { api_url = "https://x/api.php", user_agent = "t (a@b.c)" }\n' + database)
        return load_config(p, more.get("over")).database

    def refused(why, *args, **more):
        try:
            load(*args, **more)
        except ValueError as exc:
            assert why in str(exc), exc
        else:
            raise AssertionError(why)
    assert load('database { backend = "sqlite", path = "x.db" }').path.endswith("x.db")
    got = load('database { backend = "postgres", host = "h", port = 1, name = "n", user = "u", password = "p", pool_min_size = 1, pool_max_size = 2 }')
    assert (got.host, got.port, got.pool_max_size) == ("h", 1, 2) and load("").backend == "postgres"
    refused("database.sqlite", 'database { backend = "sqlite", path = "x.db" }', over={"database.sqlite.path": "y.db"})
    refused("database.pth", 'database { backend = "sqlite", pth = "x.db" }')
    refused("database.path", 'database { backend = "sqlite" }')
    refused("database.path", 'database { backend = "SQLite", path = "" }')
    for name in ("scraper.conf", "lilott8.conf"):
        assert load_config(os.path.join(ROOT, name)).database.path, name


def test_held_out_questions_stay_secret():
    import logging
    import main
    from ortho.books import topics
    from types import SimpleNamespace

    class Db:
        async def nothing(self, **_):
            return []
        all_saint_names = dataset_claims = export_saints = source_records = nothing
    said, old = [], topics.questions
    catch = logging.Handler()
    catch.emit = lambda r: said.append(r.getMessage())
    main.log.addHandler(catch)
    level = main.log.level
    main.log.setLevel(logging.INFO)
    config = SimpleNamespace(saints=SimpleNamespace(curation_path=None), people=SimpleNamespace(ids_path="/nowhere/ids.jsonl", sources=[]), books=SimpleNamespace(sources=[]))
    one = {"question": "Open?", "topics": ["Fasting"], "books": ["wikidata:Q1"], "approved": False, "held_out": False}
    try:
        topics.questions = lambda *_: [one, {**one, "question": "Secret?", "held_out": True}]
        asyncio.run(main._report_questions(config, Db()))
        text = "\n".join(said)
        assert "Open?" in text and "Secret?" not in text and "0 of 1 answered" in text, text

        def damaged(*_):
            raise ValueError("questions.jsonl, line 3: damaged")
        said.clear()
        topics.questions = damaged
        asyncio.run(main._report_questions(config, Db()))
        assert "questions.jsonl, line 3" in "\n".join(said)
    finally:
        topics.questions = old
        main.log.removeHandler(catch)
        main.log.setLevel(level)


async def test_calendar_feasts():
    """The greatest saints are only under `feasts`, next to days that move with Pascha."""
    from ortho.saints.orthocal import fetch_tradition_year
    nicholas = "St Nicholas the Wonderworker, Abp. of Myra in Lycia"

    class Http:
        def __init__(self, down=()):
            self.down = down

        async def get_json(self, url):
            year, month = map(int, url.rstrip("/").split("/")[-2:])
            if (year, month) in self.down:
                raise HttpError("down")

            def day(d, saints=(), feasts=()):
                return {"year": year, "month": month, "day": d,
                        "saints": list(saints), "feasts": list(feasts) or None}
            if month == 12:
                return [day(6, [nicholas, "Theophilus"], [nicholas]),
                        day(21 if year == 2024 else 20, feasts=["Saturday before Nativity"]),
                        day(24, feasts=["Forefeast of Nativity"]), day(25, feasts=["Nativity of Christ"])]
            return [day(29, ["John Cassian"])] if (year, month) == (2024, 2) else []

    days = await fetch_tradition_year(Http(), 2024, "slavic")
    assert days == ({nicholas: {"12-06"}, "Theophilus": {"12-06"}, "Nativity of Christ": {"12-25"},
                     "John Cassian": {"02-29"}}, set()), days
    # Without the second year nobody can tell what moves: no feasts, but still the saints.
    days = await fetch_tradition_year(Http(down=[(2025, 12)]), 2024, "slavic")
    assert days == ({nicholas: {"12-06"}, "Theophilus": {"12-06"}, "John Cassian": {"02-29"}}, {"12"}), days
    days = await fetch_tradition_year(Http(down=[(2024, 12)]), 2024, "slavic")
    assert days == ({"John Cassian": {"02-29"}}, {"12"}), days


async def test_failed_month_keeps_its_days():
    from ortho.config import load_config

    down, dates = set(), {7: 23, 9: 22}

    class Http:
        async def get_json(self, url):
            year, month = map(int, url.rstrip("/").split("/")[-2:])
            if (year, month) in down:
                raise HttpError("down")
            day = dates.get(month)
            return [{"year": year, "month": month, "day": day, "saints": ["Phocas"]}] if day else []

    with tempfile.TemporaryDirectory() as d:
        config = load_config("scraper.conf")
        config.database = DatabaseConfig(backend="sqlite", path=os.path.join(d, "t.db"))
        config.orthocal.enabled, config.orthocal.traditions = True, ["slavic"]
        db = await create_storage(config.database)
        await db.apply_schema()
        try:
            for failing in ((), ((2024, 9),), ((2025, 9),)):
                down.clear()
                down.update(failing)
                await saint_intake.run_calendar(config, db, Http())
                assert {c["value"] for c in await db.feast_day_claims()} == {"07-23", "09-22"}, failing
            # A day that moved in a month we did read is replaced, whatever else failed.
            down.clear()
            down.add((2024, 1))
            dates[7] = 24
            await saint_intake.run_calendar(config, db, Http())
            assert {c["value"] for c in await db.feast_day_claims()} == {"07-24", "09-22"}
        finally:
            await db.close()        # or its thread keeps a failed run alive


class FakeWiki:
    """Wikipedia and Wikidata with one saint, Jason (Q1), who has two feast days.
    ``failure`` is what the requests in ``broken`` (all, if None) get instead."""
    def __init__(self, numbers=None):
        self.numbers, self.failure, self.broken = numbers or {}, None, None
        self.days = {"Q10": "28 April", "Q11": "12 July"}
        self.article = "Jason was a bishop."

    async def get_json(self, url, params=None, **_):
        numbered = {q: n for n, q in {**self.numbers, 999: "Q999"}.items()}
        what = "P7819" if "srsearch" in params or params.get("props") == "claims" and "Q999" in params["ids"] else \
            params.get("ids") or params.get("action")
        if self.failure and (self.broken is None or what in self.broken):
            if isinstance(self.failure, Exception):
                raise self.failure
            return self.failure
        if what == "P7819":
            if "srsearch" in params:
                return {"query": {"search": [{"title": q} for q in numbered]}}
            return {"entities": {q: {"claims": {"P7819": [{"mainsnak": {"datavalue": {"value": str(n)}}}]}}
                                 for q, n in numbered.items()}}
        if what == "parse":
            return {"parse": {"wikitext": "* [[Jason]]"}}
        if what == "query":
            return {"query": {"pages": [{"title": "Jason", "extract": self.article,
                                         "pageprops": {"wikibase_item": "Q1"}}]}}
        if what in self.days:
            return {"entities": {what: {"labels": {"en": {"value": self.days[what]}}}}}
        return {"entities": {"Q1": {
            "aliases": {"en": [{"value": "Iason"}]},
            "claims": {"P841": [{"mainsnak": {"datavalue": {"value": {"id": q}}}}
                                for q in self.days]}}}}


async def test_failed_lookups_take_nothing_away():
    with tempfile.TemporaryDirectory() as d:
        db = await create_storage(DatabaseConfig(backend="sqlite", path=os.path.join(d, "t.db")))
        await db.apply_schema()
        cfg = SimpleNamespace(license_policies=[], corrections=Corrections(), saints=SaintsConfig(
            enabled=True, wikipedia_articles=["List"], orthodoxwiki_weight=0,
            curation_path=os.path.join(d, "decisions.jsonl")))
        http = FakeWiki()

        async def run():
            await saint_intake.run_saints(cfg, db, http)
            row = await _saint(db, await db.get_saint_id_by_qid("Q1"))
            return sorted(json.loads(row["feast_day"] or "[]")), json.loads(row["alt_names"] or "[]")
        try:
            whole = (["04-28", "07-12"], ["Iason"])
            assert await run() == whole
            for http.failure in (HttpError("down", status=503), {"error": {"code": "readonly"}}):
                for http.broken in ({"Q11"}, {"Q10", "Q11"}, {"Q1"}, {"query"}, {"parse"}):
                    assert await run() == whole, (http.failure, http.broken)
            # A feast day the article states is kept for a person to look at, and never served.
            async def stated():
                return [json.loads(c["value"]) for c in await db.dataset_claims() if c["field"] == "stated_feast"]
            assert await stated() == []
            http.failure, http.article = None, "Jason was a bishop. His feast day is May 5."
            assert await run() == whole
            said = [{"day": "05-05", "page": "https://en.wikipedia.org/wiki/Jason", "says": "His feast day is May 5."}]
            assert await stated() == said
            http.failure, http.broken = HttpError("down", status=503), {"query"}
            assert await run() == whole and await stated() == said, "a failed request takes nothing away"
            http.failure, http.article = None, ""
            assert await run() == whole and await stated() == said, "nor does an empty answer"
            http.failure, http.article = None, "Jason was a bishop."
            assert await run() == whole and await stated() == [], "the article no longer says so"
            # A feast item that was deleted is no outage, so what else is gone does go.
            http.days["Q12"], http.broken = "", {"Q12"}
            http.failure = {"error": {"code": "no-such-entity"}}
            del http.days["Q11"]                      # really gone, not just unreachable
            assert await run() == (["04-28"], ["Iason"])
        finally:
            await db.close()


async def test_extra_articles():
    """Saints no list names are read by title, first, so the cap can't leave them out."""
    async def names(**kw):
        cfg = SaintsConfig(enabled=True, wikipedia_articles=["List"], **kw)
        return [n async for n, _ in fetch_saint_names(cfg, FakeWiki())]
    assert await names() == ["Jason"]
    assert await names(extra_articles=["Nectarios of Aegina", "Jason", "Nectarios of Aegina"]) == [
        "Nectarios of Aegina", "Jason"]
    assert await names(extra_articles=["Nectarios of Aegina"], max_records=1) == ["Nectarios of Aegina"]


async def _saint(db, sid):
    async with db.driver._conn.execute("SELECT * FROM saints WHERE id = ?", (sid,)) as cur:
        return await cur.fetchone()


if __name__ == "__main__":
    test_reducer_pure()
    test_multi_valued_reducer()
    test_policy_specificity()
    test_feast_day_parse()
    test_guess_saint_name()
    test_corrections_config()
    test_database_config()
    test_held_out_questions_stay_secret()
    asyncio.run(test_calendar_feasts())
    asyncio.run(test_failed_month_keeps_its_days())
    asyncio.run(test_failed_lookups_take_nothing_away())
    asyncio.run(test_extra_articles())
    asyncio.run(test_storage())
    asyncio.run(test_coverage())
    asyncio.run(test_multi_valued_storage())
    asyncio.run(test_multi_feast_storage())
    asyncio.run(test_description_and_needs_review())
    asyncio.run(test_curated_feast_correction())
    asyncio.run(test_merge_saint_by_name_carries_follows())
    asyncio.run(test_export_threshold_admits_qidless_with_feast())
    asyncio.run(test_feast_correction_remove())
    test_build_name_index_ambiguous_alias()
    asyncio.run(test_orthodoxwiki_enrichment())
    asyncio.run(test_orthodoxwiki_pages())
    test_own_name_beats_alias()
    test_biblical_title()
    test_thin_saints()
    asyncio.run(test_orthodoxwiki_story_choice())
    asyncio.run(test_icon_saint_linkage())
    print("OK")
