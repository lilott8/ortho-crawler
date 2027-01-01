# Audit backend Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One person can see what to do next for the first release, answer each question with one key without waiting, and see what the data says as a whole.

**Architecture:** Keep the site, its question pages and `decisions.jsonl`. A waiting list in the page saves answers in the background; `Site.save` says what each one replaced, so undo works. New questions and findings are worked out in `insights.py` from `audit.Model`.

**Tech Stack:** Python 3 standard library, plain JavaScript without a build step. No new dependency.

**Spec:** [`2027-01-01-audit-queues-design.md`](../specs/2027-01-01-audit-queues-design.md)

## Global Constraints

- Never change how ids, fact ids (`dataset.fact_key`), `dataset.digest` or `audit.icon_facts` are made. No SQL or schema change.
- Decisions from these pages are checked and written by `audit.Site` only. Page text goes in through `h()`, never as HTML.
- No number keys for a question that names several people. Lists of 20 only for short saints.
- Say Julian and Gregorian, never "old" or "new" calendar.
- Work on copies. Never open `/Users/jason/tmp/db/orthodoxwiki.db` or write the main checkout's `decisions.jsonl`. In a test
  config the keys are `database.backend` and `database.path`; assert the path before opening it.
- Python: `/Users/jason/code/ortho_scraper/.venv/bin/python`, called `$PY` below. Each task ends with every check passing, run side by side:
  `$PY -m py_compile *.py && ls test_*.py orthocal.py | xargs -P 6 -I{} sh -c '"$PY" {} >"$LOGS"/{}.log 2>&1 || echo FAILED {}'`; expected: no `FAILED`. Export `PY` and `LOGS` (a folder of the session) first.

## Review Focus

1. **The same question answered twice before the first save ends:** the last answer counts, and undo brings back what was decided before both. (Task 3)
2. **A fact added by hand is ruled on in a dispute:** its decision holds the whole fact (`record`), which must survive. (Task 4)
3. **Three names in a chain, A = B and B = C, where A and C have Wikidata ids:** the second answer is refused. (Task 2)
4. **The browser's reload or a link to `/approve` while answers wait:** it asks first, and nothing is lost if the person stays. (Task 3)
5. **An import finishes during a walk:** answers about things that are gone are refused with a reason, and the walk goes on. (Task 3)

## Files

| File | Change |
|---|---|
| `audit.py` | `Site`: speed, `save` returns what was before, pairs, `short_saints`; `Model.queues`: groups and new queues |
| `dataset_build.py` | `build(..., doubtful=None)` |
| `dedupe.py` | `_decided` and `_carried_out` become `decided` and `carried_out` |
| `insights.py`, `test_insights.py` | New: leads, disputes, findings. Pure: no database, network or writing |
| `audit_queue.js`, `test_outbox.py` | New: waiting list, undo, keys, pace. The test runs it in `node`, and says "skipped" without it |
| `audit_pages.js` | New: pair, dispute, short saints, front page, insights |
| `audit.html` | Answers go through the waiting list; buttons get keys |
| `curate.py` | Serves the two scripts, `/insights`, `/saints/<ids>` |

The existing script stays in `audit.html`: moving 900 lines would change nothing for the user. New code goes into the two new files, loaded before it.

---

### Task 1: Speed

**Files:** Modify `audit.py` (`Site._row_of`, `Site._try`, `Site.feed`, `Site.saint`, `Model.work`), `dataset_build.py` (`build`). Test `test_audit.py`, `test_dataset_build.py`.

**Interfaces:**
- Produces: `build(..., doubtful: Optional[Set[str]] = None)`: the result of `maybe_known`, worked out when `None`.
- Produces: `Site.model_now() -> Model`: `current()`, or the last model while a save holds the lock. For reading pages only.

- [ ] **Step 1: Failing tests** in `test_audit.py`:
  - `test_kept_between_saves`: count calls of `dataset_build.maybe_known` by patching it. Two saves of `name:` decisions: 1 call. After a `pair:` decision `different`: 2. After `feed`: 3.
  - `test_pages_open_during_a_save`: hold `s.lock` in another thread; `s.saint(sid)["name"]` answers within 1 second.
- [ ] **Step 2: Run** `$PY test_audit.py`. Expected: fails on the call count.
- [ ] **Step 3: Implement.** In `Site` keep `(sorted different pairs, doubtful)`, reset by `feed`. In `_row_of` and `Model.work` make `saint_ids.current(...)` once and pass that to `final`. `Site.saint` and `Site.work` read `model_now()`.
- [ ] **Step 4: Compare on the copies** in `/private/tmp/claude-501/s/546293895840/scratchpad/{real,full}`, with and without the change. Expected: `built.records` identical; for 50 saints `saint(id)` and `check_of(id)` identical; a page under 0.1 s. Write the times into the commit message.
- [ ] **Step 5: All checks, then commit** "Keep what a save doesn't change, and open a saint at once".

