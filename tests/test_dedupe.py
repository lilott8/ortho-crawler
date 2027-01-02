"""Self-check for the saint matcher, on names from the real sources.
Offline. Run: ./.venv/bin/python -m tests.test_dedupe
"""

from __future__ import annotations

import asyncio
import logging
import os
import tempfile

from ortho.review import curation
from ortho.saints import dedupe
from ortho.config import DatabaseConfig
from ortho.saints.dedupe import apply, fetch_articles, preview
from ortho.saints.saint_names import _years, build_saints, fold, is_group, plan, told_apart
from ortho.net.http_client import HttpError
from ortho.saints.saint_identity import Identities
from ortho.saints.saint_ledger import Claim, SaintLedger
from ortho.db.storage import create_storage


def run(*rows, articles=None, different=()):
    """rows: (name, days, qid, about). Returns ({name: main}, unsure pairs)."""
    saints = [dict(id=i, canonical_name=r[0], feast_day=r[1],
                   qid=r[2] if len(r) > 2 else None, bio_text=r[3] if len(r) > 3 else None,
                   alt_names=r[4] if len(r) > 4 else [],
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
    # The Julian observance on one side: 11 February is 24 February, give or take a day.
    for day, fits in (("02-22", False), ("02-23", True), ("02-24", True), ("02-25", True),
                      ("02-26", False)):
        assert fits == together(
            ("Saint Blaise", [day], "Q1", "Blaise of Sebaste was a physician."),
            ("Hieromartyr Blaise of Sebaste", ["02-11"])), day
    assert together(("Our Holy Father Nikephoros the Lamp (1300)", ["05-04"]),
                    ("Nicephorus the Lamp", ["05-04"]))
    assert together(("Seven Sleepers of Ephesus", ["08-04"], "Q1"),
                    ("Seven Holy Sleepers of Ephesus", ["08-04"]))


def test_nektarios():
    aegina = "Our Father among the Saints Nectarius (Nektarios), bishop of Pentapolis, Wonderworker, and founder of the " \
             "Monastery of the Holy Trinity on Aegina (1920)."
    rows = [("Nectarios of Aegina", ["11-09"], "Q741240", "Nectarios of Aegina was Metropolitan of Pentapolis. He died in 1920."),
            (aegina, ["11-09"]), ("Saint Nectarius Kephalas, Metropolitan of Pentapolis", ["11-09"]),
            ("Nectarius of Constantinople", [], "Q1560559", "Archbishop of Constantinople from AD 381."),
            ("Nektarios the New Martyr of Optina", ["04-29"]), ("Venerable Nectarius of Optina", ["04-29"]),
            ("Translation of the relics of St. Nectarius the Wonderworker, Bishop of Pentopolis", ["09-03"])]
    merges, _ = run(*rows)
    assert merges.get(aegina) == "Nectarios of Aegina", merges
    assert all(main != "Nectarius of Constantinople" for main in merges.values()), merges
    assert all("Optina" not in name or "Optina" in main for name, main in merges.items()), merges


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


def test_pairs_that_cannot_be():
    """``dedupe`` warns of them; the review site, which asks on every page load, doesn't."""
    rows = [{"id": 1, "canonical_name": "A", "qid": "Q1", "merged_into": None},
            {"id": 2, "canonical_name": "B", "qid": "Q2", "merged_into": None}]
    pairs, said = decided(same=[("A", "B"), ("A", "Nobody")]), []
    who = Identities(rows, pairs)
    assert (who.split, who.join, len(who.impossible)) == ([], [], 2)
    handler = logging.Handler(logging.WARNING)
    handler.emit = said.append
    logger = logging.getLogger("ortho_scraper")
    logger.addHandler(handler)
    said.clear()
    try:
        dedupe._identities(rows, pairs)
        assert len(said) == 2
    finally:
        logger.removeHandler(handler)


def test_human_decisions():
    rows = [("Mary of Egypt", ["04-01"], "Q1"), ("Ven. Mary of Egypt", ["04-01"])]
    assert apart(*rows, different=[("Q1", "Ven. Mary of Egypt")])


def test_listed_side_by_side():
    """oca.org has several of one first name on a day: they are different people."""
    def claims(day, *names, source="oca"):
        return [{"claimed_as": n, "value": day, "source": source} for n in names]
    alexandria, great = "Venerable Macarius of Alexandria", "Venerable Macarius the Great of Egypt"
    caves = "Venerable Macarius the Deacon of the Kiev Caves"
    known = ("Macarius of Alexandria", ["01-19"], "Q1", "Macarius was a monk in Egypt, near Kiev.")
    names = [(n, ["01-19"]) for n in (alexandria, great, caves)]
    different = told_apart(claims("01-19", alexandria, great, caves))
    merges, unsure = run(known, *names, different=different)
    assert merges == {alexandria: known[0]}, merges
    assert not unsure, unsure
    # Before, all three were him.
    assert len(run(known, *names)[0]) == 3
    # Two that fit him equally well are left to a person, whichever comes first.
    recluse, wonderworker = ("Venerable Gregory the Recluse, of the Kiev Caves",
                             "Venerable Gregory, Wonderworker of the Kiev Caves")
    for pair in ((recluse, wonderworker), (wonderworker, recluse)):
        merges, unsure = run(("Gregory of the Kiev Caves", ["01-08"], "Q2"), *[(n, ["01-08"]) for n in pair],
                             different=told_apart(claims("01-08", *pair)))
        assert merges == {} and len(unsure) == 2, (merges, unsure)
    # On different days they are two only if nothing but the first name is the same.
    assert not told_apart(claims("01-18", "Saint Athanasius the Great, Archbishop of Alexandria")
                          + claims("05-02", "Saint Athanasius the Great, Patriarch of Alexandria"))
    assert not told_apart(claims("05-15", "Venerable Pachomius the Great") + claims("05-16", "Pachomius of Egypt"))
    georges = ["Saint George the Confessor, Bishop of Mytilene",
               "Saint George the Confessor and Bishop of Antioch, in Pisidia"]
    different = told_apart(claims("04-07", georges[0]) + claims("04-19", georges[1]))
    assert len(different) == 1
    assert len(run(("George the Confessor", ["04-07", "04-19"]), *zip(georges, (["04-07"], ["04-19"])),
                   different=different)[0]) <= 1
    # Other sources say nothing: orthocal lists one man twice.
    assert not told_apart(claims("01-08", recluse, wonderworker, source="orthocal_greek"))


def test_one_name_says_more():
    merges, unsure = run(("Adrian of Poshekhonye", [], "Q1"),
                         ("Monastic Martyr Adrian of Poshekhonye, Yaroslavl", ["03-05"]))
    assert not merges and len(unsure) == 1, "for a person to say"
    merges, unsure = run(("Paulinus of Nola", ["06-22"], "Q1"), ("Saint Paulinus the Merciful, Bishop of Nola", ["01-23"]))
    assert not merges and len(unsure) == 1
    # A great see has had many of one name.
    assert run(("Athanasius of Constantinople", ["10-28"], "Q1"),
               ("Saint Athanasius of Lubensk, Patriarch of Constantinople", ["05-02"])) == ({}, [])


def test_a_birth_and_a_death():
    patrick = ("Saint Patrick", ["03-17"], "Q1", "Patrick was born around 390 (likely in 387) and brought to Ireland.")
    assert together(patrick, ("St Patrick, Enlightener of Ireland (ca. 461)", ["03-17"]))
    assert apart(patrick, ("St Patrick, Enlightener of Ireland (ca. 561)", ["03-17"]))


def test_words_that_are_no_names():
    assert apart(("Monastic Martyr Luke of Saint Anne's Skete on Mount Athos", ["03-23"]),
                 ("Monastic Martyr Euthymius of Prodromou, Mount Athos", ["03-22"]))
    assert apart(("John of Gorze", ["02-27"], "Q1", "John was a monk, also called a diplomat."),
                 ("Saint John of Khakhuli the Oqropiri, also called Chrysostom", ["02-27"]))


def test_reading_names():
    assert fold("Nikephoros") == fold("Nicephorus") and fold("Dimitry") == fold("Demetrius")
    assert fold("Thessaloniki") == fold("Thessalonica")
    assert is_group("Unmercenaries Cyrus and John") and is_group("John & George, Patriarchs")
    assert is_group("Ven. Isaac, Dalmatius, Faustus")
    assert not is_group("Innocent of America and Alaska", {"john"})
    assert not is_group("John of Shanghai and San Francisco", {"san"})
    assert apart(("Paul of Thebes", ["01-15"], "Q1"), ("John Calybite", ["01-15"], "Q2"),
                 ("Ven. Paul of Thebes and John Calabytes", ["01-15"]))
    assert is_group("Apostle Aquila of the Seventy and St Priscilla")
    assert not is_group("St Macrina, sister of St Basil the Great and St Gregory of Nyssa")
    assert not is_group("John of Shanghai and San Francisco")
    for one in ("Our Father among the Saints Nectarius (Nektarios), bishop of Pentapolis",
                "Holy Myrrhbearer Mary Magdalene, Equal-to-the-Apostles",
                "Holy Protomartyr Thecla, Equal to the Apostles (1st c.)",
                "Our Holy Father Nahum of Ochrid, Wonderworker and Enlightener of the Slavs (ca. 900)",
                "Monk Martyr and Confessor Stephen the New", "Holy Martyr and Archdeacon Euplus of Catania",
                "Athanasios the Hieromartyr & Bishop of Tarsus",
                "Nectarius, bishop of Pentapolis, Wonderworker, and founder of the Monastery on Aegina",
                "Mariamne, Sister of Apostle Philip, and Equal to the Apostles"):
        assert not is_group(one), one
    for several in ("SS Constantine and Helen, Equals-to-the-Apostles",
                    "Hieromartyr Clement and Martyr Agathangel", "Holy and Righteous Abraham and Lot",
                    "Nathaniel of Nitria & Pinouphrios of Egypt, the Righteous",
                    "Theophanes the Confessor and Martyr Peter", "Felix the Hieromartyr & Eusebius the Deacon",
                    "Athanasia the Martyr & her 3 daughters", "Hieromartyr Januarius and Companions",
                    "Holy Apostles Archippus, Philemon and Onesimus"):
        assert is_group(several), several
    assert _years("Saint Meletios the Younger (1095-1124)") == (1095, 1124)
    assert _years("St X (4th c.)") == (300, 400) and _years("St X (6th c. BC)") is None
    assert _years("Saint Porphyrios (1991) (Nov. 19 OC)") == (1991, 1991)


class Wikipedia:
    """Knows no article; ``down`` fails every request."""
    down = False

    async def get_json(self, url, params, **_):
        if self.down:
            raise HttpError("down")
        return {"query": {}}


def decided(same=(), different=()):
    return {curation.pair_key(*pair): {"status": status, "pair": list(pair)}
            for status, pairs in ((curation.SAME, same), (curation.DIFFERENT, different))
            for pair in pairs}


async def with_db(test):
    with tempfile.TemporaryDirectory() as d:
        db = await create_storage(DatabaseConfig(backend="sqlite", path=os.path.join(d, "t.db")))
        try:
            await db.apply_schema()
            await test(db)
        finally:
            await db.close()


async def check_apply(db):
    await db.upsert_saint_by_qid("Q1", "Jason of Thessalonica")
    for name in ("Jason of Thessolonica", "Somebody Else"):
        await db.upsert_saint(name)
    http = Wikipedia()

    async def visible(**pairs):
        expected = await preview(db, http, decided(**pairs))
        rows = await db.all_saint_names(include_merged=True)
        assert await preview(db, http, decided(**pairs)) == expected
        assert await db.all_saint_names(include_merged=True) == rows, "looking changes nothing"
        done = await apply(db, http, decided(**pairs))
        assert done[:3] == expected[:3], "a preview says what will happen"
        again = await apply(db, http, decided(**pairs))
        assert (again.split, again.join, again.plan.merges) == ([], [], []), "running again is safe"
        return {s["canonical_name"] for s in await db.all_saint_names()}

    everyone = {"Jason of Thessalonica", "Jason of Thessolonica", "Somebody Else"}
    joined = everyone - {"Jason of Thessolonica"}
    assert await visible() == joined
    assert await visible(different=[("Q1", "Jason of Thessolonica")]) == everyone
    assert await visible(same=[("Somebody Else", "Q1"), ("No One", "Q1")]) == {
        "Jason of Thessalonica"}
    # The pair works in both directions.
    assert await visible(different=[("Jason of Thessolonica", "Q1"),
                                    ("Q1", "Somebody Else")]) == everyone
    http.down = True
    assert await visible(same=[("Jason of Thessolonica", "Q1")]) == joined, "needs no Wikipedia"
    http.down = False
    assert await visible(same=[("Somebody Else", "Q1")]) == {"Jason of Thessalonica"}
    # Wikidata turns out to know the merged one separately.
    await db.upsert_saint_by_qid("Q2", "Somebody Else")
    assert await visible() == joined
    assert await visible(same=[("Q1", "Q2")]) == joined, "two Wikidata ids are two saints"


async def check_preview_counts_a_join_once(db):
    """A pair somebody decided on that the rules would join as well."""
    for name in ("Jason of Thessalonica", "Jason of Thessolonica"):
        await db.upsert_saint(name)
    got = await preview(db, Wikipedia(), decided(
        same=[("Jason of Thessalonica", "Jason of Thessolonica")]))
    assert len(got.join) == 1 and got.plan.merges == [], got


async def check_preview_sees_the_days_of_a_split(db):
    """Split off, a name has its own feast day again, which can fit somebody else."""
    source = (await db.upsert_source("orthocal_slavic", "MIT", None, False)).source_id
    ledger = SaintLedger(db)
    main = await db.upsert_saint_by_qid("Q1", "Peter of Damascus")
    await db.upsert_saint_by_qid("Q2", "Mary of Egypt")
    name = await db.upsert_saint("Ven. Mary of Egypt")
    await ledger.contribute(name, source, 150, feast_day=Claim(["04-01"]))
    await ledger.merge("Ven. Mary of Egypt", main)
    pairs = decided(different=[("Q1", "Ven. Mary of Egypt")])
    expected = await preview(db, Wikipedia(), pairs)
    assert expected.split == ["Ven. Mary of Egypt"]
    assert (await apply(db, Wikipedia(), pairs))[:3] == expected[:3]


def test_apply_and_preview():
    for check in (check_apply, check_preview_counts_a_join_once,
                  check_preview_sees_the_days_of_a_split):
        asyncio.run(with_db(check))


def test_wikipedia_lookup():
    class Http:
        async def get_json(self, url, params, **_):
            assert "Jonah" not in params["titles"].split("|"), "one word is anybody"
            if "Fails" in params["titles"]:
                raise HttpError("down")
            if "Busy" in params["titles"]:
                return {"error": {"code": "internal_api_error_DBQueryError"}}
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
    assert asyncio.run(fetch_articles(["Busy Now"], Http(), db)) == {}
    assert not {"Fails Often", "Busy Now"} & set(db.saved), "a failure is asked again next time"
    # Http is None: everything must come from what was saved.
    assert asyncio.run(fetch_articles(["St Basil the great (379)", "St Peter"], None, db)) == found


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("dedupe self-check OK")
