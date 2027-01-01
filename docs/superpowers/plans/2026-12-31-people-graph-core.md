# People Graph, Phase 1 (Shared Core): Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the data set one record per person, licensed evidence, typed links and a license queue, without changing one id, fact or app entry that exists today.

**Architecture:** The data set is rebuilt from scratch by `dataset_build.build()`, so its tables can be renamed without migrations. A new `dataset_sources.py` knows each source's terms and judges each piece of evidence; the builder fills them in, the release obeys them, the review site settles them. The working database gains one table, `source_record`, for the crawlers of later phases.

**Tech Stack:** Python 3 standard library, the existing aiosqlite/asyncpg storage, plain JavaScript in `audit.html`. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-31-people-graph-design.md` (phase 1 in "Order of work"; also "The shared core", "Licensing and release", "Migration")

## Global Constraints

- Must not change: every `s000001` id, every fact id, `dataset.digest` of every existing fact, the `saint:` and `icon:` ids, the exported app catalog, every line of `decisions.jsonl`.
- **The table `commemoration_saint` keeps its name**, because fact ids start with it. Only its column `saint` becomes `person`.
- `may_release` is `yes`, `no` or `unknown`. Unknown is **flagged, not hidden**: stored and used like any other, and shown or held by the owner's choice per source.
- Evidence always has a `license` and an `attribution`; the license may be `unknown`.
- Sainthood is worked out from church evidence. No decision can set it to `confirmed`.
- Our own work is CC BY 4.0. That license doesn't cover evidence whose license is unknown.
- Ids: saints `s`, other people `p`, both from `dataset/saint_ids.jsonl`; handmade places `g`; six digits each.
- Say Julian or Gregorian, never "old" or "new" calendar.
- Offline checks only. Never write to `published/`, the live database or the main checkout. Don't edit `decisions.jsonl` or `dataset/saint_ids.jsonl`.
- Every new column of the data set needs a description in `dataset/fields.json` (a test checks).
- Commits end with `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`. Don't push.

## Commands

This worktree has no `.venv`. In every task:

```bash
PY=/Users/jason/code/ortho_scraper/.venv/bin/python
```

**ALL**, every check in parallel, about 15 seconds. Expected: 21 lines `ok`, none `FAIL` (22 from Task 8 on):

```bash
$PY -m py_compile *.py && ls test_*.py orthocal.py | xargs -P 6 -I{} sh -c "$PY {} >/dev/null 2>&1 && echo ok {} || echo FAIL {}"
```

**SAME**, the comparison with the reference, about 3 seconds. Expected: `2382 people, 11651 facts, 1218 app entries`, then `SAME`. Any difference stops the task; never replace `before.json` to get past it:

```bash
$PY build/reference/reference.py build/reference/after.json && cmp build/reference/before.json build/reference/after.json && echo SAME
```

The reference was made on 2026-12-31 from copies of the real database, decisions and ids. It is in `build/reference/`, which git ignores. If the folder is gone, stop and say so: it has to be made again from commit `e467f5e`, before any change.

## Review Focus

1. A source is held, but its words still get out as a saint's name or a calendar entry's title (Task 6).
2. Two linked people are joined, leaving a link from somebody to themselves, or one tie stored twice (Task 5).
3. Somebody types a source nobody registered, such as a book: it is flagged, and nothing crashes (Task 2).
4. Holding a calendar makes hundreds of saints disappear: the release stops and names them (Task 6).
5. Somebody entered as `p000001` turns out to be a known saint: the `s` id wins (Task 4).

## Files

| File | Change |
|---|---|
| `dataset/sources.json` (new) | each source's name, address, license, credit, terms, `may_release` |
| `dataset_sources.py` (new) | applies decisions to sources; judges a piece of evidence |
| `dataset/schema.sql`, `lists.json`, `fields.json` | `source`, `person`, `included_for`, `link`; evidence fields |
| `dataset.py` | record kinds, `digest`, `moved`, `flat`, `check` |
| `dataset_build.py` | fills in licenses; sainthood; links |
| `dataset_release.py` | what may go out; stops on unsettled sources |
| `curation.py` | `source:` and `sainthood:` decisions, id checks |
| `saint_ids.py` | `p` ids |
| `audit.py`, `audit.html` | renames; license queue and Sources page |
| `export.py` | takes out days and names of a refused source |
| `storage.py`, both `schema.*.sql` | `source_record` |

## Left for later phases

The data set has no migrations, so adding a column later costs nothing. These wait for the phase that first has data for them: `role` and gender, ways in other than `venerated`, a button to accept `suggested` facts, and influence that ignores editor-only links (phase 3); icons in the data set, which until then keep the license gate's own "held" queue (phase 2); `about`, `reception` and links between works (phase 4). Texts need no queue yet: the builder only takes those that have a license.

---

### Task 1: Pin what must not change

**Files:** Test: `test_dataset_build.py`

- [ ] **Step 1: Check the starting point.** Run SAME. Then check that no decision uses a kind this plan renames:

```bash
grep -cE '"key": "(scope|place|checked):|"key": "fact:relationship:|"record": \{' decisions.jsonl build/reference/decisions.jsonl /Users/jason/code/ortho_scraper/decisions.jsonl
```

Expected: `0` for all three. Otherwise stop: those lines need a reading rule first.

- [ ] **Step 2: Add the test.** The values come from the code as it was before this plan.

```python
def test_ids_and_digests_never_change():
    """People's sign-offs are stored with these."""
    records = build(*example(), []).records
    said = {dataset.fact_key(r): dataset.digest(r) for r in records if r["record"] in dataset.FACTS}
    said.update((r["id"], dataset.digest(r)) for r in records if r["record"] in ("saint", "person"))
    for key, digest in {
            "s000001": "e9c5c432726b", "s000004": "f85d20a36b49",
            "commemoration_saint:c-6bd6c20d0e2b:s000001": "2bb4ab95e4c6",
            "name:s000001:Nikolaos": "1f802cef4bb7",
            "observance:c-6bd6c20d0e2b:greek_tradition:12-06": "f6fd9f48eaae",
            "text:s000001:life:en:wikipedia_en": "0d326f358c20"}.items():
        assert said[key] == digest, key
