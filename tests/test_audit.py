"""Self-check for the audit page's numbers, lists and edits. Offline.
Run: ./.venv/bin/python -m tests.test_audit
"""

from __future__ import annotations

import http.client
import json
import logging
import os
import re
import tempfile
import threading

from ortho.review import audit
from ortho.review import curation
from ortho.dataset import dataset_build
from ortho.saints import dedupe
from ortho.dataset import saint_ids
from ortho.review.curate import build_items, make_server
from ortho.dataset.dataset import digest, fact_key
from ortho.dataset.dataset_build import _entry_id
from tests.test_dataset_build import example
from tests.test_people import OW, PIO, person, rec, tie
from tests.test_topics import topic
from tests.test_works import holding, open_book, page as text_page, reading, work
from ortho.books.works import readings_of

ICON = {"uri": "http://x/a", "title": "Icon", "description": None, "license": "PD", "attribution": "Museum",
        "crawl_status": "approved", "quarantine_reason": None, "local_path": "/nowhere/ab12.jpg", "source": "met_api"}


def site(folder, released="", records=(), **decisions):
    saints, claims, bios, given = example()
    saints = [{"alt_names": [], "feast_day": [], "description": None, "bio_text": None, **r} for r in saints]      # as the database gives them
    path = os.path.join(folder, "d.jsonl")
    curation.append(path, {**given, **decisions})
    s = audit.Site(path, os.path.join(folder, "ids.jsonl"))
    with open(s.released_path, "w", encoding="utf-8") as fh:
        fh.write(released)
    s.feed(saints, claims, bios, [ICON], records)
    return s


def id_of(s, name):
    return next(x["id"] for x in s.current().saints.values() if name in x["name"])


def queue(s, id_):
    return next((q["items"] for q in s.summary([])["queues"] if q["id"] == id_), [])


def refused(s, decisions, why, **more):
    size = os.path.getsize(s.decisions_path)
    try:
        s.save(decisions, **more)
    except ValueError as exc:
        assert why in str(exc), exc
    else:
        raise AssertionError(f"must be refused: {decisions}")
    assert os.path.getsize(s.decisions_path) == size, "nothing written"


def test_queues():
    with tempfile.TemporaryDirectory() as d:
        s = site(d, **{"sainthood:s000099": {"sainthood": "candidate", "note": "x"}})
        nicholas, undecided = id_of(s, "Nicholas"), id_of(s, "Undecided")
        assert queue(s, "candidates") == [undecided]
        assert queue(s, "unused") == ["sainthood:s000099"]
        assert nicholas in queue(s, "unchecked") and undecided not in queue(s, "unchecked")
        assert "Undecided: 02-02" in queue(s, "no-church")
        titles = {e["id"]: e["title"] for e in s.summary([])["entries"]}
        assert "Nativity of Christ" in [titles[i] for i in queue(s, "unlinked")]
        unsure = [{"sides": [{"name": "Saint Nicholas"}, {"name": "Holy Martyr Pionius (250)"}], "why": "x"}]
        assert not queue(s, "pairs") and len(next(
            q for q in s.summary(unsure)["queues"] if q["id"] == "pairs")["items"]) == 1
        # Released before, and now only a candidate.
        with open(s.released_path, "w", encoding="utf-8") as fh:
            fh.write(f"{undecided} Undecided\n")
        assert queue(s, "lost") == [undecided]
        o = s.summary([])["overview"]
        assert o["sainthood"]["candidate"] == 1 and o["release"]["gone"] == [[undecided, "Undecided"]]
        assert next(f["have"] for f in o["fields"] if f["id"] == "birth") == 0
        assert sum(o["traditions"].values()) == o["sainthood"]["confirmed"] == o["release"]["next"]


def test_groups():
    with open(audit.__file__, encoding="utf-8") as fh:
        ids = re.findall(r'\bq\(f?"([\w:-]+)', fh.read())
    assert len(ids) > 30 and set(ids) == set(audit.GROUPS), set(ids) ^ set(audit.GROUPS)
    assert list(audit.GROUPS.values()) == sorted(audit.GROUPS.values()), "written in the order shown"
    with tempfile.TemporaryDirectory() as d:
        def books(q):           # a list per source of each kind, beside "works", which is in another group
            return [q(i, "info", "wrote", i, "x", ["x"]) for i in ("works", "works:loc.gov")]
        got = site(d).current().queues([], [], [{"id": "p"}], [{"id": "d"}], [], [], [], [], books)
        ids = [x["id"] for x in got]
        assert [i for i in ids if i in ("licenses", "pairs", "disputed", "short")] == ["licenses", "pairs", "disputed", "short"]
        assert [x["group"] for x in got] == sorted(x["group"] for x in got)
        group = {x["id"]: x["group"] for x in got}
        assert (group["works:loc.gov"], group["works"], group["licenses"]) == (3, 5, 1), group


def test_never_imported():
    ours = readings_of([json.dumps({"work": "wikidata:Q1", "title": "x", "read_at": "https://ccel.org/x", "language": "en",
                                    "rights": "x", "checked": "2027-01-01"})])
    for records, never in ((ours, ["people", "books"]), ([*ours, person("wikidata:Q7", "Somebody")], ["books"]),
                           ([*ours, person("wikidata:Q7", "Somebody"), work(8, "A book", "wikidata:Q7")], [])):
        with tempfile.TemporaryDirectory() as d:
            assert site(d, records=records).summary([])["overview"]["never_imported"] == never


def test_sources():
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        assert queue(s, "licenses") == ["orthocal.info"]
        rows = {r["id"]: r for r in s.summary([])["sources"]}
        assert next(iter(rows)) == "orthocal.info" and rows["orthocal.info"]["facts"] > 5
        assert (rows["orthocal.info"]["state"], rows["wikidata"]["state"]) == ("undecided", "yes")
        assert rows["patristic.io"]["facts"] == 0, "can be answered before anything is collected"
        refused(s, {"source:orthocal.info": {"may_release": "yes", "on": "2027-01-05"}}, "license")
        refused(s, {"source:nowhere": {"may_release": "unknown", "show": True, "on": "2027-01-05"}}, "matches nothing")
        s.save({"source:orthocal.info": {"may_release": "unknown", "show": False, "on": "2027-01-05"}})
        assert not queue(s, "licenses")
        assert next(r for r in s.summary([])["sources"] if r["id"] == "orthocal.info")["state"] == "held"
    with tempfile.TemporaryDirectory() as d:
        s = site(d, released="s000005 Pionius\n", **{
            "source:orthocal.info": {"may_release": "unknown", "show": False, "on": "2027-01-05"}})
        assert queue(s, "lost") == ["s000005"], "nobody else keeps him"
        assert s.summary([])["overview"]["release"]["next"] == 1, "Nicholas, by hand"


def test_sign_off():
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        sid = id_of(s, "Nicholas")
        page = s.current().saint(sid)
        assert page["state"] == "unchecked" and page["check"]
        s.save({f"checked:{sid}": {"facts": page["check"]}})
        assert s.current().saint(sid)["state"] == "checked" and s.current().saint(sid)["on"]
        assert saint_ids.load(s.ids_path), "the ids it names are written down"

        s.save({f"name:{sid}": {"name": "Nicholas the Wonderworker"}})
        assert s.current().saint(sid)["state"] == "changed" and queue(s, "changed") == [sid]
        refused(s, {f"checked:{sid}": {"facts": page["check"]}}, "changed since you opened")
        s.save({f"name:{sid}": {"undo": True}})
        assert s.current().saint(sid)["state"] == "checked", "as it was when checked"


def test_short():
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        boris, michael, pionius = (id_of(s, x) for x in ("Boris", "Michael", "Pionius"))
        nicholas, undecided = id_of(s, "Nicholas"), id_of(s, "Undecided")
        seen = [{"source": "oca.org", "locator": "https://x", "retrieved": "2026-12-30"}]

        def split():
            short, rest = queue(s, "short"), queue(s, "unchecked")
            m = s.current()
            assert short == m.short() and not set(short) & set(rest)
            assert set(short + rest) >= {x["id"] for x in m.saints.values()
                                         if x["sainthood"] == "confirmed" and x["state"] == "unchecked"}
            return short

        def name(i):
            return {"record": "name", "person": michael, "text": f"Name {i}", "kind": "variant", "evidence": seen}
        assert set(split()) == {boris, michael, pionius}, "not Nicholas, who has a life, nor a candidate"
        assert undecided not in queue(s, "short")

        s.save({f"checked:{boris}": {"facts": s.current().check_of(boris)}})
        assert boris not in split()
        s.save({f"name:{boris}": {"name": "Boris and Gleb, brothers"}})
        assert boris in split() and boris in queue(s, "changed"), "changed since checked may be signed in a list too"
        s.save({}, [{"record": "text", "person": boris, "kind": "life", "body": "A life.", "language": "en", "license": "CC0",
                     "attribution": "x", "evidence": seen}])
        assert boris not in split()

        fact = next(f for f in s.saint(pionius)["facts"] if f["record"] == "commemoration_saint")
        s.save({f"fact:{fact['id']}": {"status": "disputed", "note": "x"}})
        assert pionius not in split()

        assert len(s.current().check_of(michael)) - 1 == 3
        s.save({}, [name(i) for i in range(3)])
        assert michael in split(), "six facts are short"
        s.save({}, [name(3)])
        assert michael not in split() and michael in queue(s, "unchecked"), "seven aren't"
        assert nicholas in queue(s, "unchecked")


