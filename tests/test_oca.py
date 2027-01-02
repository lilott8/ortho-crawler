"""Self-check for reading oca.org's calendar and what the data set makes of it. Offline.
Run: ./.venv/bin/python -m tests.test_oca
"""

from __future__ import annotations

import asyncio
import logging
import os
import tempfile

from ortho.saints import oca
from ortho.saints import saint_intake
from ortho.config import DatabaseConfig, load_config
from ortho.dataset.dataset_build import build
from ortho.net.http_client import Download, HttpError
from ortho.db.storage import create_storage

FEB = {"02-28": [("1", "Venerable Basil the Confessor")], "02-29": [("2", "Venerable John Cassian")]}
OTHER = [("9", "Saint Somebody &amp; <i>Friend</i>")]


def page(entries):
    return "".join(f'<article>\n<h2 class="name">{t} <!-- {n}--></h2>\n<p class="description">Text</p></article>'
                   for n, t in entries).encode()


class Site:
    """Every day has an entry; ``days`` says which ones have others."""
    def __init__(self, days=None):
        self.days, self.down, self.asked = days or {}, set(), []

    async def get_bytes(self, url):
        year, month, day = url.split("/")[-3:]
        self.asked.append(f"{year}-{month}-{day}")
        if self.asked[-1] in self.down or "all" in self.down:
            raise HttpError("down", 503)
        got = self.days.get(self.asked[-1], self.days.get(f"{month}-{day}", OTHER))
        return Download(page(got), None)


def test_page():
    assert oca.read_page(page([("103484", "Saint Nicholas,\n Archbishop of Myra")] + OTHER).decode()) == [
        ("103484", "Saint Nicholas, Archbishop of Myra"), ("9", "Saint Somebody & Friend")]
    assert oca.day_page(2028, "12-06") == "https://www.oca.org/saints/lives/2028/12/06"


def fetch(site, folder, pages=1000):
    return asyncio.run(oca.fetch_calendar(site, 2028, 2026, folder, pages))


def test_calendar():
    site = Site({**FEB, "2026-02-28": FEB["02-28"] + FEB["02-29"],
                 "2028-04-16": [("3", "Holy Pascha")], "2026-04-12": [("3", "Holy Pascha")],
                 "12-06": [("4", "Saint Nicholas"), ("5", "Forefeast of the Nativity")]})
    with tempfile.TemporaryDirectory() as folder:
        days, failed = fetch(site, folder)
        assert not failed and len(site.asked) == 366 + 365
        assert days["Venerable John Cassian"] == {"02-29"}, days
        assert days["Saint Nicholas"] == {"12-06"} and days["Venerable Basil the Confessor"] == {"02-28"}
        assert "Holy Pascha" not in days and "Forefeast of the Nativity" not in days
        # Everything is saved: the second time nothing is asked.
        site.asked.clear()
        assert fetch(site, folder) == (days, set()) and not site.asked
        # A day lost in either year says nothing about that day, and is asked for again.
        for lost in ("2028-12-06", "2026-12-06"):
            os.remove(os.path.join(folder, lost + ".json"))
            site.down, site.asked = {lost}, []
            got, failed = fetch(site, folder)
            assert site.asked == [lost] and failed == {"12-06"} and "Saint Nicholas" not in got
            site.down = set()
            assert fetch(site, folder)[0] == days
    with tempfile.TemporaryDirectory() as folder:
        # A little each run: every day read counts at once, and nothing is asked twice.
        site.asked.clear()
        got, unread = fetch(site, folder, pages=5)
        assert len(site.asked) == 5 and len(unread) == 364, (site.asked, len(unread))
        assert got == {"Saint Somebody & Friend": {"01-01", "01-02"}}, got
        for _ in range(146):
            got, unread = fetch(site, folder, pages=5)
        assert got == days and not unread and len(site.asked) == len(set(site.asked)) == 731
    with tempfile.TemporaryDirectory() as folder:
        # A site that is down isn't asked 731 times, and a page without entries isn't believed.
        site.down, site.asked = {"all"}, []
        assert fetch(site, folder)[0] == {} and len(site.asked) == 5
        assert fetch(Site({"2028-01-01": []}), folder)[1] == {"01-01"}


def test_run():
    async def go(tmp):
        config = load_config("scraper.conf")
        config.database = DatabaseConfig(backend="sqlite", path=os.path.join(tmp, "t.db"))
        config.oca.enabled, config.oca.folder = True, os.path.join(tmp, "days")
        config.oca.pages_per_run = 1000
        db = await create_storage(config.database)
        await db.apply_schema()
        try:
            await db.upsert_saint_by_qid("Q1", "Macarius of Alexandria")
            site = Site({"01-19": [("1", "Venerable Macarius of Alexandria"), ("2", "Venerable Macarius the Great"),
                                   ("3", "Saint Mark, Archbishop of Ephesus")]})
            await saint_intake.run_oca(config, db, site)
            before = {(c["claimed_as"], c["value"]) for c in await db.feast_day_claims()}
            assert ("Venerable Macarius the Great", "01-19") in before
            # A day that can't be read now keeps what it said.
            os.remove(os.path.join(config.oca.folder, "2028-01-19.json"))
            site.down = {"2028-01-19"}
            await saint_intake.run_oca(config, db, site)
            assert {(c["claimed_as"], c["value"]) for c in await db.feast_day_claims()} == before
            return await db.all_saint_names(include_merged=True), await db.dataset_claims(), []
        finally:
            await db.close()
    with tempfile.TemporaryDirectory() as tmp:
        rows = asyncio.run(go(tmp))
    built = build(*rows, {}, [])
    mark = next(r for r in built.records if r["record"] == "person" and "Mark" in r["name"])
    assert mark["sainthood"] == "confirmed"
    kept = next(r for r in built.records if r["record"] == "observance" and r["day"] == "01-19")
    assert kept["church"] == "oca" and kept["evidence"][0]["source"] == "oca.org"
    assert kept["evidence"][0]["locator"].startswith("https://www.oca.org/saints/lives/")
    # Surely somebody we have: no second saint for him, but the entry is there to be linked.
    assert "Venerable Macarius of Alexandria" in built.report["unlinked"], built.report


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    test_page()
    test_calendar()
    test_run()
    print("oca self-check OK")
