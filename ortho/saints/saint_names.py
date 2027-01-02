"""Which names mean one saint: reading a name, and weighing two saints against each other. Pure.

"Saint Jason", "Jason of the Seventy" and "Jason of Thessolonica" are one man, and
"Peter of Damascus" is two. No single clue settles that, so it takes evidence
(``evidence``) and nothing that speaks against it (``conflict``), and for ``plan`` exactly one
saint it fits. ``dedupe`` carries the plan out; everybody else only asks.

Design: docs/adr/0005-join-names-automatically.md. Self-check: tests/test_dedupe.py
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from functools import lru_cache
from itertools import combinations
from typing import Collection, Dict, FrozenSet, Iterable, List, NamedTuple, Optional, Set, Tuple

from ortho.review import curation
from ortho.saints import oca
from ortho.saints.feast_days import days_relation
from ortho.saints.orthocal import strip_honorifics

# --- Reading a name ----------------------------------------------------------

_PAREN = re.compile(r"\(([^()]*)\)")
_BUILDING = re.compile(r"(?i)\b(?:monastery|convent|abbey|church|cathedral)\b")
_SEVENTY = re.compile(r"(?i)\bof (?:the )?(?:seventy|70)\b")
_WORD = re.compile(r"[^\W\d_]+")
# Words that say what a saint was, not which one: they never tell two apart.
_GENERIC = frozenset("""
    a an and the of in at on to from by for with his her their who son daughter mother father
    our st ss saint saints holy blessed bl righteous venerable ven most all praiseworthy
    martyr martyrs great greatmartyr hieromartyr protomartyr virgin apostle apostles
    seventy disciple prophet prophetess evangelist bishop archbishop abp patriarch patr
    metropolitan metr pope priest presbyter deacon deaconess protopresbyter archimandrite
    abbot abbess igumen monk nun hermit ascetic anchorite hesychast confessor unmercenary
    wonderworker wonder worker thaumaturgus enlightener equal king queen prince princess
    tsar emperor empress right believing rt blv first church biblical figure century
    monastic also called archangel archdeacon elder hierarch fool christ passion bearer new newly younger neomartyr """.split())
# These do tell two apart: "George the New" is somebody other than George.
_NEWER = re.compile(r"(?i)\b(?:new|younger|neo-?martyr)\b")
# A commemoration of something that happened, not another name for the person.
_EVENT = re.compile(
    r"(?i)\b(?:rel|relics?|repose|synaxis|translation|uncovering|finding|recovery|placing|"
    r"return|fall|commemoration|consecration|dedication|deposition|opening|conception|nativity|"
    r"miracles?|icon|council|appearance|exaltation|beheading|chains|protection)\b")
_PLURAL = re.compile(r"(?i)\b(?:ss|saints|martyrs|apostles|fathers|companions|unmercenaries|"
                     r"youths|brothers|sisters|disciples|sons|children|others|those|equals)\b")

# One spelling for the letters Greek, Latin and Slavic transliterations disagree on.
_SPELLING = [("ch", "c"), ("ph", "f"), ("th", "t"), ("ck", "c"), ("k", "c"), ("y", "i"),
             ("j", "i"), ("oi", "e"), ("oe", "e"), ("ae", "e"), ("ai", "e"), ("ei", "i"),
             ("z", "s"), ("ou", "u"), ("v", "b"), ("w", "b")]
_ENDING = re.compile(r"(?:ius|ios|eus|ian|us|os|as|es|is|on|o|e|a|i)$")
# Forms of one name that spelling rules can't connect.
_SAME_NAME = {fold: names[0] for names in (
    ("john", "ioannes", "ioannis", "ivan", "jovan"), ("james", "iakovos", "iacob", "jacob"),
    ("demetrius", "dimitry", "dmitry", "dimitri", "demetrios"), ("cyril", "kirill", "kyrillos"),
    ("arsenius", "arsenije", "arsenie"), ("barnabas", "varnava"),
    ("nicetas", "nikita"), ("basil", "vasily", "basilios"), ("sergius", "sergei", "sergios"),
    ("theodore", "fyodor", "feodor"), ("stephen", "stefan", "stephanos"),
    ("anthony", "antony", "antonios"), ("andrew", "andrei", "andreas"),
    ("lawrence", "laurence", "laurentius"), ("michael", "mikhail"),
    ("paraskeva", "paraskevi", "paraskeve", "parasceva"), ("gregory", "gregorios"),
    ("symeon", "simeon"), ("eudokia", "eudocia", "evdokia"), ("jonah", "jonas"),
    ("zosimus", "zosima", "zosimas"), ("sabbas", "sava", "savvas", "sabas"),
) for fold in names}


@lru_cache(maxsize=None)
def fold(word: str) -> str:
    """A word reduced to what its spellings share: Nikephoros and Nicephorus agree."""
    w = unicodedata.normalize("NFKD", word.lower()).encode("ascii", "ignore").decode()
    w = _SAME_NAME.get(w, w)
    for a, b in _SPELLING:
        w = w.replace(a, b)
    w = re.sub(r"(.)\1", r"\1", w)
    return _ENDING.sub("", w) if len(w) > 4 else w


def fold_first(word: str) -> str:
    """Like :func:`fold`, but Theodora stays apart from Theodore."""
    w = _SAME_NAME.get(word.lower(), word.lower())
    return fold(word) + ("+a" if w.endswith("a") and len(w) > 4 else "")


class Name(NamedTuple):
    first: str                      # folded first name, "" when there is none
    epithets: FrozenSet[str]        # folded words that say which one


# "among the Saints" and "Equal-to-the-Apostles" are said of one person.
_HONOUR = re.compile(r"(?i)\b(?:among the saints|equal[- ]to[- ]the[- ]apostles)\b")


def _join_roles(text: str) -> str:
    """Without the "and" between two things one person was: "Wonderworker and Bishop"."""
    def role(m: re.Match) -> str:
        before, after = (_WORD.findall(x) for x in (text[:m.end(1)], text[m.start(2):]))
        named = len(after) > 1 and after[1][0].isupper() and after[1].lower() not in _GENERIC
        if (m[1].lower() in _GENERIC and m[2].lower() in _GENERIC and
                (not named or all(w.lower() in _GENERIC for w in before))):
            return f"{m[1]} {m[2]}"
        return m[0]
    # "..., Wonderworker, and founder of a monastery"
    text = re.sub(r", and (?=[a-z]+ of\b)|, and\s*$", ", ", text)
    return re.sub(r"(\w+) (?:and|&) (?!his |her |the )(\w+)", role, text)


def is_group(name: str, people: Iterable[str] = ()) -> bool:
    """Several people. "Shanghai and San Francisco" joins places, so an "and" after
    "of" or "in" only counts before a first name from ``people``."""
    text = _join_roles(_HONOUR.sub("", _SEVENTY.sub("", _PAREN.sub("", name))))
    if (_PLURAL.search(text) or re.search(r"(?i)(?: and |& ?)(?:his|her)\b", text)
            or re.search(r"(?i)(?: and |& ?)(?:st|saint|martyr)\b", text.split(",")[0])):
        return True
    if re.search(r"& [A-Z]", text):
        return True     # "Nathaniel of Nitria & Pinouphrios of Egypt"
    main = text.split(",")[0]
    if any(fold_first(w) in people for w in re.findall(r" and ([^\W\d_]{4,})", main)):
        return True     # "Paul of Thebes and John Calabytes"
    if re.fullmatch(r"\w+(?:, \w+){2,}", strip_honorifics(text).strip()):
        return True     # "Isaac, Dalmatius, Faustus"
    return any(not re.search(r"(?i)\b(?:of|in|at|to)\b", part[:m.start()])
               for part in text.split(",") for m in re.finditer(r" and |&", part))


@lru_cache(maxsize=None)
def read_name(name: str) -> Name:
    # Keep the parenthetical's words out: they are dates and second spellings.
    text = strip_honorifics(_SEVENTY.sub("", _PAREN.sub(" ", name)).strip())
    if text.lower().startswith("of "):
        return Name("", frozenset())            # an office: "Archbishop of Serbia"
    words = _WORD.findall(text)
    words = [w for w in words if w.lower() not in _GENERIC and len(w) > 2]
    if not words:
        return Name("", frozenset())
    return Name(fold_first(words[0]), frozenset(map(fold, words[1:])))


def words_of(text: str) -> List[str]:
    return _WORD.findall(text)


def is_event(name: str) -> bool:
    """Something that happened, like a synaxis or relics found."""
    return bool(_EVENT.search(name))


def is_newer(name: str) -> bool:
    """Says "the New" or "the Younger", so this is somebody other than who has the name without it."""
    return bool(_NEWER.search(name))


def mentions(name: str, first: str) -> bool:
    """Whether a commemoration, of one or of several, names somebody called ``first``."""
    return any(fold_first(w) == first for w in _WORD.findall(name) if w.lower() not in _GENERIC)


def _years(name: str) -> Optional[Tuple[int, int]]:
    """The span of years a name's parenthetical gives, "(1731)" or "(4th c.)"."""
    text = " ".join(_PAREN.findall(name))
    if re.search(r"(?i)\bB\.?C", text):
        return None
    centuries = [int(c) for c in re.findall(r"\b(\d{1,2})(?:st|nd|rd|th)\b(?!\s*OC)", text)]
    years = [int(y) for y in re.findall(r"\b(\d{2,4})\b", re.sub(r"\w+\.? \d+ OC", "", text))]
    spans = [((c - 1) * 100, c * 100) for c in centuries] + [(y, y) for y in years if y > 31]
    return (min(a for a, _ in spans), max(b for _, b in spans)) if spans else None


