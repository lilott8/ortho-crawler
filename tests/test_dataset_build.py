"""Self-check for building the data set's records. Offline.
Run: ./.venv/bin/python -m tests.test_dataset_build
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import tempfile

from ortho.review import curation
from ortho.dataset import dataset
from ortho.dataset import dataset_sources
from ortho.dataset import dataset_build
from ortho.dataset import saint_ids
from ortho.config import DatabaseConfig
from ortho.dataset.dataset_build import _entry_id, names_one_person, occasion_of, reasons
from ortho.dataset.dataset_inputs import Inputs, Rows
from ortho.dataset.dataset import fact_key
from ortho.saints.saint_ledger import Claim, SaintLedger
from ortho.db.storage import create_storage


def build(saints, claims, bios, decisions, known_ids, icons=(), records=(), known_works=(), topics=(), **kw):
    return dataset_build.build(Inputs(Rows(saints, claims, bios, icons, records), decisions, known_ids, known_works, topics), **kw)


def test_one_person():
    for title, one in (
            ("Holy Martyr Pionius (250)", True), ("Theneva of Glasgow", True),
            ("Holy Hieromartyr Lucian, Presbyter of the Church of Antioch (312)", True),
            ("St Macrina, sister of St Basil the Great and St Gregory of Nyssa", True),
            ("Blessed Augustine, bishop of Hippo (430), and his mother Monica (387)", False),
            ("Anatolios & Protoleon the Martyrs converted by the martyrdom of St. George", False),
            ("Sash of the Theotokos", False), ("Nativity of Christ", False), ("Tikhvin Icon", False),
            ("Translation of the relics of St. Nectarius the Wonderworker, Bishop of Pentopolis", False),
            ("Commemoration of the canonization (1970) of St Herman of Alaska (1837)", False),
            ("Dedication of the Temple of the Holy Great Martyr George in Lydda", False),
            ("Sunday before Theophany is read on this day", False),
            ("853 Martyrs of Thrace who were drowned", False), ("Seven Hieromartyrs of Cherson", False),
            ("The Two Soldiers martyred with Saint Longinus", False),
            ("What Happened to Valentine's Day?", False),
            ("The Flight into Egypt of the Holy Family", False), ("Renewal of Constantinople", False),
            ('The Fall of Constantinople; "Blessed Constantine XII, last of the Byzantine emperors"', False),
            ("The Shepherds who saw the Lord", False), ("Holy Innocents Slain by Herod", False),
            ("Rep. Ven. Job of Pochaev", False), ("The Ethiopian Eunuch of Queen Candace", True),
            ("Our Father among the Saints Basil the Great (379).", True),
            # He may not be glorified, and a glorified one is already there without "Repose".
            ("Repose of Fr Georges Florovsky (1979) (July 29 OC)", False),
            ("Repose Ven. Herman of Alaska, Wonderworker of All America", False)):
        assert names_one_person(title) is one, title
    assert not names_one_person("Paul of Thebes and John Calabytes", {"iohn"})


def test_occasion():
    for title, want in (
            ("Sash of the Theotokos", "object"), ("The Placing of the Precious Robe of the Lord in Moscow (1625)", "object"),
            ("Exaltation (Elevation) of the Precious Cross", "object"), ("Veneration of Chains of Apostle Peter", "object"),
            ("Trans. Rel. Theodore Stratelates", "relics_moved"), ("Transl. Relics of St John Chrysostom", "relics_moved"),
            ("The Translation of the Relics of Dionysios of Zakynthos, Bishop of Aegina", "relics_moved"),
            ("Unc. Rel. Ven. Seraphim of Sarov", "relics_found"),
            ("1st and 2nd Finding Honorable Head of St John the Baptist", "relics_found"),
            ("Miracle of Archangel Michael at Colossae", "miracle"), ("Synaxis of Archangel Gabriel", "synaxis"),
            ("The Synaxis of the Icon of the Mother of God of Prusa", "icon"), ("Tikhvin Icon", "icon"),
            ("Nativity of St John the Baptist", "birth"), ("Conception of St John the Baptist", "conception"),
            ("Commemoration of the canonization (1970) of St Herman of Alaska (1837)", "glorification"),
            ("Dedication of the Temple of the Holy Great Martyr George in Lydda", "church_dedication"),
            ("Commemoration of the First Ecumenical Council (325)", "other"),
            ("Beheading of St John the Baptist", "repose"),
            ("Dormition Righteous Anna, Mother of Theotokos", "repose"),
            ("Rep. Bl. John of Ustiug", "repose"), ("The Flight into Egypt of the Holy Family", "other"),
            ("Repose of Ven. Sergius of Radonezh", "repose"), ("Commemoration of the Vladimir Icon of the Most Holy Mother of God", "icon"),
            ("Holy Martyrs Hypatius and Andrew, Confessors of the Holy Icons (8th c.)", "unspecified"),
            ("Holy Martyr Pionius (250)", "unspecified")):
        assert occasion_of(title) == want, (title, occasion_of(title))


WIKI = '"Nicholas", Wikipedia (en.wikipedia.org), CC-BY-SA-4.0, https://en.wikipedia.org/wiki/Saint_Nicholas'


def example():
    """(saints, claims, bios, decisions): one of everything."""
    def saint(id, name, qid=None, merged_into=None):
        return {"id": id, "canonical_name": name, "qid": qid, "merged_into": merged_into}

    def claim(saint_id, name, field, value, source):
        return {"saint_id": saint_id, "claimed_as": name, "field": field, "value": value,
                "source": source, "observed_at": "2026-12-20 10:00:00"}
    nicholas = "St Nicholas the Wonderworker, Abp. of Myra in Lycia"
    saints = [saint(1, "Saint Nicholas", "Q1"), saint(2, nicholas, merged_into=1),
              saint(3, "Holy Martyr Pionius (250)"), saint(4, "Nativity of Christ"),
              saint(5, "Boris and Gleb", "Q5"), saint(6, "Michael (archangel)", "Q6"),
              saint(7, "A Town", "Q7"), saint(8, "Undecided", "Q8"), saint(9, "miracle"),
              saint(11, "What Happened to Valentine's Day?"),
              saint(12, "Paul of Thebes and John Calabytes"), saint(13, "John of Damascus"),
              saint(10, "Seen Only In A List", merged_into=1)]
    claims = [
        claim(1, "Saint Nicholas", "alt_names", "Nikolaos", "wikipedia"),
        claim(1, "Saint Nicholas", "alt_names", "Saint Nicholas", "wikipedia"),
        claim(1, "Saint Nicholas", "feast_day", "12-19", "wikipedia"),
        claim(1, "Saint Nicholas", "bio", "He was bishop.", "wikipedia"),
        claim(1, nicholas, "feast_day", "12-06", "orthocal_slavic"),
        claim(1, nicholas, "feast_day", "12-06", "orthocal_greek"),
        claim(1, nicholas, "alt_names", "Nicholas the Wonderworker, Abp. of Myra in Lycia", "orthocal_slavic"),
        claim(1, "Saint Nicholas", "feast_day", "05-09", "curated"),
        claim(1, "Saint Nicholas", "feast_day", "12-06", "curated"),
        claim(3, "Holy Martyr Pionius (250)", "feast_day", "03-11", "orthocal_greek"),
        claim(4, "Nativity of Christ", "feast_day", "12-25", "orthocal_slavic"),
        claim(5, "Boris and Gleb", "feast_day", "07-24", "orthocal_slavic"),
        claim(6, "Michael (archangel)", "feast_day", "11-08", "orthocal_slavic"),
        claim(11, "What Happened to Valentine's Day?", "feast_day", "02-14", "orthocal_greek"),
        claim(12, "Paul of Thebes and John Calabytes", "feast_day", "01-15", "orthocal_greek"),
        claim(7, "A Town", "feast_day", "01-01", "orthocal_slavic"),
        claim(8, "Undecided", "feast_day", "02-02", "wikipedia")]
    bios = [{"id": 1, "bio_text": "He was bishop.", "bio_license": "CC-BY-SA-4.0", "bio_attribution": WIKI},
            {"id": 5, "bio_text": "Brothers.", "bio_license": "CC-BY-SA-4.0", "bio_attribution": None},
            {"id": 8, "bio_text": None, "bio_license": None, "bio_attribution": None}]
    decisions = {"saint:Q1": {"status": "approved", "name": "Nicholas of Myra"},
                 "saint:Q7": {"status": "rejected", "name": "A Town"},
                 "feast:Q1": {"days": ["12-06", "05-09"], "remove": ["12-19"]},
                 "feast:Q8": {"days": ["02-03"]}}
    return saints, claims, bios, decisions


def load(records):
    conn = dataset.create(os.path.join(tempfile.mkdtemp(), "t.db"))
    for r in records:
        dataset.add(conn, r)
    dataset.check(conn)
    return conn


def test_build():
    built = build(*example(), [])
    conn = load(built.records)
    got = conn.execute("SELECT name, kind, sainthood FROM person ORDER BY id").fetchall()
    assert got == [("Nicholas of Myra", "person", "confirmed"), ("Boris and Gleb", "group", "confirmed"),
                   ("Michael (archangel)", "angel", "confirmed"), ("Undecided", "person", "candidate"),
                   ("Pionius", "person", "confirmed")], got
    assert [x["id"] for x in built.new_ids] == [f"s{n:06d}" for n in range(1, 6)]
    assert built.new_ids[0]["keys"][0] == "Q1" and "Saint Nicholas" in built.new_ids[0]["keys"]

    assert {r["person"] for r in built.records if r["record"] == "included_for"} == {
        "s000001", "s000002", "s000003", "s000005"}, "everybody confirmed, and not the candidate"

    nicholas = dataset.flat(conn, "s000001")
    assert [(f["day"], f["kept_by"], f["occasion"]) for f in nicholas["feasts"]] == [
        ("05-09", "eastern_orthodox", "unspecified"),
        ("12-06", "greek_tradition, slavic_tradition", "unspecified")], nicholas["feasts"]
    assert {n["text"] for n in nicholas["names"]} == {
        "Nikolaos", "Saint Nicholas", "Nicholas the Wonderworker, Abp. of Myra in Lycia"}
    assert conn.execute("SELECT scheme, value FROM external_id WHERE person = 's000001' ORDER BY 1"
                        ).fetchall() == [("app", "saint:Q1"), ("wikidata", "Q1")]

    def evidence(fact):
        return set(conn.execute("SELECT source, locator, retrieved FROM evidence WHERE fact = ?", (fact,)))
    entry = conn.execute("SELECT id FROM commemoration WHERE title LIKE 'St Nicholas%'").fetchone()[0]
    assert len(entry) == 14 and entry.startswith("c-")
    assert evidence(f"observance:{entry}:slavic_tradition:12-06") == {
        ("orthocal.info", "https://orthocal.info/api/slavic/gregorian/2024/12/6/", "2026-12-20")}
    assert evidence("name:s000001:Nikolaos") == {
        ("wikidata", "https://www.wikidata.org/wiki/Q1", "2026-12-20")}
    ruled, = conn.execute("SELECT o.fact, status FROM observance o JOIN fact ON fact.id = o.fact "
                          "WHERE church = 'eastern_orthodox'").fetchall()
    assert ruled[1] == "accepted" and evidence(ruled[0]) == {("decisions", "feast:Q1", "2026-12-20")}
    text, = conn.execute("SELECT fact, person, body, license, attribution FROM text").fetchall()
    assert text[0] == "text:s000001:life:en:wikipedia_en" and text[4] == WIKI
    assert evidence(text[0]) == {("wikipedia_en", "https://en.wikipedia.org/wiki/Saint_Nicholas", "2026-12-20")}

    # An event has a day but no saint; so does an entry whose saint was rejected.
    assert built.report["unlinked"] == ["A Town", "Nativity of Christ", "Paul of Thebes and John Calabytes"]
    assert conn.execute("SELECT count(*) FROM commemoration WHERE title = 'Nativity of Christ'").fetchone()[0]
    assert built.report["no_church"] == ["Undecided: 02-02"], built.report["no_church"]


def test_build_takes_who_is_doubtful():
    """The site keeps it between builds, as working it out is slow and rarely differs."""
    saints, claims, bios, decisions = example()
    usual = build(saints, claims, bios, decisions, []).records
    assert build(saints, claims, bios, decisions, [], doubtful=set()).records == usual
    name = next(x["canonical_name"] for x in saints if "Pionius" in x["canonical_name"])
    assert "Pionius" not in {r.get("name") for r in build(saints, claims, bios, decisions, [], doubtful={name}).records}


def test_ids_and_digests_never_change():
    """People's sign-offs are stored with these."""
    records = build(*example(), []).records
    said = {dataset.fact_key(r): dataset.digest(r) for r in records if r["record"] in dataset.FACTS}
    said.update((r["id"], dataset.digest(r)) for r in records if r["record"] == "person")
    for key, digest in {
            "s000001": "e9c5c432726b", "s000004": "f85d20a36b49",
            "commemoration_saint:c-6bd6c20d0e2b:s000001": "2bb4ab95e4c6",
            "name:s000001:Nikolaos": "1f802cef4bb7",
            "observance:c-6bd6c20d0e2b:greek_tradition:12-06": "f6fd9f48eaae",
            "text:s000001:life:en:wikipedia_en": "0d326f358c20"}.items():
        assert said[key] == digest, key


