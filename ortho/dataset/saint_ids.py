"""The permanent ids of the data set's people, kept in ``dataset/saint_ids.jsonl``, and of its
works (``w000001``), in ``dataset/work_ids.jsonl``.

Row ids change when the database is rebuilt, names get corrected, and many saints have
no Wikidata id, so ours are handed out once, written down and committed. A line is
``{"id": "s000001", "keys": ["Q44269", "Saint Nicholas"]}``: whoever has one of the keys
is that saint. Somebody who came in as no saint has ``p000001``, and keeps it whatever they
become: the letter says how they arrived. The last line for an id wins. An id is never used
for somebody else.
"""

from __future__ import annotations

import json
import os
import re
from collections import defaultdict
from typing import Dict, List, Tuple, Union

from ortho.review.curation import append_lines

_QID = re.compile(r"Q\d+")


def load(path: str, letters: str = "sp") -> List[dict]:
    """Every line. A damaged one raises: skipping it would give its id away again."""
    if not os.path.exists(path):
        return []
    lines = []
    with open(path, "rb") as fh:            # bytes: a cut letter is then named by its line
        for n, text in enumerate(fh, 1):
            try:
                line = json.loads(text.decode("utf-8"))
                if not (re.fullmatch(rf"[{letters}]\d{{6}}", line["id"]) and line["keys"]):
                    raise ValueError(f"needs an id like {letters[0]}000001 and its keys")
            except (ValueError, KeyError, TypeError) as exc:
                raise ValueError(f"{path}, line {n}: {exc}") from exc
            lines.append(line)
    return lines


def works_path(ids_path: str) -> str:
    """The works' ids are kept beside the people's."""
    return os.path.join(os.path.dirname(os.path.abspath(ids_path)), "work_ids.jsonl")


def append(path: str, lines: List[dict]) -> None:
    append_lines(path, lines)


def current(known: List[dict]) -> Dict[str, dict]:
    return {line["id"]: line for line in known}


def final(known: Union[List[dict], Dict[str, dict]], id_: str) -> str:
    """The id that stands for this one now, after any joins. To ask often, pass ``current(known)``."""
    now, seen = known if isinstance(known, dict) else current(known), set()
    while id_ not in seen and "merged_into" in now.get(id_, ()):
        seen.add(id_)
        id_ = now[id_]["merged_into"]
    return id_


def assign(known: List[dict], families: List[List[str]], letter: str = "s") -> Tuple[List[str], List[dict]]:
    """(the id of each family, the lines to add). A family is all the keys of one saint.

    New ids start with ``letter``. A saint keeps the lowest id among its keys, an ``s`` before any ``p``; the others are marked as merged into it
    but keep their keys, so a split gives each its own id back. When the keys of one id
    are spread over several saints, the one with the id's first key keeps it.
    """
    now = current(known)
    family_of = {key: n for n, family in enumerate(families) for key in family}
    if len(family_of) != sum(map(len, families)):
        raise ValueError("two saints share a name or a Wikidata id")
    claims = defaultdict(list)                  # family -> the ids it keeps
    for id_, line in sorted(now.items(), key=lambda x: (x[0][0] != "s", x[0])):
        holder = next((family_of[k] for k in line["keys"] if k in family_of), None)
        if holder is not None:
            claims[holder].append(id_)

    highest = max((int(id_[1:]) for id_ in now if id_[0] == letter), default=0)
    ids, lines = [], []
    owner = {}                                  # key -> the id that has it from now on
    for n, family in enumerate(families):
        if not claims[n]:
            highest += 1
            claims[n] = [f"{letter}{highest:06d}"]
        ids.append(claims[n][0])
        owned = {k: id_ for id_ in claims[n] for k in now.get(id_, {"keys": ()})["keys"]}
        owner.update((key, owned.get(key, ids[-1])) for key in family)

    added = defaultdict(list)
    for key, id_ in owner.items():
        added[id_].append(key)
    for n, id_ in enumerate(ids):
        for each in claims[n]:
            old = now.get(each, {"keys": []})
            keys = [k for k in old["keys"] if owner.get(k, each) == each]
            keys += [k for k in added[each] if k not in keys]
            keys.sort(key=lambda k: not _QID.fullmatch(k))      # the surest first
            line = {"id": each, "keys": keys}
            if each != id_:
                line["merged_into"] = id_
            if line != old:
                lines.append(line)
    return ids, lines