```

- [ ] **Step 3: Run** `$PY test_dataset_build.py`. Expected: `dataset build self-check OK`.
- [ ] **Step 4: Commit** "Pin the data set's ids and digests before restructuring".

---

### Task 2: Sources and licensed evidence

**Files:**
- Create: `dataset/sources.json`, `dataset_sources.py`
- Modify: `dataset/schema.sql`, `dataset/fields.json`, `dataset.py`, `dataset_build.py`, `curation.py`, `test_dataset.jsonl`
- Test: `test_dataset.py`, `test_dataset_build.py`, `test_curation.py`

**Interfaces — produces** (`dataset_sources.py`):
- `REGISTRY: Dict[str, dict]`, read from `sources.json`
- `records(decisions: Dict[str, dict], cited: Iterable[str]) -> List[dict]`: a `{"record": "source", "id", "name", "url", "license", "credit", "terms", "checked", "may_release", "show"}` for every registered or cited source, sorted by id, with its `source:<id>` decision applied
- `filled(evidence: dict, source: dict, fact: dict) -> dict`: a **copy** with license and attribution filled in
- `standing(evidence: dict, source: dict) -> str`: `yes`, `no`, `shown`, `held` or `undecided`

- [ ] **Step 1: Write `dataset/sources.json`**, an object by id with the fields above except `record`, `id` and `show`. Start values from the spec:

| id | license | credit | may_release |
|---|---|---|---|
| `decisions` | `CC-BY-4.0` | `Orthodox saints data set` | `yes` |
| `wikidata` | `CC0-1.0` | `Wikidata` | `yes` |
| `orthodoxwiki` | `CC-BY-SA-2.5 and GFDL` | `OrthodoxWiki contributors` | `yes` |
| `wikipedia_en` | `CC-BY-SA-4.0` | `Wikipedia contributors` | `yes` |
| `orthocal.info`, `oca.org`, `patristic.io`, `loc.gov`, `openlibrary.org`, `ccel.org` | `unknown` | the id | `unknown` |

`url` is the site's `https://` address (`null` for `decisions`). `terms` is the spec's "Terms known today" in a sentence. `checked` is `2026-12-31`, or `null` for the last three.

- [ ] **Step 2: Write the failing tests.** In `test_dataset_build.py`:

