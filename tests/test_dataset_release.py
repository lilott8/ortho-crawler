"""Self-check for releasing the data set. Offline. Run: ./.venv/bin/python -m tests.test_dataset_release"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sqlite3
import tempfile

from ortho.review import curation
from ortho.dataset import saint_ids
from ortho.dataset.dataset_build import Built, _entry_id
from ortho.books import works as library
from ortho.dataset.dataset_release import _public, run_dataset
from tests.test_dataset_build import example


class Db:
    """What the database would answer."""
    def __init__(self, saints, claims, bios):
        self.saints, self.claims, self.bios, self.icons = saints, claims, bios, []
        self.records = []

    async def source_records(self):
        return self.records

    async def audit_icons(self):
        return self.icons

    async def all_saint_names(self, include_merged):
        return self.saints

    async def dataset_claims(self):
        return self.claims

    async def export_saints(self):
        return self.bios


class Place:
    """A folder with decisions, ids and releases."""
    def __init__(self, folder, settled=True):
        self.out = os.path.join(folder, "dataset")
        self.decisions, self.ids = (os.path.join(folder, n) for n in ("d.jsonl", "ids.jsonl"))
        self.review = os.path.join(folder, "review.txt")
        saints, claims, bios, decisions = example()
        self.db = Db(saints, claims, bios)
        curation.append(self.decisions, decisions)
        if settled:
            self.settle("orthocal.info", may_release="unknown", show=True, on="2027-01-05")

    def settle(self, source, **decision):
        curation.append(self.decisions, {f"source:{source}": decision})

    def release(self, version="0.1.0", **kw):
        asyncio.run(run_dataset(self.db, self.out, self.decisions, self.ids, version, **kw))
        return self.files()

    def files(self):
        out = {}
        for folder, _, names in os.walk(self.out):
            for name in names:
                path = os.path.join(folder, name)
                with open(path, "rb") as fh:
                    out[os.path.relpath(path, self.out)] = fh.read()
        return out


def refuse(do):
    try:
        do()
    except ValueError as exc:
        return str(exc)
    raise AssertionError("must be refused")


def test_what_is_released():
    with tempfile.TemporaryDirectory() as d:
        place = Place(d)
        pionius = "s000005"
        curation.append(place.decisions, {
            "sainthood:s000003": {"sainthood": "not_a_saint", "note": "Archangels aside."},
            "fact:name:s000001:Nikolaos": {"status": "rejected", "note": "Greek."}})
        files = place.release()
        everything = b"\n".join(files.values())
        for hidden in (b"Undecided", b"s000004", b"s000003", b"Nikolaos", b"Archangels aside"):
            assert hidden not in everything, hidden
        assert [n for n, b in files.items() if b"He was bishop." in b] == ["texts.jsonl"]
        text, = map(json.loads, files["texts.jsonl"].splitlines())
        assert text["license"] == "CC-BY-SA-4.0" and text["attribution"] and text["evidence"]

        flat = [json.loads(x) for x in files["saints.jsonl"].splitlines()]
        assert [s["name"] for s in flat] == ["Nicholas of Myra", "Boris and Gleb", "Pionius"]
        assert flat[-1]["id"] == pionius and flat[-1]["feasts"][0]["day"] == "03-11"
        assert {"scheme": "app", "value": "saint:Q1"} in flat[0]["external_ids"]
        titles = [json.loads(x)["title"] for x in files["records/commemoration.jsonl"].splitlines()]
        assert "Nativity of Christ" in titles, "a day without a saint is still a day"

        with open(place.review, encoding="utf-8") as fh:
            review = fh.read()
        assert "s000004 Undecided (Q8)" in review and "Nativity of Christ" in review
        assert [x["id"] for x in saint_ids.load(place.ids)] == [f"s{n:06d}" for n in range(1, 6)]


def test_places_of_released_saints_only():
    seen = [{"source": "wikidata", "locator": "x", "retrieved": "2026-12-30", "license": "CC0-1.0"}]

    def event(saint, place, status="imported"):
        return {"record": "life_event", "person": saint, "kind": "birth", "place": place, "status": status,
                "evidence": seen}
    records = [{"record": "source", "id": "wikidata", "may_release": "yes"},
               {"record": "veneration", "person": "s000001", "church": "oca", "veneration": "venerated",
                "status": "imported", "evidence": seen},
               {"record": "person", "id": "s000001", "name": "A", "sainthood": "confirmed"},
               {"record": "person", "id": "s000002", "name": "B", "sainthood": "candidate"},
               *({"record": "place", "id": p, "name": p} for p in ("Q1", "Q2", "Q3")),
               event("s000001", "Q1"), event("s000002", "Q2"), event("s000001", "Q3", "rejected")]
    public = _public(Built(records, [], {}))
    assert [r["id"] for r in public if r["record"] == "place"] == ["Q1"], public


def test_works_of_released_people_only():
    def fact(record, source="wikidata", status="imported", **fields):
        return {"record": record, **fields, "status": status, "evidence": [
            {"source": source, "locator": source, "retrieved": "2026-12-30", "license": "CC0-1.0"}]}

    def work(n, *authors, topic="imported"):
        id_ = f"w00000{n}"
        return [{"record": "work", "id": id_, "title": id_},
                {"record": "work_external_id", "work": id_, "scheme": "wikidata", "value": f"Q{n}"},
                fact("work_topic", work=id_, topic="t000001", status=topic), fact("work_date", work=id_, date="0330"),
                *(fact("authorship", work=id_, person=p, role="author", status=s) for p, s in authors)]

    def released(held=()):
        sources = [{"record": "source", "id": s, "may_release": "unknown" if s in held else "yes", "show": False,
                    "license": "x"} for s in ("wikidata", "calendar", "orthodoxwiki")]
        public = _public(Built([*sources, *records, {"record": "topic", "id": "t000001", "name": "T", "meaning": "M."}], [], {}))
        ids = {r["id"] for r in public if r["record"] == "work"}
        assert {r["work"] for r in public if "work" in r} <= ids, "nothing points nowhere"
        return ids, public
    records = [fact("veneration", "calendar", person="s000001", church="oca", veneration="venerated"),
               {"record": "person", "id": "s000001", "name": "Basil", "sainthood": "confirmed"},
               {"record": "person", "id": "s000002", "name": "Catherine", "sainthood": "candidate"},
               *work(1, ("s000001", "imported"), topic="suggested"), *work(2, ("s000002", "imported")), *work(3),
               *work(4, ("s000001", "rejected")), *work(5, ("s000001", "imported"), ("s000002", "imported")),
               {"record": "work", "id": "w000006", "title": "Joined", "merged_into": "w000001"},
               {"record": "work", "id": "w000007", "title": "A page"},
               {"record": "work_external_id", "work": "w000007", "scheme": "orthodoxwiki", "value": "7"}]
    ids, public = released()
    assert ids == {"w000001", "w000003", "w000005", "w000006", "w000007"}, "the id of a joined work points on"
    assert {r["work"] for r in public if r["record"] == "work_topic"} == {"w000003", "w000005"}, "a suggestion isn't released"
    assert {r["person"] for r in public if r["record"] == "authorship"} == {"s000001"}
    assert {(r["person"], r["reason"]) for r in public if r["record"] == "included_for"} == {
        ("s000001", "venerated"), ("s000001", "wrote")}, "a book alone brings nobody in"
    ids, public = released(["calendar"])
    assert ids == {"w000003", "w000007"} and not [r for r in public if r["record"] == "person"]
    assert "w000007" not in released(["orthodoxwiki"])[0], "only a held source knew of it"


def test_a_work_is_not_named_in_held_words():
    def build(held, *more, **decisions):
        sources = [{"record": "source", "id": s, "may_release": "unknown" if s in held else "yes", "show": False, "license": "x"} for s in ("wikidata", "orthodoxwiki")]

        def seen(source):
            return {"source": source, "locator": source, "retrieved": "2026-12-30", "license": "x"}

        def fact(record, source, **fields):
            return {"record": record, "work": "w000001", **fields, "status": "imported", "evidence": [seen(source)]}
        titles = [("Their words", seen("orthodoxwiki")), ("Not this", seen("wikidata")), ("Other words", seen("wikidata"))]
        works = library.Works([], [], [], {}, {}, {"w000001": titles[:len(titles) if not more else 1]}, [], (), {})
        records = [*sources, {"record": "work", "id": "w000001", "title": "Their words"}, {"record": "work", "id": "w000002", "title": "Their words", "merged_into": "w000001"},
                   fact("work_date", "wikidata", date="0330"), {**fact("work_name", "wikidata", text="Not this"), "status": "rejected"},
                   fact("work_name", "wikidata", text="Other words")]
        return [r["title"] for r in _public(Built(records, [], {}, works=works)) if r["record"] == "work"]
    assert build([]) == ["Their words"] * 2
    assert build(["orthodoxwiki"]) == ["Other words"] * 2, "another title, and not one somebody refused"
    assert build(["orthodoxwiki"], "no other title") == [], "no title left, no work"


def test_a_flagged_source_stops_the_release():
    with tempfile.TemporaryDirectory() as d:
        place = Place(d, settled=False)
        said = refuse(place.release)
        assert "orthocal.info" in said and "wikidata" not in said
        assert not os.path.exists(place.out) and not os.path.exists(place.ids), "nothing was written"
        place.settle("orthocal.info", may_release="unknown", show=True, on="2027-01-05")
        files = place.release()
        sources = {s["id"]: s for s in map(json.loads, files["records/source.jsonl"].splitlines())}
        assert sources["orthocal.info"]["may_release"] == "unknown", "shown, and labeled"
        assert "patristic.io" not in sources, "only those cited"
        assert "orthocal.info (license unknown" in files["datapackage.json"].decode()


def test_held_and_refused_sources_stay_out():
    for answer in ({"may_release": "unknown", "show": False}, {"may_release": "no", "terms": "Refused."}):
        with tempfile.TemporaryDirectory() as d:
            place = Place(d)
            place.release()
            place.settle("orthocal.info", on="2027-01-05", **answer)
            assert "Pionius" in refuse(place.release), "saints nobody else keeps would be lost"
            files = place.release(allow_losses=True)
            for name in ("source", "evidence"):
                assert b"orthocal.info" not in files[f"records/{name}.jsonl"], name
            del files["CHANGES.md"]                 # names those who left
            for word in (b"Wonderworker", b"Nativity of Christ", b"Pionius"):
                assert word not in b"\n".join(files.values()), word
            flat, = map(json.loads, files["saints.jsonl"].splitlines())
            assert flat["id"] == "s000001" and [f["day"] for f in flat["feasts"]] == ["05-09"]


def test_a_withheld_name_is_replaced():
    with tempfile.TemporaryDirectory() as d:
        place = Place(d)
        place.db.saints.append({"id": 20, "canonical_name": "Pionius of Smyrna", "qid": None, "merged_into": 3})
        place.db.claims.append({"saint_id": 3, "claimed_as": "Pionius of Smyrna", "field": "feast_day", "value": "03-11",
                                "source": "oca", "observed_at": "2026-12-20 10:00:00"})
        # Ids joined earlier, which orthocal named too: one to him, one to somebody with a name of his own.
        saint_ids.append(place.ids, [{"id": "s000001", "keys": ["Holy Martyr Pionius (250)"]},
                                     {"id": "s000002", "keys": ["Holy Martyr Pionius (250)"], "merged_into": "s000001"},
                                     {"id": "s000003", "keys": ["Q1"]},
                                     {"id": "s000004", "keys": ["St Nicholas the Wonderworker, Abp. of Myra in Lycia"],
                                      "merged_into": "s000003"}])
        place.settle("oca.org", may_release="unknown", show=True, on="2027-01-05")

        def names(files):
            return {p["id"]: p["name"] for p in map(json.loads, files["records/person.jsonl"].splitlines())
                    if p["id"] <= "s000004"}
        assert names(place.release()) == {
            "s000001": "Pionius", "s000002": "Pionius", "s000003": "Nicholas of Myra",
            "s000004": "Nicholas the Wonderworker, Abp. of Myra in Lycia"}
        place.settle("orthocal.info", may_release="unknown", show=False, on="2027-01-05")
        files = place.release(allow_losses=True)
        assert names(files) == {
            "s000001": "Pionius of Smyrna", "s000002": "Pionius of Smyrna",
            "s000003": "Nicholas of Myra", "s000004": "Nicholas of Myra"}
        del files["CHANGES.md"]
        everything = b"\n".join(files.values())
        assert b"Holy Martyr" not in everything and b"Wonderworker" not in everything


HOLD = {"may_release": "unknown", "show": False, "on": "2027-01-05"}


def test_who_a_held_source_takes_away_is_named():
    with tempfile.TemporaryDirectory() as d:
        place = Place(d)
        place.release()
        curation.append(place.decisions, {"entry:Holy Martyr Pionius (250)": {"saints": ["s000005"]}})
        place.release()
        place.settle("orthocal.info", **HOLD)
        assert "Pionius (s000005)" in refuse(place.release), "linking his entry doesn't explain it"


def test_held_words_never_name_anybody():
    seen = [{"source": "decisions", "locator": "x", "retrieved": "2026-12-30"}]
    with tempfile.TemporaryDirectory() as d:
        place = Place(d)
        place.release()
        curation.append(place.decisions, {"fact:veneration:s000005:serbia": {"record": {
            "record": "veneration", "person": "s000005", "church": "serbia", "veneration": "venerated", "evidence": seen}}})
        place.settle("orthocal.info", **HOLD)

        def called(files):
            return [p["name"] for p in map(json.loads, files["records/person.jsonl"].splitlines()) if p["id"] == "s000005"]
        assert "Pionius (s000005)" in refuse(place.release), "kept by a church, but nobody else names him"
        curation.append(place.decisions, {"fact:name:s000005:Pionius of Smyrna": {"record": {
            "record": "name", "person": "s000005", "text": "Pionius of Smyrna", "kind": "variant", "evidence": seen}}})
        assert called(place.release(allow_losses=True)) == ["Pionius of Smyrna"]
        curation.append(place.decisions, {"name:s000005": {"name": "Pionius"}})
        assert called(place.release(allow_losses=True)) == ["Pionius"], "a person's own words"

    with tempfile.TemporaryDirectory() as d:
        place = Place(d)
        place.release()
        with open(os.path.join(place.out, "records", "observance.jsonl")) as fh:
            day = next(r["fact"] for r in map(json.loads, fh) if r["day"] == "03-11")
        curation.append(place.decisions, {f"fact:{day}": {"status": "rejected", "note": "x"}})
        place.settle("orthocal.info", **HOLD)
        files = place.release(allow_losses=True)
        del files["CHANGES.md"]
        assert b"Pionius" not in b"\n".join(files.values()), "nor as the title of an entry without a day"


def test_who_else_is_released():
    """People who aren't confirmed saints, for what else brings them in."""
    page = {"locator": "https://x", "retrieved": "2026-12-30"}

    def lines(files, name):
        return [json.loads(x) for x in files[f"records/{name}.jsonl"].splitlines()]
    tie = {"record": "link", "person": "s000004", "kind": "taught", "other_person": "s000001",
           "evidence": [{"source": "patristic.io", **page}]}
    key = "fact:link:s000004:taught:s000001"
    with tempfile.TemporaryDirectory() as d:
        place = Place(d)
        before = place.release()
        place.settle("patristic.io", may_release="unknown", show=True, on="2027-01-05")
        curation.append(place.decisions, {key: {"record": tie}})
        files = place.release("0.2.0")
        who = {p["id"]: p for p in lines(files, "person")}
        assert who["s000004"]["sainthood"] == "candidate"
        assert ("s000004", "linked") in {(r["person"], r["reason"]) for r in lines(files, "included_for")}
        assert {r["person"] for r in lines(files, "included_for")} == set(who), "nobody without a reason"
        assert "s000004" not in {json.loads(x)["id"] for x in files["saints.jsonl"].splitlines()}
        assert json.loads(files["saints.jsonl"].splitlines()[0])["ties"] == [
            {"kind": "taught", "from": "s000004", "to": "s000001", "name": "Undecided"}]
        with open(os.path.join(d, "released.txt"), encoding="utf-8") as fh:
            assert "s000004" not in fh.read(), "the list of saints stays one"

        curation.append(place.decisions, {key: {"record": {**tie, "status": "suggested"}}})
        assert "s000004" not in {p["id"] for p in lines(place.release("0.2.1"), "person")}, "suggested releases nobody"
        curation.append(place.decisions, {key: {"record": tie}})
        place.settle("patristic.io", **HOLD)
        files = place.release("0.3.0")
        assert lines(files, "person") == lines(before, "person"), "gone with the tie; Nicholas stays"

        # A saint whose calendar is held, but who has another reason, is released as what is left.
        writer = {"record": "role", "person": "s000005", "role": "writer", "evidence": [{"source": "wikidata", **page}]}
        curation.append(place.decisions, {"fact:role:s000005:writer": {"record": writer},
                                          "name:s000005": {"name": "Pionius"}})
        place.settle("orthocal.info", **HOLD)
        files = place.release("0.4.0", allow_losses=True)
        assert {p["id"]: p["sainthood"] for p in lines(files, "person")}["s000005"] == "candidate"
        assert {r["reason"] for r in lines(files, "included_for") if r["person"] == "s000005"} == {"wrote"}


