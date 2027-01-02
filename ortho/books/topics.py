"""Our own topics, in everyday words: which books are about them, and which a question means.

``dataset/topics.jsonl`` has one on each line. Somebody has to approve it (``topic:<id>``) before
it counts, and again when the line changes. A library's or Wikidata's heading that belongs to a topic gives
a book that topic; a title only suggests it. Pure, but for ``load``. Self-check: tests/test_topics.py
"""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from typing import Collection, Dict, Iterable, List, NamedTuple, Optional, Tuple

from ortho.dataset import dataset
from ortho.books import works as library

PATH = os.path.join(dataset.HERE, "topics.jsonl")
QUESTIONS = os.path.join(dataset.HERE, "questions.jsonl")
LINKS = ("broader", "related", "caution")
_FIELDS = {"id", "name", "meaning", "wordings", "title_words", "headings", *LINKS, "article"}
# What a library may add to a heading without making it about something else.
_MORE = {"early works to 1800", "history", "history of doctrines", "christianity", "orthodox eastern church", "biblical teaching", "sermons"}


def _read(path: str, fields: Collection[str]) -> List[Tuple[str, dict]]:
    """(where it is, what it says) for each line. ValueError if one doesn't have just these fields."""
    try:
        with open(path, encoding="utf-8") as fh:
            lines = [(f"{path}, line {n}", x) for n, x in enumerate(fh, 1) if x.strip()]
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"{path} can't be read: {exc}") from None
    out = []
    for where, x in lines:
        try:
            line = json.loads(x)
        except ValueError as exc:
            raise ValueError(f"{where}: not JSON: {exc}") from None
        if not isinstance(line, dict) or line.keys() != set(fields):
            raise ValueError(f"{where}: needs these fields: {', '.join(sorted(fields))}")
        out.append((where, line))
    return out


def load(path: str = PATH) -> List[dict]:
    """Every topic. ValueError if one can't be right: the owner edits this file by hand."""
    lines = [t for _, t in _read(path, _FIELDS)]
    ids, said = [t["id"] for t in lines], {}

    def need(ok, t: dict, what: str) -> None:
        if not ok:
            raise ValueError(f"{path}, {t['id']}: {what}")

    def once(t: dict, text: str) -> None:
        need(said.setdefault(text, t["id"]) == t["id"], t, f"{text!r} belongs to {said[text]} already")
    for n, t in enumerate(lines):
        need(re.fullmatch(r"t\d{6}", t["id"]) and (not n or ids[n - 1] < t["id"]), t, "ids must be unique and in order")
        need(re.fullmatch(r"[^.?!]+\.", t["meaning"]), t, "the meaning must be one sentence")
        for x in {library.plain(w) for w in (t["name"], *t["wordings"])}:
            once(t, x)
        for h in t["headings"]:
            need(h.startswith(("lcsh:", "wikidata:Q")), t, f"{h!r} must start with lcsh: or wikidata:")
            once(t, _plain_heading(h))
        for other in (x for kind in LINKS for x in t[kind]):
            need(other in ids, t, f"there is no topic {other}")
            need(other != t["id"], t, "a topic can't lead to itself")
    above = {t["id"]: set(t["broader"]) for t in lines}
    for t in lines:
        seen, todo = set(), list(above[t["id"]])
        while todo:
            x = todo.pop()
            if x not in seen:
                seen.add(x)
                todo += above[x]
        need(t["id"] not in seen, t, "its broader topics lead back to it: a circle")
    return lines


def approved(lines: Iterable[dict], decisions: Dict[str, dict]) -> List[dict]:
    """Those somebody approved as they stand now."""
    return [t for t in lines if decisions.get(f"topic:{t['id']}", {}) .get("status") == "approved"
            and decisions[f"topic:{t['id']}"]["says"] == dataset.digest(t)]


