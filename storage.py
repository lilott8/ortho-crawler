"""Storage abstraction with pluggable backends.

The scraper talks to a backend-agnostic :class:`Storage` interface. Which
concrete backend is used (PostgreSQL or SQLite) is decided by
``database.backend`` in the config file.
"""

from __future__ import annotations

import abc
import json
import os
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, Iterable, List, Optional, Tuple

from config import DatabaseConfig
from mediawiki import PageContent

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


@dataclass
class IconStoreResult:
    icon_id: int
    newly_approved: bool             # reached 'approved' for the first time


class Storage(abc.ABC):
    """Interface every storage backend implements."""

    @abc.abstractmethod
    async def close(self) -> None: ...

    @abc.abstractmethod
    async def apply_schema(self) -> None: ...

    @abc.abstractmethod
    async def get_crawl_state(self, pageids: Iterable[int]) -> Dict[int, dict]:
        """Return {pageid: {"revid", "last_crawled"}} for pages already on file.

        Drives the change-detection crawl decision: a page is re-crawled only if
        never crawled, or its current lastrevid differs from the stored revid.
        """

    @abc.abstractmethod
    async def mark_seen(self, members: List[dict]) -> None:
        """Upsert minimal rows and bump last_seen / categories for seen pages."""

    @abc.abstractmethod
    async def store_page(self, page: PageContent, categories: List[str],
                         media_paths: List[str]) -> None:
        """Persist freshly crawled content + downloaded media paths; stamp last_crawled."""

    @abc.abstractmethod
    async def get_unseen_active(self, run_started: datetime) -> List[int]:
        """Return pageids of active rows not observed since ``run_started``.

        These are candidates that disappeared from the configured categories
        this run; the caller decides which are truly deleted.
        """

    @abc.abstractmethod
    async def mark_removed(self, pageids: List[int], when: datetime) -> None:
        """Soft-delete: stamp removed_at so the pages are excluded from crawls."""

    @abc.abstractmethod
    async def store_media(self, record: MediaRecord) -> None:
        """Upsert a media file's metadata + redistribution level (no bytes)."""

    # --- Icon & Saints data layer -------------------------------------------

    @abc.abstractmethod
    async def upsert_source(self, name: str, base_license: str,
                            attribution_template: Optional[str],
                            requires_per_item_check: bool,
                            notes: Optional[str] = None) -> SourceState:
        """Insert or update a source row; report whether base_license changed.

        A changed base_license invalidates cached approvals (gate rule 3); the
        caller re-flags that source's icons via :meth:`reflag_icons_for_source`.
        """

    @abc.abstractmethod
    async def reflag_icons_for_source(self, source_id: int) -> int:
        """Reset approved icons of a source to pending_license_check; return count."""

    @abc.abstractmethod
    async def upsert_saint(self, canonical_name: str,
                           alt_names: Optional[List[str]] = None) -> int:
        """Resolve a saint by canonical_name, creating it if needed; return its id."""

    @abc.abstractmethod
    async def get_saint_id_by_qid(self, qid: str) -> Optional[int]:
        """Existing saint id for this QID, or None — **never creates**. Image
        producers link to already-seeded saints only (enrichment never seeds)."""

    @abc.abstractmethod
    async def get_license_override(self, source_name: str,
                                   source_record_id: str) -> Optional[dict]:
        """Return a human override row for this record, or None.

        Shape: {decision, license, attribution, reviewer, reason}. Applied by the
        pipeline around the automated gate so manual decisions stay separate.
        """

    @abc.abstractmethod
    async def store_icon(self, row: IconRow) -> IconStoreResult:
        """Upsert an icon (idempotent by ``(source_id, uri)``, last-write-wins).

        Stamps ``last_crawled`` to now. Returns the row id and whether it reached
        'approved' for the first time (drives new_icon_added events).
        """

    @abc.abstractmethod
    async def get_icon_recrawl_state(self, source_id: int,
                                     uri: str) -> Optional[dict]:
        """Recrawl state for an icon, or None if not yet stored.

        Shape: {last_crawled (datetime|None), etag, sha1, local_path}. Drives the
        recrawl-skip decision (now < last_crawled + recrawl_after) and the
        conditional GET (If-None-Match on the stored etag).
        """

    @abc.abstractmethod
    async def bump_icon_crawled(self, source_id: int, uri: str,
                                etag: Optional[str] = None) -> None:
        """Stamp ``last_crawled`` = now (and etag if given) without rewriting the
        row — the 304 Not Modified path of a conditional recrawl."""

    @abc.abstractmethod
    async def link_icon_saint(self, icon_id: int, saint_id: int) -> None:
        """Link an icon to a saint (idempotent). Many-to-many; an icon may have
        several saints and a saint many icons."""

    @abc.abstractmethod
    async def linked_saints(self, icon_id: int) -> List[int]:
        """Saint ids linked to an icon (for new_icon_added fan-out)."""

    @abc.abstractmethod
    async def link_icon_tags(self, icon_id: int, names: List[str]) -> None:
        """Upsert tags by name and link them to an icon (idempotent)."""

    @abc.abstractmethod
    async def link_saint_tags(self, saint_id: int, names: List[str]) -> None:
        """Upsert tags by name and link them to a saint (idempotent)."""

    @abc.abstractmethod
    async def count_followers(self, target_type: str, target_id: int) -> int:
        """Number of users following a saint/icon (for new_icon_added gating)."""

    @abc.abstractmethod
    async def record_event(self, target_type: str, target_id: int,
                           event_type: str, event_date: Optional[str]) -> Optional[int]:
        """Insert an event; return its id, or None if it already existed."""

    @abc.abstractmethod
    async def sync_recurring_events(self) -> int:
        """Materialize feast_day/veneration_day events from saints/icons.

        Idempotent; returns the number of newly created events. Lets the
        notification job fire as soon as feast/veneration dates get populated.
        """

    @abc.abstractmethod
    async def due_recurring_events(self, today_md: str) -> List[dict]:
        """Recurring events (feast/nameday/veneration) whose MM-DD is today."""

    @abc.abstractmethod
    async def due_new_icon_events(self, today_date: str) -> List[dict]:
        """one-off new_icon_added events created today (YYYY-MM-DD)."""

    @abc.abstractmethod
    async def get_followers(self, target_type: str, target_id: int) -> List[int]:
        """User ids following a target."""

    @abc.abstractmethod
    async def already_notified(self, user_id: int, event_id: int, day: str) -> bool:
        """True if this user was already notified of this event on ``day`` (YYYY-MM-DD)."""

    @abc.abstractmethod
    async def record_notification(self, user_id: int, event_id: int) -> None:
        """Persist that a notification was dispatched."""

    # --- Saint claims ledger (additive multi-source merge) ------------------

    @abc.abstractmethod
    async def upsert_saint_by_qid(self, qid: str, display_name: str) -> int:
        """Resolve a saint by Wikidata QID, creating it if needed; return its id.

        If a name-only saint (qid IS NULL) already exists under ``display_name``,
        it is adopted by backfilling the qid (the migration/merge path) rather
        than creating a duplicate.
        """

    @abc.abstractmethod
    async def set_claims(self, saint_id: int, field: str, values: List[str],
                         source_id: int, weight: int,
                         license: Optional[str], attribution: Optional[str]) -> None:
        """Replace this source's entire contribution to (saint, field).

        Deletes the source's prior rows for the field, then inserts one row per
        value — so a re-ingest correctly handles updated *and* removed values, for
        scalar (one value) and multi-valued (many) fields alike. ``license=None``
        stores rows for audit but leaves them un-servable for non-fact fields.
        """

    async def add_claim(self, saint_id: int, field: str, value: str,
                        source_id: int, weight: int,
                        license: Optional[str], attribution: Optional[str]) -> None:
        """Convenience for a single-valued claim — a 1-element :meth:`set_claims`."""
        await self.set_claims(saint_id, field, [value], source_id, weight,
                              license, attribution)

    @abc.abstractmethod
    async def suppress_claim_values(self, saint_id: int, field: str,
                                    values: List[str], keep_source_id: int) -> None:
        """Delete matching (saint, field, value) claims from every source except
        ``keep_source_id``.

        The curated-correction escape hatch for a multi-valued field: unlike
        :meth:`set_claims` (which only replaces *one* source's contribution),
        this reaches into other sources' claims to drop a specific wrong value
        (e.g. a bad Wikidata feast day) that the union reducer would otherwise
        keep forever.
        """

    @abc.abstractmethod
    async def recompute_saint(self, saint_id: int) -> None:
        """Fold this saint's claims into the materialized saints.* columns.

        Idempotent; re-runnable any time a claim/weight/license changes. Only
        license-cleared claims (or fact fields) win a servable slot.
        """

    @abc.abstractmethod
    async def saint_bio_coverage(self) -> Tuple[int, int]:
        """(total saints, saints with a servable bio) — coverage at a glance."""

    @abc.abstractmethod
    async def coverage(self) -> Dict[str, int]:
        """Cross-pipeline visibility counts for the `--mode stats` report.

        Keys: saints_total, saints_with_bio, saints_with_feast,
        saints_needs_review, icons_total, icons_approved, icons_linked,
        icons_orphan, claims_total.
        """

    @abc.abstractmethod
    async def all_saint_names(self) -> List[dict]:
        """Rows of {id, canonical_name, alt_names, qid, feast_day} for building
        name and QID indexes (OrthodoxWiki enrichment matches crawled pages by
        name, then QID; the calendar ingest matches commemoration strings)."""

    @abc.abstractmethod
    async def feast_day_claims(self) -> List[dict]:
        """Every feast_day claim as {saint_id, canonical_name, source, value}.

        The materialized ``saints.feast_day`` array is a union with the
        contributing source folded away, so this is the only way to see *which*
        source claimed a date — needed to spot orthocal/Wikidata divergence and
        to tell orthocal-created saints from the Wikipedia spine.
        """

    @abc.abstractmethod
    async def merge_saint_by_name(self, canonical_name: str, winner_id: int) -> bool:
        """Merge the saint stored under ``canonical_name`` into ``winner_id``.

        Repoints ``follows``/``icon_saints``/``saint_tags`` at the winner (deduped
        — the loser and winner may share rows), drops the loser's claims, then
        deletes the loser. Returns False when there is nothing to merge.

        ``follows.target_id`` is a bare integer with no foreign key (it's
        polymorphic over saints and icons), so deleting a followed saint would
        otherwise leave an orphan that ``notifications.py`` silently stops
        matching — no error, just a user who quietly stops being notified.
        Repointing is the whole reason this is one atomic method and not a
        delete.
        """

    @abc.abstractmethod
    async def fetch_saint_candidate_pages(self) -> List[dict]:
        """Active main-namespace crawled pages with content, as
        {title, content, attribution} — bio-claim candidates for enrichment."""

    @abc.abstractmethod
    async def needs_review_saints(self, limit: int) -> List[str]:
        """Up to ``limit`` canonical names of needs-review saints (qid IS NULL),
        for the `--mode review` worklist."""

    # --- Android export (flattened, licensing-filtered) ----------------------

    @abc.abstractmethod
    async def export_saints(self) -> List[dict]:
        """Saints passing the export threshold: {id, canonical_name, qid,
        description, alt_names, feast_day, bio_text, bio_license}.

        Threshold: ``qid`` resolved and at least one servable field. Per-row,
        ``bio_text`` is already nulled out when ``bio_license IS NULL`` — never
        leak withheld prose past this method.
        """

    @abc.abstractmethod
    async def export_icons(self) -> List[dict]:
        """Approved icons: {id, title, description, license, attribution,
        local_path}. Threshold: ``crawl_status = 'approved'``."""

    @abc.abstractmethod
    async def export_tags(self) -> List[dict]:
        """The full tag vocabulary: {id, name}."""

    @abc.abstractmethod
    async def export_icon_saints(self) -> List[dict]:
        """{icon_id, saint_id} links where both sides pass their export
        threshold (no dangling references in the flattened output)."""

    @abc.abstractmethod
    async def export_icon_tags(self) -> List[dict]:
        """{icon_id, tag_id} links for exported icons only."""

    @abc.abstractmethod
    async def export_saint_tags(self) -> List[dict]:
        """{saint_id, tag_id} links for exported saints only."""


