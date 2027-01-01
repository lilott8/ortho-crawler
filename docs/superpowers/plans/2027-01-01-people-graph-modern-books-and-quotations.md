# People graph, phase 5: modern books and quotations. Implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

Status: **Tasks 1 to 5 built 2027-01-01;** "What came out" below says how they differ from this plan. Task 6 waits for the owner's verdict on the Origen pilot. The owner said to go on through the phases, so the defaults below apply unless they say otherwise.

## What came out (2027-01-01, on copies)

| | Expected | Measured |
|---|---|---|
| 1. New works of modern writers | 233 | 231; Ware 7, Florovsky 6. In 50 picked at random and read, every title is by its author; a few are anthologies or letters |
| 3. Open Library, 37 writers | 199 works joined | 331, as the 231 new ones and the library's own count too. 72 works would gain a suggested topic if all topics were approved. No new work, 283 leads. A million lines take 1.3 s |
| 4. CCEL | not known | 134 works paired by reading; 26 have the same title and count, 108 wait for a yes or no |
| 5. A save on the site | 5.2 s, at most 0.3 more | 5.6 to 5.7 s, with Open Library's 2,420 rows of 37 writers |

**Built otherwise than planned:**

- Task 1: `gather` keeps its signature. The library's rows carry `lived: [born, died]`, which the importer takes from the Wikidata item it reads anyway. Rows from before this have none, so the 231 books come with the next run of `books loc`.
- Task 2: an `edition` comes from our own list, not from a `holding` with `read_at`.
- Task 3: no leads by an author's name, and no `"openlibrary"` in a `person:` decision. Nearly everybody has an id by Wikidata, by Open Library's own word or by VIAF. If wrong: a writer without one gets nothing from there until somebody gives them an id in Wikidata. Without the two files it is passed over with a line in the log.
- Task 4: no crawler. These volumes are from the 1890s and don't change, their tables of contents each look different, and only 16 of 98 titles match by themselves. So `dataset/readings.jsonl` names 134 works with CCEL's title and address: paired once by reading, checked by the site's questions. If wrong: a new volume has to be added by hand. Nothing floods the queue of books. The volumes' XML has the later works as `<div1 id="vii" title="…">`, at `https://ccel.org/ccel/schaff/npnf204/npnf204.vii.html`.
- Task 5: no `works:ccel.org` sample, as each pair is asked; no count of modern books in the overview.

- After the review: a record by two of our writers is one book; a title left out here (no book, a song, a part) isn't brought back by a library; what a person added comes first, so a second library joins it; an id handed out doesn't let an Open Library book in later; Open Library's word that an author is somebody else stops the match; years known only to a century aren't used.

**Goal:** Modern Orthodox writers get the books they wrote, old books get a place where they can be read for free, and each of these says where it comes from.

**Architecture:** Nothing new in kind. Three libraries (Library of Congress, Open Library, CCEL) give the same record, `holding`, in `source_record`; phase 4's `works.gather` puts each with a work or makes one. Open Library is read from two files the owner downloads; CCEL from 38 small pages. One new fact, `edition`, says where a work can be read.

