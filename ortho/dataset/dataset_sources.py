"""Where the data set's facts come from, and on what terms we may pass them on.

``dataset/sources.json`` has what we know of each source; a ``source:<id>`` decision
overrides it. A source whose license isn't known is flagged, not hidden: its facts are used
like any other, and the owner chooses whether a release shows them.
"""

from __future__ import annotations

import json
import os
from typing import Dict, Iterable, List

from ortho.dataset import dataset

UNKNOWN = "unknown"
with open(os.path.join(dataset.HERE, "sources.json"), encoding="utf-8") as _fh:
    REGISTRY: Dict[str, dict] = json.load(_fh)


def of_claim(source: str) -> str:
    """The source behind a name in the claims ledger, which files Wikidata's facts under
    Wikipedia and has one name per calendar tradition."""
    if source.startswith("orthocal_"):
        return "orthocal.info"
    return {"oca": "oca.org", "wikipedia": "wikidata", "curated": "decisions"}.get(source, source)


def records(decisions: Dict[str, dict], cited: Iterable[str]) -> List[dict]:
    """Every source we know or cite, as decided. Who gave permission stays in the decision."""
    out = []
    for id_ in sorted({*REGISTRY, *cited}):
        d = decisions.get(f"source:{id_}", {})
        out.append({"record": "source", "id": id_, "name": id_, "url": None, "license": UNKNOWN,
                    "credit": id_, "terms": None, "checked": None, "may_release": UNKNOWN, "show": None,
                    **REGISTRY.get(id_, {}),
                    **{f: d[f] for f in ("license", "credit", "terms", "may_release", "show") if d.get(f) is not None},
                    **({"checked": d["on"]} if d else {})})
    return out


def filled(evidence: dict, source: dict, fact: dict) -> dict:
    """The evidence with its license and credit; a text has its own, others the source's."""
    return {**evidence,
            "license": evidence.get("license") or fact.get("license") or source["license"],
            "attribution": evidence.get("attribution") or fact.get("attribution") or source["credit"]}


def standing(evidence: dict, source: dict) -> str:
    """Whether a release may have it: yes, no, or for an unknown license what the owner
    chose: shown, held, or undecided."""
    if source["may_release"] == "no":
        return "no"
    if source["may_release"] == "yes" and evidence.get("license", UNKNOWN) != UNKNOWN:
        return "yes"
    show = source.get("show")
    return "undecided" if show is None else "shown" if show else "held"
