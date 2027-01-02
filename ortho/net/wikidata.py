"""Everything we ask of Wikidata, and how to read its answers. The one place that knows its API,
and which of an item's statements count: call this, never ``WIKIDATA_API_URL`` directly.

Its texts and facts are CC0. Never use its query service, which asks programs to stay away.
Self-check: tests/test_wikidata.py
"""

from __future__ import annotations

import logging
import re
from typing import Dict, Iterable, List, Optional, Set, Tuple

from ortho.net.http_client import Http, HttpError
from ortho.net.mediawiki import WIKIDATA_API_URL, ApiError, api_get, api_pages

log = logging.getLogger("ortho_scraper.wikidata")

LICENSE = "CC0"
BATCH_SIZE = 50                                 # the most wbgetentities takes
_EARLIEST, _LATEST, _UNSURE = "P1319", "P1326", "P1480"
_DAY, _MONTH, _YEAR, _DECADE, _CENTURY = 11, 10, 9, 8, 7            # Wikidata's precisions
_CALENDARS = {"Q1985786": "julian", "Q1985727": "gregorian"}


# --- Reading an item ---------------------------------------------------------

def best(entity: dict, prop: str) -> List[dict]:
    """The statements Wikidata's editors stand by: the preferred ones, or else all but the
    deprecated."""
    them = (entity.get("claims") or {}).get(prop) or []
    return ([c for c in them if c.get("rank") == "preferred"]
            or [c for c in them if c.get("rank") != "deprecated"])


def _value(snak: dict) -> dict:
    return (snak.get("datavalue") or {}).get("value") or {}


def standing(entity: dict, prop: str) -> List[dict]:
    """Every statement not withdrawn, for what can have several true answers: a saint has a feast
    day in each tradition, and a preferred one doesn't make the others wrong."""
    return [c for c in (entity.get("claims") or {}).get(prop) or [] if c.get("rank") != "deprecated"]


def value_in(statement: dict):
    """What a statement says; None for "unknown"."""
    return ((statement.get("mainsnak") or {}).get("datavalue") or {}).get("value")


def id_in(statement: dict) -> Optional[str]:
    """The item a statement names; None for "unknown", which has a random name instead."""
    value = value_in(statement)
    id_ = value.get("id") if isinstance(value, dict) else None
    return id_ if id_ and is_id(id_) else None


def is_id(text: str) -> bool:
    return bool(re.fullmatch(r"Q\d+", text))


def ids_of(entity: dict, prop: str) -> List[str]:
    """The items that ``best`` names."""
    return [q for q in map(id_in, best(entity, prop)) if q]


def all_ids_of(entity: dict, prop: str) -> List[str]:
    """The items that ``standing`` names, each once."""
    return list(dict.fromkeys(q for q in map(id_in, standing(entity, prop)) if q))


def label(entity: dict) -> Optional[str]:
    return ((entity.get("labels") or {}).get("en") or {}).get("value")


def _year(time: str) -> int:
    """EDTF's year. Wikidata has no year 0, so its -0904 is 904 BC and EDTF's -0903."""
    year = int(time[0] + time[1:].split("-")[0])
    return year if year > 0 else year + 1


def _digits(year: int) -> str:
    return f"{'-' if year < 0 else ''}{abs(year):04d}"


def _bound(statement: dict, prop: str) -> Optional[str]:
    """The year a "not before" or "not after" gives."""
    for snak in (statement.get("qualifiers") or {}).get(prop) or []:
        value = _value(snak)
        if value.get("precision", 0) >= _YEAR:
            return _digits(_year(value["time"]))
    return None


