"""From what the ``books`` importer read (``source_record``) to works, and facts about them.

A source names a work by a *reference*: ``wikidata:Q2625363``, ``orthodoxwiki:1234`` (a page's
number), and for a library's books ``id.loc.gov:<the author's id there> <plain title>``, or
``openlibrary.org:`` likewise. Two references are one work when a source says so by an id, or a person decided it
(``work:<reference>``). A title joins only a library's record to a work, if exactly one work of that
author has it: Ephrem wrote two De paenitentia. Pure. Self-check: tests/test_works.py
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
from collections import Counter, defaultdict
from functools import lru_cache
from typing import Collection, Dict, Iterable, List, NamedTuple, Optional, Tuple
from urllib.parse import urlsplit

from ortho import ROOT
from ortho.review import curation
from ortho.dataset import saint_ids
from ortho.people.people import NAME, PAGE, WIKIDATA, _Groups, as_key, as_ref, evidence

READINGS = os.path.join(ROOT, "dataset", "readings.jsonl")
LIBRARY, OPEN = "id.loc.gov:", "openlibrary.org:"      # the second only adds to what others have
_SCHEMES = {"id.loc.gov": "loc.gov"}            # of a reference -> the source's name
_LEADING = {"the", "a", "an", "de", "on"}


class Works(NamedTuple):
    plain: List[dict]
    facts: List[tuple]                          # (kind, evidence, status, fields)
    new_ids: List[dict]                         # lines for saint_ids.append
    work_of: Dict[str, str]                     # reference -> work
    headings: Dict[str, List[Tuple[str, str, dict]]]       # work -> (scheme, value, evidence)
    titles: Dict[str, List[Tuple[str, dict]]]   # work -> (title, evidence)
    undecided: List[dict]                       # pages nobody said are a book, and books by somebody who isn't here
    used: Collection[str]                       # decisions
    report: Dict[str, List[str]]
    leads: Collection[dict] = ()                # books only Open Library has, for somebody to add


@lru_cache(maxsize=100_000)
def plain(text: str) -> str:
    """Words without case, accents or punctuation. Latin's j and v are i and u."""
    text = "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))
    text = re.sub(r"(?<=\w)['’](?=\w)", "", text)           # who's
    return " ".join(re.sub(r"[\W_]+", " ", text).replace("j", "i").replace("v", "u").split())


def plain_title(text: str) -> str:
    """What two spellings of a title have in common."""
    words = plain(text.split(" : ")[0]).split()
    while len(words) > 1 and words[0] in _LEADING:
        words = words[1:]
    return " ".join(words)


def shelf_ref(v: dict) -> str:
    """The reference all of a library's records of one author's title share."""
    return f"{v['ref'].partition(':')[0]}:{v['author']} {plain_title(v['title'])}"


def readings_of(lines: Iterable[str]) -> List[dict]:
    """As source records. ValueError if one can't be right: the file is edited by hand."""
    out = []
    for n, v in enumerate(map(json.loads, lines), 1):
        if not isinstance(v, dict) or v.keys() != {"work", "title", "read_at", "language", "rights", "checked"} \
                or not all(isinstance(x, str) and x for x in v.values()) or not v["read_at"].startswith("https://"):
            raise ValueError(f"readings.jsonl, line {n}: needs work, title, read_at (https), language, rights and checked")
        site = urlsplit(v["read_at"]).netloc.removeprefix("www.")
        out.append({"source": site, "kind": "reading", "locator": v["read_at"], "value": v, "license": "unknown", "attribution": site,
                    "observed_at": v["checked"]})
    return out


def readings(path: str = READINGS) -> List[dict]:
    """Where works can be read: our own list, as the old volumes it names don't change."""
    with open(path, encoding="utf-8") as fh:
        return readings_of(x for x in fh if x.strip())


_ENGLISH = set("the of and to for with from by an is are how what why who our his her its as at toward towards after before between "
               "through into we you your my".split())
_FOREIGN = set("de la le les des du et der den ein eine im zu die das und von el los las y na u da di il e en un une dans sur ou al".split())


def in_english(title: str) -> bool:
    """As far as its small words tell. "Ultimate questions" has none, and is missed."""
    words = set(plain(re.split(r" [/=\[(]", title)[0]).split())
    return bool(words & _ENGLISH) and not words & _FOREIGN and all(ord(c) < 0x250 for c in title)


