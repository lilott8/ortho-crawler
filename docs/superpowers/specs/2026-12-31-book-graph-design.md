# Books, authors and influence as a graph

Status: **approved 2026-12-31.** Nothing is built. Two things come before its first plan: the new
structure for the whole data set (`2026-12-31-dataset-structure-note.md`), and the result of the
Origen pilot (`2026-12-31-origen-pilot-design.md`, branch `worktree-compare-saints`).

**Why:** to trace how Orthodox thought passed from writer to writer and from book to book, with
the saints already collected as part of the same graph. (The purpose is our reading of the
request, not yet confirmed.) The crawlers come first; the picture of the graph comes after the
data is sound, as its own design.

It should be able to answer:

- Who did Maximus the Confessor draw on, and who drew on him?
- Which books on fasting do we know, by whom, and from which century?
- Which books quote *On the Incarnation*, and where?
- "I want to know what books to read about seeing into the spiritual realm."

## Decided with the owner

- Books and authors join this project. Crawlers first, visualization later.
- Books are grouped two ways: in a taxonomy, and by topic.
- Influences are edges. Both stated ones and quotations count, and each is labeled by type.
- Permanent ids in the pattern of the saint data set, so everything can be traced.
- Licensing and credit are part of every record, not added at release.
- A separate book section in the same database, and the six sources below, in that order.

## Goals, non-goals, and what would make it a failure

**Goals:** every edge says where it comes from; an author who is a saint is the same person in
both places; every crawler is useful without the later ones.

**Not included:** the graph view; the text of books; prices, covers and shops; publishing any of
it (see Licenses); a complete bibliography of editions.

**Failure even if it runs:**

- An edge nobody can check, because it has no source or place.
- A fact without a license and a credit line, or one released without them.
- An editor's remark counted as the author's own words.
- Two people with one name joined. As with saints, a missed match is better than a wrong one.

## What the sources hold (measured 2026-12-31)

| Source | Found | Missing |
|---|---|---|
| Our crawl | 2,177 pages. About 40 have a list of works (251 entries); 97 sentences link someone with words like "disciple of" | Crawled only from Saints, Feasts and Monasteries |
| patristic.io | 206 people, 192 with a Wikidata ID (132 already saints here). 317 typed, graded, cited relationships | Links people, not books. Works for 35 people. Ends in 750 |
| Wikidata | 1,908 items by 206 of our saints | See below. At most 142 "influenced by" statements, 269 teacher or student ones |
| Library of Congress | IDs for authors (193 of those 206 saints), subject headings, a classification tree | Few modern books: 6 for Schmemann. No influence |
| Open Library | 85 titles matching Schmemann, 53 with subjects | Duplicates; no influence |
| CCEL | Public-domain translations as structured files | Editor and author mixed: 4,806 notes in the Athanasius volume |

**The 1,908 Wikidata items are not 1,908 books.** About 700 are editions or translations, over 150
are songs or lyrics, and some are books, chapters or psalms of the Bible. Two authors account for about
700 items. So expect roughly a thousand works, unevenly spread.

OrthodoxWiki has far more than we crawled:

| Category | On the wiki | In our crawl |
|---|---|---|
| Modern Writers | 113 | 4 |
| Texts | 88 | 8 |
| Church Fathers | 46 | 46 |
| Hymnographers | 25 | 12 |

## Approaches

1. **A separate book section in the same database (chosen).** Own tables for people, books,
   topics and links; a person who is a saint points to the saint record. Reuses the request limits, decisions
   and review site. Costs new tables and its own matching rules.
2. **Authors as saint records.** Least storage, but Plato and Lossky would have to be skipped by
   every saint step: joining, approvals, notifications, releases. One miss puts them in the app.
3. **No database, files rebuilt from downloads.** Simplest to start, but needs its own handling
   of corrections, and links to saints could drift between builds.

## Who and what belongs (proposal)

- **Authors:** Church Fathers through modern Orthodox writers, and saints with at least one
  known work.
- **Outsiders** (Plato, Origen, Arius) and people who wrote nothing come in when directly linked
  to one of those. Their own
  links to further outsiders are not followed, or the graph would grow to all of philosophy.
- **A book is the work, not a printing.** Translations and editions belong to it.
- **Not books:** songs and lyrics, files, manuscripts, and the books of the Bible. A commentary
  on John has John as its topic. Hymns and liturgical texts do count.