def test_build_again():
    saints, claims, bios, decisions = example()
    first = build(saints, claims, bios, decisions, [])
    # The database is rebuilt: other row numbers, another order.
    for r in saints + bios:
        r["id"] += 50
        if r.get("merged_into"):
            r["merged_into"] += 50
    for c in claims:
        c["saint_id"] += 50
    second = build(saints[::-1], claims[::-1], bios[::-1], decisions, first.new_ids)
    assert not second.new_ids
    assert second.records == first.records and second.report == first.report

    # Pionius turns out to be Nicholas: his id stays, pointing on.
    next(s for s in saints if s["id"] == 53)["merged_into"] = 51
    next(c for c in claims if c["value"] == "03-11")["saint_id"] = 51
    third = build(saints, claims, bios, decisions, first.new_ids)
    conn = load(third.records)
    assert conn.execute("SELECT merged_into FROM person WHERE id = 's000005'").fetchall() == [("s000001",)]
    assert len(dataset.flat(conn, "s000001")["feasts"]) == 3


def test_decisions():
    saints, claims, bios, decisions = example()
    known = build(saints, claims, bios, decisions, []).new_ids
    nicholas, boris, undecided, pionius = "s000001", "s000002", "s000004", "s000005"
    pionius_entry = "c-" + hashlib.sha1(b"Holy Martyr Pionius (250)").hexdigest()[:12]
    seen = [{"source": "oca.org", "locator": "https://x", "retrieved": "2026-12-30"}]

    def ruled(**more):
        built = build(saints, claims, bios, {**decisions, **more}, known)
        assert not built.new_ids
        return built, load(built.records)

    def sainthood(conn, sid):
        return conn.execute("SELECT sainthood, sainthood_note FROM person WHERE id = ?", (sid,)).fetchone()

    def link(conn, sid):
        return conn.execute("SELECT c.title, f.status, f.note FROM commemoration_saint cs JOIN fact f ON "
                            "f.id = cs.fact JOIN commemoration c ON c.id = cs.commemoration "
                            "WHERE person = ? ORDER BY 1", (sid,)).fetchall()

    # An entry of several people, or of an event, is linked to whom it is about.
    several = "Paul of Thebes and John Calabytes"
    built, conn = ruled(**{f"entry:{several}": {"saints": [undecided, pionius], "occasion": "synaxis"},
                           "entry:Nativity of Christ": {"saints": []}})
    assert (several, "accepted", None) in link(conn, undecided) and (several, "accepted", None) in link(conn, pionius)
    assert sainthood(conn, undecided)[0] == "confirmed", "a calendar entry confirms"
    assert conn.execute("SELECT occasion FROM observance JOIN commemoration c ON c.id = commemoration "
                        "WHERE title = ?", (several,)).fetchone() == ("synaxis",)
    assert built.report["unlinked"] == ["A Town"], "a decided entry needs no more attention"
    # It replaces the automatic link, and an entry given away makes no saint of its own.
    built, conn = ruled(**{"entry:Boris and Gleb": {"saints": [nicholas]}})
    assert not link(conn, boris) and sainthood(conn, boris)[0] == "candidate"

    built, conn = ruled(**{f"sainthood:{pionius}": {"sainthood": "not_a_saint", "note": "A heretic."}})
    assert sainthood(conn, pionius) == ("not_a_saint", "A heretic.")
    assert link(conn, pionius) == [("Holy Martyr Pionius (250)", "rejected", "A heretic.")]

    veneration = {"record": "veneration", "person": undecided, "church": "serbia",
                  "veneration": "venerated", "evidence": seen}
    built, conn = ruled(**{f"fact:veneration:{undecided}:serbia": {"record": veneration}})
    assert sainthood(conn, undecided)[0] == "confirmed"
    built, conn = ruled(**{f"fact:veneration:{undecided}:coptic": {"record": {**veneration, "church": "coptic"}}})
    assert sainthood(conn, undecided)[0] == "candidate", "not an Eastern Orthodox church"

    repose = {"record": "life_event", "person": nicholas, "kind": "repose", "date": "0343-12-06", "evidence": seen}
    built, conn = ruled(**{
        "fact:name:s000001:Nikolaos": {"status": "rejected", "note": "Greek, not English."},
        "fact:life_event:s000001:repose:0343-12-06": {"record": repose},
        f"fact:commemoration_saint:{pionius_entry}:{pionius}": {"status": "disputed", "note": "Which one?"}})
    assert conn.execute("SELECT status, note FROM fact WHERE id = 'name:s000001:Nikolaos'").fetchone() == (
        "rejected", "Greek, not English.")
    assert conn.execute("SELECT status, locator FROM fact JOIN evidence e ON e.fact = fact.id "
                        "WHERE id LIKE 'life_event:%'").fetchall() == [("accepted", "https://x")]
    assert sainthood(conn, pionius)[0] == "candidate", "a disputed link confirms nobody"
    assert not built.report["unused"]

    stale = {"entry:Gone": {"saints": [nicholas]}, "entry:Nativity of Christ": {"saints": ["s000099"]},
             "sainthood:s000098": {"sainthood": "candidate", "note": "x"},
             "fact:name:s000001:Gone": {"status": "rejected", "note": "x"},
             "fact:name:s000097:New": {"record": {"record": "name", "person": "s000097", "text": "New",
                                                  "kind": "variant", "evidence": seen}}}
    built, conn = ruled(**stale)
    assert built.report["unused"] == sorted(stale), built.report["unused"]


