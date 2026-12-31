#!/usr/bin/env python3
"""Entry point for the OrthodoxWiki scraper.

Usage:
    python3 main.py wiki --config scraper.conf
    python3 main.py wiki --config scraper.conf --loop 6h   # run forever, sleeping between passes
    python3 main.py all --config scraper.conf --loop 6h    # wiki, icons, saints, calendar, notify in sequence
    python3 main.py export --config scraper.conf --output flattened.db
    python3 main.py dataset --config scraper.conf --version 0.1.0
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time
from dataclasses import dataclass, field
from functools import partial

import curation
import dedupe
from config import load_config, parse_duration, select_policy
from storage import create_storage
from saint_ledger import Claim, SaintLedger, to_julian, julian_copies
from mediawiki import MediaWikiClient
from ratelimit import RateLimiter, TokenBucket
from scraper import Scraper
from icon_pipeline import IconPipeline
from notifications import run_daily_notifications
from http_client import Http, open_http, open_session
import audit
from curate import build_pairs, load_items, serve
from dataset_release import run_dataset
from export import run_export
from saint_rule import classify
from saint_sources import (ORTHODOXWIKI_LICENSE, WIKIPEDIA_LICENSE,
                           build_name_index, fetch_saint_records,
                           match_biblical_title, normalize_name, resolve_qid)
from saint_story import is_story, plain_article, tell
from orthocal import (ORTHOCAL_ATTRIBUTION, ORTHOCAL_LICENSE,
                      clean_commemoration,
                      fetch_tradition_year, is_orthocal_source,
                      source_name)

log = logging.getLogger("ortho_scraper")

# Cap on lines of each kind printed by `review` (enforces "high-value few" curation).
REVIEW_CAP = 50


@dataclass
class SaintRunStats:
    """Per-run counters for saint ingestion (drives the progress + summary logs)."""
    started: float = field(default_factory=time.monotonic)
    seen: int = 0
    resolved: int = 0           # had a QID (incl. via correction)
    needs_review: int = 0       # qid IS NULL
    rescued: int = 0            # QID supplied by a saint_qid correction
    bio: int = 0
    aliases: int = 0
    feasts: int = 0
    descriptions: int = 0
    feast_corrections: int = 0
    owiki_bio: int = 0
    auto_decided: int = 0       # new automatic approve/reject decisions saved
    undecided: int = 0          # the rule left these to `curate`

    def elapsed(self) -> float:
        return time.monotonic() - self.started


async def run_wiki(config, db) -> None:
    """One pass of the OrthodoxWiki category scraper."""
    s = config.scraper
    async with _open_http(config, s.rate_limit) as http:
        await Scraper(config, MediaWikiClient(http, s.api_url), db).run()


def _open_http(config, rate_limit):
    return open_http(config.scraper.user_agent, config.scraper.http, _limiter(rate_limit))


async def run_icons(config, db) -> None:
    """One pass of the licensed Icon & Saints ingestion pipeline."""
    ic = config.icons
    if not ic.enabled:
        log.warning("icons.enabled is false in the config; nothing to ingest.")
        return
    # Reuse the wiki scraper's User-Agent for a polite, identifying contact.
    async with open_session(config.scraper.user_agent, ic.http) as session:
        def http(limiter):
            return Http(session, limiter, ic.http.max_retries, ic.http.retry_backoff)
        # One limiter per source so a tight budget (WikiArt 400/hr) never throttles
        # the others; a multi-bucket limiter enforces requests/sec AND requests/hour.
        source_http = {name: http(_limiter(sc.rate_limit, sc.hourly_cap))
                       for name, sc in ic.sources.items()}
        await IconPipeline(config, db, http(_limiter(ic.rate_limit)), source_http).run()


def _limiter(rl, hourly_cap: int = 0) -> RateLimiter:
    buckets = [TokenBucket(rl.requests_per_second, rl.burst)]
    if hourly_cap > 0:
        # Second bucket: ~cap/3600 per second, capacity = the hourly cap itself.
        buckets.append(TokenBucket(hourly_cap / 3600.0, hourly_cap))
    return RateLimiter(buckets=buckets, max_concurrency=rl.max_concurrency)


async def run_notify(config, db) -> None:
    """One pass of the daily notification job (no HTTP needed)."""
    await run_daily_notifications(db)


async def run_saints(config, db) -> None:
    """One pass of saint ingestion from Wikipedia: identity (QID) + licensed bio.

    Each saint resolves to a Wikidata QID and lands a CC BY-SA bio claim in the
    ledger, which keeps the servable saints.* columns and corrections in step.
    """
    sc = config.saints
    if not sc.enabled:
        log.warning("saints.enabled is false in the config; nothing to ingest.")
        return
    corr = config.corrections
    verdicts, unclear = {}, set()            # automatic decisions; keys left to `curate`

    # Wikipedia is a blanket CC BY-SA source (no per-item licensing); register it
    # so bio claims carry a source_id.
    src = await db.upsert_source(
        name="wikipedia", base_license=WIKIPEDIA_LICENSE,
        attribution_template=None, requires_per_item_check=False,
        notes="English Wikipedia / Wikidata saint data (text spine).")
    ledger = SaintLedger(db, corr)

    # A per-type policy can widen/withhold the bio license (e.g. reject during an
    # enwiki license dispute) without touching code.
    policy = select_policy(config.license_policies, "saint", "wikipedia", "bio")

    stats = SaintRunStats()
    log.info("=" * 64)
    log.info("Saint ingest starting | roster: %s (max %d) | corrections: %d qid, "
             "%d feast, %d owiki", ", ".join(sc.wikipedia_articles), sc.max_records,
             len(corr.saint_qid), len(corr.feast), len(corr.owiki_qid))
    log.info("=" * 64)

    async with _open_http(config, sc.rate_limit) as http:
        async for rec in fetch_saint_records(sc, http, qid_overrides=corr.saint_qid):
            stats.seen += 1
            try:
                if rec.qid:
                    stats.resolved += 1
                    if rec.qid_from_correction:
                        stats.rescued += 1
                    saint_id = await db.upsert_saint_by_qid(rec.qid, rec.display_name)
                else:
                    stats.needs_review += 1
                    saint_id = await db.upsert_saint(rec.display_name)  # qid stays NULL
                claims = {}
                if rec.bio_text:
                    lic, attr = rec.license, rec.attribution
                    if policy and policy.decision == "rejected":
                        lic = None                   # stored for audit, not servable
                    elif policy and policy.decision == "approved":
                        lic = policy.license or rec.license
                        attr = policy.attribution or rec.attribution
                    claims["bio"] = Claim([rec.bio_text], lic, attr)
                    stats.bio += 1
                    # Only what `curate` would offer: an identity and a servable bio.
                    # A row keeps its first QID if Wikidata's changes later; a decision
                    # under the new one would match nothing.
                    if (lic and rec.facts
                            and await db.get_saint_id_by_qid(rec.qid) == saint_id):
                        verdict = classify(rec.facts.types, rec.facts.marked,
                                           f"{rec.intro} {rec.description or ''}")
                        key = curation.saint_key(rec.qid)
                        if verdict:
                            verdicts[key] = {"status": verdict, "name": rec.display_name}
                        else:
                            unclear.add(key)
                if rec.facts:
                    # Skipped when the lookup failed, so an outage can't erase facts.
                    # Replace this source's sets (empty list clears stale values).
                    # alt_names/feast_days/description are core-data facts -> no license
                    # (description carries CC0 for provenance).
                    claims["alt_names"] = Claim(rec.alt_names)
                    claims["feast_day"] = Claim(rec.feast_days)
                    stats.aliases += len(rec.alt_names)
                    stats.feasts += len(rec.feast_days)
                    if rec.description:
                        claims["description"] = Claim([rec.description], "CC0")
                        stats.descriptions += 1
                await ledger.contribute(saint_id, src.source_id, sc.wikipedia_weight, **claims)
                log.info("[saints %d] %-40s | qid=%-9s bio=%s feast=%d alias=%d desc=%s%s",
                         stats.seen, rec.display_name[:40], rec.qid or "—",
                         "y" if rec.bio_text else "—", len(rec.feast_days),
                         len(rec.alt_names), "y" if rec.description else "—",
                         "  [rescued]" if rec.qid_from_correction else "")
            except Exception as exc:  # noqa: BLE001 - one bad saint must not sink the run
                log.warning("[saints] skipping %r after error: %s", rec.display_name, exc)

    log.info("[saints] Wikipedia phase: %d processed | %d bio, %d alias, %d feast, "
             "%d desc | %d needs-review (%d rescued by correction).",
             stats.seen, stats.bio, stats.aliases, stats.feasts, stats.descriptions,
             stats.needs_review, stats.rescued)

    if sc.curation_path:
        stats.auto_decided = curation.add_auto(sc.curation_path, verdicts)
        stats.undecided = len(unclear - curation.load(sc.curation_path).keys())

    stats.feast_corrections, wanted = await ledger.apply_corrections()
    if wanted:
        log.info("[saints] applied %d/%d feast correction(s).",
                 stats.feast_corrections, wanted)

    # --- OrthodoxWiki enrichment (no HTTP unless a name-miss needs a QID) -----
    # Match crawled pages to existing saints and emit a bio claim.
    # Enrichment only — it never seeds saints (Wikipedia is the spine).
    if sc.orthodoxwiki_weight > 0:
        await _enrich_from_orthodoxwiki(config, db, stats)

    await _log_saint_summary(db, stats)


async def _log_saint_summary(db, stats: SaintRunStats) -> None:
    total, with_bio = await db.saint_bio_coverage()
    log.info("=" * 64)
    log.info("Saint ingest complete in %.1fs", stats.elapsed())
    log.info("  Processed : %d saints (%d resolved, %d needs-review)",
             stats.seen, stats.resolved, stats.needs_review)
    log.info("  Claims    : %d bio (+%d OrthodoxWiki), %d alias, %d feast, %d desc",
             stats.bio, stats.owiki_bio, stats.aliases, stats.feasts, stats.descriptions)
    log.info("  Corrections: %d rescued QIDs, %d feast", stats.rescued,
             stats.feast_corrections)
    log.info("  Coverage  : %d/%d saints have a servable bio", with_bio, total)
    log.info("  Decisions : %d saved automatically, %d left for `curate`",
             stats.auto_decided, stats.undecided)
    log.info("=" * 64)


# How a page can be tied to a saint, surest first.
_MATCHES = ("override", "name", "biblical", "qid")


async def _enrich_from_orthodoxwiki(config, db, stats=None) -> None:
    sc = config.saints
    corr = config.corrections
    ledger = SaintLedger(db, corr)
    owiki = await db.upsert_source(
        name="orthodoxwiki", base_license=ORTHODOXWIKI_LICENSE,
        attribution_template=None, requires_per_item_check=False,
        notes="OrthodoxWiki saint pages (bio enrichment).")
    saints = await db.all_saint_names()
    name_index = build_name_index(saints)
    about = {s["id"]: f"{s['description'] or ''} {(s['bio_text'] or '')[:400]}" for s in saints}
    # QID match is high-precision: a page's resolved QID only links if it equals a
    # saint we already seeded from Wikipedia, so a wrong resolve simply won't match.
    qid_index = {s["qid"]: s["id"] for s in saints if s.get("qid")}
    pages = await db.fetch_saint_candidate_pages()
    log.info("[saints] OrthodoxWiki enrichment: matching %d crawled page(s)...",
             len(pages))

    best: dict = {}             # saint id -> (rank in _MATCHES, page): the surest page wins
    lookup_failed = False
    total = len(pages)
    started = time.monotonic()
    async with _open_http(config, sc.rate_limit) as http:
        for i, p in enumerate(pages, 1):
            title = p["title"]
            if title in corr.owiki_qid:
                # An operator's word is final, also when it names a saint we don't have.
                via, saint_id = "override", qid_index.get(corr.owiki_qid[title])
            else:
                via, saint_id = "name", name_index.get(normalize_name(title))
                if saint_id is None:
                    via, saint_id = "biblical", match_biblical_title(title, name_index, about)
                if saint_id is None and qid_index:
                    # Name miss: resolve the page title to a QID and match by it.
                    try:
                        via, saint_id = "qid", qid_index.get(await resolve_qid(title, http))
                    except Exception as exc:  # noqa: BLE001 - a resolve hiccup skips one page
                        log.debug("QID resolve failed for %r: %s", title, exc)
                        lookup_failed = True
            if saint_id is not None:
                rank = _MATCHES.index(via)
                if saint_id not in best or rank < best[saint_id][0]:
                    best[saint_id] = (rank, p)
            # Periodic progress: this loop is network-bound (a rate-limited QID
            # resolve per name-miss) and can run for minutes with most pages
            # matching nothing, so silence here reads as a hang.
            if i % 25 == 0 or i == total:
                elapsed = time.monotonic() - started
                pct = 100.0 * i / total if total else 100.0
                log.info("[owiki %d/%d %4.1f%%] %d matched so far in %.0fs.",
                         i, total, pct, len(best), elapsed)

    counts = dict.fromkeys(_MATCHES, 0)
    matched = stories = 0
    for saint_id, (rank, p) in best.items():
        text = tell(plain_article(p["content"]))
        if not text:
            continue
        # A real story outranks Wikipedia; a stub only fills a gap.
        weight = sc.orthodoxwiki_weight
        if is_story(text):
            stories += 1
        else:
            weight = min(weight, sc.wikipedia_weight - 1)
        attribution = p.get("attribution") or f"OrthodoxWiki, {ORTHODOXWIKI_LICENSE}"
        await ledger.contribute(saint_id, owiki.source_id, weight,
                                bio=Claim([text], ORTHODOXWIKI_LICENSE, attribution))
        matched += 1
        counts[_MATCHES[rank]] += 1
        log.debug("[owiki] %r -> saint %d (%s)", p["title"], saint_id, _MATCHES[rank])
    # A page now matched to somebody else must not leave its text behind. Skipped after
    # a failed lookup, so an outage can't erase good text.
    if pages and not lookup_failed:
        for saint_id in await db.saints_with_claim("bio", owiki.source_id):
            if saint_id not in best:
                await ledger.contribute(saint_id, owiki.source_id, 0, bio=Claim([]))
    if stats is not None:
        stats.owiki_bio = matched
    log.info("[saints] OrthodoxWiki: %d matched (%s) of %d; %d tell a full story.", matched,
             ", ".join(f"{n} {via}" for via, n in counts.items()), len(pages), stories)


async def run_enrich(config, db) -> None:
    """OrthodoxWiki enrichment only, skipping the Wikipedia ingest phase.

    Reuses saints and pages already in the DB from prior `saints` / `wiki` runs;
    needs no HTTP unless a name-miss requires a QID resolve. Useful for
    re-running enrichment after a fresh `wiki` crawl without re-fetching the
    Wikipedia roster.
    """
    sc = config.saints
    if not sc.enabled:
        log.warning("saints.enabled is false in the config; nothing to enrich.")
        return
    if sc.orthodoxwiki_weight <= 0:
        log.warning("saints.orthodoxwiki_weight is 0; enrichment is disabled.")
        return
    await _enrich_from_orthodoxwiki(config, db)


@dataclass
class CalendarRunStats:
    """Per-run counters for the orthocal calendar ingest."""
    started: float = field(default_factory=time.monotonic)
    commemorations: int = 0     # distinct strings fetched this run
    created: int = 0            # new saint rows
    updated: int = 0            # strings that already had a row
    attached: int = 0           # routed onto an existing saint by correction
    merged: int = 0             # duplicate rows merged away by correction
    feast_claims: int = 0
    alias_claims: int = 0
    missing: int = 0            # orthocal saints whose string didn't reappear

    def elapsed(self) -> float:
        return time.monotonic() - self.started


async def run_calendar(config, db) -> None:
    """One pass of the orthocal.info calendar ingest (feast days + roster).

    Commemoration strings are the identity, verbatim — no QID resolution. See
    ``docs/orthocal-calendar-prd.md`` for the measurements behind that.
    """
    oc = config.orthocal
    if not oc.enabled:
        log.warning("orthocal.enabled is false in the config; nothing to ingest.")
        return
    corr = config.corrections
    ledger = SaintLedger(db, corr)
    stats = CalendarRunStats()

    log.info("=" * 64)
    log.info("Calendar ingest starting | orthocal.info %d | traditions: %s | weight %d",
             oc.year, ", ".join(oc.traditions), oc.weight)
    log.info("=" * 64)

    # Snapshot before writing: which names already exist (created vs updated),
    # and which saints orthocal already owns (the rename-drift counter).
    roster = await db.all_saint_names()
    existing_names = {s["canonical_name"]
                      for s in await db.all_saint_names(include_merged=True)}
    qid_index = {s["qid"]: s["id"] for s in roster if s.get("qid")}
    prior = await db.feast_day_claims()
    prior_orthocal = {r["claimed_as"] for r in prior if is_orthocal_source(r["source"])}

    per_tradition = {}
    async with _open_http(config, oc.rate_limit) as http:
        for tradition in oc.traditions:
            src = await db.upsert_source(
                name=source_name(tradition), base_license=ORTHOCAL_LICENSE,
                attribution_template=ORTHOCAL_ATTRIBUTION,
                requires_per_item_check=False,
                notes=f"orthocal.info {tradition} calendar, {oc.year} "
                      f"(fixed Menaion; names + dates only, no prose).")
            days, failed = await fetch_tradition_year(http, oc.year, tradition)
            # contribute() replaces a source's days, so keep those of a month we couldn't read.
            for c in prior:
                if c["source"] == source_name(tradition) and c["value"][:2] in failed \
                        and c["claimed_as"] in days:
                    days[c["claimed_as"]].add(c["value"])
            per_tradition[tradition] = (src.source_id, days)
            log.info("[calendar] %s: %d commemoration(s) across the year.",
                     tradition, len(days))

    names = sorted(set().union(*(d.keys() for _, d in per_tradition.values()))
                   if per_tradition else set())
    stats.commemorations = len(names)
    total = len(names)
    for i, name in enumerate(names, 1):
        try:
            saint_id = await _resolve_calendar_saint(db, ledger, name, corr, qid_index, stats)
            if name in existing_names:
                stats.updated += 1
            else:
                stats.created += 1
            alias = clean_commemoration(name)
            for source_id, days in per_tradition.values():
                dates = sorted(days.get(name) or ())
                if not dates:
                    continue
                # Facts, not prose: no license, servable by the FACT_FIELDS rule.
                claims = {"feast_day": Claim(dates)}
                stats.feast_claims += len(dates)
                if alias:
                    claims["alt_names"] = Claim([alias])
                    stats.alias_claims += 1
                await ledger.contribute(saint_id, source_id, oc.weight, **claims)
        except Exception as exc:  # noqa: BLE001 - one bad entry must not sink the run
            log.warning("[calendar] skipping %r after error: %s", name, exc)
        if i % 100 == 0 or i == total:
            pct = 100.0 * i / total if total else 100.0
            log.info("[calendar %d/%d %4.1f%%] %d created, %d updated, %d attached "
                     "by correction in %.0fs.", i, total, pct, stats.created,
                     stats.updated, stats.attached, stats.elapsed())

    # Rename drift: a string that stops appearing leaves its old row behind with a
    # stale (but historically correct) feast day. Counted, not reconciled — see
    # the PRD; a stale saint is harmless in a way a stale wiki page is not.
    stats.missing = len(prior_orthocal - set(names))
    await _log_calendar_summary(db, stats)


async def _resolve_calendar_saint(db, ledger, name, corr, qid_index, stats) -> int:
    """Saint id for a commemoration string: correction first, else verbatim.

    A ``corrections.orthocal_qid`` entry is the operator saying "this string is
    that saint", so the string becomes another name of the existing saint. It keeps
    its own claims: two strings for one saint must not overwrite each other's dates.
    """
    qid = corr.orthocal_qid.get(name)
    if qid:
        target = qid_index.get(qid)
        if target is None:
            target = await db.get_saint_id_by_qid(qid)
        if target is None:
            log.warning("[calendar] orthocal_qid correction %r -> %s skipped — no "
                        "seeded saint has that QID.", name, qid)
        else:
            saint_id = await db.upsert_saint(name)
            if await ledger.merge(name, target):
                stats.merged += 1
                log.info("[calendar] merged %r into saint %d (%s).", name, target, qid)
            stats.attached += 1
            return saint_id
    return await db.upsert_saint(name)


def _feast_divergences(claims, qid_by_id=None):
    """(name, qid, orthocal dates, other dates) where the two sets share nothing.

    `feast_day` is a union field, so orthocal can only *add* a date — it can never
    correct a wrong Wikidata P841 one, and the saint ends up commemorated twice a
    year with one of them wrong. Total disagreement is the signal that a curated
    `feast` correction is needed. Curated claims are excluded: the operator
    already ruled there, and re-listing it would nag forever. So are Julian
    copies, which aren't served.
    """
    qid_by_id = qid_by_id or {}
    copies = _copies_by_saint(claims)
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


def _copies_by_saint(claims) -> dict:
    """saint id -> the Julian copies among its feast days."""
    by_saint = {}
    for r in claims:
        by_saint.setdefault(r["saint_id"], []).append(r)
    return {i: julian_copies(rows) for i, rows in by_saint.items()}


def _suspect_feasts(claims, qid_by_id):
    """(name, qid, day, day - 13, who orthocal commemorates then) for days that look
    like Julian observance: 13 days after somebody of that first name, with nobody of that
    name on the day itself. Only a hint, since the somebody can be another saint."""
    calendar, sure = {}, set()
    for r in claims:
        if is_orthocal_source(r["source"]):
            calendar.setdefault(r["value"], set()).add(r["claimed_as"])
        if r["source"] == "curated" or is_orthocal_source(r["source"]):
            sure.add((r["saint_id"], r["value"]))
    copies = _copies_by_saint(claims)
    out = {}
    for r in claims:
        saint_id, day = r["saint_id"], r["value"]
        if (not qid_by_id.get(saint_id) or (saint_id, day) in sure
                or day in copies[saint_id]):
            continue
        first = dedupe.read_name(r["canonical_name"]).first
        if not first or any(dedupe.mentions(n, first) for n in calendar.get(day, ())):
            continue
        for earlier in to_julian(day):
            who = sorted(n for n in calendar.get(earlier, ()) if dedupe.mentions(n, first))
            if who:
                out[r["canonical_name"], qid_by_id[saint_id], day, earlier] = "; ".join(who)
    return sorted((*key, who) for key, who in out.items())


async def _log_calendar_summary(db, stats: CalendarRunStats) -> None:
    roster = await db.all_saint_names()
    claims = await db.feast_day_claims()
    divergences = _feast_divergences(claims)
    log.info("=" * 64)
    log.info("Calendar ingest complete in %.1fs", stats.elapsed())
    log.info("  Fetched   : %d commemoration(s)", stats.commemorations)
    log.info("  Saints    : %d created, %d updated, %d attached by correction "
             "(%d row(s) merged)", stats.created, stats.updated, stats.attached,
             stats.merged)
    log.info("  Claims    : %d feast, %d alias", stats.feast_claims, stats.alias_claims)
    log.info("  Review    : %d feast divergence(s) — run `review` to see them",
             len(divergences))
    if stats.missing:
        log.warning("  Drift     : %d orthocal saint(s) did not reappear this run "
                    "(upstream rename?); their rows keep the old feast day.",
                    stats.missing)
    log.info("=" * 64)


def _decided_pairs(config, status) -> list:
    path = config.saints.curation_path
    return curation.pairs(curation.load(path), status) if path else []


async def _plan_dedupe(config, db):
    """(what to join and what is unclear, the saints it was decided on)"""
    rows = await db.all_saint_names(include_merged=True)
    names = [r["canonical_name"] for r in rows if not r["merged_into"] and not r["qid"]]
    async with _open_http(config, config.saints.rate_limit) as http:
        articles = await dedupe.fetch_articles(names, http, db)
    saints = dedupe.build_saints(rows, articles, _decided_pairs(
        config, curation.DIFFERENT))
    return dedupe.plan(saints), saints


async def run_dedupe(config, db, dry_run: bool = False) -> str:
    """Join the different names of one saint (see dedupe.py). Undoable: a pair
    decided to be different is split again."""
    ledger = SaintLedger(db, config.corrections)
    rows = await db.all_saint_names(include_merged=True)
    by_id = {r["id"]: r for r in rows}
    find = {k: r for r in rows for k in (r["qid"], r["canonical_name"]) if k}
    main = {r["id"]: r["merged_into"] or r["id"] for r in rows}

    def main_of(row):
        while main[row["id"]] != row["id"]:
            row = by_id[main[row["id"]]]
        return row

    # A saint that got its own QID since it was merged is somebody in his own right,
    # until the evidence says otherwise again.
    split = [r for r in rows if r["merged_into"] and r["qid"]]
    for a, b in _decided_pairs(config, curation.DIFFERENT):
        if a in find and b in find and main_of(find[a]) is main_of(find[b]):
            split += [r for r in (find[a], find[b]) if r["merged_into"]]
    for row in split:
        main[row["id"]] = row["id"]
    split = list(dict.fromkeys(r["canonical_name"] for r in split))
    join = []
    for a, b in _decided_pairs(config, curation.SAME):
        if a not in find or b not in find:
            log.warning("[dedupe] %r + %r not joined: no saint called %r.",
                        a, b, a if a not in find else b)
            continue
        loser, winner = sorted((main_of(find[a]), main_of(find[b])),
                               key=lambda r: (r["qid"] is not None, -r["id"]))
        if loser is winner:
            continue
        if loser["qid"]:
            log.warning("[dedupe] %r + %r not joined: that would join two Wikidata ids.", a, b)
            continue
        main[loser["id"]] = winner["id"]
        join.append((loser["canonical_name"], winner["canonical_name"]))
    if not dry_run:
        for name in split:
            await ledger.split(name)
        for name, winner in join:
            await ledger.merge(name, find[winner]["id"])

    plan, _ = await _plan_dedupe(config, db)
    if dry_run:
        for name, winner in join + plan.merges:
            print(f"{name}  ->  {winner}")
        for name in split:
            print(f"{name}  ->  its own entry again")
    else:
        for name, winner in plan.merges:
            await ledger.merge(name, find[winner]["id"])
            log.info("[dedupe] %s -> %s", name, winner)
    summary = (f"{len(join) + len(plan.merges)} name(s) joined to their saint, "
               f"{len(split)} split, {len(plan.unsure)} pair(s) unclear")
    log.info("[dedupe] %s%s (decide them in `curate`).", "Would have: " if dry_run else "", summary)
    return summary


async def run_stats(config, db) -> None:
    """Print a unified coverage report (read-only) — the saints/icons visibility."""
    c = await db.coverage()
    log.info("=" * 64)
    log.info("Coverage report")
    log.info("  Saints : %d total | %d with servable bio | %d with feast day | %d needs-review (no QID)",
             c["saints_total"], c["saints_with_bio"], c["saints_with_feast"],
             c["saints_needs_review"])
    log.info("  Merged : %d other name(s) joined to those saints", c["saints_merged"])
    log.info("  Icons  : %d total | %d approved | %d linked to a saint | %d orphan",
             c["icons_total"], c["icons_approved"], c["icons_linked"], c["icons_orphan"])
    log.info("  Claims : %d in the ledger", c["claims_total"])
    # Derived in Python from the claims ledger rather than added to coverage():
    # the source split lives in saint_claims, and one read beats a new column in
    # two backends' coverage queries.
    claims = await db.feast_day_claims()
    orthocal_saints = {r["saint_id"] for r in claims if is_orthocal_source(r["source"])}
    log.info("  Calendar: %d saint(s) with an orthocal feast day | %d feast "
             "divergence(s) between orthocal and other sources",
             len(orthocal_saints), len(_feast_divergences(claims)))
    log.info("=" * 64)


async def run_review(config, db) -> None:
    """Read-only worklist: print lines for decisions.jsonl for what automation
    couldn't resolve. Somebody fills them in; the next run applies them. Capped to
    enforce high-value-few curation.
    """
    c = await db.coverage()
    names = await db.needs_review_saints(REVIEW_CAP)

    # Unmatched OrthodoxWiki pages (offline name-match only; some still match by
    # QID at ingest, so these are candidates, not guaranteed misses).
    saints = await db.all_saint_names()
    name_index = build_name_index(saints)
    pages = await db.fetch_saint_candidate_pages()
    unmatched = [p["title"] for p in pages
                 if normalize_name(p["title"]) not in name_index]

    # Names that may be one saint, and saints whose orthocal and Wikidata feast days
    # disagree completely.
    claims = await db.feast_day_claims()
    candidates = (await _plan_dedupe(config, db))[0].unsure
    qids = {s["id"]: s.get("qid") for s in saints}
    divergences = _feast_divergences(claims, qids)
    suspects = _suspect_feasts(claims, qids)

    log.info("Review worklist: %d needs-review saint(s), %d unmatched OrthodoxWiki "
             "page(s), %d possible duplicate(s), %d feast divergence(s), "
             "%d possible Julian date(s); "
             "showing up to %d of each below.",
             c["saints_needs_review"], len(unmatched), len(candidates),
             len(divergences), len(suspects), REVIEW_CAP)
    _print_worklist(names, unmatched[:REVIEW_CAP], candidates,
                    divergences[:REVIEW_CAP], suspects[:REVIEW_CAP])
    if config.saints.curation_path:
        thin = _thin_saints(saints, curation.load(config.saints.curation_path))
        print(f"\n# {len(thin)} approved saint(s) with little to read (characters):")
        for size, name in thin:
            print(f"#   {size:5} {name}")


def _thin_saints(saints, decisions) -> list:
    """(characters, name) of approved saints whose text doesn't tell a story."""
    return sorted((len(s["bio_text"] or ""), s["canonical_name"]) for s in saints
                  if s["qid"] and not is_story(s["bio_text"]) and
                  decisions.get(curation.saint_key(s["qid"]), {}).get("status")
                  == curation.APPROVED)


