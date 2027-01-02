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
import gc
import json
import logging
import os
import signal
import sys
import threading
from functools import partial

from ortho.review import curation
from ortho.saints import dedupe
from ortho.config import BOOK_SOURCES, RateLimitConfig, load_config, parse_duration
from ortho.db.storage import create_storage
from ortho.saints.feast_days import copies_by_saint, feast_divergences, gives_gregorian, is_calendar, to_julian
from ortho.saints.saint_ledger import SaintLedger
from ortho.net.mediawiki import MediaWikiClient
from ortho.net.ratelimit import RateLimiter, TokenBucket
from ortho.wiki.scraper import Scraper
from ortho.icons.icon_pipeline import IconPipeline
from ortho.app.notifications import run_daily_notifications
from ortho.net.http_client import Http, open_http, open_session
from ortho.review import audit
from ortho.review.curate import build_pairs, load_items, serve
from ortho.dataset.dataset_build import build
from ortho.dataset.dataset_release import run_dataset
from ortho.app.export import run_export
from ortho.review import runners
from ortho.dataset import saint_ids
from ortho.saints import saint_intake
from ortho.books import topics
from ortho.people import people_sources
from ortho.books import work_sources
from ortho.saints import saint_life
from ortho.saints.saint_sources import build_name_index, normalize_name
from ortho.saints.saint_story import is_story

log = logging.getLogger("ortho_scraper")

# Cap on lines of each kind printed by `review` (enforces "high-value few" curation).
REVIEW_CAP = 50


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


async def run_saints(config, db) -> None:
    async with _open_http(config, config.saints.rate_limit) as http:
        await saint_intake.run_saints(config, db, http)


async def run_enrich(config, db) -> None:
    async with _open_http(config, config.saints.rate_limit) as http:
        await saint_intake.run_enrich(config, db, http)


async def run_life(config, db) -> None:
    async with _open_http(config, config.saints.rate_limit) as http:
        await saint_life.run_life(config, db, http)


async def run_people(config, db) -> None:
    async with _open_http(config, config.saints.rate_limit) as http:
        await people_sources.run_people(config, db, http)


async def run_books(config, db) -> None:
    async with _open_http(config, config.saints.rate_limit) as http, \
            _open_http(config, RateLimitConfig(1 / work_sources.LIBRARY_PAUSE, 1, 1)) as library:
        await work_sources.run_books(config, db, http, library)


async def run_calendar(config, db) -> None:
    async with _open_http(config, config.orthocal.rate_limit) as http:
        await saint_intake.run_calendar(config, db, http)


async def run_oca(config, db) -> None:
    async with _open_http(config, config.oca.rate_limit) as http:
        await saint_intake.run_oca(config, db, http)


async def run_notify(config, db) -> None:
    """One pass of the daily notification job (no HTTP needed)."""
    await run_daily_notifications(db)


def _suspect_feasts(claims, qid_by_id):
    """(name, qid, day, day - 13, who the calendars commemorate then) for days that look
    like Julian observance: 13 days after somebody of that first name, with nobody of that
    name on the day itself. Only a hint, since the somebody can be another saint."""
    calendar, sure = {}, set()
    for r in claims:
        if is_calendar(r["source"]):
            calendar.setdefault(r["value"], set()).add(r["claimed_as"])
        if gives_gregorian(r["source"]):
            sure.add((r["saint_id"], r["value"]))
    copies = copies_by_saint(claims)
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


async def _dedupe(config, db, step) -> dedupe.Outcome:
    """``dedupe.preview`` or ``dedupe.apply`` with everything decided so far."""
    path = config.saints.curation_path
    async with _open_http(config, config.saints.rate_limit) as http:
        return await step(db, http, curation.load(path) if path else {})


async def run_dedupe(config, db, dry_run: bool = False) -> str:
    """Join the different names of one saint (see dedupe.py)."""
    done = await _dedupe(config, db, dedupe.preview if dry_run else dedupe.apply)
    if dry_run:
        for name, winner in done.join + done.plan.merges:
            print(f"{name}  ->  {winner}")
        for name in done.split:
            print(f"{name}  ->  its own entry again")
    log.info("[dedupe] %s%s (decide them in `curate`).",
             "Would have: " if dry_run else "", done.summary())
    return done.summary()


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
    in_calendars = {r["saint_id"] for r in claims if is_calendar(r["source"])}
    log.info("  Calendar: %d saint(s) in a church's calendar | %d feast "
             "divergence(s) between calendars and other sources",
             len(in_calendars), len(feast_divergences(claims)))
    await _report_questions(config, db)
    log.info("=" * 64)


