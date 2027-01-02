"""Self-check for the suggestions and questions the review site works out. Offline.
Run: ./.venv/bin/python -m tests.test_insights
"""

from __future__ import annotations

import json
import tempfile

from ortho.review import curation
from ortho.review import insights
from ortho.dataset.dataset import fact_key
from ortho.dataset.dataset_build import _entry_id
from tests.test_audit import FAST, MAN, approve, books, id_of, queue, site
from tests.test_people import OW, person, tie
from tests.test_works import work

BAPTIST, MARY, EUTHYMIUS = ("John the Baptist", "Q20"), ("Mary, mother of Jesus", "Q21"), ("Euthymius the Great", "Q22")
SEEN = [{"source": "oca.org", "locator": "https://x", "retrieved": "2026-12-30"}]


def with_saints(folder, saints=(), entries=(), names=(), events=(), **decisions):
    """The example, and ``saints`` (name, Wikidata id, feast days), calendar ``entries`` (title, day, source),
    other ``names`` (of whom, name) and ``events`` (of whom, its JSON)."""
    s = site(folder, **decisions)
    rows, claims, bios, icons, records = s.data
    ids = {}

    def row(name, qid=None, days=()):
        ids[name] = max(r["id"] for r in rows) + 1
        rows.append({"id": ids[name], "canonical_name": name, "qid": qid, "merged_into": None, "alt_names": [n for w, n in names if w == name],
                     "feast_day": list(days), "description": None, "bio_text": None})

    def claim(name, field, value, source):
        claims.append({"saint_id": ids[name], "claimed_as": name, "field": field, "value": value, "source": source,
                       "observed_at": "2026-12-20 10:00:00"})
    for name, qid, *days in saints:
        row(name, qid, days)
        for day in days:
            claim(name, "feast_day", day, "wikipedia")
    for title, day, source in entries:
        row(title, None, [day])
        claim(title, "feast_day", day, source)
    for who, name in names:
        claim(who, "alt_names", name, "wikidata")
    for who, event in events:
        claim(who, "life_event", event, "wikidata")
    s.feed(rows, claims, bios, icons, records)
    return s


def entries_of(s):
    return {e["title"]: e for e in s.summary([])["entries"]}


def test_entries():
    titles = ["Beheading of St John the Baptist", "Dormition of the Most Holy Theotokos", "Translation of the relics of Saint Nicholas the Wonderworker of Myra in Lycia",
              "Synaxis of Saint John the Baptist and the Most Holy Theotokos", "Conception by St Anna of the Theotokos",
              "Repose of Saint Euthymius the Elder of Saint John the Baptist Monastery",
              "Repose of Zachariah and Elizabeth, parents of Saint John the Baptist", "Glorification of Martyr John, Abbot of the Zedazeni Monastery",
              "Commemoration of Tabitha, raised from the dead by Saint John the Baptist"]
    with tempfile.TemporaryDirectory() as d:
        s = with_saints(d, [(*BAPTIST, "08-29"), (*MARY, "08-15"), (*EUTHYMIUS, "01-20"), ("Anna", "Q23")], [(t, "08-29", "orthocal_slavic") for t in titles],
                        [("Mary, mother of Jesus", "Mother of God"), ("Anna", "Anna, Mother of the Theotokos")])
        john, mary, nicholas = id_of(s, "John the Baptist"), id_of(s, "Mary"), id_of(s, "Nicholas")
        e = entries_of(s)
        leads = {t: e[t]["leads"] for t in titles}
        assert leads[titles[0]] == [john] and not e[titles[0]]["several"]
        assert leads[titles[1]] == [mary], "the calendars call her Theotokos"
        assert leads[titles[2]] == [nicholas] and s.current().saints[nicholas]["sainthood"] == "confirmed"
        assert set(leads[titles[3]]) == {john, mary} and e[titles[3]]["several"]
        assert e[titles[4]]["several"], "two people without an and"
        assert john not in leads[titles[5]], "a monastery's name"
        assert john not in leads[titles[6]] and e[titles[6]]["several"], "only their son"
        assert leads[titles[7]] == [], "a first name and a day were wrong more often than right"
        assert leads[titles[8]] == [], "what somebody did for another"

        likely = queue(s, "likely")
        assert likely.index(_entry_id(titles[0])) < likely.index(_entry_id(titles[2])), "who could be confirmed comes first"
        assert likely.index(_entry_id(titles[1])) < likely.index(_entry_id(titles[3])), "one of Mary's own before one she shares"
        assert _entry_id(titles[7]) in queue(s, "unlinked") and not set(likely) & set(queue(s, "unlinked"))

        s.save({f"entry:{titles[0]}": {"saints": [john], "occasion": "repose"}})
        assert s.current().saints[john]["sainthood"] == "confirmed" and _entry_id(titles[0]) not in queue(s, "likely")
        assert entries_of(s)[titles[0]]["leads"] == [john], "still there to change the answer"


