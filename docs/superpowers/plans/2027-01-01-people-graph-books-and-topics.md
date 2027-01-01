# People graph, phase 4: books and topics. Implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

Status: **being built**, on the merged phase 3 (a04e4a9). Rulings made before the start:

- The owner said to go on through the phases, so the **defaults of all seven decisions** below apply.
- Task 5, step 5 doesn't stop the work. The 25 questions were committed as `"approved": false` before any topic wording of Task 6 was written, and stay as they are. The site and the score say that nobody has approved them yet. The 10 held-out ones are for the owner to write.
- Nothing is approved on the owner's behalf: no topic, question, suggestion or sample in the committed files. Only throwaway copies approve, to measure.
- Task 8 waits for the owner's verdict on the Origen pilot.
- Where phase 3 as merged differs from what this plan assumed, the merged code wins.

**Goal:** The books of the people we have join the data set, each under topics in everyday words, so that a plain question finds something to read.

**Architecture:** One importer, `books`, writes what Wikidata, OrthodoxWiki and the Library of Congress say about works to `source_record`, naming people by phase 3's references. `works.py` (pure) turns those rows into works with permanent `w` ids, and into facts. Topics are our own, in a committed file, and count once the owner approves them. A committed file of 25 questions measures whether it works.

**Tech Stack:** Python 3 (asyncio), SQLite and Postgres through `storage.py`, plain HTML and JavaScript. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-31-people-graph-design.md` (it wins) and `2026-12-31-book-graph-design.md` (topics, the 25 questions)

**If the Origen pilot fails,** this phase is the reading list by topic that the design names: Tasks 1 to 7 and 9 as they stand. Only Task 8 depends on the pilot.

## What the data says (2027-01-01, a copy of the live database and live requests)

"Guess" marks what a program or I judged; nobody has checked it.

### Works in Wikidata

I asked for 1,388 people: our 1,289 with a Wikidata id, and 99 that phase 3 will add (patristic.io's, and OrthodoxWiki's writers).

| | |
|---|---|
| Items that name one of them as author | 2,378, by 245 authors |
| Editions and translations | 964; only 324 say of which work |
| Parts of the Bible / songs / charters, articles and the like (guess, by type) | 66 / 58 / 53 |
| **Works** (guess, by type) | **1,237, by 189 authors** |
| Of those, "Photius' Library, book 1" to "280" | 275: chapters of one work |
| **Works without these, by people who will be in the data set** | **782, by 130 authors** |

- **Two authors hold 28%** of the 1,237 works: Photius 278, Augustine 68. By items it is 29%; the design's "over a third" counted saints only. Without the chapters, Augustine, C. S. Lewis (61), Solzhenitsyn (48) and Ambrose (44) lead. Ten authors hold 48%, and 73 of the 130 have one or two works.
- **Of the 782:** 596 have an English title (76%), 594 a language (76%), 340 a date (43%), 376 a genre or form (48%), 141 a subject (18%), 138 a Library of Congress id (18%). Almost none has a classification number.
- **Women:** 2 of the 189 authors, Maria Skobtsova and Catherine the Great, who is only a candidate.
- **Modern writers are nearly missing.** 20 of the 31 with a Wikidata item that only OrthodoxWiki gives us have no work there, among them Schmemann, Meyendorff, Zizioulas and Hierotheos. 118 of the 180 pages in the three writer categories can't be tied to an item by page number. Vladimir Lossky is one.

### OrthodoxWiki's Texts

88 pages and 10 subcategories; 8 pages crawled. About 35 are writings one could read (guess, from the titles). The rest are Bibles and manuscripts, service books, church statements, and topics such as "Devil". 44 have a Wikidata item, which brings in *Didache* and *Shepherd of Hermas*. *The Way of a Pilgrim* has none.

Lists of works in pages we hold: 59 pages, 313 entries, many of them books *about* the person. Not worth reading by program.

### Library of Congress

- **Terms:** the About page of `id.loc.gov` says the service is offered as "a public domain data set". The design had `unknown`. robots.txt allows everything, 3 seconds apart. The page about its record distribution, which the design quotes, no longer mentions copyright where I looked.
- **Headings are good for theology, poor for Orthodox practice.** Of 40 I tried, 34 exist word for word, among them Deification, Hesychasm, Discernment of spirits and "Spiritual life--Orthodox Eastern Church". Nothing for Jesus Prayer, watchfulness, uncreated light or tears. (*Jesus prayer* does appear on book records.)
- **One request gives an author's books with their headings.** 185 of the 189 authors have a Library id. For 32 of them (18 well-known, 14 at random): 1,240 records, 1,086 with headings. The random 14 had 221 together.
- **Few records match a work by title:** 43 of 232 works, 39 with a heading. The library lists translations, under their own titles: 1,101 titles for those 32 authors.
- **Its grouping of translations isn't safe.** In 28 records read in full it gave 6 matches that titles missed. Two were wrong for us: *Kephalaia Gnostika* filed under *Gnostikos*, and the *Mystagogic Catecheses* under *Catecheses*.
- **Its classification says little here.** 17 of the 28 stand in BR65, "Fathers of the Church", sorted by author and not by subject.

### The 25 questions today

I drafted the questions and expected books (Task 5), so these are guesses, and kind ones: I know the books.

| | Questions of 25 |
|---|---|
| An expected book is among the works | 24 |
| A topic is found, using only OrthodoxWiki's article names | 9, five of them just by the word "God" |
| An expected book has a fitting subject in Wikidata / heading at the library / either | 5 / 11 / 12 |
| Both a topic and a labeled book | 7 |
| An expected book has a fitting label, or its title suggests the topic | 20 |

**So books aren't the problem; topics are.** Everyday wordings fix the first half. Libraries alone reach 12, and suggestions from titles bring exactly 20 within reach, if a person accepts them. The target can't be met by crawling alone, and has no slack until somebody says "this book is about this" for a few of the other five.

## Decisions needed before building

| # | Question | Default | Why |
|---|---|---|---|
| 1 | Whose books? | People who are in the data set for another reason. A book alone brings nobody in | 59 candidates wrote 178 works, Catherine the Great's comedies among them. Their rows are kept, and appear when the person does |
| 2 | Novels by Lewis and Solzhenitsyn? | Keep them, kind `other`, with no suggested topics | "Collect everything"; they are 109 of 782, and the report shows works per author |
| 3 | May we pass on the library's facts? | Yes, as "public domain", with the page quoted | It says so itself. You can overrule it with a `source:` decision |
| 4 | May the library add books Wikidata lacks? | Only for writers for whom Wikidata has none | That fills in Schmemann and others, and can't make a second copy of a known book |
| 5 | Build editions and the library's shelf tree, as the older design has? | No, neither. Edition rows are kept for phase 5 | Two thirds of the editions don't say of what. The shelves sort Fathers by name |
| 6 | Who writes the topics? | A program drafts about 120; each counts once you approve it | The design says you approve the list |
| 7 | What keeps the 25 questions honest? | You approve them **before** the wordings are written, and add 10 that nobody drafting topics sees. The 10 are reported, not required | Otherwise the wordings are written to fit the test |

## Global Constraints

- **Two works are one only** by a person's decision, the same Wikidata id, or another shared id. The same author and title joins a *library record* to a work, if exactly one work of that author has the title. Two Wikidata items are never joined by title.
- Ids, existing fact ids and `dataset.digest` of existing facts stay. `w` and `t` ids are permanent from the first release on.
- People, saints and their facts stay the same. `included_for` may gain `wrote` for somebody who is in already.
- Whatever a program reads from a title is `suggested`. So is every `main` or `part`.
- Evidence of unknown license is flagged, not hidden. No book text, publisher's description or wiki text is stored; meanings of topics are in our own words, CC BY 4.0.
- A failed request never removes what an earlier run found.
- The importer writes only to `source_record`, is off by default, and uses `http_client.Http`. The library's 3 seconds are fixed, not a setting.
- No change to either database schema. Postgres has no tests: say so in the pull request.
- New columns need a description in `dataset/fields.json`.
- Say Julian and Gregorian, never "old" and "new" calendar.
- Never write to the live database, the main checkout, `decisions.jsonl`, `dataset/saint_ids.jsonl`, `dataset/released.txt` or `published/`. Work on copies.

## Review Focus

1. An author's books go away because the person is held back or only a candidate: the works and their facts go too, nothing points nowhere, and an anonymous work stays (Task 1).
2. Two works of one author share a title, as Ephrem's two *De paenitentia* do: a library record with that title joins neither (Task 2).
3. A vague heading ("Theology", on 76 records) or part of a word ("icon" in "Chronicle") gives a book no topic (Task 3).
4. A library search for an author also returns books about them and by namesakes (Serge Schmemann): none becomes theirs (Task 4).
5. A question that only contains "God" doesn't count as answered by the topic God (Task 5).

## Files

| File | Change |
|---|---|
| `dataset/schema.sql`, `lists.json`, `fields.json`, `dataset.py` | works, topics and their facts |
| `saint_ids.py`, `dataset/work_ids.jsonl` (new, empty) | `w` ids, same code |
| `works.py` (new) | `source_record` rows → works and facts; pure |
| `topics.py`, `dataset/topics.jsonl` (new) | our topics, and finding them in a question; pure |
| `dataset/questions.jsonl` (new) | the 25 questions |
| `work_sources.py` (new) | the importer, subcommand `books` |
| `dataset_build.py`, `dataset_release.py` | use them, release them |
| `curation.py`, `audit.py`, `audit.html`, `curate.py` | decisions, queues, pages |
| `config.py`, `scraper.conf`, `lilott8.conf`, `main.py`, `runners.py` | `books` settings and runner; category Texts |

## Taken from phase 3

If one of these changes there, change the task named:

- references `wikidata:Q…`, `orthodoxwiki:<page number>`, and `place_of` in `build`, from reference to person id (Tasks 2, 4)
- `reasons()` and `included()`, and `_public` working them out again after holding sources (Task 1)
- `people.evidence(record)` (Task 2)
- how `people_sources.py` lists everybody with a Wikidata id, and its rows for writers' pages. Not built when this was written (Task 4)
- decision `person:<reference>` (Task 4), the queue and the sample `ties:<source>` of 50 (Task 7), `WAITING` (Task 8)

## Commands

`PY`, **ALL** and **REFERENCE** as in the phase 3 plan. Before Task 1, write a new `before.json` with the code of `origin/main` after phase 3. Expected after every task: ALL prints only `ok`; REFERENCE prints `SAME`, leaving out the new record kinds and `included_for: wrote`.

---

### Task 1: Works and topics in the data set

**Files:** Modify `dataset/schema.sql`, `lists.json`, `fields.json`, `dataset.py`, `saint_ids.py`, `dataset_build.py`, `dataset_release.py`. Test `test_dataset.py`, `test_saint_ids.py`, `test_dataset_release.py`.

**Interfaces — produces:**

Plain records:
- `work`: `id`, `title`
- `work_external_id`: `work`, `scheme`, `value`
- `topic`: `id`, `name`, `meaning`; `topic_name`: `topic`, `text`; `topic_heading`: `topic`, `scheme` (`lcsh`, `wikidata`), `value`
- `topic_link`: `topic`, `kind` (`broader`, `related`, `caution`), `other_topic`

Facts, with their ids:

| Fact | Fields | Id |
|---|---|---|
| `authorship` | `work`, `person`, `role`: `author`, `attributed`, `compiler` | `authorship:w000001:s000044` |
| `work_name` | `work`, `text`, `language?` | `work_name:w000001:De incarnatione` |
| `work_date` | `work`, `date` (EDTF) | `work_date:w000001:0330~` |
| `work_language` | `work`, `language` (code) | `work_language:w000001:grc` |
| `work_kind` | `work`, `kind` | `work_kind:w000001:treatise` |
| `work_topic` | `work`, `topic`, `depth?`: `main`, `part` | `work_topic:w000001:t000007` |
| `work_level` | `work`, `level`: `first`, `further`, `advanced` | `work_level:w000001:first` |

- list `work_kind`: `homily commentary letter treatise rule hymn liturgical life sayings poem history catechesis other`
- `saint_ids.load(path, letters="sp")`; works use `load("dataset/work_ids.jsonl", "w")` and `assign(known, families, "w")`
- `reasons()`: a live `authorship` adds `wrote` to somebody who has another reason

- [ ] **Step 1: Failing tests.**
  - `test_dataset.jsonl` gets *On the Incarnation* with one of each fact; its ids are those above. `digest` ignores `work`, and every digest in the test file from before is unchanged.
  - A file of saint ids containing a `w` id still fails to load.
  - Release: Basil (confirmed) and Catherine (candidate) each have a work. Only Basil's goes out. With the source of Basil's feast held, his work, its topics and its dates go too, and `dataset.check` passes. A work without any author stays.
  - A `suggested` `work_topic` isn't released; the work is.
- [ ] **Step 2: Run them.** Expected: FAIL, `unknown kind of record: 'work'`.
- [ ] **Step 3: Implement.** A work is released if a live `authorship` leads to a released person, or if it has no `authorship` fact at all, rejected ones included. `dataset.check` fails for a work without one of the two, and for a fact about a missing topic. `run_dataset` writes the new work ids beside the saint ids, before the release is moved into place.
- [ ] **Step 4: ALL and REFERENCE, then commit** "Works and topics in the data set".

### Task 2: From source records to works

**Files:** Create `works.py`, `test_works.py`. Modify `dataset_build.py`, `dataset_release.py`, `audit.py` (pass the ids on), `curation.py`.

**Interfaces — produces:**

```python
("work", {"ref": "wikidata:Q2625363", "title": "The Ladder of Divine Ascent", "names": [["Scala paradisi", "la"]],
          "by": [["wikidata:Q317072", "author"]], "date": "06XX", "language": "grc", "kinds": ["treatise"],
          "subjects": ["wikidata:Q…"], "part_of": None, "is": "work"})   # or "edition", "bible", "song", "no_book"
