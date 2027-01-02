"""Reads out of an article the days its saint is said to be kept on.

What prose says is only a hint: somebody else's feast, or a birthday, is easily taken for
it. So this prefers to miss a day, and what it finds waits for a person, with its sentence.
"""

from __future__ import annotations

import re
from typing import List, Tuple

from ortho.dataset.dataset import DAYS

_MONTHS = ("January February March April May June July August September October November "
           "December").split()
_MONTH = "|".join(_MONTHS) + r"|(?:Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)\b\.?"
# With a year it's an event, not a feast; in "11/24 May" the month belongs to both.
_DATE = (rf"(?:(?:{_MONTH})\s+\d{{1,2}}(?!\d)|(?<!\d)(?<!\d/)\d{{1,2}}\s+(?:{_MONTH}))"
         r"(?!,?\s+\d{3,4}\b)")
_CUE = (r"\b(?:feast(?:[- ]days?)?(?! of\b)(?:\s+(?:is|are|falls))?|commemorat\w+|celebrat\w+|memory|"
        r"venerat\w+|remembered|observed|honou?red)\b")
# A day, and any that follow it in a list or in brackets.
_STATED = re.compile(rf"{_CUE}(?P<gap>[^;\n]{{0,100}}?)(?P<days>{_DATE}(?:\s*(?:,|/|\(|and|or|on)\s*)*"
                     rf"(?:{_DATE}(?:\s*(?:,|/|\(|and|or|on)\s*)*)*)", re.I)
# Between the two, these say that the date is about something else ...
_ELSE = re.compile(r"\b(born|birth|died|dies|death|reposed?|buried|burial|Liturgy|feast of)\b", re.I)
# ... and anywhere before it, that the day isn't this saint's own, or isn't ours.
_OTHER = re.compile(r"\b(another|translation|relics|uncovering|icons?|Sunday|Saturday|movable|moveable|Easter|Pentecost|"
                    r"Catholic|Roman Martyrology|Anglican|Episcopal|Lutheran|Coptic|Armenian|in the West)\b", re.I)
_SENTENCE = re.compile(r"(?<!\bSt\.)(?<!\bSts\.)(?<!\bFr\.)(?<!\bc\.)(?<!\b[A-Z]\.)(?<=[.!?])\s+(?=[A-Z])|\n+")


def _day(text: str) -> Tuple[int, int]:
    month = re.search(_MONTH, text, re.I)[0][:3].capitalize()
    return [m[:3] for m in _MONTHS].index(month) + 1, int(re.search(r"\d+", text)[0])


def _after(day: Tuple[int, int], days: int) -> Tuple[int, int]:
    month, d = day
    d += days
    length = 28 if month == 2 else DAYS[month - 1]
    return (month % 12 + 1, d - length) if d > length else (month, d)


def stated(article: str) -> List[Tuple[str, str]]:
    """[(MM-DD, the sentence that says so)], in the article's order. Of one feast on both
    calendars, 13 days apart, only the date the Gregorian-calendar churches keep."""
    found = {}
    for sentence in _SENTENCE.split(article):
        everywhere = [_day(d) for d in re.findall(_DATE, sentence, re.I)]
        for m in _STATED.finditer(sentence):
            gap = re.sub(r"\b(the day|anniversary) of (his|her|their) (death|repose)\b", "", m["gap"], flags=re.I)
            if _ELSE.search(gap) or _OTHER.search(sentence[:m.start("days")]):
                continue
            dates, rest = re.findall(_DATE, m["days"], re.I), sentence[m.end("days"):]
            dates += [more[1] for more in re.finditer(rf"\band on ({_DATE})", rest, re.I)
                      if not (_ELSE.search(rest[:more.start()]) or _OTHER.search(rest[:more.start()]))]
            days = [d for d in map(_day, dates) if 1 <= d[1] <= DAYS[d[0] - 1]]
            for d in days:
                d = next((other for other in everywhere if _after(other, 13) == d), d)
                found.setdefault("%02d-%02d" % d, sentence.strip())
    return list(found.items())
