"""Books and subjects from Open Library's monthly files, for ``books openlibrary``.

Its rules ask whoever wants many records to take these files, not its API. The owner downloads
them (scraper.conf says from where); this only reads them. Titles and subjects are all we take:
never ``description``, ``first_sentence`` or ``excerpts``. Self-check: tests/test_open_library.py
"""

from __future__ import annotations

import glob
import gzip
import json
import logging
import os
import re
import zlib
from collections import defaultdict
from typing import Callable, Dict, Iterable, Iterator, List, Optional

from ortho.books.works import plain_title

log = logging.getLogger("ortho_scraper.books")

SITE = "https://openlibrary.org"
YEARS_OFF = 10                  # more than this between two birth or death years: a namesake
_AUTHOR = re.compile(rb"/authors/(OL\d+A)\b")
_THEIR_IDS = re.compile(rb'"wikidata": ?"(Q\d+)"|"viaf": ?"(\d+)"')


def newest(folder: str, kind: str) -> str:
    """``kind``: authors or works. The date in the name counts."""
    found = sorted(glob.glob(os.path.join(folder, f"ol_dump_{kind}_[0-9]*.txt.gz")))
    if not found:
        raise ValueError(f"there is no ol_dump_{kind}_<date>.txt.gz in {folder}")
    return found[-1]


def lines(path: str, kind: str, wanted: Callable[[bytes], object]) -> Iterator[dict]:
    """The records (``kind``: author or work) on the lines ``wanted`` picks; the files have tens of
    millions, too many to parse. ValueError if the file ends early or is another one."""
    size, shown, first = os.path.getsize(path), 0, True
    with open(path, "rb") as raw, gzip.open(raw) as fh:
        try:
            for n, line in enumerate(fh):
                if first and not line.startswith(f"/type/{kind}\t".encode()):
                    break
                first = False
                if n % 500_000 == 0 and n:
                    done = 100 * raw.tell() / size
                    if done >= shown + 5:
                        shown = done
                        log.info("[books] [%d/%d %.1f%%] MB of %s read.", raw.tell() >> 20, size >> 20, done, os.path.basename(path))
                if wanted(line):
                    try:
                        record = json.loads(line.split(b"\t", 4)[4])
                    except (ValueError, IndexError):
                        continue
                    if isinstance(record, dict) and isinstance(record.get("key"), str):
                        yield record
        except (EOFError, OSError, zlib.error) as exc:
            raise ValueError(f"{path} ends early or is damaged, download it again: {exc}") from None
    if first:
        raise ValueError(f"{path} is not a file of {kind}s")


def _year(text: object) -> Optional[int]:
    found = re.findall(r"\b\d{3,4}\b", text) if isinstance(text, str) and not re.search(r"(?i)\bb\.? ?c", text) else ()
    return int(found[0]) if len(found) == 1 else None


def whose(authors: Iterable[dict], people: Dict[str, dict]) -> Dict[str, str]:
    """{author's id: our reference}, by an id, never by a name. ``people``: reference -> {ids, viaf,
    lived}, as Wikidata has them. Two of ours for one author, or other years: nobody."""
    by = defaultdict(set)
    for ref, p in people.items():
        for id_ in p["ids"]:
            by[id_].add(ref)
        for number in p["viaf"]:
            by[f"viaf:{number}"].add(ref)
    out = {}
    for a in authors:
        id_, theirs = a["key"].rsplit("/", 1)[-1], a.get("remote_ids") if isinstance(a.get("remote_ids"), dict) else {}      # whom Open Library says it is
        one = f"wikidata:{theirs.get('wikidata')}"
        them = by.get(id_, set()) | ({one} & people.keys()) or by.get(f"viaf:{theirs.get('viaf')}", set())
        if not them:
            continue
        ref = min(them)
        if theirs.get("wikidata") and one != ref:
            them = them | {one}
        years = zip(people[ref]["lived"], (_year(a.get("birth_date")), _year(a.get("death_date"))))
        if len(them) > 1 or any(x is not None and y is not None and abs(x - y) > YEARS_OFF for x, y in years):
            log.warning("[books] Open Library's %s (%s) isn't used: %s.", a.get("name"), id_,
                        "it may be " + " or ".join(sorted(them)) if len(them) > 1 else f"{ref} lived in other years")
            continue
        out[id_] = ref
    return out


def books(works: Iterable[dict], authors: Dict[str, str], people: Dict[str, dict]) -> Dict[str, List[tuple]]:
    """One page for each author. Of records with one title the oldest stands for all, with everybody's subjects."""
    shelf = defaultdict(lambda: defaultdict(list))
    for w in works:
        title = w.get("title")
        if not isinstance(title, str) or not plain_title(title):
            continue
        said = [a.get("author") for a in w.get("authors") or () if isinstance(a, dict)]
        for id_ in {str(a.get("key") if isinstance(a, dict) else a).rsplit("/", 1)[-1] for a in said} & authors.keys():
            shelf[id_][plain_title(title)].append(w)

    def number(w: dict) -> int:
        return int(re.sub(r"\D", "", w["key"]) or 0)
    out = {f"{SITE}/authors/{id_}": [] for id_ in authors}
    for id_, titles in shelf.items():
        for them in sorted((sorted(x, key=number) for x in titles.values()), key=lambda x: number(x[0])):
            out[f"{SITE}/authors/{id_}"].append(("holding", {
                "ref": f"openlibrary.org:{them[0]['key'].rsplit('/', 1)[-1]}", "by": authors[id_], "author": id_, "title": them[0]["title"].strip(),
                "headings": sorted({s.strip(" .") for w in them for s in w.get("subjects") or () if isinstance(s, str) and s.strip(" .")}),
                "lived": people[authors[id_]]["lived"]}))
    return out


def read(folder: str, people: Dict[str, dict]) -> Dict[str, List[tuple]]:
    """Both files, before anything is stored. ValueError if one is missing, cut off or the wrong one."""
    paths = [newest(folder, kind) for kind in ("authors", "works")]
    ids = {x.encode() for p in people.values() for x in p["ids"]}
    numbers = {x.encode() for p in people.values() for x in p["viaf"]} | {ref.split(":")[1].encode() for ref in people}

    def may_be_ours(line: bytes) -> bool:
        return b"".join(line.split(b"\t", 2)[1:2])[9:] in ids or any((q or v) in numbers for q, v in _THEIR_IDS.findall(line))
    authors = whose(lines(paths[0], "author", may_be_ours), people)
    wanted = {x.encode() for x in authors}
    return books(lines(paths[1], "work", lambda line: not wanted.isdisjoint(_AUTHOR.findall(line))), authors, people)
