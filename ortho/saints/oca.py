"""The calendar of the Orthodox Church in America, read from oca.org.

One page per day, each entry with a title and a number of its own. Only those two are kept:
the texts and pictures are "all rights reserved". robots.txt asks for 10 seconds between
requests, which makes two years two hours, so each run reads some of it, saves it, and
the next goes on from there.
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

from ortho.net.http_client import Http, HttpError
from ortho.saints.orthocal import is_rubric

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


def _saved(day: date, folder: str) -> Optional[List[Tuple[str, str]]]:
    try:
        with open(_path(day, folder), encoding="utf-8") as fh:
            return [tuple(e) for e in json.load(fh)]
    except FileNotFoundError:
        return None


def _path(day: date, folder: str) -> str:
    return os.path.join(folder, f"{day}.json")


async def _ask(http: Http, day: date, folder: str) -> Optional[List[Tuple[str, str]]]:
    """The day's entries from the site, saved for next time; None when it didn't work."""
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
        path = _path(day, folder)
        with open(path + ".new", "w", encoding="utf-8") as fh:
            json.dump(entries, fh, ensure_ascii=False)
        os.replace(path + ".new", path)
    await asyncio.to_thread(save)
    return entries


async def fetch_calendar(http: Http, year: int, other_year: int, folder: str, pages: int
                         ) -> Tuple[Dict[str, Set[str]], Set[str]]:
    """({title: {MM-DD, ...}}, days not read yet) for a leap ``year``. An entry on another
    date in ``other_year`` moves with Pascha or the weekday, and is left out. Asks for at
    most ``pages`` days; the next run goes on from there."""
    out: Dict[str, Set[str]] = {}
    unread: Set[str] = set()
    asked = in_a_row = 0
    first = date(year, 1, 1)
    for n in range(366):
        day = first + timedelta(n)
        md = day.strftime("%m-%d")
        # A common year keeps the saints of February 29 the day before, so nothing to compare.
        dates = [day] if md == "02-29" else [day, day.replace(year=other_year)]
        read = []
        for d in dates:         # both years together, so that each day read can be used
            entries = await asyncio.to_thread(_saved, d, folder)
            if entries is None and asked < pages and in_a_row < 5:
                asked += 1
                entries = await _ask(http, d, folder)
                in_a_row = in_a_row + 1 if entries is None else 0
                if in_a_row == 5:
                    log.warning("[oca] five days in a row failed; using only what is saved.")
            read.append(entries)
        if None in read:
            unread.add(md)
            continue
        there = {number for number, _ in read[-1]}
        for number, title in read[0]:
            if number in there and title and not is_rubric(title):
                out.setdefault(title, set()).add(md)
    log.info("[oca] asked for %d page(s); %d of 366 days read so far.", asked, 366 - len(unread))
    return out, unread
