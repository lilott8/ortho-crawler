"""People and ties between them from patristic.io, OrthodoxWiki and Wikidata, for the ``people``
subcommand. What each says goes into ``source_record``; ``people.py`` turns it into people.

A tie runs from who gave to who received: Ambrose ``baptized`` Augustine. Each run replaces what
a source said before, and a source that can't be read keeps what it has.
Self-check: tests/test_people_sources.py
"""

from __future__ import annotations

import html
import logging
import re
from collections import Counter, defaultdict
from typing import Collection, Dict, Iterable, List, Optional, Set, Tuple

from ortho.review import curation
from ortho.saints import page_match
from ortho.people import people
from ortho.dataset import saint_ids
from ortho.saints import saint_life
from ortho.books import works
from ortho.dataset.dataset_build import build
from ortho.net.http_client import Http, HttpError
from ortho.saints.saint_rule import _BEINGS
from ortho.saints.saint_sources import ORTHODOXWIKI_LICENSE, items_with, normalize_name, wikidata_pages
from ortho.saints.saint_story import plain_article

log = logging.getLogger("ortho_scraper.people")

ByPage = Dict[str, List[Tuple[str, dict]]]      # locator -> (kind, value)
_GRADES = {"documented", "tradition", "disputed"}


def _types(item: dict) -> Set[str]:
    return set(saint_life.ids_of(item, "P31"))


def _label(item: dict) -> Optional[str]:
    return ((item.get("labels") or {}).get("en") or {}).get("value")


# --- patristic.io --------------------------------------------------------------

PATRISTIC = "https://patristic.io"
# Their word -> (ours, whether it runs the other way)
_TIES = {"taught_by": ("taught", True), "taught": ("taught", False), "cited": ("quoted_by", True),
         "opposed": ("opposed_by", True), "succeeded_in_see": ("succeeded_by", True), "baptized_by": ("baptized", True),
         "corresponded": ("wrote_to", False), "met": ("met", False), "knew_of": ("knew_of", False)}
_ROLES = {"bishop": "bishop", "theologian": "writer", "apologist": "writer", "monk": "monastic", "presbyter": "priest",
          "deacon": "deacon", "emperor": "ruler", "apostle": "apostle"}
_JESUS = {"jesus-of-nazareth", "Q302", "Q51666"}        # not one of the people


def _is_them(person: dict, item: Optional[dict]) -> bool:
    """Whether a Wikidata item is a person called like this one. Isaac of Nineveh's id is a town in Japan."""
    def words(names: Iterable[Optional[str]]) -> Set[str]:
        return {w for n in names if n for w in normalize_name(n).split() if len(w) > 2}
    return bool(item and _types(item) & _BEINGS and words([person["name"], *person["alt_names"]]) & words(
        [_label(item), *(a["value"] for a in (item.get("aliases") or {}).get("en", ()))]))


def patristic_records(fathers: List[dict], ties: List[dict], items: Dict[str, dict]) -> ByPage:
    """``items``: the Wikidata items their ids name. ValueError or KeyError if they changed
    how they say things. Their biographies, notes and pictures are theirs, and stay there."""
    out: ByPage = {}
    for f in fathers:
        if f["id"] in _JESUS:
            continue
        qid = f.get("wikidata_id")
        roles = list(dict.fromkeys(_ROLES[r] for r in f["role"] if r in _ROLES))
        about = [f"Bishop of {f['see']}."] if f.get("see") and "bishop" in roles else []
        about += [f"Died {f['died']}."] if f.get("died") else []
        out[f"{PATRISTIC}/fathers/{f['id']}"] = [("person", {
            "ref": f"patristic.io:{f['id']}", "same": [f"wikidata:{qid}"] if qid and _is_them(f, items.get(qid)) else [],
            "name": f["name"], "names": list(f["alt_names"]), "about": " ".join(about),
            "roles": [{"role": r, **({"office": f"Bishop of {f['see']}"} if r == "bishop" and f.get("see") else {})}
                      for r in roles]})]
    for t in ties:
        if t["type"] not in _TIES or t["strength"] not in _GRADES:
            raise ValueError(f"a tie we don't know: {t['type']!r}, {t['strength']!r}")
        kind, turn = _TIES[t["type"]]
        page = f"{PATRISTIC}/fathers/{t['from']}"
        if _JESUS & {t["from"], t["to"]} or page not in out:
            continue
        a, b = (t["to"], t["from"]) if turn else (t["from"], t["to"])
        out[page].append(("link", {"from": f"patristic.io:{a}", "kind": kind, "to": f"patristic.io:{b}",
                                   "cites": [c["source"] for c in t["citations"]], "grade": t["strength"]}))
    return out