### Task 2: What a save replaced, and pairs

**Files:** Modify `audit.py` (`Site.save`, `_MAY_SAVE`, `summary`), `dedupe.py`, `curate.py` (`_save`). Test `test_audit.py`.

**Interfaces:**
- Consumes: Task 1.
- Produces: `Site.save(entries, add=()) -> Dict[str, dict]`: for every key written, the earlier decision or `{"undo": True}`. `/save` replies `{"before": {...}}`.
- Produces: `dedupe.decided(rows, decisions)`, `dedupe.carried_out(rows, split, join, claims)`: as the private ones today.
- Produces: `summary()["overview"]["joins"]: int`: names decided on but not yet joined or split in the database.

- [ ] **Step 1: Failing tests** in `test_audit.py`:
  - `test_before`: rename a saint to "A", then "B". The second save returns `{"name:<sid>": {"name": "A"}}`, the first `{"undo": True}`. Saving what was returned brings the earlier state back, also for a `fact:` decision with a `record`.
  - A `checked:` or `topic:` decision whose digest no longer fits comes back as `{"undo": True}`, because the old one would be refused.
  - `test_pairs_from_the_page`: `same` for two names saves and makes `joins` 1. Refused, with nothing written: a name not in the database ("gone"), two Wikidata ids, and a chain that would join two ("two Wikidata ids").
- [ ] **Step 2: Run.** Expected: fails, `save` returns `None`.
- [ ] **Step 3: Implement.** Allow `pair`. For a `same` pair, run `carried_out(rows, *decided(rows, decisions), claims)` with the new decisions; refuse it unless both names then have one main saint.
- [ ] **Step 4: All checks, then commit** "Say what a save replaced, and take pairs".

### Task 3: The waiting list and keys

**Files:** Create `audit_queue.js`, `test_outbox.py`. Modify `audit.html`, `curate.py` (serve `/audit_queue.js` and `/audit_pages.js`, and no other file). Test `test_outbox.py`, `test_audit.py` (`test_server`).

**Interfaces:**
- Consumes: `/save` and its `before`.
- Produces, in `audit_queue.js`:

```js
// post(decisions) -> before. Throws Refused when the site says no, anything else when it can't be reached.
class Refused extends Error {}
class Outbox {
  constructor(post, { changed, refused, saved, retry = 3000 })  // callbacks: (), (item, reason), ()
  add(item)        // {kind, id, decisions, said}; starts a save if none runs
  async undo()     // -> the item taken back, or null
  forget()         // after a join: nothing before it can be undone
  get waiting()    // number of answers not saved yet, those being saved included
  async settled()  // resolves once nothing waits; rejects if the site can't be reached
}
```

- Produces, in `audit.html`: `answer(kind, id, decisions, said)`; `key(k, label, act, main)`, a button that shows its key and has `data-key`.

- [ ] **Step 1: Failing test** `test_outbox.py`: runs `node` on `audit_queue.js` with a fake `post`, prints "skipped: no node" without it. Cases:
  - Three answers added during a save go out together in the next one.
  - Of 8 answers the 5th is refused: 7 are saved, `refused` is called once with the 5th and its reason.
  - Undo of a waiting answer posts nothing; during its save it waits, then posts `before`; after it, posts `before`.
  - One key answered twice while waiting: one post with the last answer; undo posts the decision from before both.
  - `post` fails twice as unreachable, then works: nothing is lost, and `waiting` is 0 only at the end.
- [ ] **Step 2: Run** `$PY test_outbox.py`. Expected: fails, no such file.
- [ ] **Step 3: Implement `Outbox`.** A refused batch is split in halves, each sent alone, until single answers are refused.
- [ ] **Step 4: Use it in `audit.html`.** `answer` adds and steps on at once, with no redraw. `saved` runs `load()` and drops coming items of the walk that their queue no longer has. A refused item becomes the next one, its reason on top. `save()` (dialogs, joins, icons) first awaits `settled()`. `beforeunload` asks while answers wait. The number waiting stands in the foot of every question, and in the navigation.
- [ ] **Step 5: Keys** as in the spec's table, on the pages for tie, wrote, read, topic, about, shelf, page, ref, entry, saint and icon. The handler clicks the button in `.foot` or the leads with that `data-key`; the rule against typing in fields and dialogs stays.
- [ ] **Step 6: Check in the browser** on a copy of `full`: 10 ties with `A` and `R` without waiting; `U` three times; stop the site with two answers waiting, start it again, both are saved; press reload while one waits, it asks.
- [ ] **Step 7: All checks, then commit** "Answer without waiting, one key each".

