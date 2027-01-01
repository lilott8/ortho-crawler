# 0016. Influence waits for the Origen pilot

Accepted 2026-12-31; **open until the owner judges the pilot**. See [pilot/origen](../../pilot/origen/README.md).

**Context.** Which idea passed from whom, through which book, is what nobody else offers. It is also the dearest thing to check,
and only a person can. patristic.io already maps who knew whom up to 750.

**Decision.** `influenced`, `quoted_by` and `commented_on_by` are collected but not built (`people.WAITING`). `taught` is built:
it is ordinary history. A link resting only on an editor's remark never counts as influence.

**If the pilot passes**

1. Empty `people.WAITING`. Expect 52 quotations from patristic.io, and 9 influences from Wikidata plus up to 31 outsiders. Check 50.
2. `link` gets works as ends (`work`, `other_work`; exactly one giver and one receiver), `about` (a topic) and `reception`
   (`adopted`, `adapted`, `rejected`), the last two only with a passage. Ids: `link:w000001:quoted_by:w000009:t000003`. Links between
   people keep theirs.
3. Import `pilot/origen/records.jsonl` by a list of pairs the owner reads. `tmp:` ids never reach the data set.
4. Quotations from CCEL's 38 volumes: store the place and the first and last three words, no text. Leave out Bible references and introductions.
   All are `suggested` until 95 of 100 random ones are right.

**Measured on quotations.** In three volumes with 11,548 notes, 642 name a Father and a place. Four follow a quotation directly, and none of those is
a Father quoting a Father. So notes won't give a network. Texts that name their source may: start with Theodoret's *Dialogues*, and
Athanasius naming Ignatius in *De Synodis* 47.

**If it fails.** The importers stop writing those kinds, `WAITING` goes, and there are no quotations. People, roles, family and the reading list by topic stay.
