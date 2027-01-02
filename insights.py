"""What the review site works out across the data: whom an entry may mean, which two may be one
saint, which dates disagree, and who matters most. Pure: reads an ``audit.Model`` and changes
nothing. Names only make suggestions here; a person answers them.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from functools import lru_cache
from typing import Dict, FrozenSet, Iterable, List, NamedTuple, Optional, Set, Tuple

import curation
from dataset import fact_key
from dataset_build import _at_odds
from dedupe import _EVENT, _GREAT_SEES, _NEWER, _WORD, _shared, fold, fold_first, is_group, read_name, told_apart, why

# --- Who matters most ---------------------------------------------------------


def importance(model) -> Dict[str, Tuple[int, int, int]]:
    """{id: (ties, lives of others that name them, books)}. Read it from the model, which keeps it."""
    ties = Counter(x for f in model.by["link"] if f["status"] != "rejected" for x in (f["person"], f["other_person"]))
    books = Counter(f["person"] for f in model.by["authorship"] if f["status"] != "rejected")
    owner = defaultdict(set)
    for id_, s in model.saints.items():
        for name in (s["name"], *s["names"]):
            if len(name.split()) >= 3:          # shorter ones are said of many
                owner[name].add(id_)
    lives = tuple((f["person"], f["body"]) for f in model.by["text"] if f["kind"] == "life" and f["status"] != "rejected")
    spots, named = _capitals(tuple(body for _, body in lives)), {}
    for name, ids in owner.items():
        start = re.match(r"\w+", name)
        if len(ids) == 1 and start:
            id_, = ids
            named.setdefault(id_, set()).update(lives[n][0] for n, at in spots.get(start[0], ())
                                                if lives[n][1].startswith(name, at) and not lives[n][1][at + len(name):at + len(name) + 1].isalnum())
    return {id_: (ties[id_], len(named.get(id_, set()) - {id_}), books[id_]) for id_ in model.saints}


@lru_cache(maxsize=1)           # a save hardly ever changes a life, and reading 3 MB takes a while
def _capitals(texts: Tuple[str, ...]) -> Dict[str, List[Tuple[int, int]]]:
    """Where each word with a capital stands: [(which text, position)]."""
    out = defaultdict(list)
    for n, text in enumerate(texts):
        for word in re.finditer(r"\b[^\W\d_a-z]\w*", text):
            out[word[0]].append((n, word.start()))
    return out


def weight(counts: Tuple[int, int, int]) -> int:
    ties, lives, books = counts
    return ties + lives + min(books, 10)        # or a printer's list of sermons would outweigh everybody


# --- Whom a calendar entry means ------------------------------------------------

_LITTLE = frozenset("a an and at in of on the to our st ss sts saint saints holy blessed righteous venerable most".split())
# With a first name these say who it is; "Martyr John" or "Bishop John" doesn't. "God" is for the Mother of God.
_TELLING = frozenset(map(fold, "apostle evangelist prophet prophetess archangel forerunner god".split()))
# Somebody named only to say who another one is, or what a monastery is called.
_RELATIVE = re.compile(r"(?i)\braised [^,(]* by [^,(]*|\b(?:parents?|father|mother|sons?|daughters?|brothers?|sisters?|wife|husband|disciples?|companions?|"
                       r"teachers?|nephew|uncle) of (?!god\b|the lord\b)(?:(?:sts|ss|saints)\b.*|[^,(]*)")
_MONASTERY = re.compile(r"(?i)\b(?:of|at|in|from|near) (?:the )?(?:(?!of |at |in )[^\s,]+ )*?(?:monastery|convent|lavra|abbey)\b(?: of [^,]*)?")


class Called(NamedTuple):
    id: str
    words: FrozenSet[str]
    epithets: FrozenSet[str]
    newer: bool


def _plain(text: str) -> str:
    """Without years and second spellings. The calendars call Mary "Theotokos", her names say "Mother of God"."""
    return re.sub(r"(?i)\btheotokos\b", "Mother of God", re.sub(r"\([^()]*\)", " ", text))


@lru_cache(maxsize=None)
def _words(text: str) -> FrozenSet[str]:
    return frozenset(fold(w) for w in _WORD.findall(text) if w.lower() not in _LITTLE)


@lru_cache(maxsize=None)
def _about(title: str) -> Tuple[FrozenSet[str], FrozenSet[str], bool]:
    """(first names it may give, its words, whether it says "the New") without who is only named in passing."""
    text = _RELATIVE.sub(" ", _MONASTERY.sub(" ", _plain(title)))
    return (frozenset(fold_first(w) for w in _WORD.findall(text) if w.lower() not in _LITTLE), _words(text), bool(_NEWER.search(text)))


def _people(model) -> Set[str]:
    """First names, folded, that somebody has."""
    return {read_name(s["name"]).first for s in model.saints.values()} - {""}


def _called(model) -> Dict[str, List[Called]]:
    """First name -> who has it, under each of their names."""
    out = defaultdict(list)
    for id_, s in model.saints.items():
        if s["sainthood"] != "not_a_saint" and not _EVENT.search(s["name"]):       # an icon some list calls a saint
            for name in {_plain(x) for x in (s["name"], *s["names"])} - {""}:
                words = _words(name)
                if len(words) > 1 and not name[0].islower():        # "in the Near Caves" is no name
                    first, epithets = read_name(name)
                    out[first].append(Called(id_, words, epithets, bool(_NEWER.search(name))))
    known = _people(model) | {"god"}
    # Lists of names also hold what nobody is called: "Right Hand of God".
    return {first: them for first, them in out.items() if first in known}


def _days(model) -> Dict[str, Set[str]]:
    """Every feast day known of each, also those that name no church: a candidate has only such."""
    out = {id_: set(s["days"]) for id_, s in model.saints.items()}
    for r in model.rows:
        id_ = None if r["merged_into"] else model.id_at.get(r["qid"] or r["canonical_name"])
        if id_ in out:
            out[id_].update(r["feast_day"])
    return out


def entry_leads(model, entries: Iterable[dict]) -> Dict[str, List[str]]:
    """{entry: up to 3 saints it may mean, best first}: one whose whole name is in its title, or who has
    its day, a first name of it and another word. A day and a first name alone were wrong more often than right."""
    called, days, out = _called(model), _days(model), {}
    for e in entries:
        firsts, words, newer = _about(e["title"])
        found = {}
        for first in firsts:
            for c in called.get(first, ()):
                whole = c.words <= words
                day = not days[c.id].isdisjoint(e["days"])
                if not (whole or day) or c.newer != newer and not whole:
                    continue
                named = whole and bool(c.epithets - _GREAT_SEES or not c.epithets and c.words & _TELLING)
                shared = len(_shared(c.epithets, words)) if day else 0
                if named or day and (whole or shared):
                    found[c.id] = max(found.get(c.id, ()), (named, day, len(c.words & words), shared))
        if found:
            out[e["id"]] = sorted(found, key=lambda i: (found[i], weight(model.importance[i]), i), reverse=True)[:3]
    return out


_PART = re.compile(r"[^,]*?\b(?:of|by) ")
_HAPPENED = re.compile(r"(?i)\b(?:glorification|martyrdom|burning|arrival|heads?|hands?)\b")


def _whose(title: str) -> str:
    """Without what happened: "Repose of Zachariah and Elizabeth" names two, as "Zachariah and Elizabeth" does."""
    while (part := _PART.match(title)) and (_EVENT.search(part[0]) or _HAPPENED.search(part[0])):
        title = title[part.end():]
    return title


def several(model, entries: Iterable[dict], leads: Dict[str, List[str]]) -> Set[str]:
    """Entries that name several people, as far as their titles or the suggestions show. One key must
    not answer those."""
    people = _people(model)

    def firsts(id_):
        s = model.saints[id_]
        return {read_name(name).first for name in (s["name"], *s["names"])}
    out = set()
    for e in entries:
        them = [firsts(id_) for id_ in leads.get(e["id"], ())]
        # "Conception by St Anna of the Theotokos" has no "and".
        if is_group(e["title"], people) or is_group(_whose(e["title"]), people) or any(a.isdisjoint(b) for a in them for b in them):
            out.add(e["id"])
    return out


def likely(model, entries: Iterable[dict]) -> List[str]:
    """Entries with leads in the order to ask: first those that could confirm a candidate, the most important
    one first. Each candidate gets one turn before any gets a second, because one feast is enough: Mary has 170."""
    turns, out = Counter(), []
    for e in sorted(entries, key=lambda e: (e["several"], e["occasion"] == "icon")):       # the plainest first
        who = max((i for i in e["leads"] if model.saints[i]["sainthood"] == "candidate"),
                  key=lambda i: weight(model.importance[i]), default=None)
        turns[who] += 1
        out.append((who is None, turns[who], -weight(model.importance[who]) if who else 0, len(out), e["id"]))
    return [x[-1] for x in sorted(out)]


# --- Two that may be one saint ---------------------------------------------------

class _Families:
    """Which names are one saint, once what was decided is carried out, and who is somebody else."""

    def __init__(self, rows: List[dict], decisions: Dict[str, dict]):
        self.row = {k: r for r in rows for k in (r["qid"], r["canonical_name"]) if k}
        self.main = {r["id"]: r["merged_into"] or r["id"] for r in rows}
        self.qid = {r["id"]: r["qid"] for r in rows if r["qid"] and not r["merged_into"]}
        for a, b in curation.pairs(decisions, curation.SAME):
            a, b = self.of(a), self.of(b)
            if None not in (a, b) and a != b and not (a in self.qid and b in self.qid):
                loser, winner = (a, b) if b in self.qid or a not in self.qid and b < a else (b, a)
                self.main[loser] = winner
        self.different = {frozenset(map(self.of, p)) for p in curation.pairs(decisions, curation.DIFFERENT)}

    def of(self, name: str) -> Optional[int]:
        """The row id of the main saint."""
        id_ = self.row[name]["id"] if name in self.row else None
        while id_ is not None and self.main[id_] != id_:
            id_ = self.main[id_]
        return id_

    def open(self, a: str, b: str) -> bool:
        """Whether it still has to be asked if these two are one."""
        a, b = self.of(a), self.of(b)
        return None not in (a, b) and a != b and not (a in self.qid and b in self.qid) and frozenset((a, b)) not in self.different


def pair_leads(model, rows: List[dict], claims: List[dict]) -> List[Tuple[str, str]]:
    """Names of a candidate and of a saint whom a calendar has, with one first name and one day."""
    families, by_day, names = _Families(rows, model.decisions), defaultdict(set), defaultdict(list)
    mine = {}                                   # id -> its main row
    for r in rows:
        id_ = model.id_at.get(r["qid"] or r["canonical_name"])
        if id_ in model.saints:
            names[id_].append(r["canonical_name"])
            if not r["merged_into"]:
                mine.setdefault(id_, r)
    for id_ in mine:
        for day in model.saints[id_]["days"]:
            by_day[day].add(id_)

    def first(id_):
        return {read_name(x).first for x in (mine[id_]["canonical_name"], model.saints[id_]["name"])} - {""}
    found = {(id_, other) for id_ in mine if model.saints[id_]["sainthood"] == "candidate"
             for day in mine[id_]["feast_day"] for other in by_day[day]
             if model.saints[other]["sainthood"] == "confirmed" and first(id_) & first(other)
             and model.saints[id_]["kind"] == model.saints[other]["kind"]
             and families.open(mine[id_]["canonical_name"], mine[other]["canonical_name"])}
    theirs = {x for pair in found for id_ in pair for x in names[id_]}
    apart = {frozenset(p) for p in told_apart(c for c in claims if c["claimed_as"] in theirs)}
    return sorted((mine[a]["canonical_name"], mine[b]["canonical_name"]) for a, b in found
                  if not any(frozenset((x, y)) in apart for x in names[a] for y in names[b]))


def pair_rows(model, asked: List[dict], rows: List[dict], claims: List[dict]) -> List[dict]:
    """What the page shows of each pair still to decide: ``asked``, as ``curate.build_pairs`` gives them,
    then the leads. The first of two ``sides`` becomes the main one, as ``dedupe.decided`` does it."""
    families, by_name = _Families(rows, model.decisions), {r["canonical_name"]: r for r in rows}
    joined, entry_of = defaultdict(list), {title: id_ for id_, title in model.title.items()}
    for r in rows:
        if r["merged_into"]:
            joined[r["merged_into"]].append(r["canonical_name"])

    def side(r):
        id_ = model.id_at.get(r["qid"] or r["canonical_name"])
        s = model.saints.get(id_)
        kept = [o for name in (r["canonical_name"], *joined[r["id"]]) for o in model.kept.get(entry_of.get(name), ())]
        return {"name": r["canonical_name"], "id": id_ if s else None, "qid": r["qid"], "days": sorted(r["feast_day"]),
                "churches": s["churches"] if s else sorted({o["church"] for o in kept}),
                "names": sorted({*r["alt_names"], *joined[r["id"]]} - {r["canonical_name"]}),
                "dates": [model._shown(f)["says"] for f in model.own.get(id_, ()) if f["record"] == "life_event" and f["status"] != "rejected"],
                "text": (r["bio_text"] or r["description"] or "")[:600]}
    found = [(*(x["name"] for x in p["sides"]), p["why"]) for p in asked]
    for a, b in pair_leads(model, rows, claims):
        found.append((a, b, "The same first name. " + why(set(by_name[a]["feast_day"]), set(by_name[b]["feast_day"]), None)))
    out = {}
    for a, b, reason in found:
        if a in by_name and b in by_name and families.open(a, b):
            two = sorted((by_name[a], by_name[b]), key=lambda r: (not r["qid"], r["id"]))
            idents = [r["qid"] or r["canonical_name"] for r in two]
            out.setdefault(curation.pair_key(*idents), {"pair": idents, "why": reason, "sides": [side(r) for r in two]})
    return [{"id": key, **p} for key, p in out.items()]


# --- Accounts that disagree --------------------------------------------------------

def disputes(model) -> List[dict]:
    """One question for each event of a saint that sources disagree on: all its disputed facts, and those
    accepted before that one of them contradicts. Not once a person ruled that all stay disputed. ``rest``: what
    each fact's decision says besides the ruling, a whole fact if somebody added it; a new ruling must keep it.
    ``agree``: for each fact, the others that can be right along with it; ``still``: those that could each be, but
    not together (a year settles nothing between two places), so that they have to be asked again."""
    events = defaultdict(list)
    for f in model.by["life_event"]:
        if f["status"] in ("disputed", "accepted"):
            events[f["person"], f["kind"]].append(f)
    out = []
    for (person, kind), them in events.items():
        disputed = [f for f in them if f["status"] == "disputed"]
        said = {fact_key(f): model.decisions.get(model.written.get(f"fact:{fact_key(f)}"), {}) for f in them}
        if person not in model.saints or all((d.get("status") or d.get("record", {}).get("status")) == "disputed"
                                             for d in (said[fact_key(f)] for f in disputed)):
            continue
        facts = [f for f in them if f in disputed or any(_at_odds(f, other) for other in disputed)]
        agree, still = {}, {}
        for f in facts:
            them = [other for other in facts if other is not f and not _at_odds(f, other)]
            split = [a for a in them if any(_at_odds(a, b) for b in them)]
            agree[fact_key(f)], still[fact_key(f)] = [fact_key(a) for a in them if a not in split], [fact_key(a) for a in split]
        out.append({"id": f"{person}:{kind}", "saint": person, "kind": kind, "facts": [model._shown(f) for f in facts],
                    "rest": {fact_key(f): {k: v for k, v in said[fact_key(f)].items() if k not in ("status", "note")} for f in facts},
                    "agree": agree, "still": still})
    return out
