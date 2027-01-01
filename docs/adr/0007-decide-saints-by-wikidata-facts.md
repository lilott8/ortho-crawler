# 0007. Clear cases are decided from Wikidata's facts

Accepted 2026-12-29. Lives in `saint_rule.py`.

**Context.** Every link on a Wikipedia list is a candidate, towns and monasteries included. Sorting by hand stopped scaling after 475.

**Decision.** Approve or reject when Wikidata says it is a person, group or archangel, with or without evidence of sainthood. The rest
waits. Results are marked `"auto": true` and written only where no decision exists, so a person's always wins and nothing
flips. A failed lookup decides nothing. The rule reads an article's opening, not the life, or decisions would shift.

**Rejected.** Keywords: they accept 64 of 200 items rejected by hand. An AI model: a dependency for about 100 items. A fixed list: accurate but small.

**Consequences.** It finds saints, not Orthodox ones. For the data set, only a church's own evidence confirms a saint.
