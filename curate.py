"""Local approval page for the app's catalog (the ``curate`` subcommand).

Shows one saint, icon or pair of names that may be one saint at a time and writes each
decision to ``curation.json`` straight away. The catalog itself only changes when asked
to apply the decided pairs, which runs ``dedupe``.
"""

from __future__ import annotations

import json
import logging
import mimetypes
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, List, Optional, Tuple

import curation
import dedupe
from storage import Storage

log = logging.getLogger("ortho_scraper.curate")

PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "curate.html")
MAX_BODY = 64 * 1024


def build_items(saints: List[dict], icons: List[dict], links: List[dict]) -> List[dict]:
    """Everything that can be decided on, saints first so icons have something to
    link to. Saints need an identity and a bio; the rest can't ship anyway."""
    items, key_by_id = [], {}
    for s in saints:
        if not (s["qid"] and s["bio_text"]):
            continue
        key = key_by_id[s["id"]] = curation.saint_key(s["qid"])
        items.append({"key": key, "kind": "saint", "name": s["canonical_name"],
                      "alt_names": json.loads(s["alt_names"] or "[]"),
                      "text": s["bio_text"], "feast_days": json.loads(s["feast_day"] or "[]"),
                      "credit": s["bio_attribution"]})
    suggested = {}
    for link in links:
        if link["saint_id"] in key_by_id:
            suggested.setdefault(link["icon_id"], []).append(key_by_id[link["saint_id"]])
    for i in icons:
        items.append({"key": curation.icon_key(i["uri"]), "kind": "icon", "name": i["title"],
                      "text": i["description"] or "", "credit": i["attribution"],
                      "suggested": suggested.get(i["id"], []), "path": i["local_path"]})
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
                "other_names": json.loads(row["alt_names"] or "[]"),
                "text": row["bio_text"] or row["description"] or ""}

    out = {}

    def add(a, b, auto, joined=False, key=None):
        key = key or curation.pair_key(a["qid"] or a["canonical_name"],
                                       b["qid"] or b["canonical_name"])
        if key in out:
            return
        days = [own_days.get(r["canonical_name"], set()) if joined
                else set(json.loads(r["feast_day"] or "[]")) for r in (a, b)]
        s, t = by_name.get(a["canonical_name"]), by_name.get(b["canonical_name"])
        article = s.article if s and t and s.article == t.article else None
        out[key] = {"key": key, "kind": "pair", "auto": auto, "joined": joined,
                    "name": f"{a['canonical_name']} = {b['canonical_name']}",
                    "why": dedupe.why(*days, article), "sides": [side(a, days[0]), side(b, days[1])]}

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


# Runs ``dedupe``; returns the items as they are afterwards, and what it did.
Apply = Callable[[], Tuple[List[dict], str]]


def make_server(items: List[dict], decisions_path: str, port: int,
                apply: Optional[Apply] = None) -> ThreadingHTTPServer:
    decisions = curation.load(decisions_path)
    by_key = {i["key"]: i for i in items}
    lock = threading.Lock()
    applying = threading.Lock()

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
            if self.path == "/":
                with open(PAGE, "rb") as fh:
                    return self._reply(200, fh.read(), "text/html; charset=utf-8")
            if self.path == "/data":
                public = [{k: v for k, v in i.items() if k != "path"} for i in items]
                with lock:
                    body = json.dumps({"items": public, "decisions": decisions})
                return self._reply(200, body.encode("utf-8"))
            item = by_key.get(self.path[len("/image/"):]) if self.path.startswith("/image/") else None
            if item and item.get("path") and os.path.exists(item["path"]):
                with open(item["path"], "rb") as fh:
                    return self._reply(200, fh.read(), mimetypes.guess_type(item["path"])[0]
                                       or "application/octet-stream")
            self._reply(404, b"{}")

        def _apply(self) -> None:
            nonlocal items, by_key
            if not applying.acquire(blocking=False):
                return self._reply(409, b'{"error": "already running"}')
            try:
                items, message = apply()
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
            if not self._local() or self.path != "/decide":
                return self._reply(403, b"{}")
            try:
                length = int(self.headers.get("Content-Length", 0))
                if not 0 < length <= MAX_BODY:
                    raise ValueError("bad length")
                body = json.loads(self.rfile.read(length))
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
                    saints = [str(s) for s in body["saints"]]
                    if any(by_key.get(s, {}).get("kind") != "saint" for s in saints):
                        raise ValueError("unknown saint")
                    entry["saints"] = saints
            except (ValueError, KeyError, TypeError) as exc:
                return self._reply(400, json.dumps({"error": str(exc)}).encode("utf-8"))
            with lock:
                # Start from the file, so edits made outside this page aren't undone.
                current = {**curation.load(decisions_path), item["key"]: entry}
                curation.save(decisions_path, current)
                decisions.clear()
                decisions.update(current)
            self._reply(200, b"{}")

        def log_message(self, fmt, *args):
            log.debug(fmt, *args)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


async def load_items(db: Storage) -> List[dict]:
    return build_items(await db.export_saints(), await db.export_icons(),
                       await db.export_icon_saints())


def serve(items: List[dict], decisions_path: str, port: int, apply: Apply) -> None:
    server = make_server(items, decisions_path, port, apply)
    log.info("Open http://127.0.0.1:%d — decisions are saved to %s. Ctrl-C stops.",
             port, os.path.abspath(decisions_path))
    server.serve_forever()
