"""Books from Wikidata, OrthodoxWiki, the Library of Congress and Open Library, for the ``books`` subcommand.
What each says goes into ``source_record``; ``works.py`` turns it into works.

Only people who are in the data set are asked about: a book alone brings nobody in. Everything
Wikidata lists is kept with what it is (``is``), editions and songs too; only works become one.
Self-check: tests/test_work_sources.py
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from collections import Counter, defaultdict
from typing import Collection, Dict, List, Optional, Tuple

from ortho.review import curation
from ortho.books import open_library
from ortho.people import people_sources
from ortho.dataset import saint_ids
from ortho.saints import saint_life
from ortho.dataset.dataset_build import build
from ortho.net.http_client import Http, HttpError
from ortho.people.people_sources import ByPage
from ortho.saints.saint_sources import ORTHODOXWIKI_LICENSE, items_with, wikidata_pages

log = logging.getLogger("ortho_scraper.books")

KINDS = ("work", "holding")
PEOPLE_AT_ONCE = 25             # in one search
LIBRARY = "https://id.loc.gov"
LIBRARY_PAUSE = 3.0             # seconds; what its robots.txt asks, so not a setting
LIBRARY_LICENSE = "public domain"

# --- Wikidata --------------------------------------------------------------------

_LANGUAGES = ("en", "la", "grc", "el")          # of titles, the best first
_ELSE = ("mul", "fr", "de", "it", "es", "pt", "nl", "pl", "cs", "ru", "uk", "bg", "sr", "ro", "ar", "he", "ka", "hy", "syc", "cop", "cu")
_CODES = {
    "Latin": "la", "medieval Latin": "la", "Late Latin": "la", "Neo-Latin": "la", "Classical Latin": "la",
    "Ancient Greek": "grc", "Koine Greek": "grc", "Biblical Greek": "grc", "New Testament Greek": "grc", "medieval Greek": "grc",
    "Greek": "grk", "Modern Greek": "el", "English": "en", "British English": "en", "Old English": "ang", "Middle English": "enm",
    "Czech": "cs", "Slovak": "sk", "Russian": "ru", "Old East Slavic": "orv", "Church Slavonic": "cu", "Old Church Slavonic": "cu",
    "Russian Church Slavonic": "cu", "Serbian Church Slavic language": "cu", "Serbian": "sr", "Bulgarian": "bg", "Ukrainian": "uk",
    "Polish": "pl", "French": "fr", "Old French": "fro", "Middle French": "frm", "German": "de", "Middle High German": "gmh",
    "Old High German": "goh", "Arabic": "ar", "Syriac": "syc", "Classical Syriac": "syc", "Aramaic": "arc", "Hebrew": "he",
    "Biblical Hebrew": "hbo", "Coptic": "cop", "Armenian": "hy", "Classical Armenian": "xcl", "Georgian": "ka", "Ethiopic": "gez",
    "Ge'ez": "gez", "Romanian": "ro", "Italian": "it", "Spanish": "es", "Old Spanish": "osp", "Swedish": "sv", "Welsh": "cy"}
# What something is, by the English name of its type, and the first that applies.
_IS = (
    ("edition", {"version, edition or translation", "translated work", "edition of a translation", "critical edition", "book edition",
                 "Bible translation", "translation", "manuscript", "Church Slavonic manuscript", "volume", "incunable", "individual copy of a book",
                 "printed book", "historical-critical edition", "editio princeps", "editorial collection", "poetic translation", "complete works"}),
    ("song", {"lyrics", "translated song", "musical work/composition"}),
    ("bible", {"book of the Bible", "chapter of the Bible", "biblical psalm", "psalm", "verse of the Bible", "parable of Jesus", "Gospel"}),
    ("no_book", {"scholarly article", "scholarly chapter", "royal charter", "document", "manifesto of Russian emperors", "statute", "deed", "rescript",
                 "legislation", "legal act", "decree", "edict", "pragmatic sanction", "Golden Bull", "diploma thesis", "writing system", "Latin phrase",
                 "phrase", "locution", "motto", "wisdom", "doctrine", "reform", "organization", "group", "historical event", "literary genre",
                 "artistic theme", "classification scheme", "government reorganization", "Christian liturgical rite", "Wikimedia list article",
                 "epitaph", "inscription", "pejorative", "puzzle", "octadecad"}))
_KIND = {
    **dict.fromkeys(("homily", "sermon", "oration", "Sermo", "panegyric"), "homily"),
    **dict.fromkeys(("Biblical commentary", "commentary", "exegesis"), "commentary"),
    **dict.fromkeys(("letter", "epistle", "correspondence", "open letter", "letter collection", "epistolary literature"), "letter"),
    **dict.fromkeys(("treatise", "apologia", "apologetics", "Christian apologetics", "polemic"), "treatise"),
    **dict.fromkeys(("monastic rule", "Monastic rule", "Typikon"), "rule"),
    **dict.fromkeys(("hymn", "Christian hymn", "religious hymn", "Marian hymn", "hymn text", "canticle"), "hymn"),
    **dict.fromkeys(("Divine Liturgy", "liturgical book", "sacramentary", "prayer"), "liturgical"),
    **dict.fromkeys(("hagiography", "vita", "biography"), "life"),
    **dict.fromkeys(("poem", "poetry", "poetry collection", "narrative poetry", "lyric poetry", "religious poems", "epigram"), "poem"),
    **dict.fromkeys(("chronicle", "church history", "history book", "world chronicle", "annals", "letopis"), "history"),
    **dict.fromkeys(("catechism",), "catechesis"),
    **dict.fromkeys(("novel", "novella", "short story", "short story collection", "play", "fantasy", "high fantasy", "science fiction", "comedy",
                     "children's fiction", "historical fiction", "novel series", "unfinished novel", "work of fiction", "fiction"), "other")}
# These say nothing of what kind it is.
_PLAIN = {"literary work", "written work", "religious text", "reference work", "creative work", "work", "book", "text", "publication",
          "intellectual work", "scholarly work", "lost literary work", "lost work", "lost religious text", "group of literary works", "collection",
          "compilation", "series of creative works", "book series", "fragment"}
_UNSURE = ("P5102", "P1480")    # "attribution", "presumably", "disputed" and the like


def _wikidata_page(qid: str) -> str:
    return f"https://www.wikidata.org/wiki/{qid}"


def _named(item: dict) -> set:
    """The items whose names we need to understand this one."""
    return {t for p in ("P31", "P7937", "P136", "P407") for t in saint_life.ids_of(item, p)}


def wikidata_works(entities: Dict[str, dict], labels: Dict[str, str]) -> Tuple[ByPage, Counter]:
    """(records, types we don't know). ``labels``: the English names of types and languages. A work
    one of whose types wasn't answered is missing, and keeps what we had."""
    out, unknown = {}, Counter()
    for q, item in entities.items():
        if _named(item) - labels.keys():
            continue
        types, *genres = [[labels[t] for t in saint_life.ids_of(item, p)] for p in ("P31", "P7937", "P136")]
        names = [[item["labels"][code]["value"], code] for code in _LANGUAGES if code in (item.get("labels") or {})]
        for s in saint_life.best(item, "P1476"):
            value = saint_life.value_in(s)
            names += [[value["text"], value["language"]]] if value else []
        names = names or [[item["labels"][code]["value"], code] for code in _ELSE if code in (item.get("labels") or {})][:1]
        if not names or names[0][0] == "całość":        # Polish for "all of it": a volume, no title
            continue
        title = names[0][0]
        kinds = list(dict.fromkeys(_KIND[t] for t in (*types, *genres[0], *genres[1]) if t in _KIND))
        what = next((name for name, them in _IS if them & set(types)), "edition" if saint_life.ids_of(item, "P629") else "work")
        strange = [t for t in types if t not in _KIND and t not in _PLAIN] if what == "work" else []
        unknown.update(strange)
        dates = [d for p in ("P571", "P577") for s in saint_life.best(item, p) for d in saint_life.edtf(s)[:1] if d]
        codes = list(dict.fromkeys(_CODES[n] for n in (labels[t] for t in saint_life.ids_of(item, "P407")) if n in _CODES))
        out[_wikidata_page(q)] = [("work", {
            "ref": f"wikidata:{q}", "title": title, "names": [n for i, n in enumerate(names) if n[0] != title and n not in names[:i]],
            "by": [[f"wikidata:{who}", "attributed" if set(_UNSURE) & (s.get("qualifiers") or {}).keys() else "author"]
                   for s in saint_life.best(item, "P50") for who in [saint_life.id_in(s)] if who],
            "same": [], "date": dates[0] if dates else None, "language": codes[0] if len(codes) == 1 else None,
            "kinds": kinds or ["other"] * bool(strange), "subjects": [f"wikidata:{s}" for s in saint_life.ids_of(item, "P921")],
            "part_of": next((f"wikidata:{w}" for w in saint_life.ids_of(item, "P361")), None), "is": what})]
    return out, unknown


# --- OrthodoxWiki ------------------------------------------------------------------

def text_pages(pages: List[dict], items: Dict[int, str]) -> ByPage:
    """The pages of the category Texts. Some are about Bibles or the devil, and none says whose it
    is, so each waits until somebody says it is a book. ``items``: a page's number -> its Wikidata id."""
    return {f"https://orthodoxwiki.org/index.php?curid={p['pageid']}": [("work", {
        "ref": f"orthodoxwiki:{p['pageid']}", "title": p["title"], "by": [],
        "same": [f"wikidata:{items[p['pageid']]}"] if p["pageid"] in items else [], "is": "work"})]
        for p in pages if "Texts" in {c.removeprefix("Category:") for c in p["categories"]}}


# --- Library of Congress -------------------------------------------------------------

def search_words(label: str) -> str:
    """An author's name without the years: the search takes the minus in "-407" for "not"."""
    return re.sub(r",? *-?(?:(?:active|approximately|born|died|flourished) *)?\(?-?\b\d.*$", "", label)


def holdings(by: str, author: str, label: str, answer: dict) -> List[Tuple[str, dict]]:
    """The books whose first contributor is exactly ``label``. The answer also has books about
    them, and by others of that name. ``author``: their id there."""
    out = []
    for hit in answer["hits"]:
        more = hit.get("more") or {}
        if (more.get("contributors") or [None])[0] == label and hit["aLabel"].startswith(f"{label}. "):
            out.append(("holding", {
                "ref": f"id.loc.gov:{hit['uri'].rsplit('/', 1)[1]}", "by": by, "author": author,
                "title": re.sub(r"[\[\]]", "", hit["aLabel"][len(label) + 2:]).strip(),
                "headings": [h.rstrip(".") for h in more.get("subjects") or ()]}))
    return out


def lived(entity: dict) -> List[Optional[int]]:
    """The years of birth and death, None for what Wikidata doesn't say."""
    def year(prop: str) -> Optional[int]:
        for s in saint_life.best(entity, prop):
            value = saint_life.value_in(s)
            if value and value.get("precision", 0) >= 8:        # a decade or better
                return int(re.match(r"[+-]\d+", value["time"])[0])
        return None
    return [year("P569"), year("P570")]


# --- Running -------------------------------------------------------------------------

async def _wikidata_people(config, db) -> Dict[str, str]:
    """{Wikidata id: name} of everybody in the data set."""
    path = config.saints.curation_path
    built = build(await db.all_saint_names(include_merged=True), await db.dataset_claims(), await db.export_saints(),
                  curation.load(path) if path else {}, saint_ids.load(config.people.ids_path), (),
                  await people_sources.records(config, db))
    names = {r["id"]: r["name"] for r in built.records if r["record"] == "person"}
    return {r["value"]: names[r["person"]] for r in built.records if r["record"] == "external_id" and r["scheme"] == "wikidata"}


async def _rows(db, source: str) -> List[dict]:
    return [r for r in await db.source_records() if r["source"] == source and r["kind"] in KINDS]


async def _store(db, name: str, source_id: int, pages: ByPage, license: str, credit: Dict[str, str], default: str,
                 keep: Collection[str] = ()) -> None:
    before = {r["locator"] for r in await _rows(db, name)}
    gone = before - pages.keys() - set(keep)
    if 2 * len(gone) > len(before):
        raise ValueError(f"{len(gone)} of {len(before)} works would go at once")
    # A page that tells of a person isn't a book's.
    persons = {r["locator"] for r in await db.source_records() if r["source"] == name and r["kind"] not in KINDS}
    await people_sources._store(db, name, source_id, {k: v for k, v in pages.items() if k not in persons}, license, credit, default, keep, KINDS)


async def _orthodoxwiki(config, db, http: Http, _) -> None:
    pages = await db.fetch_saint_candidate_pages()
    items = {number: min(them) for number, them in (await wikidata_pages(http)).items() if len(them) == 1}
    found = text_pages(pages, items)
    source = await db.upsert_source(name="orthodoxwiki", base_license=ORTHODOXWIKI_LICENSE, attribution_template=None,
                                    requires_per_item_check=False, notes="OrthodoxWiki saint pages (bio enrichment).")
    credit = {f"https://orthodoxwiki.org/index.php?curid={p['pageid']}": p["attribution"] for p in pages if p["attribution"]}
    await _store(db, "orthodoxwiki", source.source_id, found, ORTHODOXWIKI_LICENSE, credit, f"OrthodoxWiki, {ORTHODOXWIKI_LICENSE}")
    log.info("[books] OrthodoxWiki: %d pages in the category Texts.", len(found))


async def _wikidata(config, db, http: Http, _) -> None:
    people = sorted(await _wikidata_people(config, db), key=lambda q: int(q[1:]))
    # What OrthodoxWiki's pages are about, by Wikidata's word.
    wanted = {same.split(":")[1] for r in await _rows(db, "orthodoxwiki") for same in r["value"]["same"]}
    for i in range(0, len(people), PEOPLE_AT_ONCE):
        wanted |= await items_with(http, "|".join(f"P50={q}" for q in people[i:i + PEOPLE_AT_ONCE]))
        log.info("[books] asked for the works of %d/%d people.", min(i + PEOPLE_AT_ONCE, len(people)), len(people))
    # A search may answer and leave some out. So what we have is read again, and the item itself says whose it is.
    unfound = {r["value"]["ref"].split(":")[1] for r in await _rows(db, "wikidata")} - wanted
    wanted |= unfound
    entities = await saint_life.fetch_entities(http, wanted, "claims|labels", "books", "|".join((*_LANGUAGES, *_ELSE)))
    named = await saint_life.fetch_entities(http, {t for e in entities.values() for t in _named(e)}, "labels", "books")
    pages, unknown = wikidata_works(entities, {q: ((e.get("labels") or {}).get("en") or {}).get("value", q) for q, e in named.items()})
    source = await db.upsert_source(name="wikidata", base_license=saint_life.LICENSE, attribution_template=None,
                                    requires_per_item_check=False, notes="Wikidata: lives, offices, ties and books.")
    # What wasn't answered keeps what we had.
    keep = {_wikidata_page(q) for q in wanted} - pages.keys()
    for where in (_wikidata_page(q) for q in unfound if not set(people) & set(saint_life.ids_of(entities.get(q, {}), "P50"))):
        pages.pop(where, None)
    await _store(db, "wikidata", source.source_id, pages, "CC0-1.0", {}, "Wikidata", keep)
    said = Counter(v["is"] for them in pages.values() for _, v in them)
    log.info("[books] Wikidata: %d of %d items read: %s. Types we don't know: %s.", len(pages), len(wanted),
             ", ".join(f"{n} {what}" for what, n in said.most_common()), ", ".join(f"{t} ({n})" for t, n in unknown.most_common(20)) or "none")


async def _writers(config, db, http: Http) -> Tuple[Dict[str, str], Dict[str, dict]]:
    """Everybody, and what Wikidata has on whoever wrote something, by its own word or because a
    source calls them a writer."""
    people = await _wikidata_people(config, db)
    writers = {by.split(":")[1] for r in await _rows(db, "wikidata") if r["value"]["is"] == "work" for by, _ in r["value"]["by"]}
    writers |= await _called_writers(config, db)
    return people, await saint_life.fetch_entities(http, writers & people.keys(), "claims", "books")


async def _loc(config, db, http: Http, library: Http) -> None:
    """One page for each author, so that a run can be stopped; the next starts with whom it hasn't read."""
    people, entities = await _writers(config, db, http)
    authors = {f"{LIBRARY}/authorities/names/{n}": (q, n) for q, e in sorted(entities.items())
               for s in saint_life.best(e, "P244") for n in [saint_life.value_in(s)] if n}
    source = await db.upsert_source(name="loc.gov", base_license=LIBRARY_LICENSE, attribution_template=None,
                                    requires_per_item_check=False, notes="Library of Congress: titles and subject headings.")
    before = defaultdict(list)
    read_at: Dict[str, object] = {}
    for r in await _rows(db, "loc.gov"):
        before[r["locator"]].append(r["value"])
        read_at[r["locator"]] = r["observed_at"]
    for where, them in before.items():          # the person was answered for, and has another id now, or none
        if where not in authors and them[0]["by"].split(":")[1] in entities:
            await db.replace_source_records(source.source_id, where, [], "Library of Congress", LIBRARY_LICENSE)
    order = sorted(authors, key=lambda w: (w in read_at, str(read_at.get(w, "")), people[authors[w][0]], w))
    found = 0
    for n, where in enumerate(order, 1):
        q, number = authors[where]
        try:
            label = (await library.get_headers(where)).get("x-preflabel")
            if not label:
                raise HttpError("no name given")
            answer = await library.get_json(f"{LIBRARY}/resources/works/suggest2",
                                            {"searchtype": "keyword", "count": 250, "q": search_words(label)})
            said = holdings(f"wikidata:{q}", number, label, answer)
            years = lived(entities[q])
            said = [(kind, {**v, "lived": years}) for kind, v in said]
            whole = answer["count"] <= len(answer["hits"])
        except (HttpError, KeyError, TypeError, AttributeError, ValueError) as exc:
            log.warning("[books] %s can't be read, so what the library said before stays: %s", people[q], exc)
            continue
        if not whole:
            log.warning("[books] %s: the library has %s records and gave %d, so some are missing.", people[q], answer["count"], len(answer["hits"]))
            said = [(kind, {**v, "incomplete": True}) for kind, v in said]
            there = {v["ref"] for _, v in said}
            said += [("holding", {**v, "lived": years}) for v in before[where] if v["ref"] not in there]
        if 2 * len(said) < len(before[where]):
            log.warning("[books] %s: only %d books, where there were %d; not used.", people[q], len(said), len(before[where]))
            continue
        await db.replace_source_records(source.source_id, where, said, "Library of Congress", LIBRARY_LICENSE)
        found += len(said)
        log.info("[books] [%d/%d %.1f%%] %s: %d books.", n, len(order), 100 * n / len(order), people[q], len(said))
    log.info("[books] Library of Congress: %d books of %d authors.", found, len(order))


async def _openlibrary(config, db, http: Http, _) -> None:
    folder = config.books.openlibrary_folder
    if not os.path.isdir(folder):
        log.info("[books] Open Library is passed over: its two files aren't in %s (scraper.conf says where they are).", folder)
        return
    _, entities = await _writers(config, db, http)

    def ids(entity: dict, prop: str) -> set:
        return {str(x) for s in saint_life.best(entity, prop) for x in [saint_life.value_in(s)] if x}
    writers = {f"wikidata:{q}": {"ids": {x for x in ids(e, "P648") if x.endswith("A")}, "viaf": ids(e, "P214"), "lived": lived(e)}
               for q, e in entities.items()}
    pages = await asyncio.to_thread(open_library.read, folder, writers)
    before = await _rows(db, "openlibrary.org")
    if 2 * sum(map(len, pages.values())) < len(before):
        raise ValueError(f"{sum(map(len, pages.values()))} titles, where there were {len(before)}")
    source = await db.upsert_source(name="openlibrary.org", base_license="unknown", attribution_template=None,
                                    requires_per_item_check=False, notes="Open Library: titles and subjects.")
    keep = {r["locator"] for r in before if r["value"]["by"] not in writers}     # not answered for
    await _store(db, "openlibrary.org", source.source_id, pages, "unknown", {}, "openlibrary.org", keep - pages.keys())
    log.info("[books] Open Library: %d titles of %d writers; %d writers not found there.", sum(map(len, pages.values())),
             len({v["by"] for them in pages.values() for _, v in them}), len(writers) - len({v["by"] for them in pages.values() for _, v in them}))


async def _called_writers(config, db) -> set:
    """The Wikidata ids of those a source calls a writer or hymnographer."""
    out = set()
    for r in await people_sources.records(config, db):
        v = r["value"]
        if r["kind"] == "person" and any(x["role"] in ("writer", "hymnographer") for x in v.get("roles", ())):
            out |= {ref.split(":")[1] for ref in (v["ref"], *v["same"]) if ref.startswith("wikidata:")}
    return out


_SOURCES = {"orthodoxwiki": _orthodoxwiki, "wikidata": _wikidata, "loc": _loc, "openlibrary": _openlibrary}      # each asks about what the one before found


async def run_books(config, db, http: Http, library: Http) -> None:
    if not config.books.enabled:
        log.warning("books.enabled is false in the config; nothing to read.")
        return
    for name, run in _SOURCES.items():
        if name not in (config.books.only or config.books.sources):
            continue
        try:
            await run(config, db, http, library)
        except (HttpError, KeyError, TypeError, AttributeError, ValueError) as exc:
            log.warning("[books] %s can't be read, so what it said before stays: %s: %s", name, type(exc).__name__, exc)
