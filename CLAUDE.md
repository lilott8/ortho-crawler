# CLAUDE.md

Guidance for working in this repository.

## What this is

An async Python 3 scraper that walks configurable [OrthodoxWiki](https://orthodoxwiki.org)
categories and stores page content + attribution metadata in **PostgreSQL or
SQLite** (selectable in config). It downloads per-category media, tracks
crawl/seen times, soft-removes deleted pages, and captures the data needed to
redistribute content with proper attribution.

It talks to the **MediaWiki API** (`api.php`), never scraped HTML.

## Searching this repo (qmd)

This repo is indexed in **qmd** as the `ortho_scraper` collection (path
`/Users/jason/code/ortho_scraper`, pattern `**/*.{md,py,sql,txt,conf}` — all the
Python, SQL, config, and docs). **Do not use `grep` or `find` (via Bash) to
search this repo — use qmd instead.** `mcp__qmd__query`/`get`/`multi_get` are
the required search/retrieval path:

- Search: `mcp__qmd__query` with `collections: ["ortho_scraper"]`. Combine a
  `lex` sub-query (exact symbols like `store_page`, `redistribution_level`) with
  a `vec` sub-query (concepts like "how are deleted pages reconciled") for recall.
- Retrieve: `mcp__qmd__get` for a single file (supports `path:line` offsets) and
  `mcp__qmd__multi_get` for a glob (e.g. `storage*.py`).
- Check freshness with `mcp__qmd__status`; the index is rebuilt out-of-band, so
  after editing a file, read it directly to confirm current contents rather than
  trusting a possibly-stale snippet.

## Running it

```sh
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
./.venv/bin/python main.py wiki --config scraper.conf        # one pass (good for cron)
./.venv/bin/python main.py wiki --config scraper.conf --loop 6h
./.venv/bin/python main.py wiki --config scraper.conf -v     # debug logging
```

One subcommand per operation: `wiki`, `icons`, `saints`, `enrich`, `calendar`,
`dedupe`, `notify`, `stats`, `review`, `all` (wiki→saints→calendar→dedupe→icons→notify
in sequence), `export`. See the README's "Usage" section for the full list and
which flags each accepts.

The checks are plain scripts, offline, against SQLite. Run them all, then a small
live crawl for changes to the crawl. Nothing exercises Postgres, so say so when a
change touches SQL:

```sh
./.venv/bin/python -m py_compile *.py
for t in test_*.py orthocal.py; do ./.venv/bin/python "$t" || break; done
```

For live checks, point a throwaway `.conf` at `backend = "sqlite"`, a `/tmp`
path, and a single small category, and monkeypatch `iter_category_members` to
cap members (see how prior verification was done). **Always send a real
`User-Agent` with a contact email** — MediaWiki etiquette, and the configured
default identifies this scraper.

## Architecture

Flat module layout; the crawl pipeline lives in `scraper.py`.

- `main.py` — CLI + run/loop orchestration; builds the client, limiter, storage.
- `config.py` — loads the HOCON `.conf` into typed dataclasses. Hand-rolled
  `parse_duration` / `parse_size` (pyhocon parses `7 days` into a `timedelta`
  natively but not sizes; both helpers accept either form).
- `mediawiki.py` — async API client + `PageContent` / `MediaFile` dataclasses
  and `classify_media`. All requests go through `_get` (rate-limited, retried,
  JSON). Handles **continuation** for list queries.
- `ratelimit.py` — token bucket (sustained rate + burst) and a concurrency
  semaphore, combined in `RateLimiter` (an async context manager).
- `licenses.py` — maps OrthodoxWiki license templates to normalized license info.
- `orthocal.py` — orthocal.info calendar source (`calendar` subcommand): month
  fetch, rubric denylist, commemoration-string cleaning/normalization. Pure/sync
  except `fetch_tradition_year`; `python3 orthocal.py` runs its self-check.
- `http_client.py` — every outbound request: limiter, retry policy, `HttpError`
  (`.transient` = worth another run). No other module imports aiohttp
  (`test_http_client.py` enforces it).
- `storage.py` — `Storage`: every query, written once in Postgres SQL (`$1`), plus
  `create_storage()` and `parse_ts`. `db_driver.py` is the seam;
  `storage_postgres.py` (asyncpg) and `storage_sqlite.py` (aiosqlite) are drivers.
- `content_store.py` — `ContentStore`: files named by the sha1 of their actual bytes,
  written atomically, with a refreshed `.json` sidecar. Used by wiki media and icons.
- `scraper.py` — `Scraper.run()`: discover → mark_seen → crawl stale → reconcile
  deletions.
- `curate.py` + `curate.html` + `curation.py` — the `curate` subcommand: a page on
  127.0.0.1 for approving saints and icons, saving to the committed `curation.json`.
  Ids (`saint:<QID>`, `icon:<sha1 of uri>`) are saved in people's apps; never change them.
  It also decides pairs of names (`pair:<hash>`, status `same`/`different`); its Apply
  button runs `main.run_dedupe`, which obeys them together with `corrections`. This is the
  one page for every review task: add to it rather than starting another service.
- `saint_rule.py` — `run_saints` approves/rejects clear cases into `curation.json` with
  `"auto": true`, only for keys with no entry (hand decisions always win, nothing flips).
  A failed Wikidata lookup (`facts is None`) must never count as "not a saint".
  Self-check: `test_saint_rule.py` replays 475 hand decisions.
- `export.py` — `export` subcommand: approved items only, on top of the license gate
  (`Storage.export_*`), into a small SQLite file plus WebP images in `published/icons`.
  Every entry carries a credit. Self-check: `test_curation.py`.

### Icon & Saints data layer (subcommands: `saints` / `icons` / `enrich` / `calendar` / `notify` / `stats` / `review`)

A licensing-first consumer data layer independent of the wiki scraper, in the
same DB, **disabled by default** (`saints.enabled` / `icons.enabled`). Two
related but distinct first-class entities — **saints** and **icons** — collected
differently. Powers search/save/follow + notifications.

**Saints = a multi-source claims ledger.** Saints are identified by **Wikidata
QID** and built additively: each source writes *claims* to `saint_claims`, and a
per-field reducer materializes the winners into `saints.*`. Modules:

- `saint_sources.py` — producers. `fetch_saint_records` (Wikipedia bio + Wikidata
  QID/aliases/feast(`P841`)/CC0 description, with a `qid_overrides` correction
  hook); `resolve_qid` (wbsearchentities, shared with icons); `match_biblical_title`
  + `build_name_index`/`normalize_name` for OrthodoxWiki enrichment.
  `build_name_index` drops (not first-wins) a normalized name/alias claimed by
  two *different* saint ids — a bare Wikidata alias shared across saints (e.g.
  "John") must never silently misattach a bio; a missed match is safe, a wrong
  one isn't.
- `main.run_saints` — Wikipedia spine → `SaintLedger.apply_corrections` →
  `_enrich_from_orthodoxwiki` (reuses crawled `pages`, matches by override→name→
  QID). Logged per saint (`[saints N] …`) with phase + end-of-run summaries
  (`SaintRunStats`). `run_review` emits HOCON correction stubs for the
  needs-review pile; `run_stats` prints `coverage()`.
- `saint_story.py` — whole article → the saint's life (`tell`), used for both sources.
  `is_story` decides whether OrthodoxWiki outranks Wikipedia. `saint_rule` must keep
  reading the article's opening (`SaintRecord.intro`), not this text, or decisions shift.
  Self-check: `test_saint_story.py`.
- `saint_ledger.py` — `SaintLedger`, the only writer of `saint_claims`.
  `contribute(saint_id, source_id, weight, field=Claim(...))` replaces what a source
  says about the named fields, re-applies feast corrections and rebuilds `saints.*`
  in one transaction. Reducer rules per field: `FACT_FIELDS` servable w/o license,
  `MULTI_VALUED_FIELDS` union→JSON array, scalars take-top by weight, ties by ledger
  order. `CURATED_WEIGHT`: corrections always win.
  `merge` points the duplicate's `merged_into` at the main saint, whose columns are then
  built from the claims of all its names; `split` undoes it. The row must stay: imports
  find it by name and would otherwise create the duplicate again.
- `dedupe.py` — decides which names are one person (`plan`), from first name, epithet,
  feast day, death year and where Wikipedia redirects the name. Runs after `saints` and
  `calendar`. Never joins two QIDs. A wrong join is worse than a missed one: new rules
  need a case for each side in `test_dedupe.py`, and a read through
  `dedupe --dry-run` on a copy of the real database.

**Icons = a per-record license gate** (the original pipeline):

- `license_gate.py` — per-record, **fail-closed** gate. Pure/sync classifier.
- `icon_sources.py` — `SourceAdapter`s (`met_api`, `wikimedia`, `iconsaint`);
  surface only the license signal + a best-effort `guess_saint_name` hint.
- `icon_pipeline.py` — three separate decisions per icon: license (override/gate,
  **every** run), image (only if approved and new, missing, due or forced; a failed
  refresh keeps the old one), saint link (to an **already-seeded** QID only, never
  create; unlinked ones retried) → `store_icon` → `new_icon_added` event.
- `notifications.py` — daily job; recurring events match `MM-DD`, one-offs today;
  once-per-day-per-user dedup. Reads `saints.feast_day` (a JSON array) via
  `sync_recurring_events`.

**The calendar is a third saint source, and the odd one out** (`orthocal.py` +
`main.run_calendar`, `docs/orthocal-calendar-prd.md`). orthocal.info's per-day
`saints[]` is the fixed Menaion — cyclical, so one **leap** year (Feb 29 has a
commemoration) is the whole calendar at 24 requests (12 months × 2 traditions,
`slavic`+`greek`, each its own `sources` row so tradition stays recoverable per
claim). Unlike every other saint path it is **not QID-anchored**: entries are
bare strings, automated QID resolution was measured and rejected (wbsearchentities
finds ~10%; Wikipedia full-text is ~50% *wrong* and fails silently), so the
verbatim string is `canonical_name` and `qid` stays NULL. It writes exactly two
claims, `feast_day` + a cleaned `alt_names` — both FACT_FIELDS, **never prose**
(the API's `stories` is never fetched). ~1600 of its ~1625 commemorations are
saints the Wikipedia spine doesn't have; `dedupe` joins the rest to the saint they
name. `_feast_divergences` flags saints whose orthocal and Wikidata
dates share nothing (a union field can't self-correct).

**Corrections** (`corrections { saint_qid, feast, owiki_qid, orthocal_qid, same_saint,
different_saints }` in config) are the
declarative needs-review workflow — operator-curated, version-controlled, applied
each run; `review` lists candidates as stubs. Feast corrections enter the
ledger as a `curated` source at `CURATED_WEIGHT`; a `feast` entry's `remove`
list additionally suppresses a specific wrong value from another source (e.g.
a bad Wikidata `P841` claim) — `days` alone can
only add, since `feast_day` is a union field.

Invariants here: **only `crawl_status='approved'` is servable** (icons); the gate
fails closed; **the saint export threshold is `qid IS NOT NULL OR feast_day IS
NOT NULL`** — deliberately not `qid` alone, or the ~1600 QID-less calendar saints
would drop out of the servable set (the app is stricter: `curate` offers only saints
with a QID and a bio); **different saint fields
carry different licensing contracts** —
prose (`bio`) is withheld while its `*_license` IS NULL, while facts (`feast_day`,
`alt_names`, CC0 `description`) are core data served without a license; corrections
always win the reducer; dates are **UTC** end-to-end (`new_icon_added` event_date,
the notify job's "today", `notifications_sent` must agree). **Schema changes DO
need migrations now** — `saints.qid` and `saints.description` are added via
`ADD COLUMN IF NOT EXISTS` (Postgres) / guarded `ALTER` (SQLite `apply_schema`),
and `saint_claims`'s UNIQUE key includes `value` (Postgres named-constraint swap;
SQLite rebuilds the derived ledger). Keep both backends in lockstep.

### The crawl pipeline (scraper.py)

1. **discover()** — BFS over configured categories, recursing into subcategories
   up to `max_subcategory_depth`. Each page record carries `roots` = the set of
   *configured* root categories it descends from (subcategory pages inherit
   their root). `roots` drives the media policy and the seen-placeholder
   categories.
2. **mark_seen** — upserts/bumps `last_seen` for everything discovered; inserts
   new pages; clears `removed_at` (resurrection).
3. **crawl changed** — change detection, not pure time: a cheap `prop=info`
   probe (`fetch_latest_revids`) gets each known page's current `lastrevid`, and
   content is fetched iff the page is new or its lastrevid differs from the
   stored `revid`. `recrawl_after` is only a fallback forced-refresh of unchanged
   pages (>0 to enable; catches re-uploaded media). Content is fetched in batches
   of `BATCH_SIZE` (50). Per crawled page: media download, contributor fetch,
   attribution string, then a single `store_page`.
4. **reconcile deletions** — pages in the DB not seen this run get a cheap
   existence probe; only those the API confirms gone are soft-removed
   (`removed_at` stamped). Pages that merely left categories are kept.

## Key invariants — don't break these

- **MediaWiki version is old (1.30, no CommonsMetadata).** So: `rvslots` is
  ignored (read content from `rev["content"]` with a `slots.main` fallback);
  `extmetadata`/site `rights` are empty — license info comes from `licenses.py`
  parsing File: page wikitext, not the API.
- **The backend 502s on heavy queries.** File: page wikitext (the
  content-bearing query) is fetched separately from imageinfo — `fetch_imageinfo`
  is metadata-only (batch 50); `fetch_file_descriptions` pulls content at
  `DESCRIPTION_BATCH_SIZE` (10) and only for files that pass the media policy.
  Don't merge them back into one `imageinfo|revisions` query. Transient 5xx is
  retried with jittered backoff and logged at DEBUG; only exhaustion warns.
- **HTTP error policy (apply this everywhere, don't ask):**
  - **5xx / network / timeout** (`aiohttp.ClientError`, `asyncio.TimeoutError`):
    *transient* — retry with jittered exponential backoff, log retries at DEBUG,
    warn only on exhaustion (`http_client.Http` does this).
  - **429**: *transient* — wait for `Retry-After`, then retry. Wikipedia
    sends it on long saint runs, and skipping would lose saints.
  - **Other 4xx** (404 deleted/missing, 403, ...): *permanent* — do **not** retry.
    Skip the one bad item, log at DEBUG/WARNING, and keep the batch/loop going.
    One bad object must never derail the whole run.
  - **MediaWiki "soft" errors**: `action=parse`/`action=query` on a missing page
    returns **HTTP 200 with an `error` object**, not a 4xx. Check for `"error"`
    in the JSON and treat it like a 404 (warn + skip), since `raise_for_status()`
    won't catch it.
- **`last_seen` vs `last_crawled` are distinct** — one tracks "still in a
  category," the other "content last fetched." Keep them separate.
- **Recrawl is change-detected via `revid`**, not time. `store_page` must keep
  `revid` accurate (it's compared against the live `lastrevid` probe to decide
  re-fetch). `recrawl_after` is only a fallback; don't make it the primary gate.
- **`pages.categories` is authoritative API membership**, written by
  `store_page`. `mark_seen` must NOT overwrite it (only seeds a placeholder on
  insert) — otherwise non-recrawled pages get downgraded to discovery roots.
- **Media bytes are never stored in the DB** — files are content-addressed on
  disk at `<download_dir>/<sha1[:2]>/<sha1><ext>` (free dedupe). The DB holds
  *references*: `pages.media_paths` (per-page path list) and a `media` table with
  one row per file (`media_id`=sha1, path, mime, source_url, license_name, and
  the `redistribution` enum). Full per-file attribution also goes in a
  `<file>.json` sidecar. The `redistribution` level comes from `licenses.py`
  (`redistribution_level`) — public/free/restricted/prohibited, most permissive
  tag wins, unknown → prohibited.
- **Schema changes need a migration** for existing DBs: Postgres uses
  `ADD COLUMN IF NOT EXISTS`; SQLite needs a guarded `PRAGMA table_info` + `ALTER`
  in `storage_sqlite.apply_schema` (run before the schema script, since indexes
  may reference the new column). Update *both* schema files and *both* backends.
- **One set of SQL** in `storage.py`/`saint_ledger.py` runs on both databases. Use `$n`,
  pass lists and aware datetimes as they are (SQLite stores them as JSON and ISO-8601
  UTC), and put anything without a common spelling on the driver. Writes using
  `RETURNING` go inside `driver.transaction()`, which isn't re-entrant.
- **`pages.revid` is NULL for a page still missing an image** that failed for now;
  that is what makes the next run fetch it again.
- **Be polite**: every outbound request (API, file download, existence probe)
  goes through the shared `RateLimiter`. Don't add un-throttled HTTP calls.

## Licensing (important for this project's purpose)

The scraped data is intended for **redistribution**. OrthodoxWiki text is
dual-licensed **GFDL + CC BY-SA 2.5** (it is *not* NoDerivs). Image licenses vary
per file. The scraper captures `pages.contributors` + `pages.attribution` and
per-file sidecar `licenses` so attribution is possible — preserve this when
changing the crawl. See the README's "Licensing & attribution" section.

## Conventions

- Async throughout; never block the event loop (file writes use
  `asyncio.to_thread`).
- Config is file-based HOCON; add new knobs as typed dataclass fields + a loader
  in `config.py` and document them in `scraper.conf` and the README.
- Logging via the `ortho_scraper.*` logger hierarchy, not `print`. The run is
  heavily instrumented: `scraper.RunStats` accumulates per-run counters and
  `MediaWikiClient.stats` (`HttpStats`) tracks HTTP totals; `run()` logs
  phase banners, per-page `[n/total pct% ETA]` progress, and an end-of-run
  summary (`_log_summary`). When adding work to the pipeline, update the
  relevant counters so the summary stays accurate.

<!-- cce-block-version: 4 -->
## Context Engine (CCE)

This project uses Code Context Engine for intelligent code retrieval and
cross-session memory.

### Searching the codebase

**You MUST use `context_search` instead of reading files directly** when
exploring the codebase, answering questions about code, or understanding how
things work. This is a hard requirement, not a suggestion. `context_search`
returns the most relevant code chunks with confidence scores instead of whole
files, and tracks token savings automatically.

When to use `context_search`:
- Answering questions about the codebase ("how does X work?", "where is Y?")
- Exploring structure or architecture
- Finding related code, functions, or patterns
- Any time you would otherwise read a file just to understand it

When to use `Read` instead:
- You need to edit a specific file (read before editing)
- You need the exact, complete content of a known file path

Other search tools:
- `expand_chunk` — get full source for a compressed result
- `related_context` — find what calls/imports a function

### Cross-session memory — use it actively

This project has persistent memory across Claude Code sessions. **You must
use it both ways: recall before answering, record after deciding.** Memory
that is not recorded is lost; memory that is not recalled does nothing.

**Before answering a non-trivial question, call `session_recall`.**
Especially when:
- The question touches architecture, design, or naming choices
- The user asks "what / why / how did we ..."
- You are about to recommend an approach the team may have already chosen
  or already rejected

Pass a topic phrase, not a single word — e.g. `session_recall("auth flow")`,
not `session_recall("auth")`. Recall is vector-similarity-based, so paraphrases
match. If recall returns relevant entries, lead with them ("Per a prior
decision: ...") instead of re-deriving the answer.

**After making a non-obvious decision, call `record_decision`.** Especially:
- Choosing one library / pattern / approach over another
- Resolving an ambiguity in the spec or requirements
- Establishing a convention the project should follow going forward
- Anything you would not want to re-litigate next session

Format: `record_decision(decision="...", reason="...")`. Keep both fields
short and specific — they are surfaced verbatim at the start of future
sessions.

**After meaningful work in a file, call `record_code_area`.** Especially when:
- You added or substantially modified a function/class
- You traced through a non-obvious flow and want future-you to find it fast

Format: `record_code_area(file_path="...", description="...")`.

Skip recording for trivial reads, formatting changes, or one-off lookups —
the goal is durable signal, not an event log.

### Drilling deeper from a recall hit

`session_recall` results are tagged with the source session id, e.g.
`[turn sid:abc123|n:5]`. To drill in:

- `session_timeline(session_id="abc123")` — walk the per-turn summaries of
  that session in order. Use this when the user asks "what was the
  reasoning?" or "how did we get there?".
- `session_event(event_id=N)` — fetch a specific tool event's raw input
  and output (capped at 4 KB at read time). Use this when a turn summary
  references a tool result you actually need to inspect.

Both are read-only and cheap. Prefer them over re-running tool calls or
asking the user to re-paste context.

### Output style

Respond in compressed style. Drop articles (a, an, the) in prose. Use
sentence fragments over full sentences. Use short synonyms (fix not resolve,
check not investigate). Pattern: [thing] [action] [reason]. [next step].
No filler, hedging, pleasantries, trailing summaries, or restating what
the user said. One sentence if one sentence is enough.

When suggesting code changes, show only the changed lines with 3 lines of
context. Never rewrite entire files. Multiple changes in one file: show each
change separately. Never echo back unchanged code the user already has.

Code blocks, file paths, commands, error messages: always written in full.
Security warnings and destructive action confirmations: use full clarity.
<!-- /cce-block -->
