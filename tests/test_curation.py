"""Self-check for the approval page and the app export. Offline.
Run: ./.venv/bin/python -m tests.test_curation
"""

from __future__ import annotations

import contextlib
import http.client
import io
import json
import logging
import os
import sqlite3
import tempfile
import threading
from types import SimpleNamespace

from PIL import Image

from ortho.review import curation
from ortho.app import export
import main
from ortho.review.curate import build_items, build_pairs, make_server
from ortho.saints.saint_names import Plan, build_saints, plan


def saint(id, qid, name="Name", **kw):
    return {"id": id, "qid": qid, "canonical_name": name, "feast_day": ["12-06"],
            "alt_names": ["Wonderworker"],
            "bio_text": "Bio.", "bio_license": "CC-BY-SA-4.0",
            "bio_attribution": f'"{name}", Wikipedia', **kw}


def icon(id, uri, path, **kw):
    return {"id": id, "uri": uri, "title": "Icon", "description": None, "license": "PD",
            "attribution": "Museum", "local_path": path, **kw}


def test_decisions_file():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "d.jsonl")
        yes, no = ({"status": x, "name": "Ж"} for x in ("approved", "rejected"))
        assert curation.load(path) == {}
        assert curation.append(path, {"saint:Q1": yes}) == 1
        assert curation.append(path, {"saint:Q1": yes}) == 0, "no line for no change"
        curation.append(path, {"saint:Q1": no})
        assert curation.load(path) == {"saint:Q1": no}, "the last line wins"
        with open(path, encoding="utf-8") as fh:
            assert len(fh.readlines()) == 2, "history stays"


def test_undo():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "d.jsonl")
        assert curation.append(path, {"feast:Q1": {"undo": True}}) == 0, "nothing to withdraw"
        curation.append(path, {"feast:Q1": {"days": ["01-01"]}, "feast:Q2": {"days": ["01-02"]}})
        assert curation.append(path, {"feast:Q1": {"undo": True}}) == 1
        assert set(curation.load(path)) == {"feast:Q2"}
        curation.append(path, {"feast:Q1": {"days": ["01-03"]}})
        assert curation.load(path)["feast:Q1"] == {"days": ["01-03"]}, "can be decided again"


def test_file_without_final_newline():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "d.jsonl")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write('{"key": "feast:Q1", "days": ["02-29"]}')      # typed by hand
        curation.append(path, {"feast:Q2": {"remove": ["05-11"]}})
        assert set(curation.load(path)) == {"feast:Q1", "feast:Q2"}
        with open(path, "a", encoding="utf-8") as fh:
            fh.write('\n# {"key": "feast:Q3", "days": []}\n')
        assert set(curation.load(path)) == {"feast:Q1", "feast:Q2"}, "comments decide nothing"


YES = {"license": "CC0", "terms": "By mail.", "by": "Author", "on": "2027-01-05"}
NAME = ('{"record": "name", "person": "s000001", "text": "Amos", "kind": "baptismal", "evidence": '
        '[{"source": "oca.org", "locator": "https://x", "retrieved": "2026-12-30"}]}')