# --- OrthodoxWiki ----------------------------------------------------------------

_WRITERS = {"Modern Writers": "writer", "Church Fathers": "writer", "Hymnographers": "hymnographer"}
_TOPIC = re.compile(r"\b(?:fathers|councils?|hierarchs|patristics|writers|hymnographers|hymns?)\b", re.I)
_BOX = re.compile(r"\{\{\s*succession\s*\|(.*?)\}\}", re.I | re.S)
_BOX_FIELD = re.compile(r"\s*(before|title|years|after)\s*=(.*)", re.I | re.S)
_LINK = re.compile(r"\[\[([^\]|#]+)[^\]|]*(?:\|([^\]]*))?\]\]")


def orthodoxwiki_records(pages: List[dict], items: Dict[int, Set[str]], new: Collection[str] = ()) -> ByPage:
    """``items``: page number -> its Wikidata ids; ``new``: titles of pages that a person said
    are about a saint we lack."""
    number = {p["title"]: p["pageid"] for p in pages}
    out: ByPage = {}
    for p in pages:
        said = []
        kinds = list(dict.fromkeys(_WRITERS[c] for c in (c.split(":", 1)[-1] for c in p["categories"]) if c in _WRITERS))
        if kinds and not _TOPIC.search(p["title"]) and not page_match.no_person(p["title"]) or p["title"] in new:
            ids = items.get(p["pageid"], set())
            said.append(("person", {
                "ref": f"orthodoxwiki:{p['pageid']}", "same": [f"wikidata:{q}" for q in ids] if len(ids) == 1 else [],
                "name": p["title"], "names": [], "roles": [{"role": r} for r in kinds], "saint": p["title"] in new,
                "about": plain_article(p["content"])[:400], "days": page_match.days_of(p["content"])}))
        for box in _BOX.findall(p["content"]):
            field = {m[1].lower(): m[2] for m in map(_BOX_FIELD.fullmatch, re.split(r"\|(?![^\[]*\]\])", box)) if m}
            see = [html.unescape(re.sub(r"<[^>]*>|\s+", " ", _LINK.sub(lambda m: m[2] or m[1], field.get(f, "")))).strip()
                   for f in ("title", "years")]
            cite = ", ".join(filter(None, see))
            for side in ("before", "after"):
                for name, _ in _LINK.findall(field.get(side, "")):
                    other = number.get(name.strip().replace("_", " "))
                    if other and other != p["pageid"]:
                        a, b = (other, p["pageid"]) if side == "before" else (p["pageid"], other)
                        said.append(("link", {"from": f"orthodoxwiki:{a}", "kind": "succeeded_by", "to": f"orthodoxwiki:{b}",
                                              "cites": [f"({cite})"] if cite else []}))
        if said:
            out[f"{p['url']}?oldid={p['revid']}" if p["revid"] else p["url"]] = said
    return out


# --- Wikidata --------------------------------------------------------------------

# Property -> (tie, whether it runs from the other to this one)
_PROPERTIES = {"P1066": ("taught", True), "P802": ("taught", False), "P737": ("influenced", True), "P1598": ("ordained", True),
               "P22": ("parent", True), "P25": ("parent", True), "P40": ("parent", False), "P26": ("spouse", False),
               "P3373": ("sibling", False), "P1365": ("succeeded_by", True), "P1366": ("succeeded_by", False)}
