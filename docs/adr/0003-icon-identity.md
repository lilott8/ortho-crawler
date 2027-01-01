# 0003. An icon is a source's address; no image matching

Accepted 2026-12-29. Lives in `icon_pipeline.py`, `content_store.py`.

**Context.** The same image appears in many sources, sizes and encodings.

**Decision.** An icon is `(source, uri)`, and the latest version of it wins. Hash and ETag are attributes, never keys to
merge by. Icons and saints are linked many to many, only to saints we already have. Nothing is fetched again unless
`recrawl_after` or `--force-recrawl` says so.

**Rejected.** Exact hashes across sources: every re-encoding has a new one. Perceptual hashes: they would merge genuine
variants.

**Consequences.** The catalog can show one image twice. Identical bytes still share one file on disk. Links guessed from a
title find few saints; Commons' own "depicts" statements (P180) would find more, if that is ever needed.