("holding", {"ref": "id.loc.gov:3701361", "title": "The ladder of divine ascent", "by": "wikidata:Q317072",
             "headings": ["Spiritual life--Orthodox Eastern Church", "Monastic and religious life"]})
```

- `works.gather(records, place_of, known, decisions) -> Works(plain, facts, new_ids, work_of, headings, report)`; `facts` are `(kind, evidence, status, fields)`, `work_of` leads from reference to work id, `headings` from work id to `[(scheme, value, evidence)]`. `report`: `no_author`, `two_titles`, `left_out` with a count per reason
- `works.plain_title(text) -> str`: case, accents, punctuation and a leading the, a, an, de or on don't count; Latin j and v are i and u; a subtitle after " : " is dropped
- `build(..., known_works=())`; `Built.new_works`
- decision `work:<reference>`: exactly one of `{"is": "w000012"}`, `{"new": true}`, `{"nobook": true}`

- [ ] **Step 1: Failing tests:**
  - Review Focus 2. With one *De paenitentia* the record joins; with two it is in `two_titles`.
  - *On the Incarnation* is in Wikidata twice (Q107379798, Q42191419): two works, until `is` joins them. Then one, with the older id and both sets of facts, and `fact:` decisions about the other id still hold.
  - `part_of` a work we have: left out and counted. `{"new": true}` brings it in.
  - `edition`, `bible`, `song` and `no_book` are left out and counted. A commentary on John isn't `bible`.
  - An author nobody settled: the work is in `no_author`, not in the data set.
  - A writer with no work in Wikidata gets works from holdings, one per plain title; a writer with one doesn't.
  - Statements qualified as uncertain give `attributed`.
  - The same rows in another order give the same ids.
- [ ] **Step 2: Run them.** Expected: FAIL, `No module named 'works'`.
- [ ] **Step 3: Implement.** Keys for ids, surest first: the Wikidata id, `orthodoxwiki:<page number>`, then `id.loc.gov:<author's library id> <plain title>`. New ids are given sorted by key. Call it in `build` once `place_of` is known.
- [ ] **Step 4: Time it** with 20,000 more source records on the reference copy. Expected: the whole build under 5 seconds.
- [ ] **Step 5: ALL and REFERENCE, then commit** "Build works from source records".

