"""Self-check for the data set's tables, on 20 real saints. Offline.
Run: ./.venv/bin/python -m tests.test_dataset
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import tempfile

from ortho.dataset import dataset

HERE = os.path.dirname(os.path.abspath(__file__))
SEEN = [{"source": "oca.org", "locator": "https://x/1", "retrieved": "2026-12-30"}]
TEXT = {"record": "text", "person": "s0001", "kind": "life", "language": "en", "body": "He lived.",
        "license": "CC-BY-SA-4.0", "attribution": "Wikipedia", "status": "imported", "evidence": SEEN}


def saints():
    with open(os.path.join(HERE, "test_dataset.jsonl"), encoding="utf-8") as fh:
        return [json.loads(line) for line in fh]


def load(records):
    conn = dataset.create(os.path.join(tempfile.mkdtemp(), "t.db"))
    for r in records:
        dataset.add(conn, r)
    return conn


def id_of(records, name):
    return next(r["id"] for r in records if r["record"] == "person" and r["name"].startswith(name))


def refuse(do, what):
    try:
        do()
    except ValueError as exc:
        return str(exc)
    raise AssertionError(f"must be refused: {what}")


def test_real_saints():
    records = saints()
    conn = load(records)
    dataset.check(conn)
    keys = [dataset.fact_key(r) for r in records if "evidence" in r]
    assert len(keys) == len(set(keys)) == conn.execute("SELECT count(*) FROM fact").fetchone()[0]
    # An OCA page's address contains its day, so a mistyped feast shows up here.
    for day, loc in conn.execute(
            "SELECT o.day, e.locator FROM observance o JOIN evidence e USING (fact) "
            "WHERE o.church = 'oca' AND e.source = 'oca.org' AND o.occasion != 'object'"):
        assert day.replace("-", "/") in loc, (day, loc)

    alexei = {v["church"]: v for v in dataset.flat(conn, id_of(records, "Alexei"))["venerated_by"]}
    assert (alexei["rocor"]["title"], alexei["rocor"]["glorified"]) == ("martyr", "1981-11-01")
    assert (alexei["russia"]["title"], alexei["russia"]["glorified"]) == (
        "passion_bearer", "2000-08-20"), "kept through his group"
    alexander = dataset.flat(conn, id_of(records, "Alexander of Svir"))
    assert "oca" in {v["church"] for v in alexander["venerated_by"]}


def test_fact_keys():
    def key(record, **fields):
        return dataset.fact_key({"record": record, "person": "s1", "evidence": SEEN, **fields})
    assert key("name", text="Amos") == "name:s1:Amos"
    assert key("life_event", kind="repose", date="1553-08-30") == "life_event:s1:repose:1553-08-30"
    assert key("text", kind="life", language="en") == "text:s1:life:en:oca.org"
    assert dataset.fact_key({"record": "observance", "commemoration": "c-1a", "church": "oca",
                             "day": "08-30"}) == "observance:c-1a:oca:08-30"

    assert dataset.moved("name:p000001:Origen", "s000002") == "name:s000002:Origen"


def test_mistakes_are_refused():
    records = saints()

    def with_change(record, **changes):
        """The test saints, with the first such record changed."""
        out = copy.deepcopy(records)
        next(r for r in out if r["record"] == record).update(changes)
        return out
    load(records + [TEXT])
    refuse(lambda: load(with_change("observance", church="ocaa")), "an unknown church")
    refuse(lambda: load(with_change("life_event", date="1533-8-30")), "a bad date")
    refuse(lambda: load(with_change("observance", day="02-30")), "February 30")
    refuse(lambda: load(with_change("name", evidence=[])), "no evidence")
    refuse(lambda: load(with_change("name", status="rejected", note=None)), "rejected without a note")
    refuse(lambda: load(with_change("name", person="nobody")), "an unknown saint")
    refuse(lambda: load(with_change("name", colour="red")), "an unknown field")
    refuse(lambda: load([{"record": "fact; DROP TABLE fact"}]), "an unknown kind of record")
    for field in ("license", "attribution"):
        refuse(lambda: load(records + [{**TEXT, field: None}]), f"a text without {field}")
        refuse(lambda: load(records + [{**TEXT, field: ""}]), f"a text with an empty {field}")

    wrong = copy.deepcopy(records)
    next(r for r in wrong if r["record"] == "person" and "Dioscorus" in r["name"])["sainthood"] = "confirmed"
    assert "Dioscorus" in refuse(lambda: dataset.check(load(wrong)), "kept by no Orthodox church")
    extra = {"record": "included_for", "person": id_of(records, "Dioscorus"), "reason": "venerated"}
    assert "Dioscorus" in refuse(lambda: dataset.check(load(records + [extra])), "included as venerated, but no saint")
    refuse(lambda: load(records + [{**extra, "reason": "famous"}]), "an unknown reason")
    first = next(r for r in records if r["record"] == "included_for")
    refuse(lambda: dataset.check(load([r for r in records if r != first])), "a saint, but not included as one")


def test_evidence_has_terms():
    records = saints()
    who = id_of(records, "Alexander of Svir")

    def name(**evidence):
        return {"record": "name", "person": who, "text": "Sasha", "kind": "variant", "status": "suggested",
                "evidence": [{**SEEN[0], **evidence}]}
    conn = load(records + [name(grade="tradition", voice="author")])
    assert conn.execute("SELECT license, attribution, grade, voice FROM evidence WHERE fact = ?",
                        (f"name:{who}:Sasha",)).fetchall() == [("unknown", "oca.org", "tradition", "author")]
    refuse(lambda: load(records + [name(voice="nobody")]), "an unknown voice")
    refuse(lambda: load(records + [name(grade="sure")]), "an unknown grade")
    refuse(lambda: load(records + [name(source="nowhere.org")]), "a source nobody described")


def test_links():
    records = saints()

    def link(person, kind, other, **more):
        return {"record": "link", "person": person, "kind": kind, "other_person": other,
                "status": "imported", "evidence": SEEN, **more}
    a, b = "s0001", "s0002"
    assert dataset.fact_key(link(a, "taught", b)) == "link:s0001:taught:s0002"
    dataset.check(load(records + [link(a, "taught", b), link(b, "taught", a)]))
    refuse(lambda: load(records + [link(a, "teacher", b)]), "a kind that isn't in the list")
    refuse(lambda: load(records + [link(a, "met", a)]), "a link to oneself")
    twice = [link(a, "met", b), link(b, "met", a)]
    assert "twice" in refuse(lambda: dataset.check(load(records + twice)), "one meeting, said twice")
    twice[1].update(status="rejected", note="Same as the other.")
    dataset.check(load(records + twice))


def test_roles_and_gender():
    records = saints()

    def role(**more):
        return {"record": "role", "person": "s0001", "role": "bishop", "status": "imported", "evidence": SEEN, **more}
    woman = {"record": "gender", "person": "s0001", "value": "female", "status": "imported", "evidence": SEEN}
    york = role(office="Bishop of York", since="0634", until="0664~")
    assert dataset.fact_key(york) == "role:s0001:bishop:Bishop of York"
    assert dataset.fact_key(role()) == "role:s0001:bishop" and dataset.fact_key(woman) == "gender:s0001:female"
    doc = dataset.flat(load(records + [york, woman]), "s0001")
    assert doc["roles"] == [{"role": "bishop", "office": "Bishop of York", "since": "0634", "until": "0664~"}]
    assert doc["gender"] == ["female"]
    refuse(lambda: load(records + [role(role="boss")]), "a role that isn't in the list")
    refuse(lambda: load(records + [role(since="around 600")]), "a bad date")
    refuse(lambda: load(records + [{**woman, "value": "unknown"}]), "unknown is no fact")


def test_works():
    records = saints()
    conn = load(records)
    work = [r for r in records if "work" in r and "evidence" in r]
    assert {dataset.fact_key(r) for r in work} == {
        "authorship:w000001:s000044", "work_name:w000001:De incarnatione", "work_date:w000001:0330~",
        "work_language:w000001:grc", "work_kind:w000001:treatise", "work_topic:w000001:t000007", "work_level:w000001:first",
        "edition:w000001:https://ccel.org/ccel/schaff/npnf204/npnf204.vii.html"}
    assert dataset.flat(conn, "s000044")["works"] == [{"id": "w000001", "title": "On the Incarnation", "role": "author"}]
    about = next(r for r in work if r["record"] == "work_topic")
    assert dataset.digest(about) == dataset.digest({**about, "work": "w000002"}) != dataset.digest({**about, "depth": "part"})
    date, by = (next(r for r in work if r["record"] == k) for k in ("work_date", "authorship"))
    refuse(lambda: load(records + [{**about, "topic": "t000099"}]), "a topic that isn't there")
    refuse(lambda: load(records + [{**about, "topic": "t000008", "depth": "a bit"}]), "an unknown depth")
    refuse(lambda: load(records + [{**date, "date": "330"}]), "a bad date")
    refuse(lambda: load(records + [{**by, "person": "s0001", "role": "editor"}]), "an unknown role")
    refuse(lambda: load(records + [{**by, "record": "work_kind", "kind": "novel"}]), "a kind that isn't in the list")
    read = next(r for r in work if r["record"] == "edition")
    load(records + [{**read, "read_at": "https://example.org/other"}])
    for bad in ({"read_at": None}, {"read_at": "http://ccel.org"}, {"read_at": "javascript:https://"}, {"rights": "free"}, {"rights": None}, {"title": ""}):
        refuse(lambda: load(records + [{**read, "read_at": "https://example.org/other", **bad}]), str(bad))
    joined = {"record": "work", "id": "w000002", "title": "De incarnatione", "merged_into": "w000001"}
    dataset.check(load(records + [joined]))
    assert "w000002" in refuse(lambda: dataset.check(load(records + [joined, {**date, "work": "w000002"}])),
                               "a fact about a work that was joined to another")


def test_digests_stay():
    """Sign-offs compare them. Worked out before there were works."""
    digests = [dataset.digest(r) for r in saints() if "evidence" in r and "work" not in r and r.get("commemoration") != "c0040"]
    assert hashlib.sha1("".join(digests).encode()).hexdigest() == "e98e03988db5f65f2be195ec70cfd4cb0638b23f"


def test_merged_saint_points_on():
    records = saints()
    old = {"record": "person", "id": "s9999", "kind": "person", "name": "Alexander Svirsky",
           "sainthood": "confirmed", "merged_into": "s0001"}
    dataset.check(load(records + [old]))
    refuse(lambda: load(records + [{**old, "merged_into": "s8888"}]), "merged into nobody")


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("dataset self-check OK")
