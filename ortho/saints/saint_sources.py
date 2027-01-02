"""Saint roster ingestion: extract saint names from a Wikipedia list article.

Independent of the Icon & Saints licensing pipeline (icon_pipeline.py /
icon_sources.py) — there is no image, no license gate, just names flowing
into ``saints.canonical_name`` via ``Storage.upsert_saint``. enwiki text is
CC BY-SA/GFDL like OrthodoxWiki itself; that's a blanket fact about the
source, not a per-record signal worth threading through a gate.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date
from typing import AsyncIterator, List, Optional, Tuple

from ortho.config import SaintsConfig
from ortho.saints.feast_text import stated
from ortho.net.http_client import Http, HttpError
from ortho.net.mediawiki import WIKIPEDIA_API_URL, api_get
from ortho.net.wikidata import all_ids_of, fetch_entity, label
from ortho.saints.saint_story import intro, tell

log = logging.getLogger("ortho_scraper.saint_sources")

# enwiki prose is CC BY-SA 4.0 (+ GFDL) at the source level — a blanket fact, not
# a per-record signal. The claim carries it so the reducer can clear it.
WIKIPEDIA_LICENSE = "CC-BY-SA-4.0"


_WD_P841_FEAST = "P841"   # Wikidata "feast day" -> a calendar-day item
_WD_P31_TYPE = "P31"      # "instance of"
_WD_P411_STATUS = "P411"  # "canonization status"

_MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], start=1)}


def _parse_month_day(label: str):
    """Parse a Wikidata calendar-day label ('13 November', 'January 27') to MM-DD."""
    if not label:
        return None
    low = label.lower()
    month = next((num for name, num in _MONTHS.items() if name in low), None)
    daym = re.search(r"\b(\d{1,2})\b", label)
    if month and daym:
        try:
            return date(2024, month, int(daym.group(1))).strftime("%m-%d")   # a leap year
        except ValueError:
            pass
    return None


@dataclass
class WikidataFacts:
    aliases: List[str]
    feast_qids: List[str]
    description: Optional[str]
    types: List[str]              # "instance of" values, for saint_rule
    marked: bool                  # has a feast day or canonization status


async def fetch_wikidata_facts(qid: str, http: Http) -> Optional[WikidataFacts]:
    """Everything we use about a saint QID — one wbgetentities call.

    Aliases feed the multi-valued ``alt_names`` field; every P841 value (a saint
    may have several feast traditions) is collected and resolved to MM-DD
    separately (and cached); the CC0 description is a core-data one-liner. All are
    uncopyrightable. Returns None on any failure, which must not be mistaken for
    an entity that has no facts.
    """
    try:
        ent = await fetch_entity(http, qid, "aliases|claims|descriptions")
    except HttpError as exc:
        log.debug("[saints] no facts for %s: %s", qid, exc)
        return None
    if ent is None:
        return None
    aliases, seen = [], set()
    for a in (ent.get("aliases") or {}).get("en") or []:
        v = (a.get("value") or "").strip()
        if v and v not in seen:
            seen.add(v)
            aliases.append(v)
    feast_qids = all_ids_of(ent, _WD_P841_FEAST)
    description = ((ent.get("descriptions") or {}).get("en") or {}).get("value") or None
    return WikidataFacts(aliases, feast_qids, description, all_ids_of(ent, _WD_P31_TYPE),
                         bool(feast_qids or all_ids_of(ent, _WD_P411_STATUS)))


async def resolve_feast_md(day_qid: str, http: Http, cache: dict):
    """Resolve a calendar-day item QID to MM-DD, memoized per run (many saints
    share the same feast day). None if it isn't a day; a failed lookup raises."""
    if day_qid in cache:
        return cache[day_qid]
    md = _parse_month_day(label(await fetch_entity(http, day_qid, "labels") or {}))
    cache[day_qid] = md
    return md


@dataclass
class SaintRecord:
    """A Wikipedia-sourced saint with identity + a (licensed) bio claim."""
    qid: Optional[str]            # Wikidata QID, the identity anchor; None = needs-review
    display_name: str             # resolved article title (redirects followed)
    bio_text: Optional[str]       # the life (saint_story); None if the article has no prose
    license: str = WIKIPEDIA_LICENSE
    attribution: str = ""
    alt_names: List[str] = field(default_factory=list)   # Wikidata aliases (multi-valued)
    feast_days: List[str] = field(default_factory=list)  # MM-DD list, from Wikidata P841 (facts)
    feasts_complete: bool = True                         # False: a day couldn't be looked up
    description: Optional[str] = None                     # CC0 Wikidata one-liner (core data)
    qid_from_correction: bool = False                    # QID came from a saint_qid override
    intro: str = ""                                       # the opening, for saint_rule
    stated_feasts: List[str] = field(default_factory=list)   # days the article states (feast_text), as JSON
    facts: Optional[WikidataFacts] = None                 # None = no QID, or the lookup failed

# ponytail: only mainspace article links are saints; everything else
# (Category:, File:, Template:, Help:, Portal:, Wikipedia:, List of ...) is
# page furniture. Good enough for enwiki saint lists; tighten if a list page
# turns out to link a lot of non-saint articles.
_WIKILINK_RE = re.compile(r"\[\[([^\[\]|#]+)(?:\|([^\[\]]+))?\]\]")
_SKIP_PREFIXES = ("Category:", "File:", "Template:", "Help:", "Portal:",
                   "Wikipedia:", "Talk:", "List of")