def _print_worklist(saint_names, owiki_titles, possible_duplicates=(), divergences=(),
                    suspects=()) -> None:
    # ponytail: print (not log) on purpose — this block is the command's product,
    # meant to be copy-pasted into decisions.jsonl; log timestamps would corrupt it.
    # Every line is commented out: pasting the block must not decide anything.
    def line(key, note="", **fields):
        print("# " + json.dumps({"key": key, **fields}, ensure_ascii=False)
              + (f"   # {note}" if note else ""))
    print("\n# --- review worklist: paste a line into decisions.jsonl, fill it in, and")
    print("# --- remove the '# ' before it and any comment after it ---")
    if saint_names:
        print("\n# Saints without a Wikidata id:")
        for n in saint_names:
            line(f"qid:{n}", qid="")
    if owiki_titles:
        print('\n# OrthodoxWiki pages that match no saint ("none" if it is about nobody):')
        for t in owiki_titles:
            line(f"owiki:{t}", qid="")
    if possible_duplicates:
        print("\n# May be one saint. Easier to decide in `curate`; here, same or different:")
        for pair in possible_duplicates:
            line(curation.pair_key(*pair), status="", pair=list(pair))
    if divergences:
        # Left blank: a prefilled remove list would delete another source's claim
        # on paste, sight unseen.
        print("\n# Feast days on which orthocal and the other sources fully disagree. Put the")
        print("# correct ones in days and the wrong ones in remove:")
        for name, qid, oc_days, other_days in divergences:
            line(f"feast:{qid}", f"{name}: orthocal {oc_days} vs {other_days}", days=[], remove=[])
    if suspects:
        print("\n# May be Julian observance, 13 days late. If so, remove the first and put the")
        print("# second in days; if not, put the first in days to confirm it:")
        for name, qid, day, earlier, who in suspects:
            line(f"feast:{qid}", f"{name}: {day}, or {earlier} with {who}", days=[], remove=[])


