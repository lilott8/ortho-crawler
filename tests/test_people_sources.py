"""Self-check for what the people crawlers make of their sources. Offline.
Run: ./.venv/bin/python -m tests.test_people_sources"""

from __future__ import annotations

import asyncio
import os
import tempfile
from types import SimpleNamespace

from ortho.people import people_sources as ps
from ortho.config import PEOPLE_SOURCES, BooksConfig, Corrections, DatabaseConfig, PeopleConfig
from ortho.dataset.dataset_inputs import source_records
from ortho.net.http_client import HttpError
from ortho.saints.saint_ledger import Claim, SaintLedger
from ortho.db.storage import create_storage
from tests.test_dataset import refuse


def father(id_, name, role=(), qid=None, **more):
    return {"id": id_, "name": name, "alt_names": [], "role": list(role), "wikidata_id": qid, "born": None, "died": None,
            "see": None, "short_bio": "Not ours to keep.", **more}


def tie(a, kind, b, strength="documented", cites=("Jerome 1",)):
    return {"from": a, "to": b, "type": kind, "strength": strength, "notes": "Not ours to keep.",
            "citations": [{"source": c, "kind": "primary"} for c in cites]}


FATHERS = [father("basil-of-caesarea", "Basil of Caesarea", ("bishop", "theologian", "monk"), "Q44258",
                  see="Caesarea Mazaca", died=379, alt_names=["Basil the Great"]),
           father("libanius", "Libanius", ("layman",), "Q313071"),
           father("isaac-of-nineveh", "Isaac of Nineveh", ("bishop",), "Q317834"),
           father("jesus-of-nazareth", "Jesus of Nazareth", ("messiah",), "Q302"),
           father("constantine", "Constantine", ("emperor", "presbyter", "deacon", "apostle", "apologist", "martyr")),
           father("peter", "Peter")]


def item(name, *statements, types=("Q5",), aliases=()):
    """A Wikidata item. A statement: (property, value, {qualifiers}, rank)."""
    claims = {"P31": [{"rank": "normal", "mainsnak": {"datavalue": {"value": {"id": t}}}} for t in types]}
    for prop, value, *rest in statements:
        value = {"id": value} if isinstance(value, str) and value.startswith("Q") else value
        claims.setdefault(prop, []).append({
            "mainsnak": {"datavalue": {"value": value}} if value else {"snaktype": "somevalue"},
            "qualifiers": {p: [{"datavalue": {"value": v}}] for p, v in (rest[0] if rest else {}).items()},
            "rank": rest[1] if len(rest) > 1 else "normal"})
    return {"claims": claims, "labels": {"en": {"value": name}} if name else {},
            "aliases": {"en": [{"value": a} for a in aliases]}}


def year(n):
    return {"time": f"+{n:04d}-00-00T00:00:00Z", "precision": 9}


ITEMS = {"Q44258": item("Basil of Caesarea"), "Q313071": item("Libanius"), "Q317834": item("Kokubunji", types=("Q1",))}


def records(by_page, kind):
    return [v for page in by_page.values() for k, v in page if k == kind]


def ties(by_page):
    return [(v["from"].split(":")[1], v["kind"], v["to"].split(":")[1]) for v in records(by_page, "link")]


def test_patristic_people():
    got = ps.patristic_records(FATHERS, [], ITEMS)
    by = {v["ref"]: v for v in records(got, "person")}
    assert set(got) == {f"https://patristic.io/fathers/{f['id']}" for f in FATHERS if "jesus" not in f["id"]}
    basil = by["patristic.io:basil-of-caesarea"]
    assert basil["same"] == ["wikidata:Q44258"] and basil["names"] == ["Basil the Great"]
    assert basil["roles"] == [{"role": "bishop", "office": "Bishop of Caesarea Mazaca"}, {"role": "writer"}, {"role": "monastic"}]
    assert [r["role"] for r in by["patristic.io:constantine"]["roles"]] == ["ruler", "priest", "deacon", "apostle", "writer"]
    assert by["patristic.io:isaac-of-nineveh"]["same"] == [], "its id is a town in Japan"
    assert "Not ours" not in str(got)
    same_id_other_man = {**ITEMS, "Q313071": item("Somebody Else")}
    assert records(ps.patristic_records(FATHERS, [], same_id_other_man), "person")[1]["same"] == []
    assert records(ps.patristic_records(FATHERS, [], {**ITEMS, "Q313071": item(None, aliases=["Libanius of Antioch"])}),
                   "person")[1]["same"] == ["wikidata:Q313071"]