def test_damaged_line_is_named():
    good = '{"key": "owiki:Mary", "qid": "none", "note": "about the name"}\n'
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "d.jsonl")
        for bad in ('{"key": "saint:Q1", "sta', '[1]', '{"status": "approved"}',
                    '{"key": "sant:Q1", "status": "approved", "name": "x"}',
                    '{"key": "saint:Q1", "status": "maybe", "name": "x"}',
                    '{"key": "saint:Q1", "status": "approved"}',
                    '{"key": "icon:abc", "status": "approved", "name": "x"}',
                    '{"key": "feast:Q1", "days": ["02-30"]}', '{"key": "feast:Q1"}',
                    '{"key": "feast:Q1", "days": "02-20"}', '{"key": "feast:Nicholas", "days": []}',
                    '{"key": "qid:Foo", "qid": "none"}', '{"key": "orthocal:Foo", "qid": ""}',
                    '{"key": "pair:000000000000", "status": "same", "pair": ["a", "b"]}',
                    '{"key": "pair:000000000000", "status": "same", "pair": ["a"]}',
                    '{"key": "entry:Peter and Paul"}', '{"key": "entry:Peter and Paul", "saints": ["Q1"]}',
                    '{"key": "entry:Peter and Paul", "saints": [], "occasion": "party"}',
                    '{"key": "sainthood:s000001", "sainthood": "confirmed", "note": "x"}',
                    '{"key": "sainthood:s000001", "sainthood": "candidate"}',
                    '{"key": "sainthood:Q1", "sainthood": "candidate", "note": "x"}',
                    '{"key": "fact:name:s000001:Amos", "status": "rejected"}',
                    '{"key": "fact:name:s000001:Amos", "status": "good", "note": "x"}',
                    '{"key": "fact:name:s000001:Amos", "record": ' + NAME.replace("Amos", "Hosea") + "}",
                    '{"key": "fact:name:s000001:Amos", "record": '
                    '{"record": "name", "person": "s000001", "text": "Amos", "kind": "variant"}}',
                    '{"key": "fact:saint:s000001", "record": {"record": "saint", "id": "s000001"}}',
                    '{"key": "name:Q1", "name": "x"}', '{"key": "name:s000001", "name": " "}',
                    '{"key": "place:Myra", "name": "Myra"}', '{"key": "place:p000001", "name": "Myra"}', '{"key": "nonsense:x", "undo": true}',
                    '{"key": "source:x", "may_release": "maybe", "on": "2027-01-05"}',
                    *('{"key": "source:x", "may_release": "yes", ' + ", ".join(
                        f'"{k}": "{v}"' for k, v in YES.items() if k != left_out) + "}" for left_out in YES),
                    '{"key": "source:x", "may_release": "yes", "license": "unknown", "terms": "t", "by": "b", "on": "2027-01-05"}',
                    '{"key": "source:x", "may_release": "no", "on": "2027-01-05"}',
                    '{"key": "source:x", "may_release": "unknown", "on": "2027-01-05"}',
                    '{"key": "source:x", "may_release": "unknown", "show": "yes", "on": "2027-01-05"}',
                    '{"key": "source:x", "may_release": "unknown", "show": true, "on": "January"}',
                    '{"key": "checked:s000001", "facts": {}}', '{"key": "checked:icon:x", "facts": {"title": "0123456789ab"}}',
                    '{"key": "checked:s000001", "facts": {"saint:s000001": "yes"}}'):
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(good + bad)
            for use in (curation.load, lambda p: curation.append(p, {"feast:Q2": {"days": ["01-01"]}})):
                try:
                    use(path)
                except ValueError as exc:
                    assert "line 2" in str(exc), (bad, exc)
                else:
                    raise AssertionError(f"must be refused: {bad}")
            with open(path, encoding="utf-8") as fh:
                assert fh.read() == good + bad, "a damaged file is left as it is"
        # Cut in the middle of a letter, as by a crash.
        with open(path, "wb") as fh:
            fh.write(good.encode() + '{"key": "owiki:Ж'.encode()[:-1])
        try:
            curation.load(path)
        except ValueError as exc:
            assert "line 2" in str(exc), exc
        else:
            raise AssertionError("must be refused")
        good_ones = ('{"key": "fact:name:s000001:Amos", "record": ' + NAME + "}",
                     '{"key": "fact:name:s000001:Amos", "status": "rejected", "note": "x"}',
                     '{"key": "sainthood:s000001", "sainthood": "not_a_saint", "note": "x"}',
                     '{"key": "entry:Repose of St X", "saints": ["s000001"], "occasion": "repose"}',
                     '{"key": "place:g000001", "name": "Myra"}', '{"key": "name:p000001", "name": "Origen"}',
                     '{"key": "checked:p000001", "facts": {"saint:p000001": "0123456789ab"}}',
                     '{"key": "entry:Origen", "saints": ["p000001"]}',
                     json.dumps({"key": "source:orthocal.info", "may_release": "yes", **YES}),
                     '{"key": "source:oca.org", "may_release": "no", "terms": "Refused.", "on": "2027-01-05"}',
                     '{"key": "source:Some Book", "may_release": "unknown", "show": false, "on": "2027-01-05"}')
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(good_ones))
        assert len(curation.load(path)) == 10
        # A bad new decision must not reach the file either.
        os.remove(path)
        try:
            curation.append(path, {"feast:Q2": {"days": ["13-01"]}})
        except ValueError:
            assert not os.path.exists(path)
        else:
            raise AssertionError("a bad decision must be refused")


