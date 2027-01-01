# Orthodox saints and authors graph: data set redesign

Status: **approved 2026-12-31.** Phase 1 is planned in `docs/superpowers/plans/2026-12-31-people-graph-core.md`.
Living copy with the drawings: https://claude.ai/artifact/3Tqeo8woyXUhXcVFLXZW5p

## Summary

The data set stops being a list of saints and becomes a sourced network of the people who built the Orthodox Church. Saints, teachers, writers and their opponents share one kind of record. Feasts, icons, books and ideas connect to them.

Three changes carry the redesign:

1. **One record per person, saint or not.** Being a saint becomes something the evidence says about a person, not a separate kind of record.
2. **One shared core.** Every fact, whether a feast day, an icon's subject or a teacher, has evidence, and every piece of evidence has a source, a credit and a license, even if that license is still unknown.
3. **One way in for new crawlers.** Each new source writes the same kind of row, so a new source no longer needs new tables in two databases.

Two findings shape the order of work:

- **No saint can be released on cleared sources today.** All 1,460 confirmed saints depend on orthocal.info or oca.org, and neither has given terms for its data. Without both, the count is 0.
- **Restructuring will never be cheaper.** No relationships, sign-offs or handmade places are recorded yet, and nothing has been published, so names and tables can still change freely.

The owner settled the five open decisions on December 31, 2026; they are listed near the end. Each phase still needs its own plan before anything is built.

## Purpose and scope

**Purpose, in one sentence:** an openly licensed, sourced record of the men and women who built the Orthodox Church, and of how their lives, feasts, icons, books and ideas connect.

That list is open-ended. A new kind of detail needs one typed table and an entry in the field descriptions; ids, evidence, licensing and review already work for it.

"Social network" here means the ties between these people: who taught, wrote to, opposed or succeeded whom. It does not mean features for users to follow or message each other.

**Why widen it.** The viability review found that a list of saints has no moat: names, dates and lives come from public sources, and a rival list has 2,954 saints. What is hard to copy is checked, cited judgement about how people and ideas connect.

**It should answer:**

- Who taught Basil and Gregory of Nyssa, and what did their sister Macrina pass on?
- How did Origen's ideas reach Maximus the Confessor, and what changed on the way?
- Which books should I read about seeing into the spiritual realm?
- Whose feast is today, which icons show them, and what did they write?

### Who belongs

A person is included for at least one of these reasons, and the reason is recorded:

1. **Venerated:** an Eastern Orthodox church keeps their feast or has glorified them.
2. **Wrote:** at least one known work, from the Church Fathers to modern Orthodox writers.
3. **Shaped the church without writing:** taught, founded, led or advised, with a cited source saying so.
4. **Directly linked outsider:** Plato, Origen or Arius, when tied to somebody above. Their own ties to further outsiders are not followed.

Rule 3 is new, and it matters most for women. Macrina and the desert mothers are known mainly through what others wrote down, so a rule based on authorship would miss many of them. Coverage reports count women and men separately, so a gap shows.

### Out of scope

- The graph view. It gets its own design once the data is sound.
- The text of books, prices, covers and shops.
- A saint finder, hymn texts or a general encyclopedia, which others already do.
- Councils and bishoprics as records of their own. They come later, in a separate design.

## Where the data stands today

The saint half has a sound structure and little checked content; the network half does not exist yet. Counts come from a test build on a copy of the working database, taken on the evening of December 31, 2026, while an oca.org import was still running.

| Area | Today | What it can't do |
| --- | --- | --- |
| Saints | 1,460 confirmed, 917 candidates | Hold anybody who isn't a saint |
| Feasts | 3,422 day entries from three calendars | Be released: no calendar has given terms |
| Life dates | 358 confirmed saints have any | Say what office somebody held |
| Relationships | Table exists, 0 rows | Record influence, letters, succession or opposition |
| Types of saint | Table exists, 0 rows | Nothing fills it |
| Icons | 351 passed the license check, 11 linked to a saint | Appear in the data set at all |
| Books | None | Everything |
| Checking | 8 facts accepted by a person | Support the word "curated" |