def test_importance():
    with tempfile.TemporaryDirectory() as d:
        s = with_saints(d, [BAPTIST, EUTHYMIUS, ("John the Baptistery", "Q24")])
        rows, claims, bios, icons, records = s.data
        bios.append({"id": next(r["id"] for r in rows if r["qid"] == "Q22"), "bio_license": "CC-BY-SA-4.0", "bio_attribution": bios[0]["bio_attribution"],
                     "bio_text": "He loved John the Baptist. John the Baptist, and Euthymius the Great."})
        s.feed(rows, claims, bios, icons, records)
        m = s.current()
        assert m.importance[id_of(s, "John the Baptist")] == (0, 1, 0), "a life counts once"
        assert m.importance[id_of(s, "Euthymius")] == (0, 0, 0), "his own doesn't"
        assert insights.weight((2, 3, 400)) == 15


def pairs_of(s, asked=()):
    return {tuple(sorted(x["name"] for x in p["sides"])) for p in s.summary(list(asked))["pairs"]}


def test_pairs():
    people = [("Alexius of Rome", "Q30", "03-17"), ("Cyril of Thessalonica", "Q31", "05-11"), ("Saint Olga", "Q33", "07-11")]
    alexius = ("Alexius of Rome", "Ven. Alexius the Man of God")
    kept = [(alexius[1], "03-17", "orthocal_slavic"), ("Cyril and Methodius", "05-11", "orthocal_slavic"), ("Alexius of Kiev", "03-18", "orthocal_slavic")]
    with tempfile.TemporaryDirectory() as d:
        s = with_saints(d, people, kept)
        assert pairs_of(s) == {alexius}, "not a group and one of it, nor another day"
        p, = s.summary([])["pairs"]
        assert p["pair"] == ["Q30", alexius[1]] and p["id"] == curation.pair_key(*p["pair"]) and queue(s, "pairs") == [p["id"]]
        assert p["sides"][0]["id"] == id_of(s, "Alexius of Rome") and p["sides"][1]["churches"] == ["slavic_tradition"] and "03-17" in p["why"]

        # What the import is unsure of comes first, each pair once, and neither once it is decided.
        unsure = [{"sides": [{"name": b}, {"name": a}], "why": "Asked."} for a, b in (alexius, ("Saint Olga", "Undecided"), ("Saint Olga", alexius[1]))]
        got = s.summary(unsure)["pairs"]
        assert [x["why"] for x in got] == ["Asked.", "Asked."], "two Wikidata ids are never asked"
        same = {"status": "same", "pair": p["pair"]}
        s.save({p["id"]: same})
        assert not pairs_of(s, unsure), "Olga can't be Alexius' other name any more: both have a Wikidata id"
        s.save({p["id"]: {**same, "status": "different"}})
        assert pairs_of(s, unsure) == {("Saint Olga", alexius[1])}

    with tempfile.TemporaryDirectory() as d:
        s = with_saints(d, [("George of Pisidia", "Q32", "04-07")], [("George of Mytilene", "04-07", "orthocal_slavic")])
        m, (rows, claims, *_) = s.current(), s.data
        assert insights.pair_leads(m, rows, claims) == [("George of Pisidia", "George of Mytilene")]
        apart = claims + [{**claims[-1], "claimed_as": name, "source": "oca"} for name in ("George of Pisidia", "George of Mytilene")]
        assert insights.pair_leads(m, rows, apart) == [], "oca.org names both on one day"


def asked_about(s):
    return {x["id"]: x for x in s.summary([])["disputes"]}


