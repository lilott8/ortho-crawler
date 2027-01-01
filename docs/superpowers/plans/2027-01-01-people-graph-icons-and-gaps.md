# People graph, phase 2: icons and saint gaps. Implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Approved icons join the data set with who or what they show, every approved saint without a feast day gets one or a reason, and Nektarios of Aegina gets in.

**Architecture:** Icons become records with one new fact, `depicts`, built from the decisions people already make on the site. Feast days stated in Wikipedia and OrthodoxWiki articles are kept as claims nobody serves, offered on the site, and become real only when a person accepts them as an ordinary `feast:` decision. One config list adds saints that no Wikipedia list names.

**Tech Stack:** Python 3 (asyncio), SQLite, plain HTML and JavaScript. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-31-people-graph-design.md`

## What the data says (live database, 2027-01-01, read only)

- 1,198 saints are approved for the app. **179** have no feast day, down from 206: the finished oca.org import filled the rest.
- For 28 of the 179, a text we already hold has a date near a word like "feast" or "commemorated". About 24 are right. The wrong ones show what to refuse: a Liturgy on Christmas Day before a death on December 29, a Feast of the Cross, a translation kept in Palermo, a movable Sunday.
- Our stored lives lack most of these sentences, because `saint_story.tell` drops them on purpose. So they must be read from the whole article during an import. Wikipedia articles are stored shortened, so the next import should find more than 28.
- Some of the 179 aren't missing anything: "Jesus", "Holy Spirit in Christianity", "Cappadocian Fathers". Others are kept on movable days, or only by churches whose calendars we don't read yet.
- 355 icons are stored: 351 pass the license gate, but only **20 are approved** by a person, 324 are rejected and 11 undecided. None of the 20 names a saint. So naming them is minutes of work, not a matching problem.
- Nektarios has a Wikipedia article ("Nectarios of Aegina", Q741240) and a full OrthodoxWiki page, but none of the seven lists we read links to him.

## Global Constraints

- Ids and digests stay as they are: `saint:`, `icon:`, `s`/`p`/`g`/`c-` ids, existing fact ids, and what `icon_facts` covers.
- The app's export stays the same except for saints and feast days a person adds.
- Nothing read out of prose is released or exported until a person accepts it.
- Both database backends stay in step. Nothing here needs a schema change in either.
- Say Julian and Gregorian, never "old" and "new" calendar.
- Never write to the live database, `decisions.jsonl`, `dataset/saint_ids.jsonl` or `published/` while building. Work on copies.
- Every outbound request goes through `http_client.Http`.

## Review Focus

1. An icon shows somebody who isn't released, such as Christ: the icon still goes out, without a link that leads nowhere (Task 1).
2. A day is stated for somebody else in the article, or for a translation, a birth or a movable feast: it is never accepted by itself, and the sentence is shown (Task 3).
3. A day stated in the Julian calendar ("September 24 / October 7"): the Gregorian-calendar date is offered, not both (Task 3).
4. An article that can't be fetched: what was read before stays (Task 3).
5. A saint is joined to another, or a calendar entry an icon points to goes away: the icon follows the join, or the lost link is reported (Task 1).

## Files

| File | Change |
|---|---|
| `dataset/schema.sql`, `fields.json`, `sources.json`, `dataset.py` | `icon` and `depicts`; the two museums' and search sites' terms |
| `dataset_build.py`, `dataset_release.py` | builds and releases them |
| `curation.py` | icon decisions gain `feasts` and `nobody`; new `nofeast:` decision |
| `audit.py`, `audit.html` | choosing feasts for icons; the feast day queue |
| `feast_text.py` (new) | reads stated feast days out of an article |
| `saint_sources.py`, `saint_intake.py`, `saint_ledger.py` | keep them as claims; extra articles |
| `config.py`, `scraper.conf`, `lilott8.conf`, `runners.py` | `saints.extra_articles` |

Run after every task: each `test_*.py` and `orthocal.py`, in parallel, and the before/after comparison in `build/reference` (`2382 people, 11651 facts, 1218 app entries`, `SAME`). Task 1 must teach `reference.py` to leave out `icon` and `depicts`; never replace `before.json`.

---

### Task 1: Icons in the data set

**Interfaces — produces:**
- `build(saints, claims, bios, decisions, known, icons=())`, `icons` as `Storage.audit_icons()` gives them
- record `icon`: `id` (`icon:<hash>`, as in the app), `name`, `title`, `license`, `attribution`, `url` (the page to credit), `image` (address of the picture), `source`
- fact `depicts`: `icon` and either `person` or `commemoration`; id `depicts:<icon id>:<person or entry id>`
- icon decisions: `saints` as now; optional `feasts` (entry ids, `c-…`); optional `nobody: true`, which excludes the other two

- [ ] **Step 1: Failing tests.** `test_curation.py`: `nobody` together with a saint or feast is refused; a feast that isn't `c-` and 12 hex digits is refused; the 20 approved lines of today still load. `test_dataset_build.py`, with four icons:

```python
icons = [icon("u1", "approved"), icon("u2", "approved"), icon("u3", "approved"), icon("u4", "quarantined")]
# u1 shows Nicholas and the Nativity; u2 is undecided; u3 shows nobody; u4 is held by the license gate
assert [r["id"] for r in records("icon")] == [key("u1"), key("u3")]
assert {fact_key(f) for f in records("depicts")} == {
    f"depicts:{key('u1')}:{nicholas}", f"depicts:{key('u1')}:{nativity}"}
