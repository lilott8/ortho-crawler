# 0013. New crawlers write to one table, and ids join people

Accepted 2026-12-31. Lives in `people_sources.py`, `people.py`, `page_match.py`, `work_sources.py`.

**Context.** Tables of their own for people, books, topics and links would be a dozen in each of two database schemas.

**Decision.** A new crawler writes what its source states, unchanged, to `source_record`. The builder matches it to people and works.

People are joined by a decision or a shared id, **never by a name**. A name makes a lead for the review site, and whoever has
one waits. patristic.io's facts are only `suggested`.

**Measured.**

- Wikidata's page numbers for OrthodoxWiki agreed with exact names 115 times of 115.
- Likely leads by name were right 121 times of 123. The two wrong ones are why a person decides.
- One of patristic.io's 192 ids was wrong: Isaac of Nineveh pointed to a city in Tokyo.
- A newcomer with an id can still be a saint we have, as 1,840 confirmed saints carry none.
- Ties read out of OrthodoxWiki's prose: 84, and noisy. Not read.

**Consequences.** Pages on Scripture need a saint category or a decision before they give anybody a life; otherwise Jesus and the
Gospels would get one.