### Task 3: Topics, and how a book gets one

**Files:** Create `topics.py`, `test_topics.py`, `dataset/topics.jsonl`. Modify `dataset_build.py`, `curation.py`.

**Interfaces — produces:** a line of `topics.jsonl`:

```json
{"id": "t000001", "name": "Theoria", "meaning": "Seeing God with the purified mind, as a gift.",
 "wordings": ["contemplation", "vision of God", "seeing into the spiritual realm"], "title_words": ["contemplatione"],
 "headings": ["lcsh:Contemplation"], "broader": [], "related": ["t000004"], "caution": ["t000009"], "article": null}
```

- `topics.load(path)`, `topics.of_heading(heading, topics) -> Optional[str]`, `topics.of_title(titles, topics) -> List[str]`
- `topics.find(question, topics) -> List[str]`: a topic is found when one of its names or wordings stands in the question as whole words, in order. Longest wording first, then by id.
- decision `topic:<id>`: `{"status": "approved" | "rejected", "says": "<digest of the line>"}`. A changed line needs approval again.

- [ ] **Step 1: Failing tests:**
  - `of_heading`: "Incarnation--Early works to 1800" and "Orthodox Eastern Church--Doctrines." lead to their topics. "Theology", "Sermons, Greek", "Monastic and religious life (Buddhism)" and "Gregory, of Nazianzus, Saint" lead nowhere.
  - `of_title`: "De ieiunio" gives Fasting. "Chronicle", "Lenin in Zurich" and "Sefer Yetzirah" give nothing, though they contain *icon*, *rich* and *tzirah*.
  - A heading gives an `imported` `work_topic`, a title a `suggested` one, both together one `imported` fact with two pieces of evidence. `depth` stays blank.
  - A topic that isn't approved, or changed since, gives no facts and isn't released.
  - The file: ids unique and in order, links lead somewhere, no heading or wording belongs to two topics, `broader` has no circle, each meaning is one sentence.
