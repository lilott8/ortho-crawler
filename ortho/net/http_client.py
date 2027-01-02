"""Every outbound request goes through here.

One policy, for JSON and for files: requests are rate-limited; 5xx, 429, network
errors, timeouts and broken JSON are retried with jittered exponential backoff;
any other 4xx is final. A 429 holds back every request to that host. Whatever goes
wrong, callers see :class:`HttpError`.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, AsyncIterator, Awaitable, Callable, Dict, Mapping, Optional
from urllib.parse import urlsplit

import aiohttp

from ortho.config import HttpConfig
from ortho.net.ratelimit import RateLimiter

log = logging.getLogger("ortho_scraper.http")

# Longest we'll sit out a 429, in seconds; Wikipedia asks for up to a minute.
MAX_RETRY_AFTER = 120
# First wait after a 429 that doesn't say how long; doubles with each try.
DEFAULT_RETRY_AFTER = 30


class HttpError(Exception):
    """A request that failed for good. ``status`` is None when no usable answer came."""

    def __init__(self, message: str, status: Optional[int] = None, retry_after: str = ""):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after

    @property
    def transient(self) -> bool:
        """Worth another try, now or on the next run; otherwise the object is gone
        or refused."""
        return self.status is None or self.status >= 500 or self.status == 429


@dataclass
class HttpStats:
    """Cumulative counters for run reporting."""
    api_requests: int = 0       # successful JSON requests
    http_attempts: int = 0      # total GET attempts (JSON + downloads, incl. retries)
    retries: int = 0            # retried attempts
    downloads: int = 0          # successful file downloads
    download_bytes: int = 0     # bytes downloaded


@dataclass
class Download:
    data: Optional[bytes]       # None: unchanged since the etag you sent
    etag: Optional[str]


class Http:
    def __init__(self, session: aiohttp.ClientSession, limiter: RateLimiter,
                 max_retries: int = 3, retry_backoff: float = 1.0,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 clock: Callable[[], float] = time.monotonic):
        self._session = session
        self._limiter = limiter
        self._max_retries = max_retries
        self._retry_backoff = retry_backoff
        self._sleep = sleep
        self._clock = clock
        self._paused_until: Dict[str, float] = {}   # by host, after a 429
        self.stats = HttpStats()

    async def get_json(self, url: str, params: Optional[dict] = None,
                       retry_if: Callable[[Any], bool] = lambda data: False) -> Any:
        """The decoded body. ``retry_if`` marks bodies that report a passing failure
        with status 200, as MediaWiki does."""
        async def read(resp):
            # Some servers label JSON as text; go by the body, not the header.
            data = json.loads(await resp.text())
            if retry_if(data):
                raise HttpError(f"GET {url}: temporary error in the answer")
            return data
        data = await self._get(url, params, {}, read)
        self.stats.api_requests += 1
        return data

    async def get_bytes(self, url: str, etag: Optional[str] = None) -> Download:
        """A file. With ``etag``, an unchanged one comes back without data."""
        async def read(resp):
            if resp.status == 304:
                return Download(None, etag)
            return Download(await resp.read(), resp.headers.get("ETag"))
        got = await self._get(url, None, {"If-None-Match": etag} if etag else {}, read)
        if got.data is not None:
            self.stats.downloads += 1
            self.stats.download_bytes += len(got.data)
        return got

    async def get_headers(self, url: str) -> Mapping[str, str]:
        """Only the headers of the answer; a redirect isn't followed."""
        async def read(resp):
            return resp.headers
        return await self._get(url, None, {}, read, "HEAD")

    async def _get(self, url: str, params, headers, read, method: str = "GET"):
        host = urlsplit(url).netloc
        attempt = 0
        while True:
            attempt += 1
            self.stats.http_attempts += 1
            try:
                async with self._limiter:
                    # Checked last, so requests that were already queued wait too.
                    while (left := self._paused_until.get(host, 0.0) - self._clock()) > 0:
                        await self._sleep(left)
                    async with self._session.request(method, url, params=params, headers=headers,
                                                     allow_redirects=method == "GET") as resp:
                        if resp.status >= 400:
                            raise HttpError(f"GET {url}: HTTP {resp.status}", resp.status,
                                            resp.headers.get("Retry-After", ""))
                        return await read(resp)
            except HttpError as exc:
                error = exc
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
                # Only the kind: messages can hold the full address, keys included.
                error = HttpError(f"GET {url}: {type(exc).__name__}")
            if not error.transient:
                raise error
            if attempt > self._max_retries:
                log.warning("Giving up after %d attempts: %s", attempt, error)
                raise error
            self.stats.retries += 1
            delay = self._retry_backoff * (2 ** (attempt - 1))
            if error.status == 429:
                told = int(error.retry_after) if error.retry_after.isdigit() \
                    else DEFAULT_RETRY_AFTER * 2 ** (attempt - 1)
                delay = max(delay, min(told, MAX_RETRY_AFTER))
            delay += random.uniform(0, self._retry_backoff * (2 ** (attempt - 1)))
            log.debug("%s; retry %d/%d in %.1fs", error, attempt, self._max_retries, delay)
            if error.status == 429:
                self._paused_until[host] = max(self._paused_until.get(host, 0.0),
                                               self._clock() + delay)
            else:
                await self._sleep(delay)


@asynccontextmanager
async def open_session(user_agent: str, cfg: HttpConfig) -> AsyncIterator[aiohttp.ClientSession]:
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=cfg.timeout),
                                     headers={"User-Agent": user_agent}) as session:
        yield session


@asynccontextmanager
async def open_http(user_agent: str, cfg: HttpConfig,
                    limiter: RateLimiter) -> AsyncIterator[Http]:
    """An :class:`Http` with its own session, for callers that need just one."""
    async with open_session(user_agent, cfg) as session:
        yield Http(session, limiter, cfg.max_retries, cfg.retry_backoff)