def titles_of(name: str) -> List[str]:
    """What to look a name up as. One word left over isn't enough: "Jonah, Metropolitan
    of Moscow" is not the prophet Jonah."""
    plain = re.sub(r"\s+", " ", _PAREN.sub("", name)).strip(" .,")
    short = strip_honorifics(plain)
    titles = [plain] + [t for t in (short, short.split(",")[0]) if " " in t]
    return [t[:1].upper() + t[1:] for t in dict.fromkeys(titles)
            if t and not re.search(r"[|#<>\[\]{}]", t)]


# --- A name as a key ---------------------------------------------------------

_NAME_PREFIX_RE = re.compile(r"^(?:st\.?|saint|holy|the\s+venerable|venerable)\s+",
                             re.IGNORECASE)


def normalize_name(name: str) -> str:
    """Fold a saint name to a match key: lowercase, drop honorific prefixes and
    punctuation. Deliberately lossy — enrichment matching is low-stakes."""
    n = (name or "").strip().lower()
    n = _NAME_PREFIX_RE.sub("", n)
    n = re.sub(r"[^a-z0-9 ]+", " ", n)
    return re.sub(r"\s+", " ", n).strip()


def build_name_index(saints) -> dict:
    """Map normalized name -> saint_id from rows of {id, canonical_name, alt_names}.

    Indexes the canonical name and every alias. A saint's own name beats another's
    alias: "John Scholasticus" is that patriarch, though it's also what John Climacus
    is sometimes called. Beyond that, a key claimed by two *different*
    saint ids is ambiguous (common with bare Wikidata aliases like "John", shared
    by many distinct Orthodox saints) and is dropped rather than assigned to
    whichever saint was seen first — a silent misattribution (one saint's bio
    attached under another's name) is worse than a missed match; QID resolution
    is the recovery path for the pages this costs."""
    own: dict = {}
    aliases: dict = {}
    for s in saints:
        for names, table in (([s.get("canonical_name")], own), (s["alt_names"], aliases)):
            for key in filter(None, map(normalize_name, names)):
                table.setdefault(key, set()).add(s["id"])
    index = {}
    for key, ids in {**aliases, **own}.items():
        if len(ids) == 1:
            index[key] = next(iter(ids))
    return index