async def fetch_saint_names(cfg: SaintsConfig, http: Http) -> AsyncIterator[Tuple[str, str]]:
    """Yield (canonical_name, display_name) pairs: the articles named one by one, so that
    ``max_records`` can't leave them out, then those in the configured lists."""
    extra = list(dict.fromkeys(cfg.extra_articles))[:cfg.max_records]
    for title in extra:
        yield title, title
    emitted = len(extra)
    seen = set(extra)      # shared: the lists overlap
    for page_title in cfg.wikipedia_articles:
        try:
            data = await api_get(http, WIKIPEDIA_API_URL, {
                "action": "parse",
                "page": page_title,
                "prop": "wikitext",
            })
        except HttpError as exc:
            # One bad/missing article shouldn't sink the others.
            log.warning("[saints] skipping %r: %s", page_title, exc)
            continue
        wikitext = data.get("parse", {}).get("wikitext", "")
        for target, display in _WIKILINK_RE.findall(wikitext):
            if emitted >= cfg.max_records:
                break
            target = target.strip()
            if not target or target.startswith(_SKIP_PREFIXES) or target in seen:
                continue
            seen.add(target)
            emitted += 1
            yield target, (display.strip() or target)
        log.info("[saints] %r -> %d name(s) so far.", page_title, emitted)


async def fetch_saint_records(cfg: SaintsConfig, http: Http,
                              qid_overrides: Optional[dict] = None) -> AsyncIterator[SaintRecord]:
    """Yield per-saint records (QID + licensed bio) for the configured roster.

    Builds on :func:`fetch_saint_names` for the roster, then one ``prop=
    extracts|pageprops`` call per name to pull the Wikidata QID and article text.
    A name that won't resolve to a QID yields ``qid=None`` -> needs-review, unless
    a ``qid_overrides`` correction (display title -> QID) supplies one.
    """
    qid_overrides = qid_overrides or {}
    feast_cache: dict = {}    # day-item QID -> MM-DD, shared across the roster
    async for target, _display in fetch_saint_names(cfg, http):
        try:
            data = await api_get(http, WIKIPEDIA_API_URL, {
                "action": "query",
                "prop": "extracts|pageprops",
                "titles": target,
                "explaintext": "1",
                "ppprop": "wikibase_item",
                "redirects": "1",
            })
        except HttpError as exc:
            log.warning("[saints] skipping %r: %s", target, exc)
            continue
        pages = data.get("query", {}).get("pages", [])
        if not pages:
            continue
        page = pages[0]
        if page.get("missing"):
            log.debug("[saints] %r is missing; skipping.", target)
            continue
        title = page.get("title") or target
        qid = (page.get("pageprops", {}) or {}).get("wikibase_item")
        article = page.get("extract") or ""
        # A correction can supply a QID Wikipedia didn't carry (rescues a
        # needs-review saint and unlocks its Wikidata facts on this very run).
        from_correction = False
        if qid is None:
            override = qid_overrides.get(title) or qid_overrides.get(target)
            if override:
                qid, from_correction = override, True
            else:
                log.debug("[saints] %r has no Wikidata QID -> needs-review.", title)
        facts = await fetch_wikidata_facts(qid, http) if qid else None
        feast_days, feasts_complete = [], True
        for fq in facts.feast_qids if facts else []:
            try:
                md = await resolve_feast_md(fq, http, feast_cache)
            except HttpError as exc:
                log.warning("[saints] %r: a feast day couldn't be looked up: %s", title, exc)
                feasts_complete = False
                continue
            if md and md not in feast_days:
                feast_days.append(md)
        yield SaintRecord(
            qid=qid,
            display_name=title,
            bio_text=tell(article),
            intro=intro(article),
            attribution=_wikipedia_attribution(title),
            alt_names=facts.aliases if facts else [],
            feast_days=feast_days,
            feasts_complete=feasts_complete,
            description=facts.description if facts else None,
            stated_feasts=stated_feasts(article, "https://en.wikipedia.org/wiki/" + title.replace(" ", "_")),
            facts=facts,
            qid_from_correction=from_correction,
        )


def stated_feasts(article: str, page: str) -> List[str]:
    """Values of ``stated_feast`` claims: a hint for a person, which nothing serves."""
    return [json.dumps({"day": day, "page": page, "says": says}, sort_keys=True, ensure_ascii=False)
            for day, says in stated(article)]


def _wikipedia_attribution(title: str) -> str:
    url = "https://en.wikipedia.org/wiki/" + title.replace(" ", "_")
    return f'"{title}", Wikipedia (en.wikipedia.org), {WIKIPEDIA_LICENSE}, {url}'


# --- OrthodoxWiki enrichment helpers ----------------------------------------
# OrthodoxWiki text is GFDL + CC BY-SA 2.5 (a blanket source fact). The crawler
# already stores page wikitext + attribution; enrichment reuses that, matching
# pages to existing saints by name (no extra API calls — the alt_names from
# Wikidata power the match).
ORTHODOXWIKI_LICENSE = "CC-BY-SA-2.5"
