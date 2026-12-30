"""Turns what the database holds, and what people decided, into the data set's records.

Pure: the same input gives the same records, whatever its order. A saint is confirmed
when a calendar has an entry for them; an entry that names no one person (an event, an
object, several people) keeps its day but gets no saint until a decision says whose it is.
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from datetime import date
from typing import Dict, Iterable, List, NamedTuple, Optional

import curation
import saint_ids
from dataset import fact_key
from dedupe import is_group, read_name
from orthocal import API_BASE, SOURCE_PREFIX, clean_commemoration, is_orthocal_source, is_rubric

YEAR = 2024                 # any leap year: only for the address of a calendar day

# --- Reading a calendar entry ------------------------------------------------

# "Commemoration of the ...": what follows says what is commemorated.
_LEAD = re.compile(r"(?i)^(?:the |holy |most |precious |commemoration (?:of )?|remember?ance of |"
                   r"\d\w\w and |\d\w\w )+")
_THING = re.compile(r"(?i)\b(?:sash|belt|robe|chains|cross|image of christ)\b")
_RELICS = r"(?:rel\b|relics|head\b|honorable|sacred|precious)"
# What an entry that starts like this is about, first match wins.
_OCCASIONS = [(re.compile(rf"(?i)^(?:{pattern})"), occasion) for pattern, occasion in (
    (r"trans(?:l|lation)?\b", "relics_moved"), (rf"(?:placing|removal|return)\b.*{_RELICS}", "relics_moved"),
    (r"unc(?:overing)?\b", "relics_found"), (r"(?:finding|recovery)\b", "relics_found"),
    (r"relics\b", "other"), (r"repose\b|dormition\b|martyrdom\b|beheading\b", "repose"),
    (r"nativity\b", "birth"), (r"conception\b", "conception"), (r"synaxis\b", "synaxis"),
    (r"canonization\b|glorification\b", "glorification"), (r"(?:st\.? \S+ )?miracle\b", "miracle"),
    (r"(?:founding|dedication|consecration|opening)\b", "church_dedication"),
    (r"sash|robe|chains|image\b", "object"),
    (r"(?:sun|satur)day\b|burning\b|appearance\b|apparition\b|annunciation\b|circumcision\b|entry\b|"
     r"exaltation\b|meeting\b|procession\b|protection\b|theophany\b|transfiguration\b|veneration\b|"
     r"placing\b|great earthquake\b|council\b|\w+ ecumenical council\b", "other"))]


def occasion_of(title: str) -> str:
    """What the entry commemorates, "unspecified" when it just names somebody."""
    text = _LEAD.sub("", title)
    if re.match(r"(?i)(?:\w+ )?icons?\b", text):
        return "icon"
    found = next((occasion for pattern, occasion in _OCCASIONS if pattern.match(text)), None)
    if found is None:
        return "other" if _LEAD.match(title) and re.match(
            r"(?i)(?:the )?(?:commemoration|remember?ance)\b", title) else "unspecified"
    if re.search(r"(?i)\bicons?\b", text):
        return "icon"
    # "Placing of the Robe", "Finding the Cross"; not "... of St John of the Cross".
    if found in ("other", "relics_moved", "relics_found") and _THING.search(text) \
            and not re.search(r"(?i)\brel(?:ics)?\b", text):
        return "object"
    return found


_NUMBER = re.compile(r"(?i)(?:the |holy )*(?:\d|(?:two|three|four|five|six|seven|eight|nine|ten|"
                     r"(?:twen|thir|for|fif|six|seven|eigh|nine)(?:ty|teen)|\w+ (?:hundred|thousand))\b)")


def names_one_person(title: str, people: Iterable[str] = ()) -> bool:
    """``people``: first names, as ``dedupe.read_name`` gives them, to tell "of Thebes and
    John" from "of Shanghai and San Francisco"."""
    return (occasion_of(title) == "unspecified" and not is_group(title, people)
            and not is_rubric(title) and not _NUMBER.match(title))


