"""From what the newer crawlers read (``source_record``) to people, and facts about them.

A source names people by a *reference*: ``wikidata:Q44258``, ``orthodoxwiki:1234`` (the page's
number) or its own, ``patristic.io:basil-of-caesarea``. Two references are one person when a
source says so by an id, or a person decided it (``person:<reference>``); a name alone never
joins. Who isn't among our saints comes in as somebody new, unless we may have them under that
name: then a person is asked first. Pure. Self-check: tests/test_people.py
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from typing import Collection, Dict, Iterable, List, NamedTuple, Optional

from ortho.review import curation
from ortho.saints import page_match
from ortho.dataset.dataset import UNDIRECTED

WIKIDATA, PAGE, NAME = "wikidata:", "orthodoxwiki:", "name:"
# Read, but not in the data set before the Origen pilot has shown that such links are worth it.
WAITING = {"influenced", "quoted_by", "commented_on_by"}
# Sources whose every statement waits for a person.
UNCHECKED = {"patristic.io"}


class Newcomer(NamedTuple):
    keys: List[str]             # for saint_ids
    name: str
    saint: bool                 # somebody calls them a saint; no church is known to


class Gathered(NamedTuple):
    row_of: Dict[str, int]              # reference -> the saint's row
    more_keys: Dict[int, List[str]]     # row -> references that once had an id of their own
    newcomers: List[Newcomer]
    new_of: Dict[str, int]              # reference -> index in newcomers
    said: List[dict]                    # person and link records, those that can be built
    undecided: List[dict]
    used: Collection[str]               # decisions
    report: Dict[str, List[str]]


def as_key(ref: str) -> str:
    """How an id's keys spell a reference: a Wikidata id and a name are bare, as ever."""
    return ref.split(":", 1)[1] if ref.startswith((WIKIDATA, NAME)) else ref


def as_ref(key: str) -> str:
    return (WIKIDATA if curation._QID.fullmatch(key) else
            "" if key.startswith((PAGE, *(f"{s}:" for s in UNCHECKED))) else NAME) + key


class _Groups:
    """Union-find."""
    def __init__(self):
        self.up = {}

    def top(self, x: str) -> str:
        self.up.setdefault(x, x)
        while self.up[x] != x:
            x = self.up[x]
        return x

    def join(self, a: str, b: str) -> None:
        a, b = sorted((self.top(a), self.top(b)))
        self.up[b] = a

    def all(self) -> List[List[str]]:
        out = defaultdict(list)
        for x in sorted(self.up):
            out[self.top(x)].append(x)
        return list(out.values())


