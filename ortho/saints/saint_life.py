"""When and where saints were born and died, from Wikidata (CC0), for the ``life`` subcommand.

What it says goes into the ledger as ``life_event`` claims, one JSON object each: ``kind``
(birth or repose), ``date`` (EDTF), ``calendar`` and ``place``. Only the data set reads them.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Dict, Iterable, List, Optional, Tuple

from ortho.dataset.dataset import contains
from ortho.net.http_client import Http, HttpError
from ortho.net.mediawiki import WIKIDATA_API_URL, api_get
from ortho.saints.saint_ledger import Claim, SaintLedger

log = logging.getLogger("ortho_scraper.saint_life")

LICENSE = "CC0"
BATCH_SIZE = 50                                 # the most wbgetentities takes
_EVENTS = {"birth": ("P569", "P19"), "repose": ("P570", "P20")}     # kind -> (date, place)
_EARLIEST, _LATEST, _UNSURE = "P1319", "P1326", "P1480"
_COUNTRY, _COORDINATES, _ENDED = "P17", "P625", "P582"
_DAY, _MONTH, _YEAR, _DECADE, _CENTURY = 11, 10, 9, 8, 7            # Wikidata's precisions
_CALENDARS = {"Q1985786": "julian", "Q1985727": "gregorian"}


def best(entity: dict, prop: str) -> List[dict]:
    """The statements Wikidata's editors stand by: the preferred ones, or else all but the
    deprecated."""
    them = (entity.get("claims") or {}).get(prop) or []
    return ([c for c in them if c.get("rank") == "preferred"]
            or [c for c in them if c.get("rank") != "deprecated"])


def _value(snak: dict) -> dict:
    return (snak.get("datavalue") or {}).get("value") or {}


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
    return [q for q in map(id_in, best(entity, prop)) if q]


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


def places_of(entity: dict, prop: str) -> List[str]:
    ids = (_value(c.get("mainsnak") or {}).get("id") for c in best(entity, prop))
    return list(dict.fromkeys(i for i in ids if i))


def life_events(entity: dict, places: Dict[str, Optional[dict]]) -> List[dict]:
    """What an entity says of its saint's birth and repose. ``places``: what we know of
    each place, by its id; one without a name is left out."""
    out = []
    for kind, (date_prop, place_prop) in _EVENTS.items():
        dates = {}
        for statement in best(entity, date_prop):
            date, calendar = edtf(statement)
            if date:
                dates[date] = dates.get(date) or calendar
        # A year says nothing new next to a day in it, nor "about 890" next to "890".
        dates = {d: c for d, c in dates.items()
                 if not any(contains(d, x) and (not contains(x, d) or d.endswith("~"))
                            for x in dates if x != d)}
        where = [places[p] for p in places_of(entity, place_prop) if places.get(p)]
        events = [{"kind": kind, "date": d, **({"calendar": c} if c else {})}
                  for d, c in dates.items()]
        if len(where) == 1 and events:
            events = [{**e, "place": where[0]} for e in events]
        else:           # with two places, nothing says which goes with the date
            events += [{"kind": kind, "place": p} for p in where]
        out += events
    return out


def _label(entity: dict) -> Optional[str]:
    return ((entity.get("labels") or {}).get("en") or {}).get("value")


async def fetch_entities(http: Http, qids: Iterable[str], props: str, who: str = "life",
                         languages: str = "en") -> Dict[str, dict]:
    """What Wikidata has on each id. One missing here wasn't answered, which isn't the same
    as having no facts."""
    wanted, out = sorted(set(qids)), {}
    for i in range(0, len(wanted), BATCH_SIZE):
        batch = wanted[i:i + BATCH_SIZE]
        try:
            data = await api_get(http, WIKIDATA_API_URL, {
                "action": "wbgetentities", "ids": "|".join(batch), "props": props,
                "languages": languages})
        except HttpError as exc:
            log.warning("[%s] %d item(s) couldn't be read: %s", who, len(batch), exc)
            continue
        out.update({q: e for q, e in (data.get("entities") or {}).items() if "missing" not in e})
        log.info("[%s] read %d/%d items.", who, min(i + BATCH_SIZE, len(wanted)), len(wanted))
    return out


async def fetch_places(http: Http, qids: Iterable[str]) -> Dict[str, Optional[dict]]:
    """{id: {wikidata, name, modern_country?, latitude?, longitude?}}, None for a place
    without an English name. One that wasn't answered is missing."""
    found = await fetch_entities(http, qids, "labels|claims")
    country = {}
    for qid, e in found.items():
        # Cappadocia was in the Roman Empire; only what is still so is a modern country.
        now = [c for c in best(e, _COUNTRY) if _ENDED not in (c.get("qualifiers") or {})]
        ids = {_value(c.get("mainsnak") or {}).get("id") for c in now} - {None}
        if len(ids) == 1:
            country[qid] = ids.pop()
    countries = await fetch_entities(http, country.values(), "labels|claims")
    out = {}
    for qid, e in found.items():
        name = _label(e)
        if not name:
            out[qid] = None
            continue
        place = {"wikidata": qid, "name": name}
        land = countries.get(country.get(qid))
        if land and _label(land) and not best(land, "P576"):       # P576: when it ended
            place["modern_country"] = _label(land)
        spot = next((_value(c.get("mainsnak") or {}) for c in best(e, _COORDINATES)), {})
        if spot.get("latitude") is not None:
            place.update(latitude=round(spot["latitude"], 4), longitude=round(spot["longitude"], 4))
        out[qid] = place
    return out


async def run_life(config, db, http: Http) -> None:
    """Birth and repose of every saint with a Wikidata id."""
    if not config.saints.enabled:
        log.warning("saints.enabled is false in the config; nothing to look up.")
        return
    ledger = SaintLedger(db, config.corrections)
    src = await db.upsert_source(
        name="wikidata", base_license=LICENSE, attribution_template=None,
        requires_per_item_check=False, notes="Wikidata: when and where saints were born and died.")
    ids = {s["qid"]: s["id"] for s in await db.all_saint_names() if s["qid"]}
    entities = await fetch_entities(http, ids, "claims")
    wanted = {p for e in entities.values() for _, prop in _EVENTS.values()
              for p in places_of(e, prop)}
    places = await fetch_places(http, wanted)
    dated = placed = 0
    for qid, entity in entities.items():
        if qid not in ids:
            continue                    # Wikidata joined it to another item, given instead
        if any(p not in places for _, prop in _EVENTS.values() for p in places_of(entity, prop)):
            continue                    # the request for a place failed: keep what we had
        events = life_events(entity, places)
        await ledger.contribute(ids[qid], src.source_id, config.saints.wikipedia_weight,
                                life_event=Claim([json.dumps(e, sort_keys=True, ensure_ascii=False)
                                                  for e in events], LICENSE))
        dated += any("date" in e for e in events)
        placed += any("place" in e for e in events)
    log.info("[life] %d saint(s) asked about, %d answered: %d with a date, %d with a place "
             "(%d places).", len(ids), len(entities), dated, placed, len(places))