def test_entry_of_its_own_saint():
    """Saying what an entry is about must not take away the saint who came from it."""
    saints, claims, bios, decisions = example()
    known = build(saints, claims, bios, decisions, []).new_ids
    pionius = "s000005"
    own = {"entry:Holy Martyr Pionius (250)": {"saints": [pionius], "occasion": "repose"}}
    built = build(saints, claims, bios, {**decisions, **own}, known)
    conn = load(built.records)
    assert conn.execute("SELECT sainthood, name FROM person WHERE id = ?", (pionius,)).fetchone() == (
        "confirmed", "Pionius")
    assert conn.execute("SELECT occasion FROM observance o JOIN commemoration c ON c.id = o.commemoration "
                        "WHERE title LIKE '%Pionius%'").fetchone() == ("repose",)
    assert not built.report["unused"]


def test_decisions_follow_a_merge():
    saints, claims, bios, decisions = example()
    known = build(saints, claims, bios, decisions, []).new_ids
    nicholas, pionius = "s000001", "s000005"
    entry = "c-" + hashlib.sha1(b"Holy Martyr Pionius (250)").hexdigest()[:12]
    row = {s["canonical_name"]: s for s in saints}
    target = next(s for s in saints if s["qid"] and s["id"] == 1)
    source = row["Holy Martyr Pionius (250)"]
    source["merged_into"] = target["id"]
    for c in claims:
        if c["saint_id"] == source["id"]:
            c["saint_id"] = target["id"]
    joined = build(saints, claims, bios, decisions, known)
    assert saint_ids.current(known + joined.new_ids)[pionius]["merged_into"] == nicholas

    def ruled(**more):
        built = build(saints, claims, bios, {**decisions, **more}, known)
        return built, load(built.records)

    built, conn = ruled(**{f"sainthood:{pionius}": {"sainthood": "not_a_saint", "note": "x"}})
    assert conn.execute("SELECT sainthood FROM person WHERE id = ?", (nicholas,)).fetchone() == ("not_a_saint",)

    seen = [{"source": "oca.org", "locator": "https://x", "retrieved": "2026-12-30"}]
    built, conn = ruled(**{
        f"fact:commemoration_saint:{entry}:{pionius}": {"status": "rejected", "note": "x"},
        f"fact:veneration:{pionius}:serbia": {"record": {
            "record": "veneration", "person": pionius, "church": "serbia", "veneration": "venerated",
            "evidence": seen}}})
    assert conn.execute("SELECT status FROM fact WHERE id = ?", (
        f"commemoration_saint:{entry}:{nicholas}",)).fetchone() == ("rejected",)
    assert conn.execute("SELECT person FROM veneration").fetchall() == [(nicholas,)]
    assert not built.report["unused"], built.report["unused"]

    # Two linked people who turn out to be one: nobody is linked to themselves.
    tie = f"fact:link:{nicholas}:sibling:{pionius}"
    built, conn = ruled(**{tie: {"record": {"record": "link", "person": nicholas, "kind": "sibling",
                                            "other_person": pionius, "evidence": seen}}})
    assert not [r for r in built.records if r["record"] == "link"]
    assert built.report["unused"] == [tie]

    # Two decisions that disagree: the one about the id still in use wins, the other is reported.
    old, new = f"sainthood:{pionius}", f"sainthood:{nicholas}"
    built, conn = ruled(**{old: {"sainthood": "not_a_saint", "note": "x"}, new: {"sainthood": "candidate", "note": "y"}})
    assert conn.execute("SELECT sainthood_note FROM person WHERE id = ?", (nicholas,)).fetchone() == ("y",)
    assert built.report["unused"] == [old]