def test_edits():
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        sid = id_of(s, "Undecided")
        seen = [{"source": "oca.org", "locator": "https://x", "retrieved": "2026-12-30"}]
        kept = {"record": "veneration", "person": sid, "church": "oca", "veneration": "venerated", "evidence": seen}
        s.save({f"fact:{fact_key(kept)}": {"record": kept}})
        page = s.current().saint(sid)
        assert page["sainthood"] == "confirmed" and "church" not in page["missing"]
        fact = next(f for f in page["facts"] if f["record"] == "veneration")
        assert fact["by_hand"] and fact["decided"] == f"fact:{fact['id']}"
        s.save({fact["decided"]: {"undo": True}})
        assert s.current().saint(sid)["sainthood"] == "candidate"

        s.save({}, [kept])
        refused_add = [kept, {"record": "name", "person": sid, "text": "X", "kind": "variant"}]
        for r in refused_add:
            try:
                s.save({}, [r])
            except ValueError:
                pass
            else:
                raise AssertionError(r)
        s.save({f"fact:{fact_key(kept)}": {"undo": True}})

        born = {"record": "life_event", "person": sid, "kind": "birth", "place": "g000001", "evidence": seen}
        key = f"fact:{fact_key(born)}"
        refused(s, {key: {"record": born}}, "FOREIGN KEY")
        s.save({"place:g000001": {"name": "Smyrna"}, key: {"record": born}})
        refused(s, {"place:g000001": {"undo": True}}, "FOREIGN KEY")
        page = s.current().saint(sid)
        assert next(f["says"] for f in page["facts"] if f["record"] == "life_event") == "birth · Smyrna"
        s.save({key: {"record": {**born, "status": "disputed", "note": "x"}}})
        page = s.current().saint(sid)
        assert "birth" not in page["missing"] and page["disputed"] == 1
        for bad, why in (({"fact:name:s000099:X": {"status": "rejected", "note": "x"}}, "matches nothing"),
                         ({"entry:Nativity of Christ": {"saints": ["s000099"]}}, "matches nothing"),
                         ({"saint:Q1": {"status": "rejected", "name": "x"}}, "can't be decided here"),
                         ({"sainthood:" + sid: {"sainthood": "candidate"}}, "with a note"), ({}, "nothing to save")):
            refused(s, bad, why)
        s.save({"entry:Nativity of Christ": {"saints": [], "occasion": "birth"}})
        assert "Nativity of Christ" not in s.current().built.report["unlinked"]

        # Somebody edits the file meanwhile: both edits stay. Damage is named and left alone.
        curation.append(s.decisions_path, {f"name:{sid}": {"name": "By Hand"}})
        assert s.current().saint(sid)["name"] == "By Hand"
        with open(s.decisions_path, "a", encoding="utf-8") as fh:
            fh.write('{"key": "sai')
        refused(s, {f"name:{sid}": {"name": "x"}}, "line ")


def test_blocked_release_can_be_edited():
    with tempfile.TemporaryDirectory() as d:
        bad = {"record": "name", "person": "s000001", "text": "X", "kind": "nonsense",
               "evidence": [{"source": "x", "locator": "y", "retrieved": "2026-12-30"}]}
        s = site(d, **{"fact:name:s000001:X": {"record": bad}})
        assert "nonsense" in s.summary([])["error"]
        s.save({"name:s000001": {"name": "Still editable"}})
        s.save({"fact:name:s000001:X": {"undo": True}})
        assert s.summary([])["error"] is None


def test_before():
    """A save says what it replaced, and saving that brings it back."""
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        sid = id_of(s, "Nicholas")
        name = f"name:{sid}"
        assert s.save({name: {"name": "A"}}) == {name: {"undo": True}}
        before = s.save({name: {"name": "B"}})
        assert before == {name: {"name": "A"}}
        s.save(before)
        assert s.current().saints[sid]["name"] == "A"
        s.save({name: {"undo": True}})
        assert s.save({name: {"undo": True}}) == {name: {"undo": True}}, "nothing to take back is no error"

        kept = {"record": "veneration", "person": sid, "church": "oca", "veneration": "venerated",
                "evidence": [{"source": "oca.org", "locator": "https://x", "retrieved": "2026-12-30"}]}
        key = f"fact:{fact_key(kept)}"
        assert s.save({}, [kept]) == {key: {"undo": True}}
        before = s.save({key: {"undo": True}})
        assert before == {key: {"record": kept}}
        s.save(before)
        assert curation.load(s.decisions_path)[key] == {"record": kept}

        # A sign-off comes back only while what it saw is still what is said.
        mark = f"checked:{sid}"
        curation.append(s.decisions_path, {mark: {"facts": s.current().check_of(sid), "on": "2026-12-01"}})
        before = s.save({mark: {"undo": True}})
        s.save(before)
        assert curation.load(s.decisions_path)[mark] == before[mark], "with its day"
        s.save({name: {"name": "C"}})
        assert s.save({mark: {"facts": s.current().check_of(sid)}}) == {mark: {"undo": True}}

        # An OrthodoxWiki page: said with our id, kept in the import's words.
        s.feed(*s.data[:4], [rec(OW, "page", {"page": 7, "title": "Who", "class": "likely", "days": [],
                                             "opening": "", "leads": []})])
        page_key = "owiki:Who"
        assert s.save({page_key: {"is": sid}}) == {page_key: {"undo": True}}
        before = s.save({page_key: {"nobody": True}})
        assert before == {page_key: {"qid": "Q1"}}

        # Sent again because the reply got lost: what says the same already may be the first try.
        facts = {"facts": s.current().check_of(sid)}
        curation.append(s.decisions_path, {mark: {**facts, "on": "2026-12-01"}, page_key: {"qid": "Q1"}})
        assert s.save({page_key: {"is": sid}, mark: facts, name: {"name": "D"}}, again=True) == {
            page_key: None, mark: None, name: {"name": "C"}}
        assert s.save({name: {"name": "D"}}) == {name: {"name": "D"}}, "only then"
        s.save(before)
        assert curation.load(s.decisions_path)[page_key] == {"qid": "Q1"}

    with tempfile.TemporaryDirectory() as d:
        s = books(d)
        line = s.current().lines[0]
        key = f"topic:{line['id']}"
        yes = {"status": "approved", "says": digest(line)}
        assert s.save({key: yes}) == {key: {"undo": True}}
        before = s.save({key: {**yes, "status": "rejected"}})
        assert before == {key: yes}
        s.save(before)
        write_topics(s, [{**FAST, "name": "Fasts"}, MAN])
        assert s.save({key: {"undo": True}}) == {key: {"undo": True}}, "the topic has changed since"


def test_pairs_are_quiet():
    """`dedupe` warns of a pair it can't carry out; a page load says nothing."""
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        curation.append(s.decisions_path, pair("Q1", "Nobody"))
        said = []
        handler = logging.Handler(logging.WARNING)
        handler.emit = said.append
        logging.getLogger("ortho_scraper").addHandler(handler)
        try:
            s.summary([])
            s.save(pair("Q1", "Holy Martyr Pionius (250)"))
            assert not said, [r.getMessage() for r in said]
            dedupe._identities(s.data[0], curation.load(s.decisions_path))
            assert said
        finally:
            logging.getLogger("ortho_scraper").removeHandler(handler)


