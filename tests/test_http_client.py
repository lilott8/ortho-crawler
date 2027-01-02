"""Self-check for the one HTTP module, against a real local server. No internet.
Run: ./.venv/bin/python -m tests.test_http_client
"""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager

import aiohttp
from aiohttp import web

from ortho import ROOT
from ortho.net.http_client import Http, HttpError
from ortho.net.mediawiki import MediaWikiClient, api_pages
from ortho.net.ratelimit import RateLimiter


@asynccontextmanager
async def serving(*replies, timeout=5):
    """Yields (http, url, requests, waits). Each request gets the next reply; the
    last one repeats. Waits between tries are recorded, not slept."""
    requests, waits, now = [], [], [0.0]

    async def handler(request):
        requests.append(request)
        reply = replies[min(len(requests), len(replies)) - 1]
        if reply == "hang":
            await asyncio.sleep(1)
            return web.Response()
        status, body, headers = (list(reply) + ["", {}])[:3] if len(reply) < 3 else reply
        return web.Response(status=status, text=body, headers=headers)

    async def record(seconds):
        waits.append(seconds)
        now[0] += seconds
        await asyncio.sleep(0)

    app = web.Application()
    app.router.add_get("/", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout))
    try:
        yield (Http(session, RateLimiter(1000, 100), max_retries=2, sleep=record,
                    clock=lambda: now[0]),
               f"http://127.0.0.1:{port}/", requests, waits)
    finally:
        await session.close()
        await runner.cleanup()


async def failure(coro):
    try:
        await coro
    except HttpError as exc:
        return exc
    raise AssertionError("expected an HttpError")


async def test_server_errors_are_retried():
    async with serving((502,), (503,), (200, '{"ok": 1}')) as (http, url, requests, waits):
        assert await http.get_json(url) == {"ok": 1}
        assert len(requests) == 3 and 1 <= waits[0] <= 2 <= waits[1] <= 4, waits
        s = http.stats
        assert (s.http_attempts, s.retries, s.api_requests) == (3, 2, 1)


async def test_client_errors_are_final():
    for fetch in ("get_json", "get_bytes"):
        async with serving((404,)) as (http, url, requests, waits):
            exc = await failure(getattr(http, fetch)(url))
            assert exc.status == 404 and not exc.transient and len(requests) == 1


async def test_exhausted_errors_are_transient():
    async with serving((500,)) as (http, url, requests, waits):
        exc = await failure(http.get_bytes(url))
        assert exc.transient and exc.status == 500 and len(requests) == 3
    async with serving("hang", timeout=0.05) as (http, url, requests, waits):
        exc = await failure(http.get_json(url))
        assert exc.transient and exc.status is None and len(waits) == 2


async def test_429_waits_as_told():
    async with serving((429, "", {"Retry-After": "7"}), (200, "{}")) as (http, url, _, waits):
        assert await http.get_json(url) == {}
        assert len(waits) == 1 and 7 <= waits[0] <= 14, waits


async def test_429_without_a_time_waits_long():
    async with serving((429,), (429,), (200, "{}")) as (http, url, _, waits):
        assert await http.get_json(url) == {}
        assert 30 <= waits[0] <= 32 and 60 <= waits[1] <= 64, waits


async def test_429_holds_back_every_request_to_that_host():
    async with serving((429, "", {"Retry-After": "7"}), (200, "{}")) as (http, url, requests, _):
        advance, resume, held = http._sleep, asyncio.Event(), []

        async def wait(seconds):
            held.append(seconds)
            await resume.wait()
            await advance(seconds)
        http._sleep = wait
        tasks = [asyncio.ensure_future(http.get_json(url))]
        while len(held) < 1:
            await asyncio.sleep(0.001)
        tasks.append(asyncio.ensure_future(http.get_json(url)))
        while len(held) < 2 and len(requests) < 2:
            await asyncio.sleep(0.001)
        assert len(requests) == 1, "sent a request during the pause"
        resume.set()
        assert await asyncio.gather(*tasks) == [{}, {}] and len(requests) == 3


async def test_broken_json_is_retried():
    async with serving((200, "<html>busy"), (200, "{}")) as (http, url, requests, _):
        assert await http.get_json(url) == {} and len(requests) == 2


async def test_secrets_stay_out_of_errors():
    async with serving((403,)) as (http, url, _, _w):
        assert "hunter2" not in str(await failure(http.get_json(url, {"key": "hunter2"})))


async def test_conditional_bytes():
    async with serving((200, "img", {"ETag": '"v1"'}), (304,)) as (http, url, requests, _):
        first = await http.get_bytes(url)
        assert (first.data, first.etag) == (b"img", '"v1"')
        again = await http.get_bytes(url, etag=first.etag)
        assert again.data is None and again.etag == '"v1"'
        assert requests[1].headers["If-None-Match"] == '"v1"'
        assert http.stats.downloads == 1 and http.stats.download_bytes == 3


async def test_mediawiki_error_bodies():
    """MediaWiki reports failures as 200: a passing one is retried, a real one isn't."""
    for code in ("internal_api_error_DBQueryError", "cirrussearch-too-busy-error"):
        busy = '{"error": {"code": "%s"}}' % code
        async with serving((200, busy), (200, "{}")) as (http, url, requests, _):
            assert await MediaWikiClient(http, url).check_existing([1]) == set()
            assert len(requests) == 2
    async with serving((200, '{"error": {"code": "badtitle"}}')) as (http, url, requests, _):
        exc = await failure(MediaWikiClient(http, url).check_existing([1]))
        assert "badtitle" in str(exc) and not exc.transient and len(requests) == 1


async def test_mediawiki_continuation():
    first = '{"continue": {"cmcontinue": "x", "continue": "-||"}, "n": 1}'
    async with serving((200, first), (200, '{"n": 2}')) as (http, url, requests, _):
        assert [d["n"] async for d in api_pages(http, url, {"list": "categorymembers"})] == [1, 2]
        assert "cmcontinue" not in requests[0].query and requests[1].query["cmcontinue"] == "x"
        assert requests[1].query["list"] == "categorymembers"


def test_no_http_outside_the_module():
    files = [os.path.join(ROOT, "main.py")] + [
        os.path.join(folder, n) for folder, _, names in os.walk(os.path.join(ROOT, "ortho")) for n in names if n.endswith(".py")]
    assert len(files) > 40, "the modules moved"
    offenders = []
    for path in sorted(files):
        if os.path.basename(path) != "http_client.py":
            with open(path, encoding="utf-8") as fh:
                if "aiohttp" in fh.read().replace('"aiohttp"', ""):
                    offenders.append(os.path.relpath(path, ROOT))
    assert not offenders, f"{offenders} use aiohttp directly; go through http_client.Http"


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            result = test()
            if result is not None:
                asyncio.run(result)
    print("http client self-check OK")
