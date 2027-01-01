# 0001. Sources write claims; a rule per field picks what is served

Accepted 2026-07-18. Lives in `saint_ledger.py`.

**Context.** Each source wrote its own rows, matched by exact name. Thousands of saints had no text, sources
never met, and nobody could say why a saint was empty.

**Decision.** A source writes *claims* about a saint to `saint_claims`. A rule per field then builds `saints.*`:

- one value (bio, description): the highest weight wins. Corrections always win.
- many values (names, feast days): all of them, by weight, without repeats.

Writing replaces everything that source said about the field, so a new run also removes what it withdrew. A saint is
identified by Wikidata id where there is one. OrthodoxWiki and the icon sources never create saints.

**Rejected.** One crawler for all sources: they only need to meet in the ledger. Merging when read: the read path
stays simple instead. Picking a set of "best" values for a single field: a slot needs one winner.

**Consequences.** A source can add a feast day but not correct another's. That needs a `feast:` decision with `remove`.
Images aren't claims; they stay in `icons`.