# Titles only Scripture gives, so what's left of the name is a biblical figure's.
_BIBLICAL_TITLE = re.compile(r"^(?:apostle|evangelist|prophet|archangel)\s+", re.IGNORECASE)
_BIBLICAL = re.compile(
    r"\b(apostles?|disciples?|new testament|old testament|bible|biblical|seventy|prophets?|"
    r"archangel|gospels?|acts of|epistles?)\b", re.IGNORECASE)


def match_biblical_title(title: str, index: dict, about: dict) -> Optional[int]:
    """The saint an OrthodoxWiki page like "Apostle Jason" is about, or None.

    The bare name alone isn't enough: "Fortunatus" is also a sixth-century poet. So
    ``about`` (saint id -> what we know of them) has to say it's a biblical figure.
    """
    bare = _BIBLICAL_TITLE.sub("", title or "")
    if bare == title:
        return None
    saint_id = index.get(normalize_name(bare))
    return saint_id if _BIBLICAL.search(about.get(saint_id) or "") else None


# --- What we know about each saint -------------------------------------------

@dataclass
class Saint:
    name: str                               # canonical_name, unique
    qid: Optional[str]
    days: Set[str]
    names: Set[Name]                        # own name, aliases and merged names
    about: Set[str]                         # folded words of the opening text
    about_years: List[int]
    years: List[Tuple[int, int]]            # from the names' parentheticals
    group: bool
    event: bool
    newer: bool
    titled: bool                            # introduced as a saint, not a bare word
    biblical: Tuple[bool, bool]             # its title says so; its opening text does
    saintly: bool                           # its opening text calls it a saint
    firsts: Set[str]                        # first names, bare aliases included
    article: Optional[str] = None           # Wikipedia article its name leads to
    looked_up: str = ""                     # the part of its name that led there
    blocked: Set[str] = field(default_factory=set)      # names it was declared not to be

    @property
    def own(self) -> Name:
        return read_name(self.name)


