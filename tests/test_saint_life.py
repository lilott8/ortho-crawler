"""Self-check for reading birth and repose from Wikidata. Offline.
Run: ./.venv/bin/python -m tests.test_saint_life
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile

from ortho.config import Config, DatabaseConfig, SaintsConfig
from ortho.dataset.dataset import EDTF, contains
from tests.test_dataset_build import build
from ortho.net.http_client import HttpError
from ortho.net.wikidata import edtf
from ortho.saints.saint_life import life_events, run_life
from ortho.db.storage import create_storage


def when(time=None, precision=11, calendar="Q1985786", rank="normal", **qualifiers):
    snak = {"snaktype": "somevalue"} if time is None else {"snaktype": "value", "datavalue": {"value": {
        "time": time + "T00:00:00Z", "precision": precision,
        "calendarmodel": "http://www.wikidata.org/entity/" + calendar}}}
    return {"rank": rank, "mainsnak": snak, "qualifiers": {
        p: [{"datavalue": {"value": {"id": v} if v[0] == "Q" else {"time": v + "T00:00:00Z", "precision": 9}}}]
        for p, v in qualifiers.items()}}


def where(qid, rank="normal"):
    return {"rank": rank, "mainsnak": {"datavalue": {"value": {"id": qid}}}}


def test_dates():
    for statement, want in (
            (when("+1533-08-30"), ("1533-08-30", "julian")),
            (when("+1929-08-26", calendar="Q1985727"), ("1929-08-26", "gregorian")),
            (when("+0379-01-01", 9), ("0379", None)), (when("+1448-06-00", 10), ("1448-06", None)),
            (when("+1450-00-00", 7), ("14XX", None)), (when("+1500-00-00", 7), ("14XX", None)),
            (when("+0100-00-00", 7), ("00XX", None)), (when("+1530-00-00", 8), ("[1530..1539]", None)),
            (when("+0304-00-00", 9, P1480="Q5727902"), ("0304~", None)),
            (when("+0303-04-23", P1480="Q5727902"), ("0303~", None)),
            # 904 BC: EDTF counts a year 0, Wikidata doesn't.
            (when("-0904-00-00", 9), ("-0903", None)), (when("-0001-00-00", 9), ("0000", None)),
            (when(P1319="+0330-00-00", P1326="+0333-00-00"), ("[0330..0333]", None)),
            (when("+0350-00-00", 7, P1319="+0345-00-00", P1326="+0352-00-00"), ("[0345..0352]", None)),
            (when("-1500-00-00", 6, P1319="-1473-00-00", P1326="-1271-00-00"), ("[-1472..-1270]", None)),
            (when(P1326="+0787-00-00"), ("[..0787]", None)),
            (when(P1319="+0787-00-00"), (None, None)), (when(), (None, None)),
            (when("-0500-00-00", 7), (None, None)), (when("+1000-00-00", 6), (None, None))):
        assert edtf(statement) == want, (statement, edtf(statement))
        assert want[0] is None or EDTF.match(want[0]), want


def test_contains():
    for vague, exact, want in (
            ("03XX", "0343-12-06", True), ("0343", "0343-12-06", True), ("0343~", "0343", True),
            ("[..0787]", "0700", True), ("[0330..0333]", "0331", True), ("[1169,1174]", "1174", True),
            ("0343", "0345", False), ("0343-12-06", "0343", False), ("[-1472..-1270]", "-1300", True)):
        assert contains(vague, exact) is want, (vague, exact)


MYRA = {"wikidata": "Q1", "name": "Myra", "modern_country": "Turkey"}
ROME = {"wikidata": "Q2", "name": "Rome"}


def test_events():
    def events(**claims):
        return life_events({"claims": claims}, {"Q1": MYRA, "Q2": ROME})
    assert events(P570=[when("+0343-00-00", 9), when("+0343-12-06"), when("+0350-00-00", 7)],
                  P20=[where("Q1")]) == [
        {"kind": "repose", "date": "0343-12-06", "calendar": "julian", "place": MYRA}]
    assert events(P570=[when("+0343-00-00", 9), when("+0343-00-00", 9, P1480="Q5727902")]) == [
        {"kind": "repose", "date": "0343"}]
    # What the editors prefer counts, what they withdrew doesn't.
    assert events(P569=[when("+0270-00-00", 9), when("+0280-00-00", 9, rank="preferred"),
                        when("+0290-00-00", 9, rank="deprecated")]) == [{"kind": "birth", "date": "0280"}]
    # Nothing says which place belongs to the date.
    assert events(P569=[when("+0270-00-00", 9)], P19=[where("Q1"), where("Q2")]) == [
        {"kind": "birth", "date": "0270"}, {"kind": "birth", "place": MYRA}, {"kind": "birth", "place": ROME}]
    assert events(P19=[where("Q9")]) == [] == events()


class FakeHttp:
    def __init__(self, entities, refuse=()):
        self.entities, self.refuse = entities, set(refuse)

    async def get_json(self, url, params=None, retry_if=None):
        ids = params["ids"].split("|")
        if self.refuse & set(ids):
            raise HttpError("down", 503)
        return {"entities": {q: self.entities.get(q, {"missing": ""}) for q in ids}}


def test_run():
    label = lambda text: {"en": {"value": text}}
    entities = {
        "Q44269": {"claims": {"P570": [when("+0343-12-06"), when("+0345-12-06")], "P20": [where("Q1")]}},
        "Q1": {"labels": label("Myra"), "claims": {
            "P17": [where("Q43"), {**where("Q12544"), "qualifiers": {"P582": [{}]}}],
            "P625": [{"rank": "normal", "mainsnak": {"datavalue": {"value": {
                "latitude": 36.25912, "longitude": 29.98521}}}}]}},
        "Q43": {"labels": label("Turkey"), "claims": {}}}

    async def go(path):
        db = await create_storage(DatabaseConfig(backend="sqlite", path=path))
        await db.apply_schema()
        config = Config.__new__(Config)
        config.saints, config.corrections = SaintsConfig(enabled=True), None
        try:
            await db.upsert_saint_by_qid("Q44269", "Nicholas")

            async def said():
                return [json.loads(c["value"]) for c in await db.dataset_claims() if c["field"] == "life_event"]
            await run_life(config, db, FakeHttp(entities))
            first = await said()
            assert [e["date"] for e in first] == ["0343-12-06", "0345-12-06"], first
            assert first[0]["place"] == {"wikidata": "Q1", "name": "Myra", "modern_country": "Turkey",
                                         "latitude": 36.2591, "longitude": 29.9852}
            # An outage takes nothing away, wherever it hits.
            await run_life(config, db, FakeHttp(entities, refuse={"Q44269"}))
            assert await said() == first
            await run_life(config, db, FakeHttp(entities, refuse={"Q1"}))
            assert await said() == first
            # What Wikidata drops goes.
            entities["Q44269"]["claims"]["P570"].pop()
            await run_life(config, db, FakeHttp(entities))
            assert await said() == first[:1]

            entities["Q44269"]["claims"]["P570"].append(when("+0352-12-06"))
            await run_life(config, db, FakeHttp(entities))
            rows = await db.all_saint_names(include_merged=True), await db.dataset_claims(), []
            return rows
        finally:
            await db.close()

    with tempfile.TemporaryDirectory() as tmp:
        rows = asyncio.run(go(os.path.join(tmp, "t.db")))
    built = build(*rows, {}, [])
    events = [r for r in built.records if r["record"] == "life_event"]
    assert [(e["date"], e["status"], e["place"]) for e in events] == [
        ("0343-12-06", "disputed", "Q1"), ("0352-12-06", "disputed", "Q1")], events
    assert events[0]["evidence"][0]["source"] == "wikidata"
    assert [r["name"] for r in built.records if r["record"] == "place"] == ["Myra"]
    # A place somebody wrote down is the same place; their ruling on a date stands.
    key = "life_event:s000001:repose:0343-12-06"
    built = build(*rows, {"place:g000001": {"name": "Myra", "wikidata": "Q1"},
                          f"fact:{key}": {"status": "accepted"}}, [])
    assert [(r["id"]) for r in built.records if r["record"] == "place"] == ["g000001"]
    assert [(e["status"], e["place"]) for e in built.records if e["record"] == "life_event"] == [
        ("accepted", "g000001"), ("disputed", "g000001")]


if __name__ == "__main__":
    test_dates()
    test_contains()
    test_events()
    test_run()
    print("saint_life self-check OK")
