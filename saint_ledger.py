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
from datetime import date, datetime, timedelta, timezone
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from config import Corrections
from db_driver import Queries
from orthocal import is_orthocal_source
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
    audit, but only fact fields are served without one. ``complete=False`` says that part
    of the source couldn't be read: the values are added to what it said before."""
    values: Sequence[str]
    license: Optional[str] = None
    attribution: Optional[str] = None
    complete: bool = True


class SaintLedger:
    def __init__(self, db: Storage, corrections: Optional[Corrections] = None):
        self._db = db
        self._corrections = corrections or Corrections()
        self._curated_id: Optional[int] = None

    async def contribute(self, saint_id: int, source_id: int, weight: int,
                         **claims: Claim) -> None:
        """Replace what a source says about the named fields; other fields keep
        what it said before. ``Claim([])`` withdraws a field, unless it's incomplete."""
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
        """Make the saint stored under ``canonical_name`` another name for ``winner_id``.

        Its row and claims stay, pointing at the winner, so the next import finds it
        again instead of creating it, and :meth:`split` can undo it. Followers, icons
        and tags move to the winner (``follows.target_id`` has no foreign key, so one
        left behind would silently stop notifying). Returns False when there is
        nothing to merge.
        """
        curated = await self._curated_source()
        async with self._db.driver.transaction() as q:
            loser = await q.fetchrow(
                "SELECT id, merged_into FROM saints WHERE canonical_name = $1", canonical_name)
            winner = await _root(q, winner_id)
            if loser is None or winner in (loser["id"], loser["merged_into"]):
                return False
            loser_id, former = loser["id"], loser["merged_into"]
            # Repoint the rows the winner doesn't already have, then drop the
            # leftovers — an UPDATE alone would collide with the winner's own
            # rows on each table's primary key.
            await q.execute(
                """UPDATE follows SET target_id = $1
                   WHERE target_type = 'saint' AND target_id = $2
                     AND NOT EXISTS (
                         SELECT 1 FROM follows f WHERE f.user_id = follows.user_id
                           AND f.target_type = 'saint' AND f.target_id = $1)""",
                winner, loser_id)
            await q.execute(
                "DELETE FROM follows WHERE target_type = 'saint' AND target_id = $1", loser_id)
            for table, other in (("icon_saints", "icon_id"), ("saint_tags", "tag_id")):
                await q.execute(
                    f"""UPDATE {table} SET saint_id = $1 WHERE saint_id = $2
                          AND NOT EXISTS (
                              SELECT 1 FROM {table} x
                               WHERE x.{other} = {table}.{other} AND x.saint_id = $1)""",
                    winner, loser_id)
                await q.execute(f"DELETE FROM {table} WHERE saint_id = $1", loser_id)
            # The sent log refers to events, so it goes first. It only guards
            # against notifying twice on one day.
            await q.execute(
                """DELETE FROM notifications_sent WHERE event_id IN (
                       SELECT id FROM events WHERE target_type = 'saint' AND target_id = $1)""",
                loser_id)
            await q.execute(
                "DELETE FROM events WHERE target_type = 'saint' AND target_id = $1", loser_id)
            await q.execute(
                "UPDATE saints SET merged_into = $1 WHERE id = $2 OR merged_into = $2",
                winner, loser_id)
            # Nothing is served from a merged row, so every reader skips it.
            blank = ", ".join(f"{c} = NULL" for c in managed_saint_columns())
            await q.execute(f"UPDATE saints SET {blank} WHERE id = $1", loser_id)
            for saint_id in filter(None, (winner, former)):
                await self._settle(q, saint_id, curated)
            return True

    async def split(self, canonical_name: str) -> bool:
        """Undo a merge: the saint is its own entry again, with its own claims.
        Followers and icons stay where they are; whose they were isn't recorded."""
        curated = await self._curated_source()
        async with self._db.driver.transaction() as q:
            row = await q.fetchrow(
                "SELECT id, merged_into FROM saints WHERE canonical_name = $1", canonical_name)
            if row is None or row["merged_into"] is None:
                return False
            await q.execute("UPDATE saints SET merged_into = NULL WHERE id = $1", row["id"])
            for saint_id in (row["id"], row["merged_into"]):
                await self._settle(q, saint_id, curated)
            return True

    async def _curated_source(self) -> int:
        if self._curated_id is None:
            state = await self._db.upsert_source(
                name="curated", base_license="curated", attribution_template=None,
                requires_per_item_check=False, notes="Corrections made by a person (decisions.jsonl).")
            self._curated_id = state.source_id
        return self._curated_id

    async def _settle(self, q: Queries, saint_id: int, curated: int) -> None:
        """Re-apply corrections, then rebuild the served columns from the claims of
        the saint and of everyone merged into it."""
        saint_id = await _root(q, saint_id)
        qid = await q.fetchval("SELECT qid FROM saints WHERE id = $1", saint_id)
        await _replace(q, saint_id, "feast_day", curated, CURATED_WEIGHT,
                       Claim(self._corrections.feast.get(qid, ())))
        # feast_day is a union, so a wrong date from another source has to go.
        for day in self._corrections.feast_remove.get(qid, ()):
            await q.execute(
                f"""DELETE FROM saint_claims WHERE saint_id {_FAMILY} AND field = 'feast_day'
                     AND value = $2 AND source_id <> $3""", saint_id, day, curated)
        claims = await q.fetch(
            f"""SELECT c.field, c.value, c.source_id, c.weight, c.license, c.attribution,
                       src.name AS source
                FROM saint_claims c JOIN sources src ON src.id = c.source_id
                WHERE c.saint_id {_FAMILY}
                ORDER BY CASE WHEN c.saint_id = $1 THEN 0 ELSE 1 END, c.id""", saint_id)
        copies = julian_copies(c for c in claims if c["field"] == "feast_day")
        claims = [c for c in claims if c["field"] != "feast_day" or c["value"] not in copies]
        names = await q.fetch(
            "SELECT canonical_name FROM saints WHERE merged_into = $1 ORDER BY id", saint_id)
        claims += [{"field": "alt_names", "value": n["canonical_name"], "source_id": curated,
                    "weight": -1, "license": None, "attribution": None} for n in names]
        # Reset every managed column, then apply winners: a claim that lost its
        # license (or vanished) must clear its slot — fail closed.
        cols = {c: None for c in managed_saint_columns()}
        cols.update(materialized_saint_columns(reduce_claims(claims)))
        sets = ", ".join(f"{c} = ${i}" for i, c in enumerate(cols, 2))
        await q.execute(f"UPDATE saints SET {sets} WHERE id = $1", saint_id, *cols.values())


