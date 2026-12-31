# Evidence for the saints: a church's own calendar, life dates, fewer duplicates

Status: **chosen by the user on 2026-12-30** ("1, 2, 3", in one pull request).

**Why:** of the 1,198 saints approved for the app, 889 have no Orthodox church on record, and no
saint has a life date. For 729 of the 889 the calendars we read hold nothing similar, so better
matching alone can't confirm them.

## What is built

1. **`life`**: birth and repose, with places, from Wikidata (CC0), for every saint with a QID.
2. **`oca`**: the calendar of the Orthodox Church in America, from oca.org. The first source that
   names one church.
3. **`dedupe`** joins what the new calendar brings, and a saint only oca.org names is held back
   while it may be somebody we already have.

## Approaches

- **Claims in the ledger, like every other source (chosen).** Nothing new to store or migrate;
  `dedupe`, `curate` and the data set already read them.
- A table per kind of fact: clean, but two schemas to migrate for what `dataset` rebuilds anyway.
- Matching oca.org straight to saints while importing: hides the judgement, and can't be undone.

## Rules

- **oca.org:** its robots.txt asks for 10 seconds between requests, so one at a time and no
  faster. Only the title and number of each entry are kept, never its text or pictures, which
  are "all rights reserved". Each day's entries are saved to a folder. A run reads ten
  minutes' worth and imports the days it has, so nobody waits for the two hours it all takes.
- **Movable feasts:** only an entry on the same date in both years is imported.
- **Dates** are written as EDTF with the calendar Wikidata states. What can't be written
  exactly is left out, not rounded.
- **Two different dates or places for one event are `disputed`** until a person accepts one.
  A vague date that includes an exact one is not a disagreement; the exact one is kept.
- A failed request never removes what an earlier run found.

## Not included

Other churches' calendars, types of saints, members of groups.