- [ ] **Step 2: Run them.** Expected: FAIL, `No module named 'topics'`.
- [ ] **Step 3: Implement.** A heading fits if it is the topic's, alone or followed by one of: Early works to 1800, History, History of doctrines, Christianity, Orthodox Eastern Church, Biblical teaching, Sermons. Headings of no topic are counted in the report, most frequent first.
- [ ] **Step 4: Draft about 20 topics** here, enough for the tests. The rest is Task 6.
- [ ] **Step 5: ALL and REFERENCE, then commit** "Our own topics".

### Task 4: The importer

**Files:** Create `work_sources.py`, `test_work_sources.py`. Modify `config.py`, `main.py`, `scraper.conf`, `lilott8.conf`, `runners.py`, `dataset/sources.json`, `curation.py`. Test `test_runners.py`.

**Interfaces — produces:** subcommand `books [source …]`; settings `books.enabled = false`, `books.sources = [wikidata, orthodoxwiki, loc]`.

- `wikidata_works(entities: Dict[str, dict], labels: Dict[str, str]) -> Dict[str, List[Tuple[str, dict]]]`
- `text_pages(pages: List[dict], items: Dict[int, str]) -> Dict[str, List[Tuple[str, dict]]]`
- `holdings(author: str, label: str, answer: dict) -> List[Tuple[str, dict]]`
- `person:<reference>` with `"new": true` may also say `"wikidata": "Q…"`: that is how Lossky gets his item

