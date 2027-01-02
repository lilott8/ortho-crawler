"""Self-check for reading Wikidata: which statements count. Offline.
Run: ./.venv/bin/python -m tests.test_wikidata
"""

from __future__ import annotations

import asyncio
import os

from ortho import ROOT
from ortho.net import wikidata
from ortho.saints.saint_sources import fetch_wikidata_facts


def says(value, rank="normal"):
    return {"rank": rank, "mainsnak": {"datavalue": {"value": {"id": value}}}}


def test_which_statements_count():
    for ranks, best, every in (
            (("normal", "normal", "deprecated"), ["Q1", "Q2"], ["Q1", "Q2"]),
            (("normal", "preferred", "deprecated"), ["Q2"], ["Q1", "Q2"]),
            (("deprecated", "deprecated", "deprecated"), [], [])):
        item = {"claims": {"P1": [says(f"Q{n}", r) for n, r in enumerate(ranks, 1)]}}
        assert (wikidata.ids_of(item, "P1"), wikidata.all_ids_of(item, "P1")) == (best, every), ranks
    unknown = {"claims": {"P1": [{"mainsnak": {"snaktype": "somevalue"}}, says("_:random")]}}
    assert wikidata.ids_of(unknown, "P1") == wikidata.all_ids_of(unknown, "P1") == wikidata.ids_of({}, "P1") == []


def test_feast_days():
    """A withdrawn feast day is none; a preferred one leaves another tradition's alone."""
    class Http:
        async def get_json(self, url, params=None, **_):
            return {"entities": {"Q9": {"claims": {"P841": [says("Q1", "deprecated"), says("Q2", "preferred"), says("Q3")]}}}}
    assert asyncio.run(fetch_wikidata_facts("Q9", Http())).feast_qids == ["Q2", "Q3"]


def test_nobody_else_asks():
    for folder, _, names in os.walk(os.path.join(ROOT, "ortho")):
        for name in names:
            if name.endswith(".py") and name not in ("wikidata.py", "mediawiki.py"):
                with open(os.path.join(folder, name), encoding="utf-8") as fh:
                    text = fh.read()
                assert "WIKIDATA_API_URL" not in text and '"rank"' not in text, f"{name}: go through ortho.net.wikidata"


if __name__ == "__main__":
    test_which_statements_count()
    test_feast_days()
    test_nobody_else_asks()
    print("wikidata self-check OK")