**Tech Stack:** Python 3 (asyncio, `gzip`), SQLite and Postgres through `storage.py`, plain HTML and JavaScript. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-31-people-graph-design.md` (it wins) and `2026-12-31-book-graph-design.md` (crawlers 5 and 6, quotations)

**If the Origen pilot fails,** Task 6 is dropped and nothing else changes.

## What the data says (2027-01-01, phase 4's test copy and live requests)

"Judged" marks what I decided by reading titles; nobody has checked it. "Modern" means died in 1800 or later, or still alive.

### May we use them?

| | Open Library | CCEL |
|---|---|---|
| robots.txt | Closes `/search` and `/api` | Open to programs, one request per 10 seconds |
| Its own rules | "Please do not use our APIs to bulk download metadata"; use the monthly files | Books "may be used for personal, educational, or non-profit purposes"; ask before republishing |
| Rights | The Internet Archive "does not assert any new copyright"; "there may be existing rights issues on some contributions" | Most editions are public domain in the United States; introductions and covers may not be. The volume files say "Public Domain" |
| So | Files only: authors 0.5 GB, works 2.9 GB | Titles and addresses, no text |

### Open Library

I didn't download the files: the design leaves that to the owner. For the numbers I asked its author pages for 37 writers (all 25 modern ones with an id, and 12 of the others at random), one request a second, which its rules allow.

- **150 of our 227 writers** have an Open Library id in Wikidata; 25 of the 44 modern ones with a Wikidata item. Missing are Zizioulas, Hierotheos, Afanasiev, Matta El-Meskeen and Yannoulatos, among others.
- **64 more people called writers** have no Wikidata item here at all, among them Andrew Louth, Frederica Mathewes-Green, Christos Yannaras and John Breck. Only a name could find them, so only a person may decide.
- **Wikidata's id can be wrong.** For John of Saint-Denis it leads to an author of *Fundamentals of astrometry*. That is 1 of 37; 4 further ids led nowhere, each beside a second one that worked.
- **Its "works" are mostly printings and translations.** 260 for Athanasius; 300 and more each for Lewis, Merton, Solzhenitsyn and Boethius. The files don't give a work's language.

| The 37 writers | 25 modern | 12 older |
|---|---|---|
| Records | 2,084 | 945 |
| Different titles | 1,619 | 800 |
| Works we have | 306 | 77 |
| Of these, found there by title | 187 (61%) | 12 (16%) |
| Would get a topic they lack | 23 | 5 |

- **Three of the books our 25 questions expect gain a topic:** the *Philokalia*, the *Praktikos* and *On the Incarnation*. Questions 1, 2, 6 and 10 fail today for want of exactly that.
- **About one topic in five is doubtful** (judged, 28 works): "Evil" for *The Horse and His Boy*, "Introductions" for the *Philokalia*.
- **Books only Open Library has** are right in about 38 of 50 (judged). The rest are study guides, anthologies, namesakes and misspelled doubles ("The Pain of Problem"). That is far below 95%.

### The modern books we already hold and leave out

Phase 4 stored 4,734 records from the Library of Congress, but uses them for new books only if Wikidata has *none* of that writer. So Kallistos Ware and Georges Florovsky stand there with one book each, Bulgakov and Hart with five.

Letting in the library's English titles for modern writers, with the rule of Task 1, adds **233 books**, by reading 50 of them about 47 right (judged): all by the writer, three of them repackagings. By writer: Merton 71, Lewis 37, Solzhenitsyn 24, Dvornik 17, Bulgakov 16, Orlov 14, Velimirović 12, Hart 10, Clément 9, Ware 7, Florovsky 6. Open Library knows 133 of the 233 too.

**So the best source of modern books is one we have already read.** Open Library adds topics, a second witness and a list of leads.

### CCEL

**Measured only in part:** the work stopped early at a usage limit, with 27 of the 38 volume pages read.

- **Volumes 1 to 9 of the Ante-Nicene Fathers** list their works, each with its author and address: 138 works under 45 names.
- **None of the 17 pages read of the Nicene and Post-Nicene Fathers gave such a link.** I didn't look at why. Their titles do stand in the volume's XML (`<div1 title="The Incarnation of the Word.">`), without the author. Athanasius, Basil, the Gregorys and Chrysostom are in these volumes, so **Task 4 starts by settling this**.
- **Few titles match:** of 98 works by authors I could name, 16 find a work of ours by title, 22 with Wikidata's English aliases. CCEL says "On the Resurrection of the Flesh" where ours has Latin. The rest needs a person.
- CCEL files some works under the wrong name: "Epistle of Barnabas" under Ignatius.

### Quotations

Measured in three volumes: Athanasius, Leo and Gregory the Great, and Tertullian with Origen. The XML has no mark for a quotation; only Bible references have their own (`scripRef`).

| | |
|---|---|
| Notes | 11,548 |
| Only a Bible reference | 4,588 |
| Name a Father and a place (by pattern) | 642 |
| Of these, right after a closing quotation mark, and nothing but the reference | 4 |
| Of the 4, a Father quoting a Father | **0**: three are an introduction quoting Eusebius, one is Euripides |

**The design's rule finds nothing here.** It counts a note as the author's if it only names the source of a quotation in the text. Such notes exist, but mostly for Homer and Virgil. Nearly all the others are the editor's ("Cf. *Orat.* i. 43"), which never count as influence. So even if the pilot passes, notes won't give a network of quotations. What may is the text naming its source, as Athanasius names Ignatius in *De Synodis* 47. Theodoret's *Dialogues*, which I believe collect named extracts from the Fathers, are the place to try first; not measured.

### The Origen pilot

25 links on one of three ideas: 21 with a passage, 4 waiting for a book by Maximus. All are `suggested`, none reviewed. Its own finding agrees with the one above: many Fathers argue against a view without naming anybody, so a passage alone rarely proves a source.

## Decisions, with the defaults that apply

| # | Question | Default | Why | If wrong |
|---|---|---|---|---|
| 1 | May the library add books of a modern writer whom Wikidata knows? | Yes: English titles that aren't a longer or shorter form of one we have | 233 books, about 47 of 50 right. Phase 4 feared second copies; the rule avoids them | Some repackagings; `nobook` takes one out |
| 2 | And of older writers? | No | Their titles there are translations: 16% match | They stay counted as left out |
| 3 | Books only Open Library has? | Leads on the writer's page; one click adds one | 38 of 50 right | More clicks |
| 4 | Topics from Open Library's subjects? | `suggested`, unless the Library of Congress says the same | The design says `imported`, but one in five is doubtful | More to accept: about 30 books per 37 writers |
| 5 | Who downloads Open Library's files? | The owner, 3.4 GB | The design says so | The importer does nothing until they are there |
| 6 | Editions? | Only where a work can be read: CCEL | That is what somebody looking for a book needs. 640 of Wikidata's 964 editions don't say of what | A later source adds the same fact |
| 7 | Own ids (`e000001`) for editions? | No; the address is in the fact's id | Nothing else points to an edition | Ids can be handed out later |
| 8 | `may_release` for both? | `unknown`, with what each site says | Neither grants it in plain words. Flagged, not hidden | A release asks the owner once per source |
| 9 | Titles from CCEL that match none of ours? | They wait in the queue of books | Most are works we have under a Latin title. Guessing would make second copies | Less to read until decided |
| 10 | Quotations? | Wait for the pilot; then only what Task 6 says | See above | – |

## Global Constraints

- Two works are one only by a person's decision, a shared id, or for a library record the same author and title, if exactly one work of that author has it.
- Ids, fact ids and `dataset.digest` of existing facts stay. Works from phase 4 keep their keys.
- No saint and no person changes. Nobody comes in because of a book.
- No text of a book, no description, no cover, no first sentence is stored. Open Library's `description`, `first_sentence` and `excerpts` are never read.
- Evidence of unknown license is flagged, not hidden.
- A failed request, a missing file or a broken line never removes what an earlier run found.
- Importers write only to `source_record` and are off by default. CCEL's 10 seconds are fixed, not a setting.
- No change to either database schema. Postgres has no tests: say so in the pull request.
- New columns need a description in `dataset/fields.json`. Say Julian and Gregorian.
- Never write to the real database, the main checkout, `decisions.jsonl`, the id files, `dataset/released.txt` or `published/`.

## Review Focus

1. An Open Library file is cut off, or is the wrong one of the two: nothing stored before is lost, and the log says which file (Task 3).
2. Wikidata's Open Library id belongs to a namesake: birth or death years that differ by more than 10 stop it (Task 3).
3. A title that is a part of another by chance ("Acts", "Letters") is no longer form of it: only whole words from the start count, and only titles of two words or more (Task 1).
4. A work known only from a source that is held goes, and its `edition` goes with it; a work with another source loses only the edition (Task 2).
5. Two libraries have the same new book of one writer: one work, one id, in whatever order they were read (Task 1).

## Files

| File | Change |
|---|---|
| `works.py` | one shelf for three libraries; modern writers; editions; leads |
| `open_library.py` (new) | its two files → records; pure but for reading |
| `work_sources.py` | `openlibrary` and `ccel` |
| `dataset/schema.sql`, `fields.json`, `lists.json`, `dataset.py`, `dataset_build.py`, `dataset_release.py`, `topics.py` | `edition`; suggested topics |
| `curation.py`, `audit.py`, `audit.html` | decisions, queue, pages |
| `config.py`, `scraper.conf`, `main.py`, `runners.py`, `dataset/sources.json` | settings, terms |

## Taken from phase 4

If one of these changes before it is merged, change the task named: `works.gather` and its shelf keys `id.loc.gov:<author's id> <plain title>` (1); `plain_title` (1); the record `holding` (1, 3, 4); `_evidence` (1); `work_sources._SOURCES`, `_store` and `_wikidata_people` (3, 4); `topics.of_heading` and its caller in `build` (3); decision `work:<reference>` (1, 5); `Built.undecided` and the queue `works` (5); decision `person:<reference>` with `wikidata` (3).

