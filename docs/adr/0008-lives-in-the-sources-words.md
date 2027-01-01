# 0008. Lives are the sources' own words

Accepted 2026-12-29. Lives in `saint_story.py`.

**Context.** Descriptions were an article's first paragraph: when a saint is celebrated, not who they were.

**Decision.** Take whole paragraphs of the life from the article, about 1,500 to 4,000 characters, keeping the start of every part of
it. Leave out feast days, shrines, art, hymns and references. OrthodoxWiki wins when it tells a full story, otherwise Wikipedia.

Feast days an article states are kept apart as `stated_feast` claims and never served. One counts once a person accepts
it (`feast_text.py`).

**Rejected.** Summaries by an AI model: they can invent facts. Only preferring OrthodoxWiki's opening: covers a quarter of the saints.

**Consequences.** Some lives stay thin; `review` lists them.