def test_patristic_ties():
    def of(*args, **kw):
        return ties(ps.patristic_records(FATHERS, [tie(*args, **kw)], ITEMS))
    a, b = "basil-of-caesarea", "libanius"
    for theirs, ours in (("taught_by", (b, "taught", a)), ("taught", (a, "taught", b)), ("cited", (b, "quoted_by", a)),
                         ("opposed", (b, "opposed_by", a)), ("succeeded_in_see", (b, "succeeded_by", a)),
                         ("baptized_by", (b, "baptized", a)), ("corresponded", (a, "wrote_to", b)),
                         ("met", (a, "met", b)), ("knew_of", (a, "knew_of", b))):
        assert of(a, theirs, b) == [ours], theirs
    assert of("peter", "taught_by", "jesus-of-nazareth") == []
    refuse(lambda: of(a, "admired", b), "a kind we don't know: they changed something")
    refuse(lambda: of(a, "met", b, strength="certain"), "a grade we don't know")
    link, = records(ps.patristic_records(FATHERS, [tie(a, "met", b, "tradition", ("Socrates 4.26", "Sozomen 6"))], ITEMS), "link")
    assert link["grade"] == "tradition" and link["cites"] == ["Socrates 4.26", "Sozomen 6"]


def wd(entities, ours=("Q1", "Q2"), confirmed=("Q1", "Q2")):
    return ps.wikidata_records(entities, set(ours), set(confirmed))


def test_wikidata_ties():
    for prop, want in (("P1066", ("Q2", "taught", "Q1")), ("P802", ("Q1", "taught", "Q2")), ("P737", ("Q2", "influenced", "Q1")),
                       ("P1598", ("Q2", "ordained", "Q1")), ("P22", ("Q2", "parent", "Q1")), ("P25", ("Q2", "parent", "Q1")),
                       ("P40", ("Q1", "parent", "Q2")), ("P26", ("Q1", "spouse", "Q2")), ("P3373", ("Q1", "sibling", "Q2")),
                       ("P1365", ("Q2", "succeeded_by", "Q1")), ("P1366", ("Q1", "succeeded_by", "Q2"))):
        got, _ = wd({"Q1": item("A", (prop, "Q2")), "Q2": item("B")})
        assert ties(got) == [want], prop
        assert list(got) == ["https://www.wikidata.org/wiki/Q1", "https://www.wikidata.org/wiki/Q2"]
    got, _ = wd({"Q1": item("A", ("P1066", "Q2", {}, "deprecated"), ("P802", None)), "Q2": item("B")})
    assert ties(got) == [], "withdrawn, and an unknown pupil"
    assert list(wd({"Q1": item("A")})[0]) == ["https://www.wikidata.org/wiki/Q1"], "no answer for Q2: nothing said of it"


def test_wikidata_people():
    got, left = wd({
        "Q1": item("A", ("P21", "Q6581097"), ("P39", "Q10", {"P580": year(370), "P582": year(379)}), ("P39", "Q11"), ("P39", "Q12"),
                   ("P39", "Q13"), ("P39", "Q14"), ("P39", "Q16"), ("P7819", "77")),
        "Q2": item("B", ("P21", "Q6581072"), ("P39", "Q15")),
        "Q10": item("archbishop of Constantinople"), "Q11": item("Catholic bishop"), "Q12": item("abbess"),
        "Q13": item("Byzantine emperor"), "Q14": item("member of parliament"), "Q15": item("Princess"), "Q16": item("apostle")})
    a, b = records(got, "person")
    assert (a["ref"], a["same"], a["gender"], b["gender"]) == ("wikidata:Q1", ["orthodoxwiki:77"], "male", "female")
    assert a["roles"] == [{"role": "bishop", "office": "Archbishop of Constantinople", "since": "0370", "until": "0379"},
                          {"role": "bishop"}, {"role": "abbess"}, {"role": "ruler", "office": "Byzantine emperor"}, {"role": "apostle"}]
    assert left == {"member of parliament": 1, "Princess": 1}