## Commands

`PY`, **ALL** and **REFERENCE** as in the phase 4 plan. Before Task 1, write `before.json` with the code of `origin/main` after phase 4. Expected after every task: ALL prints only `ok`; REFERENCE prints `SAME`, apart from what the task says it adds.

---

### Task 1: Modern books the library already gave us

**Files:** Modify `works.py`, `dataset_build.py`. Test `test_works.py`.

**Interfaces — produces:**

- `holding` may come from any library. New optional fields: `read_at` (address), `years` (none for the library). Its reference's scheme names the library.
- `works.in_english(title: str) -> bool`: has one of `the of and to for with from by an is are how what why who our his her its as at toward towards after before between through into we you your my`, none of `de la le les des du et der die das und von el los las y na v da di il e en un une dans sur ou al`, and no letter beyond U+024F. What follows ` / `, ` = `, ` [` or ` (` doesn't count
- `works.longer(a: str, b: str) -> bool`: of two plain titles, one starts with all the words of the other, which has at least two
- `works.gather(records, place_of, known, decisions, modern: Collection[str])`: ids of people who died in 1800 or later, or were born in 1750 or later and have no death. `build` works it out from the life events
- `Works.leads: Dict[str, List[dict]]`: person → `{ref, title, url}` of books that only a person may let in. Report gets `leads`

