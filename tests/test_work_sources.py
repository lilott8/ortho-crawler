"""Self-check for what the books importer makes of its sources. Offline.
Run: ./.venv/bin/python -m tests.test_work_sources"""

from __future__ import annotations

import asyncio
import copy
import logging
import os
import tempfile
from types import SimpleNamespace

from ortho.people import people_sources
from ortho.books import work_sources as ws
from ortho.books import works
from ortho.config import BOOK_SOURCES, BooksConfig, Corrections, DatabaseConfig, PeopleConfig
from ortho.dataset.dataset_inputs import source_records
from ortho.net.http_client import HttpError
from ortho.saints.saint_ledger import Claim, SaintLedger
from ortho.db.storage import create_storage
from tests.test_open_library import author, book, write
from tests.test_people_sources import item, year

# As Wikidata had them on 2027-01-01, shortened.
CENTURY = {"time": "+0801-01-01T00:00:00Z", "precision": 7}
ITEMS = {
    "Q2625363": {**item("The Ladder of Divine Ascent", ("P50", "Q317072"), ("P921", "Q607715"), types=("Q7725634",)),
                 "labels": {"en": {"value": "The Ladder of Divine Ascent"}, "el": {"value": "Κλίμαξ"}, "ru": {"value": "Лествица"}}},
    "Q101195487": item("Bede, Ecclesiastical History of the English People", ("P50", "Q154938"), ("P577", year(1955)), types=("Q3331189",)),
    "Q123120545": {**item("Photius’ Library, book 1", ("P50", "Q243187"), ("P361", "Q2593363"), ("P571", CENTURY), ("P136", "Q124761"),
                          types=("Q47461344",)),
                   "labels": {"en": {"value": "Photius’ Library, book 1"}, "la": {"value": "Photii Bibliotheca, liber 1"}}},
    "Q179755": item("Book of Nahum", ("P50", "Q1981722"), ("P136", "Q3779692"), types=("Q179461", "Q29154430")),
    "Q111593818": item("Lucis Creator optime", ("P50", "Q42827", {"P5102": {"id": "Q230768"}}), ("P136", "Q116953130"), types=("Q602446",)),
    "Q27321": item("One Day in the Life of Ivan Denisovich", ("P50", "Q34474", {"P1932": "А. Солженицын"}), ("P571", year(1959)),
                   ("P577", year(1962)), ("P7937", "Q8261"), ("P7937", "Q149537"), ("P1476", {"text": "Один день Ивана Денисовича", "language": "ru"}),
                   ("P407", "Q7737"), types=("Q7725634",)),
    "Q36": item("De Trinitate", ("P50", "Q8018", {"P1480": {"id": "Q18912752"}}), ("P50", "Q9"), ("P407", "Q397"), ("P136", "Q384515"),
                types=("Q7725634",)),
    "Q37": item("Commentary on John", ("P50", "Q8018"), ("P921", "Q36766"), types=("Q11611056",)),
    "Q38": item("A thing", ("P50", "Q8018"), types=("Q12345",)),
    "Q39": item("About angina", ("P50", "Q8018"), types=("Q13442814",)),
    "Q40": item("Sermones", ("P50", "Q8018"), ("P629", "Q41"), types=()),
    "Q42": item(None, ("P50", "Q8018"), types=("Q7725634",)),
    "Q43": {**item(None, ("P50", "Q8018"), types=("Q60797",)), "labels": {"de": {"value": "Predigt"}, "la": {"value": "Sermo"}}},
    "Q44": {**item(None, ("P50", "Q8018"), types=("Q60797",)), "labels": {"ru": {"value": "Мысли"}, "de": {"value": "Gedanken"}}},
    "Q45": {**item(None, ("P50", "Q8018"), types=("Q60797",)), "labels": {"pl": {"value": "całość"}}}}
LABELS = {"Q7725634": "literary work", "Q47461344": "written work", "Q3331189": "version, edition or translation", "Q179461": "religious text",
          "Q29154430": "book of the Bible", "Q602446": "lyrics", "Q11611056": "Biblical commentary", "Q12345": "gizmo", "Q13442814": "scholarly article",
          "Q8261": "novel", "Q149537": "novella", "Q116953130": "hymn text", "Q3779692": "prophetic books", "Q124761": "epitome", "Q384515": "treatise",
          "Q397": "Latin", "Q7737": "Russian", "Q60797": "sermon"}


