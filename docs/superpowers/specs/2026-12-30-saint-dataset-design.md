# A curated data set of Orthodox saints

Status: **approved 2026-12-30.** Nothing here is built, apart from draft tables and 20 test cases in
[`saint-dataset-test`](saint-dataset-test/), kept only to test the model.

**Why:** today's `saints` table feeds one app. The goal is a data set others can use and
trust: every fact says where it came from, and new kinds of facts fit without a redesign.

## Decided

- **Scope:** saints venerated by at least one Eastern Orthodox church. Western saints from
  before the schism count. Veneration by Catholics, Oriental Orthodox or others is recorded
  on those saints, but doesn't bring a saint into scope by itself.
- **Only confirmed saints are published.** Candidates are kept and checked, not released.
- **Typed records, each with evidence** (see Approaches).
- **Decisions are kept in JSONL**, in git, apart from the database, which can be rebuilt.

| Scope status | Needs | Published |
|---|---|---|
| `confirmed` | a church calendar, an official glorification, or another citable source | yes |
| `candidate` | only a Wikipedia list link or an OrthodoxWiki article | no |
| `out_of_scope` | checked, no Eastern Orthodox veneration found; reason recorded | no |

## What the real data showed (2026-12-30)

- **A calendar entry is not a saint.** Of orthocal's 1,656 entries, some name several saints
  ("Blessed Augustine, bishop of Hippo (430), and his mother Monica (387)"), some an event
  ("Commemoration of the canonization (1970) of St Herman of Alaska"), some an object
  ("Sash of the Theotokos"). So a commemoration is its own record, linked to any number of
  saints.
- **Orthocal gives a tradition, not a church.** Its about page says `slavic` reflects the OCA
  and ROCOR, and `greek` the Antiochian and Greek archdioceses in America. That confirms
  Eastern Orthodox veneration, but an entry doesn't say which of the two churches keeps it.
- **A missing calendar match proves nothing.** Saint Sava's own row has no calendar match,
  though the calendar has him on the same day, 01-14, under a longer name. He has three rows.
- **Duplicates remain.** Patrick, Mary of Egypt and Herman of Alaska each still have a
  separate calendar row.
- **We skip the greatest feasts.** orthocal lists them under `feasts`, and our import reads only
  `saints`, so Nicholas (12-06) and Constantine and Helen (05-21) are missing.
- **Sources disagree.** Alexander of Svir died in 1533 (Wikipedia) or 1553 (OrthodoxWiki).

## Approaches

1. **Typed records, each with evidence (chosen).** One kind of record per kind of fact.
   Fields can be checked, and users get plain tables. A new kind of fact needs a new table;
   a new church or occasion is only a list entry.
2. **One generic table of statements** (saint, property, value, qualifiers), like Wikidata.
   Takes anything, but checks nothing, and every user has to reassemble the saints.
3. **More columns on `saints`.** Least work, but a column can't hold several feasts that each
   have a church, an occasion and a source.

## Records

`?` marks an optional field. Blank always means *unknown*, never *no*.

**saint**: `id`, `kind`, `name`, `scope`, `scope_note?`, `merged_into?`
- `id` is our own and permanent: never reused; a merged one redirects.
- `kind`: `person`, `group`, `angel`.

**group_member**: `group`, `member`. A group's unnamed members get no record.

**external_id**: `saint`, `scheme`, `value`
- `wikidata`, `orthodoxwiki`, `wikipedia_en`, `app`. `app` holds the `saint:<QID>` ids already
  saved in people's apps, which must keep working. Other catalogs' numbers fit here later.

**name**: `saint`, `text`, `language?`, `script?`, `kind`
- `kind`: `main`, `variant`, `birth`, `baptismal`, `monastic`, `epithet`.

