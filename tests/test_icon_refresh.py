"""Self-check for what an icon run does again on icons it already has: licence
every time, image and saint link only when needed. Offline.
Run: ./.venv/bin/python -m tests.test_icon_refresh
"""

from __future__ import annotations

import asyncio
import os
import tempfile
from datetime import timedelta

from ortho.icons import icon_pipeline
import main
from ortho.config import Config, DatabaseConfig, IconsConfig, IconSourceConfig, ScraperConfig
from ortho.net.http_client import Download, HttpError
from ortho.icons.icon_pipeline import IconPipeline
from ortho.icons.icon_sources import RawRecord
from ortho.db.storage import create_storage


class FakeHttp:
    def __init__(self):
        self.answer = Download(b"img", '"v1"')
        self.etags = []                       # one per image request

    async def get_bytes(self, url, etag=None):
        self.etags.append(etag)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class World:
    """One Met icon of Saint Nicholas, and everything around it."""

    def __init__(self, d, db):
        self.dir, self.db, self.http = d, db, FakeHttp()
        self.public_domain, self.title, self.lookups = True, "Icon", 0
        self.source = IconSourceConfig(name="met_api", enabled=True, base_license="PD")

    async def run(self, **options):
        world = self

        class Adapter:
            name = "met_api"

            async def records(self):
                yield RawRecord("met_api", "1", world.title, uri="http://x/a.jpg",
                                image_url="http://x/a.jpg", saint_name="Nicholas",
                                license_signal={"is_public_domain": world.public_domain})

        async def resolve(name, http):
            world.lookups += 1
            return "Q1"

        icon_pipeline.build_adapters = lambda *a: [Adapter()]
        icon_pipeline.resolve_qid = resolve
        cfg = Config(ScraperConfig("http://x/api.php", "t"), DatabaseConfig(),
                     icons=IconsConfig(enabled=True, download_dir=os.path.join(self.dir, "icons"),
                                       sources={"met_api": self.source}, **options))
        pipeline = IconPipeline(cfg, self.db, self.http, {"met_api": self.http})
        await pipeline.run()
        self.stats = pipeline._stats
        return await self.db.driver.fetchrow("SELECT * FROM icons")


async def test_second_run_costs_nothing(w):
    await w.db.upsert_saint_by_qid("Q1", "Nicholas")
    first = await w.run()
    assert first["crawl_status"] == "approved" and os.path.exists(first["local_path"])
    assert await w.run() == first, "nothing changed, so nothing is written"
    assert len(w.http.etags) == 1 and w.lookups == 1 and w.stats.recrawl_skipped == 1


async def test_licence_is_checked_every_run(w):
    await w.run()
    w.public_domain = False
    assert (await w.run())["crawl_status"] == "quarantined"
    assert await w.db.export_icons() == []


async def test_changed_source_licence_settles_without_downloading(w):
    await w.run()
    w.source.base_license = "CC0"
    row = await w.run()
    assert row["crawl_status"] == "approved" and len(w.http.etags) == 1
    assert w.stats.approved_new == 0, "it was approved before; nobody is told again"


async def test_changed_title_is_saved(w):
    await w.run()
    w.title = "Better title"
    assert (await w.run())["title"] == "Better title" and len(w.http.etags) == 1


async def test_failed_refresh_keeps_the_image(w):
    first = await w.run()
    for error in (HttpError("down", 503), HttpError("gone", 404)):
        w.http.answer = error
        row = await w.run(force_recrawl=True)
        assert row["crawl_status"] == "approved" and row["local_path"] == first["local_path"]


async def test_passing_failure_is_retried_next_run(w):
    w.http.answer = HttpError("down", 503)
    row = await w.run()
    assert (row["crawl_status"], row["quarantine_reason"]) == ("quarantined", "image_unavailable")
    w.http.answer = Download(b"img", None)
    row = await w.run()
    assert row["crawl_status"] == "approved" and w.stats.approved_new == 1


async def test_final_failure_waits_until_due(w):
    w.http.answer = HttpError("gone", 404)
    assert (await w.run())["quarantine_reason"] == "image_unusable"
    assert (await w.run())["quarantine_reason"] == "image_unusable"
    assert len(w.http.etags) == 1
    await w.run(recrawl_after=timedelta(microseconds=1))
    assert len(w.http.etags) == 2


async def test_unchanged_image_is_not_sent_again(w):
    first = await w.run()
    w.http.answer = Download(None, '"v1"')
    row = await w.run(force_recrawl=True)
    assert w.http.etags == [None, '"v1"'] and row["local_path"] == first["local_path"]
    # Without the file, "unchanged" would leave us with nothing.
    os.remove(first["local_path"])
    w.http.answer = Download(b"img", '"v1"')
    row = await w.run()
    assert w.http.etags[-1] is None and os.path.exists(row["local_path"])


async def test_link_waits_for_the_saint(w):
    icon = await w.run()
    assert await w.db.linked_saints(icon["id"]) == []
    saint = await w.db.upsert_saint_by_qid("Q1", "Nicholas")
    await w.run()
    assert await w.db.linked_saints(icon["id"]) == [saint] and len(w.http.etags) == 1


async def test_a_late_link_is_news_once(w):
    icon = await w.run()
    await w.db.driver.execute("DELETE FROM events")          # approved some earlier day
    await w.run()
    events = "SELECT target_type, target_id FROM events"
    assert await w.db.driver.fetch(events) == [], "still nobody to tell"
    await w.db.upsert_saint_by_qid("Q1", "Nicholas")
    await w.run()
    assert await w.db.driver.fetch(events) == [{"target_type": "icon", "target_id": icon["id"]}]
    await w.db.driver.execute("DELETE FROM events")
    await w.run()
    assert await w.db.driver.fetch(events) == [], "an unchanged run has no news"


async def test_all_collects_saints_before_icons(w):
    order = main._ALL_SEQUENCE
    assert order.index("saints") < order.index("icons") < order.index("notify")


async def run_test(test):
    with tempfile.TemporaryDirectory() as d:
        db = await create_storage(DatabaseConfig(backend="sqlite", path=os.path.join(d, "t.db")))
        await db.apply_schema()
        try:
            await test(World(d, db))
        finally:
            await db.close()


if __name__ == "__main__":
    import traceback
    failed = 0
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            try:
                asyncio.run(run_test(test))
            except Exception:
                failed += 1
                print("FAILED", name)
                traceback.print_exc(limit=-1)
    if failed:
        raise SystemExit(1)
    print("icon refresh self-check OK")
