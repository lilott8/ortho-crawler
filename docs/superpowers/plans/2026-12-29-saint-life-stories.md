# Saint Life Stories Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox syntax.

**Goal:** Saint descriptions tell the saint's life instead of listing feast days.

**Architecture:** A pure module, `saint_story.py`, turns a whole article into a story. Both
producers use it. OrthodoxWiki's claim outranks Wikipedia's only when it is a real story.

**Tech Stack:** Python stdlib, existing claims ledger.

**Spec:** docs/superpowers/specs/2026-12-29-saint-life-stories-design.md

## Global Constraints

- About 1,500-4,000 characters; whole paragraphs; the source's own words.
- No new dependency, schema change or extra request.
- `classify` sees the intro only, so decisions stay as they are.

## Review Focus

- Very long life: start, middle and end all present (Task 1).
- Article with no headings: the lead is the life (Task 1).
- Article that is only feast days: falls back to the intro, never empty (Task 1).
- Same-named saint from another century: not matched (Task 2).
- Thin OrthodoxWiki page: doesn't replace a full Wikipedia life (Task 2).

### Task 1: Extract the story

**Files:** Create `saint_story.py`, `test_saint_story.py`; modify `saint_sources.py`

**Interfaces:** Produces `tell(article: str) -> Optional[str]` (plain text with `== X ==`
headings), `plain_article(wikitext: str) -> str`, `is_story(text: Optional[str]) -> bool`.
`SaintRecord.intro` is new; `bio_text` becomes the story.

- [ ] Write failing tests for the first three Review Focus lines and for Jason's page
- [ ] Implement, dropping `exintro` from the Wikipedia request
- [ ] Read the output for the 275 approved saints and fix what reads badly

### Task 2: Choose and match

**Files:** Modify `main.py`, `saint_sources.py`, `config.py`, both `.conf`, `test_saint_claims.py`

**Interfaces:** Consumes Task 1. Produces `match_biblical_title(title, saints_by_id, index)`.

- [ ] Write failing tests for the last two Review Focus lines
- [ ] Implement: exact matches first, biblical titles second, Wikidata lookup last
- [ ] Audit every OrthodoxWiki match of an approved saint

### Task 3: Show the gaps

**Files:** Modify `main.py` (`run_review`), `README.md`, `CLAUDE.md`

- [ ] List approved saints whose text fails `is_story`
- [ ] Update docs, run every check, run against a copy of the database, show before/after
