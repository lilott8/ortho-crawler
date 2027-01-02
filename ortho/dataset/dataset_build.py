"""Turns what the database holds, and what people decided, into the data set's records.

Pure: the same input gives the same records, whatever its order. A saint is confirmed
when a calendar has an entry for them; an entry that names no one person (an event, an
object, several people) keeps its day but gets no saint until a decision says whose it is.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from datetime import date
from typing import Collection, Dict, Iterable, List, NamedTuple, Optional, Set, Tuple

from ortho.review import curation
from ortho.dataset import dataset_sources
from ortho.saints import oca
from ortho.people import people as crowd
from ortho.dataset import saint_ids
from ortho.books import topics as our_topics
from ortho.books import works as library
from ortho.dataset.dataset import LISTS, combinable, contains, digest, fact_key, in_order, moved
from ortho.saints.dedupe import is_group, maybe_known, read_name
from ortho.saints.feast_days import CURATED, is_calendar
from ortho.saints.orthocal import API_BASE, SOURCE_PREFIX, clean_commemoration, is_rubric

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
    (r"relics\b", "other"), (r"rep\b|repose\b|dormition\b|martyrdom\b|beheading\b", "repose"),
    (r"nativity\b", "birth"), (r"conception\b", "conception"), (r"synaxis\b", "synaxis"),
    (r"canonization\b|glorification\b", "glorification"), (r"(?:st\.? \S+ )?miracle\b", "miracle"),
    (r"(?:founding|dedication|consecration|opening)\b", "church_dedication"),
    (r"sash|robe|chains|image\b", "object"),
    (r"(?:sun|satur)day\b|flight\b|fall\b|renewal\b|burning\b|appearance\b|apparition\b|annunciation\b|circumcision\b|entry\b|"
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


# Several people without a name each.
_NUMBER = re.compile(r"(?i)(?:the |holy )*(?:\d|(?:shepherds|innocents)\b|(?:two|three|four|five|six|seven|eight|nine|ten|"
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
    named: Collection[str] = ()     # ids whose name a person chose
    undecided: List[dict] = []      # people in a source who may be somebody we have
    new_works: List[dict] = []      # like new_ids, for the works' own file
    works: Optional[library.Works] = None


def _entry_id(text: str) -> str:
    return "c-" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def _seen(source: str, locator: str, claim: Optional[dict]) -> dict:
    return {"source": source, "locator": locator,
            "retrieved": str(claim["observed_at"])[:10] if claim else date.today().isoformat()}


def _calendar_page(source: str, day: str) -> Tuple[str, str, str]:
    """(whose calendar, where it was read, address) of a calendar's day."""
    if source == oca.SOURCE:
        return "oca", "oca.org", oca.day_page(YEAR, day)
    tradition = source[len(SOURCE_PREFIX):]
    return (f"{tradition}_tradition", "orthocal.info",
            f"{API_BASE}/{tradition}/gregorian/{YEAR}/{int(day[:2])}/{int(day[3:])}/")


def _article(attribution: str) -> tuple:
    """(source, address) of the page a text was taken from."""
    url = re.search(r"https?://[^\s<>()]+(?:\([^\s<>()]*\))?", attribution)[0].rstrip(".,;")
    return ("orthodoxwiki" if "orthodoxwiki.org" in url else "wikipedia_en"), url


def _is_orthodox(church: Optional[str]) -> bool:
    while church and church != "eastern_orthodox":
        church = LISTS["church"][church]
    return bool(church)


def _now(known: List[dict], text: str) -> str:
    """A key with the ids of joined saints replaced by those that stand for them."""
    return in_order(re.sub(r"(?<=:)[spw]\d{6}(?=:|$)", lambda m: saint_ids.final(known, m[0]), text))


def passed(decisions: Dict[str, dict], known: List[dict]) -> Set[Tuple[str, str]]:
    """(fact id, digest) of everything a person signed off. A joined saint's checks still
    count, for the facts that say the same as they did then."""
    return {(_now(known, fact), said) for key, d in decisions.items()
            if curation.checked_person(key) for fact, said in d["facts"].items()}