def test_what_an_icon_shows():
    key, yes = "icon:0123456789ab", {"status": "approved", "name": "x", "saints": []}
    for good in ({}, {"saints": ["saint:Q1"], "feasts": ["c-0123456789ab"]}, {"nobody": True}):
        curation.check(key, {**yes, **good})
    for bad in ({"nobody": True, "saints": ["saint:Q1"]}, {"nobody": True, "feasts": ["c-0123456789ab"]},
                {"feasts": ["Nativity"]}, {"feasts": "c-0123456789ab"}, {"nobody": "yes"}):
        try:
            curation.check(key, {**yes, **bad})
        except ValueError:
            continue
        raise AssertionError(f"must be refused: {bad}")


def test_no_feast():
    for good in ({"reason": "movable"}, {"reason": "group"}, {"reason": "no_day_known", "note": "x"}):
        curation.check("nofeast:Q1", good)
    for key, bad in (("nofeast:Q1", {"reason": "lazy"}), ("nofeast:Q1", {}), ("nofeast:Nicholas", {"reason": "group"})):
        try:
            curation.check(key, bad)
        except ValueError:
            continue
        raise AssertionError(f"must be refused: {key} {bad}")


def test_checked_person():
    assert [curation.checked_person(k) for k in (
        "checked:s000001", "checked:p000001", "checked:icon:0123456789ab", "name:s000001")] == [
        "s000001", "p000001", None, None]


def test_corrections_from_decisions():
    decisions = {
        "feast:Q1": {"days": ["04-28"], "remove": ["05-11"]}, "feast:Q2": {"remove": ["01-17"]},
        "owiki:Named": {"name": "Holy Martyr Pionius (250)"}, "owiki:New": {"new": True}, "owiki:Nobody": {"nobody": True},
        "qid:Foo": {"qid": "Q3"}, "owiki:Bar: a title": {"qid": "none"}, "orthocal:Baz": {"qid": "Q4"},
        "saint:Q9": {"status": "approved", "name": "x"}}
    c = curation.corrections(decisions)
    assert c.feast == {"Q1": ["04-28"]} and c.feast_remove == {"Q1": ["05-11"], "Q2": ["01-17"]}
    assert (c.saint_qid, c.owiki_qid, c.orthocal_qid) == (
        {"Foo": "Q3"}, {"Bar: a title": "none", "Nobody": "none", "New": "none"}, {"Baz": "Q4"})
    assert c.owiki_name == {"Named": "Holy Martyr Pionius (250)"} and c.owiki_new == {"New"}
    for bad in ({}, {"qid": "Q1", "new": True}, {"name": " "}, {"new": False}):
        try:
            curation.check("owiki:T", bad)
        except ValueError:
            continue
        raise AssertionError(f"must be refused: {bad}")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "d.jsonl")
        cfg = SimpleNamespace(saints=SimpleNamespace(curation_path=path), corrections=None)
        curation.append(path, decisions)
        main._read_decisions(cfg)
        assert cfg.corrections == c
        curation.append(path, {"feast:Q2": {"remove": ["01-18"]}})
        main._read_decisions(cfg)
        assert cfg.corrections.feast_remove["Q2"] == ["01-18"], "each pass reads it again"
        cfg.saints.curation_path = None
        main._read_decisions(cfg)       # wiki, icons, notify: no decisions needed