```

  Also: a saint joined to another moves the icon's fact to the main id; a feast that matches no entry is in `report["unused"]`. `test_dataset_release.py`: an icon of somebody who isn't released goes out without `depicts`; holding the icon's source takes the icon out; holding the calendar behind its feast takes only the link out.
- [ ] **Step 2: Run them.** Expected: FAIL, `unexpected keyword argument 'icons'`.
- [ ] **Step 3: Implement.** `depicts` has two nullable columns with `CHECK ((person IS NULL) != (commemoration IS NULL))`; `fact_key` skips the empty one. Evidence is the decision. Register `met_api` and `openverse` in `sources.json` under those names, `may_release: yes`, terms "Each image has its own license, checked one by one". Pass `audit_icons()` in `run_dataset` and the site's model. `_public` keeps an icon whose source isn't held or refused. Image files are not copied into a release; `image` is the address.
- [ ] **Step 4: Run everything, then commit** "Icons join the data set".

### Task 2: Say what an icon shows

- [ ] **Step 1: Failing test** in `test_audit.py`: the "Approved icons linked to no saint" queue leaves out an icon with a feast or `nobody`; `/decide` saves `feasts` and `nobody`; an icon counts as a picture of its saint as before.
- [ ] **Step 2: Implement.** On the icon page, next to "Who is shown": "Which feast" (the same picker over calendar entries) and a "Shows nobody in particular" checkbox. Approving with none of the three asks for one. Rename the queue "Approved icons that don't say what they show". `curate.html` keeps working: it sends `saints` only, so carry over `feasts` and `nobody` from the saved decision.
- [ ] **Step 3: Check in the browser on copies**: give one icon a saint, one a feast, mark one as nobody, undo each.
- [ ] **Step 4: Run everything, then commit** "Choose the feast an icon shows".

### Task 3: Read stated feast days

**Interfaces — produces:** `feast_text.stated(article: str) -> List[Tuple[str, str]]`: (MM-DD, the sentence), best first, empty when unsure. Claim field `stated_feast`, JSON `{"day", "says"}`, which the ledger records but never serves, like `life_event`.

- [ ] **Step 1: Failing tests** in `test_feast_text.py`, each sentence from the real articles:

```python
GOOD = {"His feast day is celebrated on November 9.": "11-09",
        "He is commemorated by the Church on August 18.": "08-18",
        "remembered by the Church on September 24": "09-24",
        "venerates him as a martyr and saint on 3 September.": "09-03",
        "His feast day is September 11 (September 24 in the Gregorian calendar).": "09-11"}