def _follow_merges(decisions: Dict[str, dict], known: List[dict]) -> Dict[str, str]:
    """{key now -> key as written} for each ``sainthood:``, ``name:`` and ``fact:`` decision. A decision
    about a saint who was joined to another is about that other one; if both have one,
    the one written for the id still in use counts."""
    def now(text: str) -> str:
        return _now(known, text)
    rules = [k for k in decisions if k.startswith(("sainthood:", "name:", "fact:"))]
    written = {}
    for key in sorted(rules, key=lambda k: (now(k) == k, k)):       # own ids last: they win
        written[now(key)] = key
    return written


def _kind(name: str) -> str:
    return "angel" if "archangel" in name.lower() else "group" if is_group(name) else "person"


def _at_odds(a: dict, b: dict) -> bool:
    """Whether two accounts of one event can't both be right."""
    if a.get("place") and b.get("place") and a["place"] != b["place"]:
        return True
    return bool(a.get("date") and b.get("date") and not contains(a["date"], b["date"])
                and not contains(b["date"], a["date"]))


def _live(facts: Iterable[dict], kind: str) -> List[dict]:
    return [f for f in facts if f["record"] == kind and f["status"] in ("imported", "accepted")]


def confirmed(facts: Iterable[dict]) -> Set[str]:
    """Whom an Eastern Orthodox church keeps, according to these facts."""
    facts = list(facts)
    kept = {o["commemoration"] for o in _live(facts, "observance") if _is_orthodox(o["church"])}
    return {x["person"] for x in _live(facts, "commemoration_saint") if x["commemoration"] in kept} | {
        v["person"] for v in _live(facts, "veneration")
        if _is_orthodox(v["church"]) and v["veneration"] != "not_venerated"}


_WROTE = {"writer", "hymnographer"}
# What can shape the church without writing. A person must have seen the source that says so.
_SHAPED = {"teacher", "founder", "bishop", "abbot", "abbess", "deaconess", "ruler"}


def reasons(people: Iterable[dict], facts: Iterable[dict]) -> Dict[str, Set[str]]:
    """{person: why they belong in the data set}, by these facts; who has no reason is missing.
    Being tied to somebody counts only if that one has a reason of their own."""
    facts = list(facts)
    out = defaultdict(set)
    for p in people:
        if p["sainthood"] == "confirmed":
            out[p["id"]].add("venerated")
    for r in _live(facts, "role"):
        if r["role"] in _WROTE:
            out[r["person"]].add("wrote")
        elif r["role"] in _SHAPED and r["status"] == "accepted":
            out[r["person"]].add("shaped")
    own = set(out)
    for x in _live(facts, "link"):
        for one, other in ((x["person"], x["other_person"]), (x["other_person"], x["person"])):
            if other in own and one not in own:
                out[one].add("linked")
    for a in _live(facts, "authorship"):        # a book alone brings nobody in
        if a["person"] in out:
            out[a["person"]].add("wrote")
    return dict(out)


def included(people: Iterable[dict], facts: Iterable[dict]) -> List[dict]:
    return [{"record": "included_for", "person": id_, "reason": why}
            for id_, whys in sorted(reasons(people, facts).items()) for why in sorted(whys)]


