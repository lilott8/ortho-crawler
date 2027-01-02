"""Compares our saints with the CC0 list of github.com/SimplyThomas/orthodox-saints: who we
miss, and where the feast days differ. Run by hand; changes nothing in the database.

    gh api repos/SimplyThomas/orthodox-saints/contents/data/saints.csv \\
        -H 'Accept: application/vnd.github.raw' > build/theirs.csv
    ./.venv/bin/python -m ortho.dataset.compare_saints build/theirs.csv --output build/comparison

Their list is a lead, not evidence: it names its sources loosely and awaits review by clergy.
Who is who is decided by the rules of ``saint_names``. Self-check: tests/test_compare_saints.py
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import os
import re
from collections import Counter, defaultdict
from typing import Dict, Iterable, List, NamedTuple, Set

from ortho.review import curation
from ortho.saints import oca
from ortho.dataset import saint_ids
from ortho.config import load_config
from ortho.dataset.dataset_build import build
from ortho.dataset.dataset_inputs import PEOPLE_ONLY, gather
from ortho.saints.feast_days import days_relation, is_calendar, to_julian
from ortho.saints.saint_names import GREAT_SEES, LIKELY, Saint, build_saints, conflict, evidence, shared
from ortho.db.storage import create_storage

_MONTHS = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}
_DAY = re.compile(rf"\b({'|'.join(_MONTHS)})[a-z]*\.? (\d{{1,2}})\b")

AGREE, CONFLICT, NO_DAY, MAYBE, MISSING = "agree", "conflict", "no day", "maybe", "missing"


class Row(NamedTuple):
    id: str
    name: str
    days: List[str]
    century: str
    sources: str
    result: str
    ours: List[str]                 # names of the saints of ours it was matched to


def read_days(text: str) -> List[str]:
    return sorted({f"{_MONTHS[m]:02d}-{int(d):02d}" for m, d in _DAY.findall(text or "")})


def read_theirs(lines: Iterable[str]) -> List[dict]:
    return [dict(id=r["Saint ID"], name=r["Name"], days=read_days(r["Feast Day(s)"]),
                 alt_names=[a.strip() for a in r["Also Known As"].split(";") if a.strip()],
                 century=r["Century"], about=f"{r['Brief Life']} {r['Notes']}", sources=r["Sources"])
            for r in csv.DictReader(lines)]


def _as_saints(theirs: List[dict]) -> List[Saint]:
    return build_saints([dict(
        id=i, canonical_name=t["name"], alt_names=t["alt_names"], qid=None, feast_day=t["days"],
        description=None, bio_text=t["about"], merged_into=None) for i, t in enumerate(theirs)], {})


def _other_time(century: str, o: Saint) -> bool:
    """Lived more than a century from when they say. Theirs is often one off: Nicholas of
    Japan, who died in 1912, is "19th"."""
    theirs = [int(c) for c in re.findall(r"(\d+)(?:st|nd|rd|th)", century)]
    years = [y for span in o.years for y in span] or o.about_years
    if not theirs or not years or "BC" in century:
        return False
    return max(years) < (min(theirs) - 2) * 100 or min(years) > (max(theirs) + 1) * 100


def _named_in(a: Saint, b: Saint) -> bool:
    """Whether the first name of ``a`` is anywhere in the names of ``b``."""
    # fold_first marks a woman's name with "+a", which the other words don't have.
    words = {w.split("+")[0] for w in {b.own.first} | b.own.epithets | b.firsts}
    return bool(a.own.first) and a.own.first.split("+")[0] in words


def _same_name(a: Saint, b: Saint) -> bool:
    """Called the same, place or surname included: enough to ask why the days differ."""
    return any(x.first == y.first and x.epithets - GREAT_SEES and len(x.epithets) == len(y.epithets)
               == len(shared(x.epithets, y.epithets)) for x in a.names for y in b.names if x.first)


def compare(theirs: List[dict], ours: List[Saint]) -> List[Row]:
    by_first, groups = defaultdict(list), defaultdict(list)
    for o in ours:
        for first in {n.first for n in o.names} - {""}:
            by_first[first].append(o)
        if o.group:
            for day in o.days:
                groups[day].append(o)

    by_day, holders = defaultdict(list), defaultdict(set)
    for o in ours:
        for day in o.days:
            by_day[day].append(o)
        for first in o.firsts - {""}:
            holders[first].add(o.name)

    def perhaps(t: Saint) -> List[Saint]:
        """Nothing surer than a shared word on the same day ("Aquila", "Priscilla and Aquila"),
        or a first name that only one of ours has. Better looked at than called missing."""
        out = {o.name: o for day in sorted(t.days) for o in by_day[day]
               if not o.event and (_named_in(t, o) or _named_in(o, t))}
        if not out and not t.group and len(holders[t.own.first]) == 1:
            out = {o.name: o for o in by_first[t.own.first]
                   if not o.group and not (t.own.epithets and o.own.epithets)}
        return list(out.values())

    found = []                                  # for each of theirs: (sure, called the same, maybe)
    for raw, t in zip(theirs, _as_saints(theirs)):
        near = {o.name: o for n in t.names for o in by_first.get(n.first, ())}
        near.update({o.name: o for day in t.days if t.group for o in groups[day]})
        sure, same, maybe = [], [], []
        for o in near.values():
            score = evidence(t, o)
            if score >= LIKELY:
                sure.append(o)
            elif not conflict(t, o) and _same_name(t, o):
                (sure if t.days & o.days else maybe if _other_time(raw["century"], o)
                 else same).append(o)
            elif score:
                maybe.append(o)
        found.append((t, sure, same, maybe if sure or same or maybe else perhaps(t)))

    def on_same_day(t: Saint, them: List[Saint]) -> List[Saint]:
        return [o for o in them if t.days & o.days]
    taken = {o.name for t, sure, _, _ in found for o in on_same_day(t, sure)}

    out = []
    for raw, (t, sure, same, maybe) in zip(theirs, found):
        exact = on_same_day(t, sure)
        # Somebody of ours who is surely another of theirs isn't this one too.
        free = ([o for o in sure if o.name not in taken]
                or [o for o in same if o.name not in taken])
        if exact:
            result, them = AGREE, exact
        elif free:
            result = CONFLICT if t.days and any(o.days for o in free) else NO_DAY
            them = free
        elif sure or same or maybe:
            result, them = MAYBE, sure + same + maybe
        else:
            result, them = MISSING, []
        out.append(Row(raw["id"], raw["name"], raw["days"], raw["century"], raw["sources"],
                       result, [o.name for o in them]))
    return out


def gap(theirs: Iterable[str], ours: Iterable[str]) -> str:
    """What the days look like: one side kept on the Julian calendar, a day's slip, or neither."""
    pairs = [(a, b) for a in theirs for b in ours]
    if any(a in to_julian(b) for a, b in pairs):
        return "ours looks Julian"
    if any(b in to_julian(a) for a, b in pairs):
        return "theirs looks Julian"
    return "next day" if any(days_relation(a, b) == 1 for a, b in pairs) else "unrelated"