def test_disputes():
    events = [("John the Baptist", f'{{"kind": "{k}", "date": "{date}"}}') for k, date in (("birth", "0304"), ("birth", "0310"), ("repose", "0350"), ("repose", "0360"))]
    with tempfile.TemporaryDirectory() as d:
        s = with_saints(d, [BAPTIST], events=events)
        john = id_of(s, "John the Baptist")
        birth, repose = f"{john}:birth", f"{john}:repose"
        assert queue(s, "disputed") == [birth, repose] and [len(asked_about(s)[x]["facts"]) for x in (birth, repose)] == [2, 2]

        right, wrong = asked_about(s)[birth]["facts"]
        s.save({f"fact:{right['id']}": {"status": "accepted", "note": "x"}, f"fact:{wrong['id']}": {"status": "rejected", "note": "x"}})
        assert queue(s, "disputed") == [repose]
        left = {f"fact:{f['id']}": {"status": "disputed", "note": "x"} for f in asked_about(s)[repose]["facts"]}
        s.save(left)
        assert not queue(s, "disputed") and s.current().saints[john]["disputed"] == 2, "left as it is on purpose"

    # A date and a more exact one can both be right.
    with tempfile.TemporaryDirectory() as d:
        s = with_saints(d, [BAPTIST], events=[("John the Baptist", f'{{"kind": "birth", "date": "{date}"}}') for date in ("0304", "0304-05-01", "0310")])
        x, = asked_about(s).values()
        year, exact, other = (next(f["id"] for f in x["facts"] if f["date"] == date) for date in ("0304", "0304-05-01", "0310"))
        assert x["agree"] == {year: [exact], exact: [year], other: []} and not any(x["still"].values())
        s.save({f"fact:{f}": {"status": status, "note": "x"} for f, status in ((year, "accepted"), (exact, "accepted"), (other, "rejected"))})
        assert not queue(s, "disputed") and {fact_key(f): f["status"] for f in s.current().by["life_event"]}[exact] == "accepted"

    # A year says nothing about two places: they are asked again.
    with tempfile.TemporaryDirectory() as d:
        places = [f'{{"kind": "birth", "place": {{"wikidata": "Q{n}", "name": "Town {n}"}}}}' for n in (90, 91)]
        s = with_saints(d, [BAPTIST], events=[*events[:2], *(("John the Baptist", e) for e in places)])
        x, = asked_about(s).values()
        right, wrong = (next(f["id"] for f in x["facts"] if f.get("date") == date) for date in ("0304", "0310"))
        towns = [f["id"] for f in x["facts"] if f.get("place")]
        assert x["agree"][right] == [] and x["still"][right] == towns and len(towns) == 2 and not x["stays"][right]
        s.save({f"fact:{right}": {"status": "accepted", "note": "x"}, f"fact:{wrong}": {"status": "rejected", "note": "x"},
                **{f"fact:{f}": {"undo": True} for f in towns}})
        assert [f["id"] for f in asked_about(s)[x["id"]]["facts"]] == towns

    # One that somebody added, and that an import contradicts: both are asked, and it stays whole.
    with tempfile.TemporaryDirectory() as d:
        s = with_saints(d, [BAPTIST], events=events[:1])
        own = {"record": "life_event", "person": id_of(s, "John the Baptist"), "kind": "birth", "date": "0290", "evidence": SEEN}
        key = f"fact:{fact_key(own)}"
        s.save({}, [own])
        x, = asked_about(s).values()
        assert {f["status"] for f in x["facts"]} == {"disputed", "accepted"} and x["rest"][fact_key(own)] == {"record": own}
        other = next(f["id"] for f in x["facts"] if f["id"] != fact_key(own))
        s.save({key: {**x["rest"][fact_key(own)], "status": "rejected", "note": "x"}, f"fact:{other}": {"status": "accepted", "note": "x"}})
        assert s.current().decisions[key]["record"] == own and not queue(s, "disputed")
        said = {fact_key(f): (f["status"], f.get("note")) for f in s.current().by["life_event"]}
        assert said == {fact_key(own): ("rejected", "x"), other: ("accepted", "x")}
        try:
            s.save({key: {"record": own, "status": "maybe", "note": "x"}})
        except ValueError as exc:
            assert "status must be" in str(exc)
        else:
            raise AssertionError("no such status")