def test_source_records():
    """What a crawler read reaches the release; an id from a source nobody settled doesn't."""
    def person(source, ref, **more):
        return {"source": source, "locator": f"https://{source}/", "kind": "person", "license": "CC0-1.0", "attribution": source,
                "observed_at": "2027-01-01 10:00:00", "value": {"ref": ref, "same": [], "name": "N", **more}}
    with tempfile.TemporaryDirectory() as d:
        place = Place(d)
        place.db.records = [person("wikidata", "wikidata:Q1", gender="male"),
                            person("patristic.io", "patristic.io:nick", same=["wikidata:Q1"], roles=[{"role": "bishop"}])]
        files = place.release()
        assert b'"male"' in files["records/gender.jsonl"] and b"patristic" not in b"".join(files.values())
        place.settle("patristic.io", may_release="unknown", show=True, on="2027-01-05")
        files = place.release("0.2.0")
        assert b"nick" in files["records/external_id.jsonl"]
        assert b"patristic.io" in files["records/source.jsonl"], "named, for its id"


def test_the_ids_of_works_are_written_down():
    with tempfile.TemporaryDirectory() as d:
        place = Place(d)
        place.db.records = [{"source": "wikidata", "locator": "https://w/Q7", "kind": "work", "license": "CC0-1.0", "attribution": "Wikidata",
                             "observed_at": "2027-01-01 10:00:00", "value": {"ref": "wikidata:Q7", "title": "On Giving", "is": "work",
                                                                             "by": [["wikidata:Q1", "author"]]}}]
        assert b"On Giving" in place.release()["records/work.jsonl"] and b"On Giving" in place.files()["saints.jsonl"]
        path = os.path.join(d, "work_ids.jsonl")
        assert saint_ids.load(path, "w") == [{"id": "w000001", "keys": ["Q7"]}]
        place.release("0.1.1")
        assert len(saint_ids.load(path, "w")) == 1