def why_missing(row: Row, read: Set[str]) -> str:
    if "oca" not in row.sources.lower():
        return "other source"
    if not row.days:
        return "OCA, no day given"
    return "OCA, day already read" if set(row.days) & read else "OCA, day not read yet"


def _table(head: List[str], rows: List[list]) -> List[str]:
    def line(cells):
        return "| " + " | ".join(str(c).replace("|", "\\|").replace("\n", " ") for c in cells) + " |"
    return [line(head), "|" + "---|" * len(head), *map(line, rows), ""]


def report(rows: List[Row], days_of: Dict[str, Dict[str, Set[str]]], scope: Dict[str, str],
           read: Set[str], our_total: int) -> tuple:
    """(the page, every row for the CSV). ``days_of``: our name -> day -> who says so."""
    n = Counter(r.result for r in rows)
    missing = defaultdict(list)
    for r in rows:
        if r.result == MISSING:
            missing[why_missing(r, read)].append(r)

    def ours_say(r: Row) -> str:
        return "; ".join(f"{day} ({', '.join(sorted(who))})" for name in r.ours
                         for day, who in sorted(days_of.get(name, {}).items()))

    conflicts = {True: [], False: []}           # does a church's calendar give ours?
    for r in rows:
        if r.result == CONFLICT:
            says = {day: who for name in r.ours for day, who in days_of.get(name, {}).items()}
            calendar = any(is_calendar(s) for who in says.values() for s in who)
            conflicts[calendar].append((gap(r.days, says), r))
    held = [r for r in rows if r.result in (AGREE, CONFLICT, NO_DAY)
            and not any(scope.get(o) == "confirmed" for o in r.ours)]

    out = ["# Our saints against orthodox-saints", "",
           f"Theirs: {len(rows)} saints. Ours: {our_total} released.", "",
           "Their list is a lead, not evidence. Nothing here was changed in our data.", ""]
    out += _table(["Result", "Saints"], [
        ["Matched, a feast day in common", n[AGREE]], ["Matched, feast days differ", n[CONFLICT]],
        ["Matched, one side has no day", n[NO_DAY]], ["Unclear, a person should look", n[MAYBE]],
        ["**Missing from our database**", n[MISSING]],
        ["Matched, but not in our release", len(held)]])
    out += ["## Missing, by reason", "", f"We have read {len(read)} of 366 days of OCA's calendar.", ""]
    out += _table(["Reason", "Saints"], [[k, len(v)] for k, v in sorted(
        missing.items(), key=lambda kv: -len(kv[1]))])
    for calendar, title, text in (
            (False, "Conflicts where no church calendar backs our day",
             "Ours comes only from Wikidata or a correction. Most likely to be our mistake."),
            (True, "Conflicts where a church calendar backs our day",
             "Churches differ, so both can be right, or these are two people of one name.")):
        them = sorted(conflicts[calendar], key=lambda x: (x[0], x[1].name))
        out += [f"## {title}: {len(them)}", "", text, ""]
        out += _table(["Id", "Theirs", "Their days", "Ours", "Our days", "Gap"], [
            [r.id, r.name, ", ".join(r.days), "; ".join(r.ours), ours_say(r), g] for g, r in them])
    out += ["The CSV next to this page has every saint, also the unclear ones and those "
            "waiting for OCA's calendar.", ""]
    for why in ("OCA, day already read", "OCA, no day given", "other source"):
        out += [f"## Missing, {why}: {len(missing[why])}", ""]
        out += _table(["Id", "Name", "Days", "Century", "Their source"], [
            [r.id, r.name, ", ".join(r.days), r.century, r.sources] for r in missing[why]])
    every = [[r.id, r.name, " ".join(r.days), r.century, r.sources, r.result,
              why_missing(r, read) if r.result == MISSING else "", "; ".join(r.ours), ours_say(r),
              " ".join(sorted({scope.get(o, "not in data set") for o in r.ours}))] for r in rows]
    return "\n".join(out), every