- [ ] **Step 1: Failing tests:**
  - Ware has one work in Wikidata. The library's *The inner kingdom* becomes a second one, `imported`; its *Pravoslavna crkva* doesn't, and is counted. *How are we saved? : the understanding of salvation* beside a known *How are we saved?* joins it, by phase 4's rule for subtitles.
  - *Prince Caspian the return to Narnia* beside *Prince Caspian* is no new work. Review Focus 3: *Acts of love* beside *Acts* is one.
  - Basil's library titles stay left out. So do those of a writer without any date.
  - Review Focus 5, with the rows in both orders. The id's keys are those of phase 4 if the library has the book.
  - `{"nobook": true}` takes one out; `{"new": true}` lets a left-out one in.
  - Every work of phase 4 keeps its keys: run `gather` on the old test rows with `modern` empty and compare with what they gave.
- [ ] **Step 2: Run them.** Expected: FAIL, `no attribute 'in_english'`.
- [ ] **Step 3: Implement.** Libraries are taken in the order `loc.gov`, `openlibrary.org`, `ccel.org`; each joins by author and title to what stands after the one before. Only `loc.gov` makes new works by itself. `_evidence` takes the record's page from its scheme.
- [ ] **Step 4: Measure on the copy.** Expected: 233 new works, within 10%; Ware 8, Florovsky 7. Read 50 picked at random: 48 must be right, or the rule gets stricter before the commit.
- [ ] **Step 5: ALL and REFERENCE** (only works, their facts and `included_for: wrote` are added), **then commit** "Modern books from the Library of Congress".

### Task 2: Where a work can be read

**Files:** Modify `dataset/schema.sql`, `fields.json`, `lists.json`, `dataset.py`, `dataset_build.py`, `dataset_release.py`, `works.py`. Test `test_dataset.jsonl`, `test_dataset.py`, `test_dataset_release.py`, `test_works.py`.

**Interfaces — produces:** fact `edition`: `work`, `title`, `read_at`, `language?`, `rights` (`public_domain`, `copyright`, `unknown`). Id: `edition:w000001:https://ccel.org/ccel/athanasius/incarnation/npnf204`.

- [ ] **Step 1: Failing tests:** the id above; an `edition` without `read_at`, or whose address isn't `https://`, is refused; two volumes with the same work are two editions; Review Focus 4; joining two works moves the edition and keeps decisions about it; every digest in the test file from before is unchanged.
- [ ] **Step 2: Run them.** Expected: FAIL, `unknown kind of record: 'edition'`.
- [ ] **Step 3: Implement.** A `holding` with `read_at` gives an `edition` on the work it joins.
- [ ] **Step 4: ALL and REFERENCE, then commit** "Where a work can be read".

### Task 3: Open Library, from its monthly files

**Files:** Create `open_library.py`, `test_open_library.py`. Modify `work_sources.py`, `topics.py` or its caller in `dataset_build.py`, `config.py`, `main.py`, `scraper.conf`, `runners.py`, `dataset/sources.json`, `curation.py`. Test `test_work_sources.py`, `test_topics.py`, `test_curation.py`, `test_runners.py`.