def test_icons():
    def records(files, name):
        return [json.loads(x) for x in files[f"records/{name}.jsonl"].splitlines()]

    with tempfile.TemporaryDirectory() as d:
        place = Place(d)
        place.db.icons = [{"uri": u, "title": "Icon", "description": None, "license": "PD", "attribution": "Museum",
                           "crawl_status": "approved", "quarantine_reason": None, "local_path": "/x", "source": "met_api"}
                          for u in ("u1", "u2", "u3")]
        one, two, three = (curation.icon_key(u) for u in ("u1", "u2", "u3"))
        yes, nativity = {"status": "approved", "name": "Shown"}, _entry_id("Nativity of Christ")
        curation.append(place.decisions, {one: {**yes, "saints": ["saint:Q1"]}, two: {**yes, "saints": ["saint:Q8"]},
                                          three: {**yes, "saints": [], "feasts": [nativity]}})
        files = place.release()
        assert {r["id"] for r in records(files, "icon")} == {one, two, three}
        assert {(r["icon"], r["person"], r["commemoration"]) for r in records(files, "depicts")} == {
            (one, "s000001", None), (three, None, nativity)}, "Undecided isn't released, the icon is"
        assert "met_api" in {r["id"] for r in records(files, "source")}
        place.settle("orthocal.info", **HOLD)
        files = place.release(allow_losses=True)
        assert len(records(files, "icon")) == 3 and [r["icon"] for r in records(files, "depicts")] == [one]
        place.db.icons[0]["source"] = "somewhere"
        assert "somewhere (1 fact" in refuse(place.release), "a source nobody registered is flagged for icons too"
        place.db.icons[0]["source"] = "met_api"
        place.settle("met_api", may_release="no", terms="Refused.", on="2027-01-05")
        files = place.release()
        assert not records(files, "icon") and not records(files, "depicts")
        assert "met_api" not in files["records/source.jsonl"].decode()


