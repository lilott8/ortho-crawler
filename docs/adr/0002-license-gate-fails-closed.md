# 0002. The license gate fails closed; facts are exempt

Accepted 2026-07-18. Lives in `license_gate.py`, `saint_ledger.py`.

**Context.** The data is meant for redistribution, and sources mix free and unfree material.

**Decision.** What the gate can't positively clear is quarantined: kept, never served. Icons are judged one by one on every
run, and only `approved` ones are downloaded and served. Prose is withheld while its license is unknown, and always carries
a credit. Names, feast days and Wikidata's CC0 descriptions are facts and need none.

An override wins over the gate, a single record's before a rule for its type. It can widen what is cleared, but never drop
the credit.

**Consequences.** WikiArt is crawled but all of it is quarantined: its gate is a stub, because we have no key and don't know whether
it gives a death year or license. ICONSAINT's labels are noisy, so its images may serve while their saint stays open.

For the data set, [0012](0012-license-on-evidence.md) adds a rule for facts.
