"""Local pages to audit the data set and approve the app's catalog (the ``curate`` subcommand).

``audit.html`` (``audit.Site``) is the front page. ``/approve`` shows one saint, icon or pair of names that may be one saint at a time and writes each
decision to ``decisions.jsonl`` straight away. The catalog itself only changes when asked
to apply the decided pairs, which runs ``dedupe``.
"""

from __future__ import annotations

import json
import logging
import mimetypes
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from datetime import date
from typing import Callable, List, Optional, Tuple

from ortho.review import audit
from ortho.review import curation
from ortho.saints.saint_names import why
from ortho.review import runners
from ortho.dataset.dataset import LISTS
from ortho.db.storage import Storage

log = logging.getLogger("ortho_scraper.curate")

_HERE = os.path.dirname(os.path.abspath(__file__))
PAGES = {"/approve": "curate.html", "/": "audit.html", "/audit_queue.js": "audit_queue.js",
         "/audit_pages.js": "audit_pages.js"}
BUSY = "a runner or another change is still writing saints; try again when it is done"
# A run reads the decisions when it starts.
CARRIED_OUT = ("saints are being written, or the last change to them went wrong, so this answer may be carried out already. "
               "Once that is over, “Separate” on the saint's page takes a join back, and “Approve for the app” changes the answer")
MAX_BODY = 1024 * 1024         # a whole life, or the sign-off of a saint with many facts


def build_items(saints: List[dict], icons: List[dict], links: List[dict]) -> List[dict]:
    """Everything that can be decided on, saints first so icons have something to
    link to. Only saints that can ship are offered."""
    items, key_by_id = [], {}
    for s in saints:
        if not curation.can_ship(s):
            continue
        key = key_by_id[s["id"]] = curation.saint_key(s["qid"])
        items.append({"key": key, "kind": "saint", "name": s["canonical_name"],
                      "alt_names": s["alt_names"],
                      "text": s["bio_text"], "feast_days": s["feast_day"],
                      "credit": s["bio_attribution"]})
    suggested = {}
    for link in links:
        if link["saint_id"] in key_by_id:
            suggested.setdefault(link["icon_id"], []).append(key_by_id[link["saint_id"]])
    for i in icons:
        items.append({"key": curation.icon_key(i["uri"]), "kind": "icon", "name": i["title"],
                      "text": i["description"] or "", "credit": i["attribution"],
                      "suggested": suggested.get(i["id"], []), "path": i["local_path"],
                      "license": i["license"], "uri": i["uri"], "check": audit.icon_facts(i)})
    return items


def build_pairs(plan, saints, rows: List[dict], claims: List[dict],
                decisions: dict) -> List[dict]:
    """Pairs of names to decide on: the unclear ones, those ``dedupe`` joins or has
    joined by itself (``auto``), and those already decided."""
    by_name = {s.name: s for s in saints}
    row_of = {k: r for r in rows for k in (r["qid"], r["canonical_name"]) if k}
    by_id = {r["id"]: r for r in rows}
    # A joined saint shows everybody's days, so compare what was claimed for each name.
    own_days = {}
    for c in claims:
        own_days.setdefault(c["claimed_as"], set()).add(c["value"])

    def side(row, days):
        return {"name": row["canonical_name"], "qid": row["qid"], "feast_days": sorted(days),
                "other_names": row["alt_names"],
                "text": row["bio_text"] or row["description"] or ""}

    out = {}

    def add(a, b, auto, joined=False, key=None):
        key = key or curation.pair_key(a["qid"] or a["canonical_name"],
                                       b["qid"] or b["canonical_name"])
        if key in out:
            return
        days = [own_days.get(r["canonical_name"], set()) if joined or r["merged_into"]
                else set(r["feast_day"]) for r in (a, b)]
        s, t = by_name.get(a["canonical_name"]), by_name.get(b["canonical_name"])
        article = s.article if s and t and s.article == t.article else None
        out[key] = {"key": key, "kind": "pair", "auto": auto, "joined": joined,
                    "name": f"{a['canonical_name']} = {b['canonical_name']}",
                    "why": why(*days, article), "sides": [side(a, days[0]), side(b, days[1])]}

    for a, b in plan.unsure:
        add(row_of[a], row_of[b], False)
    for a, b in plan.merges:
        add(row_of[a], row_of[b], True)
    for r in rows:
        if r["merged_into"]:
            add(r, by_id[r["merged_into"]], True, joined=True)
    for status in (curation.SAME, curation.DIFFERENT):
        for a, b in curation.pairs(decisions, status):
            if a in row_of and b in row_of:
                add(row_of[a], row_of[b], False, key=curation.pair_key(a, b))
    # Automatic ones with the least behind them first: a mistake is likeliest there.
    return sorted(out.values(), key=lambda p: p["auto"] and
                  ("Same feast" in p["why"]) + ("Wikipedia" in p["why"]))


