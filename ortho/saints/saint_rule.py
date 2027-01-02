"""Decides whether a candidate is a saint, from Wikidata facts and its bio.

A candidate is any link on a Wikipedia list page, so most non-saints are places,
offices and feast days. Two questions sort them: is it a person, and is there any
evidence of sainthood? Clear answers are decided; the rest is left to a human.

ponytail: this finds saints, not specifically Orthodox ones (it approves Dioscorus
of Alexandria). Overturn those in `curate`; add a rule if they become common.
"""

from __future__ import annotations

import re
from typing import List, Optional

from ortho.review.curation import APPROVED, REJECTED

# Wikidata "instance of" (P31) values that mean somebody rather than something.
_BEINGS = frozenset({
    "Q5",          # human
    "Q20643955",   # human biblical figure
    "Q21070568",   # human whose existence is disputed
    "Q16334295",   # group of humans
    "Q22813674",   # group of biblical humans
    "Q109288828",  # group of men
    "Q3046146",    # married couple
    "Q16979650",   # group of siblings
    "Q10648343",   # duo
    "Q178342",     # archangel
})
_SAINTLY = re.compile(r"\b(saints?(?! petersburg)|(hiero|proto|neo)?martyrs?|venerated|canoni[sz]ed|glorified)\b",
                      re.IGNORECASE)


def classify(types: Optional[List[str]], marked: bool, text: str) -> Optional[str]:
    """APPROVED, REJECTED, or None to leave it to a human.

    ``types`` are the P31 values, None when the lookup failed. ``marked`` is whether
    Wikidata records a feast day or canonization status.
    """
    if types is None:
        return None
    evidence = marked or bool(_SAINTLY.search(text))
    if _BEINGS.intersection(types):
        return APPROVED if evidence else None
    if types and not marked:        # a monastery's text says "saint" too
        return REJECTED
    return None if evidence else REJECTED
