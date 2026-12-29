# Deciding saints automatically

**Why:** every link on a Wikipedia list page becomes a candidate saint, including towns
and monasteries. Sorting them by hand doesn't scale past the first 475.

## Approaches

- **Wikidata facts (chosen):** is it a person, group or archangel, and is there evidence
  of sainthood? The data is already downloaded, and results are explainable.
- **Keywords only:** simpler, but wrongly accepts 64 of 200 hand-rejected items.
- **AI model on the leftovers:** not worth a dependency for about 100 items.
- **Fixed list (`roster.txt`):** most accurate, but manual and small.

## Design

- `saint_rule.classify` returns approved, rejected, or undecided.
- `run_saints` collects results and saves them at the end to `curation.json`, marked
  `"auto": true`. Only keys with no entry are written, so hand decisions always win and an
  id already in people's apps never flips by itself.
- A failed Wikidata lookup gives no decision and leaves stored facts alone.
- HTTP 429 is retried after the server's `Retry-After`: with a higher cap, treating it as
  permanent would drop saints.
- The approval page opens on undecided saints, and labels automatic decisions. Deciding
  there replaces the entry and drops the mark.
- `test_saint_rule.py` replays the 475 hand decisions from a frozen copy.

**Known limit:** the rule finds saints, not specifically Orthodox ones.
