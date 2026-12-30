"""The approve/reject decisions for the app's catalog, kept in ``curation.json``.

The ones ``saints`` makes by itself (``saint_rule``) carry ``"auto": true``.

The file is committed and lives outside the database on purpose: the database can
be rebuilt from its sources, the decisions can't. Items are keyed by something
that survives a rebuild (Wikidata id, source address), never by row id.
"""

from __future__ import annotations

import hashlib
import json
import os
from typing import Dict, List, Tuple

APPROVED = "approved"
REJECTED = "rejected"
# Decisions on two names (``pair_key``), obeyed by ``dedupe``.
SAME = "same"
DIFFERENT = "different"


def saint_key(qid: str) -> str:
    return f"saint:{qid}"


def icon_key(uri: str) -> str:
    return "icon:" + hashlib.sha1(uri.encode("utf-8")).hexdigest()[:12]


def pair_key(a: str, b: str) -> str:
    """For two saints, each given by QID, or by name if it has none."""
    return "pair:" + hashlib.sha1("\n".join(sorted((a, b))).encode("utf-8")).hexdigest()[:12]


def pairs(decisions: Dict[str, dict], status: str) -> List[Tuple[str, str]]:
    return [tuple(d["pair"]) for k, d in decisions.items()
            if k.startswith("pair:") and d["status"] == status]


def load(path: str) -> Dict[str, dict]:
    """All decisions by key. A missing file is a first run; a damaged one raises,
    so a later save can never replace real decisions with an empty set."""
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        decisions = json.load(fh)
    if not isinstance(decisions, dict):
        raise ValueError(f"{path} is not a JSON object")
    return decisions


def add_auto(path: str, new: Dict[str, dict]) -> int:
    """Save automatic decisions for keys that have none yet; return how many. An
    existing entry is never changed: hand decisions win, and an automatic one can't
    flip by itself while its id is in use in people's apps."""
    current = load(path)
    added = {k: {**v, "auto": True} for k, v in new.items() if k not in current}
    if added:
        save(path, {**current, **added})
    return len(added)


def save(path: str, decisions: Dict[str, dict]) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(decisions, fh, indent=1, ensure_ascii=False, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, path)