async def _report_questions(config, db) -> None:
    """How many of the questions in dataset/questions.jsonl our topics and books answer."""
    try:
        lines = topics.load()
        asked = topics.questions(lines)
    except ValueError as exc:
        log.error("  Questions: not counted. %s", exc)
        return
    path = config.saints.curation_path
    decisions = curation.load(path) if path else {}
    built = build(await db.all_saint_names(include_merged=True), await db.dataset_claims(), await db.export_saints(), decisions,
                  saint_ids.load(config.people.ids_path), (), await people_sources.records(config, db),
                  saint_ids.load(saint_ids.works_path(config.people.ids_path), "w"), lines)
    here = topics.approved(lines, decisions)
    got = topics.score(asked, here, built.records)
    held = [r for r in got.rows if r["held_out"]]
    log.info("  Questions: %d of %d answered, with %d of %d topics approved.", got.passed, got.of, len(here), len(lines))
    log.info("    Held out: %s", f"{sum(r['passed'] for r in held)} of {len(held)} answered." if held
             else "none; the owner has to write them, without showing them to whoever drafts topics.")
    rows = [r for r in got.rows if not r["held_out"]]         # the others stay unseen: whoever drafts topics may read this
    waiting = sum(not r["approved"] for r in rows)
    if waiting:
        log.info("    %d of the %d questions aren't approved by the owner yet, so the score is provisional.", waiting, len(rows))
    for r in rows:
        log.info("    %s %s [%s; %s]", "yes" if r["passed"] else "no ", r["question"], ", ".join(r["found"]) or "no topic",
                 f"book {r['book']}" if r["book"] else "no book")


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
    candidates = (await _dedupe(config, db, dedupe.preview)).plan.unsure
    qids = {s["id"]: s.get("qid") for s in saints}
    divergences = feast_divergences(claims, qids)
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
        print("\n# Feast days on which the calendars and the other sources fully disagree. Put the")
        print("# correct ones in days and the wrong ones in remove:")
        for name, qid, oc_days, other_days in divergences:
            line(f"feast:{qid}", f"{name}: calendars {oc_days} vs {other_days}", days=[], remove=[])
    if suspects:
        print("\n# May be Julian observance, 13 days late. If so, remove the first and put the")
        print("# second in days; if not, put the first in days to confirm it:")
        for name, qid, day, earlier, who in suspects:
            line(f"feast:{qid}", f"{name}: {day}, or {earlier} with {who}", days=[], remove=[])


# The loopable ingest subcommands (as opposed to the read-only stats/review
# reports and the one-shot export). 'all' runs these except 'enrich', which
# 'saints' already covers internally when orthodoxwiki_weight > 0.
_INGEST_FUNCS = {"wiki": run_wiki, "icons": run_icons, "saints": run_saints,
                 "enrich": run_enrich, "life": run_life, "calendar": run_calendar, "oca": run_oca, "dedupe": run_dedupe,
                 "people": run_people, "books": run_books,
                 "notify": run_notify}
# 'dedupe' needs everything 'saints' and 'calendar' bring; both sit before 'notify' so the new feast days reach sync_recurring_events
# in the same pass.
# Icons link only to saints that already exist, so saints come first.
_ALL_SEQUENCE = ["wiki", "saints", "life", "calendar", "oca", "dedupe", "people", "books", "icons", "notify"]
# New names arrive with these, so their duplicates are joined right away.
_THEN_DEDUPE = ("saints", "calendar", "oca")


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
                          args.allow_losses, await people_sources.records(config, db))
    finally:
        await db.close()


async def main_ingest_async(args, modes: list) -> int:
    config = load_config(args.config, dict(args.set))
    config.icons.force_recrawl = bool(getattr(args, "force_recrawl", False))
    config.saints.curation_path = getattr(args, "curation", None)
    config.people.ids_path = getattr(args, "ids", config.people.ids_path)
    config.books.only = getattr(args, "sources", [])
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
    config = load_config(args.config, dict(args.set))
    config.saints.curation_path = getattr(args, "curation", None)
    await run_readonly(config, func)
    return 0


async def main_export_async(args) -> int:
    config = load_config(args.config, dict(args.set))
    await run_export_once(config, args)
    return 0


async def main_dataset_async(args) -> int:
    await run_dataset_once(load_config(args.config, dict(args.set)), args)
    return 0


def main_curate(args) -> int:
    """Not async: the page is served from the main thread once items are read."""
    site = audit.Site(args.curation, args.ids)
    gc.set_threshold(200_000)           # with this many records, looking for garbage was a fifth of every save

    async def load(apply=False, join=(), split=()):
        config = load_config(args.config, dict(args.set))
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
            now = await _dedupe(config, db, dedupe.preview)
            site.feed(await db.all_saint_names(include_merged=True), await db.dataset_claims(),
                      await db.export_saints(), await db.audit_icons(), await people_sources.records(config, db))
            return await load_items(db) + build_pairs(
                now.plan, now.saints, await db.all_saint_names(include_merged=True),
                await db.feast_day_claims(), curation.load(args.curation)), done
        finally:
            await db.close()
    serve(asyncio.run(load())[0], args.curation, args.port,
          lambda: asyncio.run(load(apply=True)), site,
          lambda join, split: asyncio.run(load(join=join, split=split))[0],
          runners.Runs(args.config, args.curation, args.runs))
    return 0


