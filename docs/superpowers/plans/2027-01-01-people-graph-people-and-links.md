# People graph, phase 3: people and links. Implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

Status: **approved 2027-01-01**, with the four defaults below.

**Goal:** People who aren't saints join the data set with their roles and their ties, from three sources, and every OrthodoxWiki saint page is sorted: a saint we have, a new one, or neither.

**Architecture:** Three small importers write what a source says to `source_record`, each row naming people by an id (Wikidata item, OrthodoxWiki page number, or the source's own). `dataset_build` turns ids into people through one matcher, then builds `role`, `gender` and `link` facts. What no id settles goes to a queue on the review site with its best lead filled in. Influence links are collected but not built until the Origen pilot is judged.

**Tech Stack:** Python 3 (asyncio), SQLite and Postgres through `storage.py`, plain HTML and JavaScript. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-31-people-graph-design.md` (Matching, Order of work, Risks)

## What the data says (copy of the live database, 2027-01-01)

### The unmatched OrthodoxWiki saint pages

1,053 of the 1,810 stored pages are in a saint category. **655** match no name we have (the "about 670").

Wikidata has a property for OrthodoxWiki **page numbers** (P7819), and we store those numbers. That is a shared id, so no name has to be guessed. Where a page matched a saint by exact name and both had an id, they agreed 115 times out of 115. But only 284 of all our pages have one.

| What the page is | Pages | How it is settled |
|---|---|---|
| A saint we have, by page number | 30 | by itself |
| A saint we have, already attached by a Wikidata search for the title | 26 | 10 by page number, 16 need a decision |
| Probably a saint we have: name plus feast day, epithet or death year | 261 | queue, lead filled in |
| Perhaps one we have: weaker lead, or named in a group's calendar entry | 128 | queue |
| No lead: a new saint, or one we have under a very different name | about 170 | queue |
| Neither: lists, groups, topics such as "Relics" | about 40 | queue, marked as such |

- So **about two thirds are saints we already have**, and about 170 at most are new. 53 of those are in the Oriental Orthodox categories.
- The split is a program's, not a person's. The last two rows are rounded because I moved about 10 topic pages by eye.
- How good are the 261 leads? Where a Wikidata id could prove it, **121 of 123 were right**. The two wrong ones: Anastasius I of Antioch taken for Anastasius of Sinai, and a Pelagia of Antioch. For the saints without an id, nothing can prove a lead.

### People and ties each source would give

The data set built from the copy has 3,129 people: 2,315 confirmed, 814 candidates. 1,289 have a Wikidata id, 475 of them confirmed.

| Source | People | Ties | Comment |
|---|---|---|---|
| patristic.io | 206: 130 are ours by id, 61 are new by id, 15 need a person | 317; 296 without those about Jesus | Offers two JSON files, so no crawling. 311 ties cite an ancient text. No license found |
| Wikidata | 1,197 of ours have a gender, 648 an office | 180 family ties, 19 ordinations, 87 teachers, 9 influences between people we have | Most ties lead outside, see below |
| OrthodoxWiki | 180 pages in Modern Writers, Hymnographers and Church Fathers, a few of them not people; 62 with an id | 97 successions between two stored pages | 202 pages still to fetch, with Texts |

- **One of patristic.io's ids is wrong:** Isaac of Nineveh points to Kokubunji, a city in Tokyo. The other 191 name the person they should. Ids are therefore checked before use.
- **patristic.io by kind:** opposed 52, cited 52, succeeded 47, knew of 41, wrote 35, met 24, taught 63, baptized 3. 78 of its ties are between two people Wikidata also ties.
- **Wikidata's outsiders**, tied to a confirmed saint: 105 by teaching, 31 by influence, 84 by ordination, and **392 by family**, mostly children and wives of rulers.
- **Ties in OrthodoxWiki's prose are not worth a reader.** "Disciple of", "ordained by", "son of" and the like give 84 ties between two people's pages, and the sample was noisy.
- **A newcomer with a Wikidata id can still be a saint we have**, because 1,840 confirmed saints carry no id. Of patristic.io's newcomers, 7 have a lead to such a saint ("Monica" and "St Monica, mother of Blessed Augustine"). Of Wikidata's 414 outsiders by teaching, influence or ordination, tied to any saint or candidate, 17 do. Nearly all of these 24 look right. They go to the queue, or they would be here twice.
- **Women stay rare:** 57 of 460 confirmed saints with a known gender, 6 of the 192 people of patristic.io with an id, and about 6 of the 180 OrthodoxWiki pages. For 1,855 confirmed saints, no source says.

### The wider crawl and the saints

- None of the 202 new pages would attach to a saint by name. Four match rows that are topics, such as "Lord's Prayer".
- The design's rule for attaching lives (id, decision, or a page in a saint category) would detach 22 of the 409 lives we have. 17 are topics ("Mount Athos", "Pentecost"). Five are right and would be lost: Gabriel, Michael, Raphael, Ezekiel and Theophilus of Antioch. Task 3 keeps those.

### The Origen pilot

**Not finished.** On `worktree-compare-saints`, one of its three ideas is drafted: 25 links, 21 of them with a passage, all `suggested`, none reviewed. The last step, Maximus, waits for a book. So influence is Task 8, which waits.

## Decisions needed before building

Each has a default, which the tasks below follow.

| # | Question | Default | Why |
|---|---|---|---|
| 1 | Do "who taught whom" ties wait for the pilot too? The design counts `taught` as influence | No, build them now | They are ordinary history and the largest group. The pilot tests which *idea* passed |
| 2 | Who may come in only through a tie? | Teachers, pupils, influences, and who ordained whom; **not** family | Family would add 392 people, mostly rulers' children and wives |
| 3 | May the 261 likely pages attach by themselves? | No, a person decides each | The design says so. 121 of 123 provable ones were right, but most of the 261 can't be proven |
| 4 | Leave out the 21 ties about Jesus? | Yes | "Peter succeeded Jesus" isn't a tie between two people who built the church |

## Global Constraints

- **A name alone never joins two people.** The order is: a person's decision, the same Wikidata id, another shared id. Everything weaker, a name with a feast day included, goes to the queue.
- Ids and digests stay: `saint:`, `icon:`, `s`/`p`/`g`/`c-` ids, existing fact ids, `dataset.digest` of existing facts.
- **No saint changes without an explanation:** same name, sainthood, facts and app entry as before. New `role`, `gender` and `link` facts are additions. Each life that is attached or detached is listed in the pull request.
- Only a church's calendar makes a saint `confirmed`. OrthodoxWiki's saint categories don't.
- Evidence of unknown license is flagged, not hidden. Everything from patristic.io starts as `suggested`.
- A failed request never removes what an earlier run found.
- Importers write only to `source_record`, never to `saints` or `saint_claims`.
- Importers are off by default, and every request goes through `http_client.Http`.
- Both databases stay in step. Nothing here changes either schema. Postgres has no tests: say so in the pull request.
- New data set columns need a description in `dataset/fields.json`.
- Never write to the live database, the main checkout, `decisions.jsonl`, `dataset/saint_ids.jsonl` or `published/`. Work on copies.

## Review Focus

1. A source gives a wrong Wikidata id (Isaac of Nineveh, a city): nobody is joined or created, and it is reported (Task 2).
2. A newcomer has a Wikidata id, and a saint of that name has none (Monica): nobody is created until a person says whether they are one (Task 2).
3. A tie is given by two sources, or from both sides ("taught" and "taught by", siblings): one fact with two pieces of evidence (Task 2).
4. Joining two people leaves somebody tied to themselves: that tie is dropped and reported, and the build goes on (Task 2).
5. The owner holds patristic.io, or it says no: its ties go, and so does anybody who is here only because of them (Task 1).

## Files

| File | Change |
|---|---|
| `dataset/schema.sql`, `lists.json`, `fields.json`, `dataset.py` | `role` and `gender`; `external_id` schemes |
| `people.py` (new) | `source_record` rows → people, roles and ties; pure |
| `dataset_build.py`, `dataset_release.py` | use it; release people who have a reason to be here |
| `page_match.py` (new) | sorts OrthodoxWiki saint pages; pure |
| `people_sources.py` (new) | the three importers, subcommand `people` |
| `saint_intake.py`, `curation.py` | attach lives by page number; two kinds of decision |
| `audit.py`, `audit.html` | queues, people, samples of 50, women and men |
| `config.py`, `scraper.conf`, `lilott8.conf`, `main.py`, `runners.py` | `people` settings and runner; three wiki categories |

## Commands

```bash
PY=/Users/jason/code/ortho_scraper/.venv/bin/python
```

**ALL**, every check in parallel. Expected: only `ok` lines.

```bash
$PY -m py_compile *.py && ls test_*.py orthocal.py | xargs -P 6 -I{} sh -c "$PY {} >/dev/null 2>&1 && echo ok {} || echo FAIL {}"
```

**REFERENCE**, before Task 1: copy `build/reference/reference.py` from the worktree `people-graph-core`, put fresh copies of the live database, `decisions.jsonl` and `dataset/saint_ids.jsonl` beside it, and write `before.json` with the code of `origin/main`. After each task write `after.json` and compare. Expected: `SAME`, leaving out `p` people and the kinds `role`, `gender` and `link`. Never replace `before.json`.

---

### Task 1: People who aren't saints, and why they are here

**Files:** Modify `dataset/schema.sql`, `dataset/lists.json`, `dataset/fields.json`, `dataset.py`, `dataset_build.py`, `dataset_release.py`. Test `test_dataset.py`, `test_dataset_build.py`, `test_dataset_release.py`.

**Interfaces — produces:**
- fact `role`: `person`, `role`, optional `office` (text, "Bishop of York"), `since`, `until` (EDTF); id `role:<person>:<role>[:<office>]`. List `role`: `writer hymnographer teacher founder apostle bishop abbot abbess priest deacon deaconess monastic ruler`
- fact `gender`: `person`, `value` (`female`, `male`); id `gender:<person>:<value>`
- `dataset_build.reasons(people, facts) -> Dict[str, Set[str]]`, from live facts only:
  - `venerated`: confirmed
  - `wrote`: role `writer` or `hymnographer`
  - `shaped`: an **accepted** role `teacher`, `founder`, `bishop`, `abbot`, `abbess`, `deaconess` or `ruler`, so a person has seen the source
  - `linked`: a live link to somebody with one of the three above, never to somebody who is only `linked`

- [x] **Step 1: Failing tests.**

```python
# Basil confirmed; Libanius taught him; Libanius' pupil Z has no other tie; Macrina the Elder is an accepted teacher
assert reasons(people, facts) == {basil: {"venerated"}, libanius: {"linked"}, macrina: {"shaped"}}
```

  `test_dataset_release.py`: Libanius is in `records/person.jsonl` but not in `saints.jsonl`. With the tie's source held, he is gone and Basil stays. A `suggested` tie releases nobody. A candidate without a reason isn't released, as today. `released.txt` still lists saints only.
- [x] **Step 2: Run them.** Expected: FAIL, `unknown kind of record: 'role'`.
- [x] **Step 3: Implement.** `_public` works the reasons out again from the facts that are left after holding sources. `dataset.check` also fails for a released person without a reason.
- [x] **Step 4: ALL and REFERENCE, then commit** "People who aren't saints, and why they are here".

### Task 2: From source records to people

**Files:** Create `people.py`, `test_people.py`. Modify `dataset_build.py`, `dataset_release.py`, `audit.py` (pass the records on), `curation.py`.

**Interfaces — produces:**
- A person is named by a *reference*: `wikidata:Q44258`, `orthodoxwiki:1234` (page number) or `patristic.io:basil-of-caesarea`.
- `source_record` values:

```python
("person", {"ref": "patristic.io:basil-of-caesarea", "same": ["wikidata:Q44258"], "name": "Basil", "names": [],
            "gender": "male", "roles": [{"role": "bishop", "office": "Bishop of Caesarea"}], "saint": False})
("link", {"from": "patristic.io:libanius", "kind": "taught", "to": "patristic.io:basil-of-caesarea",
          "cites": ["Socrates, Hist. Eccl. 4.26"], "grade": "tradition"})
```

- `people.gather(records, known_people, decisions) -> Gathered(families, facts, report)`. `report` has `bad_id`, `undecided` (references no id settles), `self_tie`, `waiting` (kinds not built yet).
- `build(..., icons=(), source_records=())`
- decision `person:<reference>`: `{"is": "s000123"}`, `{"new": true}` or `{"nobody": true}`, exactly one of them
- `people.WAITING = {"influenced", "quoted_by", "commented_on_by"}`, plus `taught` if decision 1 says so

- [x] **Step 1: Failing tests**, one for each line of Review Focus 1 to 4, and:
  - Two of a source's people with the same id, or a `p` person later joined to a saint: one record, with the older id, and both sets of ties.
  - Same name, no shared id: two people, and the newcomer is in `undecided`, not in the data set.
  - A newcomer with a Wikidata id and a lead to a saint without one is `undecided` too, with the lead.
  - A Wikidata id we don't have, and no lead: a new `p` id. The same input in another order gives the same ids.
  - A record with `"saint": True` gets an `s` id, and is a `candidate` with no reason to be released.
  - A decision beats an id.
  - `grade` and `cites` end up in the evidence: one piece per citation, the locator being the page and the citation.
  - patristic.io gives `suggested`, the others `imported`. A tie both Wikidata and patristic.io give is `imported`.
- [x] **Step 2: Run them.** Expected: FAIL, `No module named 'people'`.
- [x] **Step 3: Implement.** Join references by union-find over `same`, then over our people's `external_id`. Leads come from `dedupe._evidence`, as in Task 3. Two different Wikidata ids in one family is a `bad_id` and joins nothing. New people get ids from a second `saint_ids.assign` call, with their references as keys (a Wikidata id as plain `Q…`, as today), sorted, so that ids don't depend on row order. `UNDIRECTED` ties are stored with the lower id first.
- [x] **Step 4: Time it** with 20,000 source records on the reference copy. Expected: the build stays under 5 seconds, the design's limit.
- [x] **Step 5: ALL and REFERENCE, then commit** "Build people and ties from source records".

### Task 3: Sort the OrthodoxWiki saint pages

**Files:** Create `page_match.py`, `test_page_match.py`. Modify `saint_intake.py`, `curation.py`, `storage.py` (`fetch_saint_candidate_pages` also gives `pageid` and `categories`). Test `test_saint_claims.py`.

**Interfaces — produces:**
- `page_match.sort_page(page, saints, item) -> dict`: `{"page", "title", "class", "leads": [[name, why], …], "days", "opening"}`. `class` is `known`, `likely`, `possible`, `new` or `neither`; `why` is in words, such as "same name, feast 04-07"
- `source_record` rows of kind `page`, one for each page that isn't `known`, written by `enrich`
- decision `owiki:<title>` may say, instead of `qid`: `{"name": "<a name of the saint>"}` for saints without a Wikidata id, `{"new": true}`, or `{"nobody": true}`. The old form keeps working.

- [x] **Step 1: Failing tests** with real pages:

```python
CASES = {"Athanasius of Athos": "known",          # page number → Q361947
         "Gerasimos of Kephalonia": "likely",     # "Gerasimus of Cephalonia", 10-20
         "Anastasius I of Antioch": "likely",     # the lead is wrong: so it must never join by itself
         "Eugene of Cherson": "possible",         # named in a group's entry, 03-07
         "Mathurin of Larchant": "new",
         "Relics": "neither", "List of Bulgarian saints": "neither"}
```

  `test_saint_claims.py`: a `likely` page attaches no life until decided. A decision by `name` attaches it, also after that name is joined to another. A page whose page number names a different Wikidata item than the saint has never attaches. A failed lookup of page numbers keeps every attached life.
- [x] **Step 2: Run them.** Expected: FAIL, `No module named 'page_match'`.
- [x] **Step 3: Implement.** Read P7819 for all pages by searching Wikidata's ordinary API (`haswbstatement:P7819`) and reading the items found, some 20 requests per run. *(Corrected 2027-01-01: this said SPARQL, which `query.wikidata.org/robots.txt` closes to programs.)* Leads come from `dedupe._evidence`, comparing only saints that share a first name. The topic and group check comes first. In `_enrich_from_orthodoxwiki`, page number comes right after a person's decision, and replaces the search of Wikidata by title, which trusted the first hit for a name. A page in no saint category attaches only by decision or page number.
- [x] **Step 4: Run on a copy, with network.** Compare with the table above; the classes may differ by 10%. List every life attached or detached. Expected: 30 newly attached by page number. Detached: the 22 pages in no saint category, and the 16 that only the search by title had attached. Write `owiki:` lines for those that are right, the five named above among them, into `build/people/proposed.jsonl`, for the owner to add **before** the first real run. Gabriel, Michael, Raphael and Theophilus are approved in the app, so their lives must not disappear.
- [x] **Step 5: ALL and REFERENCE, then commit** "Sort OrthodoxWiki's saint pages".

### Task 4: patristic.io

**Files:** Create `people_sources.py`, `test_people_sources.py`. Modify `config.py`, `main.py`, `scraper.conf`, `lilott8.conf`, `runners.py`, `test_runners.py`.

**Interfaces — produces:** subcommand `people`; settings `people.enabled = false`, `people.sources = [patristic, wikidata, orthodoxwiki]`; `patristic_records(people: list, ties: list) -> Dict[str, List[Tuple[str, dict]]]`, by page address.

Its words become ours like this. The arrow runs from who gave to who received:

| patristic.io | Ours |
|---|---|
| A `taught_by` B | B `taught` A |
| A `taught` B | A `taught` B |
| A `cited` B | B `quoted_by` A |
| A `opposed` B | B `opposed_by` A |
| A `succeeded_in_see` B | B `succeeded_by` A |
| A `baptized_by` B | B `baptized` A |
| A `corresponded` B | A `wrote_to` B |
| `met`, `knew_of` | the same |
| bishop; theologian, apologist; monk; presbyter; deacon; emperor; apostle | `bishop`; `writer`; `monastic`; `priest`; `deacon`; `ruler`; `apostle` |

- [x] **Step 1: Failing tests** from six real entries saved in the test: every row of the table once. Isaac of Nineveh's id is refused. The 21 ties of Jesus are left out. `strength` becomes `grade`. An unknown kind of tie raises, so a change on their side is noticed. A file that fails to load changes nothing.
- [x] **Step 2: Run them.** Expected: FAIL, `No module named 'people_sources'`.
- [x] **Step 3: Implement.** Two requests: `https://patristic.io/api/people.json` and `/api/relationships.json`. A Wikidata id counts only if the item is a human (`P31` = `Q5`, or one of the saint types `saint_rule` knows) and shares a word of its name or aliases with the person. We store ids, names, roles, ties and citations; **not** their biographies, notes or pictures. Fewer than half of last time's people means a broken file: keep the old rows and warn.
- [x] **Step 4: Run on a copy.** Expected: 206 people, about 22 undecided, 296 ties. Put the numbers in the commit message.
- [x] **Step 5: ALL and REFERENCE, then commit** "People and ties from patristic.io".

### Task 5: Wikidata

**Files:** Modify `people_sources.py`. Test `test_people_sources.py`.

**Interfaces — produces:** `wikidata_records(entities: Dict[str, dict], ours: Set[str]) -> Dict[str, List[Tuple[str, dict]]]`

| Property | Becomes |
|---|---|
| P21 | `gender`, only male or female |
| P39 with its start and end | `role` with `office`; the role from the office's label: bishop, archbishop, metropolitan, patriarch, pope, catholicos → `bishop`; abbot, hegumen → `abbot`; abbess; king, queen, emperor, tsar, prince → `ruler`; others are left out and counted |
| P1066, P802 | `taught` |
| P737 | `influenced` |
| P1598 | `ordained` |
| P22, P25, P40 | `parent` |
| P26, P3373 | `spouse`, `sibling` |
| P1365, P1366 | `succeeded_by` |

- [x] **Step 1: Failing tests:** each row of the table; student and teacher naming each other give one tie; a deprecated statement and one whose value is unknown are ignored; an item we asked for and didn't get keeps its rows; a saint's son we don't have brings nobody in; his teacher does, if he is a human with an English label.
- [x] **Step 2: Run them.** Expected: FAIL, `cannot import name 'wikidata_records'`.
- [x] **Step 3: Implement**, reading items with `saint_life._entities` for everybody in the data set with a Wikidata id, then the outsiders' names once. Outsiders' own ties aren't followed. **Only `taught`, `influenced` and `ordained` bring somebody new in, and only when tied to a confirmed saint**; family and succession tie people who are here anyway.
- [x] **Step 4: Run on a copy.** Expected, near: 180 family ties, 19 ordinations, 87 teachers inside; 84 outsiders by ordination and 105 by teaching. Explain any number more than 10% off.
- [x] **Step 5: ALL and REFERENCE, then commit** "Gender, offices and ties from Wikidata".

### Task 6: OrthodoxWiki's writers and successions

**Files:** Modify `people_sources.py`, `scraper.conf`, `lilott8.conf`. Test `test_people_sources.py`.

**Interfaces — produces:** `orthodoxwiki_records(pages: List[dict], items: Dict[int, str]) -> Dict[str, List[Tuple[str, dict]]]`

- [x] **Step 1: Failing tests:** a page in Modern Writers or Church Fathers gives the role `writer`, one in Hymnographers `hymnographer`. "Church Fathers", "Ecumenical Councils" and "List of American writers" give nobody. A succession box gives `succeeded_by` from `before` to the page and from the page to `after`, with the see in the evidence. An unlinked name, "?" and "unknown" give nothing. Ignatius and Photius, who followed each other in turn, keep both ties. A page somebody marked `new` in Task 3 gives a person with `saint: True`.
- [x] **Step 2: Run them.** Expected: FAIL, `cannot import name 'orthodoxwiki_records'`.
- [x] **Step 3: Implement.** Crawl Modern Writers, Hymnographers and Church Fathers. **Not Texts:** those are works, for phase 4. The locator is the page's address with its revision, the credit its `attribution`. A page without a Wikidata id is a person under its page number. If a saint has its name, it is `undecided`.
- [x] **Step 4: Run the wider crawl on a copy**, then `enrich` and this. Expected: no saint's life changes because of it, about 175 writers and hymnographers, at most 97 successions.
- [x] **Step 5: ALL and REFERENCE, then commit** "Writers and successions from OrthodoxWiki".

### Task 7: Decide and check on the review site

**Files:** Modify `audit.py`, `audit.html`, `curate.py`, `runners.py`. Test `test_audit.py`, `test_runners.py`.

**Interfaces — produces:**
- queue `pages`: the page's opening, its days and its leads; buttons "This saint", "Another saint…", "New", "Not a saint". Likely ones first
- queue `people`: references no id settles, with the same choices
- queue `ties:<source>`: **the 50 ties to check**, those with the lowest sha1 of the fact id, so they are the same each time and nobody picks them. "Right" and "Wrong" save ordinary `fact:` decisions; the page shows `n of 50 checked, x right`. Ties between the same two people in another source are shown beside it
- a person's page lists roles, gender and ties in both directions, each with its citation
- the overview counts women, men and unknown, for saints and for others, and ties per source

- [x] **Step 1: Failing tests** in `test_audit.py`: each button saves the decision named in Tasks 2 and 3; a decided page leaves the queue and the next build shows it; the 50 stay the same after 20 are decided; a wrong one counts as wrong and is rejected; a source with fewer than 50 ties shows them all.
- [x] **Step 2: Implement.** Page text goes in through `h()`, as text.
- [x] **Step 3: Check in the browser, on copies:** decide one page of each class, one person, two ties, and undo each.
- [x] **Step 4: ALL and REFERENCE, then commit** "Decide pages, people and ties".

### Task 8: Influence. Waits for the Origen pilot

**Start only after the owner has judged the pilot.** Phase 3 can be merged without it; the rows are already collected.

- [ ] **If it passes:** empty `people.WAITING`. Test: the chain Origen → Basil from patristic.io is there, `suggested`. Expected: 52 quotations from patristic.io, and from Wikidata 9 influences inside and up to 31 outsiders. Then 50 random ones are checked. The pilot's own links and the fields `about` and `reception` need topics and works, so they come with phase 4.
- [ ] **If it fails:** the importers stop writing those kinds, and `WAITING` and its report go. People, roles and family stay, as the design says.
- [ ] ALL and REFERENCE, then commit.

### Task 9: Documents and the numbers

- [x] README (the `people` subcommand, settings, decisions table, data set files) and `CLAUDE.md`.
- [x] On a fresh copy, run everything in order. For the pull request: the tables above as they came out, women and men, every saint whose life changed and why, and what wasn't tested (Postgres).
- [x] `git diff --stat origin/main -- decisions.jsonl dataset/saint_ids.jsonl dataset/released.txt` prints nothing. ALL and REFERENCE, then commit "Document people and links".

## How it came out

Measured on a copy on 2027-01-01, without any of the owner's decisions:

| | Expected | Came out |
|---|---|---|
| patristic.io | 206 people, 296 ties, 22 undecided | 205 (without Jesus), 296, 28 undecided; 208 ties usable until those are decided |
| Wikidata | 180 family ties, 103 ordinations, 192 teachers | 181, 99, 177; 17 people undecided |
| OrthodoxWiki | 175 writers, at most 97 successions | 170, 98; 78 of the successions wait for the page queue |
| Lives from OrthodoxWiki | 409 before | 434, and 452 with the proposed lines |
| People | 3,139 | 3,433; nobody who was there changed |
| Confirmed saints | 404 men, 57 women, 1,864 unknown | of 2,325 |

Wikidata's outsiders needed a search for statements on *their* pages ("consecrated by Tikhon").
Postgres is not tested.

## What is left for the owner afterwards

Phase 3 is done only when these are:

1. Add the proposed `owiki:` lines from Task 3, **before** running anything.
2. Run `wiki`, `enrich`, `people` and `dedupe` on the real database.
3. **Check 50 ties per source**, 150 in all: 48 of 50 must be right. This is the phase's own test, and only a person can do it. A source that fails is switched off until fixed.
4. Work through the page queue: 261 likely ones, then 128 possible, then about 210 more. The data set is right before this is finished; it only lacks those lives and saints.
5. Settle about 40 people whom no id settles, or whose name we may already have: 15 and 7 from patristic.io, up to 17 from Wikidata.
6. Say what we may do with patristic.io's facts. Nobody has asked it yet.
7. Judge the Origen pilot, for Task 8.

## Not in this phase

- Ties read out of prose: too few and too noisy, as measured.
- Gender for the 1,855 confirmed saints no source covers. Guessing it from a name is a guess; the report says "unknown".
- A place for each role: the office's name says it ("Bishop of York"), and Wikidata rarely has it apart.
- Texts, works, topics, `about` and `reception`: phase 4.
- Tracing outsiders further, and councils or sees as records of their own.