def test_pairs_without_a_name():
    """As the approval page's older lines are. The refusal names the answer that is in the way."""
    def bare(a, b, status="same"):
        return {curation.pair_key(a, b): {"status": status, "pair": [a, b]}}
    pionius = "Holy Martyr Pionius (250)"
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        s.save(bare("Q1", "miracle", "different"))        # about Q1 too, and in nobody's way
        s.save(bare("Q1", pionius))
        refused(s, bare(pionius, "Q5"), f"(see the answer Q1 = {pionius})")
        refused(s, bare(pionius, "miracle"), "against the answer Q1 = miracle")

    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        s.save(bare("Q1", pionius, "different"))
        s.save(bare(pionius, "Q5"))
        refused(s, bare("Q1", pionius), f"against the answer {pionius} = Q5")

    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        s.save(bare("Q1", "Nativity of Christ", "different"))
        s.save(bare("Q1", pionius))
        s.save(bare(pionius, "miracle"))
        refused(s, bare("miracle", "Q1", "different"), f"(see the answer Q1 = {pionius})")


def test_pairs_from_the_page():
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        pionius = "Holy Martyr Pionius (250)"

        def joins():
            return s.summary([])["overview"]["joins"]
        assert joins() == 0
        refused(s, pair("Q1", "Nobody"), "gone")
        refused(s, pair("Q1", "Q5"), "two Wikidata ids")
        first = pair("Q1", pionius)
        before = s.save(first)
        assert before == {k: {"undo": True} for k in first} and joins() == 1
        refused(s, pair(pionius, "Q5"), "two Wikidata ids")

        apart = s.save(pair("Q1", pionius, "different"))
        assert apart == first and joins() == 0
        s.save(apart)
        assert joins() == 1
        s.save(before)
        assert joins() == 0 and not curation.load(s.decisions_path).keys() & first.keys()
        s.save(pair("Q1", "Q5", "different"))


def pair(a, b, status="same"):
    return {curation.pair_key(a, b): {"status": status, "name": f"{a} = {b}", "pair": [a, b]}}


def test_pairs_hold_together():
    """No answer is lost without a word to another one."""
    pionius = "Holy Martyr Pionius (250)"
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        s.save(pair("Q1", pionius, "different"))
        s.save(pair(pionius, "Q5"))
        refused(s, pair("Q1", pionius), f"{pionius} = Q5")      # its key is older, so it would be applied first
        refused(s, pair("Q1", pionius), "two Wikidata ids")

    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        refused(s, {**pair("Q1", pionius), **pair(pionius, "Q5")}, f"Q1 = {pionius}")

    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        s.save(pair("Q1", pionius))
        s.save(pair(pionius, "miracle"))
        refused(s, pair("Q1", "miracle", "different"), f"Q1 = {pionius}")
        first = pair(pionius, "miracle")
        assert s.save({k: {"undo": True} for k in first}) == first, "undoing is always allowed"
        s.save(pair("Q1", "miracle", "different"))
        refused(s, first, "Q1 = miracle")

    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        # Answers that can't hold, from elsewhere: they block nothing, and aren't returned to.
        old = {**pair("Q1", "Nobody"), **pair("Q1", "Q5")}
        curation.append(s.decisions_path, old)
        s.save(pair("Q1", pionius))
        apart = s.save(pair("Q1", "Q5", "different"))
        assert apart == {curation.pair_key("Q1", "Q5"): {"undo": True}}
        s.save(apart)


def joined_in_database(s, loser, winner):
    """What ``dedupe`` leaves, and the site reads afterwards."""
    saints, claims, bios, icons, records = s.data
    row = {r["canonical_name"]: r["id"] for r in saints}
    s.feed([{**r, "merged_into": row[winner]} if r["canonical_name"] == loser else r for r in saints],
           [{**c, "saint_id": row[winner]} if c["saint_id"] == row[loser] else c for c in claims], bios, icons, records)


def test_undo_after_a_join():
    """Taking back an answer that a run carried out would leave the two joined."""
    pionius, nicholas = "Holy Martyr Pionius (250)", "Saint Nicholas"
    same, apart = pair("Q1", pionius), pair("Q1", pionius, "different")
    back = {k: {"undo": True} for k in same}
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        s.save(same)
        joined_in_database(s, pionius, nicholas)
        refused(s, back, "“Separate” on the page of Saint Nicholas")
        refused(s, apart, "“Separate” on the page of Saint Nicholas")
        assert s.save(same) == same, "saying it again changes nothing"
        assert s.separate(id_of(s, "Nicholas"), pionius) == [pionius]
        assert curation.pairs(curation.load(s.decisions_path), curation.DIFFERENT) == [(pionius, "Q1")]

    with tempfile.TemporaryDirectory() as d:        # both joined to a third
        s = site(d)
        s.save(pair(pionius, "miracle"))
        for name in (pionius, "miracle"):
            joined_in_database(s, name, nicholas)
        refused(s, {k: {"undo": True} for k in pair(pionius, "miracle")}, "the page of Saint Nicholas")

    with tempfile.TemporaryDirectory() as d:        # never carried out, or they were two all along
        s = site(d)
        s.save(same)
        s.save(back, expect=same)
        s.save(apart)
        joined_in_database(s, pionius, nicholas)
        s.save(back)
        assert not curation.load(s.decisions_path).keys() & back.keys()


def test_undo_and_a_newer_answer():
    """Undo says what its answer wrote, and doesn't touch another one given since."""
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        key, mark = f"name:{id_of(s, 'Nicholas')}", f"checked:{id_of(s, 'Nicholas')}"
        mine, newer, back = {key: {"name": "A"}}, {key: {"name": "B"}}, {key: {"undo": True}}
        s.save(mine)
        curation.append(s.decisions_path, newer)
        refused(s, back, "answered again elsewhere", expect=mine)
        refused(s, {**back, mark: {"undo": True}}, "answered again elsewhere", expect=mine)
        curation.append(s.decisions_path, back)
        s.save(back, expect=mine)               # taken back already, or the reply to the first try got lost
        curation.append(s.decisions_path, newer)
        s.save(back, expect=newer)
        assert key not in curation.load(s.decisions_path)
        # Withdrawn elsewhere: bringing an older answer back would be one that nobody gave.
        refused(s, mine, "answered again elsewhere", expect=newer)


def test_kept_between_saves():
    """Which oca.org names may be known saints is asked only when the answer can differ."""
    real, calls = dataset_build.maybe_known, []
    dataset_build.maybe_known = lambda *a: calls.append(1) or real(*a)
    try:
        with tempfile.TemporaryDirectory() as d:
            s = site(d)
            sid = id_of(s, "Nicholas")
            s.save({f"name:{sid}": {"name": "Nicholas of Myra"}})
            s.save({f"name:{sid}": {"name": "Nicholas the Wonderworker"}})
            assert len(calls) == 1
            curation.append(s.decisions_path, {curation.pair_key("Nobody", "Somebody"): {
                "status": "different", "name": "Nobody = Somebody", "pair": ["Nobody", "Somebody"]}})
            s.current()
            assert len(calls) == 2, "two names were said to be two people"
            s.feed(*s.data)
            s.current()
            assert len(calls) == 3, "new rows"
    finally:
        dataset_build.maybe_known = real


def test_pages_open_during_a_save():
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        sid = id_of(s, "Nicholas")
        name = s.saint(sid)["name"]
        s.feed([], [], [], [])          # new rows that no model was built from yet
        held, done = threading.Event(), threading.Event()

        def saving():
            with s.lock:
                held.set()
                done.wait(10)
        saver = threading.Thread(target=saving)
        saver.start()
        held.wait()
        try:
            got = []
            reader = threading.Thread(target=lambda: got.extend((s.saint(sid)["name"], s.work("w000000"), bool(s.insights()["findings"]))), daemon=True)
            reader.start()
            reader.join(1)
            assert got == [name, None, True], "the last model, with its own rows"
        finally:
            done.set()
            saver.join()


def test_joined():
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        sid = id_of(s, "Nicholas")
        saint_ids.append(s.ids_path, s.current().built.new_ids + [
            {"id": "s000099", "keys": ["Old"], "merged_into": sid}])
        assert s.current().saint("s000099")["id"] == sid, "an old link still leads somewhere"
        assert s.current().saint("s000500") is None