_BRINGS = {"taught", "influenced", "ordained"} - people.WAITING         # somebody new; family doesn't
_GENDER = {"Q6581097": "male", "Q6581072": "female"}
_OFFICES = (("apostle", r"^apostle$"), ("abbess", r"abbess"), ("abbot", r"\babbot\b|\bh?[ei]gumen\b"),
            ("bishop", r"bishop|episkopos|\bmetropolitan\b|\bpatriarch\b|\bpope\b|\bcatholicos\b"),
            ("ruler", r"\b(?:king|queen|emperor|empress|tsar|tsarina|prince)\b(?!.*consort)"))


def _page(qid: str) -> str:
    return f"https://www.wikidata.org/wiki/{qid}"


def _ties(qid: str, item: dict) -> List[Tuple[str, str, str, str]]:
    """[(from, kind, to, the other one)]"""
    return [(other, kind, qid, other) if turn else (qid, kind, other, other)
            for prop, (kind, turn) in _PROPERTIES.items() for other in saint_life.ids_of(item, prop)
            if other != qid and not _JESUS & {qid, other}]


def _brought(qid: str, item: dict, ours: Set[str], confirmed: Set[str]) -> Set[str]:
    return {other for _, kind, _, other in _ties(qid, item) if kind in _BRINGS and other not in ours} if qid in confirmed else set()


def wanted_items(entities: Dict[str, dict], ours: Set[str], confirmed: Set[str]) -> Set[str]:
    """Whom to ask about next: the people our confirmed saints would bring in."""
    return {other for q in ours & entities.keys() for other in _brought(q, entities[q], ours, confirmed)}


def _own_ties(qid: str, item: dict, confirmed: Set[str]) -> List[Tuple[str, str, str, str]]:
    """The ties to confirmed saints that an outsider's own page gives. Their others aren't followed."""
    return [t for t in _ties(qid, item) if t[1] in _BRINGS and t[3] in confirmed]


async def named_by(http: Http, confirmed: Set[str]) -> Set[str]:
    """Whoever has one of these as teacher, pupil or consecrator on their own page."""
    props, asked, found = [p for p, (kind, _) in _PROPERTIES.items() if kind in _BRINGS], sorted(confirmed), set()
    for i in range(0, len(asked), 40):
        found |= await items_with(http, "|".join(f"{p}={q}" for q in asked[i:i + 40] for p in props))
    return found


def offices_of(entities: Iterable[dict]) -> Set[str]:
    return {o for item in entities for o in saint_life.ids_of(item, "P39")}


def _roles(item: dict, entities: Dict[str, dict], left_out: Counter) -> List[dict]:
    out = {}
    for statement in saint_life.best(item, "P39"):
        office = saint_life.id_in(statement)
        if not office:
            continue
        label = _label(entities[office]) or office
        role = next((r for r, words in _OFFICES if re.search(words, label, re.I)), None)
        if not role:
            left_out[label] += 1
            continue
        found = {"role": role}
        if " of " in label or role == "ruler" or label.lower() == "pope":      # not "Catholic bishop"
            found["office"] = label[0].upper() + label[1:]
        for name, prop in (("since", "P580"), ("until", "P582")):
            for snak in (statement.get("qualifiers") or {}).get(prop, [])[:1]:
                when = saint_life.edtf({"mainsnak": snak})[0]
                if when:
                    found[name] = when
        out.setdefault((role, found.get("office")), found)
    return list(out.values())


