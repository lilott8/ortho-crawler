"""Self-check for turning source records into people and ties. Offline. Run: ./.venv/bin/python -m tests.test_people"""

from __future__ import annotations

import random

from ortho.dataset import dataset_sources
from ortho.people import people
from ortho.dataset.dataset import fact_key
from ortho.dataset.dataset_build import build
from tests.test_dataset_build import example, load
from tests.test_dataset import refuse
from ortho.review import curation

WD, PIO, OW = "wikidata", "patristic.io", "orthodoxwiki"


def rec(source, kind, value, locator=None):
    return {"source": source, "locator": locator or f"https://{source}/{value.get('ref') or value.get('from') or value.get('page')}", "kind": kind, "value": value,
            "license": "unknown" if source == PIO else "CC0-1.0", "attribution": source, "observed_at": "2027-01-01 10:00:00"}


def person(ref, name, *same, source=None, **more):
    return rec(source or ref.split(":")[0], "person", {"ref": ref, "same": list(same), "name": name, **more})


def tie(source, a, kind, b, **more):
    return rec(source, "link", {"from": a, "kind": kind, "to": b, **more}, f"https://{source}/{a}-{kind}-{b}")


def made(records, known=(), rows=None, **decisions):
    saints, claims, bios, given = example()
    b = build(rows or saints, claims, bios, {**given, **decisions}, list(known), (), records)
    load(b.records)
    return b


def who(b):
    return {r["name"]: r["id"] for r in b.records if r["record"] == "person" and not r.get("merged_into")}


def facts(b, kind):
    return {fact_key(r): r for r in b.records if r["record"] == kind}


NICHOLAS = "wikidata:Q1"
LIBANIUS = person("wikidata:Q100", "Libanius", gender="male", roles=[{"role": "teacher"}])


def test_by_id():
    b = made([LIBANIUS, person("patristic.io:nick", "Nick", NICHOLAS, roles=[{"role": "bishop", "office": "Bishop of Myra"}]),
              person("patristic.io:lib", "Libanios", "wikidata:Q100", names=["Libanius of Antioch"]),
              tie(PIO, "patristic.io:lib", "taught", "patristic.io:nick", cites=["Socrates 4.26", "Sozomen 6"], grade="tradition")])
    ids = who(b)
    nick, lib = ids["Nicholas of Myra"], ids["Libanius"]
    assert lib == "p000001" and "Nick" not in ids and "Libanios" not in ids
    link, = facts(b, "link").values()
    assert fact_key(link) == f"link:{lib}:taught:{nick}" and link["status"] == "suggested"
    assert [(e["locator"].split(" ", 1)[1], e["grade"], e["license"], e["retrieved"]) for e in link["evidence"]] == [
        ("Socrates 4.26", "tradition", "unknown", "2027-01-01"), ("Sozomen 6", "tradition", "unknown", "2027-01-01")]
    assert facts(b, "role")[f"role:{nick}:bishop:Bishop of Myra"]["status"] == "suggested"
    assert facts(b, "role")[f"role:{lib}:teacher"]["status"] == "imported"
    assert facts(b, "gender").keys() == {f"gender:{lib}:male"}
    assert {(r["scheme"], r["value"], r["person"]) for r in b.records if r["record"] == "external_id" and r["scheme"] != "app"
            and r["person"] in (nick, lib)} == {(WD, "Q1", nick), (WD, "Q100", lib), (PIO, "nick", nick), (PIO, "lib", lib)}
    assert next(p for p in b.records if p.get("id") == lib)["sainthood"] == "not_a_saint"
    names = {k for k in facts(b, "name") if lib in k}
    assert names == {f"name:{lib}:Libanios", f"name:{lib}:Libanius of Antioch"}
    assert not [k for k in facts(b, "name") if k.endswith(":Nick")], "a saint's names stay as they are"
    assert not b.undecided