def test_combine():
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        sid = id_of(s, "Nicholas")

        def facts():
            return {f["id"]: f for f in s.saint(sid)["facts"]}
        a, b = f"name:{sid}:Nikolaos", next(
            k for k in facts() if k.startswith("name:") and "Wonderworker" in k)
        sources = {e["locator"] for k in (a, b) for e in facts()[k]["evidence"]}
        was = s.current().built.records
        s.save(s.combine(b, [a]))
        assert s.current().built.records == was and f"fact:{a}" not in s.current().decisions, "undo restores everything"
        s.combine(b, [a])
        assert facts()[a]["status"] == "rejected" and facts()[a]["note"] == f"Same as {b}"
        assert {e["locator"] for e in facts()[b]["evidence"]} == sources, "takes over the sources"
        assert facts()[b]["status"] == "imported", "combining isn't checking"

        # One into the next: all end up in the last.
        mine = {"record": "name", "person": sid, "text": "Nicolas", "kind": "variant",
                "evidence": [{"source": "me", "locator": "book", "retrieved": "2026-12-30"}]}
        s.save({}, [mine])
        c = fact_key(mine)
        s.combine(c, [b])
        assert {e["locator"] for e in facts()[c]["evidence"]} == sources | {"book"}
        s.save({facts()[b]["decided"]: facts()[b]["undo"]})
        # A fact added by hand comes back whole when its merge is undone.
        s.combine(b, [c])
        assert facts()[c]["status"] == "rejected"
        s.save({facts()[c]["decided"]: facts()[c]["undo"]})
        assert facts()[c]["status"] == "accepted" and facts()[c]["by_hand"] and not facts()[c]["unruled"]
        # And so does what was ruled on it, which can be taken back alone.
        s.save({facts()[c]["decided"]: {"record": mine, "status": "disputed", "note": "x"}})
        was = s.current().built.records, s.current().decisions
        s.save(s.combine(b, [c]))
        assert (s.current().built.records, s.current().decisions) == was, "with what was ruled on it"
        s.combine(b, [c])
        assert (facts()[c]["status"], facts()[c]["note"]) == ("rejected", f"Same as {b}")
        s.save({facts()[c]["decided"]: facts()[c]["undo"]})
        assert (facts()[c]["status"], facts()[c]["note"]) == ("disputed", "x")
        s.save({facts()[c]["decided"]: facts()[c]["unruled"]})
        assert facts()[c]["status"] == "accepted" and s.current().decisions[f"fact:{c}"] == {"record": mine}

        entry = next(k for k in facts() if k.startswith("commemoration_saint:"))
        for keep, others in ((b, [entry]), (b, [a]), (b, [b]), (b, []), (b, ["name:s000099:X"])):
            try:
                s.combine(keep, others)
            except ValueError:
                pass
            else:
                raise AssertionError((keep, others))


def test_move():
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        nicholas, pionius, undecided = (id_of(s, x) for x in ("Nicholas", "Pionius", "Undecided"))

        def facts(sid):
            return {f["id"]: f for f in s.saint(sid)["facts"]}

        def cannot(fact, to):
            size = os.path.getsize(s.decisions_path)
            try:
                s.move(fact, to)
            except ValueError:
                assert os.path.getsize(s.decisions_path) == size
            else:
                raise AssertionError((fact, to))

        def back(sid, fact):
            for a in facts(sid)[fact]["arrived"]:
                s.save({a["key"]: a["undo"]})
        old, new = f"name:{nicholas}:Nikolaos", f"name:{undecided}:Nikolaos"
        other = next(k for k in facts(nicholas) if k.startswith("name:") and "Wonderworker" in k)
        before = facts(nicholas)
        s.combine(old, [other])                         # what it took over goes with it
        sources = {e["locator"] for k in (old, other) for e in before[k]["evidence"]}
        assert not facts(nicholas)[old]["arrived"]
        s.move(old, undecided)
        assert facts(nicholas)[old]["status"] == "rejected"
        assert facts(nicholas)[old]["note"] == f"Belongs to {undecided}"
        assert facts(undecided)[new]["status"] == "imported", "to be checked there"
        assert {e["locator"] for e in facts(undecided)[new]["evidence"]} == sources
        assert facts(undecided)[new]["arrived"][0]["saint"] == nicholas
        cannot(new, pionius)                            # no chains: move it back first
        cannot(old, pionius)
        s.save({f"fact:{new}": {"status": "disputed", "note": "x"}})
        assert facts(undecided)[new]["status"] == "disputed", "a ruling on it there counts"
        s.save({f"fact:{new}": {"undo": True}})
        back(undecided, new)
        assert new not in facts(undecided) and facts(nicholas)[old]["status"] == "imported"

        # A ruling and a fact added by hand survive the trip there and back.
        s.save({f"fact:{old}": {"status": "disputed", "note": "sure?"}})
        was = s.current().built.records, s.current().decisions
        s.save(s.move(old, undecided))
        assert (s.current().built.records, s.current().decisions) == was, "undo restores everything"
        s.move(old, undecided)
        assert (facts(undecided)[new]["status"], facts(undecided)[new]["note"]) == ("disputed", "sure?")
        back(undecided, new)
        assert (facts(nicholas)[old]["status"], facts(nicholas)[old]["note"]) == ("disputed", "sure?")
        seen = [{"source": "me", "locator": "book", "retrieved": "2026-12-30"}]
        mine = {"record": "life_event", "person": nicholas, "kind": "birth", "date": "0270", "evidence": seen}
        s.save({}, [mine])
        s.move(fact_key(mine), undecided)
        assert facts(undecided)[f"life_event:{undecided}:birth:0270"]["status"] == "accepted"
        # Another that says something else is there already.
        s.save({}, [{**mine, "person": pionius, "manner": "x"}])
        cannot(f"life_event:{pionius}:birth:0270", undecided)
        s.save({facts(nicholas)[fact_key(mine)]["decided"]: facts(nicholas)[fact_key(mine)]["undo"]})
        assert facts(nicholas)[fact_key(mine)]["by_hand"]

        # A calendar entry takes its feast, and the church, along.
        entry = next(k for k in facts(pionius) if k.startswith("commemoration_saint:"))
        with open(s.released_path, "w", encoding="utf-8") as fh:
            fh.write(f"{pionius} Pionius\n")
        s.move(entry, undecided)
        assert s.saint(undecided)["sainthood"] == "confirmed" and "03-11" in s.saint(undecided)["days"]
        assert s.saint(pionius)["sainthood"] == "candidate" and not s.saint(pionius)["days"]
        assert not queue(s, "lost"), "a decision explains it"
        assert not queue(s, "unused")

        for fact, to in ((other, nicholas), (other, "s000500"), ("name:s000099:X", undecided),
                         (next(k for k in facts(nicholas) if k.startswith("observance:")), undecided)):
            cannot(fact, to)
        related = {"record": "link", "person": nicholas, "kind": "sibling",
                   "other_person": pionius, "evidence": seen}
        s.save({}, [related])
        assert fact_key(related) in facts(nicholas) and fact_key(related) in facts(pionius), "shown on both pages"
        cannot(fact_key(related), pionius)              # nobody is their own brother
        s.move(fact_key(related), undecided)
        assert facts(undecided)[f"link:{undecided}:sibling:{pionius}"]


def test_join_obeys_answers():
    """Joining on a saint's page is held to the other answers, as saving a pair is."""
    pionius = "Holy Martyr Pionius (250)"
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        nicholas, them = id_of(s, "Nicholas"), [id_of(s, "Pionius")]
        s.save(pair(pionius, "miracle"))
        s.save(pair("Q1", "miracle", "different"))
        before = curation.load(s.decisions_path)
        try:
            s.join(nicholas, them)
        except ValueError as exc:
            assert "Q1 = miracle" in str(exc), exc
        else:
            raise AssertionError("joined against an answer")
        assert curation.load(s.decisions_path) == before
        s.save({curation.pair_key("Q1", "miracle"): {"undo": True}})
        assert s.join(nicholas, them) == [(pionius, 1)]
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        s.save(pair("Q1", pionius, "different"))
        assert s.join(id_of(s, "Nicholas"), [id_of(s, "Pionius")]), "the answer about these two is changed by it"


def test_join_and_separate():
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        nicholas, pionius, boris = (id_of(s, x) for x in ("Nicholas", "Pionius", "Boris"))
        assert s.join(nicholas, [pionius]) == [("Holy Martyr Pionius (250)", 1)]
        decided = curation.load(s.decisions_path)
        key = curation.pair_key("Q1", "Holy Martyr Pionius (250)")
        assert decided[key]["status"] == "same"
        for main, others in ((pionius, [nicholas]), (nicholas, [boris]), (nicholas, [nicholas]),
                             (nicholas, []), (nicholas, ["s000500"])):
            try:
                s.join(main, others)
            except ValueError:
                pass
            else:
                raise AssertionError((main, others))
        assert curation.load(s.decisions_path) == decided, "refused joins decide nothing"

        # What the database looks like afterwards.
        saints, claims, bios, icons, _ = s.data
        saints = [{**r, "merged_into": 1} if r["id"] == 3 else r for r in saints]
        claims = [{**c, "saint_id": 1} if c["saint_id"] == 3 else c for c in claims]
        s.feed(saints, claims, bios, icons)
        assert "Holy Martyr Pionius (250)" in s.saint(nicholas)["joined"]
        assert "03-11" in s.saint(nicholas)["days"]
        assert s.separate(nicholas, "Holy Martyr Pionius (250)") == ["Holy Martyr Pionius (250)"]
        assert curation.load(s.decisions_path)[key]["status"] == "different"
        try:
            s.separate(nicholas, "Boris and Gleb")
        except ValueError:
            pass
        else:
            raise AssertionError("was never joined")