# A saint and everyone merged into it; $1 is the main saint's id.
_FAMILY = "IN (SELECT id FROM saints WHERE id = $1 OR merged_into = $1)"


async def _root(q: Queries, saint_id: int) -> int:
    """The main saint this one is merged into, or itself."""
    return await q.fetchval("SELECT COALESCE(merged_into, id) FROM saints WHERE id = $1", saint_id)


async def _replace(q: Queries, saint_id: int, field: str, source_id: int, weight: int,
                   claim: Claim) -> None:
    old = "DELETE FROM saint_claims WHERE saint_id = $1 AND field = $2 AND source_id = $3"
    if claim.complete:
        await q.execute(old, saint_id, field, source_id)
    else:
        for value in claim.values:
            await q.execute(old + " AND value = $4", saint_id, field, source_id, value)
    now = datetime.now(timezone.utc)
    rows = [(saint_id, field, value, source_id, weight, claim.license, claim.attribution, now)
            for value in dict.fromkeys(claim.values)]
    if rows:
        await q.executemany(
            """INSERT INTO saint_claims (saint_id, field, value, source_id,
                                         weight, license, attribution, observed_at)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8)""", rows)


def to_julian(day: str) -> Set[str]:
    """A Gregorian MM-DD as the Julian calendar reads it, 13 days earlier: 05-11 is 04-28.
    Two answers in early March, depending on the leap year."""
    out = set()
    for year in (2023, 2024):
        try:
            gregorian = date(year, int(day[:2]), int(day[3:]))
        except ValueError:
            continue                # February 29 in 2023, or not a date at all
        out.add((gregorian - timedelta(days=13)).strftime("%m-%d"))
    return out


def julian_copies(claims: Iterable[dict]) -> Set[str]:
    """Which of one saint's feast days are another of them kept on the Julian calendar.

    We serve the date of a feast kept on the Gregorian calendar (04-28). Kept on the Julian
    one it falls 13 days later (Gregorian 05-11), and Wikidata mixes those in unlabelled.
    Having both is the proof. orthocal and the operator never give the later one, so what
    they say is never a copy."""
    claims = list(claims)
    days = {c["value"] for c in claims}
    sure = {c["value"] for c in claims
            if c["source"] == "curated" or is_orthocal_source(c["source"])}
    return {d for d in days - sure if to_julian(d) & days}


def feast_divergences(claims, qid_by_id=None):
    """(name, qid, orthocal dates, other dates) where the two sets share nothing.

    `feast_day` is a union field, so orthocal can only *add* a date — it can never
    correct a wrong Wikidata P841 one, and the saint ends up commemorated twice a
    year with one of them wrong. Total disagreement is the signal that a curated
    `feast` correction is needed. Curated claims are excluded: the operator
    already ruled there, and re-listing it would nag forever. So are Julian
    copies, which aren't served.
    """
    qid_by_id = qid_by_id or {}
    copies = copies_by_saint(claims)
    by_saint = {}
    for r in claims:
        if r["source"] == "curated" or r["value"] in copies[r["saint_id"]]:
            continue
        e = by_saint.setdefault(r["saint_id"],
                                {"name": r["canonical_name"], "id": r["saint_id"],
                                 "oc": set(), "other": set()})
        key = "oc" if is_orthocal_source(r["source"]) else "other"
        e[key].add(r["value"])
    return sorted((e["name"], qid_by_id.get(e["id"]) or "",
                   sorted(e["oc"]), sorted(e["other"]))
                  for e in by_saint.values()
                  if e["oc"] and e["other"] and not (e["oc"] & e["other"]))


def copies_by_saint(claims) -> dict:
    """saint id -> the Julian copies among its feast days."""
    by_saint = {}
    for r in claims:
        by_saint.setdefault(r["saint_id"], []).append(r)
    return {i: julian_copies(rows) for i, rows in by_saint.items()}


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
