"""Icon & Saints ingestion pipeline.

Mirrors the wiki ``Scraper`` in spirit: pull records from each enabled source,
run them through the license gate, normalize, and persist. The crucial
difference is the hard licensing constraint — an icon only reaches
``crawl_status = 'approved'`` (and only then is its image materialized to disk)
if the gate, or a human override, positively clears it. Quarantined/rejected
records are still stored for audit but carry no servable image.

Flow per source:
    upsert source row → (re-flag approvals if base_license changed) →
    for each record, three separate decisions:
        license: every run (manual override, else policy, else gate)
        image:   fetched only if approved and missing, expired, or forced
        saint:   linked when the icon is new; icons without a link are retried
                 at the end of the run
        store the icon if anything changed (idempotent by source + uri)
        if newly approved AND the saint already has followers:
            write a one-off new_icon_added event (picked up by the notify job)

All HTTP goes through :class:`~http_client.Http`.
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
import time
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import urlparse

from config import Config, select_policy
from content_store import ContentStore, TooLarge
from http_client import Http, HttpError
from icon_sources import RawRecord, build_adapters
from license_gate import APPROVED, GateResult, LicenseGate, QUARANTINED, REJECTED, Source
from saint_sources import resolve_qid
from storage import IconRow, Storage, StoredIcon

log = logging.getLogger("ortho_scraper.icon_pipeline")

# Why an approved icon has no image, and so isn't served.
IMAGE_UNAVAILABLE = "image_unavailable"    # failed for now; tried again next run
IMAGE_UNUSABLE = "image_unusable"          # gone, refused or too large; waits until due

# ponytail: names looked up again per run, picked at random so all get a turn.
# Raise it if unlinked icons pile up faster than that.
MAX_LINK_RETRIES = 200


@dataclass
class IconRunStats:
    started: float = field(default_factory=time.monotonic)
    seen: int = 0
    recrawl_skipped: int = 0     # nothing new: no download, no write
    by_status: Counter = field(default_factory=Counter)
    approved_new: int = 0
    unresolved: int = 0          # image kept, saint-link left for review (no clean QID)
    image_downloaded: int = 0
    image_deduped: int = 0       # byte-identical on disk, or 304 Not Modified
    image_skipped: int = 0
    image_failed: int = 0
    events: int = 0
    saints: int = 0

    def elapsed(self) -> float:
        return time.monotonic() - self.started


class IconPipeline:
    def __init__(self, config: Config, db: Storage, http: Http,
                 source_http: Dict[str, Http]):
        """``source_http`` has one client per source, so a tight budget doesn't
        throttle the others; ``http`` is for shared calls (Wikidata)."""
        self._cfg = config.icons
        self._policies = config.license_policies
        self._db = db
        self._gate = LicenseGate()
        self._store = ContentStore(self._cfg.download_dir, self._cfg.max_file_size)
        self._http = http
        self._source_http = source_http
        self._saint_cache: Dict[str, int] = {}
        self._unlinked: Dict[str, List[int]] = {}        # saint name -> stored icon ids
        self._pending: set = set()                       # in-flight fan-out tasks
        self._stats = IconRunStats()

    async def run(self) -> None:
        icfg = self._cfg
        if not icfg.enabled:
            log.warning("icons.enabled is false; nothing to ingest.")
            return

        self._stats = IconRunStats()
        log.info("=" * 64)
        log.info("Icon ingest starting | %d source(s) enabled", len(icfg.enabled_sources()))
        for s in icfg.enabled_sources():
            log.info("  %-10s | %s", s.name, _describe_query(s))
        if not icfg.enabled_sources():
            log.info("  (no sources enabled)")
        log.info("=" * 64)

        # Seed source rows; a changed base_license invalidates cached approvals.
        source_objs: Dict[str, Source] = {}
        source_ids: Dict[str, int] = {}
        for sc in icfg.sources.values():
            state = await self._db.upsert_source(
                sc.name, sc.base_license, sc.attribution_template,
                sc.requires_per_item_check, sc.notes)
            source_ids[sc.name] = state.source_id
            source_objs[sc.name] = Source(
                name=sc.name, base_license=sc.base_license,
                attribution_template=sc.attribution_template,
                requires_per_item_check=sc.requires_per_item_check,
                allowed_licenses=set(sc.allowed_licenses), notes=sc.notes)
            if state.base_license_changed:
                n = await self._db.reflag_icons_for_source(state.source_id)
                log.warning("Source %r base_license changed -> re-flagged %d approved "
                            "icon(s) to pending_license_check.", sc.name, n)

        adapters = build_adapters(icfg.sources, self._source_http)
        if not adapters:
            log.warning("No enabled icon sources; nothing to ingest.")
            return

        for adapter in adapters:
            try:
                await self._ingest(adapter, source_objs[adapter.name],
                                   source_ids[adapter.name])
            except HttpError as exc:      # one source being down must not stop the rest
                log.warning("Source %r stopped early: %s", adapter.name, exc)

        await self._retry_links()

        # Drain in-flight new_icon_added fan-out tasks before we summarize/return,
        # so none are cancelled at shutdown and their exceptions surface.
        if self._pending:
            await asyncio.gather(*self._pending, return_exceptions=True)

        self._log_summary()

    async def _ingest(self, adapter, source: Source, source_id: int) -> None:
        log.info("Source %r: ingesting...", adapter.name)
        n = 0
        async for record in adapter.records():
            n += 1
            self._stats.seen += 1

            prior = await self._db.get_icon(source_id, record.uri)
            result = await self._decide(source, record)
            row = IconRow(
                source_id=source_id,
                uri=record.uri,
                title=record.title,
                crawl_status=result.status,
                license=result.license or "",
                attribution=result.attribution or "",
                source_record_id=record.source_record_id,
                description=record.description,
                quarantine_reason=result.reason,
                last_crawled=prior.row.last_crawled if prior else None,
            )
            if result.status == APPROVED:
                row = await self._with_image(row, record, prior)

            name = (record.saint_name or "").strip()
            if prior and not prior.linked and name and row.crawl_status == APPROVED:
                self._unlinked.setdefault(name, []).append(prior.icon_id)
            if prior and row == prior.row:
                self._stats.recrawl_skipped += 1
                continue

            saint_id = None if prior else await self._resolve_saint(record)
            res = await self._db.store_icon(row)
            # Link the auto-resolved saint (0 or 1) BEFORE fan-out so the task
            # reads a committed icon_saints row (the "committed first" constraint).
            if saint_id is not None:
                await self._db.link_icon_saint(res.icon_id, saint_id)
            self._stats.by_status[row.crawl_status] += 1
            if res.newly_approved:
                self._stats.approved_new += 1
                self._spawn_fanout(res.icon_id)
            log.info("[%s %d] %-12s %s", adapter.name, n, row.crawl_status, record.title)
        log.info("Source %r: processed %d record(s).", adapter.name, n)

    async def _retry_links(self) -> None:
        """Link stored icons whose saint wasn't there yet when they came in."""
        names = random.sample(sorted(self._unlinked),
                              min(len(self._unlinked), MAX_LINK_RETRIES))
        for name in names:
            saint_id = await self._saint_for(name)
            if saint_id is not None:
                for icon_id in self._unlinked[name]:
                    await self._db.link_icon_saint(icon_id, saint_id)
        if names:
            log.info("Retried saint links for %d of %d name(s) without one.",
                     len(names), len(self._unlinked))

    def _is_due(self, prior: Optional[StoredIcon]) -> bool:
        """True if the image should be fetched whatever we have.

        recrawl_after == 0 → never on its own (only new icons, or on demand).
        """
        if prior is None or self._cfg.force_recrawl:
            return True
        after, last = self._cfg.recrawl_after, prior.row.last_crawled
        if not after:
            return False
        return last is None or datetime.now(timezone.utc) >= last + after

    async def _decide(self, source: Source, record: RawRecord) -> GateResult:
        """Precedence: per-record override > per-type policy > automated gate."""
        override = await self._db.get_license_override(source.name, record.source_record_id)
        if override:
            if override.get("decision") == "approved":
                # Attribution is mandatory even for manual approvals.
                attribution = (override.get("attribution")
                               or f"Reviewed/approved by {override.get('reviewer') or 'staff'}")
                return GateResult(status=APPROVED,
                                  license=override.get("license") or source.base_license,
                                  attribution=attribution, reason="manual_override")
            return GateResult(status=REJECTED,
                              reason=f"manual_override:{override.get('reason') or 'rejected'}")
        policy = select_policy(self._policies, "icon", source.name, None)
        if policy:
            if policy.decision == "approved":
                lic = policy.license or source.base_license
                # Attribution stays mandatory: synthesize one if the policy omits it.
                attribution = policy.attribution or f"{source.name} ({lic})"
                return GateResult(status=APPROVED, license=lic,
                                  attribution=attribution, reason="policy_override")
            return GateResult(status=REJECTED, reason="policy_override")
        return self._gate.evaluate(source, record)

    async def _resolve_saint(self, record: RawRecord) -> Optional[int]:
        """Resolve a record's (low-trust) saint label to a QID and link on a clean
        hit only; otherwise keep the image but leave the link for review (Q13)."""
        name = (record.saint_name or "").strip()
        return await self._saint_for(name) if name else None

    async def _saint_for(self, name: str) -> Optional[int]:
        if name in self._saint_cache:            # None is a valid cached result
            return self._saint_cache[name]
        qid = None
        try:
            qid = await resolve_qid(name, self._http)
        except Exception as exc:  # noqa: BLE001 - a resolver hiccup must not kill ingest
            log.debug("QID resolve failed for %r: %s", name, exc)
        # Link to an *existing* (Wikipedia-seeded) saint only — image producers
        # never seed saints. No QID, or a QID we haven't seeded -> needs-review
        # (the image is still stored and servable; only the link waits).
        saint_id = await self._db.get_saint_id_by_qid(qid) if qid else None
        if saint_id is not None:
            self._stats.saints += 1
        else:
            self._stats.unresolved += 1
        self._saint_cache[name] = saint_id
        return saint_id

    def _spawn_fanout(self, icon_id: int) -> None:
        """Offload new_icon_added fan-out to a background task (not an OS thread —
        the DB driver is async). Hold a ref so it isn't GC'd; run() gathers them."""
        task = asyncio.create_task(self._fan_out_events(icon_id))
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    async def _fan_out_events(self, icon_id: int) -> None:
        """Write a new_icon_added event for every linked saint that has followers.

        An icon may depict several saints (m2m); each followed saint gets an
        event. The notify job's once-per-user-per-day dedup keeps a user who
        follows two of them from being pinged twice for the same day.
        """
        try:
            saint_ids = await self._db.linked_saints(icon_id)
            # UTC to match notifications_sent timestamps, so the notify job's
            # same-day dedup compares like with like.
            today = datetime.now(timezone.utc).date().isoformat()
            for saint_id in saint_ids:
                if await self._db.count_followers("saint", saint_id) <= 0:
                    continue
                event_id = await self._db.record_event(
                    "saint", saint_id, "new_icon_added", today)
                if event_id is not None:
                    self._stats.events += 1
                    log.info("new_icon_added event for saint %d (icon %d).",
                             saint_id, icon_id)
        except Exception as exc:  # noqa: BLE001 - a fan-out hiccup must not kill the run
            log.warning("new_icon_added fan-out failed for icon %d: %s", icon_id, exc)

    async def _with_image(self, row: IconRow, record: RawRecord,
                          prior: Optional[StoredIcon]) -> IconRow:
        """An approved row completed with its image: the one we have, or a fresh one
        when it's due or missing.

        A failed refresh keeps the image we have. Without any image the row is
        quarantined: it is useless and could leak a hotlink.
        """
        old = prior.row if prior else None
        have = bool(old and old.local_path and await asyncio.to_thread(
            os.path.exists, old.local_path))
        if have:
            row = replace(row, local_path=old.local_path, sha1=old.sha1, etag=old.etag)
        missing = replace(row, crawl_status=QUARANTINED, license="", attribution="")
        now = datetime.now(timezone.utc)

        if not self._is_due(prior):
            if have:
                if (row.license, row.attribution, row.title) != (
                        old.license, old.attribution, old.title):
                    await self._store.describe(row.local_path, _sidecar(record, row))
                return row
            if old.quarantine_reason == IMAGE_UNUSABLE:
                return replace(missing, quarantine_reason=IMAGE_UNUSABLE)

        try:
            if record.local_source_path:
                data = await asyncio.to_thread(Path(record.local_source_path).read_bytes)
                ext, etag = os.path.splitext(record.local_source_path)[1].lower(), None
            elif record.image_url:
                http = self._source_http.get(record.source, self._http)
                got = await http.get_bytes(record.image_url, row.etag)
                data, etag = got.data, got.etag
                ext = os.path.splitext(urlparse(record.image_url).path)[1].lower() or ".img"
            else:
                return replace(missing, quarantine_reason=IMAGE_UNUSABLE, last_crawled=now)
        except (HttpError, OSError) as exc:   # one bad image shouldn't kill the run
            log.warning("Failed to fetch image for %r: %s", record.title, exc)
            self._stats.image_failed += 1
            if isinstance(exc, HttpError) and not exc.transient:
                return (replace(row, last_crawled=now) if have else
                        replace(missing, quarantine_reason=IMAGE_UNUSABLE, last_crawled=now))
            return row if have else replace(missing, quarantine_reason=IMAGE_UNAVAILABLE)

        if data is None:                      # 304 Not Modified — unchanged
            self._stats.image_deduped += 1
            await self._store.describe(row.local_path, _sidecar(record, row))
            return replace(row, last_crawled=now)
        try:
            stored = await self._store.put(data, ext, _sidecar(record, row))
        except TooLarge as exc:
            log.debug("Skipping oversize icon image %r (%s).", record.title, exc)
            self._stats.image_skipped += 1
            return (replace(row, last_crawled=now) if have else
                    replace(missing, quarantine_reason=IMAGE_UNUSABLE, last_crawled=now))
        if stored.new:
            self._stats.image_downloaded += 1
        else:
            self._stats.image_deduped += 1
        return replace(row, local_path=stored.path, sha1=stored.sha1, etag=etag,
                       last_crawled=now)

    def _log_summary(self) -> None:
        s = self._stats
        st = s.by_status
        log.info("=" * 64)
        log.info("Icon ingest complete in %.1fs", s.elapsed())
        log.info("  Records   : %d seen | %d unchanged", s.seen,
                 s.recrawl_skipped)
        log.info("  Verdicts  : %d approved, %d quarantined, %d rejected, %d pending",
                 st.get(APPROVED, 0), st.get(QUARANTINED, 0), st.get(REJECTED, 0),
                 st.get("pending_license_check", 0))
        log.info("  Approvals : %d newly approved | %d saints linked | %d links unresolved",
                 s.approved_new, s.saints, s.unresolved)
        log.info("  Images    : %d downloaded, %d already-on-disk, %d skipped, %d failed",
                 s.image_downloaded, s.image_deduped, s.image_skipped, s.image_failed)
        log.info("  Events    : %d new_icon_added written", s.events)
        log.info("=" * 64)


