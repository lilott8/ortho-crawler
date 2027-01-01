# 0006. One Gregorian date per feast

Accepted 2026-12-30. Lives in `feast_days.py`.

**Context.** Some feasts showed twice, 13 days apart. Wikidata mixes Gregorian and Julian observance, and 1,012 of its 1,275
claims don't say which.

**Decision.** `feast_day` holds the date of a feast kept on the Gregorian calendar. Julian observance is 13 days later, worked out when
shown and never stored. Jason is `04-28`; Julian observance makes it May 11. Revised Julian counts as Gregorian, as the two agree until 2800.

A date is left out when the same saint also has the one 13 days earlier, unless a calendar or a correction gave it. Claims stay in
the ledger. That hid 31 dates of 30 approved saints, each read by eye.

**Rejected.** Storing both dates: two values to keep in step. Labeling each: most labels would be guesses.

**Consequences.** What the rule can't prove is listed by `review`: it is right for Jason and wrong for Alexius of Rome. Dates kept only by
Catholics aren't told apart.
