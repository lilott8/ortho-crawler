"""Self-check for reading what the data set is built from. Offline.
Run: ./.venv/bin/python -m tests.test_dataset_inputs
"""

from __future__ import annotations

import asyncio
import os
import tempfile
from types import SimpleNamespace

from ortho.dataset import saint_ids
from ortho.dataset.dataset_inputs import PEOPLE_ONLY, gather
from ortho.review import curation


class Db:
    """Each query answers with its own name."""
    def __init__(self):
        self.asked = []

    def __getattr__(self, query):
        async def ask(**_):
            self.asked.append(query)
            return [{"kind": "person", "source": "wikidata", "query": query}]
        return ask


def test_gather():
    with tempfile.TemporaryDirectory() as d:
        decisions, ids = os.path.join(d, "decisions.jsonl"), os.path.join(d, "ids.jsonl")
        curation.append(decisions, {"saint:Q1": {"status": "approved", "name": "A"}})
        saint_ids.append(ids, [{"id": "s000001", "keys": ["Q1"]}])
        saint_ids.append(saint_ids.works_path(ids), [{"id": "w000001", "keys": ["wikidata:Q7"]}])
        config = SimpleNamespace(saints=SimpleNamespace(curation_path=decisions), people=SimpleNamespace(ids_path=ids, sources=["wikidata"]),
                                 books=SimpleNamespace(sources=[]))

        def read(**kw):
            db = Db()
            return asyncio.run(gather(config, db, **kw)), db.asked
        every, asked = read()
        assert all(every) and all(every.rows), "nothing forgotten"
        assert "saint:Q1" in every.decisions and every.known_ids[0]["id"] == "s000001" and every.known_works[0]["id"] == "w000001"
        assert [rows[0]["query"] for rows in every.rows[:4]] == ["all_saint_names", "dataset_claims", "export_saints", "audit_icons"]
        less, asked_less = read(leave_out=(*PEOPLE_ONLY, "records"))
        assert not (less.rows.icons or less.rows.records or less.known_works or less.topics)
        assert less.rows[:3] == every.rows[:3] and less.known_ids == every.known_ids and less.decisions == every.decisions
        assert set(asked) - set(asked_less) == {"audit_icons", "source_records"}, "what is left out isn't asked for"
        config.saints.curation_path = None
        assert read()[0].decisions == {}


if __name__ == "__main__":
    test_gather()
    print("data set inputs self-check OK")
