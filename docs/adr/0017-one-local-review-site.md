# 0017. One local review site; jobs run as processes

Accepted 2026-12-30. Lives in `curate.py`, `audit.py`, `runners.py`.

**Context.** One person owns the data set. They must see everything in it, know what needs attention, correct it, and run the jobs.

**Decision.**

- `curate`, on 127.0.0.1, does every review task and shows what a release would contain. New tasks go there, not in a new service.
- **Signing off is per saint and per icon.** It stores a digest of each fact seen, without its evidence: a changed text un-checks it,
  another source that agrees doesn't. An icon is signed off on its own page.
- A save is tried first on the whole data set, and refused if it would break a release that would otherwise pass.
- Jobs start as ordinary `main.py` processes, one at a time, because each has its own rate limiter. Their settings belong to the site;
  the config file is never written. Closing the site stops its run, so nothing crawls unseen.

**Rejected.** A hosted site: needs logins and a server that owns the decisions. A read-only report: can't edit. Jobs inside the site: a stuck one
couldn't be stopped. A job service: one more thing to run for one user.

**Consequences.** One reviewer, on one computer. Runs from a terminal or cron aren't seen. Nothing was signed off for icons approved before
this existed, as nobody recorded what was seen.
