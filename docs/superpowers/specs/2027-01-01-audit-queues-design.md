# Audit backend: what to do next, fast queues, and insights

Status: **approved 2027-01-01, revised the same day** after people graph phases 3 to 5, with the owner's answers.
Extends [ADR 0017](../../adr/0017-one-local-review-site.md). Folded into `docs/DESIGN.md` and deleted when built.

## Why

One person checks everything, so their time is the limit. The site should answer three questions:

1. What should I do next, and what does it get me?
2. Can I answer a hundred of these without waiting?
3. What does the data say when I look across it?

## What was measured (2027-01-01, after phase 5)

"Now" is a copy of the real database. "With people and books" is phase 5's test copy: those imports haven't run on the
real one yet.

| What | Now | With people and books |
|---|---|---|
| Rebuild after a save, then reading it all again | 2.7 s + 0.3 s | 4.2 s + 0.4 s |
| Opening one saint's page | not measured | 1.8 s; 0.007 s once an id lookup is kept |
| Questions that take one answer each | about 2,270 | about 3,350 |
| Confirmed saints signed off | 0 of 2,315 | 0 of 2,325 |
| Confirmed, no life, nothing disputed, at most 6 facts | 1,803 | 1,789 |
| Calendar entries without a saint | 1,586 | 1,576, 737 of them naming one person |
| Approved for the app, but only a candidate | 728 | 728, 561 of them automatically |
| Saints in several calendars without one shared day | not measured | 14 of 851 |

- **Mary, Peter, Paul and John the Baptist are candidates, so a release would leave them out.** Their feasts are
  events ("Beheading of St John the Baptist") that nobody has linked to them.
- Phases 3 to 5 gave each new kind of question its own page with Skip and Back. What they lack is speed and keys.

## The owner's decisions

- **Towards the first data set release**, in that order.
- **One question at a time, one key**, also where one answer is likely. Lists of 20 only for signing off short saints.
- **Insights:** important but unfinished, what the picture lacks, how reliable each source is; besides the app and the
  data set disagreeing, what rests on one source, and calendars that disagree. Ties found in lives are left out.

**It fails if** it makes wrong answers easy. Speed comes from less waiting and less clicking, never from hiding
evidence or answering for the person.

## Not included

Logins, hosting, a graph view, influence and quotations (they wait for the Origen pilot). Changes to ids, fact ids,
`dataset.digest`, or what counts as a saint. Rebuilding only what changed: saving in the background makes it unneeded.

## Approaches

1. **Make today's question pages instant (chosen).** Same pages, server and decisions file.
2. **A separate fast screen**, as first designed. Phases 3 to 5 have since built most of its questions as pages; it would be a second copy.
3. **A new app or database.** The decision layer would have to be built again before anything got better.

## Answering without waiting

- An answer goes into a waiting list and the next question appears at once. One save runs at a time and takes everything waiting.
- A refused save is split in halves until the bad answer is found. That one returns as the next question, with the reason; the rest are kept.
- If the site can't be reached, answers stay waiting and are tried again. The number waiting is always visible, and
  closing the page then asks first.
- `U` undoes the last answer: one still waiting is dropped, a saved one gets back what was decided before.
- Questions that an earlier answer settled are dropped from the list when the data is read again.
- Every answer has a key, written on its button: `A` yes, `R` no, `1` to `9` pick one, `J` skip, `K` back, `U` undo.

| Question | Keys |
|---|---|
| Tie, who wrote it, where to read it, topic | `A` right, `R` wrong |
| Is this book about this? | `A` mainly, `P` a part of it, `R` no |
| A book? One book or two? | `A` a book, `R` not a book, `S` same as…; `S` the same, `D` two |
| OrthodoxWiki page, person in a source | `1`–`9` that one, `O` another one, `N` new, `R` not a saint / leave out |
| Calendar entry | `1`–`3` that saint, `R` no saint of ours |
| **New: are these two one saint?** | `S` same, `D` different |
| **New: which of these is right?** | `1`–`9` that one, `L` leave it disputed |
| Saint, icon | `A` sign off, `R` reject (icon) |