def build_saints(rows: Iterable[dict], articles: Dict[str, Tuple[str, str]],
                 different: Iterable[Tuple[str, str]] = ()) -> List[Saint]:
    """Main saints from ``all_saint_names(include_merged=True)`` rows and
    :func:`fetch_articles`. Saints with a QID are named after their article."""
    rows = list(rows)
    merged = defaultdict(list)
    for r in rows:
        if r["merged_into"]:
            merged[r["merged_into"]].append(r["canonical_name"])
    people = {read_name(r["canonical_name"]).first for r in rows} - {""}
    out = []
    for r in rows:
        if r["merged_into"]:
            continue
        name, others = r["canonical_name"], merged[r["id"]]
        # Only the opening: the rest of a life is full of other saints and places.
        about = f"{r['description'] or ''} {(r['bio_text'] or '')[:800]}"
        names = {read_name(name)} | {n for n in map(read_name, r["alt_names"] + others)
                                     if n.epithets}     # a bare alias fits too many people
        looked_up, article = articles.get(name) or ("", name if r["qid"] else None)
        out.append(Saint(
            name=name, qid=r["qid"], days=set(r["feast_day"]), names=names,
            about={fold(w) for w in _WORD.findall(about)},
            about_years=[int(y) for y in re.findall(r"\b\d{3,4}\b", about)],
            years=[y for y in map(_years, [name] + others) if y],
            group=is_group(name, people), event=is_event(name),
            newer=is_newer(name),
            titled=strip_honorifics(name) != name or bool(
                re.search(r"(?i)\b(?:apostle|prophet|martyr|saint|seventy)\b", name)),
            biblical=(bool(_BIBLICAL_TITLE.match(re.sub(r"(?i)^holy ", "", name))
                           or re.search(r"(?i)\b(?:seventy|the (?:apostle|prophet))\b", name)),
                      bool(_BIBLICAL.search(about))),
            saintly=bool(re.search(r"(?i)\b(?:saint|martyr|venerated|canoni[sz]ed)\b", about)),
            firsts={read_name(n).first for n in [name] + r["alt_names"] + others},
            article=article, looked_up=looked_up))
    ident = {k: s for s in out for k in (s.name, s.qid) if k}
    ident.update({o: ident[r["canonical_name"]] for r in rows if not r["merged_into"]
                  for o in merged[r["id"]]})
    for a, b in different:
        if a in ident and b in ident and ident[a] is not ident[b]:
            ident[a].blocked.add(ident[b].name)
            ident[b].blocked.add(ident[a].name)
    return out


# --- Comparing two -----------------------------------------------------------