# Fact fields are core data with no licensing contract: a feast date, a short
# name, or a CC0 Wikidata description can't be license-encumbered, so they are
# servable without a cleared license. (Prose like `bio` is the opposite contract.)
FACT_FIELDS = frozenset({"feast_day", "alt_names", "description"})

# Fields whose reducer keeps the whole weight-ordered set (union) instead of one
# winner. Their value column holds a JSON array.
MULTI_VALUED_FIELDS = frozenset({"alt_names", "feast_day"})

# How a field maps onto saints.* columns: field -> (value_col,
# source_col_or_None, license_col_or_None). Multi-valued fields use value_col
# only (their array carries no single source/license).
_SAINT_FIELD_COLUMNS = {
    "bio": ("bio_text", "bio_source_id", "bio_license"),
    "feast_day": ("feast_day", None, None),
    "alt_names": ("alt_names", None, None),
    "description": ("description", None, None),
}

# Weight for human corrections (the `curated` source). Far above any producer so
# an explicit operator decision always wins the reducer.
CURATED_WEIGHT = 1_000_000

# Android export thresholds (docs/cli-export-prd.md). Plain SQL, portable across
# both backends, so it's defined once here instead of duplicated per backend.
# Table-qualified: the m2m export queries join saints against icons, which also
# has a `description` column, so a bare column name would be ambiguous there.
# The identity clause is `qid OR feast_day`, not `qid` alone: we ship a saint if
# we know *who* they are or *when* they are commemorated. Orthocal supplies ~1600
# commemorations that Wikidata has no item for (automated QID resolution was
# measured and rejected — docs/orthocal-calendar-prd.md); gating on `qid` alone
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


