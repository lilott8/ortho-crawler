"""Self-check: a batch that can't be fetched costs only its own pages. No internet.
Run: ./.venv/bin/python -m tests.test_scraper
"""

from __future__ import annotations

import asyncio

from ortho.config import load_config
from ortho.net.http_client import HttpError, HttpStats
from ortho.net.mediawiki import BATCH_SIZE, CategoryMember, PageContent
from ortho.wiki.scraper import Scraper


class Client:
    stats = HttpStats()

    async def iter_category_members(self, category):
        for i in range(1, BATCH_SIZE + 2):          # two batches
            yield CategoryMember(pageid=i, title=f"P{i}", ns=0, is_subcat=False)

    async def fetch_latest_revids(self, pageids):
        return {}

    async def fetch_pages(self, pageids):
        if 1 in pageids:
            raise HttpError("GET api.php: HTTP 429", 429)
        return [PageContent(pageid=i, title=f"P{i}", ns=0, url="", revid=1, content="x",
                            touched=None, categories=[]) for i in pageids]


class Db:
    def __init__(self):
        self.stored = []

    async def mark_seen(self, pages):
        pass

    async def get_crawl_state(self, pageids):
        return {}

    async def store_page(self, page, categories, media):
        self.stored.append(page.pageid)


async def test_failed_batch_is_skipped():
    config = load_config("scraper.conf")
    cfg = config.scraper
    cfg.categories, cfg.reconcile_deletions = ["Saints"], False
    cfg.media.enabled = cfg.attribution.fetch_contributors = False
    db = Db()
    scraper = Scraper(config, Client(), db)
    await scraper.run()
    assert db.stored == [BATCH_SIZE + 1], db.stored
    assert scraper._stats.failed == BATCH_SIZE


if __name__ == "__main__":
    asyncio.run(test_failed_batch_is_skipped())
    print("scraper self-check OK")
