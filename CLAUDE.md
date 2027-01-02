# CLAUDE.md

Guidance for working in this repository.

## What this is

An async Python 3 scraper that walks configurable [OrthodoxWiki](https://orthodoxwiki.org)
categories and stores page content + attribution metadata in **PostgreSQL or
SQLite** (selectable in config). It downloads per-category media, tracks
crawl/seen times, soft-removes deleted pages, and captures the data needed to
redistribute content with proper attribution.

It talks to the **MediaWiki API** (`api.php`), never scraped HTML.

## Running it

```sh
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
./.venv/bin/python main.py wiki --config scraper.conf        # one pass (good for cron)
./.venv/bin/python main.py wiki --config scraper.conf --loop 6h
./.venv/bin/python main.py wiki --config scraper.conf -v     # debug logging
```

One subcommand per operation: `wiki`, `icons`, `saints`, `enrich`, `life`, `calendar`, `oca`,
`dedupe`, `people`, `books`, `notify`, `stats`, `review`, `all` (wiki→saints→life→calendar→oca→dedupe→people→books→icons→notify
in sequence), `curate`, `export`, `dataset`. See the README's "Usage" section for the full list and
which flags each accepts.

The checks are plain scripts, offline, against SQLite. Run them all, then a small
live crawl for changes to the crawl. Nothing exercises Postgres, so say so when a
change touches SQL:

```sh
./.venv/bin/python -m compileall -q main.py ortho tests
for t in tests/test_*.py; do ./.venv/bin/python -m "tests.$(basename "$t" .py)" || break; done
./.venv/bin/python -m ortho.saints.orthocal
```

For live checks, point a throwaway `.conf` at `backend = "sqlite"`, a `/tmp`
path, and a single small category, and monkeypatch `iter_category_members` to
cap members (see how prior verification was done). **Always send a real
`User-Agent` with a contact email** — MediaWiki etiquette, and the configured
default identifies this scraper.

## Architecture

`docs/DESIGN.md` is the one design document, `docs/adr/` has one record per decision. Update the
first when the design changes; add a record (and mark the old one replaced) when a decision does.
Plans and specs for work in progress are merged into these and deleted when the work lands.

`main.py` is the only code in the root. Everything else is the package `ortho/`; modules are named below
without their folder. Import them by full path (`from ortho.saints import dedupe`), and find files of the
repository from `ortho.ROOT`, never from `__file__`. Run tests from the root, as `python -m tests.test_x`.

| Folder | What is in it |
| --- | --- |
| `ortho/` | `config.py` |
| `ortho/net/` | HTTP, rate limits, MediaWiki |
| `ortho/db/` | queries, both drivers and schemas, `content_store.py` |
| `ortho/wiki/` | the OrthodoxWiki crawl and its licenses |
| `ortho/saints/` | saint sources, calendars, the ledger, `dedupe.py`, `page_match.py` |
| `ortho/icons/` | icon sources, license gate, pipeline |
| `ortho/people/`, `ortho/books/` | people and ties; works, libraries, topics |
| `ortho/dataset/` | building, checking and releasing the data set. Its data (ids, lists, `schema.sql`) is in `dataset/` in the root |
| `ortho/review/` | the `curate` site with its pages, decisions (`curation.py`), runners |
| `ortho/app/` | the app's export, notifications |
| `tests/` | self-checks and their fixtures |

The crawl pipeline lives in `scraper.py`.

- `main.py` — CLI + run/loop orchestration; builds the client, limiter, storage.
- `config.py` — loads the HOCON `.conf` into typed dataclasses. Hand-rolled
  `parse_duration` / `parse_size` (pyhocon parses `7 days` into a `timedelta`
  natively but not sizes; both helpers accept either form).
- `mediawiki.py` — how we talk to MediaWiki: `api_get` (one answer) and `api_pages`
  (continuation), for OrthodoxWiki, Wikipedia, Wikidata and Commons alike. An error that
  comes with status 200 raises `ApiError`, an `HttpError`. Never call `get_json` on an
  `api.php` directly. `MediaWikiClient` is the OrthodoxWiki crawl on top, with the
  `PageContent` / `MediaFile` dataclasses and `classify_media`.
- `wikidata.py` — the only reader of Wikidata: `fetch_entities`, `resolve_qid`, `items_with`, and which
  statements count. Nobody else looks at a rank. A deprecated statement never counts; `ids_of` takes the
  preferred one, `all_ids_of` every one that stands, for what may be true side by side, as feast days are.
  Self-check: `test_wikidata.py`.
- `ratelimit.py` — token bucket (sustained rate + burst) and a concurrency
  semaphore, combined in `RateLimiter` (an async context manager).
- `licenses.py` — maps OrthodoxWiki license templates to normalized license info.
- `orthocal.py` — orthocal.info calendar source (`calendar` subcommand): month
  fetch, rubric denylist, commemoration-string cleaning/normalization. Pure/sync
  except `fetch_tradition_year`; `python3 -m ortho.saints.orthocal` runs its self-check.
- `http_client.py` — every outbound request: limiter, retry policy, `HttpError`
  (`.transient` = worth another run). No other module imports aiohttp
  (`test_http_client.py` enforces it).
- `storage.py` — `Storage`: every query, written once in Postgres SQL (`$1`), plus
  `create_storage()` and `parse_ts`. Saint rows come out with `alt_names` and `feast_day` as
  lists; nobody else decodes them. `db_driver.py` is the seam;
  `storage_postgres.py` (asyncpg) and `storage_sqlite.py` (aiosqlite) are drivers.
- `content_store.py` — `ContentStore`: files named by the sha1 of their actual bytes,
  written atomically, with a refreshed `.json` sidecar. Used by wiki media and icons.
- `scraper.py` — `Scraper.run()`: discover → mark_seen → crawl stale → reconcile
  deletions.
- `curate.py` + `curate.html` + `curation.py` — the `curate` subcommand: a page on
  127.0.0.1 for approving saints and icons, saving to the committed `decisions.jsonl`.
  Ids (`saint:<QID>`, `icon:<sha1 of uri>`) are saved in people's apps; never change them.
  It also decides pairs of names (`pair:<hash>`, status `same`/`different`); its Apply
  button runs `dedupe.apply`, which obeys them. This is the
  one site for every review task: add to it rather than starting another service.
- `audit.py` + `audit.html` — the site's front page. `audit.Model` derives every number, queue and
  page from one `dataset_build.build`, so it shows what a release would contain; `audit.Site.save`
  builds and checks the whole data set with the new decisions before writing them.
  `Site.join`/`separate` decide a pair and hand `main` the names to merge or split in the
  database right away, by the rules of `dedupe.apply`; everything else only writes decisions.
  Signing off (`checked:`) stores `dataset.digest` of each fact seen: changing what `digest`
  covers, or `icon_facts`, un-checks everything a person checked. Only what was on the page may
  be signed off. Page text goes in through `h()` as text, never as HTML. Self-check:
  `test_audit.py`.
- `audit_queue.js` + `audit_pages.js` — loaded before the script in `audit.html`. Answers wait in
  `Outbox` and are saved behind the next question (ADR 0019); `Site.save` returns what each key
  said before, which is what undo saves back, with what its answer wrote as `expect`: `Site.save` refuses
  if that isn't what the file says now, or if it takes back a pair already joined; `curate` refuses pair
  withdrawals while a run holds the lock. Icons go through `/decide` both ways; an undo may approve one
  only after every check of an approval. Two questions share all their decision keys or none.
  `GROUPS` (`audit.py`) needs every queue id; `ONE_KEY` lists the queues where one answer removes
  the item. Self-check: `test_outbox.py` (needs `node`).
- `insights.py` — leads for pairs and calendar entries, disputes, the page Insights. Pure, and
  names only suggest. `Site.summary` runs after every save and has no time to spare: a new
  finding goes into `/insights`. Self-check: `test_insights.py`.
- `runners.py` — the site's Runners page (drawn in `audit.html`). `Runs` starts `main.py` as a
  process, one at a time, with settings as `--set KEY=JSON`; it never writes the config file.
  A new subcommand or a config knob worth changing needs an entry in `RUNNERS`/`_FIELDS` (never a
  secret). Progress is read from log lines like `[n/total pct%`: keep that shape. A run that
  writes saints holds the lock the site's own joins use. The process stops when its stdin
  closes, so nothing crawls without the site. Self-check: `test_runners.py`.
- `saint_rule.py` — `run_saints` approves/rejects clear cases into `decisions.jsonl` with
  `"auto": true`, only for keys with no entry (hand decisions always win, nothing flips).
  A failed Wikidata lookup (`facts is None`) must never count as "not a saint".
  Self-check: `test_saint_rule.py` replays 475 hand decisions.
- `export.py` — `export` subcommand: approved items only, on top of the license gate
  (`Storage.export_*`), into a small SQLite file plus WebP images in `published/icons`.
  Every entry carries a credit. Self-check: `test_curation.py`.
- `dataset_inputs.py` — `gather` reads all that `dataset_build.build` takes (`Inputs`: `Rows` from the
  database, and the files). Building with less is said in `leave_out`. A new input goes in here, not into
  the callers. Self-check: `test_dataset_inputs.py`.
- `dataset.py` + `dataset_build.py` + `dataset_sources.py` + `dataset_release.py` + `saint_ids.py`: the `dataset`
  subcommand, a curated data set built from scratch into `build/dataset` (design:
  `docs/DESIGN.md`). `dataset/schema.sql` has the
  tables, `lists.json` the allowed values, `fields.json` a description of every column (a test
  needs it). Ids in `dataset/saint_ids.jsonl` and fact ids (`dataset.fact_key`) are permanent:
  never change how they are made. A saint is `confirmed`, and so released, only when an
  Eastern Orthodox church keeps them; decisions can't set that, only add the fact behind it.
  `dataset/released.txt` (committed) lists the last
  release: a saint missing without a join or a decision stops the next one.
  `icon` and `depicts` (a person or a calendar entry) come from approved icons only; the evidence is
  the decision, and an icon is signed off on its own page, never with the saint.
  Everybody is a `person`; `sainthood` is a status and `included_for` the reason they are here
  (`commemoration_saint` keeps its name: fact ids contain it). `s`/`p` in an id says how
  somebody came in, never what they are; places have `g`. `link` runs from who gave to who received.
  `dataset/sources.json` has each source's terms, `source:` decisions overrule it. Evidence of
  unknown license is flagged, not hidden: `_public` leaves out only what is held or refused, and a
  release stops while a source it uses is `unsettled`. New crawlers write only to
  `source_record` (`Storage.replace_source_records`), never to `saint_claims`.
  Never write a release into `published/`, which is public. Self-checks: `test_dataset*.py`,
  `test_saint_ids.py`.

### Icon & Saints data layer (subcommands: `saints` / `icons` / `enrich` / `life` / `calendar` / `oca` / `notify` / `stats` / `review`)

A licensing-first consumer data layer independent of the wiki scraper, in the
same DB, **disabled by default** (`saints.enabled` / `icons.enabled`). Two
related but distinct first-class entities — **saints** and **icons** — collected
differently. Powers search/save/follow + notifications.

**Saints = a multi-source claims ledger.** Saints are identified by **Wikidata
QID** and built additively: each source writes *claims* to `saint_claims`, and a
per-field reducer materializes the winners into `saints.*`. Modules:

- `saint_sources.py` — producers. `fetch_saint_records` (Wikipedia bio + Wikidata
  QID/aliases/feast(`P841`)/CC0 description, with a `qid_overrides` correction
  hook). `match_biblical_title` + `build_name_index`/`normalize_name` for OrthodoxWiki enrichment
  are in `saint_names.py`.
  `build_name_index` drops (not first-wins) a normalized name/alias claimed by
  two *different* saint ids — a bare Wikidata alias shared across saints (e.g.
  "John") must never silently misattach a bio; a missed match is safe, a wrong
  one isn't.
- `saint_intake.py` — `run_saints`, `run_enrich`, `run_calendar`, `run_oca`, each `(config, db, http)`;
  `main` only opens the HTTP connection. Rule: a failed request may leave something out but
  never takes away what an earlier run found, so an answer with a gap goes in as
  `Claim(..., complete=False)`. Self-check: `test_saint_claims.py`.
- `saint_intake.run_saints` — Wikipedia spine → `SaintLedger.apply_corrections` →
  `_enrich_from_orthodoxwiki` (reuses crawled `pages`, matches by override→name→
  QID). Logged per saint (`[saints N] …`) with phase + end-of-run summaries
  (`SaintRunStats`). `main.run_review` prints lines for `decisions.jsonl` for the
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
  `feast_day` holds the date of a feast kept on the Gregorian calendar, as orthocal gives it.
  Julian observance = +13 days, added when shown, never stored. The rules are in
  `feast_days.py`: `julian_copies` leaves out
  Wikidata's +13 dates when the same saint has the Gregorian one too. Say Julian and
  Gregorian, not "old" and "new" calendar; Revised Julian counts as Gregorian. Unproven ones are listed by `review`.
  `merge` points the duplicate's `merged_into` at the main saint, whose columns are then
  built from the claims of all its names; `split` undoes it. The row must stay: imports
  find it by name and would otherwise create the duplicate again.
- `saint_life.py` — `life`: birth and repose from Wikidata as `life_event` claims (JSON), which
  the ledger records but doesn't serve; only `dataset_build` reads them. Two that can't both be
  right become `disputed`. Self-check: `test_saint_life.py`.
- `people_sources.py` — `people`: patristic.io, OrthodoxWiki's authors and succession boxes, and
  Wikidata, into `source_record` only, one locator a page; each run replaces what a source said, and a broken answer replaces nothing.
  Wikidata runs last: it asks about the people the others brought in, never about those it brought
  in itself. Never use its SPARQL service, which robots.txt closes: `wikidata.items_with` searches instead.
  `records` is what the data set may use: a source out of `people.sources` is stored but left out. A source whose license nobody knows gives no prose. Self-check: `test_people_sources.py`.
- `people.py` — from those records to people, inside `dataset_build.build`. A reference
  (`wikidata:Q1`, `orthodoxwiki:<page number>`, `patristic.io:<id>`) is joined by a `person:` or `owiki:` decision, else a shared id,
  **never by a name**: a name only makes a lead (`page_match.Finder`), and whoever has one waits in
  `Built.undecided`. `WAITING` ties stay out until the Origen pilot is judged; `UNCHECKED` sources only
  suggest. Self-check: `test_people.py`.
- `work_sources.py` — `books`: OrthodoxWiki's Texts, Wikidata and the Library of Congress into `source_record`
  (kinds `work`, `holding`). The library is asked per author, unread ones first, so a stopped run resumes; a
  partly failed answer adds and removes nothing. Keep its 3 seconds. Self-check: `test_work_sources.py`.
- `open_library.py` — Open Library's monthly files, which the owner downloads, to `holding`s. Never ask its API: its rules
  forbid bulk use. An author is ours by an id, never by a name; take titles and subjects only, no descriptions. Self-check: `test_open_library.py`.
- `works.py` — from those to works, inside `dataset_build.build`. Same id or a `work:` decision joins; a library book joins
  a work of the same author only when exactly one has its title. Of a modern writer the Library of Congress also adds English titles
  Wikidata lacks; Open Library adds none, only `Works.leads`. `dataset/readings.jsonl` (our own list, paired by Claude, to be checked on the site) says where a work can be
  read, as `edition` facts: `imported` only under the same title. A book never brings in its author. Work ids
  (`w`) are permanent, in `dataset/work_ids.jsonl`, which only a release or a decision naming one fills.
  Self-check: `test_works.py`.
- `topics.py` — `dataset/topics.jsonl` (ids `t`, permanent) and `dataset/questions.jsonl`. Only a topic with a `topic:` decision
  whose `says` is the digest of its line counts. A heading gives an `imported` `work_topic`, a title only a
  `suggested` one. Topics, questions and suggestions are approved by the owner, never by a program; don't
  change a question, or a wording to pass one. Self-check: `test_topics.py`.
- `page_match.py` — leads, and sorting OrthodoxWiki's pages for `enrich`, which attaches a page by decision, page
  number (Wikidata P7819) or name, the last only in a saint category. Pages in `_BOOKS` categories (they come with Texts) need a
  saint category or a decision, or Jesus and the Gospels would get another life. Self-check: `test_page_match.py`.
- `feast_text.py` — reads the feast days an article states, for `saints` and `enrich`. They are
  `stated_feast` claims, recorded but never served: a day reaches the app only when a person
  accepts it in `curate` (queue "Approved saints without a feast day"), as a `feast:` decision.
  Missing a day is fine, a wrong one costs trust. Self-check: `test_feast_text.py`.
- `oca.py` — `oca`: oca.org's calendar, titles and dates only (its texts are "all rights
  reserved"), one request per 10 seconds as its robots.txt asks: never make that a setting.
  A run reads `oca.pages_per_run` pages and imports the days it has; days not read yet withdraw
  nothing. `feast_days.is_calendar` says which sources are churches' calendars.
  Entries on one day are different people (`saint_names.told_apart`); a name only oca.org gives
  that may be a known saint gets no saint in the data set (`saint_names.maybe_known`).
  Self-check: `test_oca.py`.
- `saint_names.py` — reading a name (`read_name`, `fold`) and weighing two saints (`evidence`, from
  `LIKELY` on more than a name; `conflict`). Pure; everybody who compares names uses it. `plan` decides
  which names are one person, from first name, epithet, feast day, death year and where Wikipedia
  redirects the name.
- `saint_identity.py` — `Identities(rows, decisions)`: who is one saint once the decided pairs are carried
  out (`main`, `holds`, `open`, `split`, `join`). Pure, and the only place that works this out.
  Self-check: `test_saint_identity.py`.
- `dedupe.py` — joins and splits names in the database: `apply(db, http, decisions)` carries out people's
  pairs, then `plan`; `preview` only looks (`--dry-run`, `review`, `curate`). Runs after `saints` and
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
  create; unlinked ones retried) → `store_icon` → `notifications.icon_added`, also for a late link.