# --- Building ----------------------------------------------------------------

class Built(NamedTuple):
    records: List[dict]             # in an order that can be loaded: saints before facts
    new_ids: List[dict]             # lines for saint_ids.append, once the release is good
    report: Dict[str, List[str]]    # what a person should look at


def _entry_id(text: str) -> str:
    return "c-" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def _seen(source: str, locator: str, claim: Optional[dict]) -> dict:
    return {"source": source, "locator": locator,
            "retrieved": str(claim["observed_at"])[:10] if claim else date.today().isoformat()}


def _calendar_page(tradition: str, day: str) -> str:
    return f"{API_BASE}/{tradition}/gregorian/{YEAR}/{int(day[:2])}/{int(day[3:])}/"


def _article(attribution: str) -> tuple:
    """(source, address) of the page a text was taken from."""
    url = re.search(r"https?://[^\s<>()]+(?:\([^\s<>()]*\))?", attribution)[0].rstrip(".,;")
    return ("orthodoxwiki" if "orthodoxwiki.org" in url else "wikipedia_en"), url


def _kind(name: str) -> str:
    return "angel" if "archangel" in name.lower() else "group" if is_group(name) else "person"


def build(saints: List[dict], claims: List[dict], bios: List[dict],
          decisions: Dict[str, dict], known_ids: List[dict]) -> Built:
    corrections = curation.corrections(decisions)
    row = {s["id"]: s for s in saints}
    names, by_saint = defaultdict(list), defaultdict(list)
    for s in saints:
        names[s["merged_into"] or s["id"]].append(s["canonical_name"])
    for c in sorted(claims, key=lambda c: (c["claimed_as"], c["field"], c["source"], c["value"])):
        by_saint[c["saint_id"]].append(c)
    bio = {b["id"]: b for b in bios if b["bio_text"] and b["bio_license"] and b["bio_attribution"]}
    first_names = {read_name(s["canonical_name"]).first for s in saints} - {""}
    report = {"unlinked": [], "no_church": []}

    # Which saints there are, and what the calendars say of each.
    entries, chosen = {}, []                    # row id -> its calendar claims; row ids
    for id_, s in row.items():
        if s["merged_into"]:
            continue
        entries[id_] = [c for c in by_saint[id_]
                        if c["field"] == "feast_day" and is_orthocal_source(c["source"])
                        and not is_rubric(c["claimed_as"])]
        titles = {c["claimed_as"] for c in entries[id_]}
        if s["qid"]:
            ruled = decisions.get(curation.saint_key(s["qid"]), {})
            is_saint = ruled.get("status") != curation.REJECTED
        else:
            is_saint = any(names_one_person(t, first_names) for t in titles)
        if is_saint:
            chosen.append(id_)
        else:
            report["unlinked"] += titles
    # Wikidata ids first, oldest first, so that new ids don't depend on row numbers.
    chosen.sort(key=lambda i: (int(row[i]["qid"][1:]) if row[i]["qid"] else float("inf"),
                               row[i]["canonical_name"]))
    ids, new_ids = saint_ids.assign(known_ids, [
        [row[i]["qid"]] * bool(row[i]["qid"]) + sorted(names[i]) for i in chosen])

    people, plain, facts, listed = [], [], {}, set()

    def fact(record: str, evidence: dict, status: str = "imported", **fields) -> None:
        r = {"record": record, **fields, "status": status, "evidence": [evidence]}
        old = facts.setdefault(fact_key(r), r)
        if old is not r and evidence["locator"] not in {e["locator"] for e in old["evidence"]}:
            old["evidence"].append(evidence)

    def entry(id_: str, title: str) -> str:
        if id_ not in listed:
            listed.add(id_)
            plain.append({"record": "commemoration", "id": id_, "title": title})
        return id_

    # Every calendar entry, with a saint or without.
    for c in sorted((c for them in entries.values() for c in them),
                    key=lambda c: (c["claimed_as"], c["source"], c["value"])):
        tradition = c["source"][len(SOURCE_PREFIX):]
        fact("observance", _seen("orthocal.info", _calendar_page(tradition, c["value"]), c),
             commemoration=entry(_entry_id(c["claimed_as"]), c["claimed_as"]),
             church=f"{tradition}_tradition", day=c["value"], occasion=occasion_of(c["claimed_as"]))

    for sid, id_ in zip(ids, chosen):
        qid, own = row[id_]["qid"], row[id_]["canonical_name"]
        ruled = decisions.get(curation.saint_key(qid), {}) if qid else {}
        name = ruled.get("name") or (own if qid else clean_commemoration(own) or own)
        confirmed = bool(entries[id_])
        people.append({"record": "saint", "id": sid, "kind": _kind(name), "name": name,
                       "scope": "confirmed" if confirmed else "candidate"})
        if qid:
            plain += [{"record": "external_id", "saint": sid, "scheme": scheme, "value": value}
                      for scheme, value in (("app", curation.saint_key(qid)), ("wikidata", qid))]
        for c in entries[id_]:
            tradition = c["source"][len(SOURCE_PREFIX):]
            page = _seen("orthocal.info", _calendar_page(tradition, c["value"]), c)
            fact("commemoration_saint", page, commemoration=_entry_id(c["claimed_as"]), saint=sid)
            called = clean_commemoration(c["claimed_as"]) or c["claimed_as"]
            if called != name:
                fact("name", page, saint=sid, text=called, kind="variant", language="en")
        for c in by_saint[id_]:
            if c["field"] == "alt_names" and qid and not is_orthocal_source(c["source"]) \
                    and c["value"] != name:
                fact("name", _seen("wikidata", f"https://www.wikidata.org/wiki/{qid}", c),
                     saint=sid, text=c["value"], kind="variant", language="en")
        if id_ in bio:
            b = bio[id_]
            source, url = _article(b["bio_attribution"])
            seen = next((c for c in by_saint[id_]
                         if c["field"] == "bio" and c["value"] == b["bio_text"]), None)
            fact("text", _seen(source, url, seen), saint=sid, kind="life", language="en",
                 body=b["bio_text"], license=b["bio_license"], attribution=b["bio_attribution"])

        # Days that somebody corrected by hand: right, but no source says which church.
        covered = {c["value"] for c in entries[id_]}
        days = corrections.feast.get(qid, [])
        for day in days if confirmed else ():
            if day not in covered:
                seen = next((c for c in by_saint[id_]
                             if c["source"] == "curated" and c["value"] == day), None)
                page = _seen("decisions", f"feast:{qid}", seen)
                own_entry = entry(_entry_id(f"feast:{qid}:{day}"), name)
                fact("commemoration_saint", page, "accepted", commemoration=own_entry, saint=sid)
                fact("observance", page, "accepted", commemoration=own_entry,
                     church="eastern_orthodox", day=day, occasion="unspecified")
        known = covered | set(days) | set(corrections.feast_remove.get(qid, []))
        report["no_church"] += {f"{name}: {c['value']}" for c in by_saint[id_]
                                if c["field"] == "feast_day" and c["value"] not in known}

    # Ids that turned out to be the same saint as another stay, and point to it.
    scope = {p["id"]: p["scope"] for p in people}
    for id_, line in sorted(saint_ids.current(known_ids + new_ids).items()):
        if line.get("merged_into") in scope and id_ not in scope:
            last = line["keys"][-1]
            people.append({"record": "saint", "id": id_, "kind": _kind(last),
                           "name": clean_commemoration(last) or last,
                           "scope": scope[line["merged_into"]], "merged_into": line["merged_into"]})
    return Built(people + plain + [facts[k] for k in sorted(facts)], new_ids,
                 {k: sorted(set(v)) for k, v in report.items()})