async def main(args) -> None:
    config = load_config(args.config)
    config.saints.curation_path, config.people.ids_path = args.curation, args.ids
    db = await create_storage(config.database)
    try:
        given = await gather(config, db, leave_out=(*PEOPLE_ONLY, "records"))       # saints only, no other people
    finally:
        await db.close()
    names, claims, known = given.rows.saints, given.rows.claims, given.known_ids
    built = build(given)
    people = {r["id"]: r["sainthood"] for r in built.records
              if r["record"] == "person" and not r.get("merged_into")}
    if "confirmed" not in people.values():
        raise SystemExit("No saint of ours is confirmed: has `calendar` been run, or did the records change?")
    of_key = {key: people[line["id"]] for line in saint_ids.current(known + built.new_ids).values()
              if line["id"] in people for key in line["keys"]}
    scope = {s["canonical_name"]: of_key.get(s["qid"]) or of_key.get(s["canonical_name"], "not in data set")
             for s in names if not s["merged_into"]}
    main_name = {s["id"]: s["canonical_name"] for s in names}
    days_of = defaultdict(lambda: defaultdict(set))
    for c in claims:
        if c["field"] == "feast_day":
            days_of[main_name[c["saint_id"]]][c["value"]].add(c["source"])
    read = {c["value"] for c in claims if c["field"] == "feast_day" and c["source"] == oca.SOURCE}
    with open(args.theirs, encoding="utf-8-sig", newline="") as fh:
        rows = compare(read_theirs(fh), build_saints(names, {}))
    page, every = report(rows, days_of, scope, read, sum(v == "confirmed" for v in people.values()))
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output + ".md", "w", encoding="utf-8") as fh:
        fh.write(page)
    with open(args.output + ".csv", "w", encoding="utf-8", newline="") as fh:
        csv.writer(fh).writerows([["id", "name", "days", "century", "their_source", "result",
                                   "why_missing", "ours", "our_days", "our_scope"], *every])
    print(page.split("## Conflicts")[0])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("theirs", help="their data/saints.csv")
    p.add_argument("-c", "--config", default="scraper.conf")
    p.add_argument("--curation", default="decisions.jsonl")
    p.add_argument("--ids", default="dataset/saint_ids.jsonl")
    p.add_argument("--output", default="build/comparison", help="written as .md and .csv")
    asyncio.run(main(p.parse_args()))