def made(items=None, labels=LABELS):
    pages, unknown = ws.wikidata_works(items or ITEMS, labels)
    return {v["ref"].split(":")[1]: v for said in pages.values() for _, v in said}, pages, unknown


def test_wikidata():
    got, pages, unknown = made()
    assert "https://www.wikidata.org/wiki/Q2625363" in pages and all(kind == "work" for said in pages.values() for kind, _ in said)
    assert got["Q2625363"] == {"ref": "wikidata:Q2625363", "title": "The Ladder of Divine Ascent", "names": [["Κλίμαξ", "el"]],
                               "by": [["wikidata:Q317072", "author"]], "same": [], "date": None, "language": None, "kinds": [],
                               "subjects": ["wikidata:Q607715"], "part_of": None, "is": "work"}
    assert {q: v["is"] for q, v in got.items()} == {
        "Q2625363": "work", "Q101195487": "edition", "Q123120545": "work", "Q179755": "bible", "Q111593818": "song", "Q27321": "work",
        "Q36": "work", "Q37": "work", "Q38": "work", "Q39": "no_book", "Q40": "edition", "Q43": "work", "Q44": "work"}
    photius = got["Q123120545"]
    assert (photius["part_of"], photius["date"], photius["kinds"]) == ("wikidata:Q2593363", "08XX", [])
    ivan = got["Q27321"]
    assert (ivan["kinds"], ivan["date"], ivan["language"], ivan["names"]) == (["other"], "1959", "ru", [["Один день Ивана Денисовича", "ru"]])
    assert got["Q36"]["by"] == [["wikidata:Q8018", "attributed"], ["wikidata:Q9", "author"]]
    assert (got["Q36"]["language"], got["Q36"]["kinds"], got["Q37"]["kinds"]) == ("la", ["treatise"], ["commentary"])
    assert got["Q38"]["kinds"] == ["other"] and dict(unknown) == {"gizmo": 1}
    assert got["Q43"]["title"] == "Sermo" and got["Q43"]["names"] == [], "no English title"
    assert got["Q44"]["title"] == "Gedanken" and got["Q44"]["names"] == [], "any title rather than none"
    assert "Q42" not in got, "no title at all"
    assert "Q45" not in made()[0], "no title"
    assert "Q37" not in made(labels={k: v for k, v in LABELS.items() if k != "Q11611056"})[0], "what its type is wasn't answered"


SCHMEMANN = "Shmeman, Aleksandr, 1921-1983"


def hit(number, label, contributors, *subjects):
    return {"uri": f"http://id.loc.gov/resources/works/{number}", "aLabel": label, "token": str(number),
            "more": {"contributors": contributors, "subjects": list(subjects)}}


ANSWER = {"count": 5, "hits": [
    hit(20279723, f"{SCHMEMANN}. Osnovy russkoĭ kulʹtury : Besedy na Radio svoboda 1970-1971", [SCHMEMANN, "Шмеман, Александр, 1921-1983"],
        "Radio Liberty--Public opinion.", "Religion and culture--Russia (Federation)--History"),
    hit(20951707, "Prot. Aleksandr Shmeman, prot. Georgiĭ Florovskiĭ : pisʹma 1947-1955 godov", ["Gavrilyuk, Paul L."], SCHMEMANN),
    hit(3, "Schmemann, Serge. Echoes of a native land", ["Schmemann, Serge"]),
    hit(4, "Ultimate questions : an anthology of modern Russian religious thought", [SCHMEMANN]),
    hit(5, f"{SCHMEMANN}. For the li[fe] of the world", [SCHMEMANN], "Sacraments.")]}


def test_library():
    """Review focus: books about somebody, and by a namesake, aren't theirs."""
    assert ws.holdings("wikidata:Q1860711", "n50074808", SCHMEMANN, ANSWER) == [
        ("holding", {"ref": "id.loc.gov:20279723", "title": "Osnovy russkoĭ kulʹtury : Besedy na Radio svoboda 1970-1971", "by": "wikidata:Q1860711",
                     "author": "n50074808", "headings": ["Radio Liberty--Public opinion", "Religion and culture--Russia (Federation)--History"]}),
        ("holding", {"ref": "id.loc.gov:5", "title": "For the life of the world", "by": "wikidata:Q1860711", "author": "n50074808",
                     "headings": ["Sacraments"]})]