# The loopable ingest subcommands (as opposed to the read-only stats/review
# reports and the one-shot export). 'all' runs these except 'enrich', which
# 'saints' already covers internally when orthodoxwiki_weight > 0.
_INGEST_FUNCS = {"wiki": run_wiki, "icons": run_icons, "saints": run_saints,
                 "enrich": run_enrich, "calendar": run_calendar, "dedupe": run_dedupe,
                 "notify": run_notify}
# 'dedupe' needs everything 'saints' and 'calendar' bring; both sit before 'notify' so the new feast days reach sync_recurring_events
# in the same pass.
# Icons link only to saints that already exist, so saints come first.
_ALL_SEQUENCE = ["wiki", "saints", "calendar", "dedupe", "icons", "notify"]
# New names arrive with these, so their duplicates are joined right away.
_THEN_DEDUPE = ("saints", "calendar")


def _read_decisions(config) -> None:
    """Take the corrections from the decisions file. Done at the start of every pass:
    a loop picks up new ones, and a damaged file stops us before the crawl."""
    if config.saints.curation_path:
        config.corrections = curation.corrections(curation.load(config.saints.curation_path))


async def run_once(config, modes: list) -> None:
    _read_decisions(config)
    db = await create_storage(config.database)
    try:
        await db.apply_schema()
        for mode in modes:
            await _INGEST_FUNCS[mode](config, db)
    finally:
        await db.close()


