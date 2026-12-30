"""Self-check for the automatic saint decisions. Offline.
Run: ./.venv/bin/python test_saint_rule.py
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from collections import Counter

import curation
import icon_sources
import saint_sources
from icon_sources import _HttpJson
from ratelimit import RateLimiter
from saint_rule import classify

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_saint_rule.json")
YES, NO = curation.APPROVED, curation.REJECTED


def test_rule():
    assert classify(["Q5"], True, "") == YES
    assert classify(["Q515"], False, "A city named after a saint.") == NO
    assert classify(["Q5"], False, "She is venerated in Kiev.") == YES
    assert classify(["Q5"], False, "King of Judea.") is None
    assert classify(["Q5"], False, "Born in Saintes.") is None, "whole words only"
    assert classify(["Q5"], False, "He founded Saint Petersburg.") is None
    assert classify(["Q51621"], True, "") is None, "not a person, but has a feast"
    assert classify([], False, "A way of life.") == NO
    assert classify([], False, "An early martyr.") is None, "untyped, but may be a saint"
    assert classify(None, False, "a saint") is None, "a failed lookup is not a no"


def test_replay():
    """The 475 decisions made by hand, as of 2026-12-28."""
    with open(FIXTURE, encoding="utf-8") as fh:
        rows = json.load(fh)
    got = Counter((r["hand"], classify(r["types"], r["marked"], "saint" if r["said"] else ""))
                  for r in rows)
    print(dict(got))
    assert len(rows) == 475
    assert got[NO, YES] <= 9, "approved by the rule, rejected by hand"
    assert got[YES, NO] <= 3, "rejected by the rule, approved by hand"
    assert got[YES, None] + got[NO, None] <= 20, "left to decide"


def test_hand_decisions_win():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "c.json")
        hand = {"status": NO, "name": "By hand"}
        curation.save(path, {"saint:Q1": hand})
        new = {"saint:Q1": {"status": YES, "name": "x"}, "saint:Q2": {"status": YES, "name": "Two"}}
        assert curation.add_auto(path, new) == 1
        want = {"saint:Q1": hand, "saint:Q2": {"status": YES, "name": "Two", "auto": True}}
        assert curation.load(path) == want
        flipped = {"saint:Q2": {"status": NO, "name": "Two"}}
        assert curation.add_auto(path, flipped) == 0
        assert curation.load(path) == want, "a decision never flips by itself"


class FakeHttp:
    def __init__(self, reply):
        self.reply = reply

    async def get(self, url, params=None):
        return self.reply


async def test_facts():
    def claim(q):
        return {"mainsnak": {"datavalue": {"value": {"id": q}}}}
    entity = {"claims": {"P31": [claim("Q5")], "P411": [claim("Q43115")],
                         "P841": [{"mainsnak": {"snaktype": "somevalue"}}]}}
    facts = await saint_sources.fetch_wikidata_facts("Q1", FakeHttp({"entities": {"Q1": entity}}))
    assert facts.types == ["Q5"] and facts.marked and facts.feast_qids == []
    assert await saint_sources.fetch_wikidata_facts("Q1", FakeHttp({"error": {}})) is None


async def test_429_waits():
    """Too many requests means wait as told, not skip the saint."""
    from aiohttp import ClientSession, web
    hits, waits = [], []

    async def handler(request):
        hits.append(1)
        if len(hits) == 1:
            return web.Response(status=429, headers={"Retry-After": "7"})
        return web.json_response({"ok": True})

    async def no_sleep(seconds):
        waits.append(seconds)

    app = web.Application()
    app.router.add_get("/", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    real = icon_sources.asyncio
    icon_sources.asyncio = type("A", (), {"sleep": staticmethod(no_sleep),
                                          "TimeoutError": asyncio.TimeoutError})
    try:
        async with ClientSession() as session:
            http = _HttpJson(session, RateLimiter(100, 10))
            assert await http.get(f"http://127.0.0.1:{port}/") == {"ok": True}
    finally:
        icon_sources.asyncio = real
        await runner.cleanup()
    assert len(waits) == 1 and 7 <= waits[0] <= 8, waits


if __name__ == "__main__":
    test_rule()
    test_replay()
    test_hand_decisions_win()
    asyncio.run(test_facts())
    asyncio.run(test_429_waits())
    print("saint rule self-check OK")
