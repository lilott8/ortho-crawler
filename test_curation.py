"""Self-check for the approval page and the app export. Offline.
Run: ./.venv/bin/python test_curation.py
"""

from __future__ import annotations

import http.client
import json
import logging
import os
import sqlite3
import tempfile
import threading

from PIL import Image

import curation
import export
from curate import build_items, build_pairs, make_server
from dedupe import build_saints, plan


def saint(id, qid, name="Name", **kw):
    return {"id": id, "qid": qid, "canonical_name": name, "feast_day": '["12-06"]',
            "alt_names": '["Wonderworker"]',
            "bio_text": "Bio.", "bio_license": "CC-BY-SA-4.0",
            "bio_attribution": f'"{name}", Wikipedia', **kw}


def icon(id, uri, path, **kw):
    return {"id": id, "uri": uri, "title": "Icon", "description": None, "license": "PD",
            "attribution": "Museum", "local_path": path, **kw}


def test_file():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "c.json")
        assert curation.load(path) == {}
        curation.save(path, {"saint:Q1": {"status": "approved", "name": "Ж"}})
        assert curation.load(path)["saint:Q1"]["name"] == "Ж"
        with open(path, "w") as fh:
            fh.write("{ damaged")
        try:
            curation.load(path)
        except ValueError:
            pass
        else:
            raise AssertionError("a damaged file must stop the run")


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
        curation.save(path, {"saint:Q99": {"status": "approved", "name": "Gone"}})
        server = make_server(items, path, 0)
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def call(method, url, body=None, **headers):
            c = http.client.HTTPConnection("127.0.0.1", port)
            c.request(method, url, json.dumps(body) if body else None, headers)
            r = c.getresponse()
            return r.status, r.read()

        ok = {"key": i, "status": "approved", "name": " Nicholas ", "saints": ["saint:Q1"]}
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
        curation.save(path, {**saved, "saint:Q98": {"status": "approved", "name": "Outside"}})
        assert call("POST", "/decide", ok)[0] == 200
        assert "saint:Q98" in curation.load(path), "edits made outside the page survive"
        server.shutdown()
        server.server_close()


def test_pairs():
    def row(id, name, qid=None, days=None, merged_into=None):
        return {"id": id, "canonical_name": name, "qid": qid, "alt_names": None,
                "feast_day": json.dumps(days) if days else None, "description": None,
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
        saints = [saint(1, "Q1"), saint(2, "Q2"), saint(3, "Q3"), saint(4, None)]
        icons = [icon(1, "u1", picture("aaa.png"), description="https://page"), icon(2, "u2", picture("bbb.png")),
                 icon(3, "u3", broken)]
        k = [curation.icon_key(x["uri"]) for x in icons]
        yes = {"status": "approved", "name": "Corrected"}
        decisions = {"saint:Q1": yes, "saint:Q2": {**yes, "status": "rejected"},
                     k[0]: {**yes, "saints": ["saint:Q1", "saint:Q2", "saint:Q3"]},
                     k[2]: {**yes, "saints": []}}
        entries, links = export.build(saints, icons, decisions, images)
        # Q3 and the second icon are undecided; the SVG can't be read.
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


if __name__ == "__main__":
    test_file()
    test_page()
    test_pairs()
    test_export()
    print("curation self-check OK")