def edtf(statement: dict) -> Tuple[Optional[str], Optional[str]]:
    """(date, calendar) of a statement; (None, None) when it can't be written exactly.
    The calendar is only given for a full date: a year is the same in both, nearly always."""
    early, late = _bound(statement, _EARLIEST), _bound(statement, _LATEST)
    value = _value(statement.get("mainsnak") or {})
    precision = value.get("precision", 0)
    if precision < _YEAR and late:
        return (f"[{early}..{late}]" if early and int(early) < int(late)
                else late if early == late else None if early else f"[..{late}]"), None
    if precision < _CENTURY:
        return None, None
    year = _year(value["time"])
    if precision < _YEAR:
        if year <= 0:
            return None, None
        if precision == _DECADE:
            return f"[{_digits(year // 10 * 10)}..{_digits(year // 10 * 10 + 9)}]", None
        return f"{(year - 1) // 100:02d}XX", None       # 1500 and 1450 both mean the 15th
    if (statement.get("qualifiers") or {}).get(_UNSURE):
        return f"{_digits(year)}~", None
    month, day = value["time"].lstrip("+-").split("T")[0].split("-")[1:]
    if precision == _DAY:
        return f"{_digits(year)}-{month}-{day}", _CALENDARS.get(
            value.get("calendarmodel", "").rsplit("/", 1)[-1])
    return f"{_digits(year)}-{month}" if precision == _MONTH else _digits(year), None


# --- Asking ------------------------------------------------------------------

async def _ask(http: Http, qids: List[str], props: str, languages: str = "en") -> Dict[str, dict]:
    """At most ``BATCH_SIZE`` items. HttpError if they can't be read."""
    data = await api_get(http, WIKIDATA_API_URL, {
        "action": "wbgetentities", "ids": "|".join(qids), "props": props, "languages": languages})
    return {q: e for q, e in (data.get("entities") or {}).items() if "missing" not in e}


async def fetch_entity(http: Http, qid: str, props: str) -> Optional[dict]:
    """One item, None if there is no such item. HttpError if it can't be read."""
    try:
        return (await _ask(http, [qid], props)).get(qid)
    except ApiError as exc:
        if exc.code != "no-such-entity":
            raise
        return None             # deleted: an answer, not an outage


async def fetch_entities(http: Http, qids: Iterable[str], props: str, who: str,
                         languages: str = "en") -> Dict[str, dict]:
    """What Wikidata has on each id. One missing here wasn't answered, which isn't the same
    as having no facts. ``who`` asks, for the log."""
    wanted, out = sorted(set(qids)), {}
    for i in range(0, len(wanted), BATCH_SIZE):
        batch = wanted[i:i + BATCH_SIZE]
        try:
            out.update(await _ask(http, batch, props, languages))
        except HttpError as exc:
            log.warning("[%s] %d item(s) couldn't be read: %s", who, len(batch), exc)
            continue
        log.info("[%s] read %d/%d items.", who, min(i + BATCH_SIZE, len(wanted)), len(wanted))
    return out


async def resolve_qid(label: str, http) -> Optional[str]:
    """Resolve a free-text saint label to a Wikidata QID (identity anchor).

    ``http`` is any object exposing ``async get_json(url, params) -> dict`` (e.g.
    ``http_client.Http``), so this is shared by the icon pipeline. Returns
    None when there's no confident hit — the caller treats that as needs-review. A
    failed lookup raises, so it can't pass for "no such saint".
    """
    label = (label or "").strip()
    if not label:
        return None
    data = await api_get(http, WIKIDATA_API_URL, {
        "action": "wbsearchentities", "search": label, "language": "en",
        "limit": 1, "type": "item"})
    hits = data.get("search") or []
    return hits[0].get("id") if hits else None


async def items_with(http, statement: str) -> Set[str]:
    """The Wikidata ids that have a statement ("P7819"), or one of several ("P802=Q1|P1066=Q1").
    By the search of its API: its query service asks programs to stay away."""
    found: Set[str] = set()
    async for data in api_pages(http, WIKIDATA_API_URL, {
            "action": "query", "list": "search", "srsearch": f"haswbstatement:{statement}", "srnamespace": 0,
            "srlimit": "max", "srprop": "", "srinfo": ""}):
        found |= {hit["title"] for hit in data["query"]["search"]}
    return found


async def orthodoxwiki_pages(http: Http) -> Dict[int, Set[str]]:
    """{number of an OrthodoxWiki page: the Wikidata ids that name it (P7819)}. All or nothing:
    HttpError if any part of it can't be read."""
    items, found = sorted(await items_with(http, "P7819")), {}
    for i in range(0, len(items), BATCH_SIZE):
        for qid, item in (await _ask(http, items[i:i + BATCH_SIZE], "claims")).items():
            for number in map(value_in, best(item, "P7819")):
                if number and number.isdigit():
                    found.setdefault(int(number), set()).add(qid)
    if not found:
        raise HttpError("Wikidata lists no OrthodoxWiki pages")
    return found