def test_ids_stay():
    records = [LIBANIUS, person("wikidata:Q101", "Plato"), person("wikidata:Q102", "Porphyry", saint=True)]
    b = made(records)
    random.Random(1).shuffle(records)
    assert who(made(records)) == who(b)
    assert who(b)["Porphyry"] == "s000006" and who(b)["Plato"] == "p000002"
    assert next(p for p in b.records if p.get("id") == "s000006")["sainthood"] == "candidate"
    again = made(records + [person("wikidata:Q50", "Aristotle")], b.new_ids)
    assert who(again)["Plato"] == "p000002" and who(again)["Aristotle"] == "p000003"
    # Found to be a saint we have: the p id points on.
    joined = made(records, b.new_ids, **{"person:wikidata:Q101": {"is": "s000005"}})
    assert "Plato" not in who(joined)
    assert next(p for p in joined.records if p.get("id") == "p000002")["merged_into"] == "s000005"


def test_names_never_join():
    b = made([person("patristic.io:n", "Saint Nicholas", about="Bishop of Myra")])
    assert set(who(b)) == set(who(made([])))
    u, = b.undecided
    assert u["ref"] == "patristic.io:n" and u["leads"][0]["name"] == "Saint Nicholas"
    nick = who(b)["Nicholas of Myra"]
    b = made([person("patristic.io:n", "Saint Nicholas", gender="male")], b.new_ids,
             **{"person:patristic.io:n": {"is": nick}})
    assert not b.undecided and f"gender:{nick}:male" in facts(b, "gender") and not b.report["unused"]
    b = made([person("patristic.io:n", "Saint Nicholas")], **{"person:patristic.io:n": {"new": True}})
    assert who(b)["Saint Nicholas"] == "p000001" and not b.undecided
    b = made([person("patristic.io:n", "Saint Nicholas")], **{"person:patristic.io:n": {"nobody": True}})
    assert "Saint Nicholas" not in who(b) and not b.undecided and not b.report["unused"]
    lossky = person("orthodoxwiki:9", "Vladimir Lossky", roles=[{"role": "writer"}])
    b = made([lossky], **{"person:orthodoxwiki:9": {"new": True, "wikidata": "Q9999"}})
    me = who(b)["Vladimir Lossky"]
    assert ("wikidata", "Q9999") in {(r["scheme"], r["value"]) for r in b.records if r["record"] == "external_id" and r["person"] == me}
    b = made([lossky, person("wikidata:Q9999", "Vladimir Nikolaevich Lossky")], b.new_ids,
             **{"person:orthodoxwiki:9": {"new": True, "wikidata": "Q9999"}})
    assert set(who(b).values()) >= {me} and len([n for n in who(b) if "Lossky" in n]) == 1, "one person once Wikidata is asked about him"
    assert made([], **{"person:patristic.io:n": {"new": True}}).report["unused"] == ["person:patristic.io:n"]


def test_newcomer_who_may_be_a_saint_without_an_id():
    """Review focus: Monica has a Wikidata id, our "St Monica, mother of Blessed Augustine" has none."""
    b = made([person("wikidata:Q200", "Pionius", about="martyr of Smyrna, died 250")])
    assert "s000005" == who(b)["Pionius"] and len(who(b)) == len(who(made([])))
    assert [(u["ref"], u["leads"][0]["name"]) for u in b.undecided] == [("wikidata:Q200", "Holy Martyr Pionius (250)")]
    # A page without a Wikidata id, and somebody of that name who has one.
    b = made([person("wikidata:Q300", "Clement of Alexandria"), person("orthodoxwiki:7", "Clement of Alexandria"),
              person("orthodoxwiki:8", "Isabel Hapgood")])
    assert [u["ref"] for u in b.undecided] == ["orthodoxwiki:7"] and who(b).keys() >= {"Clement of Alexandria", "Isabel Hapgood"}