### Task 4: Pairs, disputes and likely saints

**Files:** Create `insights.py`, `test_insights.py`, `audit_pages.js`. Modify `audit.py` (`queues`, `summary`), `curate.py`, `audit.html` (`entry`, `pageOf`, `nameOf`). Test `test_insights.py`, `test_audit.py`.

**Interfaces:**
- Consumes: Tasks 2 and 3.
- Produces in `insights.py`:
  - `importance(model) -> Dict[str, Tuple[int, int, int]]`: id -> (ties, lives of others that name them, books). Kept on the model. Names of at least 3 words that only one person has; looked up by their first word (0.3 s; one large pattern took 35 s).
  - `weight(counts) -> int`: ties + lives + min(books, 10).
  - `entry_leads(model, entries) -> Dict[str, List[str]]`: entry id -> up to 3 ids, best first.
  - `pair_leads(model, rows, claims) -> List[Tuple[str, str]]`: two names.
  - `disputes(model) -> List[dict]`: `{"id": "<sid>:<kind>", "saint", "kind", "facts": [model._shown(f)], "rest": {fact id: the decision without status and note}}`.
- Produces: `Site.summary(pairs: List[dict])`, the undecided pair items of `build_pairs`, instead of their number. Its reply gets `pairs`, `disputes`, and `leads` and `several` on each entry.

- [ ] **Step 1: Failing tests** in `test_insights.py`, built with `test_audit.site`:
  - Entry: "Beheading of St John the Baptist" leads to the candidate John the Baptist, and comes before an entry that confirms nobody. A shared day and first name alone gives no lead. A title naming two people has `several` true.
  - Pair: a candidate and a calendar's saint with one first name and day are asked. Not asked: two Wikidata ids, a decided pair, a pair of `dedupe.told_apart`, "Cyril and Methodius" with Cyril.
  - Dispute: two births make one question; a disputed repose of the same saint another. With every fact of it decided as `disputed` it is gone. `rest` keeps the `record` of a fact added by hand.
- [ ] **Step 2: Run.** Expected: fails, no module `insights`.
- [ ] **Step 3: Implement** the rules of the spec's "New questions". Queue `disputed` gets kind `dispute`, `pairs` kind `pair`. Entries with leads become queue `likely`, by weight of their best candidate; the rest stay in `unlinked`. Change the tests' `summary(0)` to `summary([])`.
- [ ] **Step 4: Pages** `pairPage(id)` and `disputePage(id)` in `audit_pages.js`, and leads with keys on `entry(id)`. A pair says which name becomes the main one: the one with a Wikidata id, else the one in the database longest, as `dedupe.decided` does. A dispute saves `{...rest, status, note}`: `accepted` with "Checked: the right one of 2", `rejected` with "Checked: 0304~ is right", or `disputed` with "Checked: left as disputed".
- [ ] **Step 5: "Join them now"** on the pairs page and where `joins` > 0: awaits `settled()`, posts `/apply`, shows its message, calls `forget()` and `load()`. With a 409 it says a run is writing saints and nothing is lost.
- [ ] **Step 6: Look at the leads** of `full`: all pair leads and 20 entry leads picked with `random.seed(1)`. Report how many look right, by name. Under half: tighten the rule, add the case to the test, and repeat with another seed.
- [ ] **Step 7: In the browser:** decide 3 pairs, join, see them on the saint's page, separate one. Link a feast to John the Baptist: he becomes confirmed.
- [ ] **Step 8: All checks, then commit** "Ask about pairs, disputes and likely saints".

### Task 5: Sign off short saints in lists

**Files:** Modify `audit.py`, `curate.py` (`/saints/<id>,<id>`, at most 20), `audit_pages.js`. Test `test_audit.py`.

**Interfaces:**
- Consumes: `Outbox`, `Site.saint`.
- Produces: `Model.short() -> List[str]`: confirmed, state not `checked`, no life, nothing disputed, `len(check_of(id)) - 1 <= 6`; sorted by sources, churches, name. Queue `short`; `unchecked` keeps the others.

