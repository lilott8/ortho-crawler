# Audit site plan

**Goal:** see, check and correct everything in the data set from the `curate` page.
**Spec:** [`2026-12-30-audit-site-design.md`](../specs/2026-12-30-audit-site-design.md)
**Stack:** Python 3.9 standard library, one HTML file, no new dependencies. Saves go only to
`decisions.jsonl` (and new ids to `dataset/saint_ids.jsonl`).

## Task 1: Sign-off and the new decisions (`curation.py`, `dataset.py`, `dataset_build.py`)

- `dataset.digest(record: dict) -> str`: 12 hex of what a record says; not status, note,
  evidence, or which saint.
- `curation`: kinds `checked`, `name`, `place`; `undo` in `load` and `append`.
- `dataset_build.passed(decisions, known) -> set[(fact id, digest)]`; `build` accepts those,
  takes `name:` and `place:`, and reports `checked:` and `name:` of nobody as unused.
- Tests in `test_curation.py`, `test_dataset_build.py`: a check accepts; changed text is imported
  again; `fact:` wins; checks follow a join; undo brings back the source's view.

## Task 2: What needs attention (`audit.py`, `test_audit.py`)

- `audit.model(built, decisions, known, claims, icons, released, app) -> dict`: rows, queues, numbers.
- `audit.saint(...)`, one saint with facts, evidence and digests.
- `audit.icon_facts(icon) -> {field: digest}`.
- `audit.history(path) -> list`: lines newest first, dated with `git blame`.
- Tests: each queue has the right members; changed vs unchecked; icons like saints.

## Task 3: Server (`curate.py`, `main.py`)

- `GET /` audit page, `/approve` old page, `/audit`, `/saint/<id>`, `/facts`, `/history`;
  `POST /save {decisions: {...}, add: [facts]}`. `/decide` signs icons off.
- Tests: other origins refused; a save that breaks the release refused and not written; a stale
  sign-off refused; new ids written first.

## Task 4: Pages (`audit.html`)

Overview, To do, Browse, Saint, Entry, Icon, History. Checked in a browser, light and dark,
on a copy of the real database.

## Review focus

1. Source text containing HTML must show as text.
2. Two edits in quick succession must both be kept.
3. A saint joined to another while a page is open: old links go to the saint that stands.
4. A release that is already blocked must not stop editing.
5. `decisions.jsonl` damaged by hand while the page runs: named, never overwritten.