def test_review_prints_lines_to_paste():
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        main._print_worklist(['A "b"'], ["Title"], [("One", "Two")],
                             [("N", "Q1", ["01-01"], ["01-02"])], [("M", "Q2", "01-14", "01-01", "X")])
    lines = [x for x in out.getvalue().splitlines() if x.startswith('# {"key"')]
    keys = [json.loads(x[2:].split("   # ")[0])["key"] for x in lines]
    assert keys == ['qid:A "b"', "owiki:Title", curation.pair_key("One", "Two"),
                    "feast:Q1", "feast:Q2"]
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "d.jsonl")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(out.getvalue())
        assert curation.load(path) == {}, "pasting the worklist decides nothing"


def test_page():
    items = build_items([saint(1, "Q1"), saint(2, None), saint(3, "Q3", bio_text=None)],
                        [icon(1, "http://x/a", None)], [{"icon_id": 1, "saint_id": 1}])
    i = curation.icon_key("http://x/a")
    assert [x["key"] for x in items] == ["saint:Q1", i]
    assert items[0]["alt_names"] == ["Wonderworker"], "searchable by other names"
    assert items[1]["suggested"] == ["saint:Q1"]
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "c.json")
        # A decision about something no longer in the database is kept.
        curation.append(path, {"saint:Q99": {"status": "approved", "name": "Gone"}})
        server = make_server(items, path, 0)
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def call(method, url, body=None, **headers):
            c = http.client.HTTPConnection("127.0.0.1", port)
            c.request(method, url, json.dumps(body) if body else None, headers)
            r = c.getresponse()
            return r.status, r.read()

        ok = {"key": i, "status": "approved", "name": " Nicholas ", "saints": ["saint:Q1"],
              "check": items[1]["check"]}
        assert call("GET", "/")[0] == 200
        assert b'"path"' not in call("GET", "/data")[1]
        assert call("POST", "/decide", ok, Origin="http://evil.example")[0] == 403
        assert call("GET", "/data", Host="evil.example")[0] == 403
        for bad in ({"status": "maybe"}, {"key": "icon:nope"}, {"name": " "},
                    {"saints": ["saint:nope"]}):
            assert call("POST", "/decide", {**ok, **bad})[0] == 400, bad
        assert set(curation.load(path)) == {"saint:Q99"}, "refused requests save nothing"
        assert call("POST", "/decide", ok, Origin=f"http://127.0.0.1:{port}")[0] == 200
        saved = curation.load(path)
        assert saved[i] == {"status": "approved", "name": "Nicholas", "saints": ["saint:Q1"]}
        assert "saint:Q99" in saved
        curation.append(path, {**saved, "saint:Q98": {"status": "approved", "name": "Outside"}})
        assert call("POST", "/decide", ok)[0] == 200
        assert "saint:Q98" in curation.load(path), "edits made outside the page survive"
        server.shutdown()
        server.server_close()