def wikidata_records(entities: Dict[str, dict], ours: Set[str], confirmed: Set[str]) -> Tuple[ByPage, Counter]:
    """(records, offices left out). ``entities``: our people, those they bring in, and the
    offices of all. Whoever something wasn't answered for is missing, and keeps what we had."""
    brought = wanted_items(entities, ours, confirmed) | {
        q for q in entities.keys() - ours if _own_ties(q, entities[q], confirmed)}
    new = {q for q in brought & entities.keys() if _types(entities[q]) & _BEINGS and _label(entities[q])}
    out, left_out = {}, Counter()
    for q in sorted(ours | brought, key=lambda q: int(q[1:])):
        item = entities.get(q)
        if item is None or (offices_of([item]) | _brought(q, item, ours, confirmed)) - entities.keys():
            continue
        said = out[_page(q)] = []
        if q in brought and q not in new or not _label(item):
            continue
        gender = next((_GENDER[g] for g in saint_life.ids_of(item, "P21") if g in _GENDER), None)
        numbers = [saint_life.value_in(s) for s in saint_life.best(item, "P7819")]
        said.append(("person", {"ref": f"wikidata:{q}", "same": [f"orthodoxwiki:{n}" for n in numbers if n] if len(numbers) == 1 else [],
                                "name": _label(item), "names": [], "gender": gender, "roles": _roles(item, entities, left_out)}))
        if q in ours:
            said += [("link", {"from": f"wikidata:{a}", "kind": kind, "to": f"wikidata:{b}"})
                     for a, kind, b, other in _ties(q, item)
                     if other in ours or other in new and kind in _BRINGS and q in confirmed]
        else:
            said += [("link", {"from": f"wikidata:{a}", "kind": kind, "to": f"wikidata:{b}"})
                     for a, kind, b, _ in _own_ties(q, item, confirmed)]
    return out, left_out


# --- Running -----------------------------------------------------------------------

_NAMES = {"patristic": "patristic.io", "orthodoxwiki": "orthodoxwiki", "wikidata": "wikidata", "loc": "loc.gov", "openlibrary": "openlibrary.org"}


async def records(config, db) -> List[dict]:
    """What the data set is built from: without the people and ties of a source taken out of
    ``people.sources``, and the books of one taken out of ``books.sources``. They stay stored, and
    count again once it is back. Our own list of where to read them comes along."""
    people_from, books_from = ({_NAMES[s] for s in c.sources} for c in (config.people, config.books))
    return works.readings() + [
        r for r in await db.source_records()
        if r["kind"] == "page" or r["source"] in (books_from if r["kind"] in ("work", "holding") else people_from)]


async def _store(db, name: str, source_id: int, pages: ByPage, license: Optional[str], credit: Dict[str, str], default: str,
                 keep: Collection[str] = (), kinds: Collection[str] = ("person", "link")) -> None:
    """In place of everything of these ``kinds`` this source said before, but for the pages in ``keep``."""
    before = {r["locator"] for r in await db.source_records() if r["source"] == name and r["kind"] in kinds}
    for where in sorted(before - pages.keys() - set(keep)):
        await db.replace_source_records(source_id, where, [], default, license)
    for where, said in pages.items():
        await db.replace_source_records(source_id, where, said, credit.get(where, default), license)


async def _patristic(config, db, http: Http) -> None:
    fathers = await http.get_json(f"{PATRISTIC}/api/people.json")
    ties = await http.get_json(f"{PATRISTIC}/api/relationships.json")
    ids = {f["wikidata_id"] for f in fathers if f.get("wikidata_id") and f["id"] not in _JESUS}
    items = await saint_life.fetch_entities(http, ids, "claims|labels|aliases", "people")
    if len(items) < 0.9 * len(ids):
        raise HttpError("Wikidata didn't say who their ids are")
    pages = patristic_records(fathers, ties, items)
    source = await db.upsert_source(name="patristic.io", base_license="unknown", attribution_template=None,
                                    requires_per_item_check=False, notes="People and ties of the early church.")
    said = Counter(kind for them in pages.values() for kind, _ in them)
    before = Counter(r["kind"] for r in await db.source_records() if r["source"] == "patristic.io")
    if any(2 * said[kind] < before[kind] for kind in before):
        raise ValueError(f"only {said['person']} people and {said['link']} ties, where there were {before['person']} and {before['link']}")
    for f in fathers:
        if f.get("wikidata_id") and f["id"] not in _JESUS and not _is_them(f, items.get(f["wikidata_id"])):
            log.warning("[people] patristic.io gives %s the Wikidata id %s, which is somebody or something else; not used.",
                        f["name"], f["wikidata_id"])
    await _store(db, "patristic.io", source.source_id, pages, None, {}, "patristic.io")
    log.info("[people] patristic.io: %d people, %d ties.", said["person"], said["link"])