# Merges names in the database, as (name, row id of the main saint), and splits others off;
# returns the items as they are afterwards.
Merge = Callable[[List[Tuple[str, int]], List[str]], List[dict]]
# Runs ``dedupe``; returns the items as they are afterwards, and what it did.
Apply = Callable[[], Tuple[List[dict], str]]


def make_server(items: List[dict], decisions_path: str, port: int,
                apply: Optional[Apply] = None, site: Optional[audit.Site] = None,
                merge: Optional[Merge] = None,
                runs: Optional[runners.Runs] = None) -> ThreadingHTTPServer:
    decisions = curation.load(decisions_path)
    by_key = {i["key"]: i for i in items}
    lock = site.lock if site else threading.RLock()
    applying = threading.Lock()         # held by whoever changes saints, runs included
    unread = False                      # saints may have changed and the site hasn't read them again

    def change(work: Callable):
        """What ``work`` returns; the site has read the database again if it does."""
        nonlocal unread
        unread = True
        done = work()
        unread = False
        return done

    def refresh() -> None:
        nonlocal items, by_key
        items = change(lambda: merge([], []))
        by_key = {i["key"]: i for i in items}

    def check_icon(key: str, entry: dict, check: dict) -> None:
        """ValueError unless the icon can be decided so. ``check``: what the page said about it."""
        item = by_key.get(key)
        if not item:
            raise ValueError("this icon is gone, or its license holds it back")
        if any(by_key.get(s, {}).get("kind") != "saint" for s in entry.get("saints", [])):
            raise ValueError("unknown saint")
        curation.check(key, entry)
        if entry["status"] == curation.APPROVED and check != item["check"]:
            raise ValueError("this icon changed since you looked at it; reload the page and look again")

    def write(entries: dict, expect: Optional[dict] = None) -> dict:
        """Add decisions; what each key said before, and says now. ValueError if undo ``expect``ed something else."""
        with lock:
            old = curation.load(decisions_path)
            audit.check_expected(old, entries, expect or {})
            curation.append(decisions_path, entries)
            # Read the file again, for edits made outside this page.
            current = curation.load(decisions_path)
            decisions.clear()
            decisions.update(current)
        return {"before": {k: old.get(k, {"undo": True}) for k in entries}, "saved": entries}

    class Handler(BaseHTTPRequestHandler):
        def _reply(self, status: int, body: bytes, ctype: str = "application/json") -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            # An approved file can be an SVG; opened directly, its scripts must not run.
            self.send_header("Content-Security-Policy",
                             "default-src 'self' 'unsafe-inline'"
                             + ("; sandbox" if ctype.startswith("image/") else ""))
            self.end_headers()
            self.wfile.write(body)

        def _local(self) -> bool:
            """Only this page may talk to us, not another site open in the browser."""
            port_ = self.server.server_address[1]
            hosts = {f"127.0.0.1:{port_}", f"localhost:{port_}"}
            origin = self.headers.get("Origin")
            return self.headers.get("Host") in hosts and (
                origin is None or origin in {f"http://{h}" for h in hosts})

        def do_GET(self):
            if not self._local():
                return self._reply(403, b"{}")
            if self.path in PAGES:
                with open(os.path.join(_HERE, PAGES[self.path]), "rb") as fh:
                    kind = "javascript" if self.path.endswith(".js") else "html"
                    return self._reply(200, fh.read(), f"text/{kind}; charset=utf-8")
            if site and (self.path in ("/audit", "/facts", "/history", "/lists", "/insights")
                         or self.path.startswith(("/saint/", "/saints/", "/work/"))):
                return self._audit()
            if runs and self.path == "/runs":
                try:
                    return self._json(200, runs.view())
                except (ValueError, OSError) as exc:
                    return self._json(500, {"error": str(exc)})
            if runs and self.path.startswith("/runs/log/"):
                text = runs.log_tail(self.path[len("/runs/log/"):])
                return self._json(404 if text is None else 200, {"log": text or ""})
            if self.path == "/data":
                public = [{k: v for k, v in i.items() if k != "path"} for i in items]
                try:
                    with lock:
                        current = curation.load(decisions_path)
                        decisions.clear()       # the audit page or an editor may have added some
                        decisions.update(current)
                        body = json.dumps({"items": public, "decisions": decisions})
                except ValueError as exc:
                    return self._json(500, {"error": str(exc)})
                return self._reply(200, body.encode("utf-8"))
            item = by_key.get(self.path[len("/image/"):]) if self.path.startswith("/image/") else None
            if item and item.get("path") and os.path.exists(item["path"]):
                with open(item["path"], "rb") as fh:
                    return self._reply(200, fh.read(), mimetypes.guess_type(item["path"])[0]
                                       or "application/octet-stream")
            self._reply(404, b"{}")

        def _json(self, status: int, value) -> None:
            self._reply(status, json.dumps(value).encode("utf-8"))

        def _audit(self) -> None:
            try:
                if self.path == "/audit":
                    with lock:
                        done = curation.load(decisions_path)
                    return self._json(200, site.summary([
                        i for i in items if i["kind"] == "pair" and not i["auto"] and i["key"] not in done]))
                if self.path == "/facts":
                    return self._json(200, site.current().fact_rows())
                if self.path == "/history":
                    return self._json(200, audit.history(decisions_path))
                if self.path == "/insights":
                    return self._json(200, site.insights())
                if self.path == "/lists":
                    return self._json(200, LISTS)
                if self.path.startswith("/saints/"):      # a list to sign off: never more than a page of it
                    ids = self.path[len("/saints/"):].split(",")
                    if len(ids) > 20:
                        return self._json(400, {"error": "At most 20 saints at a time."})
                    return self._json(200, [x for x in map(site.saint, ids) if x])
                if self.path.startswith("/work/"):
                    work = site.work(self.path[len("/work/"):])
                    return self._json(200 if work else 404, work or {"error": "There is no such book."})
                saint = site.saint(self.path[len("/saint/"):])
                return self._json(200 if saint else 404, saint or {"error": "There is no such saint."})
            except ValueError as exc:       # a damaged file: say which line, keep serving
                return self._json(500, {"error": str(exc)})

        def _body(self) -> dict:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= MAX_BODY:
                raise ValueError("bad length")
            return json.loads(self.rfile.read(length))

        def _save(self) -> None:
            try:
                body = self._body()
                try:
                    site.current()
                except (ValueError, OSError) as exc:    # a damaged file is no fault of the answer: the page tries again
                    return self._json(500, {"error": str(exc)})
                with lock:
                    if self.path == "/combine":
                        before = site.combine(body["keep"], body["others"])
                    elif self.path == "/move":
                        before = site.move(body["fact"], body["to"])
                    else:
                        before = self._answer(body)
                    saved = {k: site.model.decisions.get(k, {"undo": True}) for k in before}
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                return self._json(400, {"error": str(exc)})
            self._json(200, {"before": before, "saved": saved})

        def _answer(self, body: dict) -> dict:
            entries = body.get("decisions", {})
            # No run may start in between either.
            back = audit.unjoining(site.current().decisions, entries)
            if back and not applying.acquire(blocking=False):
                raise ValueError(CARRIED_OUT)
            try:
                if back and unread:
                    raise ValueError(CARRIED_OUT)
                return site.save(entries, body.get("add", []), body.get("again") is True, body.get("expect"))
            finally:
                if back:
                    applying.release()

        def _undo_icon(self, body: dict) -> None:
            """Take an icon's answer back. It may become approved only as if somebody approved what the page
            showed (``check``), and signed off only if that is still what was signed off then."""
            try:
                back = dict(body["undo"])
                key = next((k for k in back if k.startswith("icon:")), None)
                mark = f"checked:{key}"
                if key is None or back.keys() - {key, mark}:
                    raise ValueError("only the answer about one icon can be taken back here")
                if back[key].get("status") == curation.APPROVED:
                    check_icon(key, back[key], body["check"])
                if mark in back and back[mark].get("facts") != by_key.get(key, {}).get("check"):
                    back[mark] = {"undo": True}
                for k, d in back.items():
                    curation.check(k, d)
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                return self._json(400, {"error": str(exc)})
            self._write(back, body.get("expect"))

        def _write(self, entries: dict, expect: Optional[dict] = None) -> None:
            try:
                curation.load(decisions_path)
            except ValueError as exc:       # a damaged file is no fault of the answer
                return self._json(500, {"error": str(exc)})
            try:
                self._json(200, write(entries, expect))
            except (ValueError, TypeError) as exc:
                self._json(400, {"error": str(exc)})

        def _run(self) -> None:
            try:
                body = self._body()
                if self.path == "/runs/settings":
                    runs.configure(body["runner"], body["settings"])
                elif self.path == "/runs/start":
                    runs.start(body["runner"])
                else:
                    runs.stop(body["runner"])
            except (ValueError, KeyError, TypeError, OSError) as exc:
                return self._json(400, {"error": str(exc)})
            self._json(200, {})

        def _merge(self) -> None:
            """Join saints or separate them again: decided first, then done in the database.
            If that fails, "Apply to the database" still does it."""
            nonlocal items, by_key
            if not applying.acquire(blocking=False):
                return self._json(409, {"error": BUSY})
            try:
                body = self._body()
                if self.path == "/join":
                    todo = site.join(body["main"], body["others"]), []
                else:
                    todo = [], site.separate(body["main"], body["name"])
                done = change(lambda: merge(*todo))
                items, by_key = done, {i["key"]: i for i in done}
            except (ValueError, KeyError, TypeError) as exc:
                return self._json(400, {"error": str(exc)})
            except Exception as exc:  # noqa: BLE001 - tell the page, keep serving
                log.exception("Changing the database failed")
                return self._json(500, {"error": f"decided, but the database wasn't changed: {exc}"})
            finally:
                applying.release()
            self._json(200, {})

        def _apply(self) -> None:
            nonlocal items, by_key
            if not applying.acquire(blocking=False):
                return self._json(409, {"error": BUSY})
            try:
                items, message = change(apply)
                by_key = {i["key"]: i for i in items}
            except Exception as exc:  # noqa: BLE001 - tell the page, keep serving
                log.exception("Applying the decisions failed")
                return self._reply(500, json.dumps({"error": str(exc)}).encode("utf-8"))
            finally:
                applying.release()
            self._reply(200, json.dumps({"message": message}).encode("utf-8"))

        def do_POST(self):
            if self._local() and self.path == "/apply" and apply:
                return self._apply()
            if self._local() and self.path in ("/save", "/combine", "/move") and site:
                return self._save()
            if self._local() and runs and self.path in ("/runs/start", "/runs/stop", "/runs/settings"):
                return self._run()
            if self._local() and self.path in ("/join", "/separate") and site and merge:
                return self._merge()
            if not self._local() or self.path != "/decide":
                return self._reply(403, b"{}")
            entries = {}
            try:
                body = self._body()
                if "undo" in body:
                    return self._undo_icon(body)
                item = by_key[body["key"]]
                pair = item["kind"] == "pair"
                if body["status"] not in ((curation.SAME, curation.DIFFERENT) if pair
                                          else (curation.APPROVED, curation.REJECTED)):
                    raise ValueError("bad status")
                entry = {"status": body["status"],
                         "name": item["name"] if pair else str(body["name"]).strip()}
                if pair:
                    entry["pair"] = [s["qid"] or s["name"] for s in item["sides"]]
                if not entry["name"]:
                    raise ValueError("a name is needed")
                if item["kind"] == "icon":
                    saints = entry["saints"] = [str(s) for s in body["saints"]]
                    # /approve only knows saints, and keeps what was said about the rest.
                    before = {f: v for f, v in decisions.get(item["key"], {}).items()
                              if f == "feasts" or f == "nobody" and not saints}
                    entry.update({f: body.get(f, before.get(f)) for f in ("feasts", "nobody")
                                  if body.get(f, before.get(f))})
                    check_icon(item["key"], entry, body.get("check"))
                    if entry["status"] == curation.APPROVED:
                        # Approving is signing off what was on the page.
                        entries[f"checked:{item['key']}"] = {
                            "facts": item["check"], "on": date.today().isoformat()}
                entries[item["key"]] = entry
            except (ValueError, KeyError, TypeError) as exc:
                return self._reply(400, json.dumps({"error": str(exc)}).encode("utf-8"))
            self._write(entries)

        def log_message(self, fmt, *args):
            log.debug(fmt, *args)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    if runs:
        runs.begin(applying, refresh)
    return server


async def load_items(db: Storage) -> List[dict]:
    return build_items(await db.export_saints(), await db.export_icons(),
                       await db.export_icon_saints())


def serve(items: List[dict], decisions_path: str, port: int, apply: Apply, site: audit.Site,
          merge: Merge, runs: runners.Runs) -> None:
    server = make_server(items, decisions_path, port, apply, site, merge, runs)
    log.info("Open http://127.0.0.1:%d — decisions are saved to %s. Ctrl-C stops.",
             port, os.path.abspath(decisions_path))
    try:
        server.serve_forever()
    finally:
        runs.close()