async def run_readonly(config, func) -> None:
    _read_decisions(config)
    db = await create_storage(config.database)
    try:
        await db.apply_schema()
        await func(config, db)
    finally:
        await db.close()


async def run_export_once(config, args) -> None:
    db = await create_storage(config.database)
    try:
        await db.apply_schema()
        await run_export(db, args.output, args.curation, args.images)
    finally:
        await db.close()


async def run_dataset_once(config, args) -> None:
    db = await create_storage(config.database)
    try:
        await db.apply_schema()
        await run_dataset(db, args.output, args.curation, args.ids, args.version,
                          args.allow_losses)
    finally:
        await db.close()


async def main_ingest_async(args, modes: list) -> int:
    config = load_config(args.config)
    config.icons.force_recrawl = bool(getattr(args, "force_recrawl", False))
    config.saints.curation_path = getattr(args, "curation", None)
    label = "+".join(modes)

    if args.loop:
        interval = parse_duration(args.loop).total_seconds()
        log.info("Running in loop mode (%s); %.0fs between passes.", label, interval)
        run_no = 0
        while True:
            run_no += 1
            log.info("---- Loop pass #%d (%s) ----", run_no, label)
            try:
                await run_once(config, modes)
            except Exception:  # noqa: BLE001 - keep the loop alive across failures
                log.exception("Pass #%d failed; will retry next interval.", run_no)
            log.info("Pass #%d done; sleeping %.0fs until next pass.", run_no, interval)
            await asyncio.sleep(interval)
    else:
        await run_once(config, modes)
    return 0


