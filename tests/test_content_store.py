"""Self-check for the content store and the wiki crawl's use of it. Offline.
Run: ./.venv/bin/python -m tests.test_content_store
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import tempfile

from ortho.db import content_store
from ortho.config import Config, DatabaseConfig, MediaConfig, MediaPolicy, ScraperConfig
from ortho.db.content_store import ContentStore, TooLarge
from ortho.net.http_client import HttpError
from ortho.net.mediawiki import MediaFile, PageContent
from ortho.wiki.scraper import Scraper
from ortho.db.storage import create_storage

SHA = hashlib.sha1(b"img").hexdigest()


def files(root):
    return sorted(f for _, _, names in os.walk(root) for f in names)


async def test_same_bytes_are_one_file():
    with tempfile.TemporaryDirectory() as d:
        store = ContentStore(d)
        first = await store.put(b"img", ".jpg", {"license": "old"})
        again = await store.put(b"img", ".jpeg", {"license": "new"})
        assert first.new and not again.new and again.path == first.path
        assert first.sha1 == SHA and await store.find(SHA) == first.path
        assert files(d) == [f"{SHA}.jpg", f"{SHA}.jpg.json"]
        with open(first.path + ".json") as fh:
            assert json.load(fh) == {"license": "new"}, "the credit follows the latest facts"
        assert await store.find("0" * 40) is None


async def test_size_limit_is_on_the_bytes():
    with tempfile.TemporaryDirectory() as d:
        try:
            await ContentStore(d, max_size=2).put(b"img", ".jpg", {})
        except TooLarge:
            assert files(d) == []
        else:
            raise AssertionError("too large must be refused")


async def test_interrupted_write_is_not_a_stored_file():
    with tempfile.TemporaryDirectory() as d:
        real = content_store.os.replace

        def crash(src, dst):
            raise KeyboardInterrupt

        content_store.os.replace = crash
        try:
            await ContentStore(d).put(b"img", ".jpg", {})
        except KeyboardInterrupt:
            pass
        finally:
            content_store.os.replace = real
        assert await ContentStore(d).find(SHA) is None


class FakeWiki:
    """One page with one image. ``error`` is what downloading it raises."""

    def __init__(self, error=None, sha1=SHA, wikitext="{{pd}}"):
        self.error, self.sha1, self.wikitext, self.downloads = error, sha1, wikitext, 0

    async def fetch_pages(self, ids):
        return [PageContent(1, "T", 0, "u", 42, "text", None)]

    async def fetch_page_images(self, ids):
        return {1: ["File:A.jpg"]}

    async def fetch_imageinfo(self, titles):
        return {"File:A.jpg": MediaFile("File:A.jpg", "http://x/a.jpg", "image/jpeg", 3, self.sha1)}

    async def fetch_file_descriptions(self, titles):
        return {"File:A.jpg": self.wikitext}

    async def fetch_contributors(self, ids):
        return {}

    async def download_file(self, url):
        self.downloads += 1
        if self.error:
            raise self.error
        return b"img"


async def crawl(d, db, wiki):
    media = MediaConfig(enabled=True, download_dir=os.path.join(d, "media"),
                        default=MediaPolicy(True, ["image"]))
    cfg = Config(ScraperConfig("http://x/api.php", "t", media=media), DatabaseConfig())
    await Scraper(cfg, wiki, db)._crawl_batch([1], {1: {"roots": {"Saints"}}})
    return (await db.get_crawl_state([1]))[1]["revid"]


async def test_wiki_media():
    with tempfile.TemporaryDirectory() as d:
        db = await create_storage(DatabaseConfig(backend="sqlite", path=os.path.join(d, "t.db")))
        await db.apply_schema()
        # Unchanged pages are skipped by revid, so a page whose image failed for
        # now must not look unchanged. A deleted image won't come back.
        assert await crawl(d, db, FakeWiki(HttpError("down", 503))) is None
        assert await crawl(d, db, FakeWiki(HttpError("gone", 404))) == 42
        assert await crawl(d, db, FakeWiki()) == 42
        known = FakeWiki(wikitext="{{fairuse}}")
        await crawl(d, db, known)
        assert known.downloads == 0, "bytes we have aren't fetched again"
        path = await ContentStore(os.path.join(d, "media")).find(SHA)
        with open(path + ".json") as fh:
            assert json.load(fh)["redistribution"] == "prohibited"
        row = await db.driver.fetchrow("SELECT media_id, local_path FROM media")
        assert row == {"media_id": SHA, "local_path": path}
        await db.close()


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            asyncio.run(test())
    print("content store self-check OK")