def test_picking_keeps_what_was_left_disputed():
    """Two dates added by hand that contradict each other, and a year that fits both: picking it says nothing about them."""
    for ruled in (True, False):
        with tempfile.TemporaryDirectory() as d:
            s = with_saints(d, [BAPTIST], events=[("John the Baptist", f'{{"kind": "birth", "date": "{date}"}}') for date in ("1500", "1600")])
            own = [{"record": "life_event", "person": id_of(s, "John the Baptist"), "kind": "birth", "date": date, "evidence": SEEN}
                   for date in ("1500-02-02", "1500-05-01")]
            ruling = {"status": "disputed", "note": "Checked: left as disputed"} if ruled else {}
            written = {f"fact:{fact_key(r)}": {"record": r, **ruling} for r in own}
            s.save(written)
            x, = asked_about(s).values()
            year, other = (next(f["id"] for f in x["facts"] if f["date"] == date) for date in ("1500", "1600"))
            mine = [fact_key(r) for r in own]
            assert not x["still"][year] and sorted(x["stays"][year]) == sorted(mine), x
            assert all(x["earlier"][f] == ruling and x["rest"][f]["record"] for f in mine)
            s.save({f"fact:{year}": {"status": "accepted", "note": "x"}, f"fact:{other}": {"status": "rejected", "note": "x"},
                    **{f"fact:{f}": {**x["rest"][f], **x["earlier"][f]} for f in x["stays"][year]}})
            now = {fact_key(f): f["status"] for f in s.current().by["life_event"]}
            assert {now[f] for f in mine} == {"disputed" if ruled else "accepted"} and now[year] == "accepted", now
            assert {k: s.current().decisions[k] for k in written} == written and not queue(s, "disputed")


def found(s):
    """{finding: {item: its note}}, and that each has the shape of a queue."""
    out = {}
    for f in s.insights()["findings"]:
        assert f["title"] and f["why"] and f["items"] and len(set(f["items"])) == len(f["items"]) and set(f["notes"]) <= set(f["items"]), f
        out[f["id"]] = {i: f["notes"].get(i) for i in f["items"]}
    return out


def test_what_matters():
    with tempfile.TemporaryDirectory() as d:
        s = with_saints(d, [BAPTIST, MARY, EUTHYMIUS])
        rows, claims, bios, icons, _ = s.data
        bios.append({"id": next(r["id"] for r in rows if r["qid"] == "Q22"), "bio_license": "CC-BY-SA-4.0", "bio_attribution": bios[0]["bio_attribution"],
                     "bio_text": "He loved John the Baptist."})
        modern = [person("wikidata:Q100", "Modern Writer", roles=[{"role": "writer"}]), *(person(f"wikidata:{qid}", name) for name, qid in (BAPTIST, EUTHYMIUS))]
        ties = [tie("wikidata", "wikidata:Q20", "met", f"wikidata:Q{n}") for n in (100, 22)]
        s.feed(rows, claims, bios, icons, [*modern, *ties])
        john, euthymius, writer = id_of(s, "John the Baptist"), id_of(s, "Euthymius"), id_of(s, "Modern Writer")
        assert s.current().saints[writer]["sainthood"] == "not_a_saint" and s.current().importance[writer][0] == 1
        assert found(s)["important"] == {john: "2 ties, named in 1 life; only a candidate, no life, no feast day",
                                         euthymius: "1 tie; only a candidate, no feast day"}, "not the writer, nor Mary, whom nothing names"
        assert list(found(s)["important"]) == [john, euthymius]

    # 60 who met John, 12 of them Mary too; Euthymius met John and wrote 30 books, of which 10 count.
    crowd = [(f"Somebody{n}", f"Q{n}") for n in range(200, 260)]
    with tempfile.TemporaryDirectory() as d:
        s = with_saints(d, [BAPTIST, MARY, EUTHYMIUS, *crowd])
        *data, _ = s.data
        s.feed(*data, [*(person(f"wikidata:{qid}", name) for name, qid in (BAPTIST, MARY, EUTHYMIUS, *crowd)),
                       *(tie("wikidata", "wikidata:Q20", "met", f"wikidata:{qid}") for _, qid in (EUTHYMIUS, *crowd)),
                       *(tie("wikidata", "wikidata:Q21", "met", f"wikidata:{qid}") for _, qid in crowd[:12]),
                       *(work(n, f"Book {n}", "wikidata:Q22") for n in range(500, 530))])
        john, mary, euthymius = (id_of(s, x[0]) for x in (BAPTIST, MARY, EUTHYMIUS))
        got = found(s)["important"]
        assert [s.current().importance[x] for x in (john, mary, euthymius)] == [(61, 0, 0), (12, 0, 0), (1, 0, 30)]
        assert len(got) == 50 and list(got)[:3] == [john, mary, euthymius] and "1 tie, 30 books;" in got[euthymius]


