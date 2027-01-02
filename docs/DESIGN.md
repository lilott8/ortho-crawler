# Design

The one design document: what this project is, how its parts fit, and what isn't done. *Why* it is
so is in the [decision records](#decision-records). How to use it is in the [README](../README.md),
and rules for changing the code are in [CLAUDE.md](../CLAUDE.md).

When something changes, edit this page. When a decision changes, add a record and mark the old one
"replaced by". Plans for work in progress don't belong here. Git has the earlier designs and
plans: `git log --diff-filter=D --name-only -- docs`.

## Purpose

An openly licensed, sourced record of the men and women who built the Orthodox Church, and of how
their lives, feasts, icons, books and ideas connect. That list is open-ended.

It should answer:

- Whose feast is today, which icons show them, and what did they write?
- Who taught Basil and Gregory of Nyssa, and what did their sister Macrina pass on?
- How did Origen's ideas reach Maximus the Confessor, and what changed on the way?
- Which books should I read about seeing into the spiritual realm?

What is hard to copy is checked, cited judgement. Names, dates and lives are public already.

**It fails, even if it runs, when** two people are joined who aren't one; a fact can't be traced to
its source; something is released without a license or credit; or an editor's remark counts as the
author's own words.

**Out of scope:** the graph view (its own design, once the data is sound), the text of books,
prices and covers, hymns, a general encyclopedia, and features for users to message each other.
Councils and sees as records of their own may come later.

## The parts

```
 OrthodoxWiki ──wiki──▶ pages, media ─┐
 Wikipedia, Wikidata,                 ├─▶ saint_claims ─▶ saints.* ─┐
 orthocal.info, oca.org ──────────────┘                             ├─ export ──▶ app catalog
 Met, Commons, WikiArt … ──license gate──▶ icons ───────────────────┤            (published/)
 patristic.io, Wikidata,                                            │
 libraries ─────────────────────────▶ source_record ────────────────┴─ dataset ─▶ data set
                                                  ▲                               (build/dataset)
                decisions.jsonl, dataset/*.jsonl ─┴─ curate (the local review site)
```

| Part | Holds | Can be rebuilt? |
|---|---|---|
| Working database (Postgres or SQLite) | what crawlers collected, and who said it | yes, by crawling again |
| `decisions.jsonl`, `dataset/*.jsonl` (git) | what people decided, permanent ids, topics, questions, where to read a work | **no** |
| App catalog (`export`) | approved saints and icons only | yes |
| Data set (`dataset`) | typed facts with evidence, rebuilt from scratch each time | yes |

Two outputs, two rules. The app gets what a person or the saint rule **approved**. The data set
releases only what is **confirmed** by a church, from sources whose terms are **settled**.

## Crawling

- Every request goes through one client and rate limiter. Importers are off by default, and can
  stop and go on.
- **A failed request may leave something out, but never removes what an earlier run found.**
- The wiki crawl compares revision ids, not times. Pages are soft-removed only once the API confirms
  they are gone.
- A source's robots.txt and rules bind us whatever its license: 10 seconds between requests for
  oca.org, 3 for the Library of Congress, files instead of the API for Open Library, and no use of
  Wikidata's query service.
- New crawlers write only to `source_record` ([0013](adr/0013-one-table-for-new-crawlers.md)).

## Saints in the working database

- Each source writes **claims**; a rule per field makes the served columns from them
  ([0001](adr/0001-claims-ledger.md)).
- The list of saints comes from Wikipedia's lists and from two church calendars
  ([0004](adr/0004-church-calendars.md)). Clear cases are approved by rule
  ([0007](adr/0007-decide-saints-by-wikidata-facts.md)).
- Names of one person are joined, undoably ([0005](adr/0005-join-names-automatically.md)).
- A feast day is one Gregorian date ([0006](adr/0006-one-gregorian-feast-date.md)).
- Lives are the sources' own words ([0008](adr/0008-lives-in-the-sources-words.md)).

## The data set

Tables are in [`dataset/schema.sql`](../dataset/schema.sql), allowed values in
[`lists.json`](../dataset/lists.json), and a description of every column in
[`fields.json`](../dataset/fields.json). Blank always means *unknown*, never *no*.

**Shared core.** Every statement is a `fact` with one or more rows of `evidence`, each with its
source, exact place, date read, license and credit ([0010](adr/0010-typed-facts-with-evidence.md),
[0012](adr/0012-license-on-evidence.md)).

| Status of a fact | Means |
|---|---|
| `suggested` | read out of text, or matched; hidden until accepted |
| `imported` | a source says so; nobody checked |
| `accepted` | a person checked it |
| `disputed` | sources disagree; shown as such |
| `rejected` | kept with a note, so an import can't bring it back |

**People.** One `person` record each, saint or not ([0011](adr/0011-one-record-per-person.md)).

| Sainthood | Needs | Released as a saint |
|---|---|---|
| `confirmed` | an Eastern Orthodox church keeps or glorified them | yes |
| `candidate` | only a list or an article | no |
| `not_a_saint` | checked, or never claimed | no; here for another reason, or not at all |

Somebody is included because they are **venerated**, **wrote** a known work, **shaped** the church
without writing (with a source saying so: this is how Macrina and the desert mothers come in), or
are **linked** directly to one of those, as Plato, Origen and Arius are. Ties of outsiders to
further outsiders aren't followed. A saint venerated only outside Eastern Orthodoxy doesn't count
as venerated here; Western saints from before the schism do.

**Around a person:** names, life events, roles, gender, veneration by church, links to others, texts.

**Feasts.** A calendar entry (`commemoration`) isn't a saint. One may name several people, an event or an
object. Whom it means is a fact of its own. `observance` says which church keeps it, on which day, as what.

**Links** run from who gave to who received, so a walk along them runs forward in time. Influence
(`influenced`, `taught`, `quoted_by`, `commented_on_by`), opposition, church ties and personal ties
are kept apart.

**Icons** have a `depicts` fact: a person or a feast, from approved icons only.

**Books** are works, not printings ([0015](adr/0015-books-are-works.md)), under our own topics
([0014](adr/0014-our-own-topics.md)).

**Ids** are permanent: `s` and `p` for people, `g` places, `w` works, `t` topics, six digits each
([0009](adr/0009-decisions-and-permanent-ids-in-git.md)).

**Dates** are EDTF, and what can't be written exactly is left out, not rounded: `1533-08-30`,
`0304~` (about), `03XX` (4th century), `[..0787]` (before), `[1169,1174]` (one of two),
`[0330..0333]` (between).

## Who is who

The surest match wins: a person's decision, then the same Wikidata id, then another shared id, then,
for books only, the same author and title. **A name alone never joins two people** from
`source_record`; it gives a lead for the review site. `dedupe` is the one place that joins by name,
and it needs more evidence than the name.

Everywhere: a missed match is safe, a wrong one isn't.

## Licensing

- Nothing is served without a verified license; the gate fails closed
  ([0002](adr/0002-license-gate-fails-closed.md)).
- Facts (names, dates) need no license to reach the app. Prose and images do.
- In the data set an unknown license is flagged, not hidden, and a release stops until each such
  source is settled ([0012](adr/0012-license-on-evidence.md)). Each source's terms are in
  [`dataset/sources.json`](../dataset/sources.json).
- Our own work is CC BY 4.0; texts keep their own licenses in a separate file.

This is a working policy, not legal advice.

## Review

One local site does every task a person has: approve, decide pairs, check, correct, settle sources,
run jobs ([0017](adr/0017-one-local-review-site.md)). A sign-off covers what was seen, so anything
that changes later returns to the list.

One person checks everything, so their time is the limit:

- **What next.** The front page groups the queues by what answering does for the release. Sources are
  checked before sign-off, because one that fails is switched off.
- **Without waiting.** One key an answer, saved in the background, with undo
  ([0019](adr/0019-answers-save-in-the-background.md)). Speed never comes from hiding evidence or
  answering for the person: an entry that names several people has no number keys, and only saints
  with little to read are signed off 20 at a time.
- **What the data says.** Insights shows who is important but unfinished, what the picture lacks and
  how often each source was found right. It is worked out when opened, never during a save.

## Not done

The phases of the people graph are built. What is left, as of 2027-01-01:

**Only the owner can do these**

1. Run `saints`, `calendar`, `wiki`, `enrich`, `people`, `books`, `dedupe` on the real database. The `owiki:`
   lines proposed in phase 3 must be in `decisions.jsonl` first, or some lives detach.
2. Settle orthocal.info and oca.org. **Without both there are no confirmed saints to release.** Then
   patristic.io, CCEL and, once used, Open Library.
3. Say what the 20 approved icons show, and go through approved saints without a feast day.
4. Check 50 ties and 50 works of each source: 48 must be right, or the source is switched off.
5. Work through the queues: OrthodoxWiki pages, people no id settles, and "Is this where to read it?".
6. Approve topics and suggestions. Approve the 25 questions, and write 10 held-out ones.
   Target: 20 of 25 answered.
7. Judge the [Origen pilot](../pilot/origen/README.md).
8. Optional: download Open Library's two files (3.4 GB). Give modern writers without a Wikidata item one.

**Waits for the pilot:** influence links, ideas passed between books, quotations
([0016](adr/0016-influence-waits-for-the-pilot.md)).

**Nobody has started**

- Calendars of more churches (Greek, Russian, Serbian, Romanian, Antiochian, Georgian), so feast
  days don't rest on two sources.
- Types of saint (martyr, hierarch …) read from titles, and members of groups: tables exist, no import fills them.
- Better icon sources: only 20 of 355 were good enough to approve.

**Known faults**

- Postgres has no tests.
- OrthodoxWiki's robots.txt asks for 10 seconds between requests in malformed lines; we send one a
  second. Ask them, or slow down.
- A record of the Library of Congress under two of our authors' ids would stop a run (`UNIQUE`).
- Nothing stops a release that lost a work of the last one; for saints something does.
- A save on the review site still rebuilds everything, some seconds. Nobody waits for it, but undo does.
- The review site learns of a run started in a terminal only when it is restarted. Until then, undo takes
  back a pair answer even if that run has joined the two.
- Rare: a birth or repose with several dates that only partly fit, some imported and two added by hand and left
  disputed. Picking one can turn both of yours into accepted without asking about each (`insights.disputes`).

## Decision records

| | Decision |
|---|---|
| [0001](adr/0001-claims-ledger.md) | Sources write claims; a rule per field picks what is served |
| [0002](adr/0002-license-gate-fails-closed.md) | The license gate fails closed; facts are exempt |
| [0003](adr/0003-icon-identity.md) | An icon is a source's address; no image matching |
| [0004](adr/0004-church-calendars.md) | Church calendars keep their own wording, and give facts only |
| [0005](adr/0005-join-names-automatically.md) | Names of one saint are joined automatically, undoably |
| [0006](adr/0006-one-gregorian-feast-date.md) | One Gregorian date per feast |
| [0007](adr/0007-decide-saints-by-wikidata-facts.md) | Clear cases are decided from Wikidata's facts |
| [0008](adr/0008-lives-in-the-sources-words.md) | Lives are the sources' own words |
| [0009](adr/0009-decisions-and-permanent-ids-in-git.md) | Decisions and permanent ids live in git |
| [0010](adr/0010-typed-facts-with-evidence.md) | The data set is typed facts with evidence, rebuilt each time |
| [0011](adr/0011-one-record-per-person.md) | One record per person, saint or not |
| [0012](adr/0012-license-on-evidence.md) | License and credit sit on evidence; unknown is flagged |
| [0013](adr/0013-one-table-for-new-crawlers.md) | New crawlers write to one table, and ids join people |
| [0014](adr/0014-our-own-topics.md) | Our own topics, measured by 25 questions |
| [0015](adr/0015-books-are-works.md) | A book is the work; which library may add what |
| [0016](adr/0016-influence-waits-for-the-pilot.md) | Influence waits for the Origen pilot |
| [0017](adr/0017-one-local-review-site.md) | One local review site; jobs run as processes |
| [0018](adr/0018-app-catalog-is-a-separate-export.md) | The app catalog is a separate, approved-only export |
| [0019](adr/0019-answers-save-in-the-background.md) | Answers save in the background; short saints are signed off in lists |