```python
def test_every_source_is_judged():
    def built(**decisions):
        saints, claims, bios, given = example()
        return build(saints, claims, bios, {**given, **decisions}, [])
    records = built().records
    sources = {r["id"]: r for r in records if r["record"] == "source"}
    cited = [(e, sources[e["source"]]) for r in records for e in r.get("evidence", ())]
    assert cited and all(e["license"] and e["attribution"] for e, _ in cited)
    for e, s in cited:
        want = "undecided" if s["id"] == "orthocal.info" else "yes"
        assert dataset_sources.standing(e, s) == want, e
    text = next(r for r in records if r["record"] == "text")
    assert (text["evidence"][0]["license"], text["evidence"][0]["attribution"]) == ("CC-BY-SA-4.0", WIKI)

    # A book nobody registered is taken in and flagged; what was decided isn't written to.
    mine = {"record": "name", "saint": "s000001", "text": "Nicolas", "kind": "variant",
            "evidence": [{"source": "Some Book", "locator": "p. 3", "retrieved": "2026-12-31"}]}
    b = built(**{"fact:name:s000001:Nicolas": {"record": mine}})
    book = next(r for r in b.records if r["record"] == "source" and r["id"] == "Some Book")
    assert (book["license"], book["may_release"]) == ("unknown", "unknown")
    assert "license" not in mine["evidence"][0], "the decision itself stays as written"

    yes = {"may_release": "yes", "license": "CC-BY-4.0", "terms": "By mail.", "by": "The author", "on": "2027-01-05"}
    b = built(**{"source:orthocal.info": yes, "source:patristic.io": {"may_release": "no", "terms": "x", "on": "2027-01-05"},
                 "source:typo": yes})
    s = next(r for r in b.records if r["record"] == "source" and r["id"] == "orthocal.info")
    assert (s["may_release"], s["license"], s["checked"]) == ("yes", "CC-BY-4.0", "2027-01-05") and "by" not in s
    assert b.report["unused"] == ["source:typo"], "an answer may come before the crawler"


def test_standing():
    def of(license="X", **source):
        return dataset_sources.standing({"license": license}, source)
    assert of(may_release="yes") == "yes" and of(may_release="no", show=True) == "no"
    assert of(may_release="unknown") == "undecided"
    assert (of(may_release="unknown", show=True), of(may_release="unknown", show=False)) == ("shown", "held")
    assert of("unknown", may_release="yes") == "undecided", "this page says nothing, whatever the site says"
    assert dataset_sources.standing({}, {"may_release": "yes"}) == "undecided"
```

In `test_dataset.py`: `dataset.add` of a fact whose evidence lacks a license stores `unknown`, and whose evidence lacks an attribution stores the source's id; `voice="nobody"`, `grade="sure"` and a source without a record are refused; status `suggested` is accepted. In `test_curation.py`, refused lines: `source:x` with `may_release` `maybe`; `yes` without `license`, `terms`, `by` or `on`; `no` without `terms`; `unknown` without a true/false `show`.

- [ ] **Step 3: Run both.** Expected: FAIL, `No module named 'dataset_sources'`.

- [ ] **Step 4: Change the schema** and describe the columns in `fields.json`.

```sql
CREATE TABLE source (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, url TEXT,
    license TEXT NOT NULL CHECK (license != ''), credit TEXT NOT NULL CHECK (credit != ''),
    terms TEXT, checked TEXT,
    may_release TEXT NOT NULL CHECK (may_release IN ('yes', 'no', 'unknown')),
    show INTEGER                      -- 1: released although its license is unknown
);
```

`evidence.source` references `source(id)`. `evidence` gains `license TEXT NOT NULL CHECK (license != '')`, `attribution` likewise, `grade` (NULL or `documented`, `tradition`, `disputed`) and `voice` (NULL or `source`, `author`, `editor`). `fact.status` also allows `suggested`. Add `source` first in `_PLAIN`, name the columns in `add`'s evidence INSERT, and put a `source` line for each of the 9 cited sources at the top of `test_dataset.jsonl`.

- [ ] **Step 5: Write `dataset_sources.py`.** A source that isn't registered gets its id as name and credit, and `unknown` twice. A decision overrides `license`, `credit`, `terms`, `may_release` and `show`, and its `on` becomes `checked`; `by` names a person and never enters a record. In `filled`, the evidence's own value wins, then a text's `license`/`attribution`, then the source's. In `standing`: `no` if the source says no; `yes` if it says yes and the evidence's license is known; otherwise `show` decides.

- [ ] **Step 6: Use it at the end of `build()`**, after facts are combined and moved. Source records come first in `Built.records`. Report a `source:` decision as unused only if it is neither registered nor cited.

- [ ] **Step 7: Add `_check_source` to `curation._KINDS`**, with the rules of Step 2. `on` must be a real date.

- [ ] **Step 8: Run ALL and SAME.** `suggested` must not count as live anywhere: `_public` and, in `audit.py`, `said` in `_row` and `check_of` now take only `imported`, `accepted` and `disputed`.
- [ ] **Step 9: Commit** "Give every source its terms and all evidence a license".

---

### Task 3: One record per person