- [ ] **Step 1: Failing tests,** from real answers saved in the test:
  - Wikidata: *The Ladder*; an edition; Photius' "Library, book 50"; Nahum; a hymn's lyrics; *One Day in the Life of Ivan Denisovich* (`other`). Kind comes from P31, P7937 and P136. An unknown type is `work` of kind `other` and counted.
  - Library: Review Focus 4. Of the answer for "Shmeman, Aleksandr, 1921-1983", only records whose **first** contributor is exactly that label become holdings.
  - The search leaves the dates out: with "-397" it finds nothing, because the minus means "not".
  - An answer whose `count` is higher than its hits (Chrysostom: 282 and 250, the most one answer held) warns and is stored as incomplete. It removes nothing.
  - Texts: each page is a `work` without an author, and is `undecided` until somebody says it is a book.
  - A failed request keeps the old rows. A second run changes nothing.
- [ ] **Step 2: Run them.** Expected: FAIL, `No module named 'work_sources'`.
- [ ] **Step 3: Implement.**
  - Wikidata, through `api.php` only: `list=search` with `haswbstatement:P50=Q1|P50=Q2…`, 25 people at a time, then `wbgetentities`. About 110 requests. Page numbers the same way, with `haswbstatement:P7819=…`. Don't use the query service: its robots.txt closes `/sparql`.
  - Library: a HEAD request for `/authorities/names/<P244>` gives the label in `x-preflabel`; then `/resources/works/suggest2?searchtype=keyword&count=250&q=<name>`. About 185 authors, 20 minutes, one page per author, so that it can stop and go on.
  - `sources.json`: `loc.gov` becomes `yes`, license "public domain", with the words of the About page and the date, as decision 3 says.
  - Add Texts to the `wiki` categories.
- [ ] **Step 4: Run on a copy.** Expected, within 10%: 2,378 items, 1,237 works, 782 of them by people who are in before parts are left out, about 750 after. Library: about 19% of works joined, 20 or more modern writers with books. Run `enrich` after the Texts crawl: no saint's life changes. Explain anything else.
- [ ] **Step 5: ALL and REFERENCE, then commit** "Books from Wikidata, OrthodoxWiki and the Library of Congress".

### Task 5: The 25 questions

**Files:** Create `dataset/questions.jsonl`. Modify `topics.py`, `main.py` (`stats` prints the score). Test `test_topics.py`.

**Interfaces — produces:**
- a line: `{"question": "…", "topics": ["Theoria", "Discernment"], "books": ["wikidata:Q2625363"], "approved": false, "held_out": false}`
- `topics.books(topic_ids, records) -> List[str]`: level `first` on top, then `accepted` before `imported`, `main` before `part` before blank, then title
- `topics.score(questions, topics, records) -> Score(passed, of, rows)`. A question passes if a right topic is among the **first 3** found and an expected book among the **first 10**. Suggested facts and topics not approved don't count.

- [ ] **Step 1: Failing tests:** Review Focus 5: "Why did God become a man?" with only the topic God fails; with Incarnation ("God become a man" as a wording) it passes. A book in place 11 fails. A suggested topic fails until accepted. Held-out questions are counted apart. An unapproved question is scored and marked as such.
- [ ] **Step 2: Run them.** Expected: FAIL, `no attribute 'score'`.
- [ ] **Step 3: Implement,** and write these drafts into the file. "Have" is what exists before any topic work.

