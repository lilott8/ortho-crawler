"""Everything the scraper stores, over any supported database.

:class:`Storage` holds the queries, written once. What differs between PostgreSQL
and SQLite lives in the drivers (``db_driver.py``); ``database.backend`` in the
config picks one. Saint claims are written only by ``saint_ledger.SaintLedger``.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Dict, Iterable, List, Optional, Tuple

from ortho.config import DatabaseConfig
from ortho.db.db_driver import Driver
from ortho.net.mediawiki import PageContent

log = logging.getLogger("ortho_scraper.storage")

_SCHEMA_DIR = os.path.dirname(__file__)


@dataclass
class MediaRecord:
    """A downloaded media file's DB row (the bytes stay on disk)."""
    media_id: str                    # sha1, or a url-hash fallback
    title: str
    local_path: str
    mime: Optional[str]
    source_url: Optional[str]
    license_name: Optional[str]
    redistribution: str              # one of licenses.REDISTRIBUTION_LEVELS


def _with_lists(saints: List[dict]) -> List[dict]:
    """Saint rows with the columns that store a JSON array as lists, never None."""
    for row in saints:
        for column in ("alt_names", "feast_day"):
            try:
                value = json.loads(row[column] or "[]")
            except ValueError:
                value = None
            if not isinstance(value, list):
                log.warning("saint %s: unreadable %s %r is left out", row["id"], column, row[column])
                value = []
            row[column] = value
    return saints


# --- Icon & Saints data layer rows ------------------------------------------

@dataclass
class SourceState:
    """Result of upserting a source row."""
    source_id: int
    base_license_changed: bool       # true if base_license differs from stored


@dataclass
class IconRow:
    """An icon (one *rendition*) ready to persist (post-gate).

    Identity is ``(source_id, uri)``; ``store_icon`` upserts on it (last-write-
    wins). ``sha1``/``etag`` are stored attributes (byte-identity + HTTP recrawl
    validator), never dedup/merge keys. Saint links are written separately via
    :meth:`Storage.link_icon_saint` (m2m), not on this row.
    """
    source_id: int
    uri: str                         # stable origin: image URL or local path
    title: str
    crawl_status: str                # license_gate.CRAWL_STATUSES
    license: str = ""                # '' allowed only for non-approved rows
    attribution: str = ""            # '' allowed only for non-approved rows
    source_record_id: Optional[str] = None
    sha1: Optional[str] = None
    etag: Optional[str] = None
    description: Optional[str] = None
    quarantine_reason: Optional[str] = None
    local_path: Optional[str] = None  # content-addressed file on disk
    last_crawled: Optional[datetime] = None  # when the image was last settled; None = still owed


@dataclass
class StoredIcon:
    icon_id: int
    row: IconRow
    linked: bool                     # has at least one saint


@dataclass
class IconStoreResult:
    icon_id: int
    newly_approved: bool             # became servable; a mere re-check doesn't count


