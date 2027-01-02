"""Who somebody in a source may be, among the people we have. Only leads: a name, even with the
same feast day, never joins two people. A person decides.

Measured against Wikidata's own links to OrthodoxWiki pages, the likely leads were right 121
times of 123 (docs/adr/0013-one-table-for-new-crawlers.md).
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Callable, Dict, Iterable, List, Optional, Set

from ortho.saints.dedupe import Saint, _closeness, _evidence, _only_ones, _same_year, _shared, build_saints
from ortho.saints.feast_text import stated
from ortho.saints.saint_sources import normalize_name
from ortho.saints.saint_story import plain_article

LIKELY = 3                      # of ``dedupe._evidence``: a name and something else agree


def row(name: str, names: Iterable[str] = (), about: str = "", days: Iterable[str] = (), id_=0, qid=None) -> dict:
    """Somebody in the shape of ``Storage.all_saint_names``, to compare."""
    return {"id": id_, "canonical_name": name, "alt_names": list(names), "qid": qid, "feast_day": list(days),
            "description": None, "bio_text": about, "merged_into": None}


class Finder:
    def __init__(self, rows: Iterable[dict]):
        rows = [{"alt_names": [], "feast_day": [], "description": None, "bio_text": None, **r} for r in rows]
        self.saints = build_saints(rows, {})
        self.only_ones = _only_ones(self.saints)
        self.by_first: Dict[str, List[Saint]] = defaultdict(list)
        self.called: Dict[str, List[Saint]] = defaultdict(list)
        self.by_word: Dict[str, List[Saint]] = defaultdict(list)
        main = {r["id"]: r["canonical_name"] for r in rows if not r["merged_into"]}
        saint = {s.name: s for s in self.saints}
        for s in self.saints:
            for first in {n.first for n in s.names} - {""}:
                self.by_first[first].append(s)
            for word in _words(s):
                self.by_word[word].append(s)
        for r in rows:
            owner = saint.get(main.get(r["merged_into"] or r["id"]))
            for name in {normalize_name(n) for n in (r["canonical_name"], *r["alt_names"])} - {""}:
                if owner and owner not in self.called[name]:
                    self.called[name].append(owner)

    def leads(self, person: dict, ok: Callable[[Saint], bool] = lambda s: True,
              loose: bool = False) -> List[dict]:
        """[{name, qid, likely, why}], best first. ``person`` as ``row`` makes it; ``loose``
        also gives those who only share two words, if there is nothing better."""
        me, = build_saints([person], {})
        same = {s.name for n in (me.name, *person["alt_names"]) for s in self.called.get(normalize_name(n), ())}
        pool = {s.name: s for first in {n.first for n in me.names} - {""} for s in self.by_first[first]}
        pool.update((s.name, s) for n in (me.name, *person["alt_names"]) for s in self.called.get(normalize_name(n), ()))
        found = []
        for s in pool.values():
            level = _evidence(me, s, self.only_ones) if ok(s) else 0
            if level or s.name in same and ok(s):
                found.append((level, s.name in same, _closeness(me, s), s))
        if loose and not found:
            # Perhaps a saint with another first name ("Sabas"), or one named in a group's entry.
            first, words = me.own.first, _words(me)
            for s in {s.name: s for w in words for s in self.by_word[w]}.values():
                if ok(s) and first in _words(s) and (
                        first == s.own.first and me.days & s.days or len(_shared(words, _words(s))) > 1):
                    found.append((0, False, _closeness(me, s), s))
        found.sort(key=lambda x: (-x[0], -x[1], -x[2], x[3].name))
        return [{"name": s.name, "qid": s.qid, "likely": level >= LIKELY, "why": _why(me, s, same)}
                for level, _, _, s in found]


def _words(s: Saint) -> Set[str]:
    return {w for n in s.names for w in {n.first, *n.epithets}} - {""}


def _why(a: Saint, b: Saint, same: Iterable[str]) -> str:
    said = ["same name" if b.name in same else "similar name"]
    days = sorted(a.days & b.days)
    if days:
        said.append("feast " + ", ".join(days))
    elif a.days and b.days:
        said.append("feast days differ")
    if _same_year(a, b):
        said.append("same year of death")
    return ", ".join(said)


# --- OrthodoxWiki pages --------------------------------------------------------

PAGES_LOCATOR = "https://orthodoxwiki.org/Category:Saints"      # of our list of sorted pages
_SAINTS = re.compile(r"saints$|martyrs|^saints|seventy apostles", re.I)
_BOOKS = {"Texts", "Scripture", "Old Testament", "New Testament", "Gospels"}
_NO_PERSON = re.compile(r"disambiguation|calendar|\blists? of\b|^(?:relics|saints?|martyrs?|synaxis)\b.{0,12}$", re.I)
_MONTHS = {m: n for n, m in enumerate(
    "January February March April May June July August September October November December".split(), 1)}
_LINKED_DAY = re.compile(rf"\[\[({'|'.join(_MONTHS)}) (\d{{1,2}})\]\]")


def in_saint_category(categories: Iterable[str]) -> bool:
    return any(_SAINTS.search(c.split(":", 1)[-1]) for c in categories)


def in_book_category(categories: Iterable[str]) -> bool:
    return not _BOOKS.isdisjoint(c.split(":", 1)[-1] for c in categories)


def no_person(title: str) -> bool:
    return bool(_NO_PERSON.search(title))


def days_of(content: str) -> List[str]:
    """Days a page links or states."""
    return sorted({f"{_MONTHS[m]:02d}-{int(d):02d}" for m, d in _LINKED_DAY.findall(content)}
                  | {day for day, _ in stated(plain_article(content))})


def sort_page(page: dict, finder: Finder, item: Optional[str] = None) -> dict:
    """What we can say of a page of OrthodoxWiki that is about none of our saints for certain.
    ``item`` is its Wikidata id, where that is nobody we have."""
    article = plain_article(page["content"])
    days = days_of(page["content"])
    me = row(page["title"], about=article[:800], days=days)
    leads = []
    if no_person(page["title"]) or build_saints([me], {})[0].group:
        kind = "neither"
    else:
        leads = finder.leads(me, (lambda s: not s.qid) if item else (lambda s: True), loose=True)
        kind = "likely" if leads and leads[0]["likely"] else "possible" if leads else "new"
    return {"page": page["pageid"], "title": page["title"], "class": kind, "item": item, "days": days,
            "leads": [[x["name"], x["why"]] for x in leads[:5]], "opening": article[:400]}