async def _orthodoxwiki(config, db, http: Http) -> None:
    pages = await db.fetch_saint_candidate_pages()
    found = orthodoxwiki_records(pages, await wikidata_pages(http), config.corrections.owiki_new)
    source = await db.upsert_source(name="orthodoxwiki", base_license=ORTHODOXWIKI_LICENSE, attribution_template=None,
                                    requires_per_item_check=False, notes="OrthodoxWiki saint pages (bio enrichment).")
    credit = {where: p["attribution"] for p in pages if p["attribution"]
              for where in (p["url"], f"{p['url']}?oldid={p['revid']}")}
    await _store(db, "orthodoxwiki", source.source_id, found, ORTHODOXWIKI_LICENSE, credit, f"OrthodoxWiki, {ORTHODOXWIKI_LICENSE}",
                 keep=[page_match.PAGES_LOCATOR])
    said = Counter(kind for them in found.values() for kind, _ in them)
    log.info("[people] OrthodoxWiki: %d writers and hymnographers, %d successions.", said["person"], said["link"])


async def _wikidata(config, db, http: Http) -> None:
    """Everybody with a Wikidata id, and who taught or ordained the saints among them."""
    path = config.saints.curation_path
    built = build(await db.all_saint_names(include_merged=True), await db.dataset_claims(), await db.export_saints(),
                  curation.load(path) if path else {}, saint_ids.load(config.people.ids_path), (),
                  # Without those it brought in itself, who aren't followed further.
                  [r for r in await records(config, db) if r["source"] != "wikidata"])
    confirmed = {r["id"] for r in built.records if r["record"] == "person" and r["sainthood"] == "confirmed"}
    ids = {r["value"]: r["person"] for r in built.records if r["record"] == "external_id" and r["scheme"] == "wikidata"}
    ours, saints = set(ids), {q for q, person in ids.items() if person in confirmed}
    props = "claims|labels"
    entities = await saint_life.fetch_entities(http, ours, props, "people")
    asked = wanted_items(entities, ours, saints) | await named_by(http, saints) - ours
    entities.update(await saint_life.fetch_entities(http, asked, props, "people"))
    entities.update(await saint_life.fetch_entities(http, offices_of(entities.values()) - entities.keys(), "labels", "people"))
    pages, left_out = wikidata_records(entities, ours, saints)
    source = await db.upsert_source(name="wikidata", base_license=saint_life.LICENSE, attribution_template=None,
                                    requires_per_item_check=False, notes="Wikidata: lives, offices and ties.")
    # Whoever wasn't answered for keeps what we had, and so do the people it names.
    silent = {_page(q) for q in ours | asked} - pages.keys()
    silent |= {_page(r["value"][end].split(":")[1]) for r in await db.source_records()
               if r["source"] == "wikidata" and r["kind"] == "link" and r["locator"] in silent for end in ("from", "to")}
    await _store(db, "wikidata", source.source_id, pages, "CC0-1.0", {}, "Wikidata", keep=silent)
    said = Counter(kind for them in pages.values() for kind, _ in them)
    log.info("[people] Wikidata: %d of %d people answered for, %d ties. Offices left out: %s.", said["person"], len(ours | asked),
             said["link"], ", ".join(f"{label} ({n})" for label, n in left_out.most_common(12)) or "none")


_SOURCES = {"patristic": _patristic, "orthodoxwiki": _orthodoxwiki, "wikidata": _wikidata}     # Wikidata asks about the others' people


async def run_people(config, db, http: Http) -> None:
    if not config.people.enabled:
        log.warning("people.enabled is false in the config; nothing to read.")
        return
    for name, run in _SOURCES.items():
        if name not in config.people.sources:
            continue
        try:
            await run(config, db, http)
        except (HttpError, KeyError, TypeError, AttributeError, ValueError) as exc:
            log.warning("[people] %s can't be read, so what it said before stays: %s: %s", name, type(exc).__name__, exc)
