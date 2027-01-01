# 0015. A book is the work; which library may add what

Accepted 2027-01-01. Lives in `works.py`, `work_sources.py`, `open_library.py`, `dataset/readings.jsonl`.

**Context.** Of 2,378 items Wikidata gives our people, 964 are editions or translations. Libraries list mostly printings.

**Decision.**

- A record is a work. Translations and printings belong to it. Songs, manuscripts and books of the Bible aren't books here.
- A book never brings in its author. Anonymous works are kept.
- Works join by id or decision. A library's book joins one by the same author only when exactly one has its title.
- **Library of Congress** adds works for writers Wikidata has none of, and English titles of modern writers: 231 books, about 47 of 50 right.
- **Open Library** adds topics and leads, never books: only 38 of 50 were right. Its monthly files are read, never its API, which
  forbids bulk use. An author is ours by id only.
- **CCEL** has no crawler. Its volumes don't change, and only 16 of 98 titles match by themselves, so our own list pairs
  134 works with their addresses.

**Rejected.** Editions as records with ids: two thirds don't say of what. Only "where can it be read" is kept, with the address in the fact's
id. The library's grouping of translations: 2 of 6 were wrong. Lists of works in wiki pages: many are books *about* the person.

**Consequences.** Two authors hold 28% of Wikidata's works, and 2 of 227 authors are women. Reports show works per author, or
coverage would look like importance. 12 busy names are cut off at the library's 250 records.