def build(saints: List[dict], claims: List[dict], bios: List[dict],
          decisions: Dict[str, dict], known_ids: List[dict], icons: Iterable[dict] = (),
          source_records: Iterable[dict] = (), known_works: List[dict] = (),
          topics: List[dict] = (), doubtful: Optional[Set[str]] = None) -> Built:
    """``doubtful`` is ``maybe_known`` of the same rows, claims and decisions, if known."""
    source_records, known_works = list(source_records), list(known_works)
    corrections = curation.corrections(decisions)
    row = {s["id"]: s for s in saints}
    names, by_saint = defaultdict(list), defaultdict(list)
    for s in saints:
        names[s["merged_into"] or s["id"]].append(s["canonical_name"])
    for c in sorted(claims, key=lambda c: (c["claimed_as"], c["field"], c["source"], c["value"])):
        by_saint[c["saint_id"]].append(c)
    bio = {b["id"]: b for b in bios if b["bio_text"] and b["bio_license"] and b["bio_attribution"]}
    first_names = {read_name(s["canonical_name"]).first for s in saints} - {""}
    # A decision has no date of its own; the newest claim's keeps the build repeatable.
    newest = max(claims, key=lambda c: str(c["observed_at"]), default=None)
    report = {"unlinked": [], "no_church": [], "unused": [], "lost_links": []}
    used = set()

    written = {}                                # filled once the ids are settled

    def decision(kind: str, about: str) -> dict:
        key = written.get(f"{kind}:{about}", f"{kind}:{about}")
        if key in decisions:
            used.add(key)
        return decisions.get(key, {})

    now = saint_ids.current(known_ids)
    id_of = {key: line["id"] for line in now.values() for key in line["keys"]}
    linked = {sid for k, d in decisions.items() if k.startswith("entry:") for sid in d["saints"]}
    linked |= {saint_ids.final(now, sid) for sid in linked}

    if doubtful is None:
        doubtful = maybe_known(saints, claims, decisions)

    # Which saints there are, and what the calendars say of each.
    entries, chosen = {}, []                    # row id -> its calendar claims; row ids
    for id_, s in row.items():
        if s["merged_into"]:
            continue
        entries[id_] = [c for c in by_saint[id_]
                        if c["field"] == "feast_day" and is_calendar(c["source"])
                        and not is_rubric(c["claimed_as"])]
        # An entry that somebody linked by hand says nothing about this row any more.
        titles = {c["claimed_as"] for c in entries[id_] if f"entry:{c['claimed_as']}" not in decisions}
        if s["qid"]:
            is_saint = decisions.get(curation.saint_key(s["qid"]), {}).get("status") != curation.REJECTED
        else:
            is_saint = s["canonical_name"] not in doubtful and any(
                names_one_person(t, first_names) for t in titles) or any(
                id_of.get(n) in linked for n in names[id_])
        if is_saint:
            chosen.append(id_)
        else:
            report["unlinked"] += titles
    # Wikidata ids first, oldest first, so that new ids don't depend on row numbers.
    chosen.sort(key=lambda i: (int(row[i]["qid"][1:]) if row[i]["qid"] else float("inf"),
                               row[i]["canonical_name"]))
    keys_of = defaultdict(list)
    for id_, line in now.items():
        keys_of[saint_ids.final(now, id_)] += line["keys"]
    gathered = crowd.gather(source_records, saints, set(chosen), {
        id_: keys_of[saint_ids.final(now, id_)] for id_ in now}, decisions)
    used |= gathered.used
    # Somebody who had an id of their own before we knew they are this saint: it points on.
    ids, new_ids = saint_ids.assign(known_ids, [
        [row[i]["qid"]] * bool(row[i]["qid"]) + sorted(names[i])
        + sorted({k for k in gathered.more_keys.get(i, ()) if k in id_of} - {row[i]["qid"], *names[i]}) for i in chosen])
    known_ids = known_ids + new_ids
    new_people = {}                             # index in gathered.newcomers -> id
    for letter in "sp":
        them = [n for n, x in enumerate(gathered.newcomers) if x.saint == (letter == "s")]
        given, lines = saint_ids.assign(known_ids, [gathered.newcomers[n].keys for n in them], letter)
        new_people.update(zip(them, given))
        known_ids, new_ids = known_ids + lines, new_ids + lines
    ids += new_people.values()
    sid_at = dict(zip(chosen, ids))
    place_of = {**{ref: sid_at[i] for ref, i in gathered.row_of.items()},
                **{ref: new_people[n] for ref, n in gathered.new_of.items()}}
    shelved = library.gather(source_records, {**{crowd.WIKIDATA + row[i]["qid"]: sid_at[i] for i in chosen if row[i]["qid"]},
                                              **place_of}, known_works, decisions)
    used |= shelved.used
    books, topics = set(shelved.work_of.values()), list(topics)
    here = our_topics.approved(topics, decisions)
    there = {t["id"] for t in here}
    used |= {k for t in topics for k in decisions if k == f"topic:{t['id']}"
             # What was said of a topic that waits to be approved waits with it.
             or t["id"] not in there and k.startswith("fact:work_topic:") and k.endswith(f":{t['id']}")}
    known = saint_ids.current(known_ids + known_works + shelved.new_ids)
    written.update(_follow_merges(decisions, known))

    people, plain, facts, listed = [], [], {}, set()

    def fact(record: str, evidence: dict, status: str = "imported", note: str = None, **fields) -> None:
        fields = {k: v for k, v in fields.items() if v is not None or k not in ("office", "since", "until")}
        r = {"record": record, **fields, "status": status, "note": note, "evidence": [evidence]}
        key = fact_key(r)
        if key in facts:
            if evidence["locator"] not in {e["locator"] for e in facts[key]["evidence"]}:
                facts[key]["evidence"].append(evidence)
            return
        ruling = decision("fact", key)
        facts[key] = {**r, **{f: ruling[f] for f in ("status", "note") if f in ruling}}

    def entry(id_: str, title: str) -> str:
        if id_ not in listed:
            listed.add(id_)
            plain.append({"record": "commemoration", "id": id_, "title": title})
        return id_

    def link(sid: str, entry_id: str, evidence: dict, status: str = "imported") -> None:
        note = decision("sainthood", sid).get("note")       # ruled out: so is what the calendar says
        fact("commemoration_saint", evidence, "rejected" if note else status, note,
             commemoration=entry_id, person=sid)

    # Every calendar entry, with a saint or without.
    pages = {}                                  # title -> [(page, day)]
    for c in sorted((c for them in entries.values() for c in them),
                    key=lambda c: (c["claimed_as"], c["source"], c["value"])):
        title = c["claimed_as"]
        church, where, address = _calendar_page(c["source"], c["value"])
        page = _seen(where, address, c)
        pages.setdefault(title, []).append((page, c["value"]))
        fact("observance", page, commemoration=entry(_entry_id(title), title),
             church=church, day=c["value"],
             occasion=decision("entry", title).get("occasion") or occasion_of(title))

    # Places somebody wrote down come first; an import only adds the ones they don't have.
    place_ids = {d["wikidata"]: key[len("place:"):] for key, d in sorted(decisions.items())
                 if key.startswith("place:") and d.get("wikidata")}

    def place_id(place: dict) -> str:
        qid = place["wikidata"]
        if qid not in place_ids:
            place_ids[qid] = qid
            plain.append({"record": "place", "id": qid, **place})
        return place_ids[qid]

    # What somebody added by hand, and the entries they linked.
    days_of = defaultdict(set)                  # saint -> the days a calendar gives
    for key, d in sorted(decisions.items()):
        kind, _, about = key.partition(":")
        if kind == "place":
            plain.append({"record": "place", "id": about,
                          **{f: d[f] for f in ("name", "modern_country", "wikidata") if d.get(f)}})
        elif kind == "fact" and "record" in d:
            r = {f: saint_ids.final(known, v) if f in ("person", "other_person", "work") else v
                 for f, v in d["record"].items()}
            if r["record"] == "link":
                r["person"], r["other_person"] = crowd.link_ends(r["kind"], r["person"], r["other_person"])
            about = fact_key(r)
            if written[f"fact:{about}"] != key:
                continue
            if all(r[f] in ids for f in ("person", "other_person") if f in r) and \
                    r.get("commemoration") in listed | {None} and r.get("work") in books | {None} and \
                    r.get("topic") in there | {None} and \
                    (r["record"] != "link" or r["person"] != r["other_person"]):      # joined since
                used.add(key)
                # Ruled on since it was added: that counts.
                facts[about] = {"status": "accepted", **r, **{f: d[f] for f in ("status", "note") if f in d}, "evidence": list(r["evidence"])}
        elif kind == "entry" and about in pages:
            for sid in d["saints"]:
                sid = saint_ids.final(known, sid)
                if sid in ids:
                    link(sid, _entry_id(about), _seen("decisions", key, newest), "accepted")
                    days_of[sid] |= {day for _, day in pages[about]}
                else:
                    used.discard(key)

    for sid, id_ in zip(ids, chosen):
        qid, own = row[id_]["qid"], row[id_]["canonical_name"]
        name = (decisions.get(curation.saint_key(qid), {}).get("name") or own if qid
                else clean_commemoration(own) or own)
        name = decision("name", sid).get("name", name)
        people.append({"record": "person", "id": sid, "kind": _kind(name), "name": name})
        if qid:
            plain += [{"record": "external_id", "person": sid, "scheme": scheme, "value": value}
                      for scheme, value in (("app", curation.saint_key(qid)), ("wikidata", qid))]
        for title in dict.fromkeys(c["claimed_as"] for c in entries[id_]):
            if f"entry:{title}" in decisions:
                continue
            called = clean_commemoration(title) or title
            for page, day in pages[title]:
                link(sid, _entry_id(title), page)
                days_of[sid].add(day)
                if called != name:
                    fact("name", page, person=sid, text=called, kind="variant", language="en")
        for c in by_saint[id_]:
            if c["field"] == "alt_names" and qid and not is_calendar(c["source"]) \
                    and c["value"] != name:
                fact("name", _seen("wikidata", f"https://www.wikidata.org/wiki/{qid}", c),
                     person=sid, text=c["value"], kind="variant", language="en")
        for c in by_saint[id_]:
            if c["field"] == "life_event":
                e = json.loads(c["value"])
                fact("life_event", _seen("wikidata", f"https://www.wikidata.org/wiki/{qid}", c),
                     person=sid, **{**e, **({"place": place_id(e["place"])} if "place" in e else {})})
        if id_ in bio:
            b = bio[id_]
            source, url = _article(b["bio_attribution"])
            seen = next((c for c in by_saint[id_]
                         if c["field"] == "bio" and c["value"] == b["bio_text"]), newest)
            fact("text", _seen(source, url, seen), person=sid, kind="life", language="en",
                 body=b["bio_text"], license=b["bio_license"], attribution=b["bio_attribution"])

    # People who came by another way than a calendar or a list of saints, and what is said of them.
    for n, x in enumerate(gathered.newcomers):
        people.append({"record": "person", "id": new_people[n], "kind": "person",
                       "name": decision("name", new_people[n]).get("name", x.name)})
    there = {(r["scheme"], r["value"]) for r in plain if r["record"] == "external_id"}
    for ref, sid in sorted(place_of.items()):
        scheme, _, value = ref.partition(":")
        if (scheme, value) not in there:
            plain.append({"record": "external_id", "person": sid, "scheme": scheme, "value": value})
    called = {p["id"]: p["name"] for p in people}
    for r in gathered.said:
        v, status = r["value"], "suggested" if r["source"] in crowd.UNCHECKED else "imported"
        for e in crowd.evidence(r):
            if r["kind"] == "link":
                a, b = crowd.link_ends(v["kind"], place_of[v["from"]], place_of[v["to"]])
                fact("link", e, status, person=a, kind=v["kind"], other_person=b)
                continue
            sid = place_of[v["ref"]]
            for name in dict.fromkeys((v["name"], *v.get("names", ()))) if v["ref"] in gathered.new_of else ():
                if name != called[sid]:         # a saint's own names come from elsewhere
                    fact("name", e, status, person=sid, text=name, kind="variant", language="en")
            if v.get("gender"):
                fact("gender", e, status, person=sid, value=v["gender"])
            for role in v.get("roles", ()):
                fact("role", e, status, person=sid, **{"office": None, "since": None, "until": None, **role})

    # What they wrote, and what about.
    plain += shelved.plain + our_topics.records(here)
    about, no_topic = our_topics.about(shelved, topics, here)
    for kind, e, status, fields in shelved.facts + about:
        fact(kind, e, status, **fields)

    # Facts found to be another one in other words: that one takes over their evidence.
    same_as = {now[len("fact:"):]: _now(known, decisions[key]["same_as"])
               for now, key in written.items() if "same_as" in decisions[key]}

    def hand_over(fact_id: str, other: str, note: str) -> None:
        there = {e["locator"] for e in facts[other]["evidence"]}
        facts[other]["evidence"] = facts[other]["evidence"] + [
            e for e in facts[fact_id]["evidence"] if e["locator"] not in there]
        facts[fact_id].update(status="rejected", note=note)

    def combine(pending: Dict[str, str]) -> Dict[str, str]:
        """Returns those that weren't possible."""
        left = {}
        for fact_id, other in sorted(pending.items()):
            seen = {fact_id}
            while other in same_as and other not in seen:
                seen.add(other)
                other = same_as[other]
            if fact_id in facts and other in facts and other not in seen and combinable(fact_id, other):
                hand_over(fact_id, other, f"Same as {other}")
            else:
                left[fact_id] = other
        return left
    left = combine(same_as)

    # Facts filed under the wrong saint: the right one gets them, to be checked there. After
    # combining, so that a fact brings what it took over; then again for the facts that arrived.
    moves = {now[len("fact:"):]: saint_ids.final(known, decisions[key]["moved_to"])
             for now, key in written.items() if "moved_to" in decisions[key]}
    failed = set()
    for fact_id, sid in sorted(moves.items()):
        there = moved(fact_id, sid)
        f, own = facts.get(fact_id), facts.get(there)
        if there == fact_id:
            continue                            # the two saints were joined since
        if f is None or sid not in ids or there in moves or f.get("other_person") == sid or own and (
                own["status"] == "rejected" or digest(own) != digest(f)):
            failed.add(fact_id)
            continue
        entry_id = f.get("commemoration")
        if own is None:
            ruling = {**{"status": "imported" if f["status"] == "rejected" else f["status"], "note": None},
                      **{k: v for k, v in decisions[written[f"fact:{fact_id}"]].items() if k in ("status", "note")},
                      **{k: v for k, v in decision("fact", there).items() if k in ("status", "note")}}
            if entry_id and decision("sainthood", sid).get("note"):
                ruling = {"status": "rejected", "note": decision("sainthood", sid)["note"]}
            facts[there] = {**f, "person": sid, **ruling, "evidence": list(f["evidence"])}
            if f["record"] == "link":
                facts[there]["person"], facts[there]["other_person"] = crowd.link_ends(f["kind"], sid, f["other_person"])
        hand_over(fact_id, there, f"Belongs to {sid}")
        if entry_id:
            days = {o["day"] for o in facts.values()
                    if o["record"] == "observance" and o["commemoration"] == entry_id}
            others = {x["commemoration"] for x in facts.values() if x["record"] == "commemoration_saint"
                      and x["person"] == f["person"] and fact_key(x) not in moves}
            days_of[sid] |= days
            days_of[f["person"]] -= days - {o["day"] for o in facts.values() if o["record"] == "observance"
                                           and o["commemoration"] in others}
    failed |= combine(left).keys()

    strangers = {new_people[n] for n, x in enumerate(gathered.newcomers) if not x.saint}
    saints_now = confirmed(facts.values())      # by the facts as they are after every decision
    for person in people:
        ruled = decision("sainthood", person["id"])
        person["sainthood"] = ruled.get("sainthood") or (
            "confirmed" if person["id"] in saints_now else
            "not_a_saint" if person["id"] in strangers else "candidate")
        person["sainthood_note"] = ruled.get("note")

    for person, id_ in zip(people, chosen):
        sid, qid = person["id"], row[id_]["qid"]
        # Days that somebody corrected by hand: right, but no source says which church.
        days = corrections.feast.get(qid, [])
        for day in days if person["sainthood"] == "confirmed" else ():
            if day not in days_of[sid]:
                seen = next((c for c in by_saint[id_]
                             if c["source"] == CURATED and c["value"] == day), newest)
                page = _seen("decisions", f"feast:{qid}", seen)
                own_entry = entry(_entry_id(f"feast:{qid}:{day}"), person["name"])
                fact("commemoration_saint", page, "accepted", commemoration=own_entry, person=sid)
                fact("observance", page, "accepted", commemoration=own_entry,
                     church="eastern_orthodox", day=day, occasion="unspecified")
        explained = days_of[sid] | set(days) | set(corrections.feast_remove.get(qid, []))
        report["no_church"] += {
            f"{person['name']}: {c['value']}" for c in by_saint[id_]
            if c["field"] == "feast_day" and not is_calendar(c["source"])
            and c["value"] not in explained}

    # Two dates, or two places, for one birth: somebody has to say which.
    events = defaultdict(list)
    for f in _live(facts.values(), "life_event"):
        events[f["person"], f["kind"]].append(f)
    for them in events.values():
        for f in them:
            if f["status"] == "imported" and any(_at_odds(f, other) for other in them):
                f["status"] = "disputed"

    signed_off = passed(decisions, known)
    for key, f in facts.items():
        if f["status"] == "imported" and (key, digest(f)) in signed_off:
            f["status"] = "accepted"
    plain += included(people, facts.values())
    used -= {written[f"fact:{fact_id}"] for fact_id in failed}
    used |= {k for k in decisions if curation.checked_person(k)
             and saint_ids.final(known, curation.checked_person(k)) in ids}

    # Ids that turned out to be the same saint as another stay, and point to it.
    sainthood = {p["id"]: p["sainthood"] for p in people}
    for id_, line in sorted(known.items()):
        into = saint_ids.final(known, id_)
        if into in sainthood and id_ not in sainthood:
            last = line["keys"][-1]
            people.append({"record": "person", "id": id_, "kind": _kind(last),
                           "name": clean_commemoration(last) or last,
                           "sainthood": sainthood[into], "merged_into": into})
    report["unused"] = [k for k in decisions
                        if k.partition(":")[0] in ("entry", "sainthood", "fact", "name", "checked", "person", "work", "topic")
                        and not k.startswith("checked:icon:") and k not in used]

    # Approved icons, and what they show. Only the license gate lets one through.
    sid_of = {row[i]["qid"]: sid for sid, i in zip(ids, chosen) if row[i]["qid"]}
    for i in icons:
        key = curation.icon_key(i["uri"])
        d = decisions.get(key, {})
        if d.get("status") != curation.APPROVED or i["crawl_status"] != "approved" \
                or not (i["license"] and i["attribution"]):
            continue
        plain.append({"record": "icon", "id": key, "name": d["name"], "title": i["title"], "license": i["license"],
                      "attribution": i["attribution"], "url": i["description"] if curation.has_page(i) else i["uri"],
                      "image": i["uri"], "source": i["source"]})
        shown = [{"person": sid_of.get(s[len("saint:"):])} for s in d["saints"]] + [
            {"commemoration": e if e in listed else None} for e in d.get("feasts", ())]
        for what in shown:
            if None in what.values():
                report["lost_links"].append(key)    # gone since; the icon stays
            else:
                fact("depicts", _seen("decisions", key, newest), "accepted", icon=key, **what)

    # On what terms each piece of evidence was had. Copies: some of it is a decision's own.
    sources = {s["id"]: s for s in dataset_sources.records(
        decisions, {e["source"] for f in facts.values() for e in f["evidence"]}
        | {e["source"] for them in shelved.titles.values() for _, e in them}
        | {r["source"] for r in plain if r["record"] == "icon"})}
    for f in facts.values():
        f["evidence"] = [dataset_sources.filled(e, sources[e["source"]], f) for e in f["evidence"]]
    report["unused"] += [k for k in decisions if k.startswith("source:") and k[len("source:"):] not in sources]
    report.update({**gathered.report, **shelved.report})
    return Built([*sources.values()] + people + plain + [facts[k] for k in sorted(facts)], new_ids,
                 {**{k: sorted(set(v)) for k, v in report.items()}, "no_topic": no_topic},
                 {p["id"] for p in people if decision("name", p["id"])}, gathered.undecided, shelved.new_ids, shelved)
