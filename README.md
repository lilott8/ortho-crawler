# OrthodoxWiki Scraper

An async Python 3 scraper that walks a configurable list of
[OrthodoxWiki](https://orthodoxwiki.org) categories and stores page content in
either **PostgreSQL** or **SQLite** (selectable in the config). It talks to the
MediaWiki API (not rendered HTML), rate-limits itself, and only re-crawls a page
once a configurable amount of time has passed since it was last fetched.

## How it works

1. **Discover** — for each configured category, enumerate its members via the
   MediaWiki `categorymembers` API, optionally descending into subcategories up
   to a configurable depth.
2. **Mark seen** — every discovered page's `last_seen` timestamp is bumped (and
   new pages are inserted) so you always know when a page last appeared in a
   category.
3. **Crawl only what changed** — a cheap metadata probe (`prop=info`, no content)
   gets each previously-seen page's current `lastrevid`. A page's full wikitext is
   re-fetched **only if it's new or its revision id changed** since we stored it;
   unchanged pages are skipped without downloading their content. `recrawl_after`
   is an optional fallback that also refreshes unchanged pages once they're that
   old (set it to `0` to rely purely on change detection). Content is fetched in
   batches of 50 and upserted. Each crawled page also gets its **author list and
   a ready-to-use attribution string** (see
   [Licensing & attribution](#licensing--attribution)).

4. **Download media** — when a page is crawled, its media (images, audio,
   video, documents) is fetched according to the per-category media policy. Only
   the media classes you opted into for that page's categories are downloaded.
   Files are saved to disk content-addressed by sha1 (so a file shared across
   pages is fetched once), and the page row records just their local paths. See
   [Media](#media-downloads) below.
5. **Reconcile deletions** — after crawling, any page we have on file but did
   *not* observe in this run's category listings is a "disappeared" candidate.
   We run a cheap existence probe against the API and **soft-remove** (stamp
   `removed_at`) only the ones the wiki confirms are gone. Pages that still
   exist but merely left your categories are kept. If a removed page later
   reappears in a category, it is automatically un-removed. Toggle with
   `scraper.reconcile_deletions` (default `true`).

Concurrency is bounded by an async token-bucket rate limiter
(`requests_per_second` + `burst`) plus a `max_concurrency` semaphore, so it
stays polite regardless of how many batches run in parallel.

## Setup

```sh
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
```

Edit [`scraper.conf`](scraper.conf) — pick your storage backend, set the
categories you want, the recrawl window, and rate limits.

### Choosing a backend

Set `database.backend` to `"postgres"` or `"sqlite"`.

- **SQLite** (zero setup): just set `database.path`. The file and schema are
  created automatically on first run — nothing else to install.
- **PostgreSQL**: set `host`/`port`/`name`/`user`/`password`. The schema is
  applied automatically on startup, but you can also load it manually:

  ```sh
  createdb orthodoxwiki
  psql orthodoxwiki -f ortho/db/schema.postgres.sql
  ```

## Quick start

After [setup](#setup), open the site:

```sh
./.venv/bin/python main.py curate      # http://127.0.0.1:8765, Ctrl-C to stop
```

1. **Runners**: press Start on a job, or on "Run all" for every job the config file has on.
   Import people and books before you sign anything off.
2. **Overview**: "Continue" opens the next thing to decide. Each answer button shows its key.
3. **Approve for the app**: choose the saints and icons the app gets.
4. Commit `decisions.jsonl` and `dataset/saint_ids.jsonl`: your answers can't be rebuilt.

To run crawlers from a terminal or cron instead:

```sh
./.venv/bin/python main.py all                             # every enabled job, once
./.venv/bin/python main.py wiki                            # only one
./.venv/bin/python main.py saints --set saints.enabled=true
./.venv/bin/python main.py all --loop 6h                   # again 6 hours after each pass
```

`scraper.conf` has every source but `wiki` off: set its `enabled` to `true`, or use `--set` as
above for one run. A job's own Start on the Runners page does that for you; "Run all" skips what is
off. Icons also need a source switched on under `icons.sources`. Don't run crawlers in both places
at once, and restart the site after a terminal run.

More: [every command](#usage), [the site](#audit-the-data-set-curate),
[Runners](#run-everything-from-the-site-runners), [releasing the data set](#the-data-set-dataset),
[exporting for the app](#choosing-and-exporting-the-apps-catalog).

## Usage

Each thing the scraper can do is its own subcommand — `wiki`, `icons`,
`saints`, `enrich`, `life`, `calendar`, `oca`, `dedupe`, `people`, `books`, `notify`, `stats`, `review`, `all`, `curate`, `export`, `dataset`. All of them
share `-c/--config`, `--set` and `-v/--verbose`; the ingest subcommands (`wiki`,
`icons`, `saints`, `enrich`, `life`, `calendar`, `oca`, `dedupe`, `people`, `books`, `notify`, `all`) also share `--loop` for a
continuously-running process, and `icons`/`all` additionally take
`--force-recrawl`.

```sh
# OrthodoxWiki category scraper:
./.venv/bin/python main.py wiki --config scraper.conf

# Run continuously, sleeping between passes:
./.venv/bin/python main.py wiki --config scraper.conf --loop 6h

# Debug logging:
./.venv/bin/python main.py wiki --config scraper.conf -v

# Licensed Icon & Saints ingestion (Met / Wikimedia / Wikipedia / WikiArt / ICONSAINT):
./.venv/bin/python main.py icons --config scraper.conf
# ...add --force-recrawl to re-fetch every stored icon (ignores recrawl_after).

# Saints: identity (Wikidata QID) + licensed bios + aliases + feast days,
# merged from Wikipedia and OrthodoxWiki via the claims ledger:
./.venv/bin/python main.py saints --config scraper.conf

# OrthodoxWiki enrichment only (skips the Wikipedia ingest phase; reuses
# saints/pages already in the DB — handy after a fresh `wiki` crawl):
./.venv/bin/python main.py enrich --config scraper.conf

# When and where saints were born and died, from Wikidata (for the data set):
./.venv/bin/python main.py life --config scraper.conf

# The Orthodox Church in America's calendar, ten minutes of it a run:
./.venv/bin/python main.py oca --config scraper.conf

# Orthodox feast days from the orthocal.info calendar (the fixed Menaion) —
# also the source of ~1600 commemorations the Wikipedia roster doesn't have:
./.venv/bin/python main.py calendar --config scraper.conf

# Join different names of one saint. Also runs after `saints`, `calendar` and `oca`.
# --dry-run only lists what it would join:
./.venv/bin/python main.py dedupe --config scraper.conf --dry-run

# Writers, teachers, offices and who taught or ordained whom (for the data set):
./.venv/bin/python main.py people --config scraper.conf

# What they wrote, and what it is about (for the data set). Names a source to read only that:
./.venv/bin/python main.py books --config scraper.conf
./.venv/bin/python main.py books loc --config scraper.conf

# Daily follower-notification job (feast/nameday/veneration/new-icon):
./.venv/bin/python main.py notify --config scraper.conf

# Read-only coverage report (saints with bios/feast days, needs-review, icons):
./.venv/bin/python main.py stats --config scraper.conf

# Read-only worklist: lines for `decisions.jsonl` for the needs-review pile:
./.venv/bin/python main.py review --config scraper.conf

# Everything in one supervised process (wiki, saints, life, calendar, oca, dedupe, people, books, icons,
# then notify — 'enrich' is skipped, 'saints' already covers it):
./.venv/bin/python main.py all --config scraper.conf --loop 6h
```

Each subcommand's own `--help` lists exactly the flags it accepts (e.g.
`main.py icons --help` shows `--force-recrawl`; `main.py stats --help` won't,
since a read-only report has no recrawl to force). See
[Icon & Saints data layer](#icon--saints-data-layer).

## Choosing and exporting the app's catalog

Only approved items reach the app. The license gate checks rights, not subject, so it
happily passes things that aren't saints or icons.

`saints` decides the clear cases itself ([`saint_rule.py`](ortho/saints/saint_rule.py)): a person or
group with a feast day, a canonization status, or saintly wording in the bio is approved;
anything else that isn't a person is rejected; the rest waits for you. **Approved saints
ship with the next export even if nobody has looked at them.** The rule finds saints, not
specifically Orthodox ones. Icons are always decided by hand.

```sh
# 1. Decide saints, icons and possible duplicates at http://127.0.0.1:8765, "Approve for the app"
./.venv/bin/python main.py curate

# 2. Write the app's database and the resized images
./.venv/bin/python main.py export --output app.db
```

- **To find someone**, search by name in `curate`; it covers other names too, and
  everything already decided.
- **To check automatic decisions**, show "Approved" or "Rejected" in `curate`; they come
  first and are labelled. A decision, yours or automatic, is never changed by a later run;
  to have the rule decide again, delete its lines.
- **`decisions.jsonl`** holds the decisions. Commit it: the database can be rebuilt from
  its sources, the decisions can't. Items are keyed by Wikidata id or a hash of the
  icon's address, never by row id.
- **To check possible duplicates**, choose "Possible duplicates" in `curate`. "To decide"
  has the pairs `dedupe` wasn't sure about; "Joined automatically" has the ones it joins by
  itself, weakest evidence first. Answer "Same person" or "Different people", then press
  "Apply to the database" (the same as running `dedupe`). Your answer always wins, and can undo a join.
- **`app.db`** holds approved text, icon-saint links and credits. In the app's repo, run
  `python3 tools/import_catalog.py path/to/app.db`.
- **`published/icons/`** holds the images (WebP, 1200 px). Commit it; the "Icon images"
  workflow publishes it to GitHub Pages. In the repo's settings, Pages must be on with
  "GitHub Actions" as the source.
- **To take an image down**, reject it in `curate`, export, and push. Images that are
  merely no longer used stay, because installed app versions still ask for them.

Only saints with a Wikidata id and a licensed bio can be approved for now, so calendar
saints that have just a name and date are left out.

Check it with `./.venv/bin/python -m tests.test_curation` and `tests.test_saint_rule`, which
replays 475 decisions made by hand.

### Checks

Everything in `tests/`, and `ortho/saints/orthocal.py`, is a script that needs no internet:

```sh
for t in tests/test_*.py; do ./.venv/bin/python -m "tests.$(basename "$t" .py)" || break; done
./.venv/bin/python -m ortho.saints.orthocal
```

They run against SQLite only; nothing here exercises PostgreSQL.

## Configuration

All configuration lives in a HOCON `.conf` file. See
[`scraper.conf`](scraper.conf) for the annotated defaults. Key settings:

| Key | Meaning |
| --- | --- |
| `scraper.categories` | Category names to crawl (no `Category:` prefix). |
| `scraper.recurse_subcategories` / `max_subcategory_depth` | Whether and how deep to descend into subcategories. |
| `scraper.recrawl_after` | HOCON duration (`7 days`, `12 hours`, or `0` to disable). Fallback that forces a refresh of *unchanged* pages once this old; changed pages are always re-crawled via the lastrevid probe regardless. |
| `scraper.reconcile_deletions` | After each run, soft-remove pages the wiki confirms are deleted. |
| `scraper.media.*` | Per-category media downloading — see [Media](#media-downloads). |
| `scraper.attribution.*` | Licensing/credit metadata — see [Licensing & attribution](#licensing--attribution). |
| `scraper.rate_limit.*` | Sustained req/s, burst allowance, and max concurrent requests. |
| `scraper.http.*` | Per-request timeout, retry count, and backoff base. Also used by `saints`, `enrich`, `life`, `calendar`, `oca` and `people`. |
| `people.enabled` / `people.sources` | Whether `people` runs, and what it reads: `patristic`, `orthodoxwiki`, `wikidata`. Its speed is `saints.rate_limit`. |
| `database.backend` | `"postgres"` or `"sqlite"`. |
| `database.path` | **DB storage path** — SQLite database file. Required with the SQLite backend; an unknown `database.` key is refused. |
| `database.host`/`port`/`name`/`user`/`password`/`pool_*` | PostgreSQL connection and pool sizing. |
| `scraper.media.download_dir` | **File storage path** — directory for downloaded media. |

**Storage paths.** The DB file path (`database.path`, SQLite backend) and the
media file directory (`scraper.media.download_dir`) both support `~` and
`$ENV_VAR` expansion and may be relative or absolute (e.g. `~/ortho/data.db`,
`/srv/ortho/media`). Parent directories are created automatically on first run.

## Schema

See [`schema.postgres.sql`](ortho/db/schema.postgres.sql) and
[`schema.sqlite.sql`](ortho/db/schema.sqlite.sql). The `pages` table is keyed on the
MediaWiki `pageid` and tracks `first_seen`, `last_seen`, and `last_crawled`
separately so re-crawl decisions and "still in category" observations are
independent. (`categories` reflects a page's full API category membership,
written when its content is crawled.) `removed_at` is `NULL` for active pages
and set when the wiki confirms a page was deleted; active rows are simply those
`WHERE removed_at IS NULL`. `media_paths` lists the on-disk paths of media
downloaded for the page — the files themselves are never stored in the DB.
`contributors` and `attribution` hold the page's authors and a ready-to-use
credit line (see [Licensing & attribution](#licensing--attribution)).

The `media` table has one row per downloaded file (the bytes stay on disk),
including a `redistribution` enum column (`public`/`free`/`restricted`/`prohibited`)
so you can query files by how freely they may be shared.

The `source_record` table is for crawlers still to come: each row is one fact as one page of
one source states it, with its license and credit. Nothing fills it yet.

## Licensing & attribution

OrthodoxWiki text is **dual-licensed GFDL + Creative Commons Attribution-ShareAlike
2.5** ([OrthodoxWiki:Copyrights](https://orthodoxwiki.org/OrthodoxWiki:Copyrights)).
BY-SA permits redistribution and derivatives **provided you attribute the authors
and share derivatives under the same license**. The scraper captures the data you
need to do that:

**For each page** (stored in the DB):

- `contributors` — the full list of page authors, from the MediaWiki
  `contributors` API (configurable via `scraper.attribution.fetch_contributors`).
- `attribution` — a ready-to-use credit line combining title, authors, source
  URL, the exact revision permalink, the history-page link, and the license,
  e.g.:

  > "Abbot" by Magda, Pistevo, Dcndavid, … . Source: https://orthodoxwiki.org/Abbot
  > (revision 121805, permalink: …?oldid=121805; full history: …&action=history).
  > OrthodoxWiki, licensed under CC BY-SA 2.5 <…> and GFDL.

**For each downloaded media file**, the `media` table records a `redistribution`
level (`public`/`free`/`restricted`/`prohibited`) plus `license_name`, and a
`<file>.json` **sidecar** is written next to the file with the full detail.
⚠️ **Image licenses frequently differ from the
article text** — so each sidecar records the data to determine the file's own
license: `title`, `source_url`, `description_page` (the File: page, which states
the license), `uploader`, `sha1`, `mime`, `description_wikitext` (the File: page
wikitext), and a parsed **`licenses`** list.

The `licenses` list is produced by [`licenses.py`](ortho/wiki/licenses.py), which maps
OrthodoxWiki's license templates (`{{cc by-sa}}`, `{{gfdl}}`, `{{pd}}`,
`{{fairuse}}`, `{{cc by-nc-nd}}`, `{{oca}}`, `{{damickcopy}}`, …) to a normalized
`{name, url, free, note}`. The **`free`** flag means "freely redistributable,
including derivatives"; non-commercial, no-derivatives, fair-use, permission-only,
and unverified tags are `free: false` — **review those before redistributing**.
If `licenses` is empty, no known tag was recognized: fall back to
`description_wikitext` / `description_page`.

License strings, site name, and the image-license note are set under
`scraper.attribution` in the config, so you can adjust them if you point the
scraper at a different wiki.

## Media downloads

You choose **what media to download for which categories**. The `scraper.media`
block has a global `default` policy plus per-category overrides:

```hocon
media {
  enabled = true                 # master switch
  download_dir = "media"         # files stored content-addressed by sha1
  max_file_size = 25 MB          # skip larger files (metadata still recorded); 0 = no limit

  default { download = false, types = [] }

  categories_policy {
    Saints      { download = true, types = [image] }
    Feasts      { download = true, types = [image, audio] }
    Monasteries { download = true, types = [image] }
  }
}
```

- **`types`** is any of `image`, `audio`, `video`, `document`, `other`, or
  `all`. Each file is classified by its MIME type (with an extension fallback).
- A page reached by **recursing into subcategories** inherits the policy of the
  configured root category it descends from. A page found under **several**
  categories gets the **union** of their allowed media types.
- Media is (re)fetched when a page's *content* is crawled — i.e. when the page
  is new or its revision changed (or on a `recrawl_after` forced refresh). So a
  changed media policy takes effect for a page on its next content crawl; to pull
  in re-uploaded images on otherwise-unchanged pages, rely on `recrawl_after`.
  A page whose image failed for now (server error, timeout) is crawled again on the
  next run; its stored `revid` stays empty until then.
- Files are saved at `<download_dir>/<sha1[:2]>/<sha1><ext>` and **deduplicated**
  by sha1: a file shared across many pages is downloaded only once. Downloads go
  through the same rate limiter as everything else.
- **The database never stores the files themselves**, only references. Each
  page's `pages.media_paths` column lists the paths to its downloaded media, and
  a `media` table holds one row per file (`media_id` = sha1, `local_path`,
  `mime`, `source_url`, `license_name`, and the **`redistribution`** enum). The
  bytes live on disk under `download_dir`. A file skipped for exceeding
  `max_file_size` (or that fails to download) simply doesn't appear.
- **`redistribution`** classifies how freely each file may be shared, derived
  from its license tags: `public` (PD) → `free` (GFDL, CC BY-SA) → `restricted`
  (NC/ND, permission-only) → `prohibited` (fair-use, unverified, or unrecognized).
  Most permissive tag wins; unknown defaults to `prohibited`. It's a real
  queryable column, e.g. `SELECT * FROM media WHERE redistribution = 'prohibited'`.

## Icon & Saints data layer

A second, licensing-first pipeline (independent of the wiki scraper) that builds
a consumer-facing data layer of **saints and icons** from sources that grant
reuse — so the product can let users search, save, and *follow* a saint or a
specific icon and be notified of feast days, veneration days, and newly added
icons. It lives alongside the wiki scraper in the same database and is **disabled
by default**.

**Hard rule: nothing is served unless its license is verified.** Every record
passes a **license gate** ([`license_gate.py`](ortho/icons/license_gate.py)) at ingestion
time that marks it `approved`, `quarantined`, or `rejected`. Only `approved`
icons get their image downloaded, and an app must query
`WHERE crawl_status = 'approved'`. The gate **fails closed** — anything it can't
positively classify is quarantined (kept for audit, never surfaced).

### Sources

| Source | License handling |
| --- | --- |
| **Met Open Access** (`met_api`) | Public-domain **per object** — `isPublicDomain` is checked on every record; non-PD → quarantined. |
| **Wikimedia Commons** (`wikimedia`) | Per-file license tag (from `extmetadata`) checked against a configured `allowed_licenses` allowlist. |
| **Wikipedia category** (`wikipedia`) | Walks an article category (e.g. `Category:Eastern Orthodox icons`, recursing subcats to `subcat_depth`) and takes each article's **lead image** — the icon. Images are Commons-hosted, so licensing is the same per-file `extmetadata` allowlist as `wikimedia`; the article title is a strong saint hint. |
| **WikiArt** (`wikiart`) | Paginated painting search; needs an API key (`api_key = ${?WIKIART_API_KEY}`). Licensing is murky and the API exposes no clean per-image license, so the gate is **fail-closed (stub)**: records are **crawled** but land `quarantined` until promoted via a `license_policies` rule or per-record override. Per-source rate budget (free tier: 4/s, 400/hr). |
| **ICONSAINT** (`iconsaint`) | Blanket **CC BY** grant verified via the companion paper (DOI 10.3390/info17040340). Images-only; attribution is **required** per image. Read from a *local* checkout — point `icons.sources.iconsaint.dataset_path` at it **after** the 5-minute manual check that the repo's own LICENSE doesn't conflict with the paper's CC BY. |

Commercial monastery/store sites and (by default) archdiocese sites are excluded
as unlicensed; a per-record human override is available (see below).

### How it works

1. **Source rows** are seeded from config into the `sources` table. Editing a
   source's `base_license` invalidates its cached approvals — affected icons are
   re-flagged `pending_license_check` on the next `icons` run.
2. **Adapters** ([`icon_sources.py`](ortho/icons/icon_sources.py)) pull raw records and
   surface only the license signal the gate needs; all HTTP is rate-limited.
3. **The gate** classifies each record. Precedence: a per-record
   `license_overrides` row → a per-type `license_policies` rule → the automated
   gate (all auditable, kept separate).
4. **Saint linkage (many-to-many).** Adapters emit a best-effort saint hint
   (ICONSAINT labels; a `guess_saint_name` from titles). The pipeline resolves it
   to a Wikidata QID and links the icon **only to an already-seeded saint** (it
   never creates saints), via the `icon_saints` join — an icon may depict several
   saints and a saint many icons. No clean match → the image is still stored, the
   link left for review.
5. **Approved** icons get their image fetched into content-addressed storage
   (`icons.download_dir`, deduped on disk by sha1, with a `.json` attribution
   sidecar) — never hotlinked; the local path is stored in `icons.local_path`.
   An icon is one *rendition*, identified by `(source, uri)` (last-write-wins);
   `sha1`/`etag` are stored attributes, not merge keys (no cross-source dedup).
6. **Later runs** make three separate decisions about an icon we already have:
   - *Licence*: checked every run, so a changed gate, policy, override or upstream
     licence applies at once.
   - *Image*: fetched again once it's older than `icons.recrawl_after` (0 = never),
     with `--force-recrawl`, or when the file is missing. `If-None-Match` skips
     unchanged bytes. If fetching fails, the image we have stays. An icon without
     one is quarantined: `image_unavailable` is tried again next run,
     `image_unusable` (gone, refused, too large) only when due or forced.
   - *Saint link*: approved icons without one are looked up again, up to 200 names
     a run.
7. When an icon is newly approved, or linked to a saint later on, the pipeline writes one
   `new_icon_added` event for the icon. `notify` works out who hears of it.

**Tags.** A shared `tags` vocabulary links to both icons (`icon_tags`) and saints
(`saint_tags`) — many-to-many — so a tag like `theotokos` can sit on both and
relate them. Populated via the storage API (`link_icon_tags` / `link_saint_tags`).

### Notifications

`notify` runs a daily job ([`notifications.py`](ortho/app/notifications.py)),
decoupled from crawl cadence. It matches recurring events (feast/nameday/
veneration) on `MM-DD` and notifies each follower once per day (re-running the job is
safe). New icons are news for 7 days, so a missed run is caught up: whoever already
followed one of the icon's saints gets one message per run listing all of them, and hears
of an icon only once.
Delivery is pluggable (a `dispatch` callable; the default logs) — push/email
infra is out of scope. **Feast dates are now populated by `saints`** (from
Wikidata `P841`), and `sync_recurring_events` materializes the events from any
saint with a `feast_day`; saints whose Wikidata entry has no feast day stay
NULL (and uncounted) until a future producer or a curated override fills them.

> **Text vs. images are licensed independently.** An approved image does **not**
> approve a bio: `saints.bio_text` is withheld while `saints.bio_license` is NULL.

### Config

See the `icons { … }` block in [`scraper.conf`](scraper.conf) for fully
annotated defaults. Enable the layer with `icons.enabled = true` and enable at
least one source under `icons.sources`. Each source carries its
`base_license`, `requires_per_item_check`, `allowed_licenses` (Wikimedia),
`attribution_template`, and per-adapter crawl scope (`queries` / `max_objects`,
`search_terms` / `max_files`, or `dataset_path` / `manifest`). The layer has its
own `rate_limit` and `http` blocks (separate budget — different hosts).

## Saints: multi-source claims (`saints`)

Saints are built by merging signals from several sources into one record, keyed
by **Wikidata QID** where there is one (so "St. John Chrysostom" and "John
Chrysostom" are the same saint). Each source contributes *claims* to a
`saint_claims` ledger; a per-field reducer folds them into the servable
`saints.*` columns. [`docs/DESIGN.md`](docs/DESIGN.md) has
the full design.

Two of the three sources — Wikipedia and OrthodoxWiki — are article-shaped and
QID-anchored, and are covered below. The third,
[the calendar](#the-calendar-source-calendar), is not: it is keyed by
commemoration string and supplies most of the roster by count.

What a `saints` run does:

1. **Wikipedia (the content spine).** For each saint in the configured list
   articles, fetch its Wikidata QID, **bio** (CC BY-SA, attributed),
   Wikidata **aliases** (`alt_names`, multi-valued), **feast days** (`P841` →
   MM-DD, multi-valued — a saint may have several feast traditions), and a CC0
   Wikidata **description** (a core-data one-liner for list views). A name with no
   QID is kept as **needs-review** (`qid IS NULL`), never wrongly merged.
2. **OrthodoxWiki enrichment** (if `orthodoxwiki_weight > 0`). Reuses pages
   already crawled by `wiki` — no extra crawl. Matches each page to an
   existing saint by name/alias, then as a biblical figure ("Apostle Jason"),
   then by QID, and contributes a CC BY-SA 2.5 bio. It **wins** when it tells a
   full story (1,000 characters or more); a shorter one only fills in where
   Wikipedia has nothing. A name/alias shared by two *different* saints (common
   with bare Wikidata aliases) is ambiguous and matches neither — a missed
   match is safer than silently attaching the wrong saint's bio. Run
   **`enrich`** to redo just this phase (e.g. after a fresh `wiki` crawl)
   without re-fetching the Wikipedia roster.

The bio is the saint's **life**, not the article's opening
([`saint_story.py`](ortho/saints/saint_story.py)): whole paragraphs in the source's own words, up
to about 4,000 characters. Feast dates, shrines, name origins, hymns and references
are left out. A longer life keeps its beginning, its ending and the paragraphs where
the most happens. `review` lists approved saints that still have little to read.

The run is logged per saint — `[saints N] <name> | qid=… bio=… feast=… alias=…
desc=…` — with phase summaries and an end-of-run banner, so a long crawl is
observable in real time.

Merge rules: **per-field reducers**, not a single overwrite. Scalar fields
(`bio`) take the highest-weight *license-cleared* claim; multi-valued fields
(`alt_names`, `feast_day`) union all values in weight order. A tie (two claims
at the same weight) is broken by ledger insertion order, deterministically —
the reducer's fetch is `ORDER BY id`, not left to the database's unspecified
scan order. **Facts** (`feast_day`, names, the CC0 `description`) are servable
without a license; **prose** (`bio`) is withheld unless a license is captured —
so `saints.bio_text` is served only when `saints.bio_license` is set.
(Different fields carry different licensing contracts — that's by design.)

**Feast days are stored for the Gregorian calendar**, as orthocal gives them: Nektarios is
`11-09`. For a church that keeps the Julian calendar, add 13 days when showing it (`11-22`).
Wikidata mixes in those later dates without saying so, so a date is left out when the same
saint also has the one 13 days earlier, unless orthocal or a correction gives it. The claim
itself stays in the ledger.

Configure it in the `saints { … }` block of [`scraper.conf`](scraper.conf):
`enabled`, `wikipedia_articles` (article **titles**, not URLs), `extra_articles` (articles
about saints that none of those lists names, read first), `max_records`,
the source weights `wikipedia_weight` / `orthodoxwiki_weight`, and `rate_limit`
(politeness for the Wikipedia/Wikidata HTTP calls). Coarse, per-type licensing
overrides live in the top-level `license_policies` list.

### The calendar source (`calendar`)

[orthocal.info](https://orthocal.info) is the third saint source, and the only
one built around the **liturgical calendar** rather than around articles. It
supplies the fixed Menaion: for each day of the year, who is commemorated. Two
things come out of it — authoritative Orthodox feast dates for saints you
already have, and roughly **1600 commemorations the Wikipedia roster doesn't
have at all**, which is what makes a "who is commemorated today" view possible.

One leap year is the entire calendar: the data is cyclical (of 908 slavic
commemorations, exactly 2 differed between 2024 and 2025, and both were
liturgical rubrics). The greatest saints are listed apart, among feasts that move with
Pascha, so the next year is read too and only feasts on the same date in both are kept.
A run is **48 requests** — twenty-four whole-month calls per
tradition — and takes about 25 seconds.

Two design points worth knowing, because they're unusual for this codebase:

- **Commemoration strings are the identity, verbatim.** orthocal returns bare
  strings (`"St Athanasius the Great, Patr. of Alexandria"`) with no
  identifier, and automated resolution to a Wikidata QID was measured and
  rejected — `wbsearchentities` finds nothing for ~90% of them, and Wikipedia
  full-text search silently returns a *wrong* QID about half the time
  (`Helikonis the Martyr` → Ferenc Kazinczy, a Hungarian poet). So orthocal
  saints are stored under their exact string with `qid` left NULL, and
  [`dedupe`](#one-entry-per-saint-dedupe) then joins those that name a saint you
  already have. Details and the full measurements:
  [`docs/adr/0004-church-calendars.md`](docs/adr/0004-church-calendars.md).
- **Facts only, never prose.** It writes exactly two claims — `feast_day` and a
  cleaned-up `alt_names` — both of which are `FACT_FIELDS`, servable with no
  license. The API's `stories` field (HTML lives of saints, unclear provenance)
  is never fetched.

Because so many of these saints have no QID, the servable threshold is
`qid IS NOT NULL **OR** feast_day IS NOT NULL`. The Android app is stricter for now:
`curate` offers only saints with a QID and a bio. Notifications need no special wiring —
`sync_recurring_events` already expands `saints.feast_day` into events.

Configure it in the `orthocal { … }` block: `enabled`, `year` (**must be a leap
year** — Feb 29 carries a real commemoration, and the loader rejects a non-leap
value rather than losing it silently), `traditions` (`slavic` and/or `greek`;
neither is a superset of the other), `weight` (150 — above Wikipedia, so the
liturgical date sorts first), and `rate_limit`.

### A church's own calendar (`oca`)

orthocal.info says which tradition keeps a saint; [oca.org](https://www.oca.org/saints/lives)
says which church: the Orthodox Church in America. `oca` reads its page for every day of two
years and keeps the entries that are on the same date in both. Only names and dates are
taken; its texts and pictures are "all rights reserved".

It asks once every 10 seconds, as the site's robots.txt wants, so nobody should wait for all
731 pages. Each run (also as part of `all`) reads `oca.pages_per_run` of them, 60 or ten
minutes by default, saves them in `oca.folder`, and imports every day it has. After 13 runs
the year is complete, and later ones ask nothing until you delete the folder.

An entry joins its saint as orthocal's do, through `dedupe`. One that may be a saint we
already have, but isn't surely, gets no saint in the data set until you decide the pair on
the approval page.

### Birth and repose (`life`)

`life` asks Wikidata (CC0) when and where each saint with a Wikidata id was born and died, 50
at a time. Only the data set uses it. Dates are in [EDTF](https://www.loc.gov/standards/datetime/):
`0304~` is about 304, `03XX` the 4th century. When Wikidata gives two dates or places that
can't both be right, both are `disputed`: accept one on the saint's page.

### People and ties (`people`)

`people` reads who taught, ordained, succeeded, wrote to or opposed whom, what offices they
held, and whether they were women or men. Only the data set uses it. Switch it on with
`people.enabled`; `people.sources` chooses from:

- **`patristic`**: patristic.io, some 200 people of the early church, each tie with the ancient
  text that says so. It states no license, so its facts are flagged, and every one of them is
  only `suggested` until you check it. Its lives, notes and pictures are never read.
- **`orthodoxwiki`**: authors and hymnographers, and the boxes that say who held a see before
  and after. From pages already crawled, so `scraper.categories` needs `Modern Writers`,
  `Hymnographers` and `Church Fathers`. Run `wiki` and `enrich` first.
- **`wikidata`** (CC0): gender, offices and ties of everybody with a Wikidata id.

Somebody who isn't a saint comes in as an author, or because they taught, learned from,
ordained or were ordained by a confirmed saint; being family isn't enough. **A name never joins two people**: an
id both sources know does, or you do. When a source can't be read, what it said before stays.
Influence and quotations are read and wait, unused.

### Books and topics (`books`)

`books` collects what the people of the data set wrote and what it is about, so that it can
answer "what should I read about spiritual warfare?". Switch it on with `books.enabled`;
`books.sources` chooses from:

- **`orthodoxwiki`**: the pages directly in its category `Texts`, which `scraper.categories`
  needs. Most are no books, so you decide each on the site. Run `wiki` first.
- **`wikidata`** (CC0): works by everybody with a Wikidata id, with their titles, languages,
  dates and subjects.
- **`loc`** (public domain): the Library of Congress. One request per 3 seconds, so the first
  run takes half an hour; stop it whenever you like, the next run goes on. It gives
  the library's subject headings, and the books of modern writers Wikidata lacks: those with an
  English title that isn't a longer form of one we have.
- **`openlibrary`** (license unknown, so flagged): its two monthly files, 3.4 GB, which you download
  into `books.openlibrary_folder` (`scraper.conf` has the addresses; keep the date in the names); without them it is passed
  over. It never brings in a book: one only it has is listed on the writer's page, to add with a
  click. Its subjects only suggest topics.

`books.only` reads just some authors. When a source can't be read, what it said before stays.

**Where to read a work** is our own list too, `dataset/readings.jsonl`: one line for each work in
CCEL's old English volumes of the Fathers, paired by Claude, not by a person. Under the same title it counts;
otherwise the site asks "Is this where to read it?". Add lines by hand for other places.

**Topics** are our own list, `dataset/topics.jsonl`: a meaning, the words people use, title words
and library headings. Only topics you approve on the site count, and changing one asks again. A
heading makes a topic a fact; a title alone only suggests it, until you say yes.
`dataset/questions.jsonl` has 25 questions with the topics and books that should answer them;
`stats` and the site's overview show how many do. Never change a topic's wording just to pass
one. Ten more, with `"held_out": true`, are for a person to write who shows them to nobody
drafting topics.

### One entry per saint (`dedupe`)

Sources name the same person differently: "Saint Jason", "Jason of the Seventy", "Jason
of Thessolonica". `dedupe` joins such names into one saint, who keeps every name and
feast day; followers and icons move along. It joins two names when exactly one saint fits:

- Wikipedia redirects the one name to the other's article;
- same first name (in any spelling) and feast day, plus a shared epithet, place or death year;
- the bare name fits only one saint, as "Saint Jason" does.

It never joins two saints with different Wikidata ids, or a group with one person. Pairs
it isn't sure about are decided in `curate`, under "Possible duplicates", where you can
also undo a join; nothing is deleted. Wikipedia's answers are kept for a month, so only
the first run (of `dedupe`, `review` or `curate`) takes a few minutes.

### Audit the data set (`curate`)

```sh
./.venv/bin/python main.py curate
```

`curate` opens on what to do next, worked out from the data set exactly as the next release
would have it. Every number opens the list behind it.

**Import people and books before you sign anything off** (Runners): an import can change what a
saint says, and undo your sign-off. The front page says so while either was never imported.

**The front page** says whether the next release would pass, has a "Continue" button for the
next thing to do, counts today's answers, and lists the queues in groups: what blocks the
release, who is who, what may be wrong, sign-off, then books and topics, the app and gaps (these
three are folded). "To do" shows the same, all open. After 20 answers of a kind, a queue also
says about how long the rest takes. The count and the times are kept in this browser only.

- **Keys.** Every answer button shows its key, and most questions use the same ones:
  A yes, R no, 1 to 9 pick one, J skip, K back, U take back the last answer. Some have their
  own: S the same, D two; L leave it disputed; O another one, N new; P "a part of it".
  A source's license has no key: press "Settle…".
- **Answers are saved in the background**, so the next question appears at once. The bar below says how many
  aren't saved yet; keep the page open until then. One that is refused comes back as the next question, with the
  reason.
- **Undo** (U) takes back your last answer, and the one before if you press it again; a list you
  signed off goes back as a whole. It reaches back only until the page is reloaded, and no further
  than a join, a separation or the end of a run. It refuses, and says why, when it can't be true: two
  names that the database has joined by now come apart with "Separate" on the saint's page, an answer
  about a pair can't be taken back while a run is writing saints, and one you changed in another tab
  since stays as it is there. Every answer is in "History".
- **To check a saint**, open one (or press "Check the next one"), dispute or reject what is
  wrong, add what is missing with its source, then "Everything is right". Its facts become
  `accepted`. If anything about the saint changes later, only that is unchecked again, and
  the saint returns to the list.
- **Short saints** (no life, nothing disputed, at most 6 facts) come 20 to a page, with every fact
  and its source. Untick what looks wrong, then press A: the others are signed off, and you can
  look at those you left out afterwards.
- **Pairs of names that may be one saint**: S the same, D two. The database changes when you press "Join or separate them
  now" in "Who is who", which runs `dedupe`, so it also joins names that are clearly one saint.
- **Disputed facts** asks once for each birth, repose and so on that sources disagree about: pick the right one, or leave it disputed.
  The others are rejected, except those that agree with it (a year and a day in that year), which are accepted too.
  Dates you added yourself that fit the one you pick but not each other stay as you left them.
- **Calendar entries with a likely saint** suggests whom a feast such as "Beheading of St John the Baptist" means. Without that link
  he stays a candidate. An entry that names several people has no number keys.
- **Icons** work the same way: approving one signs off its title, license, credit and image.
  Those approved before this existed still need it.
- **To merge**, tick facts under "Facts" (Shift+click ticks all between). "Same saint: join" makes the saints they belong to
  one, with everything about them; only one of them may have a Wikidata id. "Separate" on the
  saint's page undoes it. "Same fact: combine" keeps one of several facts of one saint that
  say the same; it takes over the sources of the others, which are rejected.
- **Pages of OrthodoxWiki to match** (To do): `enrich` attaches a page only when an id, or
  the saint's own name on a page of a saint category, says whose it is. Say of the others whom they are about: "This one",
  "Another one…", "New" or "Not a saint". It counts from the next Enrich and People runs on.
- **People in other sources who may be here already** works the same way, and at once.
- **Ties to check**: 50 of each source, always the same ones and chosen by nobody. Open the
  source, then "Right" or "Wrong". Under 95% right, take it out of
  `people.sources` in the config file and restart the site: its people and ties are out of the data set at once, and
  back when it is. Everything Wikidata gives goes together: ties, offices and gender.
- **Topics to approve**, **Is this book about this?** (suggested topics), **Books to settle** (pages that may be a book, books
  by somebody we lack, and two with one title), **Books to check** (50 of each source) and
  **Writers without a Wikidata item or a book** (give them their item, then run Books and People again).
  A book's page shows who says what, and there you can add a topic, say for whom it is, or join it with another.
- **Insights** shows what the data says as a whole: who is important but unfinished, where the
  app and the data set disagree, which saints rest on one source, where calendars give different
  days, what the picture lacks and how often you found each source right, then the charts. It is
  worked out when you open it.
- **Filters** of each list are remembered in the browser. "Facts" leaves out rejected ones
  until you choose another status; "Not checked" also leaves out those you accepted.
- **A fact filed under the wrong saint**: "Someone else's" beside it, then pick whose it is.
  Only that fact moves, and it waits to be checked there; "Move back" reverses it. Moving a
  calendar entry takes its feast days along, so the saint it leaves may become a candidate.
- **Sources** lists where everything comes from and on what terms. "Settle…" records what a
  source answered, or whether to show or hold its facts until it does.
- **Every edit is a line in `decisions.jsonl`**; only joining and separating also change the
  database, at once. A save that
  would break a release is refused. "History" shows every line, and which aren't committed.
  Commit `dataset/saint_ids.jsonl` with them.
- The database is read when `curate` starts and after each run started on its Runners page:
  restart it after an import from a terminal.

### Run everything from the site (Runners)

The "Runners" page of `curate` has a card for each job: what it reads, how it is going, its
last result and its log, with Start, Stop and Settings.

- **One run at a time.** Others queue, because each process has its own speed limit. Runs
  started from a terminal or cron aren't seen here, so don't run both at once.
- **Settings** are remembered for the next runs and never written to the config file; "Reset"
  goes back to it. "Run all" uses the settings saved for each job.
- **Start switches a job on** even if the config file has it off. "Run all" skips those.
- **Repeat** starts a job again that long after it ended, as long as the site is open.
- **Stop** ends a run as Ctrl-C does, and kills it after 10 seconds. Closing the site stops
  its run too.
- Joining saints is refused while a run is writing saints.
- Logs of the last 50 runs are in `build/runs` (`--runs` to change it).

In a terminal, `--set KEY=JSON` does what the settings do, for one run:
`main.py wiki --set 'scraper.categories=["Feasts"]'`.

### Corrections & review (`review`)

Automation can't resolve everything: some saints get no Wikidata QID from
Wikipedia (needs-review), Wikidata sometimes lacks a feast day, and an
OrthodoxWiki page title occasionally matches no saint. You patch the **high-value
few** in **`decisions.jsonl`**, next to the approvals made in `curate`. It has one
decision per line, is read at the start of every run, and Git keeps its history:

```json
{"key": "feast:Q2469151", "days": ["12-13"], "remove": ["12-26"], "note": "Herman of Alaska"}
```

| Key | Fields | What it does |
|---|---|---|
| `saint:<QID>`, `icon:<hash>` | `status`: `approved` or `rejected`, `name`; icons also say what they show: `saints`, `feasts` (ids of calendar entries, like `c-0123456789ab`), or `nobody`: true | What the app gets. Made in `curate`, or by `saints` (`"auto": true`). |
| `pair:<hash>` | `status`: `same` or `different`, `pair`: two names or QIDs | Joins two saints, or keeps them apart for good. Made in `curate`. |
| `feast:<QID>` | `days`, `remove` | `days` are listed first, added to any others. `remove` drops wrong dates that came from *other* sources; nothing else can. |
| `nofeast:<QID>` | `reason`: `movable`, `group` or `no_day_known` | This approved saint has no feast day, and needn't be looked at again. A day that turns up later still counts. |
| `qid:<display name>` | `qid` | Gives a needs-review saint a QID; its Wikidata facts load on the same run. |
| `owiki:<page title>` | one of `qid`, `name` (a saint without a QID), `new`: true, `nobody`: true | Whom an OrthodoxWiki page is about: a saint we have, one we lack, or no saint. |
| `person:<source>:<their id>` | one of `is`: a person id, `new`: true, `nobody`: true | Data set only: who somebody in a source is, such as `person:patristic.io:origen`. With `new`, `wikidata` can give their item. |
| `work:<source>:<their id>` | one of `is`: a work id like `w000001`, `new`: true, `nobook`: true | Data set only: which book something in a source is, such as `work:wikidata:Q42191419`. `new` undoes what a source joined; `nobook` takes out only this one. |
| `topic:<topic id>` | `status`: `approved` or `rejected`, `says`: the hash of its line | Data set only: whether a topic counts. Made in `curate`. |
| `orthocal:<commemoration>` | `qid` | Says a calendar entry *is* a saint you already have. It becomes another name of that saint. |
| `entry:<commemoration>` | `saints`: ids like `s000001` or `p000001`, may be empty; `occasion` | Data set only: whom a calendar entry is about, when it names several people or an event. |
| `sainthood:<person id>` | `sainthood`: `candidate` or `not_a_saint`, `note` | Data set only: this person isn't a saint, whatever the calendars say. |
| `source:<source id>` | `may_release`: `yes` (with `license`, `terms`, `by`), `no` (with `terms`) or `unknown` (with `show`: true or false); `on`; `credit` | On what terms we have everything from this source. Made in `curate`, under Sources. |
| `fact:<id of the fact>` | `status`: `accepted`, `disputed` or `rejected`, `note` | Data set only: rules on one fact, such as `fact:name:s000001:Amos`. |
| `fact:<id of the fact>` | `moved_to`: a saint id | Data set only: the fact is about that saint. It stays rejected under the wrong one. |
| `fact:<id of the fact>` | `same_as`: the id of another fact of that saint | Data set only: the same fact in other words. The other one gets its evidence. |
| `fact:<id of the fact>` | `record`: the whole fact, with its `evidence` | Data set only: adds a fact no source gives us. `test_dataset.jsonl` has examples of every kind. |
| `name:<saint id>` | `name` | Data set only: the name to show. |
| `place:<place id>` | `name`; `modern_country`, `wikidata` | A place that life events point to, such as `g000001`. |
| `checked:<saint id>`, `checked:<icon key>` | `facts`: each with a hash of what it said; `on` | Signed off by a person. Made in `curate`, not by hand. |

`{"key": "...", "undo": true}` withdraws what was decided for a key.
Any decision can have a `note`. To change one, edit its line or add another below:
the last line for a key wins. A line that can't be right (an unknown key, February 30)
stops the run and is named. Lines starting with `#` are ignored.

Run **`review`** to get the worklist: it prints lines to fill in for the needs-review
pile, unmatched OrthodoxWiki pages, pairs that may be one saint, saints whose
calendar and Wikidata feast days disagree completely, and dates that may be Julian
observance (13 days late) — capped to keep you focused on the few that matter.

### The data set (`dataset`)

A curated data set of the saints of the Eastern Orthodox Church, apart from the app's
catalog. Run `calendar`, `oca`, `life` and `people` first, then:

```sh
./.venv/bin/python main.py dataset --config lilott8.conf --version 0.1.0
```

It writes a release to `build/dataset`, replacing the one there:

- `saints.sqlite`, and the same tables as one JSONL file each in `records/`. Icons are in
  `icon`, with the image's address, license and credit but not the file, and `depicts` says
  which person or feast each shows;
- `saints.jsonl`: one document per saint, with names, dates and feasts joined;
- `texts.jsonl`: the lives, kept apart because their licenses are stricter than the facts';
- `datapackage.json`, which describes every file and field, and `CHANGES.md`.

**Only confirmed saints are released**: those whom an Eastern Orthodox church keeps, by its
calendar or a `veneration` fact. The rest are listed in `build/review.txt`, with calendar
entries that belong to nobody yet. Every fact says where it comes from.

Commit the files that can't be made again: `decisions.jsonl` and
**`dataset/saint_ids.jsonl`**, the permanent ids. An id is never changed or reused; when two
saints turn out to be one, the later id points to the other.

Everybody is one record, a saint or not: `person`, with `sainthood` as a status and
`included_for` saying why they are here. Saints have ids like `s000001`. Who came in as
somebody else has one like `p000001`, and keeps it if they turn out to be a saint.

**Every source is settled before a release.** Evidence carries its license, and `unknown`
where there is none: such facts are flagged, not hidden. While the release would use a source
nobody settled, it stops and names it. Settle it under Sources in `curate`:

- **shown**: its facts are released, labeled `unknown`;
- **held back**: what rests on it alone stays out of the release, and in our database. So does
  somebody whose only name is in its words, until you give them one with a `name:` decision;
- **refused**: the same, and the app's next export leaves out the feast days and names that
  only this source gives.

If a saint of the last release disappears and nobody joined them to another or decided it,
nothing is released and they are named. Usually the calendar renamed an entry: join the two
names. If the loss is right, add `--allow-losses`. The comparison uses
`dataset/released.txt`, a list the command writes; commit it too.

**Both calendars still need an answer**: orthocal.info and oca.org haven't said whether their
dates and titles may be passed on, so a release waits for your choice on each. Never write a
release into `published/`: pushing that folder makes it public.

### Compare with another list

`ortho/dataset/compare_saints.py` holds our saints against the CC0 list of
[orthodox-saints](https://github.com/SimplyThomas/orthodox-saints): who we miss, and where
feast days differ. It changes nothing in the database. The top of the file says how to run it;
results are in `docs/saint-comparison-*`. Their list is a lead, not evidence.

### Visibility (`stats`)

`stats` prints a read-only coverage report straight from the ledger:
saints total, saints with a servable bio, saints with a feast day, needs-review
count, icons total/approved/linked/orphan, claims in the ledger, plus how many
saints are in a church's calendar and how many feast divergences are pending,
and how many of the questions the books answer —
the quick answer to "what do we actually have, and where are the gaps."

## Files

The design is in [`docs/DESIGN.md`](docs/DESIGN.md), the reasons for it in [`docs/adr/`](docs/adr).

| File | Purpose |
| --- | --- |
| [`main.py`](main.py) | CLI entry point: one subcommand per operation (`wiki`, `icons`, `saints`, `enrich`, `life`, `calendar`, `oca`, `dedupe`, `people`, `books`, `notify`, `stats`, `review`, `all`, `curate`, `export`, `dataset`). |
| [`orthocal.py`](ortho/saints/orthocal.py) | orthocal.info calendar source: month fetch, rubric denylist, commemoration-string cleaning. |
| [`oca.py`](ortho/saints/oca.py) | The Orthodox Church in America's calendar, from oca.org. |
| [`saint_life.py`](ortho/saints/saint_life.py) | Birth and repose from Wikidata. |
| [`people_sources.py`](ortho/people/people_sources.py) | People, offices and ties from patristic.io, OrthodoxWiki and Wikidata. |
| [`people.py`](ortho/people/people.py) | Decides who in those sources is one person, and who is new. |
| [`work_sources.py`](ortho/books/work_sources.py) | Books from OrthodoxWiki, Wikidata and the Library of Congress. |
| [`open_library.py`](ortho/books/open_library.py) | Books and subjects from Open Library's monthly files. |
| [`works.py`](ortho/books/works.py) | Decides which of those are one book, and who wrote it. |
| [`topics.py`](ortho/books/topics.py) | What books and questions are about, and how many questions the books answer. |
| [`page_match.py`](ortho/saints/page_match.py) | Who a page or a person of a source may be, for you to decide. |
| [`saint_names.py`](ortho/saints/saint_names.py) | Reads names, and weighs whether two are one saint. |
| [`saint_identity.py`](ortho/saints/saint_identity.py) | Who is one saint once your answers about pairs are carried out. |
| [`dedupe.py`](ortho/saints/dedupe.py) | Joins and splits the names in the database. |
| [`curate.py`](ortho/review/curate.py), [`curate.html`](ortho/review/curate.html) | The local site's server, and its approval page. |
| [`runners.py`](ortho/review/runners.py) | The site's Runners page: queue, settings, progress and logs of the jobs. |
| [`audit.py`](ortho/review/audit.py), [`audit.html`](ortho/review/audit.html), [`audit_queue.js`](ortho/review/audit_queue.js), [`audit_pages.js`](ortho/review/audit_pages.js) | The site's front: numbers, to-do lists, and pages to check and correct the data set; the waiting list that saves answers in the background; the pages for pairs, disputes and likely saints. |
| [`insights.py`](ortho/review/insights.py) | What the site works out across the data: whom an entry may mean, pairs, disputes, and who matters most. |
| [`saint_rule.py`](ortho/saints/saint_rule.py) | Decides clear-cut saints automatically. |
| [`curation.py`](ortho/review/curation.py) | Reads, checks and adds to `decisions.jsonl`; makes the permanent ids. |
| [`export.py`](ortho/app/export.py) | Writes the approved catalog and its images for the Android app. |
| [`dataset.py`](ortho/dataset/dataset.py), [`dataset/`](dataset) | The data set's tables, fixed lists, field descriptions and permanent ids. |
| [`dataset_inputs.py`](ortho/dataset/dataset_inputs.py) | Reads everything the data set is built from. |
| [`dataset_build.py`](ortho/dataset/dataset_build.py) | Turns saints, claims and decisions into the data set's records. |
| [`dataset_sources.py`](ortho/dataset/dataset_sources.py) | The data set's sources and the terms of each. |
| [`dataset_release.py`](ortho/dataset/dataset_release.py) | Checks the data set and writes a release. |
| [`saint_ids.py`](ortho/dataset/saint_ids.py) | Hands out the permanent ids of people and works. |
| [`config.py`](ortho/config.py) | HOCON loading + duration parsing into typed dataclasses. |
| [`mediawiki.py`](ortho/net/mediawiki.py) | Async MediaWiki API client (category enumeration, content fetch). |
| [`ratelimit.py`](ortho/net/ratelimit.py) | Token-bucket + concurrency limiter. |
| [`licenses.py`](ortho/wiki/licenses.py) | Maps OrthodoxWiki license templates to normalized license info. |
| [`http_client.py`](ortho/net/http_client.py) | Every outbound request: rate limit, retries, one error type. |
| [`storage.py`](ortho/db/storage.py) | All queries, written once for both databases. |
| [`db_driver.py`](ortho/db/db_driver.py) | What a database driver must provide. |
| [`storage_postgres.py`](ortho/db/storage_postgres.py) | PostgreSQL driver (asyncpg). |
| [`storage_sqlite.py`](ortho/db/storage_sqlite.py) | SQLite driver (aiosqlite) and its migrations. |
| [`saint_ledger.py`](ortho/saints/saint_ledger.py) | Saint claims, corrections, and the served saint columns. |
| [`content_store.py`](ortho/db/content_store.py) | Downloaded files on disk, named by their hash, with credit sidecars. |
| [`scraper.py`](ortho/wiki/scraper.py) | Discovery + crawl orchestration (wiki). |
| [`license_gate.py`](ortho/icons/license_gate.py) | Per-record, fail-closed license verification gate. |
| [`icon_sources.py`](ortho/icons/icon_sources.py) | Met / Wikimedia / ICONSAINT source adapters. |
| [`icon_pipeline.py`](ortho/icons/icon_pipeline.py) | Icon ingestion: gate → normalize → store → emit events. |
| [`wikidata.py`](ortho/net/wikidata.py) | Asks Wikidata, and says which of its statements count. |
| [`saint_sources.py`](ortho/saints/saint_sources.py) | Saint producers: Wikipedia bio + Wikidata QID/aliases/feast/description. |
| [`saint_story.py`](ortho/saints/saint_story.py) | Turns a whole Wikipedia or OrthodoxWiki article into the story of a saint's life. |
| [`notifications.py`](ortho/app/notifications.py) | Daily follower-notification job. |