async def main_readonly_async(args, func) -> int:
    config = load_config(args.config)
    config.saints.curation_path = getattr(args, "curation", None)
    await run_readonly(config, func)
    return 0


async def main_export_async(args) -> int:
    config = load_config(args.config)
    await run_export_once(config, args)
    return 0


async def main_dataset_async(args) -> int:
    await run_dataset_once(load_config(args.config), args)
    return 0


def main_curate(args) -> int:
    """Not async: the page is served from the main thread once items are read."""
    site = audit.Site(args.curation, args.ids)

    async def load(apply=False, join=(), split=()):
        config = load_config(args.config)
        config.saints.curation_path = args.curation
        _read_decisions(config)
        db = await create_storage(config.database)
        try:
            await db.apply_schema()
            done = f"Done: {await run_dedupe(config, db)}." if apply else ""
            ledger = SaintLedger(db, config.corrections)
            for name in split:
                await ledger.split(name)
            for name, winner_id in join:
                await ledger.merge(name, winner_id)
            plan, saints = await _plan_dedupe(config, db)
            site.feed(await db.all_saint_names(include_merged=True), await db.dataset_claims(),
                      await db.export_saints(), await db.audit_icons())
            return await load_items(db) + build_pairs(
                plan, saints, await db.all_saint_names(include_merged=True),
                await db.feast_day_claims(), curation.load(args.curation)), done
        finally:
            await db.close()
    serve(asyncio.run(load())[0], args.curation, args.port,
          lambda: asyncio.run(load(apply=True)), site,
          lambda join, split: asyncio.run(load(join=join, split=split))[0])
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="OrthodoxWiki category scraper")
    sub = parser.add_subparsers(dest="command", required=True)

    # Shared by every subcommand.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-c", "--config", default="scraper.conf",
                        help="Path to the HOCON config file (default: scraper.conf)")
    common.add_argument("-v", "--verbose", action="store_true",
                        help="Enable debug logging.")

    # Shared by every long-running ingest subcommand (not the read-only reports
    # or the one-shot export).
    loopable = argparse.ArgumentParser(add_help=False, parents=[common])
    loopable.add_argument("--loop", metavar="DURATION", default=None,
                          help="Run continuously, sleeping this long between passes "
                               "(e.g. '6h', '30 minutes'). Default: run once and exit.")

    # Shared by the commands that read or add to the decisions.
    decisions = argparse.ArgumentParser(add_help=False)
    decisions.add_argument("--curation", default="decisions.jsonl", metavar="PATH",
                           help="Every decision made by a person (default: decisions.jsonl).")

    sub.add_parser("wiki", parents=[loopable],
                   help="OrthodoxWiki category scraper (default crawl).")

    icons = sub.add_parser("icons", parents=[loopable],
                           help="Licensed Icon & Saints ingestion pipeline "
                                "(Met/Wikimedia/Wikipedia/WikiArt/ICONSAINT).")
    icons.add_argument("--force-recrawl", action="store_true",
                       help="Ignore icons.recrawl_after and re-fetch every discovered "
                            "record this run (conditional GET still skips unchanged "
                            "bytes).")

    sub.add_parser("saints", parents=[loopable, decisions],
                   help="Wikipedia saint-name roster (QID + licensed bio/aliases/"
                        "feast/description) + OrthodoxWiki enrichment. Approves or "
                        "rejects clear cases in the --curation file.")

    sub.add_parser("enrich", parents=[loopable, decisions],
                   help="OrthodoxWiki enrichment only, skipping the Wikipedia ingest "
                        "phase — reuses saints/pages already in the DB.")

    sub.add_parser("calendar", parents=[loopable, decisions],
                   help="orthocal.info calendar ingest: Orthodox feast days (and the "
                        "commemorations themselves) from the fixed Menaion.")

    dedupe_p = sub.add_parser("dedupe", parents=[loopable, decisions],
                              help="Join different names of one saint. Also runs after "
                                   "saints and calendar.")
    dedupe_p.add_argument("--dry-run", action="store_true",
                          help="Only list what would be joined.")

    sub.add_parser("notify", parents=[loopable],
                   help="Daily follower-notification job (feast/nameday/veneration/"
                        "new-icon).")

    sub.add_parser("stats", parents=[common],
                   help="Read-only coverage report (saints with bios/feast days, "
                        "needs-review, icons linked/orphan, claims).")

    sub.add_parser("review", parents=[common, decisions],
                   help="Read-only worklist: lines for decisions.jsonl for the "
                        "needs-review pile, and approved saints with little text.")

    all_p = sub.add_parser("all", parents=[loopable, decisions],
                           help="Run wiki, saints, calendar, dedupe, icons, then notify in "
                                "sequence (enrich is already covered by saints).")
    all_p.add_argument("--force-recrawl", action="store_true",
                       help="Icons: ignore icons.recrawl_after and re-fetch every "
                            "discovered record this run (conditional GET still "
                            "skips unchanged bytes).")

    curate = sub.add_parser(
        "curate", parents=[common, decisions],
        help="Open the local site to audit and correct the data set, approve saints and "
             "icons for the app, and join names that are one saint.")
    curate.add_argument("--port", type=int, default=8765)

    export = sub.add_parser(
        "export", parents=[common, decisions],
        help="Publish the approved catalog for the Android app: a SQLite file "
             "of text and links, plus resized images.")
    export.add_argument("--images", default="published/icons", metavar="DIR",
                        help="Where to write the images (default: published/icons).")
    export.add_argument("--output", required=True, metavar="PATH",
                        help="Where to write the SQLite file. Rebuilt "
                             "from scratch every run.")

    data = sub.add_parser(
        "dataset", parents=[common, decisions],
        help="Build the curated data set of saints: confirmed saints as typed records with "
             "their sources, checked and compared with the previous release.")
    data.add_argument("--version", required=True, help="Version of this release, like 0.1.0.")
    data.add_argument("--output", default="build/dataset", metavar="DIR",
                      help="Folder of the release; replaced every run (default: build/dataset).")
    for command in (curate, data):
        command.add_argument("--ids", default="dataset/saint_ids.jsonl", metavar="PATH",
                             help="The permanent ids. Commit it (default: dataset/saint_ids.jsonl).")
    data.add_argument("--allow-losses", action="store_true",
                      help="Release even if saints disappear without a decision or a join.")

    return parser


def main() -> int:
    args = _build_parser().parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    # ponytail: even under -v, the chatty third-party loggers drown our own
    # output; pin them to WARNING so the run's progress stays readable.
    for noisy in ("aiosqlite", "asyncio", "aiohttp", "asyncpg"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    if args.command == "curate":
        coro = None
    elif args.command == "export":
        coro = main_export_async(args)
    elif args.command == "dataset":
        coro = main_dataset_async(args)
    elif args.command == "stats":
        coro = main_readonly_async(args, run_stats)
    elif args.command == "review":
        coro = main_readonly_async(args, run_review)
    elif args.command == "all":
        coro = main_ingest_async(args, _ALL_SEQUENCE)
    elif args.command == "dedupe" and args.dry_run:
        coro = main_readonly_async(args, partial(run_dedupe, dry_run=True))
    else:  # wiki, icons, saints, enrich, calendar, dedupe, notify
        coro = main_ingest_async(
            args, [args.command] + ["dedupe"] * (args.command in _THEN_DEDUPE))

    try:
        return main_curate(args) if args.command == "curate" else asyncio.run(coro)
    except KeyboardInterrupt:
        log.info("Interrupted; exiting.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