- [ ] **Step 1: Failing tests:** a saint with a life, one with a dispute, a candidate and one with 7 facts aren't in `short`; `short` and `unchecked` share nobody and together are all unchecked confirmed saints; `/saints/` with 21 ids gives 400.
- [ ] **Step 2: Run.** Expected: fails.
- [ ] **Step 3: Implement** it and the page `#/short`: every fact with status, source and link; a ticked box per saint; `A` signs off the ticked ones as one `checked:` answer each, then shows the next 20. Afterwards "Look at the 3 you left out" starts a walk through them.
- [ ] **Step 4: In the browser:** untick 2 of 20 and sign off: 18 are checked. Rename one in a second tab before signing: only that one comes back, with the reason.
- [ ] **Step 5: All checks, then commit** "Sign off short saints in lists of 20".

### Task 6: Insights

**Files:** Modify `insights.py`, `curate.py` (`/insights`), `audit_pages.js`, `audit.html` (navigation; `overview`'s charts move there). Test `test_insights.py`, `test_audit.py` (`test_server`).

**Interfaces:**
- Consumes: `importance`, `weight`.
- Produces: `findings(model) -> List[dict]`, each shaped like a queue, `{"id", "kind", "title", "why", "items", "notes": {item: text}}`, without empty ones; `centuries(model) -> List[dict]`: `{"century", "saints", "others"}` by birth, else repose; `reliability(model) -> List[dict]`: `{"source", "accepted", "rejected", "disputed"}`.

- [ ] **Step 1: Failing tests:** one case in and one out for each finding of the spec. Besides:
  - "Important": a modern writer who is no saint isn't listed; the note reads like "4 ties, named in 68 lives; only a candidate, no feast day".
  - "Rests on one source": a saint with a day from both oca.org and orthocal.info is in neither list.
  - `centuries`: `0304~` and `03XX` are the 4th, `-0100` is 2nd BC, `[0300..0450]` counts nowhere.
  - `reliability`: a fact with `same_as` or `moved_to` isn't counted as rejected.
- [ ] **Step 2: Run.** Expected: fails.
- [ ] **Step 3: Implement.** `/insights` is worked out on request and kept on the model. Findings open through `todo(id)`, which also looks among them and shows `notes`. A source under 20 judged facts shows numbers and no percentage.
- [ ] **Step 4: In the browser** on `full`: each finding's number equals its list; Mary, Paul and John the Baptist are in "Important"; `/insights` answers within 2 seconds.
- [ ] **Step 5: All checks, then commit** "Insights: what matters, what lacks, what to trust".

### Task 7: Front page

**Files:** Modify `audit.py` (`Model.queues`, `overview`), `audit_pages.js`, `audit_queue.js` (pace), `audit.html`. Test `test_audit.py`.

**Interfaces:**
- Consumes: everything above.
- Produces: `GROUPS: Dict[str, int]` in `audit.py` (queue id, or its part before `:`, -> 1 to 7) and `group` on each queue; queues sorted by group. `overview["never_imported"]`: of "people" and "books", those without one record (our own CCEL list doesn't count).

- [ ] **Step 1: Failing tests:** every id `queues` can give is in `GROUPS` (read them from the source with a regular expression, so that a new queue without a group fails); `licenses` comes before `pairs` before `disputed` before `short`; with no records `never_imported == ["people", "books"]`, with one person `["books"]`.
- [ ] **Step 2: Run.** Expected: fails.
- [ ] **Step 3: Implement** `nextUp()` as the page `#/`: banner, "Continue" (the first queue with something in it), groups 1 to 4 open, 5 to 7 in `<details>`. Each row: how many, what answering does, and time left. `#/todo` shows the same groups, all open.
- [ ] **Step 4: Pace:** `localStorage` keeps the last 50 times of each kind, each at most 60 seconds, and today's count. The time left is median × number, from 20 times on.
- [ ] **Step 5: In the browser** on `real` and `full`: `real` says people and books were never imported. At 375 pixels wide nothing is cut off. Reloading keeps today's count.
- [ ] **Step 6: All checks, then commit** "Front page: what to do next, for the release".

### Task 8: Documents and the last check

**Files:** Modify `README.md` ("Audit the data set"), `CLAUDE.md` (architecture: `insights.py`, the scripts, `Site.save`), `docs/DESIGN.md` ("Review", "Not done", the 5.6 seconds). Create `docs/adr/0019-answers-save-in-the-background.md` (also lists of 20, and why not only what changed is rebuilt). Delete this plan and the spec.

- [ ] **Step 1:** Write them.
- [ ] **Step 2:** All checks once more, and a walk through every kind of question in the browser on `full`. Compare `build/dataset` made before the branch and after it from one copy: identical.
- [ ] **Step 3:** Commit "Document the review site's queues and insights". Report what was checked, the leads that looked wrong, and that Postgres wasn't tested.