def test_icons():
    saints, claims, bios, decisions = example()
    known = build(saints, claims, bios, decisions, []).new_ids
    nicholas = next(x["id"] for x in known if "Q1" in x["keys"])
    nativity = _entry_id("Nativity of Christ")

    def icon(uri, **more):
        return {"uri": uri, "title": "Icon", "description": "https://page", "license": "by", "attribution": "Museum",
                "crawl_status": "approved", "quarantine_reason": None, "local_path": "/x/ab.jpg", "source": "openverse", **more}

    key = curation.icon_key
    icons = [icon("u1"), icon("u2"), icon("u3", source="met_api", description="Plaque"), icon("u4", crawl_status="quarantined"),
             icon("u5", attribution=None)]
    yes = {"status": "approved", "name": "Shown", "saints": []}
    given = {**decisions, key("u1"): {**yes, "saints": ["saint:Q1"], "feasts": [nativity]}, key("u3"): {**yes, "nobody": True},
             key("u4"): yes, key("u5"): yes}

    def built(more=(), rows=saints, said=claims):
        b = build(rows, said, bios, {**given, **dict(more)}, known, icons)
        load(b.records)
        return b, {fact_key(r): r for r in b.records if r["record"] == "depicts"}
    b, shown = built()
    assert [r for r in b.records if r["record"] == "icon"] == [
        {"record": "icon", "id": key("u1"), "name": "Shown", "title": "Icon", "license": "by", "attribution": "Museum",
         "url": "https://page", "image": "u1", "source": "openverse"},
        {"record": "icon", "id": key("u3"), "name": "Shown", "title": "Icon", "license": "by", "attribution": "Museum",
         "url": "u3", "image": "u3", "source": "met_api"}], "not the undecided, held or uncredited one"
    assert set(shown) == {f"depicts:{key('u1')}:{nicholas}", f"depicts:{key('u1')}:{nativity}"}
    assert {(f["status"], f["evidence"][0]["source"]) for f in shown.values()} == {("accepted", "decisions")}
    assert not b.report["unused"]

    for lost in ({"saints": ["saint:Q999"]}, {"feasts": ["c-0123456789ab"]}):
        b, shown = built({key("u1"): {**yes, **lost}})
        assert not shown and b.report["lost_links"] == [key("u1")], "what it showed is gone; somebody should look"
        assert not b.report["unused"], "the approval itself still counts"

    # Nicholas is found to be the same as Pionius, who was there first: the icon shows that one.
    pionius = next(x["id"] for x in known if "Holy Martyr Pionius (250)" in x["keys"])
    joined = [{**s, "merged_into": 1} if s["id"] == 3 else s for s in saints]
    b, shown = built(rows=joined, said=[{**c, "saint_id": 1} if c["saint_id"] == 3 else c for c in claims])
    main = next(r for r in b.records if r["record"] == "person" and r["id"] in (nicholas, pionius) and not r.get("merged_into"))["id"]
    assert f"depicts:{key('u1')}:{main}" in shown and not b.report["lost_links"]


