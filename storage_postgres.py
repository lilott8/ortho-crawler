"""PostgreSQL storage backend (asyncpg)."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Dict, Iterable, List

import asyncpg

import json

from config import DatabaseConfig
from mediawiki import PageContent
from storage import (Storage, IconRow, IconStoreResult, SourceState,
                     parse_ts, _schema_path, reduce_claims,
                     materialized_saint_columns, managed_saint_columns,
                     SAINT_EXPORT_THRESHOLD_SQL, ICON_EXPORT_THRESHOLD_SQL)

log = logging.getLogger("ortho_scraper.storage.postgres")


def _affected(status: str) -> int:
    """Parse asyncpg's command status ('INSERT 0 5') into the row count."""
    try:
        return int(status.split()[-1])
    except (ValueError, IndexError):
        return 0


class PostgresStorage(Storage):
    def __init__(self, pool: asyncpg.Pool):
        self._pool = pool

    @classmethod
    async def connect(cls, cfg: DatabaseConfig) -> "PostgresStorage":
        pool = await asyncpg.create_pool(
            min_size=cfg.pool_min_size,
            max_size=cfg.pool_max_size,
            **cfg.dsn_kwargs(),
        )
        log.info("Connected to PostgreSQL database %r.", cfg.name)
        return cls(pool)

    async def close(self) -> None:
        await self._pool.close()

    async def apply_schema(self) -> None:
        with open(_schema_path("schema.postgres.sql"), "r", encoding="utf-8") as fh:
            ddl = fh.read()
        async with self._pool.acquire() as conn:
            await conn.execute(ddl)
        log.info("Schema ensured.")

    async def get_crawl_state(self, pageids: Iterable[int]) -> Dict[int, dict]:
        ids = list(pageids)
        if not ids:
            return {}
        rows = await self._pool.fetch(
            "SELECT pageid, revid, last_crawled FROM pages WHERE pageid = ANY($1::bigint[])",
            ids,
        )
        return {r["pageid"]: {"revid": r["revid"], "last_crawled": r["last_crawled"]}
                for r in rows}

    async def mark_seen(self, members: List[dict]) -> None:
        if not members:
            return
        now = datetime.now(timezone.utc)
        rows = [
            (m["pageid"], m["title"], m["url"], m["namespace"], m["categories"], now)
            for m in members
        ]
        async with self._pool.acquire() as conn:
            await conn.executemany(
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
                rows,
            )

    async def store_page(self, page: PageContent, categories: List[str],
                         media_paths: List[str]) -> None:
        now = datetime.now(timezone.utc)
        touched = parse_ts(page.touched)
        content_length = len(page.content) if page.content is not None else None
        await self._pool.execute(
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
            content_length, categories, touched, now, media_paths,
            page.contributors, page.attribution,
        )

    async def get_unseen_active(self, run_started: datetime) -> List[int]:
        rows = await self._pool.fetch(
            "SELECT pageid FROM pages WHERE removed_at IS NULL AND last_seen < $1",
            run_started,
        )
        return [r["pageid"] for r in rows]

    async def mark_removed(self, pageids: List[int], when: datetime) -> None:
        if not pageids:
            return
        await self._pool.execute(
            "UPDATE pages SET removed_at = $1 WHERE pageid = ANY($2::bigint[])",
            when, pageids,
        )

    async def store_media(self, record) -> None:
        now = datetime.now(timezone.utc)
        await self._pool.execute(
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
            record.source_url, record.license_name, record.redistribution, now,
        )

    # --- Icon & Saints data layer -------------------------------------------

    async def upsert_source(self, name, base_license, attribution_template,
                            requires_per_item_check, notes=None) -> SourceState:
        now = datetime.now(timezone.utc)
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                prior = await conn.fetchval(
                    "SELECT base_license FROM sources WHERE name = $1", name)
                changed = prior is not None and prior != base_license
                sid = await conn.fetchval(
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
                    name, base_license, attribution_template,
                    requires_per_item_check, notes, now,
                )
        return SourceState(source_id=sid, base_license_changed=changed)

    async def reflag_icons_for_source(self, source_id: int) -> int:
        status = await self._pool.execute(
            """UPDATE icons SET crawl_status = 'pending_license_check', updated_at = now()
               WHERE source_id = $1 AND crawl_status = 'approved'""",
            source_id,
        )
        return _affected(status)

    async def upsert_saint(self, canonical_name, alt_names=None) -> int:
        alt = json.dumps(alt_names) if alt_names else None
        return await self._pool.fetchval(
            """INSERT INTO saints (canonical_name, alt_names) VALUES ($1, $2)
               ON CONFLICT (canonical_name) DO UPDATE SET
                   alt_names = COALESCE(EXCLUDED.alt_names, saints.alt_names)
               RETURNING id""",
            canonical_name, alt,
        )

    async def get_saint_id_by_qid(self, qid):
        return await self._pool.fetchval("SELECT id FROM saints WHERE qid = $1", qid)

    async def get_license_override(self, source_name, source_record_id):
        row = await self._pool.fetchrow(
            """SELECT decision, license, attribution, reviewer, reason
               FROM license_overrides WHERE source_name = $1 AND source_record_id = $2""",
            source_name, source_record_id,
        )
        return dict(row) if row else None

    async def store_icon(self, row: IconRow) -> IconStoreResult:
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                prior = await conn.fetchval(
                    """SELECT crawl_status FROM icons
                       WHERE source_id = $1 AND uri = $2""",
                    row.source_id, row.uri,
                )
                icon_id = await conn.fetchval(
                    """
                    INSERT INTO icons (source_id, uri, source_record_id, sha1, etag,
                                       title, description, license, attribution,
                                       crawl_status, quarantine_reason, local_path,
                                       last_crawled)
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, now())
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
                        last_crawled      = now(),
                        updated_at        = now()
                    RETURNING id
                    """,
                    row.source_id, row.uri, row.source_record_id, row.sha1, row.etag,
                    row.title, row.description, row.license, row.attribution,
                    row.crawl_status, row.quarantine_reason, row.local_path,
                )
        newly_approved = row.crawl_status == "approved" and prior != "approved"
        return IconStoreResult(icon_id=icon_id, newly_approved=newly_approved)

    async def get_icon_recrawl_state(self, source_id, uri):
        row = await self._pool.fetchrow(
            """SELECT last_crawled, etag, sha1, local_path FROM icons
               WHERE source_id = $1 AND uri = $2""",
            source_id, uri,
        )
        return dict(row) if row else None

    async def bump_icon_crawled(self, source_id, uri, etag=None) -> None:
        await self._pool.execute(
            """UPDATE icons SET last_crawled = now(), updated_at = now(),
                   etag = COALESCE($3, etag)
               WHERE source_id = $1 AND uri = $2""",
            source_id, uri, etag,
        )

    async def link_icon_saint(self, icon_id, saint_id) -> None:
        await self._pool.execute(
            """INSERT INTO icon_saints (icon_id, saint_id) VALUES ($1, $2)
               ON CONFLICT DO NOTHING""",
            icon_id, saint_id,
        )

    async def linked_saints(self, icon_id) -> List[int]:
        rows = await self._pool.fetch(
            "SELECT saint_id FROM icon_saints WHERE icon_id = $1", icon_id)
        return [r["saint_id"] for r in rows]

    async def link_icon_tags(self, icon_id, names) -> None:
        await self._link_tags("icon_tags", "icon_id", icon_id, names)

    async def link_saint_tags(self, saint_id, names) -> None:
        await self._link_tags("saint_tags", "saint_id", saint_id, names)

    async def _link_tags(self, table, col, owner_id, names) -> None:
        for name in {n.strip() for n in names if n and n.strip()}:
            tag_id = await self._pool.fetchval(
                """INSERT INTO tags (name) VALUES ($1)
                   ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name
                   RETURNING id""", name)
            await self._pool.execute(
                f"INSERT INTO {table} ({col}, tag_id) VALUES ($1, $2) "
                f"ON CONFLICT DO NOTHING", owner_id, tag_id)

    async def count_followers(self, target_type, target_id) -> int:
        return await self._pool.fetchval(
            "SELECT COUNT(*) FROM follows WHERE target_type = $1 AND target_id = $2",
            target_type, target_id,
        )

    async def record_event(self, target_type, target_id, event_type, event_date):
        return await self._pool.fetchval(
            """INSERT INTO events (target_type, target_id, event_type, event_date)
               VALUES ($1, $2, $3, $4)
               ON CONFLICT (target_type, target_id, event_type, event_date) DO NOTHING
               RETURNING id""",
            target_type, target_id, event_type, event_date,
        )

    async def sync_recurring_events(self) -> int:
        total = 0
        # feast_day is a JSON array of MM-DD: expand to one event per date. The
        # left('[') guard skips any legacy scalar value (not valid JSON).
        s1 = await self._pool.execute(
            """INSERT INTO events (target_type, target_id, event_type, event_date)
               SELECT 'saint', s.id, 'feast_day', je.value
               FROM saints s,
                    LATERAL json_array_elements_text(s.feast_day::json) je
               WHERE s.feast_day IS NOT NULL AND left(s.feast_day, 1) = '['
               ON CONFLICT DO NOTHING""")
        # Icons no longer carry veneration_date (the renditions refactor dropped
        # it — no verified-licensed source). Only saint feast days recur here.
        return _affected(s1)

    async def due_recurring_events(self, today_md: str):
        rows = await self._pool.fetch(
            """SELECT * FROM events
               WHERE event_type IN ('feast_day','nameday','veneration_day')
                 AND event_date = $1""",
            today_md,
        )
        return [dict(r) for r in rows]

    async def due_new_icon_events(self, today_date: str):
        rows = await self._pool.fetch(
            "SELECT * FROM events WHERE event_type = 'new_icon_added' AND event_date = $1",
            today_date,
        )
        return [dict(r) for r in rows]

    async def get_followers(self, target_type, target_id):
        rows = await self._pool.fetch(
            "SELECT user_id FROM follows WHERE target_type = $1 AND target_id = $2",
            target_type, target_id,
        )
        return [r["user_id"] for r in rows]

    async def already_notified(self, user_id, event_id, day: str) -> bool:
        return await self._pool.fetchval(
            """SELECT EXISTS (SELECT 1 FROM notifications_sent
               WHERE user_id = $1 AND event_id = $2 AND sent_at::date = $3::date)""",
            user_id, event_id, day,
        )

    async def record_notification(self, user_id, event_id) -> None:
        await self._pool.execute(
            "INSERT INTO notifications_sent (user_id, event_id, sent_at) VALUES ($1, $2, now())",
            user_id, event_id,
        )

    # --- Saint claims ledger -------------------------------------------------

    async def upsert_saint_by_qid(self, qid, display_name) -> int:
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                sid = await conn.fetchval("SELECT id FROM saints WHERE qid = $1", qid)
                if sid is not None:
                    return sid
                # Adopt a name-only saint by backfilling its qid (migration/merge).
                # ponytail: a same display_name bound to a different qid is treated
                # as the same saint (display name is a weak secondary key).
                row = await conn.fetchrow(
                    "SELECT id, qid FROM saints WHERE canonical_name = $1", display_name)
                if row is not None:
                    if row["qid"] is None:
                        await conn.execute(
                            "UPDATE saints SET qid = $1 WHERE id = $2", qid, row["id"])
                    return row["id"]
                return await conn.fetchval(
                    "INSERT INTO saints (canonical_name, qid) VALUES ($1, $2) RETURNING id",
                    display_name, qid)

    async def set_claims(self, saint_id, field, values, source_id, weight,
                         license, attribution) -> None:
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    """DELETE FROM saint_claims
                       WHERE saint_id = $1 AND field = $2 AND source_id = $3""",
                    saint_id, field, source_id)
                if values:
                    await conn.executemany(
                        """INSERT INTO saint_claims (saint_id, field, value, source_id,
                                                     weight, license, attribution)
                           VALUES ($1, $2, $3, $4, $5, $6, $7)""",
                        [(saint_id, field, v, source_id, weight, license, attribution)
                         for v in values])

    async def suppress_claim_values(self, saint_id, field, values, keep_source_id) -> None:
        if not values:
            return
        await self._pool.execute(
            """DELETE FROM saint_claims
               WHERE saint_id = $1 AND field = $2 AND source_id != $3
                 AND value = ANY($4::text[])""",
            saint_id, field, keep_source_id, list(values))

    async def recompute_saint(self, saint_id) -> None:
        rows = await self._pool.fetch(
            """SELECT field, value, source_id, weight, license, attribution
               FROM saint_claims WHERE saint_id = $1 ORDER BY id""", saint_id)
        winners = reduce_claims([dict(r) for r in rows])
        cols = {c: None for c in managed_saint_columns()}
        cols.update(materialized_saint_columns(winners))
        keys = list(cols)
        assignments = ", ".join(f"{k} = ${i + 1}" for i, k in enumerate(keys))
        await self._pool.execute(
            f"UPDATE saints SET {assignments} WHERE id = ${len(keys) + 1}",
            *cols.values(), saint_id,
        )

    async def saint_bio_coverage(self):
        row = await self._pool.fetchrow(
            """SELECT COUNT(*) AS total,
                      COUNT(*) FILTER (WHERE bio_text IS NOT NULL
                                         AND bio_license IS NOT NULL) AS with_bio
               FROM saints""")
        return (row["total"], row["with_bio"])

    async def coverage(self):
        row = await self._pool.fetchrow(
            """SELECT
                 (SELECT COUNT(*) FROM saints) AS saints_total,
                 (SELECT COUNT(*) FROM saints
                    WHERE bio_text IS NOT NULL AND bio_license IS NOT NULL) AS saints_with_bio,
                 (SELECT COUNT(*) FROM saints WHERE qid IS NULL) AS saints_needs_review,
                 (SELECT COUNT(*) FROM saints WHERE feast_day IS NOT NULL) AS saints_with_feast,
                 (SELECT COUNT(*) FROM icons) AS icons_total,
                 (SELECT COUNT(*) FROM icons WHERE crawl_status='approved') AS icons_approved,
                 (SELECT COUNT(DISTINCT icon_id) FROM icon_saints) AS icons_linked,
                 (SELECT COUNT(*) FROM icons i WHERE crawl_status='approved'
                    AND NOT EXISTS (SELECT 1 FROM icon_saints s
                                    WHERE s.icon_id = i.id)) AS icons_orphan,
                 (SELECT COUNT(*) FROM saint_claims) AS claims_total""")
        return dict(row)

    async def all_saint_names(self):
        rows = await self._pool.fetch(
            "SELECT id, canonical_name, alt_names, qid, feast_day FROM saints")
        return [dict(r) for r in rows]

    async def feast_day_claims(self):
        rows = await self._pool.fetch(
            """SELECT c.saint_id, s.canonical_name, src.name AS source, c.value
               FROM saint_claims c
               JOIN saints s   ON s.id = c.saint_id
               JOIN sources src ON src.id = c.source_id
               WHERE c.field = 'feast_day'""")
        return [dict(r) for r in rows]

    async def merge_saint_by_name(self, canonical_name, winner_id) -> bool:
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                loser = await conn.fetchval(
                    "SELECT id FROM saints WHERE canonical_name = $1", canonical_name)
                if loser is None or loser == winner_id:
                    return False
                # Repoint the rows the winner doesn't already have, then drop the
                # leftovers — an UPDATE alone would collide with the winner's own
                # rows on each table's primary key.
                await conn.execute(
                    """UPDATE follows SET target_id = $1
                       WHERE target_type = 'saint' AND target_id = $2
                         AND NOT EXISTS (
                             SELECT 1 FROM follows f WHERE f.user_id = follows.user_id
                               AND f.target_type = 'saint' AND f.target_id = $1)""",
                    winner_id, loser)
                await conn.execute(
                    "DELETE FROM follows WHERE target_type = 'saint' AND target_id = $1",
                    loser)
                await conn.execute(
                    """UPDATE icon_saints SET saint_id = $1 WHERE saint_id = $2
                         AND NOT EXISTS (
                             SELECT 1 FROM icon_saints x
                              WHERE x.icon_id = icon_saints.icon_id AND x.saint_id = $1)""",
                    winner_id, loser)
                await conn.execute("DELETE FROM icon_saints WHERE saint_id = $1", loser)
                await conn.execute(
                    """UPDATE saint_tags SET saint_id = $1 WHERE saint_id = $2
                         AND NOT EXISTS (
                             SELECT 1 FROM saint_tags x
                              WHERE x.tag_id = saint_tags.tag_id AND x.saint_id = $1)""",
                    winner_id, loser)
                await conn.execute("DELETE FROM saint_tags WHERE saint_id = $1", loser)
                # The loser's claims are the calendar ingest's own, about to be
                # rewritten against the winner — dropping beats migrating into a
                # UNIQUE(saint_id, field, source_id, value) collision.
                await conn.execute("DELETE FROM saint_claims WHERE saint_id = $1", loser)
                await conn.execute("DELETE FROM events "
                                   "WHERE target_type = 'saint' AND target_id = $1", loser)
                await conn.execute("DELETE FROM saints WHERE id = $1", loser)
                return True

    async def fetch_saint_candidate_pages(self):
        rows = await self._pool.fetch(
            """SELECT title, content, attribution FROM pages
               WHERE namespace = 0 AND removed_at IS NULL AND content IS NOT NULL""")
        return [dict(r) for r in rows]

    async def needs_review_saints(self, limit):
        rows = await self._pool.fetch(
            "SELECT canonical_name FROM saints WHERE qid IS NULL ORDER BY id LIMIT $1",
            limit)
        return [r["canonical_name"] for r in rows]

    # --- Android export (flattened, licensing-filtered) ----------------------

    async def export_saints(self):
        rows = await self._pool.fetch(
            f"""SELECT id, canonical_name, qid, description, alt_names, feast_day,
                       CASE WHEN bio_license IS NOT NULL THEN bio_text END AS bio_text,
                       bio_license
                FROM saints WHERE {SAINT_EXPORT_THRESHOLD_SQL}""")
        return [dict(r) for r in rows]

    async def export_icons(self):
        rows = await self._pool.fetch(
            f"""SELECT id, title, description, license, attribution, local_path
                FROM icons WHERE {ICON_EXPORT_THRESHOLD_SQL}""")
        return [dict(r) for r in rows]

    async def export_tags(self):
        rows = await self._pool.fetch("SELECT id, name FROM tags")
        return [dict(r) for r in rows]

    async def export_icon_saints(self):
        rows = await self._pool.fetch(
            f"""SELECT icon_saints.icon_id, icon_saints.saint_id
                FROM icon_saints
                JOIN icons ON icons.id = icon_saints.icon_id AND {ICON_EXPORT_THRESHOLD_SQL}
                JOIN saints ON saints.id = icon_saints.saint_id AND {SAINT_EXPORT_THRESHOLD_SQL}
                """)
        return [dict(r) for r in rows]

    async def export_icon_tags(self):
        rows = await self._pool.fetch(
            f"""SELECT icon_tags.icon_id, icon_tags.tag_id
                FROM icon_tags
                JOIN icons ON icons.id = icon_tags.icon_id AND {ICON_EXPORT_THRESHOLD_SQL}
                """)
        return [dict(r) for r in rows]

    async def export_saint_tags(self):
        rows = await self._pool.fetch(
            f"""SELECT saint_tags.saint_id, saint_tags.tag_id
                FROM saint_tags
                JOIN saints ON saints.id = saint_tags.saint_id AND {SAINT_EXPORT_THRESHOLD_SQL}
                """)
        return [dict(r) for r in rows]