def test_wrong_ids():
    """Review focus: two ids that can't both be right join nobody, and are reported."""
    b = made([person("patristic.io:x", "Isaac", NICHOLAS, "wikidata:Q5"), tie(PIO, "patristic.io:x", "met", NICHOLAS)])
    assert b.report["bad_id"] and [u["ref"] for u in b.undecided] == ["patristic.io:x"] and not facts(b, "link")


def test_one_bad_entry_harms_nobody_else():
    b = made([person("patristic.io:x", "Isaac", NICHOLAS, "wikidata:Q5"), person("patristic.io:n", "N", NICHOLAS, gender="male")])
    assert f"gender:{who(b)['Nicholas of Myra']}:male" in facts(b, "gender"), b.report["bad_id"]
    # A page of a saint who has another Wikidata id than the page.
    page = rec(OW, "page", {"page": 12, "title": "Nick", "class": "known", "saint": "Saint Nicholas"})
    b = made([page, person("wikidata:Q77", "Somebody", "orthodoxwiki:12")])
    assert b.report["bad_id"] and ("wikidata", "Q77", "s000001") not in {
        (r["scheme"], r["value"], r["person"]) for r in b.records if r["record"] == "external_id"}


def test_a_decision_beats_an_id():
    known = made([]).new_ids
    records = [person("patristic.io:n", "N", NICHOLAS, gender="male"), LIBANIUS,
               person("patristic.io:l", "L", "wikidata:Q100", gender="male")]
    b = made(records, known, **{"person:patristic.io:n": {"is": "s000005"}})
    assert "gender:s000005:male" in facts(b, "gender") and "gender:s000001:male" not in facts(b, "gender")
    b = made(records, known, **{"person:patristic.io:n": {"nobody": True}})
    assert "gender:s000001:male" not in facts(b, "gender") and "Nicholas of Myra" in who(b)
    b = made(records, known, **{"person:patristic.io:l": {"is": "s000005"}})
    assert "Libanius" not in who(b), "what else the source says about them comes along"


def test_a_decision_beats_a_page_number():
    """Wikidata says which page is whose; the owner's word goes before it."""
    known = made([]).new_ids
    nick, writer = person(NICHOLAS, "Nicholas", "orthodoxwiki:77"), person("orthodoxwiki:77", "Isaac of Writers", roles=[{"role": "writer"}])
    assert "role:s000001:writer" in facts(made([nick, writer], known), "role")
    b = made([nick, writer], known, **{"person:orthodoxwiki:77": {"new": True}})
    assert who(b)["Isaac of Writers"] == "p000001" and "role:p000001:writer" in facts(b, "role")
    b = made([nick, writer], known, **{"person:orthodoxwiki:77": {"nobody": True}})
    assert not facts(b, "role") and "Nicholas of Myra" in who(b)
    page = rec(OW, "page", {"page": 77, "title": "Isaac of Writers", "class": "known", "saint": "Holy Martyr Pionius (250)"})
    b = made([nick, writer, page], known, **{"owiki:Isaac of Writers": {"name": "Holy Martyr Pionius (250)"}})
    assert "role:s000005:writer" in facts(b, "role") and len(who(b)) == len(who(made([]))) and not b.report["bad_id"]
    b = made([nick, writer, page], known)
    assert b.report["bad_id"], "nobody decided: both are doubtful"


def test_new_is_said_once():
    b = made([person("orthodoxwiki:9", "Saint Nicholas", saint=True)])
    assert not b.undecided and who(b)["Saint Nicholas"] == "s000006"