def _days(a: Saint, b: Saint) -> Optional[int]:
    """How well the feast days agree (``days_relation``); None when one has none."""
    if not a.days or not b.days:
        return None
    best = max(days_relation(x, y) for x in a.days for y in b.days)
    # Without a QID both dates come from orthocal, which uses one calendar throughout.
    return 0 if best == 2 and not (a.qid or b.qid) else best


@lru_cache(maxsize=None)
def _alike(a: str, b: str) -> bool:
    """The same word, allowing a slip in a long one (Thessolonica)."""
    return a == b or (min(len(a), len(b)) >= 7 and SequenceMatcher(None, a, b).ratio() >= 0.85)


def shared(a: Iterable[str], b: Iterable[str]) -> Set[str]:
    b = list(b)
    return {x for x in a if any(_alike(x, y) for y in b)}


def same_year(a: Saint, b: Saint) -> bool:
    """An exact death year (not just a century) confirmed by the other side."""
    def confirms(p: Saint, q: Saint) -> bool:
        return any(lo == hi and (any(abs(lo - y) <= 3 for y in q.about_years)
                                 or any(x == z and abs(lo - x) <= 3 for x, z in q.years))
                   for lo, hi in p.years)
    return confirms(a, b) or confirms(b, a)


def conflict(a: Saint, b: Saint) -> bool:
    """Something says these are two people, whatever else agrees."""
    if (a.qid and b.qid) or b.name in a.blocked or a.name in b.blocked:
        return True
    if a.event or b.event or a.group != b.group:
        return True
    for lo, hi in a.years:
        for x, y in b.years:
            if hi < x - 10 or y < lo - 10:
                return True
    for p, q in ((a, b), (b, a)):
        if p.years and len(q.about_years) >= 1 and not q.years:
            early, late = min(q.about_years) - 60, max(q.about_years) + 80     # a birth, perhaps
            if all(hi < early or lo > late for lo, hi in p.years):
                return True
    return False


def _confirmed(a: Saint, b: Saint, beyond: Iterable[str] = ()) -> bool:
    """The text about one mentions the other's place, or its death year."""
    if same_year(a, b):
        return True
    known = set(beyond)
    return any(shared((w for w in q.own.epithets - known if len(w) >= 4), p.about)
               for p, q in ((a, b), (b, a)))


def _only_one_fits(short: Saint, full: Saint) -> bool:
    """``short`` ("Saint Jason") can be the roster's only Jason, ``full``. A surname
    would have been used, so only "Jason of/the ..." or plain "Jason" will do."""
    if short.own.epithets or not short.titled:
        return False
    if full.qid is None:
        return not short.days
    if short.biblical[0]:
        return full.biblical[1]
    return (not short.days and (full.saintly or full.biblical[1]) and
            (not full.own.epithets or bool(re.search(r" (?:of|the) ", full.name))))


# Sees with many saints of the same name: "John, Archbishop of Constantinople".
GREAT_SEES = frozenset(map(fold, (
    "constantinople", "rome", "alexandria", "antioch", "jerusalem")))


LIKELY = 3                      # of ``evidence``: a name and something else agree