# Android export thresholds (docs/adr/0018-app-catalog-is-a-separate-export.md).
# Table-qualified: the m2m export queries join saints against icons, which also
# has a `description` column, so a bare column name would be ambiguous there.
# The identity clause is `qid OR feast_day`, not `qid` alone: we ship a saint if
# we know *who* they are or *when* they are commemorated. Orthocal supplies ~1600
# commemorations that Wikidata has no item for (automated QID resolution was
# measured and rejected — docs/adr/0004-church-calendars.md); gating on `qid` alone
# would leave them complete server-side and missing on-device, which is the wrong
# half to be complete. The bare-name guard survives: no identity *and* no date
# still means no export.
SAINT_EXPORT_THRESHOLD_SQL = (
    "(saints.qid IS NOT NULL OR saints.feast_day IS NOT NULL) "
    "AND (saints.bio_license IS NOT NULL "
    "OR saints.feast_day IS NOT NULL OR saints.alt_names IS NOT NULL "
    "OR saints.description IS NOT NULL)"
)
ICON_EXPORT_THRESHOLD_SQL = "icons.crawl_status = 'approved'"


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Storage:
    def __init__(self, driver: Driver):
        self.driver = driver

    async def close(self) -> None:
        await self.driver.close()

    async def apply_schema(self) -> None:
        await self.driver.apply_schema()

    # --- Wiki pages ----------------------------------------------------------

    async def get_crawl_state(self, pageids: Iterable[int]) -> Dict[int, dict]:
        """Return {pageid: {"revid", "last_crawled"}} for pages already on file.

        Drives the change-detection crawl decision: a page is re-crawled only if
        never crawled, or its current lastrevid differs from the stored revid.
        """
        ids = list(pageids)
        if not ids:
            return {}
        rows = await self.driver.fetch(
            "SELECT pageid, revid, last_crawled FROM pages WHERE pageid "
            + self.driver.in_array("$1", "bigint"), ids)
        return {r["pageid"]: {"revid": r["revid"], "last_crawled": parse_ts(r["last_crawled"])}
                for r in rows}

    async def mark_seen(self, members: List[dict]) -> None:
        """Upsert minimal rows and bump last_seen for seen pages."""
        if not members:
            return
        now = _now()
        await self.driver.executemany(
            """
            INSERT INTO pages (pageid, title, url, namespace, categories,
                               first_seen, last_seen)
            VALUES ($1, $2, $3, $4, $5, $6, $6)
            ON CONFLICT (pageid) DO UPDATE SET
                title      = EXCLUDED.title,
                url        = EXCLUDED.url,
                namespace  = EXCLUDED.namespace,
                last_seen  = EXCLUDED.last_seen,
                -- Seeing a page again resurrects a previously-removed row.
                removed_at = NULL
                -- categories is left to store_page (authoritative API
                -- membership); here it's only a placeholder on insert.
            """,
            [(m["pageid"], m["title"], m["url"], m["namespace"], m["categories"], now)
             for m in members])

    async def store_page(self, page: PageContent, categories: List[str],
                         media_paths: List[str]) -> None:
        """Persist freshly crawled content + downloaded media paths; stamp last_crawled."""
        await self.driver.execute(
            """
            INSERT INTO pages (pageid, title, url, namespace, revid, content,
                               content_length, categories, page_touched,
                               first_seen, last_seen, last_crawled, media_paths,
                               contributors, attribution)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $10, $10, $11, $12, $13)
            ON CONFLICT (pageid) DO UPDATE SET
                title          = EXCLUDED.title,
                url            = EXCLUDED.url,
                namespace      = EXCLUDED.namespace,
                revid          = EXCLUDED.revid,
                content        = EXCLUDED.content,
                content_length = EXCLUDED.content_length,
                categories     = EXCLUDED.categories,
                page_touched   = EXCLUDED.page_touched,
                last_seen      = EXCLUDED.last_seen,
                last_crawled   = EXCLUDED.last_crawled,
                media_paths    = EXCLUDED.media_paths,
                contributors   = EXCLUDED.contributors,
                attribution    = EXCLUDED.attribution
            """,
            page.pageid, page.title, page.url, page.ns, page.revid, page.content,
            len(page.content) if page.content is not None else None,
            categories, parse_ts(page.touched), _now(), media_paths,
            page.contributors, page.attribution)

    async def get_unseen_active(self, run_started: datetime) -> List[int]:
        """Return pageids of active rows not observed since ``run_started``.

        These are candidates that disappeared from the configured categories
        this run; the caller decides which are truly deleted.
        """
        rows = await self.driver.fetch(
            "SELECT pageid FROM pages WHERE removed_at IS NULL AND last_seen < $1",
            run_started)
        return [r["pageid"] for r in rows]

    async def mark_removed(self, pageids: List[int], when: datetime) -> None:
        """Soft-delete: stamp removed_at so the pages are excluded from crawls."""
        if pageids:
            await self.driver.execute(
                "UPDATE pages SET removed_at = $1 WHERE pageid "
                + self.driver.in_array("$2", "bigint"), when, list(pageids))

    async def store_media(self, record: MediaRecord) -> None:
        """Upsert a media file's metadata + redistribution level (no bytes)."""
        await self.driver.execute(
            """
            INSERT INTO media (media_id, title, local_path, mime, source_url,
                               license_name, redistribution, first_seen, last_seen)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $8)
            ON CONFLICT (media_id) DO UPDATE SET
                title          = EXCLUDED.title,
                local_path     = EXCLUDED.local_path,
                mime           = EXCLUDED.mime,
                source_url     = EXCLUDED.source_url,
                license_name   = EXCLUDED.license_name,
                redistribution = EXCLUDED.redistribution,
                last_seen      = EXCLUDED.last_seen
            """,
            record.media_id, record.title, record.local_path, record.mime,
            record.source_url, record.license_name, record.redistribution, _now())

    # --- Sources and licensing ----------------------------------------------

    async def upsert_source(self, name: str, base_license: str,
                            attribution_template: Optional[str],
                            requires_per_item_check: bool,
                            notes: Optional[str] = None) -> SourceState:
        """Insert or update a source row; report whether base_license changed.

        A changed base_license invalidates cached approvals (gate rule 3); the
        caller re-flags that source's icons via :meth:`reflag_icons_for_source`.
        """
        async with self.driver.transaction() as q:
            prior = await q.fetchval("SELECT base_license FROM sources WHERE name = $1", name)
            sid = await q.fetchval(
                """
                INSERT INTO sources (name, base_license, attribution_template,
                                     requires_per_item_check, notes, created_at, updated_at)
                VALUES ($1, $2, $3, $4, $5, $6, $6)
                ON CONFLICT (name) DO UPDATE SET
                    base_license            = EXCLUDED.base_license,
                    attribution_template    = EXCLUDED.attribution_template,
                    requires_per_item_check = EXCLUDED.requires_per_item_check,
                    notes                   = EXCLUDED.notes,
                    updated_at              = EXCLUDED.updated_at
                RETURNING id
                """,
                name, base_license, attribution_template, requires_per_item_check,
                notes, _now())
        return SourceState(source_id=sid,
                           base_license_changed=prior is not None and prior != base_license)

    async def reflag_icons_for_source(self, source_id: int) -> int:
        """Reset approved icons of a source to pending_license_check; return count."""
        return await self.driver.execute(
            """UPDATE icons SET crawl_status = 'pending_license_check', updated_at = $2
               WHERE source_id = $1 AND crawl_status = 'approved'""", source_id, _now())

    async def get_license_override(self, source_name: str,
                                   source_record_id: str) -> Optional[dict]:
        """Return a human override row for this record, or None.

        Shape: {decision, license, attribution, reviewer, reason}. Applied by the
        pipeline around the automated gate so manual decisions stay separate.
        """
        return await self.driver.fetchrow(
            """SELECT decision, license, attribution, reviewer, reason
               FROM license_overrides WHERE source_name = $1 AND source_record_id = $2""",
            source_name, source_record_id)

    # --- Icons ---------------------------------------------------------------

    async def store_icon(self, row: IconRow) -> IconStoreResult:
        """Upsert an icon (idempotent by ``(source_id, uri)``, last-write-wins).

        Returns the row id and whether it became approved (drives new_icon_added
        events). ``pending_license_check`` means approved before, awaiting a
        re-check, so coming back from it isn't news.
        """
        async with self.driver.transaction() as q:
            prior = await q.fetchval(
                "SELECT crawl_status FROM icons WHERE source_id = $1 AND uri = $2",
                row.source_id, row.uri)
            icon_id = await q.fetchval(
                """
                INSERT INTO icons (source_id, uri, source_record_id, sha1, etag,
                                   title, description, license, attribution,
                                   crawl_status, quarantine_reason, local_path,
                                   last_crawled, created_at, updated_at)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $14)
                ON CONFLICT (source_id, uri) DO UPDATE SET
                    source_record_id  = EXCLUDED.source_record_id,
                    sha1              = EXCLUDED.sha1,
                    etag              = EXCLUDED.etag,
                    title             = EXCLUDED.title,
                    description       = EXCLUDED.description,
                    license           = EXCLUDED.license,
                    attribution       = EXCLUDED.attribution,
                    crawl_status      = EXCLUDED.crawl_status,
                    quarantine_reason = EXCLUDED.quarantine_reason,
                    local_path        = EXCLUDED.local_path,
                    last_crawled      = EXCLUDED.last_crawled,
                    updated_at        = EXCLUDED.updated_at
                RETURNING id
                """,
                row.source_id, row.uri, row.source_record_id, row.sha1, row.etag,
                row.title, row.description, row.license, row.attribution,
                row.crawl_status, row.quarantine_reason, row.local_path,
                row.last_crawled, _now())
        return IconStoreResult(
            icon_id=icon_id,
            newly_approved=(row.crawl_status == "approved"
                            and prior not in ("approved", "pending_license_check")))

    async def get_icon(self, source_id: int, uri: str) -> Optional[StoredIcon]:
        """The icon stored under this identity, or None."""
        row = await self.driver.fetchrow(
            """SELECT id, source_id, uri, title, crawl_status, license, attribution,
                      source_record_id, sha1, etag, description, quarantine_reason,
                      local_path, last_crawled,
                      (SELECT COUNT(*) FROM icon_saints s WHERE s.icon_id = icons.id) AS links
               FROM icons WHERE source_id = $1 AND uri = $2""", source_id, uri)
        if row is None:
            return None
        icon_id, links = row.pop("id"), row.pop("links")
        row["last_crawled"] = parse_ts(row["last_crawled"])
        return StoredIcon(icon_id, IconRow(**row), links > 0)

    async def link_icon_saint(self, icon_id: int, saint_id: int) -> None:
        """Link an icon to a saint (idempotent). Many-to-many; an icon may have
        several saints and a saint many icons."""
        await self.driver.execute(
            """INSERT INTO icon_saints (icon_id, saint_id) VALUES ($1, $2)
               ON CONFLICT DO NOTHING""", icon_id, saint_id)

    async def linked_saints(self, icon_id: int) -> List[int]:
        """Saint ids linked to an icon."""
        rows = await self.driver.fetch(
            "SELECT saint_id FROM icon_saints WHERE icon_id = $1", icon_id)
        return [r["saint_id"] for r in rows]

    async def link_icon_tags(self, icon_id: int, names: List[str]) -> None:
        """Upsert tags by name and link them to an icon (idempotent)."""
        await self._link_tags("icon_tags", "icon_id", icon_id, names)

    async def link_saint_tags(self, saint_id: int, names: List[str]) -> None:
        """Upsert tags by name and link them to a saint (idempotent)."""
        await self._link_tags("saint_tags", "saint_id", saint_id, names)

    async def _link_tags(self, table: str, col: str, owner_id: int,
                         names: List[str]) -> None:
        async with self.driver.transaction() as q:
            for name in {n.strip() for n in names if n and n.strip()}:
                tag_id = await q.fetchval(
                    """INSERT INTO tags (name) VALUES ($1)
                       ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name
                       RETURNING id""", name)
                await q.execute(
                    f"INSERT INTO {table} ({col}, tag_id) VALUES ($1, $2) "
                    f"ON CONFLICT DO NOTHING", owner_id, tag_id)

    # --- Followers, events, notifications ------------------------------------

    async def get_followers(self, target_type: str, target_id: int) -> List[int]:
        """User ids following a target."""
        rows = await self.driver.fetch(
            "SELECT user_id FROM follows WHERE target_type = $1 AND target_id = $2",
            target_type, target_id)
        return [r["user_id"] for r in rows]

    async def record_event(self, target_type: str, target_id: int,
                           event_type: str, event_date: Optional[str]) -> int:
        """Insert an event and return its id. One that exists already happened again:
        it is now news to those who followed in the meantime as well."""
        async with self.driver.transaction() as q:
            return await q.fetchval(
                """INSERT INTO events (target_type, target_id, event_type, event_date)
                   VALUES ($1, $2, $3, $4)
                   ON CONFLICT (target_type, target_id, event_type, event_date)
                       DO UPDATE SET created_at = EXCLUDED.created_at
                   RETURNING id""", target_type, target_id, event_type, event_date)

    async def sync_recurring_events(self) -> int:
        """Materialize one feast_day event per saint and date; return how many are
        new. Only adds: a date a saint no longer has is skipped when events are
        read (:meth:`due_recurring_events`), because sent notifications refer to it."""
        return await self.driver.execute(
            f"""INSERT INTO events (target_type, target_id, event_type, event_date)
                SELECT 'saint', s.id, 'feast_day', je.value
                {self.driver.FEAST_DATES_SQL}
                ON CONFLICT DO NOTHING""")

    async def due_recurring_events(self, today_md: str) -> List[dict]:
        """Recurring events (feast/nameday/veneration) whose MM-DD is today. A
        feast_day event counts only while the saint still has that date."""
        return await self.driver.fetch(
            """SELECT e.* FROM events e
               LEFT JOIN saints s ON e.target_type = 'saint' AND s.id = e.target_id
               WHERE e.event_type IN ('feast_day','nameday','veneration_day')
                 AND e.event_date = $1
                 AND (e.event_type <> 'feast_day' OR s.feast_day LIKE $2)""",
            today_md, f'%"{today_md}"%')

    async def unsent_icon_news(self, since: str, until: str) -> List[dict]:
        """{user_id, event_id, icon_id} for icons that became news between two dates
        (YYYY-MM-DD) and whose saint the user already followed then, without icons the
        user has ever been told of. Sorted by user."""
        return await self.driver.fetch(
            """SELECT DISTINCT f.user_id, e.id AS event_id, e.target_id AS icon_id
               FROM events e
               JOIN icons i ON i.id = e.target_id AND i.crawl_status = 'approved'
               JOIN icon_saints l ON l.icon_id = i.id
               JOIN follows f ON f.target_type = 'saint' AND f.target_id = l.saint_id
                             AND f.created_at <= e.created_at
               WHERE e.target_type = 'icon' AND e.event_type = 'new_icon_added'
                 AND e.event_date BETWEEN $1 AND $2
                 AND NOT EXISTS (
                     SELECT 1 FROM notifications_sent n JOIN events told ON told.id = n.event_id
                     WHERE n.user_id = f.user_id AND told.target_type = 'icon'
                       AND told.event_type = 'new_icon_added' AND told.target_id = e.target_id)
               ORDER BY f.user_id, icon_id, event_id""", since, until)

    async def already_notified(self, user_id: int, event_id: int, day: str) -> bool:
        """True if this user was notified of this event on ``day`` (YYYY-MM-DD, UTC)."""
        start = datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
        return await self.driver.fetchval(
            """SELECT COUNT(*) FROM notifications_sent
               WHERE user_id = $1 AND event_id = $2 AND sent_at >= $3 AND sent_at < $4""",
            user_id, event_id, start, start + timedelta(days=1)) > 0

    async def record_notifications(self, user_id: int, event_ids: List[int]) -> None:
        """Persist that a user was told of these events."""
        await self.driver.executemany(
            "INSERT INTO notifications_sent (user_id, event_id, sent_at) VALUES ($1, $2, $3)",
            [(user_id, event_id, _now()) for event_id in event_ids])

    # --- Saints (identity and reads; claims are saint_ledger's) --------------

    async def upsert_saint(self, canonical_name: str) -> int:
        """Resolve a saint by canonical_name, creating it if needed; return its id."""
        async with self.driver.transaction() as q:
            return await q.fetchval(
                """INSERT INTO saints (canonical_name) VALUES ($1)
                   ON CONFLICT (canonical_name) DO UPDATE SET
                       canonical_name = EXCLUDED.canonical_name
                   RETURNING id""", canonical_name)

    async def upsert_saint_by_qid(self, qid: str, display_name: str) -> int:
        """Resolve a saint by Wikidata QID, creating it if needed; return its id.

        If a name-only saint (qid IS NULL) already exists under ``display_name``,
        it is adopted by backfilling the qid (the migration/merge path) rather
        than creating a duplicate.
        """
        async with self.driver.transaction() as q:
            sid = await q.fetchval("SELECT id FROM saints WHERE qid = $1", qid)
            if sid is not None:
                return sid
            # ponytail: a same display_name already bound to a *different* qid is
            # treated as the same saint — display name is a weak secondary key,
            # and saint name collisions across QIDs are vanishingly rare.
            row = await q.fetchrow(
                "SELECT id, qid FROM saints WHERE canonical_name = $1", display_name)
            if row is not None:
                if row["qid"] is None:
                    await q.execute("UPDATE saints SET qid = $1 WHERE id = $2", qid, row["id"])
                return row["id"]
            return await q.fetchval(
                "INSERT INTO saints (canonical_name, qid) VALUES ($1, $2) RETURNING id",
                display_name, qid)

    async def get_saint_id_by_qid(self, qid: str) -> Optional[int]:
        """Existing saint id for this QID, or None — **never creates**. Image
        producers link to already-seeded saints only (enrichment never seeds)."""
        return await self.driver.fetchval(
            "SELECT COALESCE(merged_into, id) FROM saints WHERE qid = $1", qid)

    async def saint_bio_coverage(self) -> Tuple[int, int]:
        """(total saints, saints with a servable bio) — coverage at a glance."""
        row = await self.driver.fetchrow(
            """SELECT COUNT(*) AS total,
                      COUNT(CASE WHEN bio_text IS NOT NULL AND bio_license IS NOT NULL
                                 THEN 1 END) AS with_bio
               FROM saints WHERE merged_into IS NULL""")
        return row["total"], row["with_bio"]

    async def coverage(self) -> Dict[str, int]:
        """Cross-pipeline visibility counts for the `stats` report.

        Keys: saints_total, saints_merged, saints_with_bio, saints_with_feast,
        saints_needs_review, icons_total, icons_approved, icons_linked,
        icons_orphan, claims_total.
        """
        return await self.driver.fetchrow(
            """SELECT
                 (SELECT COUNT(*) FROM saints WHERE merged_into IS NULL) AS saints_total,
                 (SELECT COUNT(*) FROM saints WHERE merged_into IS NOT NULL) AS saints_merged,
                 (SELECT COUNT(*) FROM saints
                    WHERE bio_text IS NOT NULL AND bio_license IS NOT NULL) AS saints_with_bio,
                 (SELECT COUNT(*) FROM saints
                    WHERE qid IS NULL AND merged_into IS NULL) AS saints_needs_review,
                 (SELECT COUNT(*) FROM saints WHERE feast_day IS NOT NULL) AS saints_with_feast,
                 (SELECT COUNT(*) FROM icons) AS icons_total,
                 (SELECT COUNT(*) FROM icons WHERE crawl_status='approved') AS icons_approved,
                 (SELECT COUNT(DISTINCT icon_id) FROM icon_saints) AS icons_linked,
                 (SELECT COUNT(*) FROM icons i WHERE crawl_status='approved'
                    AND NOT EXISTS (SELECT 1 FROM icon_saints s
                                    WHERE s.icon_id = i.id)) AS icons_orphan,
                 (SELECT COUNT(*) FROM saint_claims) AS claims_total""")

    async def all_saint_names(self, include_merged: bool = False) -> List[dict]:
        """Rows of {id, canonical_name, alt_names, qid, feast_day, description,
        bio_text} for building
        name and QID indexes (OrthodoxWiki enrichment matches crawled pages by
        name, then QID; the calendar ingest matches commemoration strings).
        ``alt_names`` and ``feast_day`` are lists.
        ``include_merged`` adds the other names of a saint, marked by ``merged_into``."""
        return _with_lists(await self.driver.fetch(
            "SELECT id, canonical_name, alt_names, qid, feast_day, description, bio_text, "
            "merged_into FROM saints" + ("" if include_merged else " WHERE merged_into IS NULL")))

    async def saints_with_claim(self, field: str, source_id: int) -> List[int]:
        rows = await self.driver.fetch(
            "SELECT DISTINCT saint_id FROM saint_claims WHERE field = $1 AND source_id = $2",
            field, source_id)
        return [r["saint_id"] for r in rows]

    async def feast_day_claims(self) -> List[dict]:
        """Every feast_day claim as {saint_id, canonical_name, claimed_as, source,
        value}; ``claimed_as`` is the source's own name if that was merged.

        The materialized ``saints.feast_day`` array is a union with the
        contributing source folded away, so this is the only way to see *which*
        source claimed a date — needed to spot orthocal/Wikidata divergence and
        to tell orthocal-created saints from the Wikipedia spine.
        """
        return await self.driver.fetch(
            """SELECT s.id AS saint_id, s.canonical_name, own.canonical_name AS claimed_as,
                      src.name AS source, c.value
               FROM saint_claims c
               JOIN saints own ON own.id = c.saint_id
               JOIN saints s   ON s.id = COALESCE(own.merged_into, own.id)
               JOIN sources src ON src.id = c.source_id
               WHERE c.field = 'feast_day'""")

    async def dataset_claims(self) -> List[dict]:
        """Every claim with the main saint it belongs to, the name the source gave
        (``claimed_as``), the source and when we saw it: the data set's evidence."""
        return await self.driver.fetch(
            """SELECT COALESCE(own.merged_into, own.id) AS saint_id,
                      own.canonical_name AS claimed_as, c.field, c.value,
                      src.name AS source, c.observed_at
               FROM saint_claims c
               JOIN saints own ON own.id = c.saint_id
               JOIN sources src ON src.id = c.source_id""")

    async def replace_source_records(self, source_id: int, locator: str, records: List[Tuple[str, dict]],
                                     attribution: str, license: Optional[str] = None) -> None:
        """Everything one page of a source says, as (kind, value), in place of what it said
        before. Only for a page that was read: after a failed request, don't call this."""
        # A dict, because a page may say the same twice.
        said = dict.fromkeys((kind, json.dumps(value, sort_keys=True, ensure_ascii=False))
                             for kind, value in records)
        async with self.driver.transaction() as q:
            await q.execute("DELETE FROM source_record WHERE source_id = $1 AND locator = $2",
                            source_id, locator)
            await q.executemany(
                """INSERT INTO source_record (source_id, locator, kind, value, license, attribution, observed_at)
                   VALUES ($1, $2, $3, $4, $5, $6, $7)""",
                [(source_id, locator, kind, value, "unknown" if license is None else license,
                  attribution, datetime.now(timezone.utc)) for kind, value in said])

    async def source_records(self) -> List[dict]:
        """Everything the newer crawlers read, by source and page."""
        rows = await self.driver.fetch(
            """SELECT src.name AS source, r.locator, r.kind, r.value, r.license, r.attribution, r.observed_at
               FROM source_record r JOIN sources src ON src.id = r.source_id
               ORDER BY src.name, r.locator, r.id""")
        return [{**r, "value": json.loads(r["value"])} for r in rows]

    async def wikipedia_titles(self, since: datetime) -> Dict[str, Optional[str]]:
        """{title: the article it leads to, None if none} for lookups made after ``since``."""
        rows = await self.driver.fetch(
            "SELECT title, article FROM wikipedia_titles WHERE checked_at >= $1", since)
        return {r["title"]: r["article"] for r in rows}

    async def save_wikipedia_titles(self, titles: Dict[str, Optional[str]]) -> None:
        await self.driver.executemany(
            """INSERT INTO wikipedia_titles (title, article, checked_at) VALUES ($1, $2, $3)
               ON CONFLICT (title) DO UPDATE
               SET article = excluded.article, checked_at = excluded.checked_at""",
            [(t, a, _now()) for t, a in titles.items()])

    async def fetch_saint_candidate_pages(self) -> List[dict]:
        """Active main-namespace crawled pages with content, as
        {pageid, title, url, revid, content, attribution, categories}, the last a list."""
        rows = await self.driver.fetch(
            """SELECT pageid, title, url, revid, content, attribution, categories FROM pages
               WHERE namespace = 0 AND removed_at IS NULL AND content IS NOT NULL ORDER BY pageid""")
        return [{**r, "categories": json.loads(r["categories"]) if isinstance(r["categories"], str)
                 else list(r["categories"])} for r in rows]

    async def needs_review_saints(self, limit: int) -> List[str]:
        """Up to ``limit`` canonical names of needs-review saints (qid IS NULL),
        for the `review` worklist."""
        rows = await self.driver.fetch(
            "SELECT canonical_name FROM saints WHERE qid IS NULL AND merged_into IS NULL "
            "ORDER BY id LIMIT $1", limit)
        return [r["canonical_name"] for r in rows]

    # --- Android export (flattened, licensing-filtered) ----------------------

    async def export_saints(self) -> List[dict]:
        """Saints passing the export threshold: {id, canonical_name, qid,
        description, alt_names, feast_day, bio_text, bio_license,
        bio_attribution}. ``alt_names`` and ``feast_day`` are lists.

        Per-row, ``bio_text`` is already nulled out when ``bio_license IS NULL``
        — never leak withheld prose past this method.
        """
        return _with_lists(await self.driver.fetch(
            f"""SELECT id, canonical_name, qid, description, alt_names, feast_day,
                       CASE WHEN bio_license IS NOT NULL THEN bio_text END AS bio_text,
                       bio_license,
                       (SELECT c.attribution FROM saint_claims c
                        WHERE c.saint_id IN (SELECT m.id FROM saints m
                                             WHERE m.id = saints.id OR m.merged_into = saints.id)
                          AND c.field = 'bio'
                          AND c.source_id = saints.bio_source_id
                          AND c.value = saints.bio_text LIMIT 1) AS bio_attribution
                FROM saints WHERE {SAINT_EXPORT_THRESHOLD_SQL}"""))

    async def export_icons(self) -> List[dict]:
        """Approved icons: {id, uri, title, description, license,
        attribution, local_path}. Threshold: ``crawl_status = 'approved'``."""
        return await self.driver.fetch(
            f"""SELECT id, uri, title, description, license, attribution, local_path
                FROM icons WHERE {ICON_EXPORT_THRESHOLD_SQL}""")

    async def audit_icons(self) -> List[dict]:
        """Every icon with its source, also those the license gate holds back."""
        return await self.driver.fetch(
            """SELECT icons.uri, icons.title, icons.description, icons.license, icons.attribution,
                      icons.crawl_status, icons.quarantine_reason, icons.local_path,
                      sources.name AS source
               FROM icons JOIN sources ON sources.id = icons.source_id ORDER BY icons.id""")

    async def export_icon_saints(self) -> List[dict]:
        """{icon_id, saint_id} links where both sides pass their export
        threshold (no dangling references in the flattened output)."""
        return await self.driver.fetch(
            f"""SELECT icon_saints.icon_id, icon_saints.saint_id
                FROM icon_saints
                JOIN icons ON icons.id = icon_saints.icon_id AND {ICON_EXPORT_THRESHOLD_SQL}
                JOIN saints ON saints.id = icon_saints.saint_id AND {SAINT_EXPORT_THRESHOLD_SQL}
                """)


def schema_path(name: str) -> str:
    return os.path.join(_SCHEMA_DIR, name)


def parse_ts(value) -> Optional[datetime]:
    """Parse a MediaWiki / ISO-8601 timestamp into an aware datetime."""
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None


async def create_storage(cfg: DatabaseConfig) -> Storage:
    """Connect to the database named in the config."""
    backend = cfg.backend.lower()
    if backend == "postgres":
        from ortho.db.storage_postgres import PostgresDriver
        return Storage(await PostgresDriver.connect(cfg))
    if backend == "sqlite":
        from ortho.db.storage_sqlite import SqliteDriver
        return Storage(await SqliteDriver.connect(cfg))
    raise ValueError(
        f"Unknown database.backend {cfg.backend!r}; expected 'postgres' or 'sqlite'."
    )