| # | Question | Topics | Expected, one is enough | Have |
|---|---|---|---|---|
| 1 | What books should I read about seeing into the spiritual realm? | Theoria, Discernment | *Ladder*, *Philokalia*, Palamas' *Triads* | label |
| 2 | How do I learn to pray without ceasing? | Jesus Prayer, Prayer | *Philokalia*, *Way of a Pilgrim* | book |
| 3 | Which books explain why we fast? | Fasting | Tertullian, Ambrose or Ephrem on fasting | title |
| 4 | Why did God become a man? | Incarnation | Athanasius, *On the Incarnation* | label |
| 5 | Why does God let people suffer? | Suffering, Providence | Lewis, *The Problem of Pain*; Florensky | title |
| 6 | What does it mean to become like God? | Theosis | *Triads*, *On the Incarnation* | label |
| 7 | Why do Orthodox Christians kiss icons? | Icons | John of Damascus on the holy images | title |
| 8 | How can God be three and one? | Trinity | Gregory's *Theological Orations*; Augustine | label |
| 9 | Who is the Holy Spirit? | Holy Spirit | Basil, *On the Holy Spirit* | label |
| 10 | How do I fight bad thoughts? | Logismoi, Passions | *Praktikos*, Cassian's *Institutes*, *Ladder* | label |
| 11 | How do I repent after a great sin? | Repentance | Ambrose or Ephrem on repentance, *Ladder* | label |
| 12 | What happens to us after we die? | Death | Gregory of Nyssa, *On the Soul and the Resurrection* | title |
| 13 | How did the first monks live in the desert? | Desert Fathers | *Life of Antony*, *Lausiac History* | label |
| 14 | What rules do monks live by? | Monastic rules | rules of Basil and Anthony | title |
| 15 | What happens in the Divine Liturgy, and what does it mean? | Liturgy | Maximus, *Mystagogy*; Cabasilas; Schmemann | nothing |
| 16 | What do Orthodox Christians believe about communion? | Eucharist | Ambrose, *On the Mysteries* | label |
| 17 | What does baptism do? | Baptism | Tertullian; Cyril of Jerusalem | label |
| 18 | Will everyone be saved in the end? | Apokatastasis | Origen, *On First Principles* | book |
| 19 | How did the Fathers read the six days of creation? | Creation | Basil, *Hexaemeron* | title |
| 20 | What is marriage for? | Marriage | Augustine, *De bono coniugali*; Meyendorff | title |
| 21 | What do the rich owe the poor? | Almsgiving | Clement, *Who Is the Rich Man* | title |
| 22 | What did Christians believe right after the apostles? | Apostolic Fathers | 1 Clement, Ignatius' letters, *Didache* | book |
| 23 | Why do Orthodox Christians honor Mary? | Theotokos | *Transitus Mariae*; John of Damascus on the Dormition | book |
| 24 | How can anyone speak about a God beyond words? | Apophatic theology | Dionysius, *Mystical Theology*; *Life of Moses* | label |
| 25 | Where should I start if I know nothing about the Orthodox faith? | Introductions | Ware, *The Orthodox Church*; *Exact Exposition* | label |

"Label": a library or Wikidata heading fits. "Title": only the title suggests it.

- [ ] **Step 4: ALL and REFERENCE, then commit** "Twenty-five questions".
- [ ] **Step 5: Stop until the owner has approved the questions** (decision 7).

### Task 6: The topic list

**Files:** Modify `dataset/topics.jsonl`. Test `test_topics.py` (the file checks of Task 3).

- [ ] **Step 1:** Collect names from the 101 articles in OrthodoxWiki's Theology, Spirituality and "Orthodox spirituality series", from the 25 questions, and from the 60 most frequent unmatched headings of Task 4. Leave out people, places, objects and events.
- [ ] **Step 2:** Write 100 to 150 topics, each with a meaning in our own words, 3 to 8 wordings, Latin title words where the Fathers' titles are Latin, and a heading **looked up** at `id.loc.gov`, never remembered. Questions 1 and 6 need `caution` links to Prelest.
- [ ] **Step 3: Measure on the copy,** everything approved for the test. Expected: at least 12 questions pass on `imported` facts alone; at least 20 when every right suggestion is accepted. Put both in the commit message, the number of works with a topic, and the 20 most frequent headings still unmatched. Don't change a wording just to pass a question: a wording must be something people say.
- [ ] **Step 4: ALL and REFERENCE, then commit** "Draft the topic list".

### Task 7: Decide on the review site

**Files:** Modify `audit.py`, `audit.html`, `curate.py`, `runners.py`. Test `test_audit.py`.

