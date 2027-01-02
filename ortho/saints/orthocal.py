"""orthocal.info calendar ingest — the fixed-Menaion feast-day source.

Design, and the live-API measurements behind every decision here, are in
``docs/adr/0004-church-calendars.md``. The short version:

* The per-day ``saints[]`` array is genuinely cyclical (908 distinct strings in
  2024; exactly 2 moved between 2024 and 2025, both liturgical rubrics).
* The greatest saints (Nicholas, George, Peter and Paul) are only in ``feasts[]``,
  mixed with days that move with Pascha. The ones on the same date in two years
  are taken. ``titles[]`` is Paschal-cycle and is not.
* Gregorian only — ``/api/julian/`` returns the same commemorations shifted 13
  days onto civil dates, carrying no new MM-DD information.
* The month endpoint returns a whole month in one response and omits
  ``stories``, so a tradition costs 24 requests, not 732.
* Entries are bare strings with **no identifier**. Automated QID resolution was
  measured and rejected (see there): the commemoration string itself is the
  identity, verbatim. ``dedupe`` later joins it to the saint it names.
"""

from __future__ import annotations

import logging
import re
from typing import Dict, Set, Tuple

log = logging.getLogger("ortho_scraper.orthocal")

API_BASE = "https://orthocal.info/api"

# The orthocal codebase (brianglass/orthocal-python) is MIT. Only facts — names
# and dates — are taken, so no license is consulted for what we write
# (`feast_day`/`alt_names` are FACT_FIELDS). Recorded on the source row anyway.
ORTHOCAL_LICENSE = "MIT"
ORTHOCAL_ATTRIBUTION = "Calendar data from orthocal.info"

# Source names in the `sources` table, one per tradition, so a claim's tradition
# stays recoverable via saint_claims.source_id without a new column.
SOURCE_PREFIX = "orthocal_"


def source_name(tradition: str) -> str:
    return f"{SOURCE_PREFIX}{tradition}"


def is_orthocal_source(name: str) -> bool:
    return bool(name) and name.startswith(SOURCE_PREFIX)


# --- Commemoration string handling ------------------------------------------

# Liturgical rubrics that ride along in `saints[]` but are not commemorations of
# anyone. Deliberately tiny: of the 68 non-person entries in the 1631-string
# union, only these are pure rubric. Relic translations, synaxes and council
# commemorations are real commemorations and flow through normally.
# ponytail: a module tuple, not a config knob — orthocal's rubric vocabulary is
# static. Promote to config only if it actually churns.
_RUBRIC_RE = re.compile(
    r"(?i)^(?:presanctified\s+liturgy"
    # "Beginning of the Pentecostarion", "Begin Nativity Fast" — the whole
    # begin/beginning family is rubric; no saint's name starts with it.
    r"|begin(?:ning)?\b"
    r"|(?:fore|after)feast\b"
    r"|eve\s+of\b|church\s+new\s+year\b"
    r"|sunday\b|what\s+happened\b"      # notes, not days that honour somebody
    r"|leavetaking\b"
    r"|apodosis\b)")

# Honorifics, ranks and epithet prefixes stacked in front of orthocal names:
# "Our Holy Father Innocent, Bishop of Irkutsk (1731)". Stripped repeatedly
# (they nest) to produce a short display form.
_HONORIFIC_RE = re.compile(
    r"^(?:st\.?|saint|holy|the\s+venerable|venerable|ven\.?"
    r"|(?:our\s+)?father\s+among\s+the\s+saints"
    r"|our\s+(?:most\s+)?(?:holy|righteous|venerable|blessed)\s+(?:father|mother)"
    r"|blessed|bl\.?|rt\.?\s*blv\.?|right[-\s]believing|righteous"
    r"|(?:father\s+)?and\b|passion[-\s]?bearer|new\s+hieromartyr"
    r"|great\s+new\s+martyr|hieromartyr|greatmartyr|great[-\s]?martyr|virgin[-\s]?martyr"
    r"|new[-\s]?martyrs?|monk[-\s]?martyrs?|martyrs?"
    r"|prophet|apostles?|equal[-\s]to[-\s]the[-\s]apostles"
    r"|hierarch|archbishop|bishop|patriarch|metr\.?|metropolitan|abbot"
    r"|confessor|unmercenar(?:y|ies)|nun|queen|king|prince(?:ss)?|tsar)"
    r"[\s,]+", re.IGNORECASE)

# Trailing/inline dating parentheticals: "(1731)", "(ca. 304)", "(4th c.)".
_PAREN_RE = re.compile(r"\s*\([^()]*\)")


def is_rubric(name: str) -> bool:
    """True for liturgical rubrics that must never become saint rows."""
    return bool(_RUBRIC_RE.match((name or "").strip()))


def _strip_honorifics(text: str) -> str:
    prev = None
    while prev != text:
        prev = text
        text = _HONORIFIC_RE.sub("", text).strip()
    return text


def clean_commemoration(name: str) -> str:
    """Short display form of a commemoration string, for the `alt_names` claim.

    ``Holy Martyr Agnes of Rome (ca. 304)`` -> ``Agnes of Rome``. Returns "" when
    cleaning leaves nothing, or when the result is just the input again (no point
    storing a duplicate alias).
    """
    cleaned = _strip_honorifics(_PAREN_RE.sub("", name or "").strip())
    cleaned = re.sub(r"^the ", "", re.sub(r"\s+", " ", cleaned).strip(" ,.;:"))
    if not cleaned or cleaned == (name or "").strip():
        return ""
    return cleaned