Two structures sit side by side, and only the second needs to change shape:

- **Working database** (`schema.sqlite.sql`, `schema.postgres.sql`): what crawlers collected. `saint_claims` records who said what about a saint. The app's catalog is exported from here.
- **Data set** (`dataset/schema.sql`): rebuilt from scratch in about 2 seconds from the database and `decisions.jsonl`. It holds typed facts with evidence, and is meant for release.

Three faults in the saint-only design get in the way:

- **License and credit exist only on texts.** A fact's evidence says where and when it was read, not on what terms.
- **Sources are only names.** Their terms live in the working database, and some are wrong. orthocal is marked MIT, which covers its code; oca.org is marked "facts only", which isn't a license.
- **Ids, decisions and sign-offs only know saints.** The code accepts ids that start with `s` and nothing else.

## Target data model

Every kind of record hangs off a person, directly or through a work or feast, and all of them share one core of facts and evidence.

*Diagram: Everything connects through one record per person (target data model · 8 kinds of record on one core)*

### Person

- **One table, `person`, replaces `saint`.** It keeps `kind` (person, group, angel). Groups and angels stay in it because calendars commemorate them.
- **Sainthood is a status:** `confirmed`, `candidate` or `not_a_saint`. It is still worked out from church evidence and can't be set by hand.
- **`included_for`** records which of the four rules brought somebody in.
- **`role`** is new: abbess, bishop, founder, deaconess, teacher, hymnographer, ruler, with a place and dates where known.
- **Gender** is a fact with evidence like any other, so coverage can be measured.

A person glorified next year keeps their id and links; only their status changes. With separate saint and author records, they would need a second id.

### Links between people and works

One `link` table holds every tie and replaces the empty `relationship` table. The arrow points from the one who gave to the one who received, so a walk along it runs forward in time.

| Group | Types | Counts as influence |
| --- | --- | --- |
| Influence | `influenced`, `taught`, `quoted_by`, `commented_on_by` | Yes |
| Opposition | `opposed_by` | Shown apart |
| Church ties | `baptized`, `ordained`, `succeeded_by` | No |
| Personal ties | `wrote_to`, `met`, `knew_of`, `companion`, `parent`, `spouse`, `sibling` | No |

- `met`, `companion`, `spouse` and `sibling` have no direction and are stored once.
- `about` (the idea passed on) and `reception` (`adopted`, `adapted`, `rejected`) are optional, and allowed only with a cited passage.
- A link resting only on an editor's remark never counts as influence.

### Feasts, icons and books