**Interfaces — produces:**
- queue `topics`: each draft with its wordings, headings and how many books it has; "Approve", "Reject". Changing one is done in the file
- queue `work_topics`: suggested ones, by question first; "Main", "Part", "No". "Main" and "Part" save an accepted `fact:` with its `depth`
- queue `works`: Texts pages ("A book", "Not a book", "Same as…") and pairs of one author with the same title
- queue `writers`: writers without a Wikidata item or without a book; a field for the item
- sample `works:<source>`: 50 picked as in phase 3, asking "is this theirs, and is the topic right?"
- a work's page: its facts with evidence, "Add a topic", "Where to begin" (level). A person's page lists their books
- the overview: the score of the 25 and of the held-out 10, works per author, topics without books, women and men among authors

- [ ] **Step 1: Failing tests:** each button saves the decision named in Tasks 2 to 4, and the next build shows it. A topic whose line changed is back in the queue. A topic added by hand needs a source or a remark. A decision on a work survives joining it to another.
- [ ] **Step 2: Implement.** All text goes in through `h()`.
- [ ] **Step 3: Check in the browser, on copies:** approve a topic, accept and refuse a suggestion, decide a Texts page, join the two *On the Incarnation*, undo each. A save takes less than 5 seconds.
- [ ] **Step 4: ALL and REFERENCE, then commit** "Decide topics and books".

### Task 8: Ideas that passed from book to book. Waits for the Origen pilot

**Start only after the owner has judged the pilot.** So far 25 links on one of its three ideas are drafted and none is reviewed. Everything else can be merged without this.

- [ ] **If it passes:**
  - `link` gains works as ends: `work` and `other_work` beside `person` and `other_person`, exactly one giver and one receiver, and optional `about` (a topic) and `reception` (`adopted`, `adapted`, `rejected`). Ids: `link:w000001:quoted_by:w000009:t000003`. Links between people keep their ids and digests.
  - Tests: `about` or `reception` without a passage is refused. A link resting only on an `editor` isn't counted as influence. Joining two works leaves no work tied to itself.
  - Import `pilot/origen/records.jsonl`: its 16 people, 18 works and one topic are matched by hand, in a file of pairs the owner reads; `tmp:` ids never reach the data set. Only links the owner accepted are `accepted`.
- [ ] **If it fails:** do nothing here. Phase 4 is the reading list by topic, and phase 5 loses its quotations.
- [ ] ALL and REFERENCE, then commit.

### Task 9: Documents and the numbers

- [ ] README (the `books` subcommand, settings, decisions, files) and `CLAUDE.md`.
- [ ] On a fresh copy, run everything in order. For the pull request: the tables above as they came out, the score, works per author, and what wasn't tested (Postgres).
- [ ] `git diff --stat origin/main -- decisions.jsonl dataset/saint_ids.jsonl dataset/released.txt` prints nothing, and `dataset/work_ids.jsonl` is still empty: the first release fills it. ALL and REFERENCE, then commit "Document books and topics".

## What came out (2027-01-01, a copy of the real data)

| | Planned | Came out |
|---|---|---|
| Wikidata items read | 2,378 | 2,403 of 2,442 |
| Works among them | 1,237 | 1,253 |
| Works in the data set | | 1,306 by 227 people |
| Works a release would have | about 750 from Wikidata | 1,049 by 152 people; 693 by 130 before the library came |
| Wikidata works the library has too | about 19% | 136 of 897, 15% |
| Writers with books only from the library | 20 or more | 28 |
| OrthodoxWiki pages in Texts | 88 | 88: 8 joined to a work, the others wait |
| Questions answered by imported facts | 12 | 8 |
| With every right suggestion accepted | 20 | 13; 14 when three waiting pages are let in too |
| Works with a topic | | 293 from a heading, 198 more only from their title |
| A save on the site | under 5 s | 5.1 s, of which books are about 1.3 s |

- The library gives at most 250 records for a name, so 12 busy names are incomplete (Aristides of Athens, Augustine, Boethius,
  C. S. Lewis, Jerome, John Chrysostom and others). That is the likely reason for 15% instead of 19%.
- The score was 12 and 19 (21 with the three pages) before the review. Some topics had wordings taken from the questions
  themselves ("God become a man", "three and one", "where should I start"), and "Introductions" took every book about the
  Orthodox Church. Both are gone, and bare "fast", "Mary" and "pope" with them. A wording of three or more words that
  people do say stayed, though it stands in a question: "pray without ceasing", "become like God", "after we die" and "six
  days of creation". All topics approved in memory only:

  | | Imported only | Right suggestions | Every suggestion |
  |---|---|---|---|
  | As committed | 8 | 13 | 10 |
  | and three waiting pages let in | 8 | 14 | 11 |
  | Without any wording of three or more words that stands in a question | 8 | 12 | 9 |
  | and three waiting pages let in | 8 | 12 | 9 |