def records(lines: List[dict]) -> List[dict]:
    """For the data set. A link to a topic that isn't here is left out."""
    here = {t["id"] for t in lines}
    out = [{"record": "topic", "id": t["id"], "name": t["name"], "meaning": t["meaning"]} for t in lines]
    for t in lines:
        out += [{"record": "topic_name", "topic": t["id"], "text": w} for w in dict.fromkeys(t["wordings"])]
        out += [{"record": "topic_heading", "topic": t["id"], "scheme": scheme, "value": value}
                for scheme, _, value in (h.partition(":") for h in t["headings"])]
        out += [{"record": "topic_link", "topic": t["id"], "kind": kind, "other_topic": x}
                for kind in LINKS for x in t[kind] if x in here]
    return out


# --- What a book is about ------------------------------------------------------

def _plain_heading(text: str) -> str:
    return re.sub(r"\s+", " ", text.removeprefix("lcsh:")).strip(" .").casefold()


def _by_heading(topics: Iterable[dict]) -> Dict[str, str]:
    return {_plain_heading(h): t["id"] for t in topics for h in t["headings"]}


def _find_heading(heading: str, index: Dict[str, str]) -> Optional[str]:
    parts = [p.strip(" .") for p in _plain_heading(heading).split("--")]
    for n in range(len(parts), 0, -1):          # the closest first
        found = index.get("--".join(parts[:n]))
        if found:
            return found if n == len(parts) or parts[n] in _MORE else None
    return None


def of_heading(heading: str, topics: Iterable[dict]) -> Optional[str]:
    """The topic a heading of the Library of Congress, or ``wikidata:Q…``, belongs to."""
    return _find_heading(heading, _by_heading(topics))


def _by_title(topics: Iterable[dict]) -> List[Tuple[str, str]]:
    return [(f" {library.plain(w)} ", t["id"]) for t in topics for w in (t["name"], *t["title_words"])]


def _find_title(title: str, words: List[Tuple[str, str]]) -> List[str]:
    said = f" {library.plain(title)} "
    return sorted({id_ for word, id_ in words if word in said})


def of_title(titles: Iterable[str], topics: Iterable[dict]) -> List[str]:
    """Topics whose name or title words stand in one of the titles, as whole words."""
    words = _by_title(topics)
    return sorted({id_ for x in titles for id_ in _find_title(x, words)})


def about(books: library.Works, lines: List[dict], here: List[dict]) -> Tuple[List[tuple], List[str]]:
    """(facts, as ``Works.facts``; headings of no topic, most frequent first). ``lines``: every topic,
    ``here``: those that count."""
    index, ids, facts, left = _by_heading(lines), {t["id"] for t in here}, [], Counter()
    for work, said in sorted(books.headings.items()):
        # Open Library's subjects come from anybody, so they only suggest; last, as a fact keeps its first status.
        for scheme, value, e in sorted(said, key=lambda x: x[0] == "openlibrary"):
            topic = _find_heading(value if scheme in ("lcsh", "openlibrary") else f"{scheme}:{value}", index)
            if topic in ids:
                facts.append(("work_topic", e, "suggested" if scheme == "openlibrary" else "imported", {"work": work, "topic": topic}))
            elif not topic and scheme == "lcsh":
                left[value.strip(" .")] += 1
    kinds, words = {}, _by_title(here)
    for kind, _, _, fields in books.facts:
        if kind == "work_kind":
            kinds.setdefault(fields["work"], set()).add(fields["kind"])
    for work, names in sorted(books.titles.items()):
        if kinds.get(work) != {"other"}:        # the title of a novel says little
            facts += [("work_topic", e, "suggested", {"work": work, "topic": topic})
                      for title, e in names for topic in _find_title(title, words)]
    return facts, [f"{heading}: {n}" for heading, n in sorted(left.items(), key=lambda x: (-x[1], x[0]))]


# --- What a question is about ----------------------------------------------------

