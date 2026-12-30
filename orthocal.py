"""orthocal.info calendar ingest — the fixed-Menaion feast-day source.

Design, and the live-API measurements behind every decision here, are in
``docs/orthocal-calendar-prd.md``. The short version:

* Only the per-day ``saints[]`` array is ingested. It is genuinely cyclical
  (908 distinct strings in 2024; exactly 2 moved between 2024 and 2025, both
  liturgical rubrics). ``feasts[]``/``titles[]`` are Paschal-cycle and are not.
* Gregorian only — ``/api/julian/`` returns the same commemorations shifted 13
  days onto civil dates, carrying no new MM-DD information.
* The month endpoint returns a whole month in one response and omits
  ``stories``, so a year costs 12 requests per tradition, not 366.
* Entries are bare strings with **no identifier**. Automated QID resolution was
  measured and rejected (see the PRD): the commemoration string itself is the
  identity, verbatim.
"""

from __future__ import annotations

import logging
import re
from typing import Dict, Iterable, List, Set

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
    r"|leavetaking\b"
    r"|apodosis\b)")

# Honorifics, ranks and epithet prefixes stacked in front of orthocal names:
# "Our Holy Father Innocent, Bishop of Irkutsk (1731)". Stripped repeatedly
# (they nest) to produce a short display form and a match key.
_HONORIFIC_RE = re.compile(
    r"^(?:st\.?|saint|holy|the\s+venerable|venerable|ven\.?"
    r"|our\s+(?:most\s+)?(?:holy|righteous|venerable|blessed)\s+(?:father|mother)"
    r"|blessed|bl\.?|rt\.?\s*blv\.?|right[-\s]believing|righteous"
    r"|hieromartyr|greatmartyr|great[-\s]?martyr|virgin[-\s]?martyr"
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
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.;:")
    if not cleaned or cleaned == (name or "").strip():
        return ""
    return cleaned


def normalize_commemoration(name: str) -> str:
    """Fold a name to a match key for *review candidates only*.

    Deliberately aggressive — it drops the dating parenthetical, which is often
    the only disambiguator (``Holy Martyr Anthony (2nd c.)`` and ``Anthony the
    Great`` are different people whose keys can collide). That is tolerable
    precisely because this key never drives an automatic merge: it only proposes
    candidates for a human to confirm via ``corrections.orthocal_qid``.
    """
    text = _strip_honorifics(_PAREN_RE.sub("", (name or "")).lower().strip())
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def build_commemoration_index(saints: Iterable[dict]) -> Dict[str, int]:
    """Map normalized name -> saint_id over {id, canonical_name, alt_names} rows.

    A key claimed by two different saints is dropped rather than assigned to
    whichever came first — same rule, and same reasoning, as
    ``saint_sources.build_name_index``: a wrong match is worse than a miss.
    """
    import json

    index: Dict[str, int] = {}
    ambiguous: Set[str] = set()
    for s in saints:
        names: List[str] = [s.get("canonical_name")]
        raw = s.get("alt_names")
        if raw:
            try:
                names += list(json.loads(raw))
            except (ValueError, TypeError):
                pass
        for name in names:
            key = normalize_commemoration(name) if name else ""
            if not key or key in ambiguous:
                continue
            if key in index and index[key] != s["id"]:
                del index[key]
                ambiguous.add(key)
                continue
            index[key] = s["id"]
    return index


# --- Fetching ----------------------------------------------------------------

def is_leap_year(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


async def fetch_tradition_year(http, year: int, tradition: str) -> Dict[str, Set[str]]:
    """{commemoration string -> {MM-DD, ...}} for one tradition, one year.

    12 requests (one per month). A month that fails after its retries is logged
    and skipped — one bad month must not sink the run, per the project's HTTP
    error policy — so the caller should treat a short result as partial.
    """
    out: Dict[str, Set[str]] = {}
    for month in range(1, 13):
        url = f"{API_BASE}/{tradition}/gregorian/{year}/{month}/"
        try:
            days = await http.get_json(url)
        except Exception as exc:  # noqa: BLE001 - one bad month must not sink the run
            log.warning("[calendar] %s %d-%02d fetch failed, skipping: %s",
                        tradition, year, month, exc)
            continue
        for day in days or []:
            md = f"{int(day['month']):02d}-{int(day['day']):02d}"
            for name in day.get("saints") or []:
                name = (name or "").strip()
                if not name or is_rubric(name):
                    continue
                out.setdefault(name, set()).add(md)
        log.debug("[calendar] %s %d-%02d: %d commemoration(s) so far",
                  tradition, year, month, len(out))
    return out


def _demo() -> None:
    """Self-check for the string handling — the only non-trivial logic here.

    ponytail: asserts over a frozen sample of real orthocal strings, not a test
    framework. Run with `python3 orthocal.py`.
    """
    assert is_rubric("Presanctified Liturgy")
    assert is_rubric("Beginning of the Pentecostarion")
    assert is_rubric("Begin Nativity Fast")
    assert is_rubric("Begin Dormition Fast")
    assert is_rubric("Forefeast of Nativity")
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

    # Normalization folds honorifics + dating so review candidates surface.
    assert (normalize_commemoration("Holy Martyr Agnes of Rome (ca. 304)")
            == normalize_commemoration("Agnes of Rome"))
    assert (normalize_commemoration("Hieromartyr Blaise of Sebaste")
            == normalize_commemoration("Blaise of Sebaste"))

    # Ambiguous keys are dropped, not first-wins.
    idx = build_commemoration_index([
        {"id": 1, "canonical_name": "John of Damascus", "alt_names": '["John"]'},
        {"id": 2, "canonical_name": "John Chrysostom", "alt_names": '["John"]'},
    ])
    assert "john" not in idx
    assert idx[normalize_commemoration("John of Damascus")] == 1

    assert is_leap_year(2024) and not is_leap_year(2025)
    assert is_leap_year(2000) and not is_leap_year(1900)
    print("orthocal self-check OK")


if __name__ == "__main__":
    _demo()