def evidence(a: Saint, b: Saint, alone: Collection[str] = ()) -> int:
    """How surely two are one person: 0 = no, 1 = a human should look, higher = merge, from
    ``LIKELY`` on with more than a name. ``alone``: what ``only_ones`` gives for everybody."""
    if conflict(a, b):
        return 0
    days = _days(a, b)

    if a.article and a.article == b.article:
        # Wikipedia's editors say so. Trust it unless the feast days disagree and
        # nothing in the name backs it up: "Paul the Confessor" is two people.
        title = {fold(w) for s in (a.article, a.looked_up, b.looked_up) for w in _WORD.findall(s)}
        if (not a.group and not shared(a.firsts, b.firsts)
                and (a.saintly or b.saintly or _BUILDING.search(a.article))):
            return 1        # the article may be about another: Aglaida in Boniface's
        return 6 if days is None or days or _confirmed(a, b, title) else 1

    if a.group:
        mine, theirs = ({x.first} | x.epithets for x in (a.own, b.own))
        both = shared(mine, theirs)
        return 5 if days and len(both) >= 2 and len(both) >= min(len(mine), len(theirs)) else 0

    first = a.own.first
    if not first or not any(x.first == y.first for x in a.names for y in b.names):
        return 0
    newer = a.newer != b.newer and not same_year(a, b)
    epithet = any(x.first == y.first and shared(x.epithets, y.epithets)
                  for x in a.names for y in b.names)
    if epithet and same_year(a, b):
        # Without a feast day "of Russia, 1591" can also be a rival: False Dmitry.
        return 5 if days is not None or (a if a.qid else b).saintly else 1
    if days in (2, 3):
        if epithet:
            return 1 if newer else 5
        if newer or a.own.first != b.own.first:
            return 0
        if days == 2:
            return 3 if _confirmed(a, b) else int(not a.own.epithets and not b.own.epithets)
        if not a.own.epithets and not b.own.epithets:
            return 4
        return 3 if _confirmed(a, b) else 1
    if epithet and not newer and a.own.first == b.own.first:
        equal = len(a.own.epithets) == len(b.own.epithets) == len(
            shared(a.own.epithets, b.own.epithets)) > 0
        named = a.own.epithets - GREAT_SEES or same_year(a, b)
        if days == 1 or (days is None and equal and named):
            return 3
        # "Adrian of Poshekhonye, Yaroslavl" only says more than "Adrian of Poshekhonye".
        fewer = min(a.own.epithets, b.own.epithets, key=len)
        return int(equal or bool(named and fewer) and len(shared(fewer, a.own.epithets)) ==
                   len(shared(fewer, b.own.epithets)) == len(fewer))
    if days is None and not newer and first in alone and a.own.first == b.own.first:
        # The roster has one Jason, so "Saint Jason" is him.
        return 2 if _only_one_fits(a, b) or _only_one_fits(b, a) else 1
    return 0


def told_apart(claims: Iterable[dict]) -> List[Tuple[str, str]]:
    """Names oca.org means two saints by: side by side on one day, or on different days with
    nothing in common but the first name ("George of Mytilene", "George of Pisidia")."""
    by_day, by_first = defaultdict(set), defaultdict(set)
    for c in claims:
        if c["source"] == oca.SOURCE and c.get("field", "feast_day") == "feast_day":
            by_day[c["value"]].add(c["claimed_as"])
            by_first[read_name(c["claimed_as"]).first].add(c["claimed_as"])
    pairs = {p for names in by_day.values() for p in combinations(sorted(names), 2)}
    for first, names in by_first.items():
        for a, b in combinations(sorted(names), 2) if first else ():
            x, y = read_name(a).epithets, read_name(b).epithets
            if x and y and not shared(x, y) and not (is_event(a) or is_event(b)):
                pairs.add((a, b))
    return sorted(pairs)


def closeness(a: Saint, b: Saint) -> float:
    """How much of the shorter name is in the other, titles included, to choose between
    "Macarius the Great" and "Macarius of Alexandria" for somebody called the latter."""
    x, y = ({fold(w) for w in _WORD.findall(_PAREN.sub(" ", s.name)) if len(w) > 2} for s in (a, b))
    return len(shared(x, y)) / max(1, min(len(x), len(y)))


def only_ones(saints: List[Saint]) -> Set[str]:
    """First names that one person has: no two Wikidata ids, no two different epithets."""
    by_first = defaultdict(list)
    for s in saints:
        if not s.group and not s.event and s.own.first:
            by_first[s.own.first].append(s)
    out = set()
    for first, them in by_first.items():
        told = [s.own.epithets for s in them if s.own.epithets]
        if (sum(bool(s.qid) for s in them) <= 1 and not any(s.newer for s in them)
                and all(shared(x, y) for x in told for y in told)):
            out.add(first)
    return out


class Plan(NamedTuple):
    merges: List[Tuple[str, str]]           # (name, main saint's name)
    unsure: List[Tuple[str, str]]           # pairs for a human