def test_sign_off():
    saints, claims, bios, decisions = example()
    known = build(saints, claims, bios, decisions, []).new_ids
    nicholas = next(x["id"] for x in known if "Q1" in x["keys"])

    def built(**more):
        return build(saints, claims, bios, {**decisions, **more}, known)

    def mine(b):
        return {dataset.fact_key(r): r for r in b.records if r.get("person") == nicholas and "status" in r}
    before = mine(built())
    check = {f"checked:{nicholas}": {"facts": {k: dataset.digest(r) for k, r in before.items()}}}
    b = built(**check)
    load(b.records)
    assert {r["status"] for r in mine(b).values()} == {"accepted"} and not b.report["unused"]

    # Something else said later isn't checked, though its id is the same.
    text = next(k for k in before if k.startswith("text:"))
    bios[0]["bio_text"] = "He was a bishop."
    assert mine(built(**check))[text]["status"] == "imported"
    bios[0]["bio_text"] = "He was bishop."
    name = f"name:{nicholas}:Nikolaos"
    ruled = built(**check, **{f"fact:{name}": {"status": "disputed", "note": "x"}})
    assert mine(ruled)[name]["status"] == "disputed", "a ruling on one fact wins"
    assert built(**{"checked:s000099": check[f"checked:{nicholas}"]}).report["unused"] == ["checked:s000099"]

    # Checked under an id that was joined to another since.
    joined = known + [{"id": "s000099", "keys": ["Old"], "merged_into": nicholas}]
    old = {"checked:s000099": {"facts": {k.replace(nicholas, "s000099"): v for k, v in
                                         check[f"checked:{nicholas}"]["facts"].items()}}}
    b = build(saints, claims, bios, {**decisions, **old}, joined)
    assert {r["status"] for r in mine(b).values()} == {"accepted"} and not b.report["unused"]


