# 0011. One record per person, saint or not

Accepted 2026-12-31. Lives in `dataset/schema.sql`, `people.py`. Replaces the data set's `saint` table and the separate
person record in the first design for books.

**Context.** The data set grew from saints to the people who built the church: writers, teachers, opponents.

**Decision.** Everybody is a `person`. Sainthood is a status worked out from evidence, and `included_for` says why they are here. All
ties are in one `link` table, pointing from who gave to who received. Groups and angels stay in `person`, as calendars commemorate them.

Somebody may come in through teaching, influence or ordination, but not through family: that would add 392 people, mostly
children and wives of rulers.

**Rejected.** Saint and person records joined by a pointer: a saint who wrote would have two names and two sets of dates, drifting
apart. Authors as saints: one missed check puts Plato in the app. A graph database: plain SQL is enough for thousands of links.

**Consequences.** Somebody glorified next year keeps their id and links. Women stay rare, so reports count them apart: 57 of 461
confirmed saints with a known gender.
