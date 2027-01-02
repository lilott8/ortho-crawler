"""Who is one saint once the decided pairs are carried out, whether or not the database has done so
yet. The one place that works this out: ``dedupe`` carries it out, the review site asks. Pure.

Self-check: tests/test_saint_identity.py
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from ortho.review import curation


class Identities:
    """``rows``: ``Storage.all_saint_names(include_merged=True)``. ``decisions``: None for how the
    database is now. A saint is given by Wikidata id, or by name."""

    def __init__(self, rows: List[dict], decisions: Optional[Dict[str, dict]] = None):
        self.split: List[str] = []              # names to split off,
        self.join: List[Tuple[str, str]] = []   # then (name, main saint's name) to join
        self.impossible: List[str] = []         # why a decided pair can't be joined
        self._rows = rows
        self._find = {k: r for r in rows for k in (r["qid"], r["canonical_name"]) if k}
        self._by_id = {r["id"]: r for r in rows}
        self._main = {r["id"]: r["merged_into"] or r["id"] for r in rows}
        if decisions is not None:
            self._decide(curation.pairs(decisions, curation.SAME), curation.pairs(decisions, curation.DIFFERENT))
        self._different = {frozenset(map(self.main, p)) for p in curation.pairs(decisions or {}, curation.DIFFERENT)}

    def _decide(self, same: List[Tuple[str, str]], different: List[Tuple[str, str]]) -> None:
        # A saint that got its own QID since it was merged is somebody in his own right,
        # until the evidence says otherwise again.
        split = [r for r in self._rows if r["merged_into"] and r["qid"]]
        for a, b in different:
            if None not in (self.main(a), self.main(b)) and self.main(a) == self.main(b):
                split += [r for r in (self._find[a], self._find[b]) if r["merged_into"]]
        for row in split:
            self._main[row["id"]] = row["id"]
        self.split = list(dict.fromkeys(r["canonical_name"] for r in split))
        for a, b in same:
            one, other = self.main(a), self.main(b)
            if None in (one, other):
                self.impossible.append(f"{a!r} + {b!r} not joined: no saint called {a if one is None else b!r}.")
                continue
            loser, winner = sorted((self._by_id[one], self._by_id[other]), key=lambda r: (r["qid"] is not None, -r["id"]))
            if loser is winner:
                continue
            if loser["qid"]:
                self.impossible.append(f"{a!r} + {b!r} not joined: that would join two Wikidata ids.")
                continue
            self._main[loser["id"]] = winner["id"]
            self.join.append((loser["canonical_name"], winner["canonical_name"]))

    def main(self, saint: str) -> Optional[int]:
        """The row id of the main saint; None if there is nobody of that name or id."""
        if saint not in self._find:
            return None
        id_ = self._find[saint]["id"]
        while self._main[id_] != id_:
            id_ = self._main[id_]
        return id_

    def holds(self, pair: dict) -> bool:
        """Whether a pair decision is true of these saints."""
        a, b = map(self.main, pair["pair"])
        return None not in (a, b) and (a == b) == (pair["status"] == curation.SAME)

    def open(self, a: str, b: str) -> bool:
        """Whether it still has to be asked if these two are one."""
        one, other = self.main(a), self.main(b)
        return (None not in (one, other) and one != other and frozenset((one, other)) not in self._different
                and not (self._by_id[one]["qid"] and self._by_id[other]["qid"]))

    def rows_after(self, claims: List[dict]) -> List[dict]:
        """The rows as they'd be after that. ``claims``: ``Storage.feast_day_claims``."""
        # ponytail: close, not exact: a split name lacks its own aliases and text, and its main
        # saint still has its days. Exact needs the ledger's reducer run without writing.
        by_name = {r["canonical_name"]: dict(r) for r in self._rows}
        for name in self.split:
            by_name[name].update(merged_into=None, feast_day=sorted(
                {c["value"] for c in claims if c["claimed_as"] == name}))
        for name, winner in self.join:
            loser, main = by_name[name], by_name[winner]
            for row in by_name.values():
                if row["merged_into"] == loser["id"]:
                    row["merged_into"] = main["id"]
            loser["merged_into"] = main["id"]
            for column in ("alt_names", "feast_day"):
                main[column] = list(dict.fromkeys(main[column] + loser[column]))
        return list(by_name.values())