def test_reasons():
    def fact(record, person, status="imported", **more):
        return {"record": record, "person": person, "status": status, **more}
    people = [{"id": i, "sainthood": "confirmed" if i == "basil" else "not_a_saint"} for i in (
        "basil", "libanius", "pupil", "macrina", "arius", "origen", "suggested", "abbot")]
    facts = [fact("link", "libanius", kind="taught", other_person="basil"),
             fact("link", "libanius", kind="taught", other_person="pupil"),
             fact("role", "macrina", "accepted", role="teacher"),
             fact("link", "basil", kind="opposed_by", other_person="arius"),
             fact("role", "origen", role="writer"),
             fact("link", "basil", "suggested", kind="met", other_person="suggested"),
             fact("role", "abbot", role="abbot")]
    assert reasons(people, facts) == {
        "basil": {"venerated"}, "libanius": {"linked"}, "macrina": {"shaped"}, "arius": {"linked"},
        "origen": {"wrote"}}, "a pupil of somebody only linked isn't followed; an office nobody checked isn't enough"


def test_name_and_place():
    saints, claims, bios, decisions = example()
    known = build(saints, claims, bios, decisions, []).new_ids
    pionius = next(x["id"] for x in known if x["keys"][0].startswith("Holy Martyr Pionius"))
    born = {"record": "life_event", "person": pionius, "kind": "birth", "date": "0200~", "place": "g000001",
            "evidence": [{"source": "x", "locator": "y", "retrieved": "2026-12-30"}]}
    b = build(saints, claims, bios, {
        **decisions, f"name:{pionius}": {"name": "Pionius of Smyrna"},
        "place:g000001": {"name": "Smyrna", "modern_country": "Turkey"},
        "fact:" + dataset.fact_key(born): {"record": born}}, known)
    doc = dataset.flat(load(b.records), pionius)
    assert doc["name"] == "Pionius of Smyrna" and doc["life"][0]["place"] == "Smyrna"
    assert not b.report["unused"]


