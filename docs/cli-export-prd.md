# CLI subcommands + Android export — PRD

> **The `export` design here is replaced** (2026-12-28): it now exports only what
> `curate` approved, with images as separate files. See the README.

Status: **implemented, then superseded.** The `crawl`/`export` split described
below shipped as designed, but a later grilling session replaced `crawl
--mode X` with one top-level subcommand per mode (`wiki`, `icons`, `saints`,
`enrich`, `notify`, `stats`, `review`, `all`), sitting alongside `export`. The
`export` design in this doc (thresholds, two-pass consolidate/flatten,
`export.py`) is unchanged and still current; only the `crawl`/`--mode` shape
below is historical. See the README's "Usage" section for the current CLI.

## Problem

`main.py` is a single flat command (`--mode {wiki,icons,saints,enrich,notify,
stats,review,all} [--loop] [--force-recrawl] [-v]`). We need a second,
unrelated operation — publishing a licensing-filtered, self-contained SQLite
file for an Android app to bundle/download — without bolting it onto the
existing `--mode` flag. The two operations don't share a lifecycle: crawl is
long-running/loopable, export is an on-demand, one-shot publish step.

## Decisions

| Concern | Resolution |
|---|---|
| **CLI shape** | `argparse` subparsers: `main.py crawl ...` and `main.py export ...`. `crawl` takes every existing top-level flag verbatim (`--mode`, `--loop`, `--force-recrawl`, `-v`, `-c/--config`) — zero behavior change, pure re-parenting under a subcommand. |
| **`export` flags** | `-c/--config` (source DB, same as crawl), `--output PATH` (**required**, no default — writing to a guessed location is worse than an argparse error), `-v`. No `--loop`: export is triggered manually or by an external cron, never a long-running process. |
| **Pass 1 scope** | In-memory only. No new tables/schema in the source DB (Postgres or SQLite) — just query, filter, join-in-image-bytes, and hand a Python structure to Pass 2. Nothing to migrate, nothing new to keep in lockstep between backends beyond the read methods themselves. |
| **Saint threshold** | Include a saint iff `qid IS NOT NULL` (resolved identity) **and** it has ≥1 servable field: `bio_license IS NOT NULL`, or `feast_day`/`alt_names`/`description` present. Needs-review saints (no QID) are never exported. |
| **Saint field gating** | Threshold is record-level, but `bio_text` is *also* gated per-field: a saint that passes the threshold via e.g. `feast_day` but has `bio_license IS NULL` is exported **without** `bio_text`/`bio_license`/`bio_source_id`. Mirrors the existing fail-closed licensing invariant — never relax it at the record level. |
| **Icon threshold** | `crawl_status = 'approved'` only — the existing fail-closed gate, no new rule. |
| **Images** | Read each exported icon's bytes off `local_path` on disk and inline them as `image_data BLOB` in the flattened DB. One self-contained file for the app to ship/download; no separate asset folder to keep in sync. |
| **Dangling links** | `icon_saints`/`icon_tags`/`saint_tags` rows are only carried over if **both** sides survived filtering (e.g. an approved icon linked to a needs-review saint drops that link, but the icon itself is still exported). |
| **Flattened shape** | Same relational shape as the source, trimmed to servable columns: `saints`, `icons` (with `image_data BLOB` replacing `local_path`), `tags`, plus the three join tables. Not a single denormalized table — keeps on-device queries as normal joins and avoids duplicating saint fields per icon row. |
| **Freshness** | Full rebuild every run: delete/recreate the output file from current source-DB state. No incremental upsert, no diffing, no stale-row cleanup logic. |
| **Config vs CLI** | `--output` is a CLI flag, not a `scraper.conf` knob — it's a one-off operational parameter (where to write today), not a persistent setting. Threshold rules are hardcoded, not config — no tunability was requested. |

## CLI reference (post-change)

```
main.py crawl [-c CONFIG] [--mode MODE ...] [--loop DURATION] [--force-recrawl] [-v]
main.py export [-c CONFIG] --output PATH [-v]
```

`crawl` is a rename of today's implicit default — every existing flag,
default, and behavior (`_MODES`, `resolve_modes`, loop semantics) is
unchanged, just moved under the subcommand's parser.

## Pass 1 — consolidate (in-memory)

New read-only query methods on `Storage` (added to the ABC + both
`storage_postgres.py`/`storage_sqlite.py` per the lockstep rule), e.g.:

- `export_saints()` → rows passing the saint threshold, with per-field bio
  gating already applied (don't leak `bio_text` past the method boundary if
  it's not servable).
- `export_icons()` → rows with `crawl_status = 'approved'`.
- `export_icon_saints()` / `export_icon_tags()` / `export_saint_tags()`, or
  fetch the full join tables and filter client-side against the two ID sets
  above — either is fine, whichever reads cleaner against the existing query
  helpers in each backend.
- Existing `tags` table is exported wholesale (or trimmed to tags actually
  referenced by a surviving join row).

Image bytes are read via `asyncio.to_thread` (existing convention — never
block the event loop on file I/O) for each surviving icon's `local_path`.

## Pass 2 — flatten (write the SQLite file)

New module, e.g. `export.py`:

- Deletes `--output` if it exists, creates a fresh SQLite file (stdlib
  `sqlite3` — this is a single-threaded batch write with no concurrent I/O to
  overlap, so there's no async win from `aiosqlite` here).
- Schema: `saints`, `icons` (`image_data BLOB` instead of `local_path`),
  `tags`, `icon_saints`, `icon_tags`, `saint_tags` — column subset matches
  what's servable per the table above.
- Writes rows from Pass 1's in-memory structures, skipping any join row whose
  referenced saint/icon didn't survive filtering.

## Out of scope

- No incremental/delta export.
- No config-file tunability for thresholds or output path.
- No change to the source DB schema (Postgres or SQLite) — Pass 1 is
  read-only against the existing tables.
- No export of wiki-scraper content (`pages`, `media`) — this covers only the
  Icon & Saints data layer (saints/icons/tags), which is what the Android app
  consumes.

## Known ceiling

Pass 1 holds every exported icon's image bytes in memory at once before
Pass 2 writes them out. Fine at today's catalog size; if the approved-icon
count grows large enough to matter, stream icons through Pass 1→2 one at a
time (or batch) instead of materializing the whole set. Not built now —
no evidence it's needed yet.