def test_pairs():
    def row(id, name, qid=None, days=None, merged_into=None):
        return {"id": id, "canonical_name": name, "qid": qid, "alt_names": [],
                "feast_day": days or [], "description": None,
                "bio_text": None, "merged_into": merged_into}
    rows = [row(1, "Mark of Ephesus", "Q1", ["01-19"]), row(2, "Mark, Bishop of Ephesus", None, ["06-23"]),
            row(3, "Kevin of Glendalough", "Q2", ["06-03"]), row(4, "Kevin, Abbot of Glendalough", None, ["06-03"]),
            row(5, "Marcos of Ephesus", merged_into=1), row(6, "Jonah", "Q3")]
    saints = build_saints(rows, {})
    ruled = {curation.pair_key("Q2", "Q3"): {"status": "different", "pair": ["Q2", "Q3"]}}
    items = build_pairs(plan(saints), saints, rows,
                        [{"claimed_as": "Marcos of Ephesus", "value": "01-19"}], ruled)
    got = {i["name"]: i for i in items}
    unclear = got["Mark, Bishop of Ephesus = Mark of Ephesus"]
    assert not unclear["auto"] and unclear["why"] == "Feast days differ."
    planned = got["Kevin, Abbot of Glendalough = Kevin of Glendalough"]
    assert planned["auto"] and not planned["joined"] and "06-03" in planned["why"]
    # Decided to be somebody else but not split yet: its row is blank, its claims aren't.
    apart = Plan([], [("Marcos of Ephesus", "Jonah")])
    side = build_pairs(apart, saints, rows, [{"claimed_as": "Marcos of Ephesus", "value": "01-19"}],
                       {})[0]["sides"][0]
    assert side["feast_days"] == ["01-19"], side
    done = got["Marcos of Ephesus = Mark of Ephesus"]
    assert done["joined"] and done["sides"][0]["feast_days"] == ["01-19"], "its own days"
    assert {i["key"] for i in items} > set(ruled), "a decided pair can be looked up again"
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "c.json")
        results = [([unclear], "1 joined"), RuntimeError("no database")]

        def apply():
            result = results.pop(0)
            if isinstance(result, Exception):
                raise result
            return result
        server = make_server(items, path, 0, apply)
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def call(method, url, body=None, **headers):
            c = http.client.HTTPConnection("127.0.0.1", port)
            c.request(method, url, body, headers)
            r = c.getresponse()
            return r.status, json.loads(r.read())

        def decide(status):
            return call("POST", "/decide", json.dumps({"key": unclear["key"], "status": status}))[0]
        assert decide("approved") == 400, "a pair is the same or different, not approved"
        assert decide("same") == 200
        assert curation.pairs(curation.load(path), curation.SAME) == [
            ("Mark, Bishop of Ephesus", "Q1")]
        assert call("POST", "/apply", Origin="http://evil.example")[0] == 403 and len(results) == 2
        assert call("POST", "/apply") == (200, {"message": "1 joined"})
        assert [i["key"] for i in call("GET", "/data")[1]["items"]] == [unclear["key"]], "reloaded"
        logging.disable(logging.CRITICAL)
        assert call("POST", "/apply") == (500, {"error": "no database"})
        logging.disable(logging.NOTSET)
        assert decide("different") == 200, "still works after a failure"
        server.shutdown()
        server.server_close()


