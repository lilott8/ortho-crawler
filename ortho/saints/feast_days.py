"""What we know about feast days (``MM-DD``) and the two calendars they are kept on.

We store and serve the date of a feast kept on the Gregorian calendar, as orthocal gives
it. Kept on the Julian one it falls 13 days later, which is added when shown.
"""

from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache
from typing import Iterable, Set

from ortho.saints import oca
from ortho.saints.orthocal import is_orthocal_source

CURATED = "curated"         # the source of corrections made by a person


def is_calendar(source: str) -> bool:
    """Whether a source is a church's calendar: dates on the Gregorian one, kept by somebody."""
    return source == oca.SOURCE or is_orthocal_source(source)


def gives_gregorian(source: str) -> bool:
    """Whether this source's dates are surely Gregorian; others mix in Julian ones."""
    return source == CURATED or is_calendar(source)


def to_julian(day: str) -> Set[str]:
    """A Gregorian MM-DD as the Julian calendar reads it, 13 days earlier: 05-11 is 04-28.
    Two answers in early March, depending on the leap year."""
    out = set()
    for year in (2023, 2024):
        try:
            gregorian = date(year, int(day[:2]), int(day[3:]))
        except ValueError:
            continue                # February 29 in 2023, or not a date at all
        out.add((gregorian - timedelta(days=13)).strftime("%m-%d"))
    return out


def julian_copies(claims: Iterable[dict]) -> Set[str]:
    """Which of one saint's feast days are another of them kept on the Julian calendar.

    We serve the date of a feast kept on the Gregorian calendar (04-28). Kept on the Julian
    one it falls 13 days later (Gregorian 05-11), and Wikidata mixes those in unlabelled.
    Having both is the proof. Calendars and the operator never give the later one, so what
    they say is never a copy."""
    claims = list(claims)
    days = {c["value"] for c in claims}
    sure = {c["value"] for c in claims if gives_gregorian(c["source"])}
    return {d for d in days - sure if to_julian(d) & days}


def feast_divergences(claims, qid_by_id=None):
    """(name, qid, the calendars' dates, other dates) where the two sets share nothing.

    `feast_day` is a union field, so a calendar can only *add* a date — it can never
    correct a wrong Wikidata P841 one, and the saint ends up commemorated twice a
    year with one of them wrong. Total disagreement is the signal that a curated
    `feast` correction is needed. Curated claims are excluded: the operator
    already ruled there, and re-listing it would nag forever. So are Julian
    copies, which aren't served.
    """
    qid_by_id = qid_by_id or {}
    copies = copies_by_saint(claims)
    by_saint = {}
    for r in claims:
        if r["source"] == CURATED or r["value"] in copies[r["saint_id"]]:
            continue
        e = by_saint.setdefault(r["saint_id"],
                                {"name": r["canonical_name"], "id": r["saint_id"],
                                 "oc": set(), "other": set()})
        key = "oc" if is_calendar(r["source"]) else "other"
        e[key].add(r["value"])
    return sorted((e["name"], qid_by_id.get(e["id"]) or "",
                   sorted(e["oc"]), sorted(e["other"]))
                  for e in by_saint.values()
                  if e["oc"] and e["other"] and not (e["oc"] & e["other"]))


def copies_by_saint(claims) -> dict:
    """saint id -> the Julian copies among its feast days."""
    by_saint = {}
    for r in claims:
        by_saint.setdefault(r["saint_id"], []).append(r)
    return {i: julian_copies(rows) for i, rows in by_saint.items()}


def _apart(a: str, b: str) -> int:
    """Days between two MM-DD, around the year's end."""
    x, y = (date(2024, int(d[:2]), int(d[3:])).toordinal() for d in (a, b))
    return min(abs(x - y), 366 - abs(x - y))


@lru_cache(maxsize=None)
def days_relation(a: str, b: str) -> int:
    """3 = the same day, 2 = 12-14 apart (Julian and Gregorian), 1 = next to it, 0 = no.

    A hint that two names are one person, so it allows a day's slip either way, unlike
    :func:`to_julian`, which decides what we serve and must be exact."""
    gap = _apart(a, b)
    return 3 if gap == 0 else 2 if 12 <= gap <= 14 else 1 if gap == 1 else 0
