# 0018. The app catalog is a separate, approved-only export

Accepted 2026-12-28. Lives in `export.py`, `main.py`. Replaces a single file with the images inside, and the `crawl --mode` command.

**Context.** The Android app needs a small file it can ship, apart from crawling and from the data set.

**Decision.**

- `export` writes only what `decisions.jsonl` approves, on top of the license gate, as a small SQLite file plus WebP images. Every
  entry has a credit. It is rebuilt in full each time.
- A saint passes the database's own threshold with a Wikidata id *or* a feast day, or 1,600 calendar saints would be missing. A bio without a
  license is left out even then. The app is stricter: an id and a credited bio.
- `main.py` has one subcommand per operation, named for the operation and not the vendor. Where to write is a flag, not a setting.

**Consequences.** `published/` is public once pushed: a data set release never goes there.
