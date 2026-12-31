# Collapse different names for one saint

**Why:** sources name the same person differently ("Saint Jason", "Jason of the Seventy",
"Jason the Apostle", "Jason of Thessolonica"), and each name becomes its own saint.
Goal: one entry per person, as often as can be done safely. Failure: two people merged.

This replaces the "calendar saints are merged only by an operator" rule. That rule came
from measuring Wikidata *search*; Wikipedia *redirects* and feast days were not tried.

## Approaches

- **Merge automatically on strong evidence, undoable (chosen).**
- **Only list candidates in `review`:** safest, but hundreds of pairs to check by hand.
- **Delete the duplicate:** can't be undone, and the next import creates it again.

## Design

- `dedupe` command (`--dry-run` to look first); also runs after `saints` and `calendar` in `all`.
- A merged saint keeps its row and claims, with `merged_into` naming the main saint. The
  main saint is served from the claims of all of them. Followers and icons move to it.
- The saint with a Wikidata id is always the main one, so published app ids never change.
- Merged automatically, when exactly one candidate fits:
  1. Wikipedia sends the full name to that article, and the feast days don't conflict
     (or do, but the death year or a place from the name confirms it);
  2. same feast day, same first name (any spelling), and a shared epithet;
  3. same feast day and first name, nothing else to tell them apart;
  4. same feast day and first name, and the main saint's opening text mentions the
     place or death year;
  5. no feast day to compare, and the roster has only one saint of that first name whom
     the bare name fits ("Saint Jason", not "Apostle Thaddeus" for a modern elder);
  6. same first name, epithet and death year, whatever the feast day.
- Never merged: two Wikidata ids, conflicting death years, "the New"/"the Younger" with
  someone without it, a group with one person, relic translations and similar events.
- Near misses go to `review` and to the `curate` page, whose answers are kept in `curation.json`. `corrections.same_saint` joins a pair, and
  `corrections.different_saints` keeps (or splits) one, for good.
- Feast days 12-14 days apart (the gap between Julian and Gregorian) count as the same day, unless both
  come from the calendar source, which uses one calendar throughout.
