"""What the data set is built from, read in one place: rows from the database, and the decisions,
ids and topics in files. Whoever builds with less says so in ``leave_out``.

Self-check: tests/test_dataset_inputs.py
"""

from __future__ import annotations

from typing import Collection, Dict, List, NamedTuple, Optional

from ortho.books import topics, works
from ortho.dataset import saint_ids
from ortho.review import curation

# For who is in the data set, and under which ids. Their books and icons change nothing about that.
PEOPLE_ONLY = ("icons", "known_works", "topics")
_NAMES = {"patristic": "patristic.io", "orthodoxwiki": "orthodoxwiki", "wikidata": "wikidata", "loc": "loc.gov", "openlibrary": "openlibrary.org"}


class Rows(NamedTuple):
    saints: List[dict]              # merged names too
    claims: List[dict]
    bios: List[dict]
    icons: Collection[dict] = ()
    records: Collection[dict] = ()  # ``source_records``


class Inputs(NamedTuple):
    rows: Rows
    decisions: Dict[str, dict]
    known_ids: List[dict]
    known_works: List[dict] = ()
    topics: List[dict] = ()


async def source_records(config, db) -> List[dict]:
    """Without the people and ties of a source taken out of ``people.sources``, and the books of one
    taken out of ``books.sources``. They stay stored, and count again once it is back. Our own list
    of where to read them comes along."""
    people_from, books_from = ({_NAMES[s] for s in c.sources} for c in (config.people, config.books))
    return works.readings() + [
        r for r in await db.source_records()
        if r["kind"] == "page" or r["source"] in (books_from if r["kind"] in ("work", "holding") else people_from)]


async def read_rows(config, db, leave_out: Collection[str] = ()) -> Rows:
    return Rows(await db.all_saint_names(include_merged=True), await db.dataset_claims(), await db.export_saints(),
                () if "icons" in leave_out else await db.audit_icons(),
                () if "records" in leave_out else await source_records(config, db))


def with_files(rows: Rows, decisions_path: Optional[str], ids_path: str, topics_path: str = topics.PATH,
               leave_out: Collection[str] = ()) -> Inputs:
    return Inputs(rows, curation.load(decisions_path) if decisions_path else {}, saint_ids.load(ids_path),
                  () if "known_works" in leave_out else saint_ids.load(saint_ids.works_path(ids_path), "w"),
                  () if "topics" in leave_out else topics.load(topics_path))


async def gather(config, db, leave_out: Collection[str] = ()) -> Inputs:
    """All of it. ``leave_out``: of icons, records, known_works and topics, what isn't needed."""
    return with_files(await read_rows(config, db, leave_out), config.saints.curation_path, config.people.ids_path, leave_out=leave_out)