def test_icons():
    key = curation.icon_key(ICON["uri"])
    yes = {key: {"status": "approved", "name": "Icon", "saints": []}}
    seen = {f"checked:{key}": {"facts": audit.icon_facts(ICON)}}
    for decisions, icon, state in (({}, ICON, "undecided"), (yes, ICON, "unchecked"),
                                   ({**yes, **seen}, ICON, "checked"),
                                   ({**yes, **seen}, {**ICON, "license": "by"}, "changed"),
                                   ({**yes, **seen}, {**ICON, "local_path": "/nowhere/cd34.jpg"}, "changed"),
                                   ({**yes, **seen}, {**ICON, "crawl_status": "quarantined"}, "held"),
                                   ({key: {"status": "rejected", "name": "x"}}, ICON, "rejected")):
        assert audit.icon_state(icon, decisions) == state


def page(number, title, class_, *leads):
    return rec(OW, "page", {"page": number, "title": title, "class": class_, "item": None, "days": ["12-06"],
                            "leads": [list(x) for x in leads], "opening": "He <b>was</b>."})


def test_pages():
    pages = [page(1, "Nobody New", "new"), page(2, "Nick of Myra", "likely", ("Saint Nicholas", "same name"), ("Gone", "x")),
             page(3, "Pionius", "possible", ("Holy Martyr Pionius (250)", "similar name")), page(4, "Relics", "neither"),
             rec(OW, "page", {"page": 5, "title": "Known", "class": "known", "saint": "Saint Nicholas"})]
    with tempfile.TemporaryDirectory() as d:
        s = site(d, records=pages)
        nicholas, pionius = id_of(s, "Nicholas"), id_of(s, "Pionius")
        assert queue(s, "pages") == ["2", "3", "1", "4"], "likely ones first"
        rows = {p["id"]: p for p in s.summary([])["pages"]}
        assert rows["2"]["leads"] == [{"id": nicholas, "name": "Nicholas of Myra", "why": "same name"}]
        assert rows["2"]["url"].endswith("curid=2") and rows["2"]["decision"] is None
        s.save({"owiki:Nick of Myra": {"is": nicholas}, "owiki:Pionius": {"is": pionius},
                "owiki:Nobody New": {"new": True}, "owiki:Relics": {"nobody": True}})
        said = curation.load(s.decisions_path)
        assert said["owiki:Nick of Myra"] == {"qid": "Q1"}, "a Wikidata id outlives a name"
        assert said["owiki:Pionius"] == {"name": "Holy Martyr Pionius (250)"}
        assert not queue(s, "pages") and not queue(s, "unused")
        rows = {p["id"]: p for p in s.summary([])["pages"]}
        assert rows["4"]["decision"] == {"nobody": True}, "still there to undo"
        s.save({"owiki:Relics": {"undo": True}})
        assert queue(s, "pages") == ["4"]
        refused(s, {"owiki:Nowhere": {"nobody": True}}, "no such page")
        refused(s, {"owiki:Relics": {"is": "s000500"}}, "gone")


def test_people():
    records = [person("patristic.io:nick", "Saint Nicholas", about="A bishop."), person("patristic.io:lib", "Libanius"),
               person("wikidata:Q100", "Arius", gender="male", roles=[{"role": "priest", "office": "Priest of Baucalis"}]),
               person("orthodoxwiki:1", "Nicholas"), page(1, "Nicholas", "likely", ("Saint Nicholas", "same name"))]
    with tempfile.TemporaryDirectory() as d:
        s = site(d, records=records)
        nicholas, arius = id_of(s, "Nicholas"), id_of(s, "Arius")
        assert queue(s, "people") == ["patristic.io:nick", "patristic.io:lib"], "the page is asked about once"
        refs = {r["id"]: r for r in s.summary([])["refs"]}
        assert refs["patristic.io:nick"]["leads"][0]["id"] == nicholas and refs["patristic.io:nick"]["about"] == "A bishop."
        s.save({"person:patristic.io:nick": {"is": nicholas}, "person:patristic.io:lib": {"new": True}})
        assert not queue(s, "people") and id_of(s, "Libanius")
        refs = {r["id"]: r for r in s.summary([])["refs"]}
        assert refs["patristic.io:nick"]["now"] == nicholas and refs["patristic.io:nick"]["decision"] == {"is": nicholas}
        s.save({"person:patristic.io:lib": {"undo": True}})
        assert queue(s, "people") == ["patristic.io:lib"]

        # Somebody no saint's row stands behind has a page too, and can turn out to be one of ours.
        found = s.saint(arius)
        assert found["joined"] == [] and found["gender"] == "male"
        assert {(f["record"], f["says"]) for f in found["facts"]} == {("gender", "male"), ("role", "priest · Priest of Baucalis")}
        assert refs["wikidata:Q100"]["now"] == arius
        refused_join = [(nicholas, [arius]), (arius, [nicholas])]
        for main, others in refused_join:
            try:
                s.join(main, others)
            except ValueError as exc:
                assert "came from a source" in str(exc)
            else:
                raise AssertionError("nothing in the database to join")
        o = s.summary([])["overview"]["gender"]
        assert o["others"]["male"] == 1 and o["saints"] == {"unknown": 2}, o


def test_ties():
    def many(source, n):
        return [person(f"wikidata:Q{i}", f"Somebody {i}") for i in (1, *range(100, 100 + n))] + [
            tie(source, "wikidata:Q1", "taught", f"wikidata:Q{i}", cites=["Book 1"]) for i in range(100, 100 + n)]
    with tempfile.TemporaryDirectory() as d:
        s = site(d, records=[*many(PIO, 60), tie("wikidata", "wikidata:Q100", "met", "wikidata:Q1"),
                             tie("wikidata", "wikidata:Q100", "met", "wikidata:Q101")])
        first, few = queue(s, f"ties:{PIO}"), queue(s, "ties:wikidata")
        assert len(first) == 50 and len(few) == 2, (len(first), len(few))
        rows = {t["id"]: t for t in s.summary([])["ties"]}
        shared = next(t for t in rows.values() if t["sources"] == ["wikidata"] and t["others"])
        assert shared["others"][0]["kind"] == "taught" and shared["others"][0]["sources"] == [PIO]
        assert rows[first[0]]["evidence"][0]["locator"].endswith(" Book 1") and rows[first[0]]["status"] == "suggested"
        s.save({f"fact:{id_}": {"status": "accepted" if n else "rejected", "note": "x"} for n, id_ in enumerate(first[:20])})
        assert queue(s, f"ties:{PIO}") == first[20:], "the same fifty"
        said = next(x for x in s.summary([])["overview"]["ties"] if x["source"] == PIO)
        assert said == {"source": PIO, "all": 60, "sample": 50, "checked": 20, "right": 19}
        assert next(t for t in s.summary([])["ties"] if t["id"] == first[0])["status"] == "rejected"
        s.save({f"fact:{first[0]}": {"undo": True}})
        assert queue(s, f"ties:{PIO}") == [first[0], *first[20:]]


NICK = "wikidata:Q1"
FAST = topic(1, "Fasting", "why we fast", headings=["lcsh:Fasting"], title_words=["ieiunio"])
MAN = topic(2, "Incarnation", "God become a man", headings=["wikidata:Q5"], title_words=["incarnatione"])


def books(folder, lines=(FAST, MAN), **decisions):
    """Two books of Nicholas with one title, one about fasting, a page, and a book by somebody we lack."""
    records = [work(7, "On the Incarnation", NICK, subjects=["wikidata:Q5"]), work(8, "De incarnatione", NICK, names=[["On the Incarnation", "en"]]), work(9, "On Fasting", NICK),
               work(10, "Poems", "wikidata:Q555"), text_page(3, "The Way of a Pilgrim"), text_page(4, "Devil"),
               holding(1, "De ieiunio", "wikidata:Q100", "n5", "Fasting"), holding(2, "Letters", "wikidata:Q100", "n5"),
               person("wikidata:Q100", "Arius", roles=[{"role": "writer"}]), person("orthodoxwiki:9", "Vladimir", roles=[{"role": "writer"}])]
    s = site(folder, records=records, **decisions)
    s.topics_path = os.path.join(folder, "topics.jsonl")
    write_topics(s, lines)
    s.questions_path = os.path.join(folder, "questions.jsonl")
    with open(s.questions_path, "w", encoding="utf-8") as fh:
        fh.writelines(json.dumps({"question": q, "topics": [t], "books": [b], "approved": False, "held_out": held}) + "\n" for q, t, b, held in (
            ("Why we fast?", "Fasting", "wikidata:Q9", False), ("A secret?", "Incarnation", "wikidata:Q7", True)))
    return s