**Interfaces — produces:**

- setting `books.openlibrary_folder = "build/openlibrary"`; the files keep their names, `ol_dump_authors_<date>.txt.gz` and `ol_dump_works_<date>.txt.gz`; the newest of each counts. `scraper.conf` gives the two addresses. `openlibrary` joins `books.sources`
- `open_library.lines(path: str, kind: str) -> Iterator[Tuple[str, dict]]`: key and record of each line of type `/type/<kind>`; `ValueError` if the file ends early or its first line is of another type
- `open_library.authors(lines, people: Dict[str, dict]) -> Tuple[Dict[str, str], List[dict]]`: (author id → our reference, leads). `people`: reference → `{ids, viaf, names, born, died}`, `ids` being Open Library's
- `open_library.books(lines, authors: Dict[str, str]) -> ByPage`: page `https://openlibrary.org/authors/OL…A` → `("holding", {"ref": "openlibrary.org:OL…W", "by", "author", "title", "headings", "others"})`; `others` is the number of further authors
- decision `person:<reference>` with `"new": true` may say `"openlibrary": "OL…A"`, as it may say `"wikidata"`

- [ ] **Step 1: Failing tests,** with lines made from real answers for Schmemann, Ware and Athanasius, `description` cut out:
  - An author is ours, surest first: a decision; our id or theirs by way of `remote_ids.wikidata`; the same VIAF number. Two of ours for one author, or years as in Review Focus 2: nobody, and the log says so.
  - A name alone gives a lead, never a book.
  - Review Focus 1: a file cut in the middle, the two files swapped, no file. What was stored stays; the run ends with a warning and not an error.
  - A work with two of our writers counts for both. One whose title is empty is left out.
  - `Early works to 1800` and the other words of `_MORE` alone give no topic. A topic only Open Library's subject gives is `suggested`; with the same one from the library it is one `imported` fact with two pieces of evidence.
  - A second run changes nothing.
- [ ] **Step 2: Run them.** Expected: FAIL, `No module named 'open_library'`.
- [ ] **Step 3: Implement.** Reading runs in `asyncio.to_thread`. A line is parsed only if it contains one of the wanted ids or names as text, since both files together have tens of millions. Progress goes by bytes read, in the log's usual shape `[n/total pct%`. VIAF and Open Library ids come from `wbgetentities`, P214 and P648, asked with phase 4's batches.
- [ ] **Step 4: Measure.** Without the files: turn the answers of the 37 writers into two small files and run `books openlibrary` on the copy. Expected: 199 works joined, within 10%; 28 get a suggested topic; no new work. Also time a file of 5 million made-up lines, and give the time for 50 million.
- [ ] **Step 5: ALL and REFERENCE, then commit** "Books and subjects from Open Library's files".

### Task 4: CCEL's list of old books

**Files:** Modify `work_sources.py`, `dataset/sources.json`, `config.py`, `scraper.conf`, `runners.py`. Test `test_work_sources.py`.

**Interfaces — produces:**

- `ccel` in `books.sources`
- `work_sources.ccel_books(volume: str, page: str) -> List[Tuple[str, dict]]`: from a volume's page, each link `https://ccel.org/ccel/<author>/<work>/<volume>` whose author isn't `schaff` → `("holding", {"ref": "ccel.org:<author>/<work>", "by", "author", "title", "headings": [], "read_at", "language": "en", "rights": "public_domain"})`
- `work_sources.CCEL_AUTHORS: Dict[str, str]`: CCEL's short name → Wikidata id, written by hand and read twice, for those of our writers it has. A name that isn't in it is counted and left out

- [ ] **Step 0: Look at one page and one XML table of contents of the later volumes** (38 volumes in all; 17 pages read gave no link to a work). Decide where title, author and address come from, and count them. If only the XML has them, it is read for its `div` titles and not kept.
- [ ] **Step 1: Failing tests,** on a page cut from volume 1:
  - *Against Heresies* gives five holdings by Irenaeus, one a book, each with its address.
  - "Epistle of Barnabas", which CCEL lists under Ignatius, joins no work of Ignatius.
  - "On the Incarnation" joins if one work has that name, and waits if two have. Names of a work in Wikidata's English aliases count: `wikidata_works` stores them as names with the language `en`.
  - What joins none is in `undecided`, with the works of the same author to choose from.
  - A volume that can't be read keeps what we had. A second run changes nothing.
