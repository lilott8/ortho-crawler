"""Joins the different names of one saint, for the ``dedupe`` subcommand.

Which names those are is in ``saint_names``; what people decided about pairs, which comes
first, in ``saint_identity``. :func:`apply` carries out the decisions, then what follows from
them; :func:`preview` only looks.

Design: docs/adr/0005-join-names-automatically.md
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, Iterable, List, NamedTuple, Tuple

from ortho.db.storage import Storage
from ortho.net.http_client import Http, HttpError
from ortho.net.mediawiki import WIKIPEDIA_API_URL, api_get
from ortho.review import curation
from ortho.saints.saint_identity import Identities
from ortho.saints.saint_ledger import SaintLedger
from ortho.saints.saint_names import Plan, Saint, build_saints, plan, titles_of, told_apart

log = logging.getLogger("ortho_scraper.dedupe")

# --- Wikipedia ---------------------------------------------------------------

async def fetch_articles(names: Iterable[str], http: Http, db) -> Dict[str, Tuple[str, str]]:
    """(what was looked up, the Wikipedia article it leads to) per name, following
    redirects. Answers are kept in the database for a month."""
    wanted = {n: titles_of(n) for n in names}
    known = await db.wikipedia_titles(datetime.now(timezone.utc) - timedelta(days=30))
    titles = sorted({t for ts in wanted.values() for t in ts} - known.keys())
    found = {t: a for t, a in known.items() if a}
    for i in range(0, len(titles), 50):
        batch = titles[i:i + 50]
        try:
            data = await api_get(http, WIKIPEDIA_API_URL, {
                "action": "query", "titles": "|".join(batch), "redirects": "1",
                "prop": "pageprops", "ppprop": "disambiguation"})
        except HttpError as exc:
            log.warning("[dedupe] Wikipedia lookup failed for %d name(s): %s", len(batch), exc)
            continue
        query = data.get("query") or {}
        leads = {m["from"]: m["to"] for key in ("normalized", "redirects")
                 for m in query.get(key, [])}
        real = {p["title"] for p in query.get("pages", [])
                if not p.get("missing") and not p.get("invalid")
                and "disambiguation" not in (p.get("pageprops") or {})}
        for title in batch:
            end, hops = title, 0
            while end in leads and hops < 5:
                end, hops = leads[end], hops + 1
            if end in real:
                found[title] = end
        await db.save_wikipedia_titles({t: found.get(t) for t in batch})
        log.info("[dedupe] looked up %d/%d titles on Wikipedia.",
                 min(i + 50, len(titles)), len(titles))
    return {n: next((t, found[t]) for t in ts if t in found)
            for n, ts in wanted.items() if any(t in found for t in ts)}


# --- Carrying it out ---------------------------------------------------------

class Outcome(NamedTuple):
    split: List[str]                        # decided: an entry of its own again
    join: List[Tuple[str, str]]             # decided: (name, main saint's name)
    plan: Plan                              # what follows by itself after that
    saints: List[Saint]                     # what the plan was made on

    def summary(self) -> str:
        return (f"{len(self.join) + len(self.plan.merges)} name(s) joined to their saint, "
                f"{len(self.split)} split, {len(self.plan.unsure)} pair(s) unclear")


def _identities(rows: List[dict], decisions: Dict[str, dict]) -> Identities:
    who = Identities(rows, decisions)
    for reason in who.impossible:
        log.warning("[dedupe] %s", reason)
    return who


async def preview(db: Storage, http: Http, decisions: Dict[str, dict]) -> Outcome:
    """What :func:`apply` would do. Changes no saint; Wikipedia's answers are kept."""
    rows = await db.all_saint_names(include_merged=True)
    who = _identities(rows, decisions)
    rows = who.rows_after(await db.feast_day_claims())
    return Outcome(who.split, who.join, *await _plan(rows, db, http, decisions))


async def apply(db: Storage, http: Http, decisions: Dict[str, dict]) -> Outcome:
    """Split and join as decided in ``decisions.jsonl``, then join what is clearly one
    saint. Undoable: a pair decided to be different is split again. Safe to repeat, also
    after stopping halfway."""
    ledger = SaintLedger(db, curation.corrections(decisions))
    rows = await db.all_saint_names(include_merged=True)
    ids = {r["canonical_name"]: r["id"] for r in rows}
    who = _identities(rows, decisions)
    for name in who.split:
        await ledger.split(name)
    for name, winner in who.join:
        await ledger.merge(name, ids[winner])
    # Read again: splitting and joining changed whose feast days are whose.
    rows = await db.all_saint_names(include_merged=True)
    done = Outcome(who.split, who.join, *await _plan(rows, db, http, decisions))
    for name, winner in done.plan.merges:
        await ledger.merge(name, ids[winner])
        log.info("[dedupe] %s -> %s", name, winner)
    return done


async def _plan(rows: List[dict], db: Storage, http: Http,
                decisions: Dict[str, dict]) -> Tuple[Plan, List[Saint]]:
    names = [r["canonical_name"] for r in rows if not r["merged_into"] and not r["qid"]]
    different = curation.pairs(decisions, curation.DIFFERENT)
    saints = build_saints(rows, await fetch_articles(names, http, db),
                          list(different) + told_apart(await db.feast_day_claims()))
    return plan(saints), saints