def find(question: str, topics: Iterable[dict]) -> List[str]:
    """Topics one of whose names or wordings stands in the question, the longest wording first."""
    said, found = f" {library.plain(question)} ", {}
    for t in topics:
        for words in {library.plain(w) for w in (t["name"], *t["wordings"])}:
            if f" {words} " in said:
                found[t["id"]] = max(found.get(t["id"], (0, 0)), (len(words.split()), len(words)))
    return sorted(found, key=lambda id_: ([-n for n in found[id_]], id_))


# --- How good are they? ------------------------------------------------------------

_LEVEL, _STATUS, _DEPTH = {"first": 0}, {"accepted": 0, "imported": 1}, {"main": 0, "part": 1}
TOPICS, BOOKS = 3, 10           # how far down somebody looks


def books(topic_ids: Iterable[str], records: Iterable[dict]) -> List[str]:
    """The works about one of these topics, the best first. What is only suggested doesn't count."""
    wanted, best, level, title = set(topic_ids), {}, {}, {}
    for r in records:
        if r["record"] == "work":
            title[r["id"]] = r["title"]
        elif r["record"] == "work_level" and r["status"] in _STATUS:
            level[r["work"]] = min(level.get(r["work"], 1), _LEVEL.get(r["level"], 1))
        elif r["record"] == "work_topic" and r["topic"] in wanted and r["status"] in _STATUS:
            rank = (_STATUS[r["status"]], _DEPTH.get(r.get("depth"), 2))
            best[r["work"]] = min(best.get(r["work"], rank), rank)
    return sorted(best, key=lambda w: (level.get(w, 1), best[w], title[w].casefold(), w))


class Score(NamedTuple):
    passed: int                 # without the questions held out, like ``of``
    of: int
    rows: List[dict]            # {question, approved, held_out, found, book, passed}


_BOOK = re.compile(r"(wikidata:Q|orthodoxwiki:|id\.loc\.gov:)\w+")


def questions(lines: List[dict], path: str = QUESTIONS) -> List[dict]:
    """``lines``: every topic. ValueError, with the line, if a question can't be right."""
    names, out = {t["name"] for t in lines}, []
    for where, q in _read(path, ("question", "topics", "books", "approved", "held_out")):
        def need(ok, what: str) -> None:
            if not ok:
                raise ValueError(f"{where}: {what}")
        need(isinstance(q["question"], str) and q["question"].strip(), "question must be a text")
        for field in ("topics", "books"):
            need(isinstance(q[field], list) and q[field] and all(isinstance(x, str) for x in q[field]), f"{field} must be a list of texts")
        for field in ("approved", "held_out"):
            need(isinstance(q[field], bool), f"{field} must be true or false")
        for name in q["topics"]:
            need(name in names, f"there is no topic {name!r}")
        for ref in q["books"]:
            need(_BOOK.fullmatch(ref), f"{ref!r} is no book: say wikidata:Q1, orthodoxwiki:1 or id.loc.gov:1")
        out.append(q)
    return out


def score(asked: Iterable[dict], topics: List[dict], records: List[dict]) -> Score:
    """``topics``: those that count. A question passes if one of its topics is among the first three
    found, and one of its books among the first ten those topics lead to."""
    names, rows = {t["id"]: t["name"] for t in topics}, []
    scheme = {"id.loc.gov": "loc.gov"}
    work = {(r["scheme"], r["value"]): r["work"] for r in records if r["record"] == "work_external_id"}
    for q in asked:
        found = find(q["question"], topics)[:TOPICS]
        there = books(found, records)[:BOOKS]
        refs = [ref.partition(":") for ref in q["books"]]
        places = [there.index(w) + 1 for w in (work.get((scheme.get(s, s), v)) for s, _, v in refs) if w in there]
        rows.append({"question": q["question"], "approved": q["approved"], "held_out": q["held_out"], "found": [names[t] for t in found],
                     "book": min(places, default=None), "passed": bool(places) and bool({names[t] for t in found} & set(q["topics"]))})
    counted = [r for r in rows if not r["held_out"]]
    return Score(sum(r["passed"] for r in counted), len(counted), rows)
