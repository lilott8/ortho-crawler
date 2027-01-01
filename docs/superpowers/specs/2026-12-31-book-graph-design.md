# Books, authors and influence as a graph

Status: **awaiting approval.** Nothing here is built.

**Why:** to trace how Orthodox thought passed from writer to writer and from book to book, with
the saints already collected as part of the same graph. (The purpose is our reading of the
request, not yet confirmed.) The crawlers come first; the picture of the graph comes after the
data is sound, as its own design.

It should be able to answer:

- Who did Maximus the Confessor draw on, and who drew on him?
- Which books on fasting do we know, by whom, and from which century?
- Which books quote *On the Incarnation*, and where?

## Decided with the owner

- Books and authors join this project. Crawlers first, visualization later.
- Books are grouped two ways: in a taxonomy, and by topic.
- Influences are edges. Both stated ones and quotations count, and each is labeled by type.
- A separate book section in the same database, and the six sources below, in that order.

## Goals, non-goals, and what would make it a failure

**Goals:** every edge says where it comes from; an author who is a saint is the same person in
both places; every crawler is useful without the later ones.

**Not included:** the graph view; the text of books; prices, covers and shops; publishing any of
it (see Licenses); a complete bibliography of editions.

**Failure even if it runs:**

- An edge nobody can check, because it has no source or place.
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

## Records

`?` marks an optional field; blank means unknown, never "no".

- **person**: `name`, `wikidata?`, `saint?`, `born?`, `died?`, `why` (what brought them in). Not every
  person wrote: a teacher may be known only through a pupil. An author is a person with a work.
- **person_name**: `person`, `text`, `language?`
- **work**: `title`, `wikidata?`, `original_title?`, `language?`, `written?`
- **edition**: `work`, `title`, `language?`, `translator?`, `year?`
- **authorship**: `work`, `person`, `role`: `author`, `attributed` (the Areopagite's books), or
  `compiler`. Anonymous works have none and are still kept.
- **external_id**: `person` or `work`, `scheme`, `value` (Library of Congress, Open Library,
  CCEL, patristic.io)
- **topic**: `scheme` (`heading` or `class`), `code`, `label`; **topic_parent**: `topic`, `parent`
- **work_topic**: `work`, `topic`
- **work_kind**: `work`, `kind`: `homily`, `commentary`, `letter`, `treatise`, `rule`, `hymn`,
  `liturgical`, `life`, `sayings`, `poem`, `history`, `catechesis`, `other`. One is shown; if
  sources differ, a person picks.
- **link**: an edge, described next

Every fact carries its source, the place in that source, and when it was read. Two sources saying
the same thing are two pieces of evidence for one fact, never two edges.

### Links

An end is a person or a work. **The arrow always points from the one who gave to the one who
received**, whatever way round the source puts it, so one walk follows influence through time.
`contact` has no direction.

| Type | Example | Influence? |
|---|---|---|
| `influenced` | Plato → Origen | yes |
| `taught` | Polycarp → Irenaeus | yes |
| `quoted_by` | *On the Incarnation* → a later homily | yes |
| `commented_on_by` | a work → a commentary on it | yes |
| `opposed_by` | Arius → Athanasius | shown apart |
| `contact` | met, wrote to, knew of, baptized, succeeded in office | no |

Each link also has:

- `grade`: `documented`, `tradition` or `disputed`
- `voice`: `source` (a reference work says so), `author` (in the author's own text) or `editor`.
  **Editor links are kept but never count as influence.**
- `status`: `suggested`, `accepted` or `rejected`. Only accepted ones are in the graph.
  Links from patristic.io and Wikidata start as `accepted`, because someone stated them as such;
  those graded `disputed`, and everything we read out of text, start as `suggested`. A person's
  decision always wins and survives a new import.

A quotation between books also connects their authors. That is worked out when asked, not stored.

patristic.io maps as: `taught_by` and `taught` (63) to `taught`; `cited` (52) to `quoted_by`
between people; `opposed` (52) to `opposed_by`; the other 150 to `contact`. The builder must
check the direction of each type against its citations before the first import.

## Taxonomy and topics

Three separate questions, so three separate fields:

- **Where does it stand?** The Library of Congress classification, a tree: Christianity → Early
  Christian literature, Fathers of the Church → Individual authors.
- **What is it about?** Library of Congress subject headings, any number, each with its broader
  headings: Hesychasm → Mysticism, Orthodox Eastern Church.
- **What sort of writing is it?** `work_kind`, from Wikidata, then reviewed.

Open Library's subjects count only when their text is exactly a Library of Congress heading. The
rest are kept as unmatched, to see what is being lost, and not shown.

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
2. **patristic.io.** Two files. Its citations become the place of each link.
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
- All are `suggested` at first. They may be accepted automatically only after a person has checked
  100 picked at random and at least 95 were right.

CCEL covers older translations only. Modern writers get influence links from stated sources and
from links a person adds by hand.

## Review and decisions

Decisions go in `decisions.jsonl` like all others, and the review queues in the existing site:
suggested links, pairs of people, pairs of books, books with two kinds. A person can also add a
link, with its source. Keys are built from Wikidata IDs, or from a hash of the author and title
where there is none, and never from row numbers. Once used, how they are made never changes.

## Licenses

Only facts are stored: names, titles, dates, IDs, topics, links and where each is stated. For a
quotation, that is the place, not the words.

**Nothing from this section is released** by `export` or `dataset` in this design. Before it could be:

- patristic.io: no reuse terms found. Its owner has to agree.
- Library of Congress: its record distribution page claims copyright outside the US.
- Open Library and CCEL: terms not yet checked.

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
- `stats` shows authors, works, links by type and source, and books without kind or topic.
- Both database schemas are updated. Postgres has no tests here, so that part stays unverified.

## Order of work

Each step gets its own plan. **First plan:** the tables, step 1 and step 2, and the review queue
for suggested links. That alone gives a checked graph of people. Then steps 3, 4, 5 and 6, and
then the visualization as a new design.

## Left to the builder

Table and column names, how Wikidata is asked for an author's works, the layout of the review
queues, and how downloads are kept on disk.