# --- Fetching ----------------------------------------------------------------

def is_leap_year(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


async def fetch_tradition_year(http, year: int, tradition: str) -> Tuple[Dict[str, Set[str]], Set[str]]:
    """({commemoration string -> {MM-DD, ...}}, months that failed, as "MM"), for one
    tradition and year.

    24 requests: each month of ``year``, and of the next year to tell which feasts
    are fixed. A month that fails after its retries is logged and skipped — one bad
    month must not sink the run, per the project's HTTP error policy — so the caller
    must not read a day missing from a failed month as gone.
    """
    failed: Set[str] = set()

    async def fetch(y: int, month: int) -> list:
        """[(MM-DD, day)], empty if the request failed."""
        try:
            days = await http.get_json(f"{API_BASE}/{tradition}/gregorian/{y}/{month}/")
        except Exception as exc:  # noqa: BLE001 - one bad month must not sink the run
            log.warning("[calendar] %s %d-%02d fetch failed, skipping: %s",
                        tradition, y, month, exc)
            failed.add(f"{month:02d}")
            return []
        return [(f"{int(d['month']):02d}-{int(d['day']):02d}", d) for d in days or []]

    def named(days: list, key: str) -> Set[Tuple[str, str]]:
        return {(name.strip(), md) for md, day in days for name in day.get(key) or []
                if name and name.strip() and not is_rubric(name)}

    out: Dict[str, Set[str]] = {}
    for month in range(1, 13):
        days = await fetch(year, month)
        # A feast on the same date in both years doesn't move with Pascha or the weekday.
        fixed = named(days, "feasts") & named(await fetch(year + 1, month), "feasts")
        for name, md in named(days, "saints") | fixed:
            out.setdefault(name, set()).add(md)
        log.debug("[calendar] %s %d-%02d: %d commemoration(s) so far",
                  tradition, year, month, len(out))
    return out, failed


def _demo() -> None:
    """Self-check for the string handling — the only non-trivial logic here.

    ponytail: asserts over a frozen sample of real orthocal strings, not a test
    framework. Run with `python3 -m ortho.saints.orthocal`.
    """
    assert is_rubric("Presanctified Liturgy")
    assert is_rubric("Beginning of the Pentecostarion")
    assert is_rubric("Begin Nativity Fast")
    assert is_rubric("Begin Dormition Fast")
    assert is_rubric("Forefeast of Nativity")
    assert is_rubric("Eve of Nativity") and is_rubric("Church New Year")
    assert is_rubric("What Happened to Valentine's Day?")
    assert is_rubric("Sunday before Theophany is read on this day")
    assert not is_rubric("Eve, the First Woman")
    assert not is_rubric("Synaxis of Archangel Gabriel")
    assert not is_rubric("Trans. Rel. Boris and Gleb")
    # A relic translation is a real (second) commemoration, never a rubric.
    assert not is_rubric("Finding of the relics of Zachariah the Prophet")

    cases = {
        "Holy Martyr Agnes of Rome (ca. 304)": "Agnes of Rome",
        "Our Holy Father Innocent, Bishop of Irkutsk (1731)": "Innocent, Bishop of Irkutsk",
        "St Athanasius the Great, Patr. of Alexandria": "Athanasius the Great, Patr. of Alexandria",
        "Ven. Alypius the Stylite": "Alypius the Stylite",
        "Prophet Jeremiah": "Jeremiah",
        "Holy and Right-believing the Empress Irene": "Empress Irene",
        "Holy Prince and Passion-Bearer Peter Yaropolk (1086)": "Peter Yaropolk",
        "Holy Father and New Hieromartyr Gregory of Neapolis": "Gregory of Neapolis",
        "Holy Great New Martyr Constantine of Hydra": "Constantine of Hydra",
        "Our Father among the Saints Basil the Great (379).": "Basil the Great",
        "Our Father among the Saints, Nikolai (Nicholas), Archbishop and Enlightener of Japan (1912)":
            "Nikolai, Archbishop and Enlightener of Japan",
        "Virgin Martyr Glyceria": "Glyceria",
        "Rt. Blv. Dimitry Donskoy": "Dimitry Donskoy",
        "Hieromartyr Euthymius of Sardis": "Euthymius of Sardis",
    }
    for raw, want in cases.items():
        got = clean_commemoration(raw)
        assert got == want, f"clean_commemoration({raw!r}) == {got!r}, want {want!r}"

    # No alias emitted when cleaning is a no-op (nothing to add).
    assert clean_commemoration("Apollinaria of Egypt") == ""
    assert clean_commemoration("20,000 Martyrs of Nicomedia") == ""
    # Group commemorations get shortened, not collapsed into noise.
    assert (clean_commemoration(
        "The Twenty Thousand Martyrs burned to death in their church in "
        "Nicomedia (ca. 304).")
        == "The Twenty Thousand Martyrs burned to death in their church in Nicomedia")

    assert is_leap_year(2024) and not is_leap_year(2025)
    assert is_leap_year(2000) and not is_leap_year(1900)
    print("orthocal self-check OK")


if __name__ == "__main__":
    _demo()