### New questions

- **Pairs:** both sides with names, days, churches, dates and the start of the life, and why it is asked. `dedupe`'s unsure
  pairs, plus leads: a candidate and a saint a calendar has, with the same first name and day (about 27 now). Never two Wikidata ids, a decided
  pair, two names oca.org tells apart, or a group and one person.
- **Joining** changes the database once for all decided pairs, when "Join them now" is pressed. It runs the same `dedupe` as
  "Apply to the database", so it also joins names that are clearly one saint.
- **Disputes:** one question per saint and event. The one picked is accepted, the others rejected with a note naming it.
  One left disputed on purpose leaves the queue.
- **Likely saints for an entry:** a saint whose whole name is in the title, or who shares its day, first name and another word. Entries that
  could confirm a candidate come first, the most important candidate first. Titles naming several people get suggestions but no number keys.

## Signing off short saints in lists of 20

This changes "read the saint's page, then sign off", for confirmed saints with no life, nothing disputed and at most 6 facts.

- Each shows its name, kind and **every** fact with its source. Nothing is folded away.
- Untick what looks wrong: it stays unchecked, and opens afterwards as a normal walk. One button signs off the rest.
- The same `checked:` decision and digests, per saint. One that changed meanwhile is refused and the others are kept.
- Sorted by source and church, so that a page reads alike.

## Front page

The release banner, then queues in groups, by what answering does for the release:

| Group | Queues |
|---|---|
| 1. Blocks the release | sources without a license, saints that would disappear, decisions that match nothing |
| 2. Who is who | decided pairs to join, pairs, entries with a likely saint, people in other sources, OrthodoxWiki pages |
| 3. May be wrong | disputed, changed since checked, icons lost, changed or broken, ties and books to check per source |
| 4. Sign-off | short saints, saints with more to read, icons |
| 5. Books and topics | topics, which book is about what, where to read, books to settle, writers |
| 6. The app | undecided saints, no feast day, icons to decide, icons that don't say what they show |
| 7. Gaps | everything else |

- Groups 1 to 4 are open, 5 to 7 folded. No queue disappears. Checking sources comes before sign-off, because a source that fails is switched off.
- If people or books were never imported, group 1 says so: importing later would undo sign-offs.
- "Today: 64 answers", and with 20 answers of a kind, about how long the rest takes. Kept in the browser only.

## Insights

Findings first, each a number that opens exactly that many items; then today's charts.

| Finding | Says |
|---|---|
| **Important but unfinished** | The 50 saints and candidates with the most ties, mentions in others' lives, and books (at most 10 count), who are only candidates or lack a life or a feast day. Why, for each |
| **The app and the data set disagree** | Approved for the app, no Orthodox church known |
| **Rests on one source** | Confirmed saints lost if oca.org, or orthocal.info, were held back |
| **Calendars disagree** | In several, no day given by two |
| **What the picture lacks** | People per century; women among the writers; approved topics without a book; questions not answered yet |
| **How reliable each source is** | Facts you accepted and rejected, and disputed ones. A percentage only from 20 on. Rewordings and moved facts don't count as wrong |

They are worked out when the page is opened, never during a save.

## Done when

- Records, fact ids and digests are the same before and after the speed work. A saint's page opens in under 0.1 s.
- The next question appears without waiting for a save, for every kind.
- Tests cover: what was decided before comes back on undo, two Wikidata ids never joined through a chain, a deliberate dispute leaving the
  queue, a saint changed during a list of 20, each finding's number, every queue being in a group.
- The waiting list is tested with a refused answer among good ones, undo before, during and after saving, and the site
  stopped with answers waiting; the same is tried in the browser on copies.
- 20 entry suggestions and all pair leads are reported with how many look right. Under half, and the rule is tightened first.

## Risks

- **Fast keys invite careless answers.** Undo is one key, every answer stays in History, and a join can be separated again.
- **The pages have no automatic tests**, except the waiting list, where an answer could get lost. The rest is checked by clicking through, as now.
- **Postgres stays untested.** No SQL or schema change is planned.