BAD = ["celebrated the Divine Liturgy on Christmas Day, and died on December 29",
       "buried on the Feast of the Cross (September 14)",
       "feast of her translation is observed at Palermo on 19 August",
       "commemorated on the Sunday of the Forefathers (December 11-17)",
       "He was born on March 3 and is commemorated as a teacher."]
```

  In `test_saint_claims.py`: a run stores the claim and `saints.feast_day` doesn't change; a later run whose article fails to load keeps it; an article that no longer says so withdraws it.
- [ ] **Step 2: Run them.** Expected: FAIL, `No module named 'feast_text'`.
- [ ] **Step 3: Implement.** A date counts only when a feast word comes before it in the same sentence with no birth, death, burial, translation, other feast or movable Sunday between them. Where a sentence gives two dates 13 days apart, take the earlier: the store holds the day as the Gregorian-calendar churches keep it. `run_saints` reads Wikipedia's whole article, `_enrich_from_orthodoxwiki` the whole page.
- [ ] **Step 4: Measure on a copy** of the live database with OrthodoxWiki pages only (no network): list every day found for the 179, and for 100 saints whose day is known, how often the stated one is among them. Put both numbers in the commit. Below 90%, tighten the rules before going on.
- [ ] **Step 5: Run everything, then commit** "Read the feast days articles state".

### Task 4: Settle every missing feast day

**Interfaces — produces:** decision `nofeast:<QID>` with `reason` (`movable`, `group`, `no_day_known`) and optional `note`.

- [ ] **Step 1: Failing tests.** `test_curation.py`: an unknown reason is refused. `test_audit.py`: the queue "Approved saints without a feast day" lists them, those with a stated day first; accepting saves `feast:<QID>` with the day and, as `note`, the sentence and its page; `nofeast:` takes the saint off the queue; a saint who later gets a day is off it too, and the old `nofeast:` does no harm.
- [ ] **Step 2: Implement.** The saint's page shows the sentence with its link, "Use this day", and "Has no day…" with the three reasons. Somebody who shouldn't be in the app at all is rejected on the approval page, as today.
- [ ] **Step 3: Run everything, then commit** "Settle saints without a feast day".

### Task 5: Saints no list names

- [ ] **Step 1: Failing test** in `test_saint_claims.py`: with `extra_articles=["Nectarios of Aegina"]`, a run adds him with his Wikidata id, life and feast; an article already in a list is read once; `dedupe` joins orthocal's "Our Father among the Saints Nectarius (Nektarios), bishop of Pentapolis…" (11-09, 1920) to him, and not to Nectarius of Constantinople or Nektarios of Optina.
- [ ] **Step 2: Implement** `saints.extra_articles`, read after the lists, counted in `max_records`. Add it to both config files with Nektarios in it, and to the Runners page.
- [ ] **Step 3: Try it on a copy of the live database**, with network, for this one article. If `dedupe` leaves him unsure, that is fine: it shows up as a pair to decide.
- [ ] **Step 4: Run everything, then commit** "Bring in saints that no list names".

### Task 6: Documents and the count

- [ ] README (decisions table, config, data set files) and `CLAUDE.md`.
- [ ] On a fresh copy of the live database: run the import steps, count approved saints without a day, and split them into stated, movable or group, and nothing known. Put the table in the pull request.
- [ ] Run everything; `git diff --stat origin/main -- decisions.jsonl dataset/saint_ids.jsonl dataset/released.txt` prints nothing. Commit "Document icons and feast day gaps".

## What is left for a person afterwards

Phase 2 is done only when these are, and only the owner can do them:

1. Run `saints`, `calendar` and `dedupe` on the real database.
2. Say what each of the 20 approved icons shows.
3. Go through the queue of saints without a feast day: accept the stated days, give the others a reason.

## Not in this phase

- **About 670 OrthodoxWiki saint pages match no name we have.** Many are saints we know under another name, some are new. Sorting them needs the matching of phase 3.
- Another church's calendar, which would fill most of the remaining Serbian, Georgian and Romanian saints.
- More icons. Only 20 of 355 were good enough to approve, so the next gain is better sources, not more matching.