def test_who_wikidata_brings_in():
    teacher, consecrator, son = item("T", ("P21", "Q6581097"), ("P1066", "Q99")), item("C"), item("S")
    me = item("A", ("P1066", "Q50"), ("P1598", "Q51"), ("P40", "Q52"), ("P737", "Q53"), ("P1066", "Q54"), ("P1066", "Q55"))
    all_ = {"Q1": me, "Q2": item("B"), "Q50": teacher, "Q51": consecrator, "Q52": son, "Q53": item("I"),
            "Q54": item("A school", types=("Q3914",)), "Q55": item(None)}
    got, _ = wd(all_)
    assert {v["ref"] for v in records(got, "person")} == {"wikidata:Q1", "wikidata:Q2", "wikidata:Q50", "wikidata:Q51"}
    assert ties(got) == [("Q50", "taught", "Q1"), ("Q51", "ordained", "Q1")], "not the son, and not the teacher's teacher"
    assert next(v for v in records(got, "person") if v["ref"] == "wikidata:Q50")["gender"] == "male"
    got, _ = wd(all_, confirmed=["Q2"])
    assert not ties(got), "tied to somebody who is no confirmed saint"
    # Somebody else's page can say it too: whom our confirmed saints taught and ordained.
    pupil, other = item("P", ("P1066", "Q1"), ("P1598", "Q2"), ("P22", "Q1")), item("O", ("P1598", "Q2"), ("P737", "Q1"))
    got, _ = wd({"Q1": item("A"), "Q2": item("B"), "Q60": pupil, "Q61": other}, confirmed=["Q1"])
    assert ties(got) == [("Q1", "taught", "Q60")] and "https://www.wikidata.org/wiki/Q61" not in got
    got, _ = wd({"Q1": item("A", ("P802", "Q2"), ("P802", "Q302")), "Q2": item("B"), "Q302": item("Jesus", ("P802", "Q1")),
                  "Q51666": item("historical Jesus", ("P802", "Q1"))})
    assert ties(got) == [("Q1", "taught", "Q2")], "Jesus isn't one of the people"
    assert ps.wanted_items({"Q1": me}, {"Q1"}, {"Q1"}) == {"Q50", "Q51", "Q54", "Q55"}


def page(number, title, *categories, content="He wrote."):
    return {"pageid": number, "title": title, "content": content, "categories": [f"Category:{c}" for c in categories],
            "url": "https://orthodoxwiki.org/" + title.replace(" ", "_"), "revid": 9, "attribution": "Credit"}


def test_orthodoxwiki():
    def box(before="", after="", title="[[Church of Antioch|Bishop of Antioch]]"):
        return f"{{{{start box}}}}{{{{succession|\nbefore={before}|\ntitle={title}|\nyears=68&ndash;107|\nafter={after}}}}}"
    pages = [page(1, "Thomas Hopko", "Modern Writers"), page(2, "Basil", "Church Fathers", "Hymnographers", "Saints"),
             page(3, "Church Fathers", "Church Fathers"), page(4, "Ecumenical Councils", "Church Fathers"),
             page(5, "List of American writers", "Modern Writers"), page(10, "Hymn", "Hymnographers"), page(6, "New Saint", "Saints"),
             page(7, "Ignatius", "Saints", content=box("[[Photius|Photios]]", "[[Photius]]")),
             page(8, "Photius", "Saints", content=box("?", "unknown")), page(9, "Hero", "Saints", content=box("Ignatius", "[[Nobody]]"))]
    got = ps.orthodoxwiki_records(pages, {1: {"Q7"}, 2: {"Q8", "Q9"}}, {"New Saint"})
    by = {v["name"]: v for v in records(got, "person")}
    assert set(by) == {"Thomas Hopko", "Basil", "New Saint"}
    assert by["Thomas Hopko"] == {"ref": "orthodoxwiki:1", "same": ["wikidata:Q7"], "name": "Thomas Hopko", "names": [],
                                  "roles": [{"role": "writer"}], "saint": False, "about": "He wrote.", "days": []}
    assert by["Basil"]["roles"] == [{"role": "writer"}, {"role": "hymnographer"}]
    assert by["Basil"]["same"] == [], "two ids: neither can be trusted"
    assert by["New Saint"]["saint"] and by["New Saint"]["roles"] == []
    assert sorted(ties(got)) == [("7", "succeeded_by", "8"), ("8", "succeeded_by", "7")]
    assert records(got, "link")[0]["cites"] == ["(Bishop of Antioch, 68–107)"]
    assert "https://orthodoxwiki.org/Thomas_Hopko?oldid=9" in got


class Net:
    """The three sites. ``down``: hosts that fail."""
    def __init__(self):
        self.down, self.fathers, self.fail = set(), FATHERS, set()
        self.pupils = ["Q555"]                  # whom the search finds
        self.ties = [tie("basil-of-caesarea", "taught_by", "libanius")]
        self.items = {**ITEMS, "Q7": item("Somebody", ("P7819", "1")), "Q1000": item("Teacher"), "Q555": item("A Pupil", ("P1066", "Q44258")),
                      "Q44258": {**ITEMS["Q44258"], "claims": {**ITEMS["Q44258"]["claims"], **item("x", ("P1066", "Q1000"))["claims"]}}}

    async def get_json(self, url, params=None, **_):
        host = url.split("/")[2]
        if host in self.down:
            raise HttpError("down")
        if host == "patristic.io":
            return self.fathers if "people" in url else self.ties
        assert "sparql" not in url, "robots.txt forbids it"
        if "srsearch" in params:
            return {"query": {"search": [{"title": q} for q in (["Q7"] if "P7819" in params["srsearch"] else self.pupils)]}}
        if params["props"] == "claims|labels" and self.fail & set(params["ids"].split("|")):
            raise HttpError("down")
        return {"entities": {q: self.items.get(q, {"missing": ""}) for q in params["ids"].split("|")}}


