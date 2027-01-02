#!/usr/bin/env python3
"""Offline checks of the Runners page's server side, with a small script in place of main.py."""

import http.client
import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
import time

from ortho import ROOT
from ortho.review import runners
from ortho.config import load_config
from ortho.review.curate import make_server

CONF = os.path.join(ROOT, "scraper.conf")

# Reports its arguments, then does what the settings ask of it.
JOB = '''
import sys, time
print("2026-01-01 00:00:00,000 INFO    x: " + repr(sys.argv[1:]))
print("2026-01-01 00:00:00,000 INFO    x: [3/12 25.0% ETA 1m30s] Nicholas")
print("2026-01-01 00:00:00,000 WARNING x: hm")
if "wiki" in sys.argv: time.sleep(60)
if "notify" in sys.argv: sys.exit(3)
'''


def until(check, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return
        time.sleep(.02)
    raise AssertionError("took too long")


class Site:
    def __init__(self, folder):
        self.job = os.path.join(folder, "job.py")
        with open(self.job, "w") as fh:
            fh.write(JOB)
        self.folder, self.busy, self.refreshed = folder, threading.Lock(), 0
        self.runs = runners.Runs(CONF, "d.jsonl", os.path.join(folder, "runs"),
                                 [sys.executable, self.job])
        self.runs.begin(self.busy, self.refresh)

    def refresh(self):
        assert self.busy.locked(), "nobody may change saints meanwhile"
        self.refreshed += 1

    def card(self, name):
        return next(c for c in self.runs.view()["runners"] if c["id"] == name)

    def state(self, name):
        return self.card(name)["state"]


def refused(call, *args):
    try:
        call(*args)
    except ValueError as exc:
        return str(exc)
    raise AssertionError(f"accepted {args}")


def test_every_runner():
    """Every job is one main.py knows, with settings the config has and flags it accepts."""
    import main
    parser = main._build_parser()
    assert set(main._INGEST_FUNCS) | {"all", "stats", "review"} == set(runners.RUNNERS)
    with tempfile.TemporaryDirectory() as d:
        runs = runners.Runs(CONF, "d.jsonl", d)
        for card in runs.view()["runners"]:
            assert card["target"] and not card.get("problem"), card
            flags = {f["key"]: True for f in card["fields"] if f["key"] in runners.FLAGS}
            runs.configure(card["id"], flags)
            args = parser.parse_args(runs.command(card["id"])[2:])
            assert args.command == card["id"]
            load_config(args.config, dict(args.set))
            for flag in flags:
                assert getattr(args, flag) is True
        text = json.dumps(runs.view())
        assert "api_key" not in text and "password" not in text


def test_settings():
    with tempfile.TemporaryDirectory() as d:
        runs = runners.Runs(CONF, "d.jsonl", d)
        wiki = {"scraper.categories": [" Saints ", "Saints", 'Say "hi"'],
                "scraper.max_subcategory_depth": 2, "scraper.recrawl_after": "12 hours"}
        runs.configure("wiki", wiki)
        assert runs._settings["wiki"] == {"scraper.categories": ["Saints", 'Say "hi"'],
                                          "scraper.recrawl_after": "12 hours"}, "only what differs"
        config = load_config(CONF, {k: v for k, v in runs._settings["wiki"].items()})
        assert config.scraper.categories == ["Saints", 'Say "hi"']
        for name, bad in (
                ("wiki", {"scraper.categories": []}), ("wiki", {"scraper.categories": "Saints"}),
                ("wiki", {"scraper.max_subcategory_depth": True}),
                ("wiki", {"scraper.max_subcategory_depth": 99}),
                ("wiki", {"scraper.rate_limit.requests_per_second": 1000}),
                ("wiki", {"scraper.rate_limit.requests_per_second": float("nan")}),
                ("wiki", {"scraper.recrawl_after": "soon"}), ("wiki", {"repeat": "1 second"}),
                ("wiki", {"repeat": "1e400"}), ("wiki", {"repeat": "nan"}),
                ("wiki", {"database.path": "/x"}), ("wiki", {"saints.max_records": 3}),
                ("wiki", None), ("calendar", {"orthocal.year": 2025}),
                ("calendar", {"orthocal.traditions": ["klingon"]}), ("nope", {}), ([], {})):
            refused(runs.configure, name, bad)
        assert "scraper.recrawl_after" in runs._settings["wiki"], "a refusal changes nothing"
        # A source that is off may lack search terms without blocking the rest.
        runs.configure("icons", {"icons.sources.wikipedia.category": "Category:Eastern Orthodox icons",
                                 "icons.sources.met_api.enabled": True})
        assert runs._settings["icons"] == {"icons.sources.met_api.enabled": True}
        # "Run all" takes over the others' settings, but not their repeats.
        runs.configure("saints", {"saints.max_records": 7, "repeat": "1 day"})
        command = runs.command("all")
        assert "saints.max_records=7" in command and "icons.sources.met_api.enabled=true" in command
        assert "saints.enabled=true" not in command, "the config file decides what is on"
        assert "saints.enabled=true" in runs.command("saints")
        again = runners.Runs(CONF, "d.jsonl", d)
        assert again._settings == runs._settings, "remembered"
        runs.configure("wiki", {})
        assert runs._settings["wiki"] == {}


def test_running():
    with tempfile.TemporaryDirectory() as d:
        site = Site(d)
        runs = site.runs
        runs.start("wiki")
        until(lambda: (site.card("wiki")["last"] or {}).get("warnings"))
        card = site.card("wiki")
        assert card["state"] == "running"
        assert [card["last"][k] for k in ("done", "total", "eta")] == [3, 12, "1m30s"]
        assert "scraper.categories" not in runs.log_tail(card["last"]["id"]), "nothing was changed"
        refused(runs.start, "wiki")
        runs.start("saints")
        runs.start("dedupe")
        assert site.state("saints") == site.state("dedupe") == "queued", "one at a time"
        runs.stop("dedupe")
        assert site.state("dedupe") == "idle" and site.card("dedupe")["last"] is None
        runs.stop("wiki")
        until(lambda: site.state("saints") == "idle")
        assert site.card("wiki")["last"]["status"] == "stopped"
        assert site.card("saints")["last"]["status"] == "finished"
        assert site.refreshed == 1, "after saints, not after wiki"
        assert not site.busy.locked()

        with site.busy:                 # the site is changing saints itself
            runs.start("saints")
            time.sleep(.5)
            assert len(runs.view()["runs"]) == 2, "waits for it"
        until(lambda: len(runs.view()["runs"]) == 3 and site.state("saints") == "idle")

        runs.configure("notify", {"repeat": "1 minute"})
        runs.start("notify")
        until(lambda: site.state("notify") == "waiting")
        card = site.card("notify")
        assert card["last"]["status"] == "failed" and "3" in card["last"]["note"]
        assert 50 < card["due"] - time.time() <= 60
        with runs._cond:                # a minute later
            runs._waiting["notify"] -= 60
            runs._cond.notify_all()
        until(lambda: sum(r["runner"] == "notify" for r in runs.view()["runs"]) == 2)
        until(lambda: site.state("notify") == "waiting")
        runs.stop("notify")
        assert site.state("notify") == "idle"

        assert runs.log_tail("../state") is None and runs.log_tail("x") is None
        runs.start("wiki")
        until(lambda: site.card("wiki")["last"]["status"] == "running")
        pid = runs._proc.pid
        runs.close()
        try:
            os.kill(pid, 0)
            raise AssertionError("still running after the site closed")
        except ProcessLookupError:
            pass
        with open(os.path.join(d, "runs", "state.json")) as fh:
            assert json.load(fh)["runs"][-1]["status"] == "stopped"


def test_old_runs_and_damage():
    with tempfile.TemporaryDirectory() as d:
        run = {"id": "0", "runner": "wiki", "started": 1, "ended": None, "status": "running"}
        old = [{**run, "id": str(i)} for i in range(runners.KEEP_RUNS + 2)]
        open(os.path.join(d, "0.log"), "w").close()
        with open(os.path.join(d, "state.json"), "w") as fh:
            json.dump({"settings": {}, "runs": old}, fh)
        runs = runners.Runs(CONF, "d.jsonl", d)
        assert runs._runs[0]["status"] == "stopped", "the site was killed during it"
        runs.configure("wiki", {})
        assert len(runs._runs) == runners.KEEP_RUNS and not os.path.exists(os.path.join(d, "0.log"))
        with open(os.path.join(d, "state.json"), "w") as fh:
            fh.write("{")
        logging.disable(logging.CRITICAL)
        assert runners.Runs(CONF, "d.jsonl", d)._runs == []
        logging.disable(logging.NOTSET)
        assert os.path.exists(os.path.join(d, "state.json.bad"))


def test_orphan():
    """The real program stops by itself when the site is gone, even in a background shell."""
    with tempfile.TemporaryDirectory() as d:
        conf = os.path.join(d, "c.conf")
        with open(conf, "w") as fh:
            fh.write('scraper { api_url = "http://127.0.0.1:9/api.php", user_agent = "test", '
                     'categories = [] }\n'
                     f'database {{ backend = sqlite, path = "{d}/x.db" }}\n')
        proc = subprocess.Popen(
            [sys.executable, os.path.join(ROOT, "main.py"), "notify", "--config", conf, "--loop", "1h"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            env={**os.environ, runners.PORTAL_ENV: "1"})
        for line in proc.stdout:
            if "sleeping" in line and "done" in line:
                break
        proc.stdin.close()
        assert proc.wait(10) == 130, proc.stdout.read()
        proc.stdout.close()


def test_server():
    with tempfile.TemporaryDirectory() as d:
        job = os.path.join(d, "job.py")
        with open(job, "w") as fh:
            fh.write(JOB)
        runs = runners.Runs(CONF, "d.jsonl", os.path.join(d, "runs"), [sys.executable, job])
        fresh = [{"key": "saint:Q1", "kind": "saint", "name": "New"}]
        server = make_server([], os.path.join(d, "d.jsonl"), 0, merge=lambda join, split: fresh,
                             runs=runs)
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def call(method, url, body=None, **headers):
            c = http.client.HTTPConnection("127.0.0.1", port)
            c.request(method, url, json.dumps(body) if body else None, headers)
            r = c.getresponse()
            return r.status, json.loads(r.read())

        assert call("POST", "/runs/start", {"runner": "saints"}, Origin="http://evil.example")[0] == 403
        assert call("GET", "/runs")[1]["runs"] == []
        assert call("POST", "/runs/start", {"runner": "rm"})[0] == 400
        assert call("POST", "/runs/settings", {"runner": "saints",
                                               "settings": {"saints.max_records": 0}})[0] == 400
        assert call("POST", "/runs/settings", {"runner": "saints",
                                               "settings": {"saints.max_records": 5}})[0] == 200
        assert call("POST", "/runs/start", {"runner": "saints"})[0] == 200
        until(lambda: call("GET", "/data")[1]["items"] == fresh)
        run = call("GET", "/runs")[1]["runs"][0]
        assert run["settings"] == {"saints.max_records": 5}
        assert "saints.max_records=5" in call("GET", "/runs/log/" + run["id"])[1]["log"]
        assert call("GET", "/runs/log/nope")[0] == 404
        runs.close()
        server.shutdown()
        server.server_close()


def test_progress():
    def read(text):
        run = {"warnings": 0, "done": None, "total": None, "eta": None, "line": ""}
        runners.read_line(run, f"2026-01-01 00:00:00,000 INFO    ortho_scraper.x: {text}\n")
        return run["done"], run["total"], run["eta"]
    assert read("[5/1310  0.4% ETA 1h02m03s] Mark (rev 1, 2 KB, 0 media, 3 authors)") == (5, 1310, "1h02m03s")
    assert read("[owiki 25/300  8.3%] 4 matched so far in 3s.") == (25, 300, None)
    assert read("[life] read 50/200 items.") == (50, 200, None)
    assert read("[dedupe] looked up 50/90 titles on Wikipedia.") == (50, 90, None)
    assert read("[saints 7] Nicholas | qid=Q1") == (7, None, None)
    assert read("[saints] applied 3/4 feast correction(s).") == (None, None, None)


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok", name)
