"""Turns a whole encyclopedia article into the story of a saint's life.

An article's opening mostly says when a saint is celebrated; the life is further
down. This keeps the life, in the source's own words and whole paragraphs, and
drops what a reader can't learn from: feast dates (the app has them separately),
shrines, name origins, references, hymns.

Pure text in, text out. ``tell`` takes plain text with ``== Heading ==`` lines,
which is what Wikipedia's extracts API returns; ``plain_article`` makes the same
from OrthodoxWiki wikitext.
"""

from __future__ import annotations

import html
import re
from itertools import zip_longest
from typing import List, Optional, Tuple

MAX_CHARS = 4000
INTRO_CHARS = 1000      # the opening's share when the life alone would fill the space
STRETCHES = 5           # a long life is sampled from this many equal parts
STORY_CHARS = 1000      # shorter than this says who, not what happened

# Sections that aren't the life, matched on any word of the heading.
_SKIP = re.compile(
    r"^\W*sources?\b|\b(external|historical|other) sources?\b|"
    r"\b(see also|references?|notes?|footnotes?|citations?|links?|reading|"
    r"bibliography|literature|books|editions?|translations?|manuscripts?|publications?|"
    r"quot(es|ations?)|letters|gallery|archives?|annotations|articles|"
    r"names?|etymolog(y|ies)|terminology|historicity|historiography|"
    r"interpretations?|analysis|issue|ancestry|genealogy|family|honou?rs|"
    r"venerat(ion|ed)|devotions?|feasts?|commemorations?|sainthood|"
    r"canoni[sz]ation|glorification|relics|shrines?|tomb|patronage|cult|"
    r"hymns?|hymnography|troparion|kontakion|prayers?|readings|music|"
    r"icons?|iconography|art|artistic|depictions|portrayals|cultur(e|al)|fiction|film|"
    r"islam|islamic|druze|judaism|rabbinic|quran|bah[aá].?[ií]|mormonism|latter|"
    r"religions?|religious|perspectives|views|doctrines?|"
    r"symbolism|churches|places|lists?|timeline|patriarchate|controversies)\b", re.I)

# Sections sure to be the life; in a very long article they are all we use.
_LIFE = re.compile(
    r"\b(life|biograph\w*|biblical|new testament|old testament|gospels?|narrative|hagiograph\w*|"
    r"martyrdom|death|early years|childhood|ministry|reign|exiles?)\b", re.I)

# About the saint, but only wanted when there is little else.
_ASIDE = re.compile(r"\b(works?|writings?|identity|legacy|influence|theology|teachings?)\b", re.I)

# Present-tense statements about the cult. The past tense is usually story.
_CULT = re.compile(
    r"\bfeast[- ]?days?\b|\bfeast (is|falls)\b|"
    r"\b(is|are) (\w+ )?(commemorated|celebrated|venerated|honou?red|remembered|"
    r"recogni[sz]ed as (a )?saints?)\b|"
    r"\b(relics|remains|skull|shrine) (is|are)\b|\bpatron (saints? )?of\b|"
    r"\bcommemorates? (him|her|them)\b|\balso recogni[sz]ed by\b|"
    r"\bThis article (incorporates|or section)\b|https?://|\b(Roman Martyrology|calendar of saints|liturgical calendar)\b", re.I)

# Words that mark something happening in a life, for choosing what a long one keeps.
_EVENT = re.compile(
    r"\b(born|baptized|married|parents|mother|father|convert\w*|preach\w*|tonsured|monk|nun|"
    r"hermit|desert|ordained|consecrated|elected|founded|built|poor|appointed|deposed|recalled|heal\w*|miracles?|"
    r"vision|pray\w*|refused|confess\w*|arrest\w*|prison\w*|trial|tortur\w*|beaten|"
    r"exiled?|banish\w*|persecut\w*|sentenced|behead\w*|execut\w*|martyr\w*|killed|"
    r"died|buried|reposed)\b", re.I)
_ENDING = re.compile(r"\b(died|reposed?|behead\w*|executed|martyred|put to death|killed|"
                     r"gave up (his|her|their) souls?|shot|buried)\b", re.I)

_HEADING = re.compile(r"^(={2,6})\s*(.*?)\s*\1\s*$")
_SENTENCE_END = re.compile(
    r"(?<!\bSt\.)(?<!\bSS\.)(?<!\bSs\.)(?<!\bSts\.)(?<!\bFr\.)(?<!\bDr\.)(?<!\bMt\.)"
    r"(?<!\bca\.)(?<!\bc\.)(?<!\bb\.)(?<!\bd\.)(?<!\b[A-Z]\.)"
    r"(?<=[.!?])\s+(?=[^a-z\s])")


def is_story(text: Optional[str]) -> bool:
    """Whether there is enough here to learn something from."""
    return len(text or "") >= STORY_CHARS


def intro(article: str) -> str:
    """Everything before the first heading."""
    return re.split(r"^==", article, maxsplit=1, flags=re.M)[0].strip()