def reduce_claims(claims: Iterable[dict]) -> Dict[str, List[dict]]:
    """Per-field reducer: the servable claims for each field, weight-desc.

    Drops uncleared non-fact claims (fail closed). Returns a list per field so a
    scalar field's winner is ``[0]`` and a multi-valued field keeps the whole
    ordered set. Sort is stable, so equal-weight claims keep ingest order.
    """
    by_field: Dict[str, List[dict]] = {}
    for c in claims:
        field = c["field"]
        servable = field in FACT_FIELDS or bool(c.get("license"))
        if not servable:
            continue
        by_field.setdefault(field, []).append(c)
    for field, cs in by_field.items():
        cs.sort(key=lambda c: c["weight"], reverse=True)
    return by_field


def managed_saint_columns() -> List[str]:
    """Every saints.* column the reducer owns — reset these before writing winners
    so a withdrawn/withheld claim clears its slot (fail-closed)."""
    cols: List[str] = []
    for value_col, source_col, license_col in _SAINT_FIELD_COLUMNS.values():
        cols += [c for c in (value_col, source_col, license_col) if c]
    return cols


def materialized_saint_columns(reduced: Dict[str, List[dict]]) -> Dict[str, object]:
    """Translate reducer output into a {saints_column: value} update map.

    Scalar fields take the top claim; multi-valued fields union their values in
    weight order (dedup, order-preserving) into a JSON array.
    """
    cols: Dict[str, object] = {}
    for field, claim_list in reduced.items():
        mapping = _SAINT_FIELD_COLUMNS.get(field)
        if not mapping or not claim_list:
            continue  # unknown field has no materialized home yet
        value_col, source_col, license_col = mapping
        if field in MULTI_VALUED_FIELDS:
            seen, ordered = set(), []
            for c in claim_list:                      # already weight-desc
                if c["value"] not in seen:
                    seen.add(c["value"])
                    ordered.append(c["value"])
            cols[value_col] = json.dumps(ordered)
        else:
            top = claim_list[0]
            cols[value_col] = top["value"]
            if source_col:
                cols[source_col] = top["source_id"]
            if license_col:
                cols[license_col] = top.get("license")
    return cols


def _schema_path(name: str) -> str:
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
    """Construct and connect the storage backend named in the config."""
    backend = cfg.backend.lower()
    if backend == "postgres":
        from storage_postgres import PostgresStorage
        return await PostgresStorage.connect(cfg)
    if backend == "sqlite":
        from storage_sqlite import SqliteStorage
        return await SqliteStorage.connect(cfg)
    raise ValueError(
        f"Unknown database.backend {cfg.backend!r}; expected 'postgres' or 'sqlite'."
    )