## Ids and tracing

The same pattern as the saint data set. Ids are handed out once, written to a committed file,
and never changed or given to another record. Two records joined keep both ids, one pointing to
the other.

| Record | Id | Kept in |
|---|---|---|
| person | `p000001` | `dataset/person_ids.jsonl` |
| work | `w000001` | `dataset/work_ids.jsonl` |
| edition | `e000001` | `dataset/edition_ids.jsonl` |
| topic | `t000001` | `dataset/topics.jsonl` |
| fact | readable, made from the ids: `link:p000012:taught:p000034`, `work_topic:w000210:t000007` | not stored apart |

- A saint keeps their `s000001` id. Their person record points to it; neither replaces the other.
- `saint_ids.py` only knows ids starting with `s`. It is extended to take the letter, not copied,
  and must go on giving every saint the id it has today.
- An id's line lists its keys: Wikidata ID first, then author id and title for a book without one,
  or the title and "anonymous" when nobody knows the author.

So any edge can be followed back: fact id → evidence → source, exact place, date read, license and
credit.

## Records

`?` marks an optional field; blank means unknown, never "no". Every record has its `id`.

- **person**: `name`, `wikidata?`, `saint?`, `born?`, `died?`, `why` (what brought them in). Not every
  person wrote: a teacher may be known only through a pupil. An author is a person with a work.
- **person_name**: `person`, `text`, `language?`
- **work**: `title`, `wikidata?`, `original_title?`, `language?`, `written?`
- **edition**: `work`, `title`, `language?`, `translator?`, `year?`, `rights`, `read_at?`
  - `rights`: `public_domain`, `copyright` or `unknown`. A modern translation of an ancient book is
    usually in copyright, so this belongs to the edition, not the work.
  - `read_at`: where it can be read lawfully for free.