def write_topics(s, lines):
    with open(s.topics_path, "w", encoding="utf-8") as fh:
        fh.writelines(json.dumps(t) + "\n" for t in lines)


def approve(*lines):
    return {f"topic:{t['id']}": {"status": "approved", "says": digest(t)} for t in lines}


def work_id(s, title):
    return next(w["id"] for w in s.summary([])["works"] if w["title"] == title)


def topics_of(s, title):
    return {t["topic"]: (t["status"], t["depth"]) for w in s.summary([])["works"] if w["title"] == title for t in w["topics"]}


def test_topics():
    with tempfile.TemporaryDirectory() as d:
        s = books(d)
        assert queue(s, "topics") == ["t000001", "t000002"] and not queue(s, "work_topics")
        rows = {t["id"]: t for t in s.summary([])["topics"]}
        assert (rows["t000001"]["state"], rows["t000001"]["books"], rows["t000001"]["suggested"]) == ("undecided", 1, 1), "before anybody approves it"
        assert rows["t000001"]["wordings"] == ["why we fast"] and rows["t000001"]["says"] == digest(FAST)
        refused(s, {"topic:t000001": {"status": "approved", "says": "0" * 12}}, "changed since you opened")
        refused(s, {"topic:t000099": {"status": "approved", "says": "0" * 12}}, "changed since you opened")
        s.save({**approve(FAST), "topic:t000002": {"status": "rejected", "says": digest(MAN)}})
        assert not queue(s, "topics") and topics_of(s, "On Fasting") == {"t000001": ("suggested", None)}
        assert not topics_of(s, "On the Incarnation")
        write_topics(s, [{**FAST, "wordings": ["keep a fast"]}, MAN])
        assert queue(s, "topics") == ["t000001"] and not topics_of(s, "On Fasting"), "changed, so asked again"
        assert next(t for t in s.summary([])["topics"] if t["id"] == "t000001")["state"] == "changed"


def test_what_a_book_is_about():
    with tempfile.TemporaryDirectory() as d:
        s = books(d, **approve(FAST, MAN))
        fast, man = work_id(s, "On Fasting"), work_id(s, "De incarnatione")
        # Topics a question is about come first.
        assert queue(s, "work_topics") == [f"work_topic:{fast}:t000001", f"work_topic:{man}:t000002"]
        key = f"fact:work_topic:{fast}:t000001"

        def by_hand(work, topic, depth=None, **more):
            r = {"record": "work_topic", "work": work, "topic": topic, "evidence": [
                {"source": "decisions", "locator": f"fact:work_topic:{work}:{topic}", "retrieved": "2027-01-01"}], **more}
            return {**r, "depth": depth} if depth else r
        for depth in ("main", "part"):
            s.save({key: {"record": by_hand(fast, "t000001", depth, note="Checked")}})
            assert topics_of(s, "On Fasting") == {"t000001": ("accepted", depth)} and key[5:] not in queue(s, "work_topics")
        s.save({key: {"undo": True}})
        assert key[5:] in queue(s, "work_topics")
        s.save({key: {"status": "rejected", "note": "Checked: not about this"}})
        assert topics_of(s, "On Fasting")["t000001"][0] == "rejected" and key[5:] not in queue(s, "work_topics")
        # By hand: with a source, or saying why.
        try:
            s.save({}, [by_hand(fast, "t000002")])
        except ValueError as exc:
            assert "remark" in str(exc)
        else:
            raise AssertionError("no source and no remark")
        s.save({}, [by_hand(fast, "t000002", note="Its second half.")])
        assert topics_of(s, "On Fasting")["t000002"] == ("accepted", None)
        s.save({}, [{"record": "work_level", "work": fast, "level": "first", "note": "Short and plain.", "evidence": by_hand(fast, "t000002")["evidence"]}])
        assert next(w for w in s.summary([])["works"] if w["id"] == fast)["level"] == "first"
        page = s.work(fast)
        assert {(f["record"], f["says"]) for f in page["facts"]} >= {
            ("authorship", "On Fasting · author"), ("work_topic", "Incarnation"), ("work_topic", "Fasting"), ("work_level", "first")}
        assert page["id"] == fast and s.work("w000999") is None
        # What was said of a book goes with it when it is joined to another.
        s.save({f"fact:work_topic:{man}:t000001": {"record": by_hand(man, "t000001", "main", note="A chapter.")}})
        other = work_id(s, "On the Incarnation")
        s.save({"work:wikidata:Q8": {"is": other}})
        assert topics_of(s, "On the Incarnation")["t000001"] == ("accepted", "main") and not queue(s, "unused")
        assert s.work(man)["id"] == other, "the old address still leads there"


def test_which_books():
    with tempfile.TemporaryDirectory() as d:
        s = books(d)
        a, b = work_id(s, "On the Incarnation"), work_id(s, "De incarnatione")
        assert queue(s, "works") == [f"{a}={b}", "orthodoxwiki:4", "wikidata:Q10", "orthodoxwiki:3"], queue(s, "works")
        rows = {x["id"]: x for x in s.summary([])["shelf"]}
        assert rows[f"{a}={b}"]["key"] == "work:wikidata:Q8" and rows["wikidata:Q10"]["stranger"]
        s.save({"work:orthodoxwiki:3": {"new": True}, "work:orthodoxwiki:4": {"nobook": True}, "work:wikidata:Q10": {"nobook": True}})
        assert queue(s, "works") == [f"{a}={b}"] and work_id(s, "The Way of a Pilgrim")
        rows = {x["id"]: x for x in s.summary([])["shelf"]}
        assert rows["orthodoxwiki:4"]["decision"] == {"nobook": True}, "still there to undo"
        s.save({"work:orthodoxwiki:4": {"undo": True}})
        assert "orthodoxwiki:4" in queue(s, "works")
        s.save({"work:wikidata:Q8": {"new": True}})
        assert f"{a}={b}" not in queue(s, "works") and work_id(s, "De incarnatione") == b, "two books"
        s.save({"work:wikidata:Q8": {"is": a}})
        assert [w["title"] for w in s.summary([])["works"]].count("De incarnatione") == 0
        s.save({"work:wikidata:Q8": {"undo": True}})
        assert work_id(s, "De incarnatione") == b and f"{a}={b}" in queue(s, "works")
        refused(s, {"work:wikidata:Q999": {"nobook": True}}, "matches nothing")


def test_writers():
    with tempfile.TemporaryDirectory() as d:
        s = books(d)
        arius = id_of(s, "Arius")
        s.save({"person:orthodoxwiki:9": {"new": True}})
        vladimir = id_of(s, "Vladimir")
        assert queue(s, "writers") == [vladimir], "Arius has an item and a book"
        assert {w["title"] for w in s.summary([])["works"] if arius in [a["person"] for a in w["by"]]} == {"De ieiunio", "Letters"}
        s.save({"person:orthodoxwiki:9": {"new": True, "wikidata": "Q777"}})
        assert s.current().qid[id_of(s, "Vladimir")] == "Q777"
        o = s.summary([])["overview"]["books"]
        assert (o["works"], o["authors"][0][1], o["score"]["of"], o["score"]["passed"], o["score"]["approved"]) == (5, 3, 1, 0, 0)
        assert o["gender"] == {"unknown": 2} and o["without"] == ["t000001", "t000002"] and o["held_out"] == {"passed": 0, "of": 1}
        assert "A secret?" not in json.dumps(s.summary([]))


def test_damaged_questions():
    """They say so on the front page, and everything else goes on."""
    with tempfile.TemporaryDirectory() as d:
        s = books(d, **approve(FAST, MAN))
        assert s.summary([])["overview"]["books"]["damaged"] is None
        with open(s.questions_path, "a", encoding="utf-8") as fh:
            fh.write('{"question": "Half a li')
        got = s.summary([])
        assert "questions.jsonl, line 3: " in got["overview"]["books"]["damaged"] and queue(s, "work_topics") and not got["error"]
        s.save({f"topic:{FAST['id']}": {"undo": True}})
        with open(s.questions_path, encoding="utf-8") as fh:
            whole = fh.readlines()[:2]
        with open(s.questions_path, "w", encoding="utf-8") as fh:
            fh.writelines(whole)
        assert s.summary([])["overview"]["books"]["damaged"] is None
        write_topics(s, [MAN])
        assert "no topic 'Fasting'" in s.summary([])["overview"]["books"]["damaged"]


