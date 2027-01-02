"""When and where saints were born and died, from Wikidata (CC0), for the ``life`` subcommand.

What it says goes into the ledger as ``life_event`` claims, one JSON object each: ``kind``
(birth or repose), ``date`` (EDTF), ``calendar`` and ``place``. Only the data set reads them.
"""

from __future__ import annotations

import json
import logging
from typing import Dict, Iterable, List, Optional

from ortho.dataset.dataset import contains
from ortho.net.http_client import Http
from ortho.net.wikidata import LICENSE, best, edtf, fetch_entities, id_in, ids_of, label, value_in
from ortho.saints.saint_ledger import Claim, SaintLedger

log = logging.getLogger("ortho_scraper.saint_life")

_EVENTS = {"birth": ("P569", "P19"), "repose": ("P570", "P20")}     # kind -> (date, place)
_COUNTRY, _COORDINATES, _ENDED = "P17", "P625", "P582"


def places_of(entity: dict, prop: str) -> List[str]:
    return list(dict.fromkeys(ids_of(entity, prop)))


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


async def fetch_places(http: Http, qids: Iterable[str]) -> Dict[str, Optional[dict]]:
    """{id: {wikidata, name, modern_country?, latitude?, longitude?}}, None for a place
    without an English name. One that wasn't answered is missing."""
    found = await fetch_entities(http, qids, "labels|claims", "life")
    country = {}
    for qid, e in found.items():
        # Cappadocia was in the Roman Empire; only what is still so is a modern country.
        now = [c for c in best(e, _COUNTRY) if _ENDED not in (c.get("qualifiers") or {})]
        ids = {id_in(c) for c in now} - {None}
        if len(ids) == 1:
            country[qid] = ids.pop()
    countries = await fetch_entities(http, country.values(), "labels|claims", "life")
    out = {}
    for qid, e in found.items():
        name = label(e)
        if not name:
            out[qid] = None
            continue
        place = {"wikidata": qid, "name": name}
        land = countries.get(country.get(qid))
        if land and label(land) and not best(land, "P576"):       # P576: when it ended
            place["modern_country"] = label(land)
        spot = next((value_in(c) or {} for c in best(e, _COORDINATES)), {})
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
    entities = await fetch_entities(http, ids, "claims", "life")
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