- **authorship**: `work`, `person`, `role`: `author`, `attributed` (the Areopagite's books), or
  `compiler`. Anonymous works have none and are still kept.
- **external_id**: `person` or `work`, `scheme`, `value` (Library of Congress, Open Library,
  CCEL, patristic.io)
- **topic**, **topic_name**, **topic_link**: see Topics
- **shelf** (`code`, `label`, `parent?`) and **work_shelf**: the classification tree
- **work_topic**: `work`, `topic`, `depth`: `main` or `part`
- **work_level**: `work`, `level`: `first`, `further` or `advanced`. Only when a source or a person
  says so, never guessed
- **work_kind**: `work`, `kind`: `homily`, `commentary`, `letter`, `treatise`, `rule`, `hymn`,
  `liturgical`, `life`, `sayings`, `poem`, `history`, `catechesis`, `other`. One is shown; if
  sources differ, a person picks.
- **link**: an edge, described next

Facts and evidence work as in the saint data set. Two sources saying the same thing are two pieces
of evidence for one fact, never two edges.

**fact**: `id`, `status`, `note?`

- `imported`: a source states it, nobody checked. Shown.
- `suggested`: we read it out of text, or matched it. New here, and **not shown**.
- `accepted`: a person checked it. `disputed`: sources disagree; shown as such. `rejected`: kept with a note, so an
  import can't bring it back.

**evidence**: `fact`, `source`, `locator` (exact page, chapter or record), `retrieved`, `supports`,
`license`, `attribution`, `grade?`, `voice`

- `grade`: what the source says of it: `documented`, `tradition` or `disputed`.
- `voice`: `source` (a reference work says so), `author` (in the author's own text) or `editor`.

### Links

An end is a person or a work. **The arrow always points from the one who gave to the one who
received**, whatever way round the source puts it, so one walk follows influence through time.
`contact` has no direction.

Two optional fields, allowed only with a passage as evidence:

- `about`: the topic that was passed on. It joins the fact's id
  (`link:w000001:quoted_by:w000009:t000003`), because one book can take one idea from another and
  reject a second.
- `reception`: `adopted`, `adapted` or `rejected`, by the one who received it. Without it, someone who
  carried an idea on looks the same as someone who used its language to refute it.

| Type | Example | Influence? |
|---|---|---|
| `influenced` | Plato → Origen | yes |
| `taught` | Polycarp → Irenaeus | yes |
| `quoted_by` | *On the Incarnation* → a later homily | yes |
| `commented_on_by` | a work → a commentary on it | yes |
| `opposed_by` | Arius → Athanasius | shown apart |
| `contact` | met, wrote to, knew of, baptized, succeeded in office | no |

**A link whose only evidence is an editor's is kept but never counts as influence.** Links from
Wikidata start as `imported`, or `disputed` when it says so. Links from patristic.io and everything
we read out of text start as `suggested`. patristic.io's are leads to check in the text they cite: its
Basil → Evagrius link rests only on Basil ordaining him a reader. A person's decision always wins and survives a new import.

A quotation between books also connects their authors. That is worked out when asked, not stored.

patristic.io maps as: `taught_by` and `taught` (63) to `taught`; `cited` (52) to `quoted_by`
between people; `opposed` (52) to `opposed_by`; the other 150 to `contact`. The builder must
check the direction of each type against its citations before the first import.

## Taxonomy and topics

Library of Congress alone can't answer a plain question. Tried on 2026-12-31 with "seeing into the
spiritual realm":

| Asked for | Subject headings that start with it |
|---|---|
| spiritual realm, spiritual vision, spirit world | nothing |
| uncreated light, watchfulness, Jesus prayer | nothing |
| theoria, nous | only the Greek words, as etymology |
| theosis | Deification (Christianity) |
| contemplation, discernment of spirits, beatific vision, visions | yes, some under parapsychology |

So there are four fields, each for one question:

- **Where does it stand?** `shelf`: the Library of Congress classification, a tree for browsing.
- **What is it about?** `topic`: **our own list of Orthodox ideas**, described next.
- **What sort of writing is it?** `work_kind`.
- **Where do I start?** `work_level`.

### Our own topics

Each topic has:

- a name and a one-sentence meaning, in our own words
- **other names and everyday wordings**: theoria has "contemplation", "vision of God", "seeing into
  the spiritual realm"
- links to other topics: `broader`, `related`, and `caution` (theoria → prelest, spiritual delusion)
- the matching Library of Congress headings, if any, so library records fill it automatically

It starts from OrthodoxWiki's articles in "Theology" and "Orthodox spirituality series" (Nous,
Hesychasm, Theosis, Jesus Prayer, Prelest exist; Theoria doesn't). The owner approves the list.
Expect 100 to 200 topics. More only when a question needs one.

### How a book gets a topic

1. Its Library of Congress heading, or an Open Library subject with exactly that text, belongs to
   the topic: `imported`.
2. The wiki article on the topic names the book, or the book's public-domain text uses the topic's
   words often: `suggested`.
3. A person says so: `accepted`. For modern books this will often be the only way.

Subjects that fit no topic are kept as unmatched and counted, to see what is being lost.

### The example question

"What books to read about seeing into the spiritual realm" can mean two things, and both are shown:

- **Beholding God:** theoria, nous, uncreated light, hesychasm
- **Perceiving angels, demons and hidden things:** clairvoyance, discernment of spirits, visions
- **With either, a caution:** prelest

Books come back under those topics, `main` before `part`, and books to read first on top. Likely
answers to check against are the *Philokalia*, *The Ladder of Divine Ascent* and Palamas' *Triads*.

**How we know it is good enough:** a committed file of 25 plain questions, this one first, each with
the topics and books a knowledgeable reader expects. The owner writes or approves the answers. At
least 20 must find a right topic and an expected book, using only the names and wordings above.
Understanding free wording beyond that belongs to the later search and graph view.

## Matching people and books

Surest first; the first that answers wins:

1. A decision by a person.
2. The same Wikidata ID.
3. Another shared ID (Library of Congress, Open Library) that Wikidata lists for that record.
4. For books: the same author and the same title, once case, accents and punctuation are ignored.

Anything weaker, such as the same name with fitting dates, becomes a suggested pair for review.
A name alone never joins two people.

## Crawlers, in order

One `books` subcommand runs them, and takes the names of sources to run only some. Each is
switched off by default, sends everything through `http_client.py`, and can stop and go on later.
A failed request may leave something out, but never removes what an earlier run found.

1. **Our own corpus.** Add Modern Writers, Texts, Church Fathers and Hymnographers to the `wiki`
   categories. Then read authors, lists of works and influence sentences from saved pages.
   Everything read from prose is `suggested`: lists also name books *about* the person, and some
   sentences deny the link ("that he was a personal disciple of … is improbable").
2. **patristic.io.** Two files. All links are `suggested`, with its citations as the place to check.
3. **Wikidata.** For known authors: works, editions, kinds, teachers, influences, other IDs.
4. **Library of Congress.** Only `id.loc.gov`, one request per 3 seconds as its robots.txt asks.
   Ask by ID where Wikidata gives one. The main loc.gov search returned insurance reports.
5. **Open Library.** Its robots.txt closes the search to crawlers, so read the monthly files:
   authors 0.5 GB and works 2.9 GB (the 9.2 GB of editions isn't needed). Keep only lines of known
   authors. The download starts only when the owner runs it.
6. **CCEL.** One request per 10 seconds, each volume saved once. Rules below.

The fixed waits of steps 4 and 6 are not settings, as with oca.org.

### Quotations (step 6)

- Words in the text are the author's; words in a note or introduction are the editor's.
- A note that only names the source of a quotation made in the text counts as the author's.
- Bible references are left out: every book has hundreds, and they would bury the rest.
- All are `suggested` at first. They may come in as `imported` only after a person has checked
  100 picked at random and at least 95 were right.

CCEL covers older translations only. Modern writers get influence links from stated sources and
from links a person adds by hand.

## Review and decisions

Decisions go in `decisions.jsonl` like all others, and the review queues in the existing site:
suggested links, pairs of people, pairs of books, books with two kinds. A person can also add a
link, with its source. Decisions name records and facts by the permanent ids above, never by row numbers.

## Licensing and credit

Today's saint data set keeps a license and credit on each text, but not on facts. Here they are on
every piece of evidence, from the first import.

**source**: `name`, `url`, `license`, `license_url?`, `credit`, `terms_checked` (date), `may_release`:
`yes`, `no` or `unknown`

- **No import without them.** Evidence has the source's license and a complete credit line, such as
  the page and its authors. Both are required. Where no terms were found, `license` says exactly that.
- **Closed unless proven open.** A fact can be released only if at least one piece of its evidence
  comes from a source with `may_release = yes`, and only that evidence goes with it.
- When a source's terms change, its facts follow at the next build.
- We store facts, not words: no book text, no publisher's descriptions. For a quotation, we keep its
  place. Anything longer would be a text, with its own license, as for saints.

| Source | Terms | `may_release` at the start |
|---|---|---|
| OrthodoxWiki | GFDL and CC BY-SA 2.5, credit to page authors | `yes` |
| Wikidata | CC0 | `yes` |
| patristic.io | none found; its owner has to agree | `unknown` |
| Library of Congress | record distribution page claims copyright outside the US | `unknown` |
| Open Library, CCEL | not yet checked (the CCEL volume tried is marked public domain) | `unknown` |

Nothing from this section goes into `export` or `dataset` in this design, whatever the field says.
A release gets its own design.

## Risks to check first

- **More wiki pages may change saints.** The saint enrichment reads every crawled page, whatever its
  category, and matches by name, so new pages on non-saints could attach to the wrong one. Run it on a copy of the database before
  and after the new categories, and compare. Any changed saint must be explained.
- **Uneven coverage looks like importance.** Two authors hold over a third of the Wikidata items. The
  coverage report must show books per author and links per source.

## Done means

- Each crawler has an offline self-check, with a case that must match and one that must not.
- A second run with no changes in the sources changes nothing.
- For each source, 50 links picked at random are read against their source; at least 95% must
  be right before the next crawler starts.
- Importing into an empty database gives every record the id it had before.
- No evidence lacks a license or credit; the database refuses it, and a test proves that.
- The 25 questions pass as described under Topics.
- `stats` shows authors, works, links by type and source, and books without kind or topic.
- Both database schemas are updated. Postgres has no tests here, so that part stays unverified.

## Order of work

The first plan waits for the pilot. If the pilot fails, this shrinks to a reading list by topic, which
needs no influence links. Each step gets its own plan. **First plan:** ids, sources with licenses, the tables, steps 1
and 2, and the review queue for suggested links. That alone gives a checked graph of people. Then
step 3; then the topic list and the 25 questions together with step 4; then 5 and 6. The
visualization follows as a new design.

## Left to the builder

Table and column names, how Wikidata is asked for an author's works, the layout of the review
queues, and how downloads are kept on disk.