def test_where_to_read():
    with tempfile.TemporaryDirectory() as d:
        at = "https://ccel.org/"
        rows = [reading("wikidata:Q9", "On <Fasts>", at + "a"), reading("wikidata:Q9", "On Fasting", at + "b"), reading("wikidata:Q7", "Of the Word", at + "c")]
        s = site(d, records=[work(9, "On Fasting", NICK), work(7, "On the Incarnation", NICK), *rows])
        fast, man = work_id(s, "On Fasting"), work_id(s, "On the Incarnation")
        asked = f"edition:{fast}:{at}a"
        assert queue(s, "read") == [asked, f"edition:{man}:{at}c"]
        assert s.summary([])["overview"]["books"]["read"] == 1
        row = next(x for x in s.summary([])["reads"] if x["id"] == asked)
        assert row["title"] == "On <Fasts>" and row["read_at"] == at + "a" and row["rights"] == "public_domain"
        s.save({f"fact:{asked}": {"status": "rejected", "note": "Checked: another work"}, f"fact:edition:{man}:{at}c": {"status": "accepted", "note": "Checked: the same work"}})
        assert not queue(s, "read") and s.summary([])["overview"]["books"]["read"] == 2
        s.save({f"fact:{asked}": {"undo": True}})
        assert queue(s, "read") == [asked]


def test_books_only_open_library_has():
    with tempfile.TemporaryDirectory() as d:
        s = site(d, records=[work(9, "On Fasting", NICK), open_book(3, "The Light of <Day>", NICK), open_book(4, "The Way of Peace", NICK)])
        nicholas = id_of(s, "Nicholas")

        def more():
            return [b["title"] for b in s.current().saint(nicholas)["more_books"]]
        assert more() == ["The Light of <Day>", "The Way of Peace"] and not any(s.current().saint(x)["more_books"] for x in s.current().saints if x != nicholas)
        ref = s.current().saint(nicholas)["more_books"][0]["ref"]
        s.save({f"work:{ref}": {"new": True}})
        assert more() == ["The Way of Peace"] and work_id(s, "The Light of <Day>")
        s.save({f"work:{ref}": {"undo": True}})
        s.save({f"work:{ref}": {"nobook": True}})
        assert more() == ["The Way of Peace"]
        row = next(x for x in s.summary([])["shelf"] if x["id"] == ref)
        assert row["title"] == "The Light of <Day>" and row["url"] == "https://openlibrary.org/works/OL3W", "where to take it back"


def test_sample_of_books():
    with tempfile.TemporaryDirectory() as d:
        s = books(d, **approve(FAST, MAN))
        fast = f"authorship:{work_id(s, 'On Fasting')}:{id_of(s, 'Nicholas')}"
        assert len(queue(s, "works:wikidata")) == 3 and len(queue(s, "works:loc.gov")) == 2
        s.save({f"fact:{fast}": {"status": "accepted", "note": "Checked: theirs"}})
        assert fast not in queue(s, "works:wikidata")
        said = next(x for x in s.summary([])["overview"]["books"]["samples"] if x["source"] == "wikidata")
        assert said == {"source": "wikidata", "all": 3, "sample": 3, "checked": 1, "right": 1}


def test_without_a_feast_day():
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        saints, claims, bios, icons, _ = s.data
        names = {"Q20": "Abel", "Q21": "Bede", "Q22": "Cosmas", "Q23": "David", "Q24": "Not in the app"}
        saints = saints + [{"id": n, "canonical_name": name, "qid": qid, "merged_into": None, "alt_names": [], "feast_day": [], "description": None, "bio_text": None}
                           for n, (qid, name) in enumerate(names.items(), 20)]

        def claim(row, field, value):
            return {"saint_id": row, "claimed_as": names[f"Q{row}"], "field": field, "value": value,
                    "source": "wikipedia", "observed_at": "2026-12-20 10:00:00"}
        said = {"day": "05-05", "page": "https://page", "says": "His feast day is May 5."}
        claims = claims + [claim(21, "stated_feast", json.dumps(said)), claim(22, "feast_day", "06-06"),
                           claim(23, "feast_day", "07-07")]
        curation.append(s.decisions_path, {"feast:Q23": {"remove": ["07-07"]}, **{
            f"saint:{q}": {"status": "approved", "name": names[q]} for q in ("Q20", "Q21", "Q22", "Q23")}})
        s.feed(saints, claims, bios, icons)
        abel, bede, david = (id_of(s, names[q]) for q in ("Q20", "Q21", "Q23"))
        assert queue(s, "no-feast") == [bede, abel, david], "one with a day to accept comes first"
        assert s.saint(bede)["stated"] == [said] and not s.saint(abel)["stated"]

        s.save({"feast:Q21": {"days": ["05-05"], "note": "His feast day is May 5. https://page"}})
        s.save({"nofeast:Q20": {"reason": "no_day_known"}})
        assert queue(s, "no-feast") == [david]
        assert s.saint(abel)["decided"]["nofeast"]["reason"] == "no_day_known"
        s.feed(saints, claims + [claim(20, "feast_day", "08-08")], bios, icons)
        assert queue(s, "no-feast") == [david] and not queue(s, "unused"), "a day found later does no harm"
        s.save({"nofeast:Q20": {"undo": True}})
        assert queue(s, "no-feast") == [david]


