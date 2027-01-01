"""Self-check for the audit page's numbers, lists and edits. Offline.
Run: ./.venv/bin/python test_audit.py
"""

from __future__ import annotations

import http.client
import json
import os
import re
import tempfile
import threading

import audit
import curation
import saint_ids
from curate import build_items, make_server
from dataset import digest, fact_key
from dataset_build import _entry_id
from test_dataset_build import example

ICON = {"uri": "http://x/a", "title": "Icon", "description": None, "license": "PD", "attribution": "Museum",
        "crawl_status": "approved", "quarantine_reason": None, "local_path": "/nowhere/ab12.jpg", "source": "met_api"}


def site(folder, released="", **decisions):
    saints, claims, bios, given = example()
    path = os.path.join(folder, "d.jsonl")
    curation.append(path, {**given, **decisions})
    s = audit.Site(path, os.path.join(folder, "ids.jsonl"))
    with open(s.released_path, "w", encoding="utf-8") as fh:
        fh.write(released)
    s.feed(saints, claims, bios, [ICON])
    return s


def id_of(s, name):
    return next(x["id"] for x in s.current().saints.values() if name in x["name"])


def queue(s, id_):
    return next((q["items"] for q in s.summary(0)["queues"] if q["id"] == id_), [])


def refused(s, decisions, why):
    size = os.path.getsize(s.decisions_path)
    try:
        s.save(decisions)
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
        titles = {e["id"]: e["title"] for e in s.summary(0)["entries"]}
        assert "Nativity of Christ" in [titles[i] for i in queue(s, "unlinked")]
        assert not queue(s, "pairs") and len(next(
            q for q in s.summary(3)["queues"] if q["id"] == "pairs")["items"]) == 3
        # Released before, and now only a candidate.
        with open(s.released_path, "w", encoding="utf-8") as fh:
            fh.write(f"{undecided} Undecided\n")
        assert queue(s, "lost") == [undecided]
        o = s.summary(0)["overview"]
        assert o["sainthood"]["candidate"] == 1 and o["release"]["gone"] == [[undecided, "Undecided"]]
        assert next(f["have"] for f in o["fields"] if f["id"] == "birth") == 0
        assert sum(o["traditions"].values()) == o["sainthood"]["confirmed"] == o["release"]["next"]


def test_sources():
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        assert queue(s, "licenses") == ["orthocal.info"]
        rows = {r["id"]: r for r in s.summary(0)["sources"]}
        assert next(iter(rows)) == "orthocal.info" and rows["orthocal.info"]["facts"] > 5
        assert (rows["orthocal.info"]["state"], rows["wikidata"]["state"]) == ("undecided", "yes")
        assert rows["patristic.io"]["facts"] == 0, "can be answered before anything is collected"
        refused(s, {"source:orthocal.info": {"may_release": "yes", "on": "2027-01-05"}}, "license")
        refused(s, {"source:nowhere": {"may_release": "unknown", "show": True, "on": "2027-01-05"}}, "matches nothing")
        s.save({"source:orthocal.info": {"may_release": "unknown", "show": False, "on": "2027-01-05"}})
        assert not queue(s, "licenses")
        assert next(r for r in s.summary(0)["sources"] if r["id"] == "orthocal.info")["state"] == "held"
    with tempfile.TemporaryDirectory() as d:
        s = site(d, released="s000005 Pionius\n", **{
            "source:orthocal.info": {"may_release": "unknown", "show": False, "on": "2027-01-05"}})
        assert queue(s, "lost") == ["s000005"], "nobody else keeps him"
        assert s.summary(0)["overview"]["release"]["next"] == 1, "Nicholas, by hand"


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
        assert "nonsense" in s.summary(0)["error"]
        s.save({"name:s000001": {"name": "Still editable"}})
        s.save({"fact:name:s000001:X": {"undo": True}})
        assert s.summary(0)["error"] is None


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
        assert facts()[c]["status"] == "accepted" and facts()[c]["by_hand"]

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


def test_without_a_feast_day():
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        saints, claims, bios, icons, _ = s.data
        names = {"Q20": "Abel", "Q21": "Bede", "Q22": "Cosmas", "Q23": "David", "Q24": "Not in the app"}
        saints = saints + [{"id": n, "canonical_name": name, "qid": qid, "merged_into": None}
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


def test_server():
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        items = build_items([], [{**ICON, "id": 1}], [])
        merged = []

        def merge(join, split):
            merged.append((join, split))
            return items
        server = make_server(items, s.decisions_path, 0, site=s, merge=merge)
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def call(method, url, body=None, **headers):
            c = http.client.HTTPConnection("127.0.0.1", port)
            c.request(method, url, json.dumps(body) if body is not None else None, headers)
            r = c.getresponse()
            data = r.read()
            return r.status, json.loads(data) if r.getheader("Content-Type") == "application/json" else data

        for page in ("/", "/approve"):
            status, body = call("GET", page)
            assert status == 200 and b'<nav' in body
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
        row = next(i for i in s.summary(0)["icons"] if i["key"] == key)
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
        assert call("GET", "/facts")[1] and call("GET", "/lists")[1]["church"]
        sid = id_of(s, "Undecided")
        name = {"decisions": {f"name:{sid}": {"name": "Zoë <b>"}}}
        assert call("POST", "/save", name, Origin="http://evil.example")[0] == 403
        for bad in ({}, [], {"decisions": []}, {"decisions": {"name:x": 1}}):
            assert call("POST", "/save", bad)[0] == 400, bad
        assert call("POST", "/save", name)[0] == 200
        assert call("GET", f"/saint/{sid}")[1]["name"] == "Zoë <b>"
        assert call("GET", "/saint/s000500")[0] == 404

        nicholas = id_of(s, "Nicholas")
        join = {"main": nicholas, "others": [id_of(s, "Pionius")]}
        assert call("POST", "/join", join, Origin="http://evil.example")[0] == 403
        assert call("POST", "/join", {**join, "others": [nicholas]})[0] == 400 and not merged
        assert call("POST", "/join", join)[0] == 200
        assert merged == [([("Holy Martyr Pionius (250)", 1)], [])]
        assert call("POST", "/combine", {"keep": "x", "others": ["y"]})[0] == 400
        assert call("POST", "/move", {"fact": "x", "to": nicholas})[0] == 400

        icon = {"key": items[0]["key"], "status": "approved", "name": "Icon", "saints": [], "check": items[0]["check"]}
        assert call("POST", "/decide", {**icon, "check": {}})[0] == 400
        assert call("POST", "/decide", icon)[0] == 200
        assert call("GET", "/audit")[1]["icons"][0]["state"] == "checked", "approving signs it off"
        with open(s.decisions_path, "a", encoding="utf-8") as fh:
            fh.write('{"key": "sai')
        for url in ("/audit", "/data"):
            status, reply = call("GET", url)
            assert status == 500 and "line " in reply["error"]
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("ok")
