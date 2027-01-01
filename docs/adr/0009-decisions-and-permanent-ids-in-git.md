# 0009. Decisions and permanent ids live in git

Accepted 2026-12-30. Lives in `curation.py`, `saint_ids.py`. Replaces `corrections` in the config and `curation.json`.

**Context.** The database can be crawled again. What people decided, and ids others have saved, can't.

**Decision.**

- Every decision is one line in `decisions.jsonl`. Lines are added, and the last one for a key wins. An impossible
  line stops the run and is named. The README has the table of keys.
- Ids are handed out once, in committed files, and never changed or reused. A joined record keeps its id, which
  points to the other. New ids are written down before the first decision that could name one.
- The letter says how somebody came in, not what they are: a `p` who turns out to be a saint keeps it. Places have `g`, as `p` was taken by people.
- A fact's id is made from what it says (`name:s000001:Amos`), so it can be decided on before and after any rebuild.

**Consequences.** Never change: ids, how fact ids are made, `dataset.digest`, and the app's `saint:` and `icon:` keys. That is why the
table `commemoration_saint` keeps its old name.