def tell(article: str) -> Optional[str]:
    """The life told by ``article``, or None when it has no prose at all."""
    opening, life = _parts(article, asides=False)
    if _size(opening + life) < STORY_CHARS:
        opening, life = _parts(article, asides=True)
    surely = _parts(article, asides=False, only=_LIFE)[1]
    if _size(surely) >= MAX_CHARS:
        life = surely
    if not (opening or life):
        return None
    if _size(opening + life) > MAX_CHARS and life:
        opening = _first(opening, INTRO_CHARS)
        life = _eventful(life, MAX_CHARS - _size(opening))
    return "\n\n".join(_first(opening + life, MAX_CHARS))


def _size(paragraphs: List[str]) -> int:
    return sum(len(p) + 2 for p in paragraphs)      # 2: the blank line between them


def _first(paragraphs: List[str], room: int) -> List[str]:
    """Leading paragraphs that fit; a single oversized one loses its last sentences."""
    kept: List[str] = []
    for p in paragraphs:
        if _size(kept + [p]) > room:
            break
        kept.append(p)
    if not kept and paragraphs:
        sentences = _SENTENCE_END.split(paragraphs[0])
        while len(sentences) > 1 and len(" ".join(sentences)) > room:
            sentences.pop()
        kept = [" ".join(sentences)]
    return kept


def _eventful(paragraphs: List[str], room: int) -> List[str]:
    """What fits of a long life: how it begins and ends, then the paragraphs where the
    most happens, taken in turn from each stretch of it so no period goes missing."""
    def events(i: int) -> int:
        return len({m.lower() for m in _EVENT.findall(paragraphs[i])})
    everyone = range(len(paragraphs))
    ending = max(everyone, key=lambda i: (bool(_ENDING.search(paragraphs[i])), i))
    total, before = _size(paragraphs), 0
    stretches: List[List[int]] = [[] for _ in range(STRETCHES)]
    for i in everyone:
        stretches[before * STRETCHES // total].append(i)
        before += len(paragraphs[i]) + 2
    for stretch in stretches:
        stretch.sort(key=lambda i: (-events(i), i))
    in_turn = [i for turn in zip_longest(*stretches) for i in turn if i is not None]
    chosen, used = set(), 0
    for i in [ending, 0] + in_turn:
        size = len(paragraphs[i]) + 2
        if i not in chosen and used + size <= room:
            chosen.add(i)
            used += size
    return [paragraphs[i] for i in sorted(chosen)] or _first(paragraphs, room)


def _parts(article: str, asides: bool,
           only: Optional[re.Pattern] = None) -> Tuple[List[str], List[str]]:
    """Prose paragraphs of the opening, and of the kept sections below it. ``only``
    keeps just the main sections with such a heading."""
    opening: List[str] = []
    life: List[str] = []
    current = opening
    skip_level = 0                      # inside a skipped heading of this level
    for line in article.splitlines():
        heading = _HEADING.match(line)
        if heading:
            level = len(heading[1])
            if not skip_level or level <= skip_level:
                skip = _SKIP.search(heading[2]) or (not asides and _ASIDE.search(heading[2]))
                if only and level == 2:
                    skip = skip or not only.search(heading[2])
                skip_level = level if skip else 0
            current = life
        elif not skip_level:
            p = _prose(line.strip(), first=not opening and current is opening)
            if p:
                current.append(p)
    return opening, life


def _prose(line: str, first: bool) -> Optional[str]:
    """The line without its cult sentences; None for lists, captions and verse. The
    article's first sentence stays whatever it says: it is who this is."""
    if len(line) < 10 or line[0] in ":;*#|!{}<" or line[-1] not in ".!?\"”’')]":
        return None
    sentences = _SENTENCE_END.split(line)
    return " ".join(s for i, s in enumerate(sentences)
                    if (first and i == 0) or not _CULT.search(s)) or None


def plain_article(wikitext: str) -> str:
    """OrthodoxWiki wikitext as plain text, one paragraph per line, headings kept.

    ponytail: regexes, not a parser; good enough for prose, which is all we keep.
    """
    text = re.sub(r"<!--.*?-->", "", wikitext or "", flags=re.S)
    text = re.sub(r"<ref[^>]*/>", "", text)
    text = re.sub(r"<(ref|gallery|table)\b[^>]*>.*?</\1>", "", text, flags=re.S | re.I)
    for nested in (r"\{\{[^{}]*\}\}", r"\{\|(?:(?!\{\||\|\}).)*\|\}"):
        prev = None
        while prev != text:                          # innermost first
            prev, text = text, re.sub(nested, "", text, flags=re.S)
    text = re.sub(r"\[https?://\S+\s+([^\]]+)\]", r"\1", text)
    text = re.sub(r"\[https?://\S+\]", "", text)
    # Plain links first, so a picture's caption has none left inside it.
    text = re.sub(r"\[\[(?!(?:Category|File|Image|[a-z]{2,3}):)(?:[^\[\]|]*\|)?([^\[\]|]+)\]\]",
                  r"\1", text)
    text = re.sub(r"\[\[[^\[\]]*\]\]", "", text)     # pictures, categories, languages
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"'{2,}|<[^>]+>", "", text)
    text = html.unescape(text).replace("\u00a0", " ")
    # A single newline continues a paragraph, except around headings and lists.
    text = re.sub(r"^([ \t]*[^\s=:;*#|!{}].*)\n(?=[ \t]*[^\s=:;*#|!{}])", r"\1 ", text, flags=re.M)
    return re.sub(r"[ \t]+", " ", text).strip()
