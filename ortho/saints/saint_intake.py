"""Brings saints in from their sources: Wikipedia (``run_saints``), the crawled
OrthodoxWiki pages (``run_enrich``, also the end of ``run_saints``) and the churches'
calendars (``run_calendar``, ``run_oca``).

Each run finds out who a source is talking about and hands what it says to the
:class:`~saint_ledger.SaintLedger`. A failed request may leave something out but must
never take away what an earlier run found: an answer with a gap goes in as
``Claim(..., complete=False)``, and one that never came isn't a claim at all.
"""

from __future__ import annotations

import logging
import time
from collections import Counter
from dataclasses import dataclass, field

from ortho.review import curation
from ortho.saints import oca
from ortho.config import select_policy
from ortho.saints.feast_days import feast_divergences
from ortho.net import wikidata
from ortho.net.http_client import Http, HttpError
from ortho.saints.orthocal import (ORTHOCAL_ATTRIBUTION, ORTHOCAL_LICENSE, clean_commemoration,
                      fetch_tradition_year, source_name)
from ortho.saints.page_match import PAGES_LOCATOR, Finder, in_book_category, in_saint_category, sort_page
from ortho.saints.saint_ledger import Claim, SaintLedger
from ortho.saints.saint_rule import classify
from ortho.saints.saint_names import build_name_index, match_biblical_title, normalize_name
from ortho.saints.saint_sources import ORTHODOXWIKI_LICENSE, WIKIPEDIA_LICENSE, fetch_saint_records, stated_feasts
from ortho.saints.saint_story import is_story, plain_article, tell

log = logging.getLogger("ortho_scraper.saint_intake")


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


async def run_saints(config, db, http: Http) -> None:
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
            claims["stated_feast"] = Claim(rec.stated_feasts, complete=bool(rec.intro or rec.bio_text))
            if rec.facts:
                # Skipped when the lookup failed, so an outage can't erase facts.
                # Replace this source's sets (empty list clears stale values).
                # alt_names/feast_days/description are core-data facts -> no license
                # (description carries CC0 for provenance).
                claims["alt_names"] = Claim(rec.alt_names)
                claims["feast_day"] = Claim(rec.feast_days, complete=rec.feasts_complete)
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
        await _enrich_from_orthodoxwiki(config, db, http, stats)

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
_MATCHES = ("override", "number", "name", "biblical")


