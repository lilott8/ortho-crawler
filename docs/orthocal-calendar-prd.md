# Orthocal calendar ingest — PRD

> **Changed 2026-12-29:** calendar saints are now joined automatically by `dedupe`, using
> Wikipedia redirects and feast days, which weren't tried here. See
> [the design](superpowers/specs/2026-12-29-saint-dedupe-design.md).

Status: **design agreed** (grilling session), implementing.

## Problem

The saints roster is a Wikipedia-derived spine (706 rows in the reference DB,
470 with QIDs). Feast dates come from Wikidata `P841`, which mixes Roman,
Anglican and Orthodox traditions freely and covers only saints notable enough
for a Wikidata item. The consumer wants a **skyline** — the best available
picture of who is commemorated on a given day — and the current data cannot
answer "who is commemorated on November 8" with any completeness.

[orthocal.info](https://orthocal.info) publishes an Orthodox liturgical
calendar API (`brianglass/orthocal-python`, MIT). Its per-day `saints[]` array
is the fixed Menaion: an exhaustive, cyclical list of commemorations keyed to
MM-DD.

## What the API actually gives us (measured, not assumed)

Everything below was verified against the live API before the design was
settled. The measurements drive most of the decisions.

| Question | Measurement |
|---|---|
| Is a year's worth cyclical? | **For `saints[]`, yes.** 908 distinct strings in 2024; diffing 2024 vs 2025, only **2** moved — `Presanctified Liturgy` and `Beginning of the Pentecostarion`, both liturgical rubrics, not saints. |
| Are `feasts[]` / `titles[]` cyclical? | **No.** `feasts[]` moved 50/146, `titles[]` moved 319/319 — these are Paschal-cycle. **Not ingested.** A single year is the wrong shape for them. |
| Julian vs Gregorian | `/api/julian/2024/5/2/` ≈ `/api/gregorian/2024/4/19/` — the same Menaion commemorations shifted 13 days onto civil dates. **No new MM-DD information.** Old Calendar rendering is a client-side offset. Gregorian only. |
| Tradition axis | `slavic` = 908 strings (identical to the no-tradition default), `greek` = 1622. Greek is **not** a strict superset: 9 slavic-only strings across 5 days, including **Greatmartyr Catherine of Alexandria** and **Elizabeth Romanov**. Union = **1631**. |
| Payload shape | `/api/{cal}/{year}/{month}/` returns the whole month (~77 KB), omits `stories`. **12 requests per tradition per year**, not 366. |
| Leap day | Feb 29 carries a real commemoration (`Ven. John Cassian`). The scraped year **must be a leap year**. |
| Identifiers | None. `saints[]` entries are bare strings: `"St Athanasius the Great, Patr. of Alexandria"`. |

### Why automated QID resolution was rejected

This is the load-bearing measurement. Two approaches were tested on 22 random
cleaned strings:

- **`wbsearchentities`** (what `saint_sources.resolve_qid` uses): **20/22
  returned nothing.** It is a label-prefix matcher and orthocal's
  comma-apposition style (`Stephen, Bishop of Perm` vs Wikidata's `Stephen of
  Perm`) defeats it. The one confident hit, `Prophet Jeremiah`, resolved to
  `Q14649096 — "male given name"`.
- **Wikipedia full-text search → `pageprops.wikibase_item`**: 21/22 returned a
  QID, but roughly **half are wrong**, and they fail *silently* with a
  plausible-looking id:

  | orthocal string | resolved to |
  |---|---|
  | `Helikonis the Martyr` | **Ferenc Kazinczy** (Hungarian poet) |
  | `David the Archbishop` | **Archbishop** (the job title) |
  | `Nicholas the New-Martyr of Mytilene` | **Mytilene** (the city) |
  | `Clement the Hymnographer` | **Church Fathers** |
  | `Dius, Abbot of Antioch` | **July 19 (Eastern Orthodox liturgics)** |
  | `Bl. Andrew, Fool-for-Christ` | **Foolishness for Christ** (the concept) |

- **And it barely matters.** Strict normalized-equality matching against the
  real roster matched only **26 of 1631** strings — orthocal is effectively a
  *disjoint* roster, ~98.4% new. One of those 26 was already a false merge
  (`Holy Martyr Anthony (2nd c.)` → `Anthony the Great`, Q170547, different
  person — normalization strips `(2nd c.)`, which was the disambiguator).

Conclusion: **no automated identity resolution.** The 26 overlaps go to a human
via `review`. This matches the existing stance in `build_name_index` — a miss
is safe, a wrong match isn't.

## Decisions

| Concern | Resolution |
|---|---|
| **Scope** | `saints[]`, plus the `feasts[]` with the same date in two years (since 2026-12-30: the greatest saints are only there); gregorian only, `year` pinned to a leap year. `titles[]`, `readings`, `stories` are not ingested. |
| **Traditions** | Union of `slavic` + `greek`, ingested as **two separate sources** (`orthocal_slavic`, `orthocal_greek`). Tradition stays recoverable per-claim via `saint_claims.source_id` — no new column. The materialized `saints.feast_day` array is tradition-blind, which is what name-day *search* wants. |
| **Identity** | Verbatim: `canonical_name` = the orthocal string, unmodified. No QID resolution, no fuzzy auto-merge. `qid` stays NULL for orthocal-only saints. The verbatim string is the `UNIQUE` identity key, so a later change to the cleaner can never orphan rows. |
| **Merges** | Strict normalized-equality matching runs **only to generate a worklist** for `review` (~26 items). Never auto-merges. |
| **Claims written** | Exactly two, both at `orthocal.weight` (default 150): `feast_day = [MM-DD]` and `alt_names = [cleaned form]`. Both are in `FACT_FIELDS` (servable with no license) and both are in `MULTI_VALUED_FIELDS` (union). |
| **No prose, ever** | No `bio`, no `description`. The `stories` field (HTML lives of saints, provenance unclear, almost certainly OCA-derived and not covered by the MIT code license) is never fetched — free, since the month endpoint omits it. Keeps the whole integration inside the fact contract and out of the license gate. |
| **Weight** | 150 — above `saints.wikipedia_weight` (100) so the liturgical date sorts first in the `feast_day` array, below `CURATED_WEIGHT`. |
| **Conflicting dates** | `feast_day` is a union field, so orthocal can only *add* dates, never correct a wrong `P841`. Divergence (a matched saint where orthocal and Wikidata share **zero** dates) is emitted as a `review` stub. Orthocal never calls `suppress_claim_values` — only curated corrections delete another source's claims. |
| **Non-person entries** | 68 of 1631 are events rather than people. Only the ~6 pure liturgical rubrics are denylisted (hardcoded module tuple, not config). The other 64 — relic translations, synaxes, `Commemoration of the Nth Ecumenical Council` — are real commemorations and flow through normally. |
| **Export threshold** | `SAINT_EXPORT_THRESHOLD_SQL` relaxes `qid IS NOT NULL AND (…)` to `(qid IS NOT NULL OR feast_day IS NOT NULL) AND (…)`. States the actual rule: we ship a saint if we know *who* they are or *when* they're commemorated. Without this, every orthocal-only saint would exist server-side and be missing on-device. |
| **Follows** | `follows.target_id` is a bare `BIGINT` with no FK (polymorphic across saints/icons), so a merge that drops a saint row silently orphans follows — `notifications.py` just stops matching. The merge helper repoints `follows` from loser to winner and dedupes. Server-side only, no Android work. |
| **Name days** | No new event type. `events.event_type = 'nameday'` is allowed by the CHECK constraint but written by nothing, and stays that way — nothing in orthocal's data distinguishes a name day from a feast day. A name day is a fact about the *user* (their patron saint); the saint's side is just the feast date. `sync_recurring_events` already fans `saints.feast_day` into `feast_day` events, so notifications need **zero** new code. |
| **Refresh / drift** | `set_claims` replaces a source's whole contribution, so re-runs are idempotent. String renames upstream would create a new row and orphan the old one; this gets a **counter in the run summary**, not a reconciliation pass. Deliberately weaker than the wiki pipeline's `removed_at` soft-delete: a stale saint with a correct historical feast day is harmless, a stale wiki page is wrong content. |
| **CLI** | New `calendar` subcommand, in `all` between `saints` and `notify` — after `saints` so merge-candidate matching sees the full roster, before `notify` so the new dates reach `sync_recurring_events` in the same pass. Named for the operation, not the vendor, so a second calendar source doesn't force a rename. |
| **Licensing** | Both sources registered with `base_license = "MIT"` (the orthocal codebase license), `requires_per_item_check = false`, `attribution_template = "Calendar data from orthocal.info"`. No license compels attribution for facts; it's a courtesy to a small volunteer service, same reasoning as the `User-Agent` rule. |

## Config

```hocon
orthocal {
  enabled = false           # off by default, like saints/icons
  year = 2024               # must be a leap year (Feb 29 has a commemoration)
  traditions = ["slavic", "greek"]
  weight = 150              # above saints.wikipedia_weight, below CURATED_WEIGHT
  rate_limit { requests_per_second = 1.0, burst = 2, max_concurrency = 1 }
}
```

`year` is validated as a leap year at load — a silent missing saint becomes a
startup error.

## Pipeline (`run_calendar`)

1. **Register** the two sources (`upsert_source`).
2. **Fetch** `/api/{tradition}/gregorian/{year}/{month}/` for 12 months × each
   configured tradition — 48 requests, ~2 MB, through the shared rate limiter.
3. **Collect** `{commemoration_string: {MM-DD, …}}` per tradition, skipping
   denylisted rubrics.
4. **Upsert** each string as a saint (verbatim `canonical_name`).
5. **Write claims**: `set_claims(feast_day)` and `set_claims(alt_names)` per
   source, then `recompute_saint`.
6. **Report**: merge candidates (strict normalized equality against the
   pre-existing roster) and `P841` divergences, accumulated for `review`;
   drift counter for the run summary.

## Expected outcome

Roster grows 706 → ~2300. ~1605 new QID-less rows, all exportable under the
relaxed threshold. Overlap with the existing roster is ~26 rows (1.6%),
resolved by a human rather than a matcher.

## Non-goals

- Paschal-cycle data (`feasts[]`, `titles[]`, `readings`) — needs a different
  shape than one pinned year.
- Scripture readings, fasting rules, tone.
- A patron-saint user model (`users.patron_saint_id` or
  `follows.relationship`). That's the real "name day" feature; it's independent
  of this ingest and the event data already supports it whenever it lands.
- Soft-delete reconciliation for orthocal saints.
- Any prose.
