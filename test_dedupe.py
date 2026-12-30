"""Self-check for the saint matcher, on names from the real sources.
Offline. Run: ./.venv/bin/python test_dedupe.py
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from types import SimpleNamespace

import curation
import dedupe
import main
from config import Corrections, DatabaseConfig, SaintsConfig, load_config
from dedupe import _is_group, _years, build_saints, fetch_articles, fold, plan
from http_client import HttpConfig, HttpError
from storage import create_storage


def run(*rows, articles=None, different=()):
    """rows: (name, days, qid, about). Returns ({name: main}, unsure pairs)."""
    saints = [dict(id=i, canonical_name=r[0], feast_day=json.dumps(r[1]) if r[1] else None,
                   qid=r[2] if len(r) > 2 else None, bio_text=r[3] if len(r) > 3 else None,
                   alt_names=json.dumps(r[4]) if len(r) > 4 else None,
                   description=None, merged_into=None) for i, r in enumerate(rows, 1)]
    got = plan(build_saints(saints, articles or {}, different))
    return dict(got.merges), got.unsure


def together(*rows, **kw):
    merges, _ = run(*rows, **kw)
    return len(merges) == len(rows) - 1 and len(set(merges.values())) == 1


def apart(*rows, **kw):
    return run(*rows, **kw)[0] == {}


def test_the_jasons():
    names = ["Saint Jason", "Jason of the Seventy", "Jason the Apostle", "Jason of Thessolonica"]
    merges, _ = run(("Jason of Thessalonica", ["05-11"], "Q978409",
                      "Anatolian saint of the New Testament"), *[(n, []) for n in names])
    assert merges == dict.fromkeys(names, "Jason of Thessalonica"), merges
    assert together(*[(n, []) for n in names]), "also before Wikidata knows him"
    # A second Jason makes the bare names anybody's.
    merges, _ = run(("Jason of Thessalonica", [], "Q1"), ("Jason of Corinth", [], "Q2"),
                    *[(n, []) for n in names])
    assert merges == {"Jason of Thessolonica": "Jason of Thessalonica"}, merges
    assert apart(("Jason of Thessalonica", ["04-28"], "Q1"),
                 ("Apostles Jason and Sosipater of the Seventy", ["04-28"]))


def test_same_day():
    assert together(("Mary of Egypt", ["04-01"], "Q1"), ("Ven. Mary of Egypt", ["04-01"]))
    assert together(("Amos (prophet)", ["06-15"], "Q1"), ("Prophet Amos", ["06-15"]))
    assert together(("Polycarp", ["02-23"], "Q1", "Polycarp was bishop of Smyrna."),
                    ("Hieromartyr Polycarp, Bishop of Smyrna", ["02-23"]))
    # Old-calendar date on one side: 11 February is 24 February.
    assert together(("Saint Blaise", ["02-24"], "Q1", "Blaise of Sebaste was a physician."),
                    ("Hieromartyr Blaise of Sebaste", ["02-11"]))
    assert together(("Our Holy Father Nikephoros the Lamp (1300)", ["05-04"]),
                    ("Nicephorus the Lamp", ["05-04"]))
    assert together(("Seven Sleepers of Ephesus", ["08-04"], "Q1"),
                    ("Seven Holy Sleepers of Ephesus", ["08-04"]))


def test_different_days():
    assert together(("St John Mavropos, Metropolitan of Euchaita (1100)", ["09-04"]),
                    ("St John Mavropos, Metropolitan of Euchaïta(1100)", ["06-14"]))
    assert together(("Raphael of Brooklyn", ["02-27"], "Q1", "Raphael (1860 - 1915)"),
                    ("St Raphael, Bishop of Brooklyn (1915)", ["11-02"]))
    merges, unsure = run(("Cyril of Jerusalem", ["03-18"], "Q1"),
                         ("Cyril, Archbishop of Jerusalem", ["05-07"]))
    assert not merges and unsure == [("Cyril, Archbishop of Jerusalem", "Cyril of Jerusalem")]
    assert apart(("False Dmitry I", [], "Q1", "Pretender of Russia, claimed to be Dmitry, who died in 1591."),
                 ("Holy Martyr Dimitri, Tsarevich of Russia (1591)", ["06-03"]))
    assert together(("Innocent of Irkutsk", [], "Q1", "A saint (1680 - 1731)."),
                    ("Our Holy Father Innocent, Bishop of Irkutsk (1731)", ["11-26"]))
    # Thirteen days apart, but both from the same calendar.
    assert apart(("Emperor John the Merciful", ["11-04"]), ("John of Monembasia", ["10-22"]))


def test_same_day_different_people():
    assert apart(("Hieromartyr Peter of Damascus, bishop of Damascus (ca. 776)", ["02-09"]),
                 ("Peter of Damascus, Hesychast (12th c.)", ["02-09"]))
    assert apart(("Great Martyr Mercurius (ca. 259)", ["11-24"]),
                 ("Holy Martyr Mercurius of Smolensk (1238)", ["11-24"]))
    assert apart(("Saint Nicholas", ["12-06"], "Q1", "Nicholas of Myra (270 - 343)"),
                 ("New Martyr Nicolas Karamos of Smyrna (1657)", ["12-06"]))
    assert apart(("Saint George", ["04-23"], "Q1"),
                 ("George of Neapolis the New Martyr", ["04-23"]))
    assert apart(("Pelagia of Tarsus", ["10-08"], "Q1"), ("Pelagia the Virgin", ["10-08"], "Q2"))
    # The right one is there, so the lookalike must not win.
    merges, _ = run(("Maximus the Confessor", ["01-21"], "Q1", "He wrote in Greek."),
                    ("Maximus the Greek", ["01-21"], "Q2"),
                    ("Our Holy Father Maximos the Greek (1556)", ["01-21"]))
    assert merges == {"Our Holy Father Maximos the Greek (1556)": "Maximus the Greek"}, merges


def test_a_shared_first_name_is_not_enough():
    for main, about, name, days in (
            ("Sack of Amorium", "A siege in 838.", "Holy Apostle Zaccheus", ["04-20"]),
            ("Serbia", "A country.", "Archbishop of Serbia", []),
            ("Thaddeus of Vitovnica", "Serbian elder, a saint.", "Apostle Thaddeus of the Seventy", []),
            ("Solomonia Saburova", "Grand princess and saint.", "St. Solomonia", []),
            ("John V of Constantinople", "Patriarch.", "John, Archbishop of Constantinople", ["07-18"])):
        assert apart((main, [], "Q1", about), (name, days)), name
    assert apart(("Theodore the Hieromartyr of Alexandria", ["09-12"]),
                 ("Ven. Theodora of Alexandria", ["09-11"]))
    assert together(("Kevin of Glendalough", ["06-03"], "Q1", "Irish saint."), ("St. Kevin", []))


def test_wikipedia_redirects():
    def wiki(name, days, title, title_days, about=""):
        return run((title, title_days, "Q1", about), (name, days),
                   articles={name: (name.split(",")[0], title)})
    assert wiki("Dismas", [], "Penitent thief", ["10-12"])[0]
    assert together(("Apostles of the Seventy Aristarchus, Pudens and Trophimus", ["04-15"]),
                    ("Apostles Aristarchus, Pudens and Trophimus of the Seventy", ["04-14"]))
    assert wiki("St Martin the Confessor, Pope of Rome", ["04-14"], "Pope Martin I", ["11-12"],
                "bishop of Rome")[0]
    for name, days, title, title_days in (
            ("Paul the Confessor", ["03-08"], "Paul I of Constantinople", ["11-06"]),
            ("St John Maximovitch, Metropolitan of Tobolsk", ["06-10"],
             "John of Shanghai and San Francisco", ["07-02"]),
            ("Abraham of Mirozha", [], "Mirozhsky Monastery", []),
            ("Aglaida of Rome", [], "Boniface of Tarsus", ["12-19"])):
        merges, unsure = wiki(name, days, title, title_days,
                              "John Maximovitch, a saint. Boniface served the martyr Aglaida.")
        assert merges == {} and unsure == [(name, title)], (merges, unsure)


def test_human_decisions():
    rows = [("Mary of Egypt", ["04-01"], "Q1"), ("Ven. Mary of Egypt", ["04-01"])]
    assert apart(*rows, different=[("Q1", "Ven. Mary of Egypt")])


def test_reading_names():
    assert fold("Nikephoros") == fold("Nicephorus") and fold("Dimitry") == fold("Demetrius")
    assert fold("Thessaloniki") == fold("Thessalonica")
    assert _is_group("Unmercenaries Cyrus and John") and _is_group("John & George, Patriarchs")
    assert _is_group("Ven. Isaac, Dalmatius, Faustus")
    assert not _is_group("Innocent of America and Alaska", {"john"})
    assert not _is_group("John of Shanghai and San Francisco", {"san"})
    assert apart(("Paul of Thebes", ["01-15"], "Q1"), ("John Calybite", ["01-15"], "Q2"),
                 ("Ven. Paul of Thebes and John Calabytes", ["01-15"]))
    assert _is_group("Apostle Aquila of the Seventy and St Priscilla")
    assert not _is_group("St Macrina, sister of St Basil the Great and St Gregory of Nyssa")
    assert not _is_group("John of Shanghai and San Francisco")
    assert _years("Saint Meletios the Younger (1095-1124)") == (1095, 1124)
    assert _years("St X (4th c.)") == (300, 400) and _years("St X (6th c. BC)") is None
    assert _years("Saint Porphyrios (1991) (Nov. 19 OC)") == (1991, 1991)


def test_command_joins_splits_and_obeys_corrections():
    async def go():
        db = await create_storage(DatabaseConfig(
            backend="sqlite", path=os.path.join(tempfile.mkdtemp(), "t.db")))
        try:
            await db.apply_schema()
            await db.upsert_saint_by_qid("Q1", "Jason of Thessalonica")
            for name in ("Jason of Thessolonica", "Somebody Else"):
                await db.upsert_saint(name)

            async def visible(dry_run=False, curation_path=None, **corrections):
                cfg = SimpleNamespace(
                    scraper=SimpleNamespace(user_agent="t", http=HttpConfig()),
                    saints=SaintsConfig(curation_path=curation_path), corrections=Corrections(**corrections))
                await main.run_dedupe(cfg, db, dry_run=dry_run)
                return {s["canonical_name"] for s in await db.all_saint_names()}

            everyone = {"Jason of Thessalonica", "Jason of Thessolonica", "Somebody Else"}
            joined = everyone - {"Jason of Thessolonica"}
            assert await visible(dry_run=True) == everyone, "a dry run changes nothing"
            assert await visible() == joined
            assert await visible() == joined, "running again is safe"
            assert await visible(different_saints=[("Q1", "Jason of Thessolonica")]) == everyone
            assert await visible(same_saint=[("Somebody Else", "Q1"), ("No One", "Q1")]) == {
                "Jason of Thessalonica"}
            # Decided on the curate page: the same pair key in both directions.
            path = os.path.join(tempfile.mkdtemp(), "c.json")
            for status, want in ((curation.DIFFERENT, everyone), (curation.SAME, joined)):
                curation.append(path, {curation.pair_key("Q1", "Jason of Thessolonica"): {
                    "status": status, "pair": ["Jason of Thessolonica", "Q1"]}})
                assert await visible(curation_path=path,
                                     different_saints=[("Q1", "Somebody Else")]) == want
            assert await visible(same_saint=[("Somebody Else", "Q1")]) == {
                "Jason of Thessalonica"}
            # Wikidata turns out to know the merged one separately.
            await db.upsert_saint_by_qid("Q2", "Somebody Else")
            assert await visible() == joined
        finally:
            await db.close()

    async def no_wikipedia(names, http, db):
        return {}
    real, dedupe.fetch_articles = dedupe.fetch_articles, no_wikipedia
    try:
        asyncio.run(go())
    finally:
        dedupe.fetch_articles = real


def test_wikipedia_lookup():
    class Http:
        async def get_json(self, url, params):
            assert "Jonah" not in params["titles"].split("|"), "one word is anybody"
            if "Fails" in params["titles"]:
                raise HttpError("down")
            return {"query": {
                "normalized": [{"from": "Basil the great", "to": "Basil the Great"}],
                "redirects": [{"from": "Basil the Great", "to": "Basil of Caesarea"}],
                "pages": [{"title": "Basil of Caesarea"}, {"title": "Nobody", "missing": True},
                          {"title": "St Peter", "pageprops": {"disambiguation": ""}}]}}
    class Db:
        saved = {}

        async def wikipedia_titles(self, since):
            return dict(self.saved)

        async def save_wikipedia_titles(self, titles):
            self.saved.update(titles)
    db = Db()
    found = asyncio.run(fetch_articles(
        ["St Basil the great (379)", "St Peter", "St Jonah, Metr. of Moscow"], Http(), db))
    assert found == {"St Basil the great (379)": ("Basil the great", "Basil of Caesarea")}, found
    assert db.saved["St Peter"] is None and "Basil the great" in db.saved
    assert asyncio.run(fetch_articles(["Fails Often"], Http(), db)) == {}
    assert "Fails Often" not in db.saved, "a failure is asked again next time"
    # Http is None: everything must come from what was saved.
    assert asyncio.run(fetch_articles(["St Basil the great (379)", "St Peter"], None, db)) == found


def test_corrections_load():
    path = os.path.join(tempfile.mkdtemp(), "t.conf")

    def load(pairs):
        with open("scraper.conf") as src, open(path, "w") as fh:
            text = src.read()
            assert "different_saints = []" in text
            fh.write(text.replace("different_saints = []", f"different_saints = {pairs}"))
        return load_config(path).corrections
    assert load('[["A, of B", "Q1"]]').different_saints == [("A, of B", "Q1")]
    try:
        load('[["A"]]')
    except ValueError:
        pass
    else:
        raise AssertionError("half a pair must be refused")


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("dedupe self-check OK")