def test_when_somebody_lived():
    def at(p, *years, precision=9):
        return {p: [{"rank": "normal", "mainsnak": {"datavalue": {"value": {"time": f"{y:+05d}-00-00T00:00:00Z", "precision": precision}}}} for y in years]}
    assert ws.lived({"claims": {**at("P569", 1921), **at("P570", 1983)}}) == [1921, 1983]
    assert ws.lived({"claims": {**at("P569", 1921)}}) == [1921, None] and ws.lived({}) == [None, None]
    assert ws.lived({"claims": at("P570", -43)}) == [None, -43]
    assert ws.lived({"claims": {"P570": [{"rank": "normal", "mainsnak": {"snaktype": "somevalue"}}]}}) == [None, None]


def test_what_to_search():
    for label, want in ((SCHMEMANN, "Shmeman, Aleksandr"), ("John Chrysostom, Saint, -407", "John Chrysostom, Saint"),
                        ("John, Climacus, Saint, active 6th century", "John, Climacus, Saint"), ("Gregory I, Pope, approximately 540-604", "Gregory I, Pope"),
                        ("Basil, Saint, Bishop of Caesarea, approximately 329-379", "Basil, Saint, Bishop of Caesarea"),
                        ("Apollinaris, Bishop of Laodicea, -approximately 390", "Apollinaris, Bishop of Laodicea"), ("Origen", "Origen")):
        assert ws.search_words(label) == want, ws.search_words(label)


def page(number, title, *categories):
    return {"pageid": number, "title": title, "url": f"https://orthodoxwiki.org/{title}", "revid": 9, "content": "x", "attribution": "A.",
            "categories": list(categories)}


def test_texts():
    got = ws.text_pages([page(3, "Didache", "Category:Texts"), page(4, "Basil", "Church Fathers"), page(5, "Devil", "Texts", "Theology")], {3: "Q50"})
    assert got == {f"https://orthodoxwiki.org/index.php?curid={n}": [("work", {
        "ref": f"orthodoxwiki:{n}", "title": title, "by": [], "same": same, "is": "work"})]
        for n, title, same in ((3, "Didache", ["wikidata:Q50"]), (5, "Devil", []))}


class Net:
    """Wikidata and the library. ``fail``: what can't be answered."""
    def __init__(self):
        self.items = {**copy.deepcopy(ITEMS), **{q: item(label) for q, label in LABELS.items()}, "Q607715": item("Jacob's Ladder"),
                      "Q50": item("Didache", ("P7819", "3"), types=("Q7725634",)), "Q317072": item("John", ("P244", "n1")),
                      "Q8018": item("Augustine", ("P244", "n2"))}
        self.silent = ()       # what a search leaves out
        self.fail, self.asked, self.answers = set(), [], {
            "n1": ("John, Climacus, active 6th century", {"count": 1, "hits": [
                hit(7, "John, Climacus, active 6th century. Ladder of divine ascent", ["John, Climacus, active 6th century"], "Asceticism.")]}),
            "n2": ("Augustine, 354-430", {"count": 2, "hits": [hit(n, f"Augustine, 354-430. T{n}", ["Augustine, 354-430"]) for n in (8, 9)]})}

    async def get_headers(self, url):
        name = url.rsplit("/", 1)[1]
        if name in self.fail:
            raise HttpError("down")
        return {"x-preflabel": self.answers[name][0]}

    async def get_json(self, url, params=None, **_):
        self.asked.append(params)
        assert "query.wikidata.org" not in url, "robots.txt forbids it"
        if "id.loc.gov" in url:
            assert not any(c.isdigit() for c in params["q"]), "with -397 it finds nothing: the minus means not"
            return copy.deepcopy(next(answer for label, answer in self.answers.values() if ws.search_words(label) == params["q"]))
        if "srsearch" in params:
            what = params["srsearch"]
            if "search" in self.fail:
                raise HttpError("down")
            return {"query": {"search": [{"title": q} for q, e in self.items.items() if not ("P50" in what and q in self.silent) and (
                "P7819" in e["claims"] if what.endswith("P7819") else any(
                    f"P50={s['mainsnak']['datavalue']['value']['id']}" in what.split(":")[1].split("|") for s in e["claims"].get("P50", ())))]}}
        ids = params["ids"].split("|")
        if self.fail & set(ids):
            raise HttpError("down")
        return {"entities": {q: self.items.get(q, {"missing": ""}) for q in ids}}


