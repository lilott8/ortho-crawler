"""What the data set holds and what in it needs a person: the numbers, lists and pages
behind ``curate``. Reads what ``dataset_build`` builds, so it shows exactly what a release
would contain, and saves edits as lines in ``decisions.jsonl``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import threading
from collections import Counter, defaultdict
from datetime import date
from typing import Dict, Iterable, List, Optional, Tuple

import curation
import dataset_release
import dataset_sources
import saint_ids
import topics
from dataset import FACTS, combinable, digest, fact_key, moved
from dataset_build import Built, _follow_merges, build, passed

log = logging.getLogger("ortho_scraper.audit")

TIES_TO_CHECK = 50          # of each source, before its ties are trusted
LIVE = ("imported", "accepted")
SAID = (*LIVE, "disputed")              # what a release would say; not what is only suggested
# Where a calendar is only known as a tradition, no church is named.
_NO_CHURCH = {"eastern_orthodox", "slavic_tradition", "greek_tradition"}
# What this page may write. App approvals and pairs go through the approval page.
_MAY_SAVE = {"owiki", "person", "entry", "sainthood", "fact", "name", "place", "checked", "feast", "nofeast", "source"}


# --- Icons: signed off like saints, each on its own page ---

def icon_facts(icon: dict) -> Dict[str, str]:
    """{what we say about the icon: digest}. Images are stored under the hash of their bytes."""
    said = {f: icon[f] for f in ("title", "description", "license", "attribution", "uri")}
    said["image"] = os.path.basename(icon["local_path"] or "")
    return {f: digest({"said": v}) for f, v in said.items()}


def icon_state(icon: dict, decisions: Dict[str, dict]) -> str:
    """held (by the license gate), undecided, rejected, unchecked, changed or checked."""
    key = curation.icon_key(icon["uri"])
    if icon["crawl_status"] != "approved":
        return "held"
    status = decisions.get(key, {}).get("status")
    if status != curation.APPROVED:
        return "rejected" if status else "undecided"
    seen = decisions.get(f"checked:{key}")
    if not seen:
        return "unchecked"
    return "checked" if seen["facts"] == icon_facts(icon) else "changed"


# --- The data set ------------------------------------------------------------

def _says(r: dict, places: Dict[str, dict]) -> str:
    """A fact in one line."""
    kind = r["record"]
    if kind == "text":
        return f"{r['kind']}, {len(r['body']):,} characters, {r['license']}"
    if kind == "commemoration_saint":
        return "is meant by this calendar entry"
    fields = {"name": ("text", "kind"), "life_event": ("kind", "date", "place", "manner"),
              "veneration": ("church", "veneration", "title", "glorified"),
              "observance": ("day", "church", "occasion"), "classification": ("type",),
              "link": ("kind", "other_person"), "role": ("role", "office", "since", "until"), "gender": ("value",), "depicts": ("icon",),
              "authorship": ("work", "role"), "work_name": ("text",), "work_date": ("date",), "work_language": ("language",),
              "work_kind": ("kind",), "work_topic": ("topic", "depth"), "work_level": ("level",)}[kind]
    return " · ".join(places[r[f]]["name"] if f == "place" and r[f] in places else str(r[f])
                      for f in fields if r.get(f))


class Model:
    """Everything the pages show, from one build. ``known`` includes the build's new ids."""

    def __init__(self, built: Built, decisions: Dict[str, dict], known: List[dict],
                 claims: List[dict], icons: List[dict], released: Dict[str, str],
                 rows: Iterable[dict] = (), records: Iterable[dict] = ()):
        self.built, self.decisions, self.known, self.icons = built, decisions, known, icons
        self.released = released
        now = saint_ids.current(known)
        # Who and what a release would have: confirmed, and not resting on a source held back.
        self.next = {r["id"]: r["name"] for r in dataset_release._public(built)
                     if r["record"] == "person" and r["sainthood"] == "confirmed" and not r.get("merged_into")}
        self.unsettled = dataset_release.unsettled(built)
        self.written = _follow_merges(decisions, known)
        self.passed = passed(decisions, known)
        self.arrived = defaultdict(list)    # fact id -> the ids it had under other saints
        for fact, key in self.written.items():
            to = decisions[key].get("moved_to")
            if to and key not in built.report["unused"]:
                old = fact[len("fact:"):]
                new = moved(old, saint_ids.final(now, to))
                if new != old:
                    self.arrived[new].append(old)
        self.signed = {saint_ids.final(now, sid) for sid in map(curation.checked_person, decisions) if sid}
        self.by = defaultdict(list)
        for r in built.records:
            self.by[r["record"]].append(r)
        self.people = {p["id"]: p for p in self.by["person"] if not p.get("merged_into")}
        self.title = {c["id"]: c["title"] for c in self.by["commemoration"]}
        self.place = {p["id"]: p for p in self.by["place"]}
        self.own, self.kept, self.who = defaultdict(list), defaultdict(list), defaultdict(list)
        for kind in FACTS:
            for f in self.by[kind]:
                if kind == "observance":
                    self.kept[f["commemoration"]].append(f)
                elif kind != "depicts" and "person" in f:       # about the icon, and signed off with it
                    self.own[f["person"]].append(f)
                if kind == "link":              # what it says is about both
                    self.own[f["other_person"]].append(f)
                if kind == "commemoration_saint":
                    self.who[f["commemoration"]].append(f)
        self.qid = {x["person"]: x["value"] for x in self.by["external_id"] if x["scheme"] == "wikidata"}
        self.read = {}                      # source -> when we last read it
        for c in claims:
            self.read[c["source"]] = max(self.read.get(c["source"], ""), str(c["observed_at"])[:10])
        # What the app shows on, and what an article says: neither says which church.
        self.dated, self.stated = defaultdict(set), defaultdict(list)
        id_of = {key: line["id"] for line in now.values() for key in line["keys"]}
        for c in claims:
            sid = id_of.get(c["claimed_as"])
            if sid and c["field"] == "feast_day":
                self.dated[saint_ids.final(now, sid)].add(c["value"])
            elif sid and c["field"] == "stated_feast":
                self.stated[saint_ids.final(now, sid)].append(json.loads(c["value"]))
        # A saint's name in the database, or a Wikidata id -> their id here.
        self.id_at = {key: saint_ids.final(now, sid) for key, sid in id_of.items()}
        for r in rows:
            sid = self.id_at.get(r["qid"] or r["canonical_name"])
            if sid and not r["merged_into"]:
                self.id_at[r["canonical_name"]] = sid
        self.stored = {self.id_at.get(r["qid"] or r["canonical_name"]) for r in rows if not r["merged_into"]}
        self.records = list(records)
        self.pictured = {s for k, d in decisions.items() if k.startswith("icon:")
                         and d["status"] == curation.APPROVED for s in d["saints"]}
        self.saints = {id_: self._row(p) for id_, p in self.people.items()}

    def facts_of(self, sid: str) -> List[dict]:
        """A saint's own facts, and who keeps the calendar entries that mean them."""
        own = self.own[sid]
        entries = [f["commemoration"] for f in own
                   if f["record"] == "commemoration_saint" and f["status"] in LIVE]
        return own + [o for e in entries for o in self.kept[e]]

    def check_of(self, sid: str) -> Dict[str, str]:
        """What signing this saint off says was seen: {fact id: digest}."""
        return {f"saint:{sid}": digest(self.people[sid]),
                **{fact_key(f): digest(f) for f in self.facts_of(sid) if f["status"] in SAID}}

    def _row(self, p: dict) -> dict:
        sid, facts = p["id"], self.facts_of(p["id"])
        live = [f for f in facts if f["status"] in LIVE]
        said = [f for f in facts if f["status"] in SAID]
        kinds = {(f["record"], f.get("kind")) for f in said}
        feasts = [f for f in live if f["record"] == "observance"]
        churches = {f["church"] for f in feasts} | {
            f["church"] for f in live if f["record"] == "veneration" and f["veneration"] != "not_venerated"}
        unchecked = sum(f["status"] == "imported" for f in facts) + (
            (f"saint:{sid}", digest(p)) not in self.passed)
        qid = self.qid.get(sid)
        app = self.decisions.get(curation.saint_key(qid), {}) if qid else {}
        feast = self.decisions.get(f"feast:{qid}", {})
        has = {"feast": bool(feasts), "church": bool(churches - _NO_CHURCH),
               "text": ("text", "life") in kinds, "names": any(k == "name" for k, _ in kinds),
               "wikidata": bool(qid), "birth": ("life_event", "birth") in kinds,
               "repose": bool({("life_event", "repose"), ("life_event", "taken_up")} & kinds),
               "place": any(f.get("place") for f in said if f["record"] == "life_event"),
               "type": any(k == "classification" for k, _ in kinds),
               "icon": bool(qid) and curation.saint_key(qid) in self.pictured}
        genders = {f["value"] for f in live if f["record"] == "gender"}
        return {"id": sid, "name": p["name"], "kind": p["kind"], "sainthood": p["sainthood"], "qid": qid,
                "gender": genders.pop() if len(genders) == 1 else "unknown",
                "state": "checked" if not unchecked else "changed" if sid in self.signed else "unchecked",
                "unchecked": unchecked, "facts": len(facts),
                "disputed": sum(f["status"] == "disputed" for f in facts),
                "days": sorted({f["day"] for f in feasts}), "churches": sorted(churches),
                "sources": len({e["source"] for f in facts for e in f["evidence"]}),
                "names": [f["text"] for f in live if f["record"] == "name"],
                "dated": bool(self.dated[sid] - set(feast.get("remove", ())) or feast.get("days")),
                "app": app.get("status"), "auto": bool(app.get("auto")),
                "missing": [k for k, v in has.items() if not v]}

    # --- lists ---

    def entries(self) -> List[dict]:
        nobody = set(self.built.report["unlinked"])
        out = []
        for id_, title in self.title.items():
            kept = self.kept[id_]
            out.append({"id": id_, "title": title, "days": sorted({o["day"] for o in kept}),
                        "churches": sorted({o["church"] for o in kept}),
                        "occasion": kept[0]["occasion"] if kept else "",
                        "saints": [f["person"] for f in self.who[id_] if f["status"] in LIVE],
                        "ruled": f"entry:{title}" in self.decisions, "unlinked": title in nobody})
        return out

    def icon_rows(self) -> List[dict]:
        out = []
        for i in self.icons:
            key = curation.icon_key(i["uri"])
            d = self.decisions.get(key, {})
            out.append({"key": key, "name": d.get("name") or i["title"], "title": i["title"],
                        "description": i["description"], "license": i["license"], "credit": i["attribution"],
                        "uri": i["uri"], "source": i["source"], "state": icon_state(i, self.decisions),
                        "held": i["quarantine_reason"], "saints": d.get("saints", []),
                        "feasts": d.get("feasts", []), "nobody": d.get("nobody", False),
                        "file": bool(i["local_path"]) and os.path.exists(i["local_path"]),
                        "check": icon_facts(i),
                        "on": self.decisions.get(f"checked:{key}", {}).get("on")})
        return out

    def _leads(self, leads: Iterable[tuple]) -> List[dict]:
        """[(name, Wikidata id, why)] as people of the data set."""
        found = {}
        for name, qid, why in leads:
            sid = self.id_at.get(qid) or self.id_at.get(name)
            if sid in self.people:
                found.setdefault(sid, {"id": sid, "name": self.people[sid]["name"], "why": why})
        return list(found.values())

    def pages(self) -> List[dict]:
        """OrthodoxWiki's pages about none of our saints for certain, likely ones first. Decided
        ones stay until the pages are sorted again, to undo."""
        order = ["likely", "possible", "new", "neither"]
        rows = [r["value"] for r in self.records if r["kind"] == "page" and r["value"]["class"] in order]
        return [{"id": str(v["page"]), "title": v["title"], "class": v["class"], "days": v["days"], "opening": v["opening"],
                 "url": f"https://orthodoxwiki.org/index.php?curid={v['page']}",
                 "leads": self._leads((name, None, why) for name, why in v["leads"]),
                 "decision": self.decisions.get(f"owiki:{v['title']}")}
                for v in sorted(rows, key=lambda v: (order.index(v["class"]), v["title"]))]

    def refs(self) -> List[dict]:
        """People in the sources whom no id settles, those a person settled, and those who came
        in through a source. ``now``: who they are at present."""
        unsure = {u["ref"]: u for u in self.built.undecided}
        now = {f"{x['scheme']}:{x['value']}": x["person"] for x in self.by["external_id"]}
        out = {}
        for r in self.records:
            v = r["value"]
            if r["kind"] != "person" or v["ref"] in out:
                continue
            ref, decision = v["ref"], self.decisions.get(f"person:{v['ref']}")
            if ref in unsure or decision or ref in now and now[ref] not in self.stored:
                out[ref] = {"id": ref, "name": v["name"], "about": v.get("about", ""), "url": r["locator"],
                            "leads": self._leads((x["name"], x["qid"], x["why"]) for x in unsure.get(ref, {}).get("leads", ())),
                            "unsure": ref in unsure, "decision": decision, "now": now.get(ref)}
        return sorted(out.values(), key=lambda x: (not x["leads"], x["name"]))

    def ties(self) -> Tuple[List[dict], List[dict]]:
        """(the ties to check, how far that is for each source). Chosen by a hash, so that nobody
        picks them and they stay the same."""
        pairs, by_source = defaultdict(list), defaultdict(list)
        sources = {r["source"] for r in self.records if r["kind"] == "link"}
        for f in self.by["link"]:
            row = {"id": fact_key(f), "a": f["person"], "kind": f["kind"], "b": f["other_person"], "status": f["status"],
                   "sources": sorted({e["source"] for e in f["evidence"]}), "evidence": f["evidence"]}
            pairs[frozenset((row["a"], row["b"]))].append(row)
            for source in sources & set(row["sources"]):
                by_source[source].append(row)
        shown, progress = {}, []
        for source, rows in sorted(by_source.items()):
            sample = sorted(rows, key=lambda r: hashlib.sha1(r["id"].encode("utf-8")).hexdigest())[:TIES_TO_CHECK]
            for r in sample:
                written = self.written.get(f"fact:{r['id']}")
                shown[r["id"]] = {**r, "decided": written, "undo": self.without_move(written), "others": [
                    o for o in pairs[frozenset((r["a"], r["b"]))] if o is not r]}
            progress.append({"source": source, "all": len(rows), "items": [r["id"] for r in sample],
                             "checked": sum(r["status"] in ("accepted", "rejected", "disputed") for r in sample),
                             "right": sum(r["status"] == "accepted" for r in sample), "sample": len(sample)})
        return list(shown.values()), progress

    def fact_rows(self) -> List[dict]:
        return [{"id": fact_key(f), "kind": k, "saint": f.get("person"), "entry": f.get("commemoration"),
                 "says": _says(f, self.place), "status": f["status"], "note": f.get("note"),
                 "sources": sorted({e["source"] for e in f["evidence"]})}
                for k in FACTS for f in self.by[k]]

    def sources(self) -> List[dict]:
        """Every source, on what terms we have it, and how much rests on it."""
        facts = Counter(id_ for k in FACTS for f in self.by[k] if f["status"] != "rejected"
                        for id_ in {e["source"] for e in f["evidence"]})
        rows = [{**s, "facts": facts[s["id"]], "decision": self.decisions.get(f"source:{s['id']}"),
                 "state": dataset_sources.standing({"license": s["license"]}, s)} for s in self.by["source"]]
        return sorted(rows, key=lambda r: (r["id"] not in self.unsettled, -r["facts"], r["id"]))

    def queues(self, entries: List[dict], icons: List[dict], pairs: int, pages: List[dict], refs: List[dict],
               ties: List[dict], progress: List[dict]) -> List[dict]:
        """What to do, most serious first. ``kind`` says what the items are."""
        saints = self.saints.values()
        confirmed = [s for s in saints if s["sainthood"] == "confirmed"]
        lost = dataset_release.disappeared(self.released, self.next,
                                           self.known, self.decisions, {s["id"] for s in confirmed})
        lost = [re.search(r"\(([sp]\d{6})\)$", x)[1] for x in lost]

        def q(id_, level, kind, title, why, items):
            return {"id": id_, "level": level, "kind": kind, "title": title, "why": why, "items": items}

        open_ties = {t["id"] for t in ties if t["status"] in ("imported", "suggested")}

        def missing(field):
            return [s["id"] for s in confirmed if field in s["missing"]]
        found = [
            q("lost", "critical", "saint", "Would disappear from the next release",
              "Released before, but no church is known to keep them now, or only a source you hold back. This stops a release. If many "
              "are listed, the calendar import is probably out of date.", lost),
            q("licenses", "critical", "source", "Sources without a known license",
              "Their facts are used and flagged. A release waits until you choose to show or hold each one.",
              list(self.unsettled)),
            q("unused", "critical", "decision", "Decisions that match nothing any more",
              "What they were about was renamed or is gone, so they do nothing.", self.built.report["unused"]),
            q("icons-lost", "serious", "icon", "Icons showing somebody or a feast that is gone",
              "Renamed, joined or rejected since. The icon is still released, without that link: say again what it shows.",
              self.built.report["lost_links"]),
            q("disputed", "serious", "saint", "Disputed facts",
              "Sources or people disagree; released as disputed.", [s["id"] for s in saints if s["disputed"]]),
            q("changed", "serious", "saint", "Changed since you checked them",
              "Something was imported or edited after the sign-off.",
              [s["id"] for s in saints if s["state"] == "changed" and s["sainthood"] != "not_a_saint"]),
            q("icons-changed", "serious", "icon", "Icons changed since you checked them",
              "Title, license, credit or image is no longer what you approved.",
              [i["key"] for i in icons if i["state"] == "changed"]),
            q("icons-broken", "serious", "icon", "Approved icons without an image file",
              "They can't be published.", [i["key"] for i in icons if not i["file"]
                                           and i["state"] in ("checked", "changed", "unchecked")]),
            q("pairs", "warning", "pairs", "Pairs of names that may be one saint",
              "Decided on the approval page.", [None] * pairs),
            q("pages", "warning", "page", "Pages of OrthodoxWiki to match",
              "Each may be about one of our saints, or somebody we lack. Used from the next Enrich and People runs on.",
              [p["id"] for p in pages if not p["decision"]]),
            q("people", "warning", "ref", "People in other sources who may be here already",
              "Only their names say so. Until you decide, they and their ties stay out.",
              [r["id"] for r in refs if r["unsure"] and r["id"] not in {
                  f"orthodoxwiki:{p['id']}" for p in pages if not p["decision"]}]),
            *(q(f"ties:{x['source']}", "warning", "tie", f"Ties to check from {x['source']}",
                f"{x['checked']} of {x['sample']} checked, {x['right']} right. At least 95% should be.",
                [i for i in x["items"] if i in open_ties]) for x in progress),
            q("unlinked", "warning", "entry", "Calendar entries without a saint",
              "They name several people, an event, or somebody who may be here under another name. "
              "Link the saints, or say it is about nobody; settle a name on the approval page.",
              [e["id"] for e in entries if e["unlinked"]]),
            q("candidates", "warning", "saint", "Candidates",
              "No Eastern Orthodox church is known to keep them, so they aren't released. Add the church "
              "that does, or rule them out.", [s["id"] for s in saints if s["sainthood"] == "candidate"
                                               and f"sainthood:{s['id']}" not in self.written]),
            q("no-church", "warning", "text", "Feast days left out",
              "The source gives a day but names no church.", self.built.report["no_church"]),
            q("app-undecided", "warning", "approve", "Saints undecided for the app",
              "Have a Wikidata id and a life, but no approval either way.",
              [s["id"] for s in saints if s["qid"] and "text" not in s["missing"] and not s["app"]]),
            q("no-feast", "warning", "saint", "Approved saints without a feast day",
              "The app can't announce them. First the ones whose article names a day: accept it, or say why there is none.",
              sorted((s["id"] for s in saints if s["app"] == curation.APPROVED and not s["dated"]
                      and f"nofeast:{s['qid']}" not in self.decisions), key=lambda i: (not self.stated[i], i))),
            q("icons-undecided", "warning", "icon", "Icons to decide", "Never looked at.",
              [i["key"] for i in icons if i["state"] == "undecided"]),
            q("icons-unchecked", "warning", "icon", "Approved icons nobody signed off",
              "Approved before sign-offs were recorded.", [i["key"] for i in icons if i["state"] == "unchecked"]),
            q("icons-nobody", "info", "icon", "Approved icons that don't say what they show",
              "Name a saint or a feast, or say it shows nobody in particular.",
              [i["key"] for i in icons if not (i["saints"] or i["feasts"] or i["nobody"]) and i["state"] in ("checked", "changed", "unchecked")]),
            q("icons-held", "info", "icon", "Icons held back by the license gate",
              "Their license or image couldn't be confirmed.", [i["key"] for i in icons if i["state"] == "held"]),
            q("no-text", "info", "saint", "Confirmed saints without a life", "Nothing to read about them yet.",
              missing("text")),
            q("no-wikidata", "info", "saint", "Confirmed saints without a Wikidata id",
              "Harder for others to match with their own data.", missing("wikidata")),
            q("unchecked", "info", "saint", "Confirmed saints nobody has checked",
              "The sign-off itself.", [s["id"] for s in confirmed if s["state"] == "unchecked"])]
        return [x for x in found if x["items"]]

    def overview(self, icons: List[dict], progress: List[dict]) -> dict:
        saints = list(self.saints.values())
        confirmed = [s for s in saints if s["sainthood"] == "confirmed"]
        facts = [f for k in FACTS for f in self.by[k]]
        now = self.next
        titles = {"feast": "Feast day", "names": "Other names", "text": "Life", "wikidata": "Wikidata id",
                  "icon": "Approved icon", "church": "A named church", "repose": "Date of repose",
                  "birth": "Date of birth", "place": "Place", "type": "Type of saint"}
        kept_by = Counter(("slavic_tradition" in s["churches"], "greek_tradition" in s["churches"])
                          for s in confirmed)
        return {
            "sainthood": Counter(s["sainthood"] for s in saints),
            "state": Counter(s["state"] for s in confirmed),
            "fields": [{"id": f, "title": t, "have": sum(f not in s["missing"] for s in confirmed)}
                       for f, t in titles.items()],
            "gender": {who: Counter(s["gender"] for s in saints if s["kind"] == "person"
                                    and (s["sainthood"] == "confirmed") == (who == "saints")) for who in ("saints", "others")},
            "ties": [{k: v for k, v in x.items() if k != "items"} for x in progress],
            "facts": len(facts), "status": Counter(f["status"] for f in facts),
            "kinds": {k: Counter(f["status"] for f in self.by[k]) for k in FACTS},
            "sources": Counter(e["source"] for f in facts for e in f["evidence"]).most_common(),
            "evidence": Counter(min(len({e["source"] for e in f["evidence"]}), 3) for f in facts),
            "churches": Counter(c for s in confirmed for c in s["churches"]).most_common(),
            "occasions": Counter(o["occasion"] for o in self.by["observance"]).most_common(),
            "traditions": {"both": kept_by[True, True], "slavic": kept_by[True, False],
                           "greek": kept_by[False, True], "neither": kept_by[False, False]},
            "icons": Counter(i["state"] for i in icons),
            "licenses": Counter(i["license"] or "none" for i in icons).most_common(),
            "read": self.read,
            "release": {"last": len(self.released), "next": len(now),
                        "added": sorted(now.keys() - self.released.keys()),
                        "gone": [[k, v] for k, v in sorted(self.released.items()) if k not in now],
                        "renamed": [[k, self.released[k], v] for k, v in sorted(now.items())
                                    if self.released.get(k, v) != v]}}

    # --- one saint ---

    def without_move(self, key: Optional[str]) -> dict:
        """What to write to take back that a fact is another one, or somebody else's."""
        d = self.decisions.get(key, {})
        rest = {k: v for k, v in d.items() if k not in ("same_as", "moved_to")}
        return rest if rest and rest != d else {"undo": True}

    def saint(self, sid: str) -> Optional[dict]:
        sid = saint_ids.final(self.known, sid)
        if sid not in self.people:
            return None

        def shown(f):
            key = fact_key(f)
            written = self.written.get(f"fact:{key}")
            ruling = self.decisions.get(written, {})
            return {**f, "id": key, "undo": self.without_move(written), "arrived": [
                        {"saint": re.search(r"(?<=:)[sp]\d{6}", old)[0], "key": self.written[f"fact:{old}"],
                         "undo": self.without_move(self.written[f"fact:{old}"])} for old in self.arrived.get(key, ())],
                    "says": _says(f, self.place), "decided": written,
                    "by_hand": "record" in ruling and not {"same_as", "moved_to"} & ruling.keys(),
                    "entry_title": self.title.get(f.get("commemoration"))}
        lines = {line["id"]: line["keys"] for line in self.known
                 if saint_ids.final(self.known, line["id"]) == sid}
        qid = self.qid.get(sid)
        about = {"name": self.written.get(f"name:{sid}"), "sainthood": self.written.get(f"sainthood:{sid}"),
                 **{k: f"{k}:{qid}" if f"{k}:{qid}" in self.decisions else None for k in ("feast", "nofeast")}}
        return {**self.saints[sid], "stated": self.stated[sid], "sainthood_note": self.people[sid].get("sainthood_note"),
                "facts": [shown(f) for f in self.facts_of(sid)], "ids": lines,
                "decided": {k: {"key": key, **self.decisions[key]} for k, key in about.items() if key},
                "on": max((d.get("on") or "" for k, d in self.decisions.items() if curation.checked_person(k)
                           and saint_ids.final(self.known, curation.checked_person(k)) == sid), default=""),
                "check": self.check_of(sid)}