async def _enrich_from_orthodoxwiki(config, db, http: Http, stats=None) -> None:
    sc = config.saints
    corr = config.corrections
    ledger = SaintLedger(db, corr)
    owiki = await db.upsert_source(
        name="orthodoxwiki", base_license=ORTHODOXWIKI_LICENSE,
        attribution_template=None, requires_per_item_check=False,
        notes="OrthodoxWiki saint pages (bio enrichment).")
    everybody = await db.all_saint_names(include_merged=True)
    saints = [s for s in everybody if not s["merged_into"]]
    name_index = build_name_index(saints)
    about = {s["id"]: f"{s['description'] or ''} {(s['bio_text'] or '')[:400]}" for s in saints}
    of_qid = {s["qid"]: s for s in saints if s["qid"]}
    by_id = {s["id"]: s for s in saints}
    of_name = {s["canonical_name"]: s["merged_into"] or s["id"] for s in everybody}
    pages = await db.fetch_saint_candidate_pages()
    try:
        items = await wikidata.orthodoxwiki_pages(http)
    except HttpError as exc:
        # Without them a page could go to somebody else of that name, so leave all as it was.
        log.warning("[saints] OrthodoxWiki: nothing done, Wikidata's page numbers can't be read: %s", exc)
        return
    log.info("[saints] OrthodoxWiki enrichment: matching %d crawled page(s)...", len(pages))

    best: dict = {}             # saint id -> (rank, page): the surest page wins
    finder, sorted_pages = Finder(everybody), []
    for p in pages:
        title, ids = p["title"], items.get(p["pageid"], set())
        decided = title in corr.owiki_qid or title in corr.owiki_name
        saint_page = in_saint_category(p["categories"])
        if decided:
            # A person's word is final, also when it names a saint we don't have.
            qid = corr.owiki_qid.get(title)
            via, saint_id = "override", (of_qid[qid]["id"] if qid in of_qid else
                                         of_name.get(corr.owiki_name.get(title)))
        else:
            # The crawl for `books` brings pages on Scripture: whether one tells a life, a person says.
            look = ids if saint_page or not in_book_category(p["categories"]) else ()
            via, saint_id = "number", next((of_qid[q]["id"] for q in sorted(look) if q in of_qid), None)
            if saint_id is None and saint_page:
                via, saint_id = "name", name_index.get(normalize_name(title))
                if saint_id is None:
                    via, saint_id = "biblical", match_biblical_title(title, name_index, about)
                if saint_id is not None and ids and by_id[saint_id]["qid"]:
                    saint_id = None     # somebody else of that name
        if saint_id is not None:
            # Of two pages found by name, the one of the saint's own name.
            rank = (_MATCHES.index(via),
                    normalize_name(title) != normalize_name(by_id[saint_id]["canonical_name"]))
            if saint_id not in best or rank < best[saint_id][0]:
                best[saint_id] = (rank, p)
            sorted_pages.append({"page": p["pageid"], "title": title, "class": "known",
                                 "saint": by_id[saint_id]["canonical_name"]})
        elif saint_page and (not decided or title in corr.owiki_new):
            sorted_pages.append(sort_page(p, finder, min(ids, default=None)))
    await db.replace_source_records(owiki.source_id, PAGES_LOCATOR, [("page", v) for v in sorted_pages],
                                    "OrthodoxWiki", ORTHODOXWIKI_LICENSE)

    counts = dict.fromkeys(_MATCHES, 0)
    matched = stories = 0
    for saint_id, (rank, p) in best.items():
        article = plain_article(p["content"])
        text = tell(article)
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
                                bio=Claim([text], ORTHODOXWIKI_LICENSE, attribution),
                                stated_feast=Claim(stated_feasts(
                                    article, "https://orthodoxwiki.org/" + p["title"].replace(" ", "_"))))
        matched += 1
        counts[_MATCHES[rank[0]]] += 1
        log.debug("[owiki] %r -> saint %d (%s)", p["title"], saint_id, _MATCHES[rank[0]])
    # A page now matched to somebody else must not leave its text behind.
    if pages:
        for saint_id in await db.saints_with_claim("bio", owiki.source_id):
            if saint_id not in best:
                await ledger.contribute(saint_id, owiki.source_id, 0, bio=Claim([]), stated_feast=Claim([]))
    if stats is not None:
        stats.owiki_bio = matched
    log.info("[saints] OrthodoxWiki: %d matched (%s) of %d; %d tell a full story. The others: %s.", matched,
             ", ".join(f"{n} {via}" for via, n in counts.items()), len(pages), stories,
             ", ".join(f"{n} {kind}" for kind, n in Counter(
                 v["class"] for v in sorted_pages if v["class"] != "known").most_common()) or "none")