def test_what_to_trust():
    """The app and the data set, one source, and days that differ."""
    kept = [("Olga of Kiev", "07-11", "oca"), ("Alexius of Kiev", "03-18", "oca"), ("Alexius of Kiev", "03-18", "orthocal_greek"),
            ("Raphael of Brooklyn", "02-27", "orthocal_slavic"), ("Raphael of Brooklyn", "11-02", "orthocal_greek")]
    with tempfile.TemporaryDirectory() as d:
        s = with_saints(d, [BAPTIST, MARY], **{"saint:Q20": {"status": "approved", "name": "John the Baptist"}})
        rows, claims, *rest = s.data
        for n, name in enumerate(dict.fromkeys(x[0] for x in kept), 100):
            days = [(day, source) for who, day, source in kept if who == name]
            rows.append({"id": n, "canonical_name": name, "qid": None, "merged_into": None, "alt_names": [], "feast_day": sorted({x for x, _ in days}), "description": None, "bio_text": None})
            claims += [{"saint_id": n, "claimed_as": name, "field": "feast_day", "value": day, "source": source, "observed_at": "2026-12-20 10:00:00"} for day, source in days]
        s.feed(rows, claims, *rest)
        john, olga, alexius, raphael, nicholas = (id_of(s, x) for x in ("John the Baptist", "Olga", "Alexius", "Raphael", "Nicholas"))
        got = found(s)
        assert list(got["app"]) == [john], "not Nicholas, whom a church keeps, nor Mary, whom nobody approved"
        assert list(got["rests:oca.org"]) == [olga]
        assert raphael in got["rests:orthocal.info"] and not {olga, alexius} & set(got["rests:orthocal.info"])
        assert nicholas not in got["rests:orthocal.info"], "a person added a day"
        assert got["days"] == {raphael: "Greek tradition: Nov 2; Slavic tradition: Feb 27"}, "not Alexius, on one day in both"

        # The number is what the release loses.
        before, rests = set(s.current().next), {x: set(got[f"rests:{x}"]) for x in insights.CALENDARS}
        for source, lost in rests.items():
            s.save({f"source:{source}": {"may_release": "unknown", "show": False, "on": "2027-01-01"}})
            assert before - set(s.current().next) == lost
            assert f"rests:{source}" not in found(s), "nothing more to lose"
            s.save({f"source:{source}": {"undo": True}})


def test_what_lacks():
    with tempfile.TemporaryDirectory() as d:
        s = books(d)
        arius = id_of(s, "Arius")
        got = found(s)
        assert "women" not in got and "bare-topics" not in got, "nobody is known to be a woman, no topic is approved"
        assert got["unanswered"] == {"Why we fast?": "not approved by you yet; no topic found"}
        assert "A secret?" not in str(s.insights())
        *data, records = s.data
        s.feed(*data, [*records, person("wikidata:Q300", "Cassia", gender="female", roles=[{"role": "hymnographer"}]),
                       person("wikidata:Q301", "Macrina", gender="female", roles=[{"role": "teacher"}])])
        bare = {**MAN, "id": "t000003", "name": "Nothing", "headings": [], "title_words": [], "wordings": []}
        with open(s.topics_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(bare) + "\n")
        s.save(approve(FAST, bare))
        got = found(s)
        assert list(got["women"]) == [id_of(s, "Cassia")] and arius not in got["women"], "Macrina wrote nothing"
        assert list(got["bare-topics"]) == ["t000003"] and next(f["kind"] for f in s.insights()["findings"] if f["id"] == "bare-topics") == "topic"
        assert got["unanswered"] == {"Why we fast?": "not approved by you yet; finds Fasting"}, "the book it expects is only suggested"
        fasting = next(w for w in s.summary([])["works"] if w["title"] == "On Fasting")
        s.save({f"fact:work_topic:{fasting['id']}:{FAST['id']}": {"status": "accepted", "note": "x"}})
        assert "unanswered" not in found(s)


