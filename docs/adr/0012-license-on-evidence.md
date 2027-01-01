# 0012. License and credit sit on evidence; unknown is flagged

Accepted 2026-12-31. Lives in `dataset_sources.py`, `dataset/sources.json`. Replaces an earlier rule that evidence
without a license is refused.

**Context.** Only texts had a license. One fact can have several sources on different terms. And all 1,460 saints then confirmed
rested on orthocal.info or oca.org, neither of which has given terms: counting neither leaves 0.

**Decision.**

- Every piece of evidence has a license and a credit; `unknown` is an answer. A fact has neither: whether it may go out follows from its evidence.
- Each source has `may_release`: `yes`, `no` or `unknown`.
- Unknown is stored, used and **flagged, not hidden**. The owner settles each source as cleared, shown with the flag,
  held, or refused. A release stops while it uses an unsettled one.
- Without a license, whole texts and images aren't fetched, only title, maker, address and credit.
- A source's license is for what we take. orthocal's MIT covers its code, not its data.

**Rejected.** A license on the fact: wrong as soon as two sources agree. Refusing what has no license: nobody would see what exists.

**Consequences.** Our CC BY 4.0 doesn't cover evidence of unknown license, and a release labels it so. Ask a lawyer whether calendar
dates need permission at all.