async def run_enrich(config, db, http: Http) -> None:
    """OrthodoxWiki enrichment only, skipping the Wikipedia ingest phase.

    Reuses saints and pages already in the DB from prior `saints` / `wiki` runs;
    needs one request, for Wikidata's list of OrthodoxWiki page numbers. Useful for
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
    await _enrich_from_orthodoxwiki(config, db, http)


@dataclass
class CalendarRunStats:
    """Per-run counters for a calendar ingest."""
    started: float = field(default_factory=time.monotonic)
    commemorations: int = 0     # distinct strings fetched this run
    created: int = 0            # new saint rows
    updated: int = 0            # strings that already had a row
    attached: int = 0           # routed onto an existing saint by correction
    merged: int = 0             # duplicate rows merged away by correction
    feast_claims: int = 0
    alias_claims: int = 0
    missing: int = 0            # names we had whose string didn't reappear

    def elapsed(self) -> float:
        return time.monotonic() - self.started


async def run_calendar(config, db, http: Http) -> None:
    """One pass of the orthocal.info calendar ingest (feast days + roster).

    Commemoration strings are the identity, verbatim — no QID resolution. See
    ``docs/adr/0004-church-calendars.md`` for the measurements behind that.
    """
    oc = config.orthocal
    if not oc.enabled:
        log.warning("orthocal.enabled is false in the config; nothing to ingest.")
        return
    log.info("=" * 64)
    log.info("Calendar ingest starting | orthocal.info %d | traditions: %s | weight %d",
             oc.year, ", ".join(oc.traditions), oc.weight)
    log.info("=" * 64)

    found = {}
    for tradition in oc.traditions:
        src = await db.upsert_source(
            name=source_name(tradition), base_license=ORTHOCAL_LICENSE,
            attribution_template=ORTHOCAL_ATTRIBUTION,
            requires_per_item_check=False,
            notes=f"orthocal.info {tradition} calendar, {oc.year} "
                  f"(fixed Menaion; names + dates only, no prose).")
        days, failed = await fetch_tradition_year(http, oc.year, tradition)
        found[source_name(tradition)] = (src.source_id, days, failed)
        log.info("[calendar] %s: %d commemoration(s) across the year.",
                 tradition, len(days))
    await _take_calendars(config, db, found, oc.weight)


async def run_oca(config, db, http: Http) -> None:
    """The calendar of the Orthodox Church in America (see oca.py)."""
    if not config.oca.enabled:
        log.warning("oca.enabled is false in the config; nothing to ingest.")
        return
    src = await db.upsert_source(
        name=oca.SOURCE, base_license="facts only", attribution_template=None,
        requires_per_item_check=False,
        notes="oca.org, the Orthodox Church in America's calendar (names + dates only).")
    days, failed = await oca.fetch_calendar(http, config.oca.year, config.oca.other_year,
                                            config.oca.folder, config.oca.pages_per_run)
    log.info("[calendar] oca.org: %d commemoration(s), %d day(s) not read yet.",
             len(days), len(failed))
    await _take_calendars(config, db, {oca.SOURCE: (src.source_id, days, failed)},
                          config.oca.weight)


async def _take_calendars(config, db, found: dict, weight: int) -> None:
    """Hand the ledger what calendars say. ``found``: source name -> (source id, {title:
    days}, the days or months that couldn't be read)."""
    corr = config.corrections
    ledger = SaintLedger(db, corr)
    stats = CalendarRunStats()
    # Snapshot before writing: which names already exist (created vs updated),
    # and which these calendars already had (the rename-drift counter).
    roster = await db.all_saint_names()
    existing_names = {s["canonical_name"]
                      for s in await db.all_saint_names(include_merged=True)}
    qid_index = {s["qid"]: s["id"] for s in roster if s.get("qid")}
    prior = await db.feast_day_claims()
    # Names with a day we couldn't read: what we have of them isn't all.
    gaps = {source: {c["claimed_as"] for c in prior if c["source"] == source
                     and c["value"].startswith(tuple(failed))}
            for source, (_, _, failed) in found.items()}

    names = sorted(set().union(*(days for _, days, _ in found.values())))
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
            for source, (source_id, days, _) in found.items():
                dates = sorted(days.get(name) or ())
                if not dates:
                    continue
                # Facts, not prose: no license, servable by the FACT_FIELDS rule.
                claims = {"feast_day": Claim(dates, complete=name not in gaps[source])}
                stats.feast_claims += len(dates)
                if alias:
                    claims["alt_names"] = Claim([alias])
                    stats.alias_claims += 1
                await ledger.contribute(saint_id, source_id, weight, **claims)
        except Exception as exc:  # noqa: BLE001 - one bad entry must not sink the run
            log.warning("[calendar] skipping %r after error: %s", name, exc)
        if i % 100 == 0 or i == total:
            pct = 100.0 * i / total if total else 100.0
            log.info("[calendar %d/%d %4.1f%%] %d created, %d updated, %d attached "
                     "by correction in %.0fs.", i, total, pct, stats.created,
                     stats.updated, stats.attached, stats.elapsed())

    prior_names = {r["claimed_as"] for r in prior if r["source"] in found}
    # Rename drift: a string that stops appearing leaves its old row behind with a
    # stale (but historically correct) feast day. Counted, not reconciled — see
    # the ADR; a stale saint is harmless in a way a stale wiki page is not.
    stats.missing = len(prior_names - set(names))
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


async def _log_calendar_summary(db, stats: CalendarRunStats) -> None:
    roster = await db.all_saint_names()
    claims = await db.feast_day_claims()
    divergences = feast_divergences(claims)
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
        log.warning("  Drift     : %d saint(s) did not reappear this run "
                    "(upstream rename?); their rows keep the old feast day.",
                    stats.missing)
    log.info("=" * 64)
