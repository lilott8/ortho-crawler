"""The calendar of the Orthodox Church in America, read from oca.org.

One page per day, each entry with a title and a number of its own. Only those two are kept:
the texts and pictures are "all rights reserved". robots.txt asks for 10 seconds between
requests, so two years take about two hours; each day is saved, and a run that was stopped
carries on where it was.
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import re
from datetime import date, timedelta
from typing import Dict, List, Optional, Set, Tuple

from http_client import Http, HttpError
from orthocal import is_rubric

log = logging.getLogger("ortho_scraper.oca")

SOURCE = "oca"
SITE = "https://www.oca.org/saints/lives"
_ENTRY = re.compile(r'<h2 class="name">(.*?)<!--\s*(\d+)\s*-->', re.S)


def day_page(year: int, day: str) -> str:
    return f"{SITE}/{year}/{day[:2]}/{day[3:]}"


def read_page(page: str) -> List[Tuple[str, str]]:
    """(number, title) of each entry."""
    return [(number, " ".join(html.unescape(re.sub(r"<[^>]+>", "", title)).split()))
            for title, number in _ENTRY.findall(page)]


async def _read_day(http: Optional[Http], day: date, folder: str) -> Optional[List[Tuple[str, str]]]:
    """The day's entries, saved or from the site; None when they can't be had now.
    Without ``http`` only a saved day is read."""
    path = os.path.join(folder, f"{day}.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            return [tuple(e) for e in json.load(fh)]
    if http is None:
        return None
    try:
        got = await http.get_bytes(day_page(day.year, day.strftime("%m-%d")))
    except HttpError as exc:
        log.warning("[oca] %s: %s", day, exc)
        return None
    entries = read_page(got.data.decode("utf-8", "replace"))
    if not entries:             # every day has some: the page has changed, or is an error
        log.warning("[oca] %s: no entries found on the page.", day)
        return None

    def save() -> None:
        os.makedirs(folder, exist_ok=True)
        with open(path + ".new", "w", encoding="utf-8") as fh:
            json.dump(entries, fh, ensure_ascii=False)
        os.replace(path + ".new", path)
    await asyncio.to_thread(save)
    return entries


def _days(year: int) -> List[date]:
    first = date(year, 1, 1)
    return [first + timedelta(n) for n in range((date(year + 1, 1, 1) - first).days)]


async def fetch_calendar(http: Http, year: int, other_year: int, folder: str
                         ) -> Tuple[Dict[str, Set[str]], Set[str]]:
    """({title: {MM-DD, ...}}, days that couldn't be read) for a leap ``year``. An entry on
    another date in ``other_year`` moves with Pascha or the weekday, and is left out."""
    seen: Dict[int, Dict[str, Dict[str, str]]] = {}
    failed: Set[str] = set()
    in_a_row = 0
    for y in (year, other_year):
        seen[y] = {}
        for day in _days(y):
            entries = await _read_day(http, day, folder)
            in_a_row = 0 if entries is not None else in_a_row + 1
            if in_a_row == 5 and http:
                log.warning("[oca] five days in a row failed; using only what is saved.")
                http = None
            md = day.strftime("%m-%d")
            if entries is None:
                failed.add(md)
            else:
                seen[y][md] = dict(entries)
            if day.day == 1:
                log.info("[oca] reading %s.", day.strftime("%B %Y"))
    out: Dict[str, Set[str]] = {}
    for md, entries in seen[year].items():
        if md in failed:
            continue
        for number, title in entries.items():
            # A common year keeps the saints of February 29 the day before.
            fixed = md == "02-29" or number in seen[other_year].get(md, {})
            if fixed and title and not is_rubric(title):
                out.setdefault(title, set()).add(md)
    return out, failed
