# Note: how the data set's structure has to change

Status: **a note, not a design.** The owner made this the next top priority on 2026-12-31. It needs
its own design and approval before anything is built.

## Why now

The data set was designed on 2026-12-30 as a set of saints. It is becoming a graph of people, books
and ideas, of which saints are one part. The book design (`2026-12-31-book-graph-design.md`) already
needs things the saint data set lacks. Building books first would leave two structures, and the saint
facts still couldn't be released.

## What has to change

**1. License and credit move onto evidence.** Today only a text has them. A fact has none, and its
evidence says only where and when it was read.

| Level | Should hold |
|---|---|
| Source | its terms, where they are stated, when we checked, and whether we may release: `yes`, `no`, `unknown` |
| Evidence | the license and exact credit for this fact from this source |
| Fact | nothing: whether it may be released is worked out from its evidence |
| Text | its own license and credit, as today |

Not on the fact, because one fact can have several sources with different terms. If one source says
no, the fact stays as long as a cleared one also supports it, and only that evidence is released.

**2. Sources become records.** Today a source is a name written in each piece of evidence, and its
license is known only to the working database. The data set needs the sources themselves.

**3. One shared core, several kinds of record.** `source`, `fact`, `evidence`, permanent ids and
decisions should serve saints, people, books and topics alike. Today `fact_key`, `saint_ids.py` and
the decision keys know only saints.

## What we know today

Licenses as the working database has them:

| Source | Recorded license | Problem |
|---|---|---|
| orthocal, both traditions | MIT | That is the license of its **code**. Its author hasn't answered about the data |
| oca.org | "facts only" | Not a license. Its texts are all rights reserved; we take titles and dates |
| wikipedia | UNVERIFIED | Also holds names, feast days and descriptions that really come from Wikidata |
| wikidata | CC0 | None. Used only for birth and repose so far |
| orthodoxwiki | CC BY-SA 2.5 | None. Also under the GFDL |

So the first job is to label Wikidata's facts as Wikidata's. Otherwise they get the wrong terms.

## What must not change

- Any `s000001` id, any fact id, and the ids saved in people's apps.
- What people have checked. A sign-off is tied to `dataset.digest`, which leaves evidence out, so new
  fields on evidence should be safe. A test has to prove it. New fields on a *fact* would not be safe.
- Every decision in `decisions.jsonl`.

## Open questions for the design

1. What is the data set now, in one sentence, and who is it for? The name and the release rule
   ("only confirmed saints") both assume saints.
2. Is a saint a kind of person, or a separate record that a person points to? The book design points,
   because every saint id must stay. Groups and angels are saints but not people.
3. Is it one release, or saints and books apart?
4. Which license do we give our own work: the choices, the joins and the topic list?
5. How many confirmed saints would be left if only cleared sources counted? Count this first. If
   orthocal and oca.org can't be used, most feast days may have no other source.

## Order

1. This note becomes a design, is approved and is built.
2. The book graph's first plan, on the same core, if the Origen pilot passes. The pilot runs by hand
   in a file of its own, so it doesn't wait for this.

Saint data quality (206 approved saints without a feast day, Nectarius missing from the app) waits
behind this, unless the owner says otherwise.
