# A site to audit and curate the data set

Status: **approved 2026-12-30**, sign-off per saint and per icon.

**Why:** the data set is meant for others to use and trust, and one person owns it. That person
has to see everything in it, know what needs attention, and correct it.

## Decided

- **Audited means per saint.** Read the page, fix what is wrong, then accept the rest with one
  button. Anything imported or changed later is unchecked again and brings the saint back.
- **Icons work the same way.** They aren't in the data set yet; only the sign-off is shared.
- **The existing page grows** (`curate`, on 127.0.0.1, no new dependencies). Every edit is a line
  in `decisions.jsonl`; only joining and separating saints also changes the database, at once.

## Approaches

1. **Grow `curate` (chosen).** One place for every review task, and the decisions file already
   survives imports.
2. **A hosted site.** Reachable anywhere, but needs logins and a server that owns the decisions.
3. **A generated read-only report.** Least work, but can't edit.

## Sign-off

`checked:<saint id>` or `checked:<icon key>`: `{"facts": {<fact id>: <digest>}, "on": "2026-12-30"}`.
The digest covers what the fact says, not its evidence or status, so another source that agrees
doesn't undo a check, but a changed text does. In the data set a checked `imported` fact becomes
`accepted`, which already means "checked by a person". An explicit `fact:` decision wins. After
a join, the checks of both saints count. The saint's shown name and kind are signed off too, as
`saint:<id>`.

For an icon, the "facts" are its title, description, license, credit, address and image bytes.
Approving an icon signs it off. The 20 icons approved earlier are unchecked, because nobody
recorded what was seen.

## Other new decisions

| Key | Fields | Why |
|---|---|---|
| `name:<saint id>` | `name` | Renames a saint in the data set; most confirmed saints have no Wikidata id, so `saint:` can't. |
| `place:<place id>` | `name`, `modern_country?`, `wikidata?` | Life events need places, and no import brings any. |
| `fact:<fact id>` | `moved_to` | The fact is about that saint instead. |
| `fact:<fact id>` | `same_as` | The same fact as another one of that saint, in other words. |
| any key | `"undo": true` | Withdraws a decision; the earlier lines stay as history. |

## Pages

- **Overview**: whether a release would pass, progress of the checks, completeness per field,
  the 366-day calendar, sources, churches, freshness. Every number opens the list behind it.
- **To do**: one queue per problem, most serious first.
- **Browse**: saints, calendar entries, facts, icons; search, filter, sort.
- **Saint**, **calendar entry**, **icon**: everything known with its evidence, and the edits.
- **History**: every line of the decisions file, newest first, and what the next release changes.
- **Approve**: the page there was, for the app's catalog and possible duplicates.

## Rules

- A save is tried first: the whole data set is built and checked with it, and it is refused if
  that breaks a release that would otherwise pass.
- A sign-off is refused if the saint changed since the page was loaded.
- New permanent ids are written down before the first decision that could name one.
- Charts show what is there: a field nobody imports shows 0%.

## Not included

Importing life dates and types (own plan), adding feast days by hand for saints without a
Wikidata id, logins, icons inside the released data set.
