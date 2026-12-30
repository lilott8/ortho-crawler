# Saint Data Set, First Release: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a versioned data set of confirmed Orthodox saints from the data we already hold, with every human decision in one JSONL file.

**Architecture:** The crawl database keeps holding what sources said. `decisions.jsonl` and `dataset/saint_ids.jsonl`, both in git, hold what can't be rebuilt. A new `dataset` command combines them into a fresh SQLite file each run, checks it, and writes the release. The data set is a build output, so it needs no migrations and no Postgres version.

**Tech Stack:** Python 3 standard library (`sqlite3`, `json`), the existing aiosqlite/asyncpg storage, pyhocon. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-30-saint-dataset-design.md`; its test case is `docs/superpowers/specs/saint-dataset-test/`.

## Global Constraints

- Scope: saints venerated by at least one Eastern Orthodox church. Only `confirmed` saints are released.
- Blank always means unknown, never no.
- Every fact has evidence: source, locator, retrieved. Wikidata facts are labelled `wikidata`, never `wikipedia`.
- Facts built by code are `imported`. Only a decision makes one `accepted`, `disputed` or `rejected`.
- A saint's ID is permanent and never reused. The app's `saint:<QID>` and `icon:<hash>` ids don't change.
- No text is released without a license and an attribution.
- Say Julian or Gregorian, never "old" or "new" calendar.
- Every outbound request goes through `http_client.Http`. All tests are offline scripts, run with `./.venv/bin/python test_x.py`.
- **Releasing is local.** Nobody uploads a release until orthocal's author has answered about reuse.

## Review Focus

1. A crash halfway through saving a decision: the next load names the damaged line and nothing is overwritten (Task 1).
2. A hand-edited `decisions.jsonl` without a final newline: the next decision starts on its own line (Task 1).
3. orthocal fails for one month of one year: that month's feasts are skipped, not mistaken for moving ones or deleted (Task 3).
4. Two saints are joined, then split again: each keeps or regains a sensible ID and none is reused (Task 5).
5. orthocal renames an entry, so a released saint loses its only evidence: the release stops instead of silently dropping the saint (Task 8).

## Files

| File | Responsibility |
|---|---|
| `curation.py` | reads, checks and appends `decisions.jsonl`; turns it into `Corrections` |
| `decisions.jsonl` | every human decision (replaces `curation.json` and `corrections { }`) |
| `orthocal.py`, `main.py` | also import the calendar's `feasts` |
| `dataset.py` | the data set's tables: open, add a record, check, flatten |
| `dataset/schema.sql`, `dataset/lists.json` | tables and fixed lists |
| `saint_ids.py`, `dataset/saint_ids.jsonl` | permanent IDs |
| `dataset_build.py` | database rows + decisions → records |
| `dataset_release.py` | the `dataset` command: build, check, compare, write |

---

### Task 1: Decisions as JSONL

**Files:** Modify `curation.py`, `curate.py`, `test_curation.py`, `test_saint_rule.py`, `test_dedupe.py`

**Interfaces — produces:**
- `curation.load(path: str) -> Dict[str, dict]`: entries by key, without the `key` field. Missing file → `{}`.
- `curation.append(path: str, entries: Dict[str, dict]) -> int`: adds a line per entry that differs from the current one; returns how many.
- `curation.add_auto(path, new) -> int`: unchanged meaning, uses `append`.
- `curation.save` is removed.

One line per decision, `key` first; the last line for a key wins:

```json
{"key": "saint:Q44269", "status": "approved", "name": "Saint Nicholas"}
```

| Key | Required fields |
|---|---|
| `saint:<QID>` | `status` approved/rejected, `name` |
| `icon:<hash>` | `status` approved/rejected, `name`, `saints` when approved |
| `pair:<hash>` | `status` same/different, `pair` of two; the hash must match `pair_key(*pair)` |
| `feast:<QID>` | `days` and/or `remove`, each a list of real `MM-DD` days |
| `qid:<display name>`, `owiki:<title>`, `orthocal:<entry>` | `qid`: `Q…`, or `none` for `owiki` |

`note` is allowed on all.

- [ ] **Step 1: Write failing tests in `test_curation.py`**

```python
def test_decisions_file():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "d.jsonl")
        yes = {"status": "approved", "name": "Ж"}
        assert curation.load(path) == {}
        assert curation.append(path, {"saint:Q1": yes}) == 1
        assert curation.append(path, {"saint:Q1": yes}) == 0, "no line for no change"
        no = {"status": "rejected", "name": "Ж"}
        curation.append(path, {"saint:Q1": no})
        assert curation.load(path) == {"saint:Q1": no}, "the last line wins"
        assert len(open(path, encoding="utf-8").readlines()) == 2, "history stays"