def longer(a: str, b: str) -> bool:
    """Is one plain title the other with something added? One word is too little to tell."""
    a, b = sorted((a.split(), b.split()), key=len)
    return len(a) > 1 and b[:len(a)] == a


def modern(lived: Optional[List[Optional[int]]]) -> bool:
    """``lived``: years of birth and death. What a library lists of older writers is mostly translations."""
    born, died = lived or (None, None)
    return died >= 1800 if died is not None else born is not None and born >= 1750


def _order(ref: str) -> tuple:
    """Wikidata's ids first, the older before the newer, then pages, then the library's."""
    number = re.fullmatch(r"\w+:Q?(\d+)", ref)
    return (not ref.startswith(WIKIDATA), (ref.startswith(OPEN), ref.startswith(LIBRARY)), int(number[1]) if number else 0, ref)


def _as_ref(key: str) -> str:
    return key if key.startswith((LIBRARY, OPEN)) else as_ref(key)


def gather(records: List[dict], place_of: Dict[str, str], known: List[dict], decisions: Dict[str, dict]) -> Works:
    """``place_of``: reference -> the person's id, for everybody in the data set; ``known``: the ids
    of works handed out so far."""
    places = [r for r in records if r["kind"] == "reading"]
    records = sorted((r for r in records if r["kind"] in ("work", "holding")),
                     key=lambda r: (_order(r["value"]["ref"]), r["source"], r["locator"], json.dumps(r["value"], sort_keys=True)))
    report = {"no_author": [], "two_titles": [], "left_out": []}
    said = defaultdict(list)                    # reference -> its records
    shelf = defaultdict(list)                   # the same for books of the library
    for r in records:
        v = r["value"]
        if r["kind"] == "work":
            said[v["ref"]].append(r)
        elif v["by"] in place_of and plain_title(v["title"]):
            shelf[shelf_ref(v)].append(r)

    def authors(refs: Collection[str]) -> Dict[str, List[tuple]]:
        """{person: [(role, record)]}"""
        out = defaultdict(list)
        for ref in refs:
            for r in said.get(ref, ()):
                for by, role in r["value"]["by"]:
                    if by in place_of:
                        out[place_of[by]].append((role, r))
            for r in shelf.get(ref, ()):
                out[place_of[r["value"]["by"]]].append(("author", r))
        return out

    def names(refs: Collection[str]) -> List[Tuple[str, Optional[str], dict]]:
        """(title, language, record), the one to show first."""
        them = [(v["title"], None, r) for ref in refs for r in said.get(ref, ()) for v in [r["value"]]]
        them += [(r["value"]["title"], None, r) for ref in refs for r in shelf.get(ref, ())]
        return them + [(text, language, r) for ref in refs for r in said.get(ref, ()) for text, language in r["value"].get("names", ())]

    # Which references are one work.
    now = saint_ids.current(known)
    keys_of = defaultdict(list)
    for id_, line in sorted(now.items()):
        keys_of[saint_ids.final(now, id_)] += line["keys"]
    ruling = {ref: decisions[f"work:{ref}"] for ref in {*said, *shelf} if f"work:{ref}" in decisions}
    used, groups = {f"work:{ref}" for ref in ruling}, _Groups()

    def apart(a: str, b: str) -> bool:
        """What a person said is stronger than a source's word that the two are one: whom they put
        with another work isn't held, what is no book takes nothing along, and a book of its own
        leaves a work that is one without it."""
        one, other = ruling.get(a, {}), ruling.get(b, {})
        return bool({"is", "nobook"} & {*one, *other}) or "new" in one and bool("new" in other or authors([b]))
    for ref in {*said, *shelf}:
        groups.top(ref)
        for r in said.get(ref, ()):
            for other in r["value"].get("same", ()):
                if other in said and not apart(ref, other) and not apart(other, ref):
                    groups.join(ref, other)
    records_of = defaultdict(list)              # a library's record by two of our writers is on both shelves
    for ref, them in shelf.items():
        for r in them:
            records_of[r["value"]["ref"]].append(ref)
    for ref, *others in records_of.values():
        for other in others:
            groups.join(ref, other)
    for ref, d in ruling.items():
        if "is" in d:
            there = [x for x in map(_as_ref, keys_of.get(saint_ids.final(now, d["is"]), ())) if x in said or x in shelf]
            if not there:
                used.discard(f"work:{ref}")
            for other in there:
                if "nobook" not in ruling.get(other, ()):
                    groups.join(ref, other)
    families = sorted((sorted(family, key=_order) for family in groups.all()), key=lambda f: _order(f[0]))
    ruled = {family[0]: {k for ref in family for k in ruling.get(ref, ())} for family in families}

    # Which of them are works by somebody here.
    left_out, undecided, leads, good, books = Counter(), [], [], {}, []
    refused = defaultdict(set)                  # person -> titles left out here, which no library brings back

    def refuse(family: List[str]) -> None:
        for person in authors(family):
            refused[person] |= {plain_title(text) for text, _, _ in names(family)}
    for family in families:
        refs, why = [x for x in family if x in said], None
        if "nobook" in ruled[family[0]]:
            why = "a person said so"
        elif not refs:
            books.append(family)                # the library's, see below
            continue
        elif "new" not in ruled[family[0]]:
            kinds = [r["value"]["is"] for x in refs for r in said[x] if not x.startswith(PAGE)]
            why = kinds[0] if kinds and "work" not in kinds else None
        if why:
            left_out[why] += 1
            if why != "edition":                # which may be all Wikidata has of a book
                refuse(family)
        elif "new" in ruled[family[0]] or authors(family):
            good[family[0]] = family
        elif any(r["value"]["by"] for x in refs for r in said[x]):
            title, _, r = names(refs)[0]
            report["no_author"].append(f"{title} ({refs[0]})")
            undecided.append({"ref": refs[0], "title": title, "url": r["locator"], "stranger": True})
        else:
            pages = [x for x in refs if x.startswith(PAGE)]
            undecided += [{"ref": x, "title": r["value"]["title"], "url": r["locator"], "stranger": False} for x in pages[:1] for r in said[x][:1]]
    of_ref = {x: first for first, family in good.items() for x in family}

    def is_part(first: str) -> bool:
        """Of a work we have, or of a part of one."""
        seen, todo = set(), [first]
        while todo:
            for r in (r for x in good[todo.pop()] for r in said.get(x, ())):
                whole = of_ref.get(r["value"].get("part_of"))
                if whole and whole not in seen:
                    seen.add(whole)
                    todo.append(whole)
        return bool(seen) and first not in seen         # each a part of the other: nobody knows
    parts = {first for first in good if "new" not in ruled[first] and is_part(first)}
    if parts:
        left_out["part"] = len(parts)
    for first in parts:
        refuse(good[first])
        del good[first]

    # The library's books: with the one work of that author and title, or by themselves if Wikidata
    # has nothing of that author. A modern writer it does know gets what has an English title of its own.
    by_title, writers = defaultdict(set), set()
    for first, family in good.items():
        for person in authors(family):
            writers.add(person)
            for text, _, _ in names(family):
                by_title[person, plain_title(text)].add(first)
    theirs = defaultdict(set)
    for person, text in by_title:
        theirs[person].add(text)

    def adds(family: List[str]) -> bool:
        them = [r["value"] for ref in family for r in shelf[ref]]
        return any(modern(v.get("lived")) and in_english(v["title"]) for v in them) and not any(
            plain_title(v["title"]) in refused[place_of[v["by"]]] for v in them) and not any(
            longer(plain_title(v["title"]), text) for v in them for text in theirs[place_of[v["by"]]])
    books.sort(key=lambda family: "new" not in ruled[family[0]])     # what a person added first, for the others to join
    for family in books:
        found = {first for ref in family for r in shelf[ref]
                 for first in by_title.get((place_of[r["value"]["by"]], plain_title(r["value"]["title"])), ())}
        here = any(k in line["keys"] for k in family for line in now.values())
        if "new" not in ruled[family[0]] and len(found) == 1:
            good[found.pop()] += family
        elif family[0].startswith(OPEN) and "new" not in ruled[family[0]]:      # an id handed out earlier is no reason either
            if found or not adds(family):
                left_out["only Open Library has it"] += 1
            else:
                for person, them in authors(family).items():
                    v = them[0][1]["value"]
                    leads.append({"ref": shelf_ref(v), "person": person, "title": v["title"], "url": page_of(v["ref"])})
        elif "new" not in ruled[family[0]] and found:
            report["two_titles"].append(f"{names(family)[0][0]} ({family[0]})")
        elif {"new", "is"} & ruled[family[0]] or here \
                or not writers & authors(family).keys() or adds(family):
            good[family[0]] = family
            for person in authors(family).keys() & writers:
                theirs[person] |= {plain_title(text) for text, _, _ in names(family)}
            for person in authors(family):
                for text, _, _ in names(family):
                    by_title[person, plain_title(text)].add(family[0])
        else:
            left_out["only the library has it"] += 1
    nowhere = sum(not any(r["value"]["work"] in family for family in good.values()) for r in places)
    if nowhere:
        left_out["can be read, but isn't here"] = nowhere
    report["left_out"] = [f"{why}: {n}" for why, n in left_out.items()]

    # Ids, and what is said of each.
    order = sorted(good.values(), key=lambda f: _order(min(f, key=_order)))
    ids, new_ids = saint_ids.assign(known, [[as_key(x) for x in sorted(f, key=_order)] for f in order], "w")
    plain, facts, work_of, headings, titles, called = [], [], {}, defaultdict(list), {}, {}
    for id_, family in zip(ids, order):
        family = sorted(family, key=_order)
        work_of.update(dict.fromkeys(family, id_))
        (title, _, _), *others = names(family)
        titles[id_] = title
        called[id_] = [(text, e) for text, _, r in names(family) for e in _evidence(r)[:1]]
        plain.append({"record": "work", "id": id_, "title": title})
        refs = [x for x in family if x in said] + [r["value"]["ref"] for x in family for r in shelf.get(x, ())]
        for scheme, _, value in (x.partition(":") for x in dict.fromkeys(refs)):
            plain.append({"record": "work_external_id", "work": id_, "scheme": _SCHEMES.get(scheme, scheme), "value": value})

        def add(record: str, r: dict, status: str = "imported", **fields) -> None:
            facts.extend((record, e, status, {"work": id_, **{k: v for k, v in fields.items() if v}}) for e in _evidence(r))
        for person, them in sorted(authors(family).items()):
            # To Open Library whoever wrote the foreword is an author too.
            doubt = not family[0].startswith(OPEN) and all(r["source"] == "openlibrary.org" for _, r in them)
            for role, r in them:
                add("authorship", r, "suggested" if doubt else "imported", person=person, role=role)
        for text, language, r in others:
            if text != title and r["source"] != "openlibrary.org":       # many spellings, on unknown terms
                add("work_name", r, text=text, language=language)
        for r in (r for x in family for r in said.get(x, ())):
            v = r["value"]
            for kind, field in (("work_date", "date"), ("work_language", "language")):
                if v.get(field):
                    add(kind, r, **{field: v[field]})
            for kind in v.get("kinds", ()):
                add("work_kind", r, kind=kind)
            headings[id_] += [("wikidata", s.split(":")[1], e) for s in v.get("subjects", ()) for e in _evidence(r)]
        headings[id_] += [("openlibrary" if x.startswith(OPEN) else "lcsh", h, e) for x in family for r in shelf.get(x, ()) for h in r["value"]["headings"] for e in _evidence(r)]
    for r in places:
        v, id_ = r["value"], work_of.get(r["value"]["work"])
        if id_:         # which work it is was decided by reading; only the same title is beyond doubt
            there = {plain_title(x) for x in (re.sub(r"\(.*?\)", "", v["title"]), *re.findall(r"\((.*?)\)", v["title"]))}
            status = "imported" if there & {plain_title(text) for text, _ in called[id_]} else "suggested"
            facts += [("edition", e, status, {"work": id_, **{k: v[k] for k in ("title", "read_at", "language", "rights")}}) for e in evidence(r)]
    final = saint_ids.current(known + new_ids)
    for id_ in sorted(final):
        into = saint_ids.final(final, id_)
        if into != id_ and into in titles:
            plain.append({"record": "work", "id": id_, "title": titles[into], "merged_into": into})
    return Works(plain, facts, new_ids, work_of, {k: v for k, v in headings.items() if v}, called,
                 sorted(undecided, key=lambda u: (u["title"], u["ref"])), used, report, leads)


def page_of(ref: str) -> str:
    site, _, number = ref.partition(":")
    return f"https://{site}/{'works' if ref.startswith(OPEN) else 'resources/works'}/{number}"


def _evidence(r: dict) -> List[dict]:
    """A record of the library is a page of its own; we keep one list for each author."""
    if r["kind"] == "holding":
        r = {**r, "locator": page_of(r["value"]["ref"])}
    return evidence(r)