def test_every_source_is_judged():
    def built(**decisions):
        saints, claims, bios, given = example()
        return build(saints, claims, bios, {**given, **decisions}, [])
    records = built().records
    sources = {r["id"]: r for r in records if r["record"] == "source"}
    cited = [(e, sources[e["source"]]) for r in records for e in r.get("evidence", ())]
    assert cited and all(e["license"] and e["attribution"] for e, _ in cited)
    for e, s in cited:
        want = "undecided" if s["id"] == "orthocal.info" else "yes"
        assert dataset_sources.standing(e, s) == want, e
    text = next(r for r in records if r["record"] == "text")
    assert (text["evidence"][0]["license"], text["evidence"][0]["attribution"]) == ("CC-BY-SA-4.0", WIKI)

    # A book nobody registered is taken in and flagged; what was decided isn't written to.
    mine = {"record": "name", "person": "s000001", "text": "Nicolas", "kind": "variant",
            "evidence": [{"source": "Some Book", "locator": "p. 3", "retrieved": "2026-12-31"}]}
    b = built(**{"fact:name:s000001:Nicolas": {"record": mine}})
    book = next(r for r in b.records if r["record"] == "source" and r["id"] == "Some Book")
    assert (book["license"], book["may_release"]) == ("unknown", "unknown")
    assert "license" not in mine["evidence"][0], "the decision itself stays as written"

    yes = {"may_release": "yes", "license": "CC-BY-4.0", "terms": "By mail.", "by": "The author", "on": "2027-01-05"}
    b = built(**{"source:orthocal.info": yes, "source:patristic.io": {"may_release": "no", "terms": "x", "on": "2027-01-05"},
                 "source:typo": yes})
    s = next(r for r in b.records if r["record"] == "source" and r["id"] == "orthocal.info")
    assert (s["may_release"], s["license"], s["checked"]) == ("yes", "CC-BY-4.0", "2027-01-05") and "by" not in s
    assert b.report["unused"] == ["source:typo"], "an answer may come before the crawler"