def test_everything_is_described():
    with tempfile.TemporaryDirectory() as d:
        place = Place(d)
        files = place.release()
        package = json.loads(files["datapackage.json"])
        assert package["version"] == "0.1.0"
        described = {r["path"]: r for r in package["resources"]}
        assert set(described) == set(files) - {"datapackage.json", "CHANGES.md"}
        conn = sqlite3.connect(os.path.join(place.out, "saints.sqlite"))
        tables = [t for t, in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        assert "text" not in tables and "observance" in tables
        for table in tables:
            r = described[f"records/{table}.jsonl"]
            fields = {f["name"]: f for f in r["schema"]["fields"]}
            assert list(fields) == [c[1] for c in conn.execute(f"PRAGMA table_info({table})")]
            assert r["description"] and all(f["description"] for f in fields.values()), table
        for path in ("saints.jsonl", "texts.jsonl"):
            fields = {f["name"] for f in described[path]["schema"]["fields"]}
            assert {k for x in files[path].splitlines() for k in json.loads(x)} <= fields, path
        conn.close()


def test_a_second_release():
    with tempfile.TemporaryDirectory() as d:
        place = Place(d)
        first = place.release()
        assert b"First release" in first["CHANGES.md"]
        second = place.release("0.1.1")
        assert {n for n in first if first[n] != second[n]} == {"datapackage.json", "CHANGES.md"}
        assert b"0 added, 0 removed, 0 changed" in second["CHANGES.md"]

        curation.append(place.decisions, {"saint:Q1": {"status": "approved", "name": "Saint Nicholas of Myra"}})
        place.db.claims.append({**place.db.claims[0], "saint_id": 8, "claimed_as": "Undecided",
                                "field": "feast_day", "value": "02-02", "source": "orthocal_greek"})
        place.db.saints.append({"id": 40, "canonical_name": "Holy Martyr Aquilina",
                                "qid": None, "merged_into": None})
        third = place.release("0.2.0")["CHANGES.md"].decode()
        assert "1 added, 0 removed, 1 changed" in third, third
        assert "Undecided" in third and "Saint Nicholas of Myra" in third


def test_stops_when_saints_disappear():
    with tempfile.TemporaryDirectory() as d:
        place = Place(d)
        before = place.release()
        with open(place.ids, "rb") as fh:
            ids = fh.read()
        gone = [c for c in place.db.claims if c["value"] == "03-11"]
        place.db.claims = [c for c in place.db.claims if c not in gone]     # renamed by orthocal
        place.db.saints.append({"id": 50, "canonical_name": "Martyr Pionius of Smyrna",
                                "qid": None, "merged_into": None})
        place.db.claims.append({**gone[0], "saint_id": 50, "claimed_as": "Martyr Pionius of Smyrna"})
        assert "Pionius (s000005)" in refuse(lambda: place.release("0.2.0"))
        assert place.files() == before, "the old release stays"
        with open(place.ids, "rb") as fh:
            assert fh.read() == ids, "and no id is handed out"
        assert sorted(os.listdir(d)) == ["d.jsonl", "dataset", "ids.jsonl", "released.txt", "review.txt"]
        # The same in a new clone, which has the committed files but no earlier release.
        shutil.rmtree(place.out)
        assert "Pionius (s000005)" in refuse(lambda: place.release("0.2.0"))
        assert not os.path.exists(place.out)
        place.release("0.1.0", allow_losses=True)
        with open(os.path.join(d, "released.txt"), encoding="utf-8") as fh:
            assert "s000005" not in fh.read(), "accepted once, not asked again"
        place.release("0.1.1")

    with tempfile.TemporaryDirectory() as d:
        place = Place(d)
        place.release()
        with open(os.path.join(d, "released.txt"), encoding="utf-8") as fh:
            assert "s000005 Pionius\n" in fh.read()
        place.db.claims = [c for c in place.db.claims if c["value"] != "03-11"]
        after = place.release("0.2.0", allow_losses=True)
        assert "Pionius (s000005)" in after["CHANGES.md"].decode()

    # Joined to another saint, or ruled out by a person: no surprise.
    with tempfile.TemporaryDirectory() as d:
        place = Place(d)
        place.release()
        next(s for s in place.db.saints if s["id"] == 3)["merged_into"] = 1
        next(c for c in place.db.claims if c["value"] == "03-11")["saint_id"] = 1
        curation.append(place.decisions, {"sainthood:s000002": {"sainthood": "not_a_saint", "note": "x"}})
        files = place.release("0.2.0")
        assert "Pionius (s000005), now s000001" in files["CHANGES.md"].decode()
        rows = [json.loads(x) for x in files["records/person.jsonl"].splitlines()]
        assert [r["merged_into"] for r in rows if r["id"] == "s000005"] == ["s000001"]
        assert "s000005" not in files["saints.jsonl"].decode()


def test_one_of_many_is_enough_to_stop():
    with tempfile.TemporaryDirectory() as d:
        place = Place(d)
        row, claim = place.db.saints[0], next(c for c in place.db.claims if c["value"] == "03-11")
        for n in range(1000, 1300):
            name = f"Holy Martyr Pionius of Town{n}"
            place.db.saints.append({**row, "id": n, "canonical_name": name, "qid": None, "merged_into": None})
            place.db.claims.append({**claim, "saint_id": n, "claimed_as": name})
        place.release()
        place.db.claims = [c for c in place.db.claims if c["saint_id"] != 1100]
        assert "Pionius of Town1100" in refuse(lambda: place.release("0.2.0"))
        # Somebody gave that entry to another saint: no surprise.
        curation.append(place.decisions, {"entry:Holy Martyr Pionius of Town1100": {"saints": []}})
        place.release("0.2.0")


def test_refuses():
    with tempfile.TemporaryDirectory() as d:
        place = Place(d)
        refuse(lambda: place.release("first"))
        os.mkdir(place.out)
        with open(os.path.join(place.out, "thesis.txt"), "w") as fh:
            fh.write("mine")
        assert "not a release" in refuse(lambda: place.release())
        assert os.listdir(place.out) == ["thesis.txt"], "never replace somebody's folder"
    with tempfile.TemporaryDirectory() as d:
        place = Place(d)
        place.db.claims = []
        assert "calendar" in refuse(lambda: place.release()), "nobody is confirmed without one"


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("dataset release self-check OK")