def test_file_without_final_newline():
    # append after a line with no "\n": load() must return both keys

def test_damaged_line_is_named():
    for bad in ('{"key": "saint:Q1", "sta', '{"key": "sant:Q1", "status": "approved", "name": "x"}',
                '{"key": "feast:Q1", "days": ["02-30"]}', '{"key": "feast:Q1"}',
                '{"key": "saint:Q1", "status": "maybe", "name": "x"}',
                '{"key": "pair:000000000000", "status": "same", "pair": ["a", "b"]}'):
        # line 1 is valid, line 2 is `bad`: load() raises ValueError containing "line 2",
        # and append() raises too, leaving the file's bytes as they were
```

- [ ] **Step 2:** Run `./.venv/bin/python test_curation.py`. Expected: fails, no attribute `append`.
- [ ] **Step 3: Implement.** `append` loads first (so a damaged file raises), adds a missing final newline, then does one `write` followed by `flush` and `os.fsync`.
- [ ] **Step 4:** In `curate.py`, replace load-merge-save in `do_POST` with `append` under the same lock, then refresh `decisions` from `load`. Replace `curation.save(` with `curation.append(` in the three test files.
- [ ] **Step 5:** Run `test_curation.py`, `test_saint_rule.py`, `test_dedupe.py`. Expected: all pass.
- [ ] **Step 6:** Commit: `Keep decisions as one line each`

### Task 2: Move the corrections and the real decisions over

**Files:** Modify `curation.py`, `config.py`, `main.py`, `scraper.conf`, `lilott8.conf`, `test_dedupe.py`, `test_saint_claims.py`, `README.md`, `CLAUDE.md`. Create `decisions.jsonl`. Delete `curation.json`.

**Interfaces:**
- Consumes: `load`, `append` (Task 1).
- Produces: `curation.corrections(decisions: Dict[str, dict]) -> config.Corrections`; `main._read_decisions(config) -> None`, which sets `config.corrections` from `config.saints.curation_path` and does nothing when that is `None`.
- `Corrections` loses `same_saint` and `different_saints`; `_decided_pairs(config, status)` reads only the file.

- [ ] **Step 1: Failing test in `test_curation.py`**

```python
def test_corrections_from_decisions():
    c = curation.corrections({
        "feast:Q1": {"days": ["04-28"], "remove": ["05-11"]}, "feast:Q2": {"remove": ["01-17"]},
        "qid:Foo": {"qid": "Q3"}, "owiki:Bar": {"qid": "none"}, "orthocal:Baz": {"qid": "Q4"},
        "saint:Q9": {"status": "approved", "name": "x"}})
    assert c.feast == {"Q1": ["04-28"]} and c.feast_remove == {"Q1": ["05-11"], "Q2": ["01-17"]}
    assert (c.saint_qid, c.owiki_qid, c.orthocal_qid) == ({"Foo": "Q3"}, {"Bar": "none"}, {"Baz": "Q4"})
```

- [ ] **Step 2:** Run it; expect failure. Implement `corrections`.
- [ ] **Step 3: Config.** Replace `test_corrections_config` and `test_corrections_load` with one test: a config whose `corrections` block holds any entry raises `ValueError` mentioning `decisions.jsonl`; an absent or empty block loads. Replace `_load_corrections` with that check.
- [ ] **Step 4: Wiring.** Call `_read_decisions` at the start of `run_once`, `run_readonly` and `main_curate`'s `load`, so a loop picks up new decisions each pass. Add the `decisions` parent parser to `enrich`. Default `--curation` becomes `decisions.jsonl`. Rewrite the pair cases of `test_dedupe.py` to put `pair:` entries in the file.
- [ ] **Step 5: Migrate.** Before deleting anything, use a throwaway script to load `curation.json` and `lilott8.conf`'s corrections with the *old* code (`git show 7a28aaf:curation.py`, `…:config.py`), and append both, sorted by key. Each trailing `# comment` in the config becomes that entry's `note`; so does the comment above a group, on each entry of the group.
- [ ] **Step 6: Prove it.** The script asserts that every `curation.json` entry is equal in `decisions.jsonl`, that `curation.corrections(...)` equals the old `Corrections` field by field, and that the pairs match as sets. Expected: 2,415 decisions, 36 `feast`, 9 `owiki`, 14 `pair`; 2,474 lines. If the files changed since 2026-12-30, the assertions decide, not these counts.
- [ ] **Step 7:** `run_review` prints JSONL lines. Undecided ones start with `#`, and `load` skips blank lines and lines starting with `#`. Add that to `test_file_without_final_newline`.
- [ ] **Step 8:** Remove both `corrections` blocks. Update the README ("Corrections & review", the file table) and CLAUDE.md wherever they name `curation.json` or `corrections { }`.
- [ ] **Step 9:** Run every check: `for t in test_*.py orthocal.py; do ./.venv/bin/python "$t" || break; done`. Then `export` from a copy of the real database, before and after; `sqlite3 a.db .dump` and `sqlite3 b.db .dump` must be identical.
- [ ] **Step 10:** Commit: `Move corrections and approvals into decisions.jsonl`
- [ ] **Step 11: Fix Isaac of Nineveh**, who shows the life of Isaac of Spoleto. Append `owiki:Isaac the Syrian` → `none` and `owiki:Isaac of Syria` → `Q462966`, each with a note. Run `enrich` on a copy of the real database; his bio must now begin with Isaac of Nineveh. Commit: `Give Isaac of Nineveh his own life`

### Task 3: Import the calendar's great feasts

orthocal lists its highest-ranked commemorations under `feasts`, not `saints`, and we read only `saints`. So Nicholas (12-06) and Constantine and Helen (05-21) are missing from our calendar data. `feasts` also holds moving days ("Saturday before Nativity", "St Thomas Sunday").

**Files:** Modify `orthocal.py`, `main.py` (`run_calendar`), `test_saint_claims.py`, `CLAUDE.md`

**Interfaces — produces:** `orthocal.fetch_tradition_year(http, year, tradition) -> Dict[str, Set[str]]` keeps its signature and now includes fixed feasts. A feast is fixed when it has the same `MM-DD` in `year` and `year + 1`.

- [ ] **Step 1: Failing test**, with a fake `http.get_json` serving both years:

```python
# 2024 and 2025 both have feasts ["St Nicholas the Wonderworker, Abp. of Myra in Lycia"] on 12-06;
# "Saturday before Nativity" is on 12-21 in 2024 and 12-20 in 2025; "Nativity of Christ" on 12-25.
assert days["St Nicholas the Wonderworker, Abp. of Myra in Lycia"] == {"12-06"}
assert "Saturday before Nativity" not in days
# 2025-12 raises HttpError: no December feast is returned, December `saints` still are.
# A name in both `saints` and `feasts` appears once. Feb 29 `saints` of 2024 survive.
```

- [ ] **Step 2:** Run; expect failure. Implement. Fetch `year + 1` for feasts only.
- [ ] **Step 3:** Run `test_saint_claims.py` and `orthocal.py`. Expected: pass.
- [ ] **Step 4: Look at the real effect.** On a copy of the real database run `calendar`, then `dedupe --dry-run`, and read every new join. A feast of an event ("Nativity of Christ", "Conception by St Anna of the Theotokos") must not join a saint. For each wrong join, add a case to `test_dedupe.py` and fix the rule.
- [ ] **Step 5:** Record in the commit message how many of the 206 approved saints without a feast day now have one. Update the calendar section of CLAUDE.md (48 requests, both lists).
- [ ] **Step 6:** Commit: `Import the calendar's great feasts too`

### Task 4: The data set's tables

**Files:** Create `dataset.py`, `dataset/schema.sql`, `dataset/lists.json`, `test_dataset.py`, `test_dataset.jsonl`. Remove `docs/superpowers/specs/saint-dataset-test/`, whose content moves here.

**Interfaces — produces:**
- `dataset.create(path: str) -> sqlite3.Connection`: new file with tables and lists, foreign keys on.
- `dataset.add(conn, record: dict) -> None`: one record in the `test_saints.jsonl` shape; raises `ValueError` on a bad date, day or list value, and on a fact without evidence.
- `dataset.check(conn) -> None`: raises `ValueError` naming the saint when `confirmed` and "kept by an Eastern Orthodox church" disagree.
- `dataset.flat(conn, saint_id: str) -> dict`
- `dataset.fact_key(record: dict) -> str`: the record's identity, readable: `observance:c-1a2b…:oca:08-30`, `name:s000001:Amos`, `life_event:s000001:repose:1553-08-30`, `text:s000001:life:en:wikipedia`.

- [ ] **Step 1:** Move the files with `git mv` where tracked. Split `check.py` into `dataset.py` (functions above) and `test_dataset.py`.
- [ ] **Step 2: Extend the schema to the whole design:** `saint.merged_into`, `name.script`, `place.latitude`/`longitude`, and a `text` table (`saint`, `kind` life/summary, `language`, `body`, `license` NOT NULL, `attribution` NOT NULL).
- [ ] **Step 3: Tests:** all test saints load and pass `check`; `flat` of Alexei shows ROCOR `martyr` 1981-11-01 and Russia `passion_bearer` 2000-08-20 through his group; `flat` of Alexander lists `oca` under `venerated_by`. Each of these must raise: church `ocaa`, date `1533-8-30`, day `02-30`, no evidence, Dioscorus marked `confirmed`, a text without a license, `rejected` without a note. Every `fact_key` in the file is unique.
- [ ] **Step 4:** Run `./.venv/bin/python test_dataset.py`. Expected: `dataset self-check OK`.
- [ ] **Step 5:** Commit: `Add the data set's tables`

### Task 5: Permanent IDs

**Files:** Create `saint_ids.py`, `test_saint_ids.py`

**Interfaces — produces:**
- `saint_ids.load(path) -> List[dict]`, `saint_ids.append(path, lines: List[dict]) -> None`
- `saint_ids.assign(known: List[dict], families: List[List[str]]) -> Tuple[List[str], List[dict]]`: one ID per family, in order, and the lines to append.

A family is every key of one saint: its QID first if it has one, then its names. A line is `{"id": "s000001", "keys": [...]}`, or with `"merged_into": "s000002"`. The last line for an ID wins.

Rules: no known key → next number after the highest ever used. One known ID → that ID, plus a line if there are new keys. Several → the lowest is kept and the others get `merged_into`. One ID claimed by two families (a split) → the family holding the line's first key keeps it; the other takes back an ID that was merged into it and holds one of its keys, else a new one.

- [ ] **Step 1: Failing tests:** same input twice gives the same IDs and no new lines; a saint gaining a QID keeps its ID; join then split gives both original IDs back; a split without earlier IDs gives one new number; numbers of merged saints aren't reused; the order of families doesn't change existing IDs.
- [ ] **Step 2:** Run; expect failure. Implement. Run; expect pass.
- [ ] **Step 3:** Commit: `Give each saint a permanent ID`

### Task 6: Build the records

**Files:** Create `dataset_build.py`, `test_dataset_build.py`. Modify `storage.py`, `dedupe.py` (rename `_is_group` to `is_group`).

**Interfaces:**
- Consumes: `curation.load`, `saint_ids.assign`, `Storage.all_saint_names(include_merged=True)`, `Storage.export_saints()`.
- Produces: `Storage.dataset_claims() -> List[dict]` with `saint_id` (the main saint), `claimed_as`, `field`, `value`, `source`, `observed_at`; `dataset_build.build(saints, claims, bios, decisions, known_ids) -> Built`, where `Built` is a NamedTuple `(records: List[dict], new_ids: List[dict], report: Dict[str, List[str]])`; `dataset_build.occasion_of(title: str) -> str`; `dataset_build.names_one_person(title: str) -> bool`.

Rules:

| From | Becomes |
|---|---|
| each orthocal entry | a `commemoration`, id `c-` + first 12 of the entry's sha1 |
| its tradition and day | an `observance` by `slavic_tradition` or `greek_tradition`; locator `https://orthocal.info/api/<tradition>/gregorian/<year>/<m>/<d>/` |
| an entry whose row was joined to another saint | linked to that saint |
| an entry naming one person | linked to its own saint |
| any other entry (several people, an event, an object) | a commemoration with no saint, listed in `report["unlinked"]` |
| Wikidata aliases | `name`, kind `variant`, language `en`, source `wikidata` |
| other joined names | `name`, kind `variant`, source orthocal |
| the served bio | `text`, kind `life`, language `en`; locator is the first URL in its attribution |
| QID | `external_id` `wikidata`, and `app` = `saint:<QID>` |
| `feast:` days on a confirmed saint that no entry covers | `observance` by `eastern_orthodox`, `accepted`; source `decisions`, locator the key |
| other Wikidata feast days | left out, because they name no church; counted in `report["no_church"]` |

Scope: rejected in `saint:` → no record. Linked to an orthocal observance → `confirmed`. Otherwise, has a QID → `candidate`. Otherwise no record. Name: the decision's, else the row's own for a QID, else `clean_commemoration`. Kind: `angel` if the name contains "archangel", `group` if `is_group`, else `person`.

- [ ] **Step 1: Failing tests for the readers**, with real entries:

```python
for title, one in (("Holy Martyr Pionius (250)", True), ("Theneva of Glasgow", True),
        ("Repose Ven. Herman of Alaska, Wonderworker of All America", True),
        ("Blessed Augustine, bishop of Hippo (430), and his mother Monica (387)", False),
        ("Sash of the Theotokos", False), ("Nativity of Christ", False),
        ("Translation of the relics of St. Nectarius the Wonderworker, Bishop of Pentopolis", False),
        ("Commemoration of the canonization (1970) of St Herman of Alaska (1837)", False),
        ("Dedication of the Temple of the Holy Great Martyr George in Lydda", False),
        ("853 Martyrs of Thrace who were drowned", False)):
    assert names_one_person(title) is one, title
for title, want in (("Sash of the Theotokos", "object"), ("Trans. Rel. Theodore Stratelates", "relics_moved"),
        ("Miracle of Archangel Michael at Colossae", "miracle"), ("Synaxis of Archangel Gabriel", "synaxis"),
        ("Dormition Righteous Anna, Mother of Theotokos", "repose"), ("Holy Martyr Pionius (250)", "unspecified")):
    assert occasion_of(title) == want, title
```

- [ ] **Step 2: Failing test for `build`** on a small hand-made input covering every table row and scope rule above. Every record must go through `dataset.add`, and `dataset.check` must pass.
- [ ] **Step 3:** Run; expect failure. Implement. Run; expect pass.
- [ ] **Step 4: Read the real result.** Build from a copy of the real database. Read 100 random saints that came only from the calendar, and all of `report["unlinked"]`. Turn each mistake into a test case, then fix the rule. Groups wrongly left unlinked are fine: a person links them in Task 7.
- [ ] **Step 5:** Commit: `Build the data set from what we hold`

### Task 7: Decisions about the data set

**Files:** Modify `curation.py`, `dataset_build.py`, `test_curation.py`, `test_dataset_build.py`

**Interfaces — produces** three more keys, checked by `curation.load`:

| Key | Fields | Effect |
|---|---|---|
| `entry:<orthocal entry>` | `saints`: list of saint IDs, may be empty; `occasion?` | links the entry, replacing the automatic link |
| `scope:<saint id>` | `scope`: `candidate` or `out_of_scope`; `note` required | sets the scope, and marks the saint's calendar links `rejected` with that note. To confirm a saint instead, add a `veneration` fact |
| `fact:<fact_key>` | `status` + `note`, or `record` (a whole new fact, with evidence) | rules on a built fact, or adds one |

- [ ] **Step 1: Failing tests:** an `entry:` naming Augustine and Monica links both; an empty one links none and leaves the report; a `scope:` of `out_of_scope` on a saint with a calendar entry passes `dataset.check` and leaves the link as a `rejected` fact; an added `veneration` by `serbia` makes a candidate `confirmed`; `scope: confirmed` raises; a `rejected` fact stays with its note; an added life event appears with its evidence. `fact:` whose key differs from `fact_key(record)` raises with its line number. A ruling that matches nothing is in `report["unused"]`.
- [ ] **Step 2:** Run; expect failure. Implement. Run; expect pass.
- [ ] **Step 3:** Add a row per key to the README's decisions table. Commit: `Let decisions rule on data set facts`

### Task 8: The release

**Files:** Create `dataset_release.py`, `test_dataset_release.py`. Modify `main.py`, `README.md`, `CLAUDE.md`

**Interfaces — produces:** `run_dataset(db, out_dir, decisions_path, ids_path, version, allow_losses=False) -> None`; the command

```sh
./.venv/bin/python main.py dataset --config lilott8.conf --version 0.1.0 --output published/dataset
```

with `--ids` (default `dataset/saint_ids.jsonl`) and `--allow-losses`.

Written to `out_dir`: `saints.sqlite`; `records/<table>.jsonl`; `saints.jsonl` (one `flat` document per saint); `texts.jsonl`, kept apart for its licenses; `datapackage.json`, describing every file and field with its license; `CHANGES.md`. The release holds confirmed saints only, no rejected facts, and commemorations with their observances even when they have no saint yet. `review.txt` goes next to `out_dir`, not inside it: candidates and the build report.

- [ ] **Step 1: Failing tests:** candidates, out-of-scope saints and rejected facts are in no released file; `texts.jsonl` is the only file with a bio; every table and column of `saints.sqlite` is described in `datapackage.json`; a second identical run changes nothing but the version; `CHANGES.md` counts added, removed and changed saints and names the removed ones.
- [ ] **Step 2: Failing test for the stop:** when more than 1% of the previous release's saints (and at least one) are gone without being merged or ruled out of scope, `run_dataset` raises `ValueError` naming them, and the old release and the IDs file are untouched. `allow_losses=True` releases anyway.
- [ ] **Step 3:** Implement. Write to `out_dir + ".tmp"` and swap at the end; append new IDs only after the checks pass.
- [ ] **Step 4:** Run every check. Expected: all pass.
- [ ] **Step 5: First real build** from a copy of the real database. Confirm Nicholas of Myra, George, Elijah and Nectarius are in it, and Dioscorus isn't. Report the number of confirmed saints, candidates and unlinked entries.
- [ ] **Step 6:** Document the command, its files and the two committed inputs in the README and CLAUDE.md. Commit, including `dataset/saint_ids.jsonl`: `Add the dataset command`

---

## After this plan

Each gets its own plan, because each is useful alone:

1. **Life dates and places from Wikidata** (repose 90%, birth 82%).
2. **Churches' own calendars**, starting with oca.org: fills "venerated by" and confirms candidates.
3. **`curate` pages** for candidates, unlinked entries and disputed facts.
4. **Members of groups** (the Royal Martyrs, the Three Hierarchs), and relationships.
5. **Types** (martyr, hierarch, …) read from titles, then reviewed.