def test_export():
    with tempfile.TemporaryDirectory() as d:
        def picture(name, size=(3000, 1500)):
            path = os.path.join(d, name)
            Image.new("RGB", size).save(path)
            return path
        images = os.path.join(d, "out")
        broken = os.path.join(d, "ccc.svg")
        with open(broken, "w") as fh:
            fh.write("<svg/>")
        saints = [saint(1, "Q1"), saint(2, "Q2"), saint(3, "Q3"), saint(4, None),
                  {**saint(5, "Q5"), "bio_attribution": None}]
        assert [curation.can_ship(s) for s in saints] == [True, True, True, False, False]
        assert [i["key"] for i in build_items(saints, [], [])] == ["saint:Q1", "saint:Q2", "saint:Q3"]
        icons = [icon(1, "u1", picture("aaa.png"), description="https://page"), icon(2, "u2", picture("bbb.png")),
                 icon(3, "u3", broken)]
        k = [curation.icon_key(x["uri"]) for x in icons]
        yes = {"status": "approved", "name": "Corrected"}
        decisions = {"saint:Q1": yes, "saint:Q5": yes, "saint:Q2": {**yes, "status": "rejected"},
                     k[0]: {**yes, "saints": ["saint:Q1", "saint:Q2", "saint:Q3"]},
                     k[2]: {**yes, "saints": []}}
        entries, links = export.build(saints, icons, decisions, images)
        # Q3 and the second icon are undecided; Q5 has no credit; the SVG can't be read.
        assert [e["id"] for e in entries] == ["saint:Q1", k[0]]
        assert entries[0]["name"] == "Corrected" and entries[0]["feast_days"] == "12-06"
        assert entries[0]["alt_names"] == "Wonderworker" and entries[1]["alt_names"] == ""
        assert "by-sa/4.0" in entries[0]["credit"]
        assert entries[1]["body"] == "" and "Source: https://page" in entries[1]["credit"]
        assert links == [(k[0], "saint:Q1")]
        with Image.open(os.path.join(images, "aaa.webp")) as im:
            assert im.size == (1200, 600)
        assert os.listdir(images) == ["aaa.webp"]

        db = os.path.join(d, "app.db")
        export.write(entries, links, db)
        conn = sqlite3.connect(db)
        assert conn.execute("SELECT count(*) FROM entries").fetchone() == (2,)
        conn.close()

        # Row ids are free to change when the database is rebuilt.
        renumbered = [{**s, "id": s["id"] + 50} for s in saints]
        assert export.build(renumbered, icons, decisions, images) == (entries, links)

        # Dropping out of the catalog keeps the file; rejecting takes it down.
        undecided = {n: v for n, v in decisions.items() if n != k[0]}
        export.build(saints, icons, undecided, images)
        assert os.listdir(images) == ["aaa.webp"]
        export.build(saints, icons, {**undecided, k[0]: {**yes, "status": "rejected"}}, images)
        assert os.listdir(images) == []


def test_a_refused_source_leaves_the_app():
    def claim(field, value, source):
        return {"saint_id": 1, "claimed_as": "Name", "field": field, "value": value, "source": source}
    saints = [{**saint(1, "Q1"), "feast_day": ["12-06", "05-09", "08-10"], "alt_names": ["Wonderworker", "Nikolaos"]},
              saint(2, "Q2")]
    claims = [claim("feast_day", "12-06", "orthocal_slavic"), claim("feast_day", "12-06", "wikipedia"),
              claim("feast_day", "05-09", "orthocal_greek"), claim("feast_day", "08-10", "oca"),
              claim("alt_names", "Wonderworker", "orthocal_slavic"), claim("alt_names", "Nikolaos", "wikipedia")]
    no = {"source:orthocal.info": {"may_release": "no", "terms": "Refused.", "on": "2027-01-05"}}
    left = export.without_refused(saints, claims, no)
    assert left[0]["feast_day"] == ["12-06", "08-10"], "given by Wikidata too, and by oca.org"
    assert left[0]["alt_names"] == ["Nikolaos"] and left[1] == saints[1]
    # The ledger adds the names of joined rows, with no claim that says so.
    saints[0]["alt_names"] += ["St Name, Abp.", "Name of Myra"]
    for source, called in (("orthocal_slavic", "St Name, Abp."), ("orthocal_greek", "Name of Myra"), ("oca", "Name of Myra")):
        claims.append({**claim("feast_day", "12-06", source), "claimed_as": called})
    assert export.without_refused(saints, claims, no)[0]["alt_names"] == ["Nikolaos", "Name of Myra"]
    held = {"source:orthocal.info": {"may_release": "unknown", "show": False, "on": "2027-01-05"}}
    assert export.without_refused(saints, claims, held) == saints, "only a refusal changes the app"


if __name__ == "__main__":
    test_decisions_file()
    test_undo()
    test_file_without_final_newline()
    test_damaged_line_is_named()
    test_corrections_from_decisions()
    test_review_prints_lines_to_paste()
    test_page()
    test_pairs()
    test_export()
    test_checked_person()
    test_what_an_icon_shows()
    test_no_feast()
    test_a_refused_source_leaves_the_app()
    print("curation self-check OK")
