"""Who somebody in a source may be, among the people we have. Only leads: a name, even with the
same feast day, never joins two people. A person decides.

Measured against Wikidata's own links to OrthodoxWiki pages, the likely leads were right 121
times of 123 (docs/superpowers/plans/2027-01-01-people-graph-people-and-links.md).
"""

from __future__ import annotations

from collections import defaultdict
from typing import Callable, Dict, Iterable, List

from dedupe import Saint, _closeness, _evidence, _only_ones, _same_year, build_saints
from saint_sources import normalize_name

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
        main = {r["id"]: r["canonical_name"] for r in rows if not r["merged_into"]}
        saint = {s.name: s for s in self.saints}
        for s in self.saints:
            for first in {n.first for n in s.names} - {""}:
                self.by_first[first].append(s)
        for r in rows:
            owner = saint.get(main.get(r["merged_into"] or r["id"]))
            for name in {normalize_name(n) for n in (r["canonical_name"], *r["alt_names"])} - {""}:
                if owner and owner not in self.called[name]:
                    self.called[name].append(owner)

    def leads(self, person: dict, ok: Callable[[Saint], bool] = lambda s: True) -> List[dict]:
        """[{name, qid, likely, why}], best first. ``person`` as ``row`` makes it."""
        me, = build_saints([person], {})
        same = {s.name for n in (me.name, *person["alt_names"]) for s in self.called.get(normalize_name(n), ())}
        pool = {s.name: s for first in {n.first for n in me.names} - {""} for s in self.by_first[first]}
        pool.update((s.name, s) for n in (me.name, *person["alt_names"]) for s in self.called.get(normalize_name(n), ()))
        found = []
        for s in pool.values():
            level = _evidence(me, s, self.only_ones) if ok(s) else 0
            if level or s.name in same and ok(s):
                found.append((level, s.name in same, _closeness(me, s), s))
        found.sort(key=lambda x: (-x[0], -x[1], -x[2], x[3].name))
        return [{"name": s.name, "qid": s.qid, "likely": level >= LIKELY, "why": _why(me, s, same)}
                for level, _, _, s in found]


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
