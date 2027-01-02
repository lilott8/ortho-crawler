# 0005. Names of one saint are joined automatically, undoably

Accepted 2026-12-29. Lives in `saint_names.py` (the rules), `saint_identity.py` (people's answers), `dedupe.py`. Replaces the rule that only a person joins calendar saints, which
rested on measurements of search, not of redirects and feast days.

**Context.** "Saint Jason", "Jason of the Seventy" and "Jason of Thessolonica" were three saints.

**Decision.** Two names are joined when exactly one saint fits, on evidence such as:

- Wikipedia redirects the full name there, and the feast days don't conflict, or a death year or place confirms it;
- same first name and feast day, with a shared epithet, place or death year, or nothing else to tell them apart;
- same first name, epithet and death year, whatever the day;
- no day to compare, and only one saint the bare name fits.

Never joined: two Wikidata ids, conflicting death years, "the New" with someone without it, a group with a person, or
events such as relics moved. Days 12 to 14 apart count as one, unless both come from a calendar.

The duplicate keeps its row, with `merged_into`; without it the next import would create it again. The
one with a Wikidata id is the main one, so ids in people's apps don't change. Near misses go to a person.

**Rejected.** Listing candidates only: hundreds to check by hand. Deleting duplicates: can't be undone.

**Consequences.** A wrong join is worse than a missed one, so a new rule needs a test case on each side.
