# One calendar for feast days

**Why:** the app shows some feasts twice, 13 days apart, or only on the later date. Wikidata
mixes the dates of Gregorian and of Julian observance, and almost never says which is which (1012 of 1275 claims carry no qualifier at all).

**Stored form:** `saints.feast_day` holds the date (`MM-DD`) of a feast kept on the Gregorian
calendar, the one orthocal gives. Kept on the Julian calendar, the feast falls 13 days later
in Gregorian terms; that is worked out when it is shown. Example: Jason is `04-28`, and Julian
April 28 is Gregorian May 11. Revised Julian counts as Gregorian (identical until 2800). No
schema change.

**Rule** (`saint_ledger.julian_copies`): when the served column is rebuilt, a date is left
out if the same saint also has the date 13 days earlier. A date from orthocal or from a
correction is never left out. Claims stay in the ledger untouched, so nothing is lost.
Measured on 2026-12-30: 31 dates of 30 approved saints, each read by eye.

**What the rule can't prove** goes to a person: `review` lists a date when orthocal
commemorates somebody of that first name 13 days earlier, and nobody of that name on the day
itself. Right for Jason (05-11 is 04-28), wrong for Alexius of Rome, so never automatic.
`corrections.feast` settles it: `days` + `remove` to move it, or `days` with the date itself
to confirm it.

**Approaches considered**
- One Gregorian date, offset when shown (chosen): cannot drift apart, matches orthocal.
- Store both dates: two values to keep in step, and the same question of which is which.
- Label each date Julian or Gregorian: most labels would be guesses.

**Not covered:** Catholic-only dates, and a Julian setting in the app.