def plan(saints: List[Saint]) -> Plan:
    """What to merge, best evidence first. A name that fits two saints equally well
    is left alone, and so is one that conflicts with anybody already in the family."""
    alone = only_ones(saints)
    # Only saints sharing a first name or an article can match.
    blocks = defaultdict(set)
    for i, s in enumerate(saints):
        for key in {n.first for n in s.names if n.first} | {f"wiki:{s.article}"} - {"wiki:None"}:
            blocks[key].add(i)
        if s.group:
            for word in s.own.epithets:
                blocks[word].add(i)
    scores: Dict[int, Dict[int, int]] = defaultdict(dict)
    for block in blocks.values():
        members = sorted(block)
        for n, i in enumerate(members):
            for j in members[n + 1:]:
                if j not in scores[i]:
                    scores[i][j] = scores[j][i] = evidence(saints[i], saints[j], alone)

    family = {i: {i} for i in range(len(saints))}       # shared by all its members
    unsure = set()

    def at_odds(x: Set[int], y: Set[int]) -> bool:
        return any(conflict(saints[i], saints[j]) for i in x for j in y)

    for level in (6, 5, 4, 3, 2):
        for i, s in enumerate(saints):
            if any(saints[k].qid for k in family[i]):
                continue                                # the others come to it
            fits = {id(family[j]): j for j, e in scores[i].items()
                    if e == level and family[j] is not family[i]}
            mains = {k: j for k, j in fits.items() if any(saints[x].qid for x in family[j])}
            chosen = mains or fits
            targets = list(chosen.values())
            # Several fits are fine when they are all one person.
            clash = any(at_odds(family[p], family[q])
                        for n, p in enumerate(targets) for q in targets[n + 1:])
            if clash or any(at_odds(family[i], family[j]) for j in targets):
                unsure.update((s.name, saints[j].name) for j in targets
                              if not conflict(s, saints[j]))
                continue
            # Two who aren't the same can't both be this one: it's the one named most like him.
            rivals = [k for j in targets for k, e in scores[j].items()
                      if e >= 2 and k != i and family[k] is not family[i] and conflict(s, saints[k])
                      and not saints[k].qid
                      and closeness(saints[k], saints[j]) >= closeness(s, saints[j])]
            if rivals:
                unsure.update((s.name, saints[j].name) for j in targets)
                continue
            for j in targets:
                together = family[i] | family[j]
                for k in together:
                    family[k] = together

    merges = []
    for members in {id(f): f for f in family.values()}.values():
        main = min(members, key=lambda k: (saints[k].qid is None, k))
        merges += [(saints[k].name, saints[main].name) for k in sorted(members - {main})]
    for i, row in scores.items():
        # A loose end only: a name that found its saint has nothing left to settle.
        if len(family[i]) == 1 and not saints[i].qid:
            unsure.update((saints[i].name, saints[j].name) for j, e in row.items() if e == 1)
    # Each pair once, the saint with a QID second.
    by_name = {s.name: s for s in saints}
    index = {s.name: i for i, s in enumerate(saints)}

    def apart(a: str, b: str) -> bool:
        """Somebody the one was joined to is known not to be the other."""
        return any(saints[j].name in saints[i].blocked
                   for i in family[index[a]] for j in family[index[b]])
    unsure = {p for p in unsure if not apart(*p)}
    pairs = {tuple(sorted(p, key=lambda n: (by_name[n].qid is not None, n))) for p in unsure}
    return Plan(sorted(merges), sorted(pairs))


def maybe_known(rows: List[dict], claims: List[dict], decisions: Dict[str, dict]) -> Set[str]:
    """Names only oca.org gives that may belong to a saint we have under another one."""
    sources = defaultdict(set)
    for c in claims:
        sources[c["claimed_as"]].add(c["source"])
    new = {r["canonical_name"] for r in rows if not r["qid"] and not r["merged_into"]
           and sources[r["canonical_name"]] == {oca.SOURCE}}
    if not new:
        return new
    # Without asking Wikipedia, so that the same rows always give the same answer.
    found = plan(build_saints(rows, {}, list(curation.pairs(decisions, curation.DIFFERENT))
                              + told_apart(claims)))
    return new & {name for pair in found.merges + found.unsure for name in pair}


def why(a: Set[str], b: Set[str], article: Optional[str]) -> str:
    """What two feast day sets, and an article both names lead to, say about two saints."""
    if a & b:
        text = "Same feast day: " + ", ".join(sorted(a & b)) + "."
    else:
        text = "Feast days differ." if a and b else "No feast days to compare."
    return text + (f" Wikipedia sends both names to \u201c{article}\u201d." if article else "")