- [ ] **Step 2: Run them.** Expected: FAIL, `no attribute 'ccel_books'`.
- [ ] **Step 3: Implement.** 39 requests, 10 seconds apart: the list at `/fathers`, then each `/ccel/schaff/<volume>.html`. One locator a volume, the longest unread first, so that it can stop and go on. Unless step 0 says otherwise, the XML isn't fetched: it holds the text.
- [ ] **Step 4: Run on a copy.** Expected: about 22 of the 98 works of volumes 1 to 9 whose author we know join by title. No number for the other volumes yet: write one down after step 0, before running.
- [ ] **Step 5: ALL and REFERENCE** (aliases add `work_name` facts), **then commit** "Where to read the Fathers, from CCEL".

### Task 5: Decide on the review site, and documents

**Files:** Modify `audit.py`, `audit.html`, `curation.py`, `README.md`, `CLAUDE.md`. Test `test_audit.py`.

**Interfaces — produces:**
- a work's page: "Read it" with the address, the rights and the source
- a writer's page: "Books only Open Library has" with "Add" (`{"new": true}`) and "Not a book of theirs" (`{"nobook": true}`)
- queue `works`: a CCEL title with "Same as…", listing that author's works first; "A book of its own"; "Not a book"
- queue `writers`: for a writer without a Wikidata item, the authors of that name at Open Library, with years and three titles; "This one" saves `"openlibrary"`
- samples `works:openlibrary.org` and `works:ccel.org` of 50, as in phase 4
- the overview: works that can be read for free, books by modern writers

- [ ] **Step 1: Failing tests:** each button saves the decision named in Tasks 1, 3 and 4, and the next build shows it. An address that isn't `https://` is never a link. Titles with `<` go in as text.
- [ ] **Step 2: Implement.** All text through `h()`.
- [ ] **Step 3: Check in the browser, on copies:** add a book of Florovsky, tie a CCEL title to a Latin one, choose an author for Louth, undo each. Time a save before and after: phase 4 measured 5.2 seconds, and this phase may add at most 0.3.
- [ ] **Step 4:** README and `CLAUDE.md`. On a fresh copy, run everything in order, and write what came out into this plan.
- [ ] **Step 5:** `git diff --stat origin/main -- decisions.jsonl dataset/saint_ids.jsonl dataset/work_ids.jsonl dataset/released.txt` prints nothing. ALL and REFERENCE, then commit "Decide modern books; documents".

### Task 6: Quotations. Waits for the Origen pilot

**Start only after the owner has judged the pilot,** and after Task 8 of phase 4, which lets works be the ends of a link.

- [ ] **If it fails:** do nothing. That is what the design says.
- [ ] **If it passes:**
  - Read the volumes' XML, 38 requests. Keep nothing of it but the place: the id of the paragraph, and the first and last three words of the quotation, so that the review sheet can find it again. That is what the pilot stores.
  - **Leave out** Bible references (`scripRef`), and everything inside an introduction.
  - **From the text itself**, `voice: author`: a heading or sentence that names one of our writers and a work of theirs, as in Theodoret's *Dialogues*.
  - **From notes**, `voice: editor`: kept, never counted as influence. A note counts as the author's only if a person says so.
  - All are `suggested`. 100 picked at random are read by a person; from 95 right on, a source's links may be `imported`.
  - Failing tests first: Athanasius quoting Ignatius in *De Synodis* 47 (`author`); "Cf. *Orat.* i. 43" (`editor`); "Euripides, *Hippolytus*, 612" (no Hippolytus); a sentence of an introduction (nothing).

## What is left for the owner

1. Judge the Origen pilot. Task 6 and phase 4's Task 8 wait for it.
2. If you want Open Library: download its two files, 3.4 GB, and run `books openlibrary`.
3. Run `books` on the real database.
4. Say for Open Library and CCEL whether their facts may be shown. A release asks.
5. Answer "Is this where to read it?" on the site, accept the suggested topics, and check 50 works per source; 48 must be right.
6. Give the 64 writers without an item a Wikidata id, if they should have books.

## Not in this phase

- Other places to read: archive.org, Google Books and blogs, which Wikidata names for 52 of our 897 works. Whether those copies are lawful would have to be checked one by one.
- Translators, years and publishers, which would need Open Library's third file (9.2 GB).
- Joining translations of one modern book. Without languages, only a person can.
- Texts, covers, descriptions and ratings.