def gather(records: List[dict], saints: List[dict], chosen: Collection[int], keys_of: Dict[str, List[str]],
           decisions: Dict[str, dict]) -> Gathered:
    """``saints``: every row; ``chosen``: the ids of those in the data set; ``keys_of``: id -> all
    keys of it and of those joined to it."""
    report = {"bad_id": [], "self_tie": [], "waiting": []}
    qid = {s["id"]: s["qid"] for s in saints}
    rows = {WIKIDATA + s["qid"]: s["id"] for s in saints if s["qid"] and s["id"] in chosen}
    rows.update((NAME + s["canonical_name"], s["merged_into"] or s["id"]) for s in saints
                if (s["merged_into"] or s["id"]) in chosen)
    records = sorted(records, key=lambda r: (r["source"] in UNCHECKED, r["source"], r["locator"], r["kind"],
                                             json.dumps(r["value"], sort_keys=True)))
    persons = [r for r in records if r["kind"] == "person"]
    # A person said whose page it is: that goes before the page number Wikidata gives.
    ruled = {f"{PAGE}{r['value']['page']}" for r in records if r["kind"] == "page" and r["value"].get("saint")
             and {"qid", "name"} & decisions.get(f"owiki:{r['value']['title']}", {}).keys()}
    # Only a decision makes an importer call somebody a saint we lack.
    said_new = {r["value"]["ref"] for r in persons if r["value"].get("saint")}

    def decided(ref: str) -> Optional[dict]:
        return decisions.get(f"person:{ref}") or ({"new": True} if ref in said_new else None)

    def joined(skip: Collection[str] = ()) -> _Groups:
        groups = _Groups()
        for r in records:
            v = r["value"]
            if r["kind"] == "person":
                groups.top(v["ref"])
                for other in v["same"]:
                    if not {v["ref"], other} & {*skip, *ruled}:
                        groups.join(v["ref"], other)
            elif r["kind"] == "page" and v.get("saint") and f"{PAGE}{v['page']}" not in skip:
                groups.join(f"{PAGE}{v['page']}", NAME + v["saint"])
        for ref in rows:                        # a saint's names and Wikidata id
            if ref in groups.up:
                groups.join(ref, f"row:{rows[ref]}")
        return groups

    def one_too_many(family: Iterable[str]) -> bool:
        there = {rows[x] for x in family if x in rows} | {int(x[4:]) for x in family if x.startswith("row:")}
        ids = {x for x in family if x.startswith(WIKIDATA)} | {WIKIDATA + qid[i] for i in there if qid[i]}
        return len(there) > 1 or len(ids) > 1
    # An entry that contradicts itself first, so that it takes nobody else with it.
    wrong = {r["value"]["ref"] for r in persons if one_too_many([r["value"]["ref"], *r["value"]["same"]])}
    wrong |= {x for family in joined(wrong).all() if one_too_many(family) for x in family}
    for r in persons:
        if r["value"]["ref"] in wrong and r["value"]["same"]:
            report["bad_id"].append(f"{r['value']['ref']} ({r['value']['name']}): {', '.join(r['value']['same'])}")
    groups = joined(wrong)
    against = set()             # decided to be somebody else than their ids say
    for family in groups.all():
        now = {int(x[4:]) for x in family if x.startswith("row:")}
        for x in family if now else ():
            d = decided(x)
            if d and not now & {rows.get(as_ref(k)) for k in keys_of.get(d.get("is"), ())}:
                against.add(x)
    groups = joined(wrong | against)

    # What people decided comes on top, and may join what no source does.
    known_refs, verdict, used = set(groups.up), {}, set()
    for key, d in sorted(decisions.items()):
        kind, _, ref = key.partition(":")
        if kind != "person" or ref not in known_refs:
            continue
        if "is" in d:
            there = [as_ref(k) for k in keys_of.get(d["is"], ())]
            if not there:
                continue
            for other in there:
                if other in rows:
                    groups.join(ref, f"row:{rows[other]}")
                elif other in known_refs:
                    groups.join(ref, other)
        if d.get("wikidata"):                   # new here, but Wikidata knows them
            groups.join(ref, WIKIDATA + d["wikidata"])
            if WIKIDATA + d["wikidata"] in rows:
                groups.join(ref, f"row:{rows[WIKIDATA + d['wikidata']]}")
        used.add(key)
    families = groups.all()
    for family in families:
        for x in family:
            d = decided(x) or {}
            if "new" in d or "nobody" in d:
                verdict[family[0]] = "new" if "new" in d else "nobody"

    about = defaultdict(list)                   # family's first reference -> its person records
    top = {x: family[0] for family in families for x in family}
    for r in persons:
        about[top[r["value"]["ref"]]].append(r)
    row_of, more_keys, outside = {}, defaultdict(list), []
    for family in families:
        row = next((int(x[4:]) for x in family if x.startswith("row:")), None)
        refs = [x for x in family if not x.startswith(("row:", NAME))]
        if row is not None:
            row_of.update(dict.fromkeys(refs, row))
            more_keys[row] += [as_key(x) for x in refs]
        elif about[family[0]] and verdict.get(family[0]) != "nobody":
            outside.append((family[0], refs))

    # Newcomers. Those with a Wikidata id first, because the others may be one of them.
    newcomers, new_of, undecided = [], {}, []
    outside.sort(key=lambda x: (not any(r.startswith(WIKIDATA) for r in x[1]), x[1]))
    finder = with_new = None
    for first, refs in outside:
        said = [r["value"] for r in about[first]]
        has_id = any(r.startswith(WIKIDATA) for r in refs)
        if finder is None:
            finder = page_match.Finder(saints)
        if not has_id and with_new is None:
            with_new = page_match.Finder(page_match.row(n.name, qid=as_key(n.keys[0]), id_=i)
                                         for i, n in enumerate(newcomers))
        if verdict.get(first) != "new":
            me = page_match.row(said[0]["name"], [n for v in said for n in (v["name"], *v.get("names", ()))],
                                " ".join(v.get("about", "") for v in said), [d for v in said for d in v.get("days", ())])
            leads = finder.leads(me, (lambda s: not s.qid) if has_id else (lambda s: True))
            leads += with_new.leads(me) if not has_id else []
            # An id that only its own source knows says nothing about who else they may be.
            if leads or not has_id and not any(r.startswith(PAGE) for r in refs):
                undecided.append({"ref": refs[0], "name": said[0]["name"], "about": said[0].get("about", ""),
                                  "url": about[first][0]["locator"], "leads": leads[:5]})
                continue
        new_of.update(dict.fromkeys(refs, len(newcomers)))
        newcomers.append(Newcomer(sorted(map(as_key, refs), key=lambda k: (not curation._QID.fullmatch(k), k)),
                                  said[0]["name"], any(v.get("saint") for v in said)))

    def settled(ref: str) -> Optional[tuple]:
        return ("row", row_of[ref]) if ref in row_of else ("new", new_of[ref]) if ref in new_of else None
    out, waiting = [], Counter()
    for r in records:
        v = r["value"]
        if r["kind"] == "person" and settled(v["ref"]):
            out.append(r)
        elif r["kind"] == "link":
            a, b = settled(v["from"]), settled(v["to"])
            if v["kind"] in WAITING:
                waiting[v["kind"]] += 1
            elif a and a == b:
                report["self_tie"].append(f"{v['from']} {v['kind']} {v['to']}")
            elif a and b:
                out.append(r)
    report["waiting"] = [f"{k}: {n}" for k, n in waiting.items()]
    return Gathered(row_of, more_keys, newcomers, new_of, out, undecided, used, report)


def evidence(record: dict) -> List[dict]:
    """One piece for each passage cited, or for the page."""
    page = {"source": record["source"], "retrieved": str(record["observed_at"])[:10],
            "license": record["license"], "attribution": record["attribution"]}
    grade = record["value"].get("grade")
    return [{**page, "locator": where, **({"grade": grade} if grade else {})}
            for where in [f"{record['locator']} {c}" for c in record["value"].get("cites", ())] or [record["locator"]]]


def link_ends(kind: str, a: str, b: str) -> tuple:
    return tuple(sorted((a, b))) if kind in UNDIRECTED else (a, b)