- Accepting every suggestion, right or wrong, answers fewer: wrong ones push the right books down.
- Most works: Matta El-Meskeen 98, C. S. Lewis 61, Augustine 53, Solzhenitsyn and Pelikan 44, Ambrose 43. Women among
  the 227 authors: 2.
- Questions that fail even with right suggestions: 1, 2, 3, 4, 6, 8, 10, 14, 18, 22, 23, 25. In 1, 3, 4, 8, 14, 18, 22, 23 and 25
  the question's own words find no right topic ("why we fast", "God become a man"). In 6 and 10 no heading or title says what
  the expected books are about. 2 waits for a decision on a page.
- Not tested: Postgres, and a full second run of the library part.

Known and left:

- One record of the library under two author ids stops the run with a UNIQUE error. Today's data has none.
- Nothing stops a release in which a work of an earlier release is missing; for saints something does.
- `enrich` skips the page "Three Holy Children", which is in a category about Scripture, until a decision names it.
- A work whose item Wikidata deleted or joined to another stays, as "no such item" looks like "not answered".

## Rulings made while building

1. `work` has `merged_into`, like `person`.
2. An anonymous work known only from a held source isn't released; `_public` decides, as `dataset.check` can't know.
3. Works the library alone has stay when Wikidata later gets its first work of that writer.
4. `nobook` takes out only the reference it is about; a work joined to it stays. An `is` decision ignores what the source says
   is the same, and so does `new`, on either side. One exception: when the other side is no work by itself (nobody here
   wrote it, nobody decided it), `new` leaves the two together, as Wikidata's facts about the Didache would be lost with
   the page's decision, and "Two books" on two items says nothing about the page of one. If wrong: a page can't be parted from such an item.
5. A title suggests by a topic's name and title words, never by its wordings. Novels (kind `other`) get no suggestions.
6. A decision about a topic nobody approved waits, and isn't reported as unused.
7. Who wrote what is part of a person's sign-off: a writer already checked comes back
   whenever a run adds a book or changes one, not only the first time.
8. The library is also asked about everybody a source calls a writer: 232 people, not 185. Costs 5 minutes a run.
9. Only pages directly in Texts count; its subcategories are about the Bible and saints.
10. A work whose author we lack goes to the same list as the Texts pages.
11. The score ranks the books of the first three topics found together. Held-out questions count apart.
12. `enrich` ignores pages in Scripture, Gospels, the Testaments and Texts unless they are in a saint category or decided.
    Without this, crawling Texts gave Jesus and seven books another life. If wrong: a few lives stay as they were.
13. Wikidata's volumes with no name but the Polish "całość" are no books (15, all Augustine's).
14. Some title words are there because such a title plausibly suggests the topic (De mysteriis: Eucharist, Baptism;
    resurrection: Death; rich man: Almsgiving). Some of them help a question. They only suggest.
    Wordings are another matter: whoever drafted them had seen the questions, and some were copied from them. Those nobody
    would say by themselves were taken out after the review. So the score of these 25 is flattering; only the held-out ones measure.
15. What a book is about needs a source or a remark only for topics and levels; other facts by hand keep their rule.
16. "Changed" topics and pairs with one title are found by the program; two works that only sound alike are joined on a book's page.
17. A damaged `questions.jsonl` is named on the front page and in `stats`, but stops neither saving nor a release: it only measures.
    A damaged `topics.jsonl` still stops both.
18. A work is released under a title from a source that may be shown, or not at all.

## What is left for the owner

Before building: the seven decisions. After Task 5: approve or change the 25 questions, and write the 10 held-out ones.

Afterwards, phase 4 is done only when these are:

1. Run `wiki`, `enrich` and `books` on the real database.
2. Approve the topics, 100 to 150.
3. Accept or refuse the suggested topics, about 100 from titles (guess), and add by hand what questions 2, 15, 18, 22 and 23 still lack.
4. Check 50 works per source; 48 must be right.
5. Look at the score: **20 of 25**. If it is lower, the overview names what each failing question lacks.
6. Decide the 88 Texts pages, and give about 80 modern writers their Wikidata item, if they should have books.
7. Judge the Origen pilot, for Task 8.

One thing outside this phase: **OrthodoxWiki's robots.txt asks for 10 seconds between requests**, and our crawl sends one a second. Its lines are malformed, so it is unclear what they bind. You may want to slow down or ask them.

## Not in this phase

- Open Library, CCEL and quotations: phase 5. Most modern books come there.
- Editions, translations, where to read a book, and the shelf tree (decision 5).
- Lists of works in wiki pages: 313 entries, too mixed.
- Matching by the library's grouping of translations: 2 of 6 were wrong.
- Understanding a question beyond the names and wordings. That belongs to search and the graph view.
- Guessing level or depth. Blank means unknown.
