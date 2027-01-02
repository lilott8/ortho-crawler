"""Self-check for the suggestions and questions the review site works out. Offline.
Run: ./.venv/bin/python test_insights.py
"""

from __future__ import annotations

import tempfile

import curation
import insights
from dataset import fact_key
from dataset_build import _entry_id
from test_audit import id_of, queue, site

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
        assert x["agree"][right] == [] and x["still"][right] == towns and len(towns) == 2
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


if __name__ == "__main__":
    test_entries()
    test_importance()
    test_pairs()
    test_disputes()
    print("ok")
