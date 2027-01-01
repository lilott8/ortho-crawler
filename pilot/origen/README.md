# Pilot: how Origen's ideas reached Maximus

Status: **approved 2026-12-31.** The first idea is drafted and waits for the owner's review (see the end).

A small test of the graph in [`docs/DESIGN.md`](../../docs/DESIGN.md), run by hand. "The book design" below is
the first design for books, since merged into it. What follows from the result is in
[ADR 0016](../../docs/adr/0016-influence-waits-for-the-pilot.md).

## Why

The book design builds six crawlers before anybody can ask the graph a real question. This asks
one first, by hand, to learn whether the answer is worth having and what each link costs to check.

**The question:** *How did Origen's ideas reach Maximus the Confessor, and what changed on the way?*

It is a hard case on purpose: three centuries of steps, people who aren't saints, ideas that were
taken up, altered and condemned.

## What exists already (checked 2026-12-31)

patristic.io is both a source and the nearest rival: 206 people, 317 cited relationships, with a
timeline, network, map, bishops and councils, for AD 30 to 750.

- Of 29 people I listed for this question, it has 25. Missing: Macrina the Elder, Theophilus of
  Alexandria, Nemesius, Diadochus. Of the 25, 15 are saints in our database; Origen, Evagrius and
  8 others are not.
- It has 34 relationships among those 25.
- Following only teaching and citing, it does lead from Origen to Maximus:
  Origen → Basil → Evagrius → John Climacus → Maximus.
- **That chain doesn't answer the question.** Basil → Evagrius rests on Basil ordaining him a
  reader. Climacus → Maximus cites only a modern handbook, and its own note says "direct quotation is
  not formal". No step says which idea was passed on.
- It has nothing between Gregory of Nazianzus and Maximus, though Maximus' *Ambigua* largely
  explains difficult passages of Gregory.

So "who knew whom" is taken. **Which idea passed, through which book, and what became of it** is not,
as far as we found; nor is anything after 750.

## Approaches

1. **By hand, in one file (recommended).** The book design's records as lines in a file, a script that
   checks them, one page that shows the answer. No database, crawler or review site. If it works, the
   lines are imported as they are; if not, little is lost.
2. **The book design's first plan, then this question.** Nothing is done twice, but tables, two imports
   and a review queue come before we know the answer is worth it. It also widens the wiki crawl,
   which can change existing saints.
3. **A written essay with footnotes.** Fastest, but wouldn't show whether a *graph* can answer.

## Scope

- **Three ideas**, each a topic in the book design's sense:
  - the soul's pre-existence and fall
  - the restoration of all things (*apokatastasis*)
  - the stages of the spiritual life, ending in contemplation of God (*theoria*)
- **At most 30 people and 15 works.** Likely works: *On First Principles*, the *Philocalia* of Origen,
  Gregory of Nazianzus' *Orations*, Gregory of Nyssa's *On the Soul and the Resurrection*, Evagrius'
  *Praktikos* and *Kephalaia Gnostika*, Cassian's *Conferences*, the *Ladder*, the *Ambigua*.
- **At most 75 links**, starting from the 34 above as leads.
- The condemnations of 543 and 553 enter as **works** (the texts of the anathemas), so no new kind
  of record is needed for councils yet.

The lists of people and works come from general knowledge. The first step is to check them.

**Not included:** crawlers, database tables, the review site, a general graph view, councils and
bishoprics as records, anything after Maximus, publishing.

## Two additions to the book design

Both are on `link`, both optional, and only allowed with a passage as evidence:

- **`about`**: the topic that was passed on.
- **`reception`**: `adopted`, `adapted` or `rejected`, by the one who received it.

Without them the graph can't tell Evagrius, who carried an idea on, from Maximus, who used its
language to refute it. The topic joins the fact's id (`link:w000001:quoted_by:w000009:t000003`), since
one book can take one idea from another and reject a second. `opposed_by` stays, for opposing a person.

## Evidence

- **Every counted link cites a place in an ancient text.** A modern scholar may support it, never
  carry it alone.
- patristic.io gives leads only. Each is checked in the ancient text it cites and then recorded from
  there, so the pilot doesn't rest on a source whose terms we don't know.
- I draft links as `suggested`. **Only you can make one `accepted`, after seeing the passage.** I can
  get a citation wrong, and a made-up one would look just like a real one.
- A review sheet shows each passage beside its claim. Only the place is stored, plus a passage's
  first and last words, so that the sheet can find it again.
- Older translations of many of these works are in the public domain. Maximus and Evagrius may
  need modern, copyrighted ones, so some books may have to be borrowed or bought. A link whose passage
  nobody could see stays `suggested` and isn't counted.

## Steps

1. Check the lists. For each work, find a text we may read. **Stop here and report** if Maximus or
   Evagrius can't be read: the pilot would then need another question.