def history(path: str) -> List[dict]:
    """Every line of the decisions file, newest first; ``when`` is its commit's day, or
    None if it isn't committed."""
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as fh:
        lines = [(n, json.loads(x)) for n, x in enumerate(fh, 1) if x.strip() and not x.startswith("#")]
    when = {}
    try:
        blame = subprocess.run(["git", "blame", "--line-porcelain", "--", os.path.basename(path)],
                               cwd=os.path.dirname(os.path.abspath(path)), capture_output=True,
                               timeout=20, check=True).stdout.decode("utf-8", "replace")
        line, commit = 0, ""
        for text in blame.split("\n"):
            head = re.match(r"([0-9a-f]{40}) \d+ (\d+)", text)
            if head:
                commit, line = head[1], int(head[2])
            elif text.startswith("author-time ") and commit.strip("0"):
                when[line] = date.fromtimestamp(int(text.split()[1])).isoformat()
    except (OSError, subprocess.SubprocessError):
        when = {n: "" for n, _ in lines}        # not in git: no dates, rather than "not committed"
    return [{"line": n, "when": when.get(n), "key": d.pop("key"), "decision": d} for n, d in reversed(lines)]


# --- What the page talks to --------------------------------------------------

class Site:
    """The current model, rebuilt when the decisions file changes, whoever changed it."""

    def __init__(self, decisions_path: str, ids_path: str):
        self.decisions_path, self.ids_path, self.works_path = decisions_path, ids_path, saint_ids.works_path(ids_path)
        self.topics_path = topics.PATH
        self.released_path = os.path.join(os.path.dirname(os.path.abspath(ids_path)), "released.txt")
        self.lock = threading.RLock()       # also held for every write to the decisions file
        self.data, self.model, self.error, self._built_from = None, None, None, None

    def feed(self, saints: List[dict], claims: List[dict], bios: List[dict], icons: List[dict],
             records: Iterable[dict] = ()) -> None:
        """New rows from the database."""
        with self.lock:
            self.data, self._built_from = (saints, claims, bios, icons, records), None

    def _files(self) -> tuple:
        def stamp(path):
            return (os.stat(path).st_mtime_ns, os.stat(path).st_size) if os.path.exists(path) else None
        return tuple(map(stamp, (self.decisions_path, self.ids_path, self.works_path, self.released_path, self.topics_path)))

    def _try(self, decisions: Dict[str, dict], more_ids: Iterable[dict] = (), more_works: Iterable[dict] = ()) -> tuple:
        """(model, why it can't be released or None)"""
        saints, claims, bios, icons, records = self.data
        known = saint_ids.load(self.ids_path) + list(more_ids)
        works = saint_ids.load(self.works_path, "w") + list(more_works)
        built = build(saints, claims, bios, decisions, known, icons, records, works, topics.load(self.topics_path))
        error = None
        try:
            dataset_release.load(built.records, ":memory:").close()
        except ValueError as exc:
            error = str(exc)
        return Model(built, decisions, known + built.new_ids + works + built.new_works, claims, icons,
                     dataset_release.read_released(self.released_path), saints, records), error

    def current(self) -> Model:
        with self.lock:
            files = self._files()
            if self._built_from != files:
                self.model, self.error = self._try(curation.load(self.decisions_path))
                self._built_from = files
            return self.model

    def save(self, entries: Dict[str, dict], add: Iterable[dict] = ()) -> None:
        """Write decisions, and new facts (``add``), if a release could still be made with
        them. ValueError if not."""
        with self.lock:
            before = self.current()
            entries = {k: dict(v) for k, v in entries.items()}
            titles = {p["title"] for p in before.pages()} if any(k.startswith("owiki:") for k in entries) else ()
            for key, d in entries.items():
                if key.startswith("owiki:"):
                    if key[len("owiki:"):] not in titles:
                        raise ValueError(f"no such page is waiting: {key[len('owiki:'):]}")
                    if "is" in d:           # said in the words of the import: it knows no ids of ours
                        row = self._row_of(d["is"])
                        entries[key] = {"qid": row["qid"]} if row["qid"] else {"name": row["canonical_name"]}
            there = {fact_key(f) for kind in FACTS for f in before.by[kind]}
            for r in add:
                if r.get("record") not in FACTS or not r.get("evidence"):
                    raise ValueError("a new fact needs its kind of record and its evidence")
                if fact_key(r) in there:
                    raise ValueError("this fact is already there; accept or dispute that one")
                entries[f"fact:{fact_key(r)}"] = {"record": r}
            if not entries:
                raise ValueError("nothing to save")
            for key, d in entries.items():
                curation.check(key, d)
                if key.partition(":")[0] not in _MAY_SAVE or key.startswith("checked:icon:"):
                    raise ValueError(f"{key} can't be decided here")
                if key.startswith("checked:") and not d.get("undo"):
                    sid = key[len("checked:"):]
                    if sid not in before.people or d["facts"] != before.check_of(sid):
                        raise ValueError("this saint changed since you opened the page; reload and look again")
                    entries[key] = {"facts": d["facts"], "on": date.today().isoformat()}
            decisions = {**before.decisions, **entries}
            decisions = {k: d for k, d in decisions.items() if not d.get("undo")}
            # An id must be written down before anything names it, or it could go to somebody else.
            named = set(re.findall(r"\b[spw]\d{6}\b", json.dumps(entries)))
            first, works = ([] if named.isdisjoint(line["id"] for line in new) else new
                            for new in (before.built.new_ids, before.built.new_works))
            after, error = self._try(decisions, first, works)
            nothing = set(after.built.report["unused"]) & set(entries)
            if nothing:
                raise ValueError(f"matches nothing in the data set: {', '.join(sorted(nothing))}")
            if error and not self.error:
                raise ValueError(error)
            saint_ids.append(self.ids_path, first)
            saint_ids.append(self.works_path, works)
            curation.append(self.decisions_path, entries)
            self.model, self.error, self._built_from = after, error, self._files()

    def combine(self, keep: str, others: List[str]) -> None:
        """Say that ``others`` are the fact ``keep`` in other words."""
        with self.lock:
            m = self.current()
            facts = {fact_key(f): f for kind in FACTS for f in m.by[kind]}
            for id_ in [keep, *others]:
                if id_ not in facts or facts[id_]["status"] == "rejected":
                    raise ValueError("one of these facts is gone or rejected; reload and look again")
            if not others or not all(combinable(o, keep) for o in others):
                raise ValueError("only facts of one kind, about one saint, can be combined")
            entries = {}
            for other in others:
                key = m.written.get(f"fact:{other}", f"fact:{other}")
                old = m.decisions.get(key, {})
                entries[key] = {**({"record": old["record"]} if "record" in old else {}), "same_as": keep}
            self.save(entries)

    def move(self, id_: str, to: str) -> None:
        """Say that a fact is about the saint ``to``. Only that fact moves."""
        with self.lock:
            m = self.current()
            facts = {fact_key(f): f for kind in FACTS for f in m.by[kind]}
            f, own = facts.get(id_), facts.get(moved(id_, to))
            if f is None or f["status"] == "rejected":
                raise ValueError("this fact is gone or rejected; reload and look again")
            if to not in m.people or to in (f.get("person"), f.get("other_person")):
                raise ValueError("pick another saint")
            if id_ in m.arrived:
                raise ValueError("this fact was moved here; move it back first")
            if any(e["locator"].startswith("feast:") for e in f["evidence"]):
                raise ValueError("this feast day is a correction; change it with Correct feast days")
            if own and own["status"] == "rejected":
                raise ValueError("that saint has this fact already, rejected; restore it there first")
            if own and digest(own) != digest(f):
                raise ValueError("that saint has such a fact already, and it says something else; settle that one first")
            key = m.written.get(f"fact:{id_}", f"fact:{id_}")
            self.save({key: {**m.decisions.get(key, {}), "moved_to": to}})

    def _row_of(self, sid: str) -> dict:
        """The database's saint behind an id."""
        m = self.current()
        if sid not in m.people:
            raise ValueError("one of these saints is gone; reload and look again")
        keys = {k for line in m.known if saint_ids.final(m.known, line["id"]) == sid for k in line["keys"]}
        row = next((r for r in self.data[0] if not r["merged_into"]
                    and (r["qid"] in keys or r["canonical_name"] in keys)), None)
        if row is None:
            raise ValueError(f"{m.people[sid]['name']} came from a source, not from a list of saints; "
                             "say who they are on their own page")
        return row

    def saint(self, sid: str) -> Optional[dict]:
        with self.lock:
            found = self.current().saint(sid)
            if found:
                row = self._row_of(found["id"]) if found["id"] in self.model.stored else {"id": 0}
                found["joined"] = [r["canonical_name"] for r in self.data[0] if r["merged_into"] == row["id"]]
            return found

    def join(self, main: str, others: List[str]) -> List[Tuple[str, int]]:
        """Decide that ``others`` are the saint ``main``; returns the (name, row id of the
        main saint) that the database has to merge."""
        with self.lock:
            winner, losers = self._row_of(main), [self._row_of(s) for s in dict.fromkeys(others)]
            if not losers or winner in losers:
                raise ValueError("joining needs two different saints")
            if any(r["qid"] for r in losers):
                raise ValueError("a saint with a Wikidata id has to be the main one, and two of "
                                 "them can't be joined: they are different people there")
            self._decide_pairs(winner, losers, curation.SAME)
            return [(r["canonical_name"], winner["id"]) for r in losers]

    def separate(self, main: str, name: str) -> List[str]:
        """Decide that ``name`` is somebody else after all; returns the names to split."""
        with self.lock:
            winner = self._row_of(main)
            row = next((r for r in self.data[0] if r["canonical_name"] == name
                        and r["merged_into"] == winner["id"]), None)
            if row is None:
                raise ValueError("this name isn't joined to that saint")
            self._decide_pairs(winner, [row], curation.DIFFERENT)
            return [name]

    def _decide_pairs(self, winner: dict, rows: List[dict], status: str) -> None:
        def ident(r):
            return r["qid"] or r["canonical_name"]
        entries = {}
        if status == curation.DIFFERENT:        # or an older answer would join them again
            theirs = {x for r in rows for x in (r["qid"], r["canonical_name"]) if x}
            entries = {k: {"undo": True} for k, d in curation.load(self.decisions_path).items()
                       if k.startswith("pair:") and d["status"] == curation.SAME and theirs & set(d["pair"])}
        for r in rows:
            entries[curation.pair_key(ident(r), ident(winner))] = {
                "status": status, "name": f"{r['canonical_name']} = {winner['canonical_name']}",
                "pair": [ident(r), ident(winner)]}
        curation.append(self.decisions_path, entries)

    def summary(self, pairs: int) -> dict:
        with self.lock:
            m = self.current()
            entries, icons, pages, refs, (ties, progress) = m.entries(), m.icon_rows(), m.pages(), m.refs(), m.ties()
            return {"saints": list(m.saints.values()), "entries": entries, "icons": icons, "sources": m.sources(),
                    "places": list(m.place.values()), "pages": pages, "refs": refs, "ties": ties,
                    "queues": m.queues(entries, icons, pairs, pages, refs, ties, progress),
                    "overview": m.overview(icons, progress), "error": self.error}