- `notifications.py` — daily job; recurring events match `MM-DD`, once per day per user.
  New icons: one event per *icon*, sent for `ICON_NEWS_DAYS` to whoever followed one of its
  saints by then, one message per user per pass, never twice. Self-check:
  `test_notifications.py`. Reads `saints.feast_day` (a JSON array) via
  `sync_recurring_events`.

**The calendar is a third saint source, and the odd one out** (`orthocal.py` +
`saint_intake.run_calendar`, `docs/adr/0004-church-calendars.md`). orthocal.info's per-day
`saints[]` is the fixed Menaion — cyclical, so one **leap** year (Feb 29 has a
commemoration) is the whole calendar. The greatest saints (Nicholas, George) are only in
`feasts[]`, mixed with days that move with Pascha: the ones on the same date in the next
year too are taken. 48 requests (12 months × 2 years × 2 traditions,
`slavic`+`greek`, each its own `sources` row so tradition stays recoverable per
claim). Unlike every other saint path it is **not QID-anchored**: entries are
bare strings, automated QID resolution was measured and rejected (wbsearchentities
finds ~10%; Wikipedia full-text is ~50% *wrong* and fails silently), so the
verbatim string is `canonical_name` and `qid` stays NULL. It writes exactly two
claims, `feast_day` + a cleaned `alt_names` — both FACT_FIELDS, **never prose**
(the API's `stories` is never fetched). ~1600 of its ~1625 commemorations are
saints the Wikipedia spine doesn't have; `dedupe` joins the rest to the saint they
name. `feast_days.feast_divergences` flags saints whose orthocal and Wikidata
dates share nothing (a union field can't self-correct).

**Decisions** (`decisions.jsonl`, `curation.py`): everything a person decided, one line
each: approvals, pairs, and corrections (`feast:`, `qid:`, `owiki:`, `orthocal:`; README
"Corrections & review" has the table). Never in config, which refuses a `corrections`
block. Lines are appended, the last one for a key wins, and an impossible line stops the
run. `run_once`/`run_readonly`/`curate` turn it into `config.corrections` on every pass.
Feast corrections enter the ledger as a `curated` source at `CURATED_WEIGHT`; `remove`
also suppresses a wrong value from another source (e.g. a bad Wikidata `P841` claim) —
`days` alone can only add, since `feast_day` is a union field.

Invariants here: **only `crawl_status='approved'` is servable** (icons); the gate
fails closed; **the saint export threshold is `qid IS NOT NULL OR feast_day IS
NOT NULL`** — deliberately not `qid` alone, or the ~1600 QID-less calendar saints
would drop out of the servable set (the app is stricter: `curate` offers only saints
that pass `curation.can_ship`: a QID and a credited bio); **different saint fields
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
  - **429**: *transient* — wait for `Retry-After` (30s, doubling, if absent), then retry;
    every request to that host waits along. A crawl batch that still fails is skipped
    until the next run. Wikipedia
    sends it on long saint runs, and skipping would lose saints.
  - **Other 4xx** (404 deleted/missing, 403, ...): *permanent* — do **not** retry.
    Skip the one bad item, log at DEBUG/WARNING, and keep the batch/loop going.
    One bad object must never derail the whole run.
  - **MediaWiki "soft" errors**: `action=parse`/`action=query` on a missing page
    returns **HTTP 200 with an `error` object**, not a 4xx. Check for `"error"`
    in the JSON and treat it like a 404 (warn + skip), since `raise_for_status()`
    won't catch it. `mediawiki.api_get` does this check: catch `HttpError`.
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

## Output style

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