def serving(items, s, **more):
    """(call(method, url, body, **headers) -> (status, reply), the server)"""
    server = make_server(items, s.decisions_path, 0, site=s, **more)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def call(method, url, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", port)
        c.request(method, url, json.dumps(body) if body is not None else None, headers)
        r = c.getresponse()
        data = r.read()
        return r.status, json.loads(data) if r.getheader("Content-Type") == "application/json" else data
    return call, server


def test_undo_of_an_icon():
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        items = build_items([], [{**ICON, "id": 1}], [])
        call, server = serving(items, s)
        key = curation.icon_key(ICON["uri"])
        mark, check, none = f"checked:{key}", audit.icon_facts(ICON), {"undo": True}

        def decide(status, name="Icon"):
            code, reply = call("POST", "/decide", {"key": key, "status": status, "name": name, "saints": [], "check": check})
            assert code == 200 and all(now()[k] == v for k, v in reply["saved"].items())
            return reply

        def now():
            return curation.load(s.decisions_path)

        def undo(reply, check=check):
            return call("POST", "/decide", {"undo": reply["before"], "expect": reply["saved"], "check": check})

        def cannot(reply, why, check=check):
            old = now()
            code, said = undo(reply, check)
            assert code == 400 and why in said["error"] and now() == old, said
        first = decide("approved")
        assert first["before"] == {key: none, mark: none} and first["saved"].keys() == {key, mark}
        assert undo(first)[0] == 200 and not {key, mark} & now().keys()
        assert undo(first)[0] == 200, "again, as the first reply may have got lost"

        decide("approved")
        was, second = now(), decide("rejected")
        assert second["before"] == {key: was[key]}
        assert undo(second) == (200, {"before": second["saved"], "saved": second["before"]}) and now() == was

        named = decide("approved", "Another name")
        assert undo(named)[0] == 200 and now() == was, "its sign-off still fits"

        # Approved before the sign-off existed: undo brings back no more than that.
        curation.append(s.decisions_path, {mark: none})
        was, out = now(), decide("rejected")
        cannot(out, "changed since", check={})
        assert undo(out)[0] == 200 and now() == was

        # Answered again on the other page.
        out = decide("rejected")
        curation.append(s.decisions_path, {key: {"status": "rejected", "name": "Elsewhere"}})
        cannot(out, "answered again elsewhere")

        # A sign-off of what the icon said then isn't one of what it says now.
        old = {"facts": {**check, "license": "0" * 12}, "on": "2026-12-01"}
        curation.append(s.decisions_path, {key: {"status": "approved", "name": "Icon", "saints": []}, mark: old})
        again = decide("approved", "B")
        assert again["before"][mark] == old
        assert undo(again)[0] == 200 and now()[key]["name"] == "Icon" and mark not in now()
        assert undo(again)[0] == 200, "the same after a lost reply"

        # Whom it showed can't be shown any more.
        curation.append(s.decisions_path, {key: {"status": "approved", "name": "Icon", "saints": ["saint:Q1"]}})
        cannot(decide("rejected"), "unknown saint")
        for bad in ({"undo": {"saint:Q1": none}}, {"undo": {}}, {"undo": []}, {"undo": {key: none, "name:s000001": none}},
                    {"undo": {key: none, "checked:icon:000000000000": none}}, {"undo": {key: {"status": "maybe"}}}):
            assert call("POST", "/decide", {"expect": {}, "check": check, **bad})[0] == 400, bad
        server.shutdown()
        server.server_close()

        # An icon that is gone, or that its license holds back now.
        call, server = serving([], s)
        curation.append(s.decisions_path, {key: {"status": "rejected", "name": "Icon"}})
        yes = {key: {"status": "approved", "name": "Icon", "saints": []}}
        assert call("POST", "/decide", {"undo": yes, "expect": {}, "check": check})[0] == 400
        assert call("POST", "/decide", {"undo": {key: none}, "expect": {}, "check": check})[0] == 200
        server.shutdown()
        server.server_close()


def test_undo_during_a_run():
    """A run reads the decisions when it starts, so it may carry out what is being taken back."""
    pionius = "Holy Martyr Pionius (250)"
    same, apart = pair("Q1", pionius), pair("Q1", pionius, "different")
    back = {k: {"undo": True} for k in same}
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        running, go_on, fails = threading.Event(), threading.Event(), []

        def apply():
            running.set()
            go_on.wait(10)
            if fails:
                raise RuntimeError("the database went away")
            return [], "done"
        call, server = serving([], s, apply=apply, merge=lambda join, split: [])

        def during(check):
            running.clear()
            go_on.clear()
            codes = []
            run = threading.Thread(target=lambda: codes.append(call("POST", "/apply", {})[0]))
            run.start()
            assert running.wait(10)
            try:
                check()
            finally:
                go_on.set()
                run.join()
            return codes[0]

        def save(decisions):
            return call("POST", "/save", {"decisions": decisions})

        def no_way_back():
            for d in (back, apart):
                code, reply = save(d)
                assert code == 400 and "carried out" in reply["error"], reply
            assert curation.load(s.decisions_path)[next(iter(same))] == same[next(iter(same))]

        def others():
            assert save(same)[0] == save({f"name:{id_of(s, 'Nicholas')}": {"name": "N"}})[0] == 200, "other answers don't wait"
            no_way_back()
        assert during(others) == 200
        assert save(back)[0] == 200, "it joined nobody"
        save(same)
        fails.append(1)
        logging.disable(logging.CRITICAL)
        assert during(lambda: None) == 500
        logging.disable(logging.NOTSET)
        no_way_back()                           # nobody knows how far it got
        fails.clear()
        assert during(lambda: None) == 200 and save(back)[0] == 200
        server.shutdown()
        server.server_close()


def test_server():
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        items = build_items([], [{**ICON, "id": 1}], [])
        merged = []

        def merge(join, split):
            merged.append((join, split))
            return items
        call, server = serving(items, s, merge=merge)

        for page in ("/", "/approve"):
            status, body = call("GET", page)
            assert status == 200 and b'<nav' in body
        assert b"class Outbox" in call("GET", "/audit_queue.js")[1] and b"function pairPage" in call("GET", "/audit_pages.js")[1]
        for other in ("/audit.py", "/audit.html", "/decisions.jsonl"):
            assert call("GET", other)[0] == 404, other
        # The approval page has its own copy of the bar: it must offer every page.
        links = re.findall(r'\["(\w*)", "([\w ]+)"\]', re.search(
            r"const NAV = (.*);", call("GET", "/")[1].decode())[1])
        assert len(links) > 5
        for page, title in links:
            assert f'<a href="/#/{page}">{title}</a>' in call("GET", "/approve")[1].decode(), title
        assert call("GET", "/history")[1][0]["when"] == "", "not in git"

        key, nativity = curation.icon_key(ICON["uri"]), _entry_id("Nativity of Christ")
        approve = {"key": key, "status": "approved", "name": "Icon", "saints": [], "check": audit.icon_facts(ICON)}

        def saved():
            return {k: v for k, v in curation.load(s.decisions_path)[key].items() if k not in ("status", "name")}
        assert call("POST", "/decide", approve)[0] == 200 and queue(s, "icons-nobody") == [key]
        assert call("POST", "/decide", {**approve, "feasts": [nativity]})[0] == 200
        assert saved() == {"saints": [], "feasts": [nativity]} and not queue(s, "icons-nobody")
        row = next(i for i in s.summary([])["icons"] if i["key"] == key)
        assert row["feasts"] == [nativity] and not row["nobody"]
        assert call("POST", "/decide", approve)[0] == 200 and saved()["feasts"] == [nativity], "the other page knows no feasts"
        assert call("POST", "/decide", {**approve, "feasts": [nativity], "nobody": True})[0] == 400
        assert call("POST", "/decide", {**approve, "feasts": [], "nobody": True})[0] == 200
        assert saved() == {"saints": [], "nobody": True} and not queue(s, "icons-nobody")
        assert call("POST", "/decide", {**approve, "feasts": [], "nobody": False})[0] == 200
        assert saved() == {"saints": []} and queue(s, "icons-nobody") == [key]
        gone = {**approve, "feasts": ["c-0123456789ab"]}
        assert call("POST", "/decide", gone)[0] == 200
        assert queue(s, "icons-lost") == [key] and not queue(s, "unused")
        status, seen = call("GET", "/insights")
        assert status == 200 and set(seen) == {"findings", "centuries", "reliability"} and "rests:orthocal.info" in [f["id"] for f in seen["findings"]]
        assert call("GET", "/facts")[1] and call("GET", "/lists")[1]["church"]
        sid = id_of(s, "Undecided")
        name = {"decisions": {f"name:{sid}": {"name": "Zoë <b>"}}}
        assert call("POST", "/save", name, Origin="http://evil.example")[0] == 403
        for bad in ({}, [], {"decisions": []}, {"decisions": {"name:x": 1}}):
            assert call("POST", "/save", bad)[0] == 400, bad
        assert call("POST", "/save", name) == (200, {"before": {f"name:{sid}": {"undo": True}}, "saved": name["decisions"]})
        assert call("POST", "/save", {**name, "again": True}) == (200, {"before": {f"name:{sid}": None}, "saved": name["decisions"]})
        assert call("POST", "/save", {"decisions": {f"name:{sid}": {"undo": True}}, "expect": {f"name:{sid}": {"name": "Z"}}})[0] == 400
        assert call("GET", f"/saint/{sid}")[1]["name"] == "Zoë <b>"
        assert call("GET", "/saint/s000500")[0] == 404
        status, found = call("GET", f"/saints/{sid},s000500,{id_of(s, 'Boris')}")
        assert status == 200 and [x["id"] for x in found] == [sid, id_of(s, "Boris")] and found[0]["check"]
        assert call("GET", "/saints/" + ",".join([sid] * 20))[0] == 200
        assert call("GET", "/saints/" + ",".join([sid] * 21))[0] == 400

        nicholas = id_of(s, "Nicholas")
        join = {"main": nicholas, "others": [id_of(s, "Pionius")]}
        assert call("POST", "/join", join, Origin="http://evil.example")[0] == 403
        assert call("POST", "/join", {**join, "others": [nicholas]})[0] == 400 and not merged
        assert call("POST", "/join", join)[0] == 200
        assert merged == [([("Holy Martyr Pionius (250)", 1)], [])]
        assert call("POST", "/combine", {"keep": "x", "others": ["y"]})[0] == 400
        assert call("POST", "/move", {"fact": "x", "to": nicholas})[0] == 400
        fact = f"name:{nicholas}:Nikolaos"
        assert call("POST", "/move", {"fact": fact, "to": sid}) == (200, {
            "before": {f"fact:{fact}": {"undo": True}}, "saved": {f"fact:{fact}": {"moved_to": sid}}})

        icon = {"key": items[0]["key"], "status": "approved", "name": "Icon", "saints": [], "check": items[0]["check"]}
        assert call("POST", "/decide", {**icon, "check": {}})[0] == 400
        assert call("POST", "/decide", icon)[0] == 200
        assert call("GET", "/audit")[1]["icons"][0]["state"] == "checked", "approving signs it off"
        with open(s.decisions_path, "a", encoding="utf-8") as fh:
            fh.write('{"key": "sai')
        for url in ("/audit", "/data"):
            status, reply = call("GET", url)
            assert status == 500 and "line " in reply["error"]
        status, reply = call("POST", "/save", name)
        assert status == 500 and "line " in reply["error"], "400 would say that the answer is wrong"
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("ok")