def _sidecar(record: RawRecord, row: IconRow) -> dict:
    """The credit and license facts kept beside an icon's image."""
    return {
        "title": record.title,
        "source": record.source,
        "source_record_id": record.source_record_id,
        "saint": record.saint_name,
        "license": row.license,
        "attribution": row.attribution,
        "crawl_status": row.crawl_status,
        "image_origin": record.image_url or record.local_source_path,
        "captured_at": datetime.now(timezone.utc).isoformat(),
    }


def _describe_query(s) -> str:
    """One-line summary of what a source will query, for the startup banner."""
    if s.name == "met_api":
        return f"queries={s.queries or ['icon']} (max {s.max_objects} objects)"
    if s.name == "wikimedia":
        return f"search_terms={s.search_terms or ['Orthodox icon']} (max {s.max_files} files)"
    if s.name == "wikipedia":
        cat = s.category or 'Category:Eastern Orthodox icons'
        return f"category={cat!r} depth={s.subcat_depth} (max {s.max_files})"
    if s.name == "wikiart":
        key = "set" if s.api_key else "MISSING — will skip"
        return f"queries={s.queries or ['icon']} (max {s.max_objects}); api_key {key}"
    if s.name == "iconsaint":
        return f"dataset_path={s.dataset_path or '(unset — will skip)'}"
    if s.name == "openverse":
        return f"queries={s.queries or ['Byzantine icon']} (max {s.max_objects} objects)"
    return ""
