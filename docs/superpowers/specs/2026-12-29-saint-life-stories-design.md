# Saint descriptions that tell the life

**Why:** descriptions are the article's opening paragraph, so they say when a saint is
celebrated, not who they were. Goal: text you can learn from. Failure: filler, invented
facts, or the wrong saint's life.

## Approaches

- **Take the life from the article body, in the source's words (chosen):** both sources
  already have it, credit stays simple, and nothing is invented.
- **AI-written summaries:** smoother, but can invent facts and needs a paid dependency.
- **Only prefer OrthodoxWiki's intro:** smallest change, but covers a quarter of the saints
  and still drops everything below the first heading.

## Design

- Text = short "who they were" from the intro, then the life in whole paragraphs,
  about 1,500-4,000 characters. Never cut mid-sentence.
- Long lives keep the start of every part of the life, not just the youth.
- Dropped: sentences that only give feast days or shrines, and sections on names,
  veneration, art, references, hymns, popular culture and other religions.
- OrthodoxWiki wins when it tells a real story; otherwise Wikipedia.
- "Apostle Jason" matches "Jason of Thessalonica", but only when that saint has no
  exact match and is known to be a biblical figure.
- `review` lists approved saints whose text is still thin.
- Approvals don't change: the automatic saint rule keeps reading the intro only.
- No schema change and no extra requests. Before/after for about 10 saints is shown
  before the real database is touched.