def test_standing():
    def of(license="X", **source):
        return dataset_sources.standing({"license": license}, source)
    assert of(may_release="yes") == "yes" and of(may_release="no", show=True) == "no"
    assert of(may_release="unknown") == "undecided"
    assert (of(may_release="unknown", show=True), of(may_release="unknown", show=False)) == ("shown", "held")
    assert of("unknown", may_release="yes") == "undecided", "this page says nothing, whatever the site says"
    assert dataset_sources.standing({}, {"may_release": "yes"}) == "undecided"


def test_claims_query():
    async def go():
        db = await create_storage(DatabaseConfig(
            backend="sqlite", path=os.path.join(tempfile.mkdtemp(), "t.db")))
        try:
            await db.apply_schema()
            main = await db.upsert_saint_by_qid("Q1", "Saint Nicholas")
            other = await db.upsert_saint("St Nicholas the Wonderworker")
            src = await db.upsert_source("orthocal_slavic", "MIT", None, False)
            ledger = SaintLedger(db)
            await ledger.contribute(other, src.source_id, 150, feast_day=Claim(["12-06"]))
            await ledger.merge("St Nicholas the Wonderworker", main)
            row, = await db.dataset_claims()
            assert str(row.pop("observed_at"))[:2] == "20"
            assert row == {"saint_id": main, "claimed_as": "St Nicholas the Wonderworker",
                           "field": "feast_day", "value": "12-06", "source": "orthocal_slavic"}
        finally:
            await db.close()
    asyncio.run(go())


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("dataset build self-check OK")