def test_a_ruling_on_a_tie_survives_a_join():
    """Spouses are stored with the lower id first, which a join can turn round."""
    people_ = [person(f"wikidata:Q{n}", name) for n, name in ((100, "Libanius"), (101, "Arius"), (102, "Hypatia"))]
    wed = tie(WD, "wikidata:Q101", "spouse", "wikidata:Q102")
    b = made([*people_, wed])
    known, ids = b.new_ids, who(b)
    low, a, h = sorted(ids[x] for x in ("Libanius", "Arius", "Hypatia"))
    a, h = sorted((ids["Arius"], ids["Hypatia"]))
    last = next(f"wikidata:Q{n}" for n, x in ((101, "Arius"), (102, "Hypatia")) if ids[x] == h)
    join = {f"person:{last}": {"is": ids["Libanius"]}}
    b = made([*people_, wed], known, **join, **{f"fact:link:{a}:spouse:{h}": {"status": "rejected", "note": "x"}})
    known = known + b.new_ids
    b = made([*people_, wed], known, **join, **{f"fact:link:{a}:spouse:{h}": {"status": "rejected", "note": "x"}})
    (key, link), = facts(b, "link").items()
    assert (link["status"], b.report["unused"]) == ("rejected", []) and link["person"] < link["other_person"], key
    by_hand = {"record": "link", "person": a, "kind": "spouse", "other_person": h, "evidence": evidence_()}
    b = made(people_ + [wed], known, **join, **{f"fact:link:{a}:spouse:{h}": {"record": by_hand}})
    (key, link), = facts(b, "link").items()
    assert link["status"] == "accepted" and link["person"] < link["other_person"]


def evidence_():
    return [{"source": "oca.org", "locator": "https://x", "retrieved": "2026-12-30"}]


def test_one_tie():
    """Review focus: said twice, or from both sides, it is one fact; nobody is tied to themselves."""
    two = [person("wikidata:Q100", "Libanius"), person("patristic.io:l", "L", "wikidata:Q100"),
           person("patristic.io:n", "N", NICHOLAS)]
    b = made(two + [tie(PIO, "patristic.io:l", "taught", "patristic.io:n"), tie(WD, "wikidata:Q100", "taught", NICHOLAS),
                    tie(WD, "wikidata:Q100", "sibling", NICHOLAS), tie(PIO, "patristic.io:n", "sibling", "patristic.io:l"),
                    tie(PIO, "patristic.io:l", "met", "wikidata:Q100"), tie(WD, NICHOLAS, "parent", "wikidata:Q999")])
    links = facts(b, "link")
    assert len(links) == 2 and {f["status"] for f in links.values()} == {"imported"}
    assert all(len(f["evidence"]) == 2 for f in links.values())
    assert len(b.report["self_tie"]) == 1


def test_influence_waits():
    b = made([LIBANIUS, tie(WD, "wikidata:Q100", "influenced", NICHOLAS)])
    assert not facts(b, "link") and b.report["waiting"] == ["influenced: 1"]


def test_a_page_of_a_saint():
    """A page attached to a saint names that saint, also after a join, and brings nobody in by itself."""
    page = rec(OW, "page", {"page": 12, "title": "Pionius of Smyrna", "class": "known", "saint": "Holy Martyr Pionius (250)"})
    other = rec(OW, "page", {"page": 13, "title": "Somebody", "class": "new", "leads": []})
    b = made([page, other, person("orthodoxwiki:12", "Pionius of Smyrna", roles=[{"role": "writer"}])])
    assert "role:s000005:writer" in facts(b, "role") and "Somebody" not in who(b) and not b.undecided


def test_decisions_are_checked():
    for good in ({"is": "s000001"}, {"is": "p000001"}, {"new": True}, {"nobody": True}, {"new": True, "wikidata": "Q1"}):
        curation.check("person:patristic.io:basil", good)
    for bad in ({}, {"is": "Q1"}, {"new": False}, {"is": "s000001", "new": True}, {"new": True, "wikidata": "1"}, {"is": "s000001", "wikidata": "Q1"}):
        refuse(lambda: curation.check("person:patristic.io:basil", bad), str(bad))
    refuse(lambda: curation.check("person:basil", {"new": True}), "no source")


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("people self-check OK")