2. Do one idea end to end: the soul's pre-existence, about 20 links. You review them; we note the time.
3. If at least half hold up, do the other two.
4. Draw the answer as one page: each idea as a path through time, adopted, adapted and rejected told
   apart, every step opening its passage.
5. Judge it.

## It passes if

- For each idea there is a path from Origen to Maximus in which every step is `accepted`, or the page shows
  exactly where the trail breaks. An honest gap counts; a guessed step doesn't.
- At least 10 accepted links aren't in patristic.io, Gregory → Maximus among them if it holds.
- You, and one reader who knows the Fathers and didn't help, learn something from the page that
  neither Wikipedia nor patristic.io told you.
- We know how long one link takes to check. That number, times thousands, is the real price of the
  big picture.

**It fails if** fewer than half of the suggested links hold up, the outside reader shrugs, or checking
is work you don't want to go on doing. Then the saint data stays as the app's feed, and the book
design shrinks to a reading list by topic, which doesn't depend on influence.

## If it passes

- The lines become the first import of the book design, which goes on with its first plan.
- The next circle is Maximus → Symeon the New Theologian → Gregory Palamas → the *Philokalia*. That
  lies mostly after 750, where patristic.io stops.
- Councils and bishoprics, needed to show how the church itself grew, get a design of their own.

## Left to the builder

The file's layout, the checking script, and how the page looks. Ids are only handed out for good when
the lines are imported; until then they are marked as temporary.

## Step 1 result (2026-12-31): go, with one book to get

"Seen" means I opened the text and found a passage on the idea. Nothing here is an accepted link yet.

| Work | Where it can be read | State |
|---|---|---|
| Origen, *On First Principles* | New Advent 0412 (public-domain translation) | seen: I.6 "the end is always like the beginning"; II.8, the soul named from cooling |
| *Philocalia* of Origen | tertullian.org (1911, out of copyright) | opened |
| Gregory of Nyssa, *On the Soul and the Resurrection* | New Advent 2915 | seen: God "all in all" |
| Gregory of Nyssa, *On the Making of Man* (**added**) | New Advent 2914 | seen: ch. 28 argues against souls existing before bodies |
| Gregory of Nazianzus, *Orations* | New Advent 3102, a selection | *Oration 14*, which *Ambiguum* 7 is said to answer, still to be found |
| Evagrius, *Praktikos*, *Gnostikos* | ldysinger.com | opened; *Gnostikos* is marked public domain |
| Evagrius, *Kephalaia Gnostika* | ldysinger.com; 524-page PDF on the site of its publisher, SBL Press | seen: III.22, the "first movement" away from unity |
| Cassian, *Conferences* | New Advent 3508 | opened (Conference 10) |
| Palladius, *Lausiac History* | tertullian.org (1918, out of copyright) | opened |
| Justinian's anathemas (543) and the fifteen of 553 | New Advent 3812, CCEL (NPNF 2-14) | seen: pre-existence and restoration, both condemned |
| John Climacus, *Ladder* | 1959 translation, loan from archive.org | not opened |
| **Maximus, *Ambigua*** | **No free English text found.** Full translation: Constas, 2014, 2 volumes. The loan copy on archive.org is French | **to buy or borrow** |

- **The first idea can be drafted now** up to 553. Only its last step, Maximus' own answer, waits for the book.
- **Cheaper option for Maximus:** *On the Cosmic Mystery of Jesus Christ* (Blowers and Wilken, SVS Press), a
  paperback with selections from the *Ambigua*. I believe *Ambiguum* 7 is among them, but the publisher's
  page doesn't list the contents: check before buying.
- **Still unchecked:** the list of people beyond patristic.io's 25, and the works marked only "opened".
- **Evagrius' text has two Syriac versions**, and the shorter one was toned down. Links use the longer, and
  say so.
- **Latin Origen is not quite Origen.** *On First Principles* survives whole only in Rufinus' Latin, and he says
  he changed it. Links from it need a note.
- The fifteen anathemas don't name Evagrius in the text I searched, so a link from him to them would need its own evidence.

## Step 2, first idea drafted (2026-12-31): waiting for review

25 links on the soul's pre-existence are in `pilot/origen/records.jsonl`: 21 with passages, all `suggested`,
and 4 into Maximus that wait for the book. `python3 pilot/origen/sheet.py build/origen/texts` checks them and
builds the review sheet, `build/origen/review.html`, which also times each decision.

- **How openly a text points to its source is recorded** (`basis`): it names them, describes the view, or is only
  similar. Many Fathers argue against this view without naming anybody, so a passage alone rarely proves a source.
- Links that only show who taught whom carry no idea. They don't count as a step of the idea's path.
- Sherwood's introduction to the *Four Centuries on Charity* (1955, archive.org) points to *Ambiguum* 7
  (PG 91, 1100D-1101B) and 42 (1321D-1341) for Maximus on pre-existence.
