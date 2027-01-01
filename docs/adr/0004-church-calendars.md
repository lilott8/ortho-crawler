# 0004. Church calendars keep their own wording, and give facts only

Accepted 2026-12-29 (orthocal.info), 2026-12-30 (oca.org). Lives in `orthocal.py`, `oca.py`.

**Context.** Wikidata's feast days mix traditions and cover only notable saints. The calendars name everybody, but as
bare strings without ids, such as "St Athanasius the Great, Patr. of Alexandria".

**Measured.**

- 908 names in the Slavic calendar, 1,622 in the Greek, 1,631 together. Only 2 moved between 2024 and 2025, and both are
  rubrics. February 29 has a saint, so the year read must be a leap year.
- The Julian endpoint gives the same days 13 days later: nothing new.
- Looking names up automatically fails. Wikidata's search found nothing for 20 of 22. Wikipedia's full-text search was wrong about
  half the time, without a sign of it: "Helikonis the Martyr" became the Hungarian poet Ferenc Kazinczy.

**Decision.**

- The string is the identity, unchanged, and `qid` stays empty. `dedupe` joins it later ([0005](0005-join-names-automatically.md)).
- Only dates and names are taken. orthocal's `stories` and oca.org's texts are never fetched or kept.
- Each tradition is a source of its own. The greatest saints are only in orthocal's `feasts`, among movable days, so those on
  the same date in two years are taken.
- oca.org is read one request per 10 seconds, ten minutes a run. Days not read yet withdraw nothing. It is the first source that
  names one church; 889 of 1,198 approved saints had none on record.

**Consequences.** A saint may be exported with a feast day but no Wikidata id. Movable feasts are missing. A name changed by a calendar
leaves the old row behind. orthocal calls itself not authoritative.