def _setting(text: str) -> tuple:
    key, _, value = text.partition("=")
    try:
        return key.strip(), json.loads(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} isn't KEY=JSON")


def _stop_with_portal() -> None:
    """Started by the site's Runners page: stop, as with Ctrl-C, once the site is gone."""
    # In case the site was started in the background, where Ctrl-C is ignored.
    signal.signal(signal.SIGINT, signal.default_int_handler)

    def wait():
        os.read(0, 1)                   # returns when the site's end of the pipe closes
        os.kill(os.getpid(), signal.SIGINT)
    threading.Thread(target=wait, daemon=True).start()


def _book_source(text: str) -> str:
    if text not in BOOK_SOURCES:            # argparse's own choices refuse an empty list
        raise argparse.ArgumentTypeError(f"choose from {', '.join(BOOK_SOURCES)}")
    return text


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="OrthodoxWiki category scraper")
    sub = parser.add_subparsers(dest="command", required=True)

    # Shared by every subcommand.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-c", "--config", default="scraper.conf",
                        help="Path to the HOCON config file (default: scraper.conf)")
    common.add_argument("-v", "--verbose", action="store_true",
                        help="Enable debug logging.")

    common.add_argument("--set", action="append", default=[], type=_setting, metavar="KEY=JSON",
                        help="Use this instead of what the config file says, for example "
                             "--set 'scraper.categories=[\"Saints\"]'. May be repeated.")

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

    sub.add_parser("life", parents=[loopable, decisions],
                   help="When and where the saints were born and died, from Wikidata, for the "
                        "data set.")

    sub.add_parser("calendar", parents=[loopable, decisions],
                   help="orthocal.info calendar ingest: Orthodox feast days (and the "
                        "commemorations themselves) from the fixed Menaion.")

    sub.add_parser("oca", parents=[loopable, decisions],
                   help="The Orthodox Church in America's calendar, from oca.org: about ten "
                        "minutes of it a run, until the whole year is read.")

    dedupe_p = sub.add_parser("dedupe", parents=[loopable, decisions],
                              help="Join different names of one saint. Also runs after "
                                   "saints and calendar.")
    dedupe_p.add_argument("--dry-run", action="store_true",
                          help="Only list what would be joined.")

    people_p = sub.add_parser("people", parents=[loopable, decisions],
                              help="Teachers, writers and ties between people, from patristic.io, "
                                   "OrthodoxWiki and Wikidata, for the data set.")
    people_p.add_argument("--ids", default="dataset/saint_ids.jsonl", metavar="PATH",
                          help="Everybody's permanent id (default: dataset/saint_ids.jsonl).")

    books_p = sub.add_parser("books", parents=[loopable, decisions],
                             help="What the people in the data set wrote, from Wikidata, OrthodoxWiki and the "
                                  "Library of Congress.")
    books_p.add_argument("sources", nargs="*", metavar="source", type=_book_source, default=[],
                         help=f"Read only these: {', '.join(BOOK_SOURCES)} (default: all in books.sources).")
    books_p.add_argument("--ids", default="dataset/saint_ids.jsonl", metavar="PATH",
                         help="Everybody's permanent id (default: dataset/saint_ids.jsonl).")

    sub.add_parser("notify", parents=[loopable],
                   help="Daily follower-notification job (feast/nameday/veneration/"
                        "new-icon).")

    sub.add_parser("stats", parents=[common, decisions],
                   help="Read-only coverage report (saints with bios/feast days, "
                        "needs-review, icons linked/orphan, claims), and how many of our "
                        "questions the topics and books answer.")

    sub.add_parser("review", parents=[common, decisions],
                   help="Read-only worklist: lines for decisions.jsonl for the "
                        "needs-review pile, and approved saints with little text.")

    all_p = sub.add_parser("all", parents=[loopable, decisions],
                           help="Run wiki, saints, life, calendar, oca, dedupe, people, books, icons, then notify in "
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
    curate.add_argument("--runs", default="build/runs", metavar="DIR",
                        help="Settings, history and logs of the Runners page (default: build/runs).")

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
    if os.environ.get(runners.PORTAL_ENV):
        _stop_with_portal()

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
    else:  # wiki, icons, saints, enrich, life, calendar, oca, dedupe, people, books, notify
        coro = main_ingest_async(
            args, [args.command] + ["dedupe"] * (args.command in _THEN_DEDUPE))

    try:
        return main_curate(args) if args.command == "curate" else asyncio.run(coro)
    except KeyboardInterrupt:
        log.info("Interrupted; exiting.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