def test_centuries():
    assert [insights._century(x) for x in ("0304~", "03XX", "0300", "0301-05", "-0100", "-0099", "0000", "-01XX", "[0301..0350]")] == [4, 4, 3, 4, -2, -1, -1, -2, 4]
    assert [insights._century(x) for x in ("[0300..0450]", "[..0787]", "soon")] == [None] * 3

    def event(name, kind, date):
        return name, json.dumps({"kind": kind, "date": date})
    john, mary, euthymius = "John the Baptist", MARY[0], EUTHYMIUS[0]
    with tempfile.TemporaryDirectory() as d:
        s = with_saints(d, [BAPTIST, MARY, EUTHYMIUS], events=[event(john, "birth", "0304~"), event(john, "repose", "0410"),
                                                              event(mary, "birth", "[0300..0450]"), event(mary, "repose", "-0100"),
                                                              event(EUTHYMIUS[0], "birth", "0304"), event(EUTHYMIUS[0], "birth", "[0300..0450]")])
        assert insights.centuries(s.current()) == [{"century": -2, "saints": 0, "others": 1}, {"century": 4, "saints": 0, "others": 2}], "a vague date takes nothing from a clear one"
    with tempfile.TemporaryDirectory() as d:
        s = with_saints(d, [EUTHYMIUS, BAPTIST], [(euthymius + " of Melitene", "01-20", "orthocal_greek")],
                        events=[event(john, "birth", "0304"), event(john, "birth", "0504")])
        s.save({f"entry:{euthymius} of Melitene": {"saints": [id_of(s, EUTHYMIUS[0])], "occasion": "repose"}})
        own = {"record": "life_event", "person": id_of(s, EUTHYMIUS[0]), "kind": "repose", "date": "0473", "evidence": SEEN}
        s.save({}, [own])
        assert insights.centuries(s.current()) == [{"century": 5, "saints": 1, "others": 0}], "accounts a century or more apart say nothing"


def test_reliability():
    def of(s):
        return {r.pop("source"): r for r in s.insights()["reliability"]}
    with tempfile.TemporaryDirectory() as d:
        s = with_saints(d, [BAPTIST, MARY], [("Olga of Kiev", "07-11", "oca")], [(BAPTIST[0], x) for x in ("John Baptist", "The Forerunner", "Yahya", "Mother of God")],
                        [(BAPTIST[0], f'{{"kind": "birth", "date": "{x}"}}') for x in ("0304", "0310")])
        john, mary = id_of(s, BAPTIST[0]), id_of(s, MARY[0])
        assert of(s) == {"wikidata": {"accepted": 0, "rejected": 0, "disputed": 2}}, "nobody judged the rest, nor the days a person gave"
        name = {f["text"]: f"fact:{fact_key(f)}" for f in s.current().by["name"] if f["person"] == john}
        s.save({name["John Baptist"]: {"same_as": name["Yahya"][len("fact:"):]}, name["Mother of God"]: {"moved_to": mary}})
        assert of(s)["wikidata"] == {"accepted": 0, "rejected": 0, "disputed": 2}, "a rewording, and somebody else's, weren't wrong"
        s.save({name["Yahya"]: {"status": "accepted", "note": "x"}, name["The Forerunner"]: {"status": "rejected", "note": "x"}})
        assert of(s)["wikidata"] == {"accepted": 1, "rejected": 1, "disputed": 2}

        # Signing off accepts what is there, whatever its source. What somebody added says nothing of a source.
        olga = id_of(s, "Olga")
        s.save({}, [{"record": "name", "person": olga, "text": "Helga", "kind": "variant", "language": None, "evidence": SEEN}])
        assert "oca.org" not in of(s)
        s.save({f"checked:{olga}": {"facts": s.current().check_of(olga)}})
        assert of(s)["oca.org"] == {"accepted": 2, "rejected": 0, "disputed": 0}, "whom the entry means, and its day"

    # One fact that two sources give counts for both.
    with tempfile.TemporaryDirectory() as d:
        s = with_saints(d, [BAPTIST, MARY])
        *data, _ = s.data
        s.feed(*data, [*(person(f"wikidata:{qid}", name) for name, qid in (BAPTIST, MARY)), *(tie(x, "wikidata:Q20", "met", "wikidata:Q21") for x in ("wikidata", OW))])
        met, = s.current().by["link"]
        s.save({f"fact:{fact_key(met)}": {"status": "rejected", "note": "x"}})
        assert of(s) == {x: {"accepted": 0, "rejected": 1, "disputed": 0} for x in ("wikidata", OW)}


if __name__ == "__main__":
    test_entries()
    test_importance()
    test_pairs()
    test_disputes()
    test_what_matters()
    test_what_to_trust()
    test_what_lacks()
    test_centuries()
    test_reliability()
    print("ok")
