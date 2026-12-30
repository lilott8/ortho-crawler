"""The saint ledger: what each source claims about a saint, and what we serve.

Sources only ever add claims, through :meth:`SaintLedger.contribute`. In the same
transaction the ledger re-applies the operator's feast corrections and rebuilds
the served ``saints.*`` columns, so no caller has to remember an order and no
later source can undo a correction.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from config import Corrections
from db_driver import Queries
from storage import Storage

log = logging.getLogger("ortho_scraper.saint_ledger")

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


@dataclass(frozen=True)
class Claim:
    """One source's whole statement on a field. ``license=None`` stores it for
    audit, but only fact fields are served without one."""
    values: Sequence[str]
    license: Optional[str] = None
    attribution: Optional[str] = None


class SaintLedger:
    def __init__(self, db: Storage, corrections: Optional[Corrections] = None):
        self._db = db
        self._corrections = corrections or Corrections()
        self._curated_id: Optional[int] = None

    async def contribute(self, saint_id: int, source_id: int, weight: int,
                         **claims: Claim) -> None:
        """Replace what a source says about the named fields; other fields keep
        what it said before. ``Claim([])`` withdraws a field."""
        unknown = set(claims) - set(_SAINT_FIELD_COLUMNS)
        if unknown:
            raise ValueError(f"unknown saint field(s): {', '.join(sorted(unknown))}")
        curated = await self._curated_source()
        async with self._db.driver.transaction() as q:
            for field, claim in claims.items():
                await _replace(q, saint_id, field, source_id, weight, claim)
            await self._settle(q, saint_id, curated)

    async def apply_corrections(self) -> Tuple[int, int]:
        """Settle every saint that has a feast correction, for corrections added
        since its sources last ran. Returns (applied, total)."""
        qids = sorted(set(self._corrections.feast) | set(self._corrections.feast_remove))
        curated = await self._curated_source()
        applied = 0
        for qid in qids:
            saint_id = await self._db.get_saint_id_by_qid(qid)
            if saint_id is None:
                log.warning("feast correction for QID %s skipped — no such seeded saint.", qid)
                continue
            async with self._db.driver.transaction() as q:
                await self._settle(q, saint_id, curated)
            applied += 1
        return applied, len(qids)

    async def merge(self, canonical_name: str, winner_id: int) -> bool:
        """Merge the saint stored under ``canonical_name`` into ``winner_id``.

        Repoints ``follows``/``icon_saints``/``saint_tags`` at the winner (deduped
        — the loser and winner may share rows), drops the loser's claims and
        events, then deletes the loser. Returns False when there is nothing to
        merge.

        ``follows.target_id`` is a bare integer with no foreign key (it's
        polymorphic over saints and icons), so deleting a followed saint would
        otherwise leave an orphan that ``notifications.py`` silently stops
        matching — no error, just a user who quietly stops being notified.
        """
        async with self._db.driver.transaction() as q:
            loser = await q.fetchval(
                "SELECT id FROM saints WHERE canonical_name = $1", canonical_name)
            if loser is None or loser == winner_id:
                return False
            # Repoint the rows the winner doesn't already have, then drop the
            # leftovers — an UPDATE alone would collide with the winner's own
            # rows on each table's primary key.
            await q.execute(
                """UPDATE follows SET target_id = $1
                   WHERE target_type = 'saint' AND target_id = $2
                     AND NOT EXISTS (
                         SELECT 1 FROM follows f WHERE f.user_id = follows.user_id
                           AND f.target_type = 'saint' AND f.target_id = $1)""",
                winner_id, loser)
            await q.execute(
                "DELETE FROM follows WHERE target_type = 'saint' AND target_id = $1", loser)
            for table, other in (("icon_saints", "icon_id"), ("saint_tags", "tag_id")):
                await q.execute(
                    f"""UPDATE {table} SET saint_id = $1 WHERE saint_id = $2
                          AND NOT EXISTS (
                              SELECT 1 FROM {table} x
                               WHERE x.{other} = {table}.{other} AND x.saint_id = $1)""",
                    winner_id, loser)
                await q.execute(f"DELETE FROM {table} WHERE saint_id = $1", loser)
            # The loser's claims are the calendar ingest's own, about to be
            # rewritten against the winner — dropping beats migrating into a
            # UNIQUE(saint_id, field, source_id, value) collision.
            await q.execute("DELETE FROM saint_claims WHERE saint_id = $1", loser)
            # The sent log refers to events, so it goes first. It only guards
            # against notifying twice on one day.
            await q.execute(
                """DELETE FROM notifications_sent WHERE event_id IN (
                       SELECT id FROM events WHERE target_type = 'saint' AND target_id = $1)""",
                loser)
            await q.execute(
                "DELETE FROM events WHERE target_type = 'saint' AND target_id = $1", loser)
            await q.execute("DELETE FROM saints WHERE id = $1", loser)
            return True

    async def _curated_source(self) -> int:
        if self._curated_id is None:
            state = await self._db.upsert_source(
                name="curated", base_license="curated", attribution_template=None,
                requires_per_item_check=False, notes="Operator corrections (config).")
            self._curated_id = state.source_id
        return self._curated_id

    async def _settle(self, q: Queries, saint_id: int, curated: int) -> None:
        """Re-apply corrections, then rebuild the served columns from the claims."""
        qid = await q.fetchval("SELECT qid FROM saints WHERE id = $1", saint_id)
        await _replace(q, saint_id, "feast_day", curated, CURATED_WEIGHT,
                       Claim(self._corrections.feast.get(qid, ())))
        # feast_day is a union, so a wrong date from another source has to go.
        for day in self._corrections.feast_remove.get(qid, ()):
            await q.execute(
                """DELETE FROM saint_claims WHERE saint_id = $1 AND field = 'feast_day'
                     AND value = $2 AND source_id <> $3""", saint_id, day, curated)
        claims = await q.fetch(
            """SELECT field, value, source_id, weight, license, attribution
               FROM saint_claims WHERE saint_id = $1 ORDER BY id""", saint_id)
        # Reset every managed column, then apply winners: a claim that lost its
        # license (or vanished) must clear its slot — fail closed.
        cols = {c: None for c in managed_saint_columns()}
        cols.update(materialized_saint_columns(reduce_claims(claims)))
        sets = ", ".join(f"{c} = ${i}" for i, c in enumerate(cols, 2))
        await q.execute(f"UPDATE saints SET {sets} WHERE id = $1", saint_id, *cols.values())


async def _replace(q: Queries, saint_id: int, field: str, source_id: int, weight: int,
                   claim: Claim) -> None:
    await q.execute(
        "DELETE FROM saint_claims WHERE saint_id = $1 AND field = $2 AND source_id = $3",
        saint_id, field, source_id)
    now = datetime.now(timezone.utc)
    rows = [(saint_id, field, value, source_id, weight, claim.license, claim.attribution, now)
            for value in dict.fromkeys(claim.values)]
    if rows:
        await q.executemany(
            """INSERT INTO saint_claims (saint_id, field, value, source_id,
                                         weight, license, attribution, observed_at)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8)""", rows)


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