**Files:**
- Modify: `dataset/schema.sql`, `dataset/fields.json`, `dataset.py`, `dataset_build.py`, `dataset_release.py`, `curation.py`, `audit.py`, `audit.html`, `test_dataset.jsonl`
- Test: `test_dataset.py`, `test_dataset_build.py`, `test_dataset_release.py`, `test_audit.py`, `test_curation.py`

**Interfaces — produces:** records `{"record": "person", "id", "kind", "name", "sainthood", "sainthood_note", "merged_into"}` and `{"record": "included_for", "person", "reason"}`; the field `person` wherever a record had `saint`; `dataset_build.confirmed(facts: Iterable[dict]) -> Set[str]`.

| Today | After |
|---|---|
| table and record `saint` | `person` |
| column and field `saint` (also in `texts.jsonl`) | `person` |
| `scope`, `scope_note` | `sainthood`, `sainthood_note` |
| value `out_of_scope` | `not_a_saint` |
| decision `scope:<id>` with `scope` | `sainthood:<id>` with `sainthood` |
| `group_member.saint_group` | `person_group` (the record's field stays `group`) |
| table `commemoration_saint`, file names, `saint_ids.py`, `entry:` decisions' `saints`, the site's `#/saint/` addresses | **unchanged** |

- [ ] **Step 1: Rewrite the tests to the new names**, and add to `test_dataset.py`, where `wrong` is the fixture with Dioscorus set to `confirmed`:

```python
    extra = {"record": "included_for", "person": id_of(records, "Dioscorus"), "reason": "venerated"}
    assert "Dioscorus" in refuse(lambda: dataset.check(load(records + [extra])), "included as venerated, but no saint")
    refuse(lambda: load(records + [{**extra, "reason": "famous"}]), "an unknown reason")
```

and to `test_build` in `test_dataset_build.py`:

```python
    assert {r["person"] for r in built.records if r["record"] == "included_for"} == {
        "s000001", "s000002", "s000003", "s000005"}, "everybody confirmed, and not the candidate"
```

- [ ] **Step 2: Run them.** Expected: FAIL, `unknown kind of record: 'person'`.
- [ ] **Step 3: Rename**, by the table above. New table:

```sql
CREATE TABLE included_for (           -- why somebody is in the data set; being a saint is one way
    person TEXT NOT NULL REFERENCES person(id),
    reason TEXT NOT NULL CHECK (reason IN ('venerated', 'wrote', 'shaped', 'linked')),
    PRIMARY KEY (person, reason)
);
```

`digest` must ignore `person` and `sainthood`/`sainthood_note` as it ignored `saint` and `scope`/`scope_note`; Task 1's test catches it. Add an `included_for` line to `test_dataset.jsonl` for each of the 42 confirmed saints.

- [ ] **Step 4: Move the end of `build()` that works out who is confirmed** into `confirmed(facts)`. Give each confirmed person, not those merged into another, `included_for` `venerated`. `dataset.check` also refuses a `venerated` row for anybody not confirmed, and a confirmed person without one.
- [ ] **Step 5: Look for leftovers.** Expected: nothing but the unchanged names of the table above.

```bash
grep -nE "scope|out_of_scope|saint_group|\[\"saint\"\]|\.get\(\"saint\"\)|f\.saint\b" dataset*.py curation.py audit.py audit.html dataset/*.json dataset/schema.sql
```

(`audit.py`'s own rows for the page, such as `fact_rows`, may keep `saint`; the full facts on a saint's page have `person`.)

- [ ] **Step 6: Run ALL and SAME.**
- [ ] **Step 7: Commit** "One record per person; sainthood is a status".

---

### Task 4: Ids for people who aren't saints

**Files:** Modify: `saint_ids.py`, `curation.py`, `dataset.py`, `dataset_build.py`, `audit.py`, `audit.html`; Test: `test_saint_ids.py`, `test_curation.py`, `test_dataset.py`, `test_audit.py`

**Interfaces — produces:** `saint_ids.assign(known, families, letter: str = "s")`; `curation.checked_person(key: str) -> Optional[str]`: the id in `checked:s000001` or `checked:p000001`, None for icons and other keys.

- [ ] **Step 1: Write the failing tests.** In `test_saint_ids.py`:

```python
def test_people_who_are_no_saints():
    _, known = assign([], ["Q1", "Nicholas"], ["Q2", "George"])
    ids, new = saint_ids.assign(known, [["Q9", "Origen"]], "p")
    assert ids == ["p000001"], "counted apart from the saints"
    known += new
    assert saint_ids.assign(known, [["Q9", "Origen"]])[0] == ["p000001"], "the id stays, whatever they become"
    assert assign(known, ["Q3", "Basil"])[0] == ["s000003"]
    # Entered as somebody else, then found to be a saint we have.
    joined, known = assign(known, ["Q1", "Nicholas", "Q9", "Origen"])
    assert joined == ["s000001"] and saint_ids.final(known, "p000001") == "s000001"
```

In `test_curation.py`: `place:g000001` is accepted and `place:p000001` refused; `name:p000001`, `checked:p000001` and an `entry:` with `p000001` are accepted. In `test_dataset.py`: `dataset.moved("name:p000001:Origen", "s000002") == "name:s000002:Origen"`. In `test_audit.py`, `p000001` as a place becomes `g000001`.

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Every `s\d{6}` in `saint_ids.py`, `curation.py`, `dataset.moved`, `dataset_build._now`, `audit.py` and `audit.html` becomes `[sp]\d{6}`. The next number is counted per letter. **`p` sorts before `s`**, so where `assign` walks the known ids, sort by `(id[0] != "s", id)`. Replace the four `startswith("checked:s")` with `checked_person`. In `audit.html`, new places get `g`, counted from existing `g` ids.
- [ ] **Step 4: Run ALL and SAME.**
- [ ] **Step 5: Commit** "Ids for people who aren't saints; places move to g".

---

### Task 5: Links between people

**Files:** Modify: `dataset/schema.sql`, `dataset/lists.json`, `dataset/fields.json`, `dataset.py`, `dataset_build.py`, `audit.py`, `audit.html`, `test_dataset.jsonl`; Test: `test_dataset.py`, `test_dataset_build.py`, `test_audit.py`

**Interfaces — produces:** fact `{"record": "link", "person", "kind", "other_person"}`, read as "person *kind* other_person", with the id `link:<person>:<kind>:<other_person>`; `dataset.UNDIRECTED = ("met", "companion", "spouse", "sibling")`.

- [ ] **Step 1: Write the failing tests.** In `test_dataset.py`, with the first two saints of the fixture:

```python
def test_links():
    records = saints()
    def link(person, kind, other, **more):
        return {"record": "link", "person": person, "kind": kind, "other_person": other,
                "status": "imported", "evidence": SEEN, **more}
    a, b = "s0001", "s0002"
    assert dataset.fact_key(link(a, "taught", b)) == "link:s0001:taught:s0002"
    dataset.check(load(records + [link(a, "taught", b), link(b, "taught", a)]))
    refuse(lambda: load(records + [link(a, "teacher", b)]), "a kind that isn't in the list")
    refuse(lambda: load(records + [link(a, "met", a)]), "a link to oneself")
    twice = [link(a, "met", b), link(b, "met", a)]
    assert "twice" in refuse(lambda: dataset.check(load(records + twice)), "one meeting, said twice")
    twice[1].update(status="rejected", note="Same as the other.")
    dataset.check(load(records + twice))
```

In `test_dataset_build.py`, modelled on the existing test of joined ids: a decided link `s000001 sibling s000005`, after `s000005` is joined into `s000001`, gives no `link` record, and its decision is in `report["unused"]`. In `test_audit.py`, `test_move`'s relationship becomes a `link`, and the link is also listed on the other person's page.

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Replace `relationship`.**

```sql
CREATE TABLE link (                   -- from who gave to who received, so it runs forward in time
    fact TEXT PRIMARY KEY REFERENCES fact(id), person TEXT NOT NULL REFERENCES person(id),
    kind TEXT NOT NULL,               -- read: person <kind> other_person
    other_person TEXT NOT NULL REFERENCES person(id), CHECK (person != other_person)
);
CREATE INDEX link_other_person ON link (other_person);
```

`lists.json` gains `link`: `influenced`, `taught`, `quoted_by`, `commented_on_by`, `opposed_by`, `baptized`, `ordained`, `succeeded_by`, `wrote_to`, `met`, `knew_of`, `companion`, `parent`, `spouse`, `sibling`. `dataset.check` names live undirected links stored both ways ("said twice"). `build()` skips a decided link whose two ends are now one person. In `test_dataset.jsonl` the 9 relationships become links, with the same kinds.

- [ ] **Step 4: Show and add links on the site.** `Model` files a link under both people; "Someone else's…" appears only on the page of `person`. The form offers `L.link` and writes `other_person`. A row reads as a sentence, "Macrina is a sibling of Basil": `is a parent of`, `is the spouse of`, `is a sibling of`, `is a companion of`; `was` before the kinds ending in `_by`; the plain words for the rest.
- [ ] **Step 5: Run ALL and SAME.** `grep -rn "relationship\|other_saint" *.py *.html dataset/ test_dataset.jsonl` finds nothing.
- [ ] **Step 6: Commit** "Typed links between people replace relationship".

---

### Task 6: The release obeys the licenses

**Files:** Modify: `dataset_release.py`, `dataset_sources.py`, `export.py`; Test: `test_dataset_release.py`, `test_curation.py`

**Interfaces:**
- Consumes: `dataset_sources.standing`, `dataset_build.confirmed`
- Produces: `dataset_release.unsettled(built: Built) -> Dict[str, int]`: each source that still needs a choice, with the number of facts it would put into the release, most first; `dataset_sources.of_claim(source: str) -> str`: the registered id behind a source name of the claims ledger

- [ ] **Step 1: Write the failing tests** in `test_dataset_release.py`. `Place` gets a `settle(source, **decision)` that appends a `source:` decision; its constructor settles `orthocal.info` as shown, unless told `Place(d, settled=False)`. The example's Nicholas is also kept on a day a person entered by hand, so he outlives the calendar.

```python
def test_a_flagged_source_stops_the_release():
    with tempfile.TemporaryDirectory() as d:
        place = Place(d, settled=False)
        said = refuse(place.release)
        assert "orthocal.info" in said and "wikidata" not in said
        assert not os.path.exists(place.out) and not os.path.exists(place.ids), "nothing was written"
        place.settle("orthocal.info", may_release="unknown", show=True, on="2027-01-05")
        files = place.release()
        sources = {s["id"]: s for s in map(json.loads, files["records/source.jsonl"].splitlines())}
        assert sources["orthocal.info"]["may_release"] == "unknown", "shown, and labeled"
        assert "patristic.io" not in sources, "only those cited"
        assert "orthocal.info (license unknown" in files["datapackage.json"].decode()


def test_held_and_refused_sources_stay_out():
    for answer in ({"may_release": "unknown", "show": False}, {"may_release": "no", "terms": "Refused."}):
        with tempfile.TemporaryDirectory() as d:
            place = Place(d)
            place.release()
            place.settle("orthocal.info", on="2027-01-05", **answer)
            assert "Pionius" in refuse(place.release), "saints nobody else keeps would be lost"
            files = place.release(allow_losses=True)
            for name in ("source", "evidence"):
                assert b"orthocal.info" not in files[f"records/{name}.jsonl"], name
            del files["CHANGES.md"]                 # names those who left
            for word in (b"Wonderworker", b"Nativity of Christ", b"Pionius"):
                assert word not in b"\n".join(files.values()), word
            flat, = map(json.loads, files["saints.jsonl"].splitlines())
            assert flat["id"] == "s000001" and [f["day"] for f in flat["feasts"]] == ["05-09"]
```

A third test, `test_a_withheld_name_is_replaced`: a saint without a Wikidata id, kept by orthocal as "Holy Martyr Pionius (250)" and by oca.org as "Pionius of Smyrna", both under one main saint whose own name is orthocal's. With orthocal held and oca.org shown, the saint is released under the same id as "Pionius of Smyrna", and "Holy Martyr" is nowhere.

In `test_curation.py`, beside the other export tests: after `source:orthocal.info` says `no`, a feast day only orthocal gives is gone from the catalog, one that Wikidata gives too stays, and with `unknown` the entries equal those without the decision.

- [ ] **Step 2: Run them.** Expected: FAIL; the first because nothing is refused.

- [ ] **Step 3: Rework `_public(built)`** in this order:
  1. Drop rejected and suggested facts. From the rest drop evidence that stands at `no` or `held` (`undecided` stays, for `unsettled` to count), then facts without supporting evidence left.
  2. Drop commemorations that had observances before step 1 and have none now, and every fact about them. Their titles are the source's words.
  3. Released people are those `confirmed` both by the build and by `confirmed(what is left)`, and ids merged into them. Filter people, `included_for`, external ids, links (both ends) and places as today.
  4. If a released person's name is the cleaned title (`clean_commemoration(title) or title`) of a commemoration dropped in step 2, and of none that is left, use the cleaned title of their first one left, by id.
  5. Keep only sources still cited.

  `unsettled` counts facts in that result with `undecided` evidence.

  Known limit: a feast day that somebody confirmed by hand *and* a held calendar gives goes out with the calendar (`build` stores it once, as the calendar's). `CHANGES.md` lists the saint as changed.

- [ ] **Step 4: Stop the release.** `run_dataset` raises `ValueError` before it writes anything if `unsettled` has any: name each source with its number of facts, and say that `source:<id>` decides. `datapackage.json`: delete `_SOURCES` and list the released source records instead, as `"<name> (<license>)"`, or `"<name> (license unknown: not covered by our license)"`. Add `"licenses": [{"name": "CC-BY-4.0", "title": "Our own work in this data set"}]`, and replace the sentence "No license has been chosen…" with: "Our own work is under CC BY 4.0. That doesn't cover evidence whose license is unknown, nor the texts, which each have their own."

- [ ] **Step 5: Take a refused source out of the app.** `of_claim`: `orthocal_*` is `orthocal.info`, `oca.SOURCE` is `oca.org`, `wikipedia` is `wikidata` (the ledger files Wikidata's facts under it), `curated` is `decisions`, others are themselves. In `run_export`, only if some source says `no`: remove from each saint's `feast_day` and `alt_names` the values that `db.dataset_claims()` gives from refused sources alone. Otherwise the catalog stays byte for byte as it is.

- [ ] **Step 6: Run ALL and SAME.** Then release from the reference, to see real numbers:

```bash
cp build/reference/decisions.jsonl build/reference/d2.jsonl && cp build/reference/saint_ids.jsonl build/reference/i2.jsonl
$PY main.py dataset --config /Users/jason/code/ortho_scraper/lilott8.conf --set 'database.path="build/reference/db.sqlite"' --curation build/reference/d2.jsonl --ids build/reference/i2.jsonl --output build/reference/out --version 0.0.1
```

Expected: refused, naming `orthocal.info` and `oca.org`. Append `{"key": "source:…", "may_release": "unknown", "show": true, "on": "2026-12-31"}` for both to `d2.jsonl` and run again: 1,460 saints released.

- [ ] **Step 7: Commit** "A release waits until every flagged source is settled".

---

### Task 7: The license queue on the review site

**Files:** Modify: `audit.py`, `audit.html`; Test: `test_audit.py`

**Interfaces:**
- Consumes: `dataset_release.unsettled`
- Produces: `Model.sources() -> List[dict]`: the source records plus `facts` (not rejected, citing it) and `state` (`yes`, `no`, `shown`, `held`, `undecided`), those that need a choice first, then by `facts`; `summary()["sources"]`

- [ ] **Step 1: Write the failing test.**

```python
def test_sources():
    with tempfile.TemporaryDirectory() as d:
        s = site(d)
        assert queue(s, "licenses") == ["orthocal.info"]
        rows = {r["id"]: r for r in s.summary(0)["sources"]}
        assert next(iter(rows)) == "orthocal.info" and rows["orthocal.info"]["facts"] > 5
        assert (rows["orthocal.info"]["state"], rows["wikidata"]["state"]) == ("undecided", "yes")
        assert rows["patristic.io"]["facts"] == 0, "can be answered before anything is collected"
        refused(s, {"source:orthocal.info": {"may_release": "yes", "on": "2027-01-05"}}, "license")
        refused(s, {"source:nowhere": {"may_release": "unknown", "show": True, "on": "2027-01-05"}}, "matches nothing")
        s.save({"source:orthocal.info": {"may_release": "unknown", "show": False, "on": "2027-01-05"}})
        assert not queue(s, "licenses")
        assert next(r for r in s.summary(0)["sources"] if r["id"] == "orthocal.info")["state"] == "held"
    with tempfile.TemporaryDirectory() as d:
        s = site(d, released="s000005 Pionius\n", **{
            "source:orthocal.info": {"may_release": "unknown", "show": False, "on": "2027-01-05"}})
        assert queue(s, "lost") == ["s000005"], "nobody else keeps him"
        assert s.summary(0)["overview"]["release"]["next"] == 1, "Nicholas, by hand"
```

- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Implement in `audit.py`.** Allow `source` in `_MAY_SAVE`. Queue `licenses`: level `critical`, kind `source`, title "Sources without a known license", why "Their facts are used and flagged. A release waits until you choose to show or hold each one." The `lost` queue and the overview's `release` numbers now count who is in `dataset_release._public(built)`, not who is confirmed: a held source makes the two differ.
- [ ] **Step 4: Implement in `audit.html`:**
  - A "Sources" page in `NAV` and `LISTS`: name (a link out), license, state, facts (a link to those facts), last checked, and a "Settle…" button.
  - "Settle…" opens `ask` with "May we release it?" (Yes / No / Not known yet), license, credit, terms, who gave permission, and "Until we know" (Show it, labeled / Hold it back). It saves only the fields its answer needs, with `on` as today. An earlier answer can be undone.
  - On evidence whose license is unknown, a `license unknown` chip, wherever evidence is listed.
  - The queue links each source to the Sources page, and the front page says the next release is blocked while the queue has any.
- [ ] **Step 5: Run ALL and SAME.**
- [ ] **Step 6: Look at it in the built-in browser**, on the reference copies made in Task 6 (fresh `d2.jsonl` and `i2.jsonl`), never on the real files. Don't start anything on the Runners page.

```bash
$PY main.py curate --config /Users/jason/code/ortho_scraper/lilott8.conf --set 'database.path="build/reference/db.sqlite"' --curation build/reference/d2.jsonl --ids build/reference/i2.jsonl
```

Check: the front page is blocked and names the queue; both calendars can be settled and undone; a saint's page shows the chip on calendar evidence and not on Wikidata's; a link can be added and appears on both pages; rename, sign-off and "Keep out…" still save; no errors in the console.

- [ ] **Step 7: Commit** "Settle each source's license on the review site".

---

### Task 8: One table for new crawlers

**Files:** Create: `test_source_record.py`; Modify: `schema.sqlite.sql`, `schema.postgres.sql`, `storage.py`

**Interfaces — produces** on `Storage`:
- `async replace_source_records(source_id: int, locator: str, records: List[Tuple[str, dict]], attribution: str, license: Optional[str] = None) -> None`: everything that page says, as (kind, value), in place of what it said before, in one transaction
- `async source_records() -> List[dict]`: `source` (its name), `locator`, `kind`, `value` (decoded), `license`, `attribution`, `observed_at`; ordered by source, locator, id

- [ ] **Step 1: Write the failing test**, a script like the others, on SQLite in a temporary folder: two pages of one source are stored and read back; replacing one leaves the other; a page replaced with `[]` is empty; no license reads `unknown`; an empty attribution raises and leaves what was there; the same fact twice on one page is stored once.
- [ ] **Step 2: Run it.** Expected: FAIL, `no attribute 'replace_source_records'`.
- [ ] **Step 3: Add the table to both schemas.** It is new, so `CREATE TABLE IF NOT EXISTS` is the whole migration. SQLite (Postgres: `BIGINT … IDENTITY` and `TIMESTAMPTZ … now()`, as in `saint_claims`):

```sql
-- What the newer crawlers read: one fact, as one page of one source states it.
-- The data set's builder works out whom and what it is about.
CREATE TABLE IF NOT EXISTS source_record (
    id          INTEGER  PRIMARY KEY AUTOINCREMENT,
    source_id   INTEGER  NOT NULL REFERENCES sources(id),
    locator     TEXT     NOT NULL,                         -- the exact page or entry
    kind        TEXT     NOT NULL,                         -- 'person', 'link', 'work', ...
    value       TEXT     NOT NULL,                         -- JSON, keys sorted
    license     TEXT     NOT NULL DEFAULT 'unknown' CHECK (license != ''),
    attribution TEXT     NOT NULL CHECK (attribution != ''),
    observed_at TEXT     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (source_id, locator, kind, value)
);
```

- [ ] **Step 4: Implement both methods.** A crawler calls `replace_source_records` only for a page it has read, so a failed request removes nothing; say so in the docstring.
- [ ] **Step 5: Run ALL and SAME.** Postgres isn't tested here; say so in the commit.
- [ ] **Step 6: Commit** "One table for what new crawlers read".

---

### Task 9: Documents and the last comparison

**Files:** Modify: `CLAUDE.md`, `README.md`

- [ ] **Step 1: `README.md`:** the decisions table (`source:<id>` with its fields, `sainthood:`, `place:g000001`, ids that may start with `p`); "The data set" (settling sources before a release; what shown, held and refused mean); replace "Don't pass a release on yet" with: both calendars still need an answer, a release waits for a choice on each, and it never goes into `published/`.
- [ ] **Step 2: `CLAUDE.md`,** the `dataset.py` entry: `dataset_sources.py`, person and sainthood, flagged isn't hidden, why `commemoration_saint` keeps its name, and that new crawlers write only to `source_record`.
- [ ] **Step 3: Run ALL and SAME** one last time, and `git diff --stat e467f5e -- decisions.jsonl dataset/saint_ids.jsonl dataset/released.txt`. Expected: no output from the last.
- [ ] **Step 4: Commit** "Document the shared core".

Phase 1 is done when SAME passes at the last commit, `test_every_source_is_judged` and `test_a_flagged_source_stops_the_release` pass, and Task 7's browser check is done.