async def _run():
    with tempfile.TemporaryDirectory() as d:
        db = await create_storage(DatabaseConfig(backend="sqlite", path=os.path.join(d, "t.db")))
        try:
            await db.apply_schema()
            calendar = await db.upsert_source(name="orthocal_slavic", base_license="unknown", attribution_template=None, requires_per_item_check=False)
            for qid, name in (("Q317072", "John Climacus"), ("Q8018", "Augustine of Hippo")):
                saint = await db.upsert_saint_by_qid(qid, name)
                await SaintLedger(db, Corrections()).contribute(saint, calendar.source_id, 1, feast_day=Claim(["01-01"]))
            await db.driver.execute("""INSERT INTO pages (pageid, title, namespace, url, revid, content, categories, first_seen, last_seen)
                                       VALUES (3, 'Didache', 0, 'https://orthodoxwiki.org/Didache', 9, 'x', '["Texts"]', 'x', 'x')""")
            # What `people` read of the same item and page isn't ours to remove.
            wikidata = (await db.upsert_source(name="wikidata", base_license="CC0", attribution_template=None, requires_per_item_check=False)).source_id
            person = ("person", {"ref": "wikidata:Q8018", "same": [], "name": "Augustine"})
            await db.replace_source_records(wikidata, "https://www.wikidata.org/wiki/Q8018", [person], "Wikidata", "CC0-1.0")
            cfg = SimpleNamespace(books=BooksConfig(enabled=True), people=PeopleConfig(), corrections=Corrections(),
                                  saints=SimpleNamespace(curation_path=None))
            net = Net()

            async def stored(*kinds):
                return sorted((r["source"], r["locator"], r["kind"], str(r["value"])) for r in await db.source_records()
                              if not kinds or r["kind"] in kinds)
            await ws.run_books(cfg, db, net, net)
            first = await stored()
            refs = {r["value"]["ref"] for r in await db.source_records()}
            assert refs == {"wikidata:Q8018", "wikidata:Q50", "orthodoxwiki:3", "id.loc.gov:7", "id.loc.gov:8", "id.loc.gov:9",
                            *(f"wikidata:{q}" for q in ("Q2625363", "Q36", "Q37", "Q38", "Q39", "Q40", "Q43", "Q44"))}, refs
            assert {r["license"] for r in await db.source_records()} == {"CC0-1.0", "CC-BY-SA-2.5", "public domain"}
            await ws.run_books(cfg, db, net, net)
            assert await stored() == first, "a second run changes nothing"

            for net.fail in ({"search"}, {"Q2625363"}, {"Q7725634"}, {"n1", "n2"}, {"n1"}, {"Q317072"}):
                await ws.run_books(cfg, db, net, net)
                assert await stored() == first, f"{net.fail}: what couldn't be read stays"
            net.fail = set()
            # Suddenly nothing, where there was something.
            full, net.answers["n2"] = net.answers["n2"], ("Augustine, 354-430", {"count": 0, "hits": []})
            await ws.run_books(cfg, db, net, net)
            assert await stored() == first
            # More than one answer holds: what is missing isn't gone.
            net.answers["n2"] = ("Augustine, 354-430", {"count": 282, "hits": [hit(n, f"Augustine, 354-430. T{n}", ["Augustine, 354-430"]) for n in (9, 10)]})
            await ws.run_books(cfg, db, net, net)
            there = {r["value"]["ref"]: r["value"].get("incomplete") for r in await db.source_records() if r["kind"] == "holding"}
            assert there == {"id.loc.gov:7": None, "id.loc.gov:8": None, "id.loc.gov:9": True, "id.loc.gov:10": True}, there
            net.answers["n2"] = full
            await ws.run_books(cfg, db, net, net)
            assert await stored() == first
            # A search that answers, but with nothing: each item we have is asked itself.
            for net.silent in ({"Q36"}, set(net.items)):
                await ws.run_books(cfg, db, net, net)
                assert await stored() == first, "nothing found isn't nothing there"
            gone, net.items["Q38"]["claims"]["P50"] = net.items["Q38"]["claims"]["P50"], net.items["Q39"]["claims"]["P50"][:0]
            net.fail = {"Q38"}
            await ws.run_books(cfg, db, net, net)
            assert await stored() == first, "not answered"
            net.fail = set()
            await ws.run_books(cfg, db, net, net)
            assert len(await stored()) == len(first) - 1, "answered: nobody of ours wrote it"
            net.silent, net.items["Q38"]["claims"]["P50"] = (), gone
            await ws.run_books(cfg, db, net, net)
            assert await stored() == first
            del net.items["Q38"]["claims"]["P50"]
            await ws.run_books(cfg, db, net, net)
            assert len(await stored()) == len(first) - 1, "no longer Augustine's"

            # `people` leaves the books alone, and a source taken out of the config is out of the data set.
            await people_sources._store(db, "wikidata", wikidata, {}, None, {}, "Wikidata")
            assert not await stored("person") and len(await stored("work")) == 9

            async def used():
                return {(r["source"], r["kind"]) for r in await source_records(cfg, db) if r["kind"] != "reading"}
            assert await used() == {("wikidata", "work"), ("orthodoxwiki", "work"), ("loc.gov", "holding")}
            cfg.people.sources, cfg.books.sources = [], ["wikidata", "orthodoxwiki"]
            assert await used() == {("wikidata", "work"), ("orthodoxwiki", "work")}
            cfg.books.sources = []
            assert not await used()
            cfg.books.sources = list(BOOK_SOURCES)

            # Open Library's files: not there, there, one cut off, gone again.
            cfg.books.openlibrary_folder = files = os.path.join(d, "ol")
            cfg.books.only = ["openlibrary"]
            net.items["Q317072"]["claims"]["P648"] = item("x", ("P648", "OL1A"))["claims"]["P648"]
            before = await stored()
            await ws.run_books(cfg, db, net, net)
            assert await stored() == before
            os.mkdir(files)
            write(files, "authors", [author("OL1A"), author("OL2A", remote_ids={"wikidata": "Q8018"})])
            write(files, "works", [book("OL5W", "Ladder", "OL1A", subjects=["Prayer"]), book("OL6W", "Confessions", "OL2A"), book("OL7W", "Else", "OL9A")])
            await ws.run_books(cfg, db, net, net)
            after = await stored()
            assert {r["value"]["ref"] for r in await db.source_records() if r["source"] == "openlibrary.org"} == {"openlibrary.org:OL5W", "openlibrary.org:OL6W"}
            assert {r["license"] for r in await db.source_records() if r["source"] == "openlibrary.org"} == {"unknown"}
            await ws.run_books(cfg, db, net, net)
            assert await stored() == after and ("openlibrary.org", "holding") in await used()
            for net.fail in ({"Q8018"}, {"Q317072"}):
                await ws.run_books(cfg, db, net, net)
                assert await stored() == after, "who wasn't answered for keeps their books"
            net.fail = set()
            write(files, "works", [book("OL5W", "Ladder", "OL1A")], "2027-01-31", cut=20)
            await ws.run_books(cfg, db, net, net)
            assert await stored() == after, "a file that ends early takes nothing away"
            write(files, "works", [book("OL77W", "Else", "OL9A")], "2027-02-28")
            await ws.run_books(cfg, db, net, net)
            assert await stored() == after, "nor does one with next to nothing in it"
            cfg.books.only, cfg.books.openlibrary_folder = [], os.path.join(d, "none")

            # Stopped halfway, it goes on with who wasn't read yet.
            await db.driver.execute("DELETE FROM source_record WHERE locator LIKE '%/n2'")
            net.asked.clear()
            await ws.run_books(cfg, db, net, net)
            assert [p["q"] for p in net.asked if "q" in p] == ["Augustine", "John, Climacus"]
            cfg.books.only = ["orthodoxwiki"]
            net.asked.clear()
            await ws.run_books(cfg, db, net, net)
            assert not [p for p in net.asked if "q" in p or "P50" in p.get("srsearch", "")]
            cfg.books.enabled = False
            net.asked.clear()
            await ws.run_books(cfg, db, net, net)
            assert not net.asked
        finally:
            await db.close()


def test_run():
    logging.disable(logging.CRITICAL)
    asyncio.run(_run())


def test_they_become_works():
    rows = [{"source": "x", "locator": where, "kind": kind, "value": v, "license": "x", "attribution": "x", "observed_at": "2027-01-01"}
            for where, said in made()[1].items() for kind, v in said]
    got = works.gather(rows, {"wikidata:Q8018": "s000001", "wikidata:Q243187": "s000002"}, [], {})
    assert {r["title"] for r in got.plain if r["record"] == "work"} == {"De Trinitate", "Commentary on John", "A thing", "Sermo", "Gedanken", "Photius’ Library, book 1"}


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("work_sources self-check OK")