async def _run():
    with tempfile.TemporaryDirectory() as d:
        db = await create_storage(DatabaseConfig(backend="sqlite", path=os.path.join(d, "t.db")))
        try:
            await db.apply_schema()
            basil = await db.upsert_saint_by_qid("Q44258", "Basil of Caesarea")
            calendar = await db.upsert_source(name="orthocal_slavic", base_license="unknown", attribution_template=None,
                                              requires_per_item_check=False)
            await SaintLedger(db, Corrections()).contribute(basil, calendar.source_id, 1, feast_day=Claim(["01-01"]))
            cfg = SimpleNamespace(people=PeopleConfig(enabled=True), books=BooksConfig(), corrections=Corrections(),
                                  saints=SimpleNamespace(curation_path=None))
            http = Net()

            async def stored(source):
                return sorted((r["locator"], r["kind"], str(r["value"])) for r in await db.source_records() if r["source"] == source)
            await ps.run_people(cfg, db, http)
            first = await stored("patristic.io")
            assert len(first) == 6 and {r["license"] for r in await db.source_records() if r["source"] == "patristic.io"} == {"unknown"}
            wikidata = await stored("wikidata")
            assert [x for x in wikidata if "wikidata:Q313071" in x[2]], "a newcomer of patristic.io is asked about too"
            assert [x for x in wikidata if x[0].endswith("/Q1000") and x[1] == "person"]
            # The batch that names the teacher fails: neither the tie nor the teacher is lost.
            http.fail = {"Q44258"}
            await ps.run_people(cfg, db, http)
            now = await stored("wikidata"); assert now == wikidata, set(wikidata) ^ set(now)
            http.fail = set()
            # The search leaves somebody out: only their own page can say that they have no tie any more.
            pupil = http.items["Q555"]
            assert [x[1] for x in wikidata if x[0].endswith("/Q555")] == ["link", "person"]
            http.pupils = []
            await ps.run_people(cfg, db, http)
            assert await stored("wikidata") == wikidata
            http.fail = {"Q555"}
            await ps.run_people(cfg, db, http)
            assert await stored("wikidata") == wikidata
            http.fail, http.items["Q555"] = set(), item("A Pupil")
            await ps.run_people(cfg, db, http)
            assert await stored("wikidata") == [x for x in wikidata if not x[0].endswith("/Q555")]
            http.items["Q555"], http.pupils = pupil, ["Q555"]
            await ps.run_people(cfg, db, http)
            assert await stored("wikidata") == wikidata
            ties_, http.ties = http.ties, []
            await ps.run_people(cfg, db, http)
            assert await stored("patristic.io") == first, "an empty list of ties is a broken one"
            http.ties = ties_

            for http.down, http.fathers in (({"patristic.io"}, FATHERS), (set(), FATHERS[:2]), (set(), {"error": "x"}),
                                            (set(), [{"id": "x"}] * 9), ({"www.wikidata.org"}, FATHERS)):
                await ps.run_people(cfg, db, http)
                assert await stored("patristic.io") == first, "a broken file changes nothing"
                now = await stored("wikidata"); assert now == wikidata, set(wikidata) ^ set(now)

            http.down, http.fathers = set(), FATHERS[:5]
            await ps.run_people(cfg, db, http)
            assert len(await stored("patristic.io")) == 5, "Peter is gone from their list"
            # A source taken out of the config is out of the data set, and comes back with it.
            cfg.people.sources = ["orthodoxwiki"]
            assert {r["source"] for r in await source_records(cfg, db) if r["kind"] != "reading"} <= {"orthodoxwiki"}
            cfg.people.sources = list(PEOPLE_SOURCES)
            assert {r["source"] for r in await source_records(cfg, db)} >= {"patristic.io", "wikidata"}
            cfg.people.enabled = False
            http.fathers = FATHERS
            await ps.run_people(cfg, db, http)
            assert len(await stored("patristic.io")) == 5
        finally:
            await db.close()


def test_run():
    asyncio.run(_run())


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("people_sources self-check OK")