- **Feasts** keep today's structure: a calendar entry, who it is about, and which church keeps it on which day.
- **Icons** join the data set. Each keeps the `icon:` id already saved in people's apps. A new `depicts` fact points to a person or to a feast, since many icons show an event such as the Nativity.
- **Books** follow the approved [book graph design](https://github.com/lilott8/ortho-crawler/blob/main/docs/superpowers/specs/2026-12-31-book-graph-design.md): works, editions, authorship, kinds, topics and reading level. A book is the work, not a printing.

### The shared core

| Record | Change |
| --- | --- |
| `source` | New: name, address, license, credit, date the terms were checked, and `may_release` (`yes`, `no`, `unknown`) |
| `evidence` | Gains `license` and `attribution`, both always filled in, with unknown allowed, plus optional `grade` and `voice` (source, author or editor) |
| `fact` | Gains the status `suggested`: read out of text or matched, hidden until a person accepts it |

### Options considered

1. **One person record on a shared core (chosen).** Nobody exists twice, and every kind of fact gets evidence and review for free. It costs one rename across the builder and the review site.
2. **Separate saint and person records, joined by a pointer.** This is what the book graph design has. It needs no rename, but gives a saint who wrote two ids, two names and two sets of dates that can drift apart.
3. **A graph database or one generic table of statements.** It takes anything and checks nothing. At thousands of links, ordinary SQL can walk the graph.

## Crawlers and sources

Existing crawlers keep their tables; every new one writes to a single new table, `source_record`. Each row holds one fact as its source states it, with the exact place, the date read, the license and the credit. The data set builder matches rows to people and works, hands out ids and combines evidence, as it does for saints now.

That is one table to add to both database schemas, where giving people, books, topics and links their own tables would take more than a dozen in each. The typed tables live only in the data set, which is rebuilt every time and needs no migrations.

| Source | Change | What happens |
| --- | --- | --- |
| OrthodoxWiki crawl | Changes | Add Modern Writers (113 pages, 4 crawled), Texts (88, 8 crawled), Hymnographers (25, 12 crawled) and Church Fathers (46, all crawled) |
| Saints from Wikipedia and Wikidata | Changes | File names, feast days and descriptions that come from Wikidata under Wikidata, with its CC0 terms |
| OrthodoxWiki lives | Changes | Attach a page to a saint only by Wikidata id, a person's decision, or a page in a saint category |
| Life dates from Wikidata | Changes | Cover everybody with a Wikidata id, and add gender and offices held |
| orthocal and oca.org calendars | Stays | No change to the crawl; their terms need settling |
| Icons | Changes | Link to people and feasts; only 11 of 351 approved icons have a saint |
| patristic.io | New | 206 people and 317 cited ties, all `suggested` until checked in the text they cite |
| Wikidata works | New | Works, teachers and influences; expect about 1,000 real works from 1,908 items |
| Library of Congress | New | Author ids, subject headings and the classification tree, one request per 3 seconds |
| Open Library | New | Modern books, from its monthly files only, because its search is closed to crawlers |
| CCEL | New | Quotations in public-domain translations, one request per 10 seconds |
| More church calendars | New | Greek, Russian, Serbian, Romanian, Antiochian or Georgian, so feast days don't rest on two sources |

### Rules for every crawler

- It is off by default, can stop and resume, and sends every request through the shared rate limiter.
- A failed request may leave something out, but never removes what an earlier run found.
- Every row names a registered source and its credit. Where no license is found, it is stored as unknown and flagged for license review.
- Anything read out of prose starts as `suggested`.
- Before the next crawler starts, 50 of its links picked at random are checked, and 95% must be right.

### Matching

The surest match wins: a person's decision, then the same Wikidata id, then another shared id, then, for books only, the same author and title. A name alone never joins two people. Weaker matches go to the review queue.

## Licensing and release

Evidence from a source with `may_release = yes` can go out in any release, `no` never does, and `unknown` is flagged for the owner to decide. License and credit sit on the evidence because one fact can have several sources on different terms.

| Source | Terms known today | `may_release` at the start |
| --- | --- | --- |
| Wikidata | CC0 | `yes` |
| OrthodoxWiki | CC BY-SA 2.5 and GFDL, credit to page authors | `yes` |
| Wikipedia texts | CC BY-SA 4.0, credit per article | `yes` |
| orthocal.info | MIT for its code; its author hasn't answered about the data | `unknown` |
| oca.org | Texts all rights reserved; we take names and dates | `unknown` |
| patristic.io | None found | `unknown` |
| Library of Congress, Open Library, CCEL | Not settled | `unknown` |

### Collect first, clear later

A missing license never stops a fact from being collected, and doesn't hide it by itself. It puts a flag on the fact, so a person knows to look.

- **Flagged, not hidden.** Evidence with an unknown license is stored and used like any other, and carries a "license unknown" flag wherever it is reviewed.
- **A license queue** on the review site lists flagged sources first, with how many facts each one affects. Settling a source settles all its facts at once; icons and texts are settled one by one.
- **Showing it is a separate choice.** For each flagged source the owner picks show or hold. A public release waits until every flagged source in it has a choice, so nothing goes out or drops out unnoticed.
- **Shown while still unknown** means labeled so in the release. Our CC BY 4.0 license doesn't cover that evidence, because we can't license what isn't ours.
- **Each answer is a decision** in `decisions.jsonl`, with the terms, the date and who gave permission. A refusal is recorded too, so nobody asks twice.
- **Whole texts and images are different.** Without a license we keep the title, maker, address and credit, and fetch the work itself once it is cleared. That shows what exists without holding copies we may have no right to.
- **Access rules still apply.** A site whose robots.txt or terms forbid crawling isn't crawled, whatever its license.

### What the calendars decide

Confirmed saints were counted again with each calendar left out:

| Calendars counted | Confirmed saints |
| --- | --- |
| orthocal and oca.org | 1,460 |
| orthocal only | 1,231 |
| oca.org only | 346 |
| Neither | 0 |

Only 366 of the 1,460 have any fact from Wikidata. So permission from either calendar matters more to a release than any new crawler. The oca.org figure will rise as its import finishes.

**Before the first release,** the owner settles both calendars: cleared, shown with the flag, or held. Holding both leaves no confirmed saints to release.

The app's catalog already carries feast days that can come from these calendars. They stay and get the same flag; if permission is refused, they come out.

### Texts and icons

Texts keep their own license and stay in a separate file. Icons keep today's per-image license check, which holds back anything unclear for review. No book text is stored: for a quotation, only its place.

These rules are a working policy, not legal advice. Whether dates taken from a calendar need permission at all is worth a lawyer's answer before release.

## Migration

The restructure changes the shape of the data set and none of its content: the same saints, ids and facts must come out before and after.

### What must not change

- Every `s000001` id and every fact id, such as `name:s000001:Amos`.
- The `saint:` and `icon:` ids saved in people's apps, and the app's exported catalog.
- Every line of `decisions.jsonl`.
- `dataset.digest` for every existing fact, because future sign-offs depend on it.

### Ids

- **Saints keep their `s` ids.** People who aren't saints get `p000001`, from the same committed file, so nobody can be given two. The letter says how somebody arrived, not what they are.
- **Places move from `p` to `g000001`.** The code already reserves `p` plus six digits for handmade places, which would collide with people. No place uses it yet. Imported places keep their Wikidata id, because some fact ids contain it.
- Works, editions and topics get `w`, `e` and `t`, as in the book graph design.

### Steps

1. Save the ids, fact ids, digests and app export of a build as the reference.
2. Add `source`, the new evidence fields and the `suggested` status.
3. Rename `saint` to `person`, in tables and columns, and split sainthood from inclusion. The digest must ignore the new column name as it ignores the old one.
4. Replace `relationship` with `link`, and widen the id checks from `s` to `s` or `p`.
5. Compare with the reference. Any difference stops the change.

### What this replaces in the book graph design

| Approved there | Here | Why |
| --- | --- | --- |
| A person record points to a saint record | One record for both | Nobody exists twice |
| `person_ids.jsonl` | The existing id file, extended | One file can't hand out two ids for one person |
| Separate tables for books and people in the working database | One `source_record` table there; typed tables in the data set | One table in two schemas, not a dozen |
| `contact` covers met, wrote to, baptized and succeeded | A type for each | These ties are the network |
| `link: taught` beside `relationship: teacher` | One `link` table | The same fact would be stored twice |
| People enter by writing, or by a link to a writer | Also by shaping the church, with a source | Macrina and others like her |

Two rules there also change. Evidence without a known license was to be refused; it is now stored and flagged for review. And a source marked `unknown` could never be released; now the owner chooses.

Everything else in that design stands, including topics, the 25 test questions, editions and the crawler order.

## Order of work

Phase 1 comes before everything else, and influence links wait for the Origen pilot to show they are worth their cost.

*Diagram: The shared core comes first, and the pilot decides how far the graph goes (order of work · 5 phases, the pilot and the release)*

The pilot and the permission requests are work by hand, so both can go on while phase 1 is built. Each phase gets its own plan and ends only when its check passes:

| Phase | Delivers | Done when |
| --- | --- | --- |
| 1. Shared core | Sources, licensed evidence, one person record, `link`, `source_record` | Ids, fact ids, digests and app export match the reference; tests prove that evidence without a license is always flagged, and that a release stops while a flagged source has no choice |
| 2. Icons and saint gaps | Icons in the data set; fixes for the 206 approved saints without a feast day, and for Nektarios of Aegina | Every approved icon names a person or feast, or is marked as showing none; the 206 are counted again and explained |
| 3. People and links | Non-saint people, roles, and ties from three sources | 95% of 50 random links per source are right; no saint changed without an explanation |
| 4. Books and topics | Works, 100 to 200 topics, library headings | 20 of the 25 test questions find a right topic and an expected book |
| 5. Modern books and quotations | Open Library and CCEL | 95 of 100 random quotations are right |

A first release can be the checked saints alone. It doesn't need phases 3 to 5.

If the pilot fails, phase 3 keeps people, roles and family ties, and drops influence. Phase 4 becomes a reading list by topic, and phase 5 loses its quotations.

## Risks

- **Checking is the real cost.** Crawlers can fill the graph, but only a person can accept a link. The pilot times each decision; that time multiplied by thousands of links is the price of the whole idea.
- **The network may be thin.** For 2,166 saints with Wikidata ids, Wikidata has "influenced by" for 9 and a teacher for 138. OrthodoxWiki's page links join only 123 released saints to each other.
- **A rival covers the early centuries.** [patristic.io](https://patristic.io/about) already maps who knew whom up to AD 750. The opening is which idea passed, through which book, and everything after 750.
- **Uneven coverage looks like importance.** Two authors hold over a third of Wikidata's works. Reports must show works per author, links per source, and women and men apart.
- **More wiki pages could change saints.** Saint lives are matched from every crawled page by name. Run the wider crawl on a copy first and explain every saint that changed.
- **A wrong join is worse than a missed one.** More people with shared names means more chances for it.
- **Saving on the review site may slow down.** Each save rebuilds the whole data set, about 2 seconds for 20,000 records now. Rebuild only the affected people if it passes 5 seconds.
- **Postgres has no tests here.** The one new table is small, but that side stays unverified.

## Decisions made

The owner decided these on December 31, 2026:

| Question | Decision |
| --- | --- |
| Purpose | The sentence under Purpose and scope stands; its list of details is open-ended |
| Saint and person records | One record per person |
| People who wrote nothing and aren't venerated | Included when a cited source shows they shaped the church |
| Asking orthocal's author and oca.org for permission | The owner does this |
| License for our own work | CC BY 4.0; texts keep their own licenses |
| Material without a known license | Collected and flagged for license review; showing it is a separate choice |
| Place ids | `g000001`, so that `p` belongs to people alone |

## Sources

- [Book graph design](https://github.com/lilott8/ortho-crawler/blob/main/docs/superpowers/specs/2026-12-31-book-graph-design.md), approved December 31, 2026
- [Note on the data set's structure](https://github.com/lilott8/ortho-crawler/blob/main/docs/superpowers/specs/2026-12-31-dataset-structure-note.md)
- [Saint data set design](https://github.com/lilott8/ortho-crawler/blob/main/docs/superpowers/specs/2026-12-30-saint-dataset-design.md), approved December 30, 2026
- Origen pilot design and saint comparison report, on the local branch `worktree-compare-saints`, not yet committed
- Viability review, in the "Project viability assessment" session
- Confirmed-saint counts, measured for this document on a copy of the working database
