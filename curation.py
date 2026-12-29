"""Your approve/reject decisions for the app's catalog, kept in ``curation.json``.

The file is committed and lives outside the database on purpose: the database can
be rebuilt from its sources, the decisions can't. Items are keyed by something
that survives a rebuild (Wikidata id, source address), never by row id.
"""

from __future__ import annotations

import hashlib
import json
import os
from typing import Dict

APPROVED = "approved"
REJECTED = "rejected"


def saint_key(qid: str) -> str:
    return f"saint:{qid}"


def icon_key(uri: str) -> str:
    return "icon:" + hashlib.sha1(uri.encode("utf-8")).hexdigest()[:12]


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


def save(path: str, decisions: Dict[str, dict]) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(decisions, fh, indent=1, ensure_ascii=False, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, path)