**life_event**: `saint`, `kind`, `date?`, `calendar?`, `place?`, `manner?`
- `kind`: `birth`, `baptism`, `tonsure`, `ordination`, `consecration`, `repose`,
  `taken_up` (Elijah: known not to have died, which a blank repose can't say).
- Martyrdom is a `repose` with `manner = martyrdom`, so one question finds every death date.

**veneration**: `saint`, `church`, `status`, `title?`, `glorified?`
- Only for what a feast can't show: `glorified`, `title`, `not_venerated`, or veneration
  without a known day.
- `status`: `venerated`, `universal`, `local`, `not_venerated`.
- `glorified` is the date that church glorified the saint. One saint can have several,
  with different titles: ROCOR glorified Nicholas II as a martyr, Moscow as a passion-bearer.

**commemoration**: `id`, `title`
**commemoration_saint**: `commemoration`, `saint`. Which saint an entry means is a judgement and
can be wrong, so this link is a fact with its own evidence.

**observance**: `commemoration`, `church`, `day`, `occasion`, `calendar?`, `if_before_pascha?`
- One row per church, because churches differ on the day, and each needs its own evidence.
- `day` is `MM-DD`, or `pascha+7` for feasts that move. `if_before_pascha` is the day a fixed
  feast moves to when it would fall before Pascha (George: `pascha+1`).
- Days are stored as in `2026-12-30-feast-day-calendar-design.md`: one date, never the copy 13
  days later. `calendar = coptic` marks a day in the Coptic calendar, which has other months.
- Keeping a saint's feast counts as venerating them, so "venerated by" is worked out from
  observances and `veneration` rows together.
- What is kept for a group counts for each member.

**classification**: `saint`, `type`

**relationship**: `saint`, `kind`, `other_saint`
- `kind`: `parent`, `spouse`, `sibling`, `teacher`, `companion`.

**text**: `saint`, `kind`, `language`, `body`, `license`, `attribution`
- `kind`: `life`, `summary`. No text is published without a cleared license.

**place**: `id`, `name`, `modern_country?`, `latitude?`, `longitude?`, `wikidata?`
- Life events point here, so one town is one record however sources spell it.

### On every fact

Each row above that states a fact (every record except `saint`, `place` and the plain links) has
a row in one shared table, and uses its ID:

**fact**: `id`, `status`, `note?`
**evidence**: `fact`, `source`, `locator`, `retrieved`, `supports`

Evidence points only at `fact`, so the database can enforce the link, and a new kind of fact
gets evidence and review without extra work.

- `status`: `imported` (a source says so, nobody checked), `accepted`, `disputed`, `rejected`.
  Rejected facts stay, with a `note`, so an import can't quietly bring them back.
- **evidence**, one or more: `source`, `locator` (exact page or record), `retrieved`,
  `supports` (yes/no). The source is where the fact really came from: Wikidata facts are
  labelled `wikipedia` today, which is wrong.

### Dates

Life events and glorifications use EDTF (part of ISO 8601-2), plus the source's own wording:

| Source says | Stored |
|---|---|
| 30 August 1533 | `1533-08-30` |
| c. 304 | `0304~` |
| 4th century | `03XX` |
| before 787 | `[..0787]` |
| 1169 or 1174 | `[1169,1174]` |
| between 330 and 333 | `[0330..0333]` |

`calendar` says whether a full date is Julian or Gregorian, when the source tells us.

## Fixed lists

Kept as data, not code: a new church or occasion is one new entry. Every record that uses a
list is checked against it.

**church**, a tree:
- `eastern_orthodox`
  - `slavic_tradition`, `greek_tradition`, for sources that name no single church
  - `constantinople`, `alexandria`, `antioch`, `jerusalem`, `russia` (with `rocor`), `serbia`,
    `romania`, `bulgaria`, `georgia`, `cyprus`, `greece`, `poland`, `albania`,
    `czech_slovakia`, `oca`, `ukraine`, `north_macedonia`
- `oriental_orthodox`: `coptic`, `syriac`, `armenian`, `ethiopian`, `eritrean`, `malankara`
- `church_of_the_east`
- `catholic`: `latin`, `eastern_catholic`
- `anglican`, `lutheran`

The list names bodies that keep their own calendar. It takes no position on disputes about
autocephaly.

**occasion**: `principal`, `repose`, `birth`, `conception`, `glorification`, `synaxis`,
`relics_found`, `relics_moved`, `icon`, `object` (robe, sash, Cross),
`church_dedication`, `miracle`, `other`, `unspecified`.

**type**: `mother_of_god`, `apostle`, `equal_to_the_apostles`, `prophet`, `forefather`, `myrrhbearer`,
`martyr`, `protomartyr`, `great_martyr`, `hieromartyr`, `monastic_martyr`, `new_martyr`,
`passion_bearer`, `confessor`, `hierarch`, `monastic`, `righteous`, `unmercenary`,
`wonderworker`, `fool_for_christ`, `stylite`, `ruler`, `enlightener`.

## Test saints

Filled in on 2026-12-30: 43 saints (with the members of groups), 233 facts, 260 citations.
Run `python3 check.py "Alexander of Svir"` in [`saint-dataset-test`](saint-dataset-test/) to see one
assembled. The changes they forced are already in the records above. Facts are `imported` or
`disputed`; none is `accepted`, because that is for a person to say.

| Saint | Tests |
|---|---|
| Alexander of Svir | sources disagree; two feasts |
| Nicholas of Myra | several feasts, many names, East and West |
| Isaac the Syrian | a bishop from the Church of the East |
| Dioscorus of Alexandria | approved today; should be out of scope |
| Constantine the Great | shares a feast with Helena |
| Augustine and Monica | one calendar entry, two saints |
| Three Holy Hierarchs | a group whose members have their own feasts |
| Forty Martyrs of Sebaste | a group of mostly unnamed members |
| Nicholas II and family | group and individuals; glorified by more than one church |
| Herman of Alaska | repose and glorification are both commemorated |
| Cosmas and Damian | three pairs with the same names; one row now holds all their days |
| Archangel Michael | not human, no life dates |
| Theotokos | many feasts, icons and relics |
| Elijah | no repose |
| Patrick | Western, before the schism; still a duplicate |
| Saint Sava | two rows, because sources give different feast days |
| Barsanuphius and John | always commemorated together |
| George | feast can move because of Pascha |
| Nectarius of Aegina | no Wikidata ID on our record; missing from the app |
| Olga of Kiev | baptized under another name |

## Release

Each release has a version, a list of changes since the last one, and checks that block it
(such as many saints disappearing). It ships as SQLite and as one JSONL file per record type,
with a `datapackage.json` describing every field, plus flat versions: one document per saint
with its names, dates and feasts joined. The flat ones are rebuilt each release and never
edited, so they can't drift from the tables. Texts are separate files, because their
licenses (CC BY-SA, GFDL) are stricter than those of the facts.

## What the sources can fill

Measured 2026-12-30 on Wikidata (CC0) for the 1,198 approved saints:

| Field | Coverage | Trust |
|---|---|---|
| Repose date | 90% | 583 dates to the day, 565 to the year, most others to the century; 44% cite a real source |
| Birth date | 82% | not checked |
| Feast day | 81% | 15% cite a real source; 73 of 1,257 say which religion |
| Place of death, of birth | 75%, 73% | not checked |
| Saint type | 28% | canonization status is mostly just "saint" |
| Glorification date | 59 dates | too few to promise |
| Venerated by which church, in Wikidata | almost none | "religion" is the saint's own, not who venerates them |

"A real source" means more than "imported from Wikipedia". Wikidata also links 45% of them to
the Orthodox Encyclopedia (pravenc.ru), a citable place to check candidates by hand.

So the first release can fill life dates, places, names and commemorations by import. Types
need our own reading of titles ("Hieromartyr ..."), then review. Glorification dates start
mostly blank and are filled by hand.

**Churches' own calendars answer "venerated by".** oca.org has a page per commemoration, and
confirmed nearly every test saint for the OCA. Each church whose calendar we can read this way
fills in that church. It refuses fast requests, so it must be read slowly; facts only, never
its text.

**Good sources contradict themselves.** For Alexander of Svir's birth, oca.org says July 15,
"the Feast Day of the Prophet Amos", which is June 15. OrthodoxWiki repeats July 15; Wikidata
says June 15. This is why every fact keeps its evidence, and why disputes stay visible.

**Orthocal.** Its repository, which includes the calendar data, is under the MIT license. Its
about page says the Slavic data builds on Paul Kachur's orthodox_calendar project, and the
Greek data was compiled from antiochian.org and checked against goarch.org. It calls itself
not "authoritative or comprehensive". Before publishing a data set built on it, ask its author
about reuse, and cite the churches' own calendars wherever a fact matters.

## Not in the first version

Hymns, patronages, iconography, group members beyond the test cases, and feast ranks (great feast, polyeleos).

## Open

1. **Permission for the Greek calendar data.** See "What the sources can fill".
2. **Calendars of other churches** that can be read like oca.org's: Greek, Russian, Serbian,
   Romanian, Antiochian, Georgian.
3. **Which list of churches** the first release fills in. All are allowed; few have a source.
