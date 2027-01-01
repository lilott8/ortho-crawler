# 0010. The data set is typed facts with evidence, rebuilt each time

Accepted 2026-12-30. Lives in `dataset.py`, `dataset_build.py`, `dataset_release.py`.

**Context.** `saints` feeds one app. Others need to see where each fact comes from, and new kinds of facts must fit without a redesign.

**What the real data showed.** A calendar entry isn't a saint: it may name two, an event, or a sash. Good sources
contradict each other and themselves: Alexander of Svir died in 1533 or 1553. Saint Sava had three rows.

**Decision.**

- One table per kind of fact, and one shared `fact` and `evidence` for all. Disagreement is kept and shown.
- Fixed lists (churches, occasions, types) are data, not code.
- Built from scratch from the database and the decisions, so it has no migrations and no Postgres version.
- Only saints an Eastern Orthodox church keeps are `confirmed`. No decision can set that; it can only add the fact behind it.
- A release stops when a saint of the last one is gone without a reason.

**Rejected.** One generic table of statements: takes anything, checks nothing. More columns on `saints`: a column can't hold several
feasts, each with a church and a source.

**Consequences.** A new kind of fact is a table and a description of its columns. Each save on the review site pays for a full build.
