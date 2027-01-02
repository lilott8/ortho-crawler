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
from functools import cached_property
from typing import Dict, Iterable, List, Optional, Tuple

from ortho.review import curation
from ortho.dataset import dataset_build
from ortho.dataset import dataset_release
from ortho.dataset import dataset_sources
from ortho.saints import dedupe
from ortho.review import insights
from ortho.dataset import saint_ids
from ortho.books import topics
from ortho.dataset.dataset import FACTS, combinable, digest, fact_key, moved
from ortho.dataset.dataset_build import Built, _follow_merges, build, passed

log = logging.getLogger("ortho_scraper.audit")

TO_CHECK = 50               # ties of each source, and books, before it is trusted
LIVE = ("imported", "accepted")
SAID = (*LIVE, "disputed")              # what a release would say; not what is only suggested
# Which group of the front page a queue is in, by what answering does for the release; the order here is the
# order shown. By queue id: "ties:" and "works:" are the lists per source ("works" itself is another one).
GROUPS = {"licenses": 1, "lost": 1, "unused": 1,                                                      # blocks it
          "pairs": 2, "likely": 2, "people": 2, "pages": 2,                                           # who is who
          "disputed": 3, "changed": 3, "icons-lost": 3, "icons-changed": 3, "icons-broken": 3,        # may be wrong
          "ties:": 3, "works:": 3,
          "short": 4, "unchecked": 4, "icons-unchecked": 4,                                           # sign-off
          "topics": 5, "work_topics": 5, "read": 5, "works": 5, "writers": 5,                         # books, topics
          "app-undecided": 6, "no-feast": 6, "icons-undecided": 6, "icons-nobody": 6,                 # the app
          "unlinked": 7, "candidates": 7, "no-church": 7, "icons-held": 7, "no-text": 7, "no-wikidata": 7}     # gaps
# Where a calendar is only known as a tradition, no church is named.
_NO_CHURCH = {"eastern_orthodox", "slavic_tradition", "greek_tradition"}
# What this page may write. App approvals go through the approval page.
_MAY_SAVE = {"owiki", "person", "entry", "sainthood", "fact", "name", "place", "checked", "feast", "nofeast", "source",
             "work", "topic", "pair"}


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


def check_expected(now: Dict[str, dict], entries: Dict[str, dict], expect: Dict[str, dict]) -> None:
    """ValueError if a key of ``entries`` says something else by now than ``expect``: undo must not wipe out an
    answer given elsewhere. What says already what undo wants is fine, as the reply to a first try may be lost."""
    for key, d in entries.items():
        if key in expect and now.get(key, {"undo": True}) not in (expect[key], d):
            raise ValueError("this was answered again elsewhere since, and that answer stands")


def unjoining(decisions: Dict[str, dict], entries: Dict[str, dict]) -> List[str]:
    """The pair answers in ``decisions`` that ``entries`` withdraw, and "the same" ones they replace."""
    return [k for k, d in entries.items() if k.startswith("pair:") and k in decisions
            and (d.get("undo") or decisions[k]["status"] == curation.SAME != d.get("status"))]


def _holds(main, pair: dict) -> bool:
    """Whether a pair decision is true of the saints ``main`` finds."""
    a, b = map(main, pair["pair"])
    return None not in (a, b) and (a == b) == (pair["status"] == curation.SAME)


# --- The data set ------------------------------------------------------------

def _says(r: dict, called: Dict[str, str]) -> str:
    """A fact in one line. ``called``: the names of places, works and topics."""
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
              "work_kind": ("kind",), "work_topic": ("topic", "depth"), "work_level": ("level",), "edition": ("title", "read_at")}[kind]
    return " · ".join(called.get(r[f], r[f]) if f in ("place", "work", "topic") else str(r[f])
                      for f in fields if r.get(f))


def _released(public: List[dict]) -> Dict[str, str]:
    """{id: name} of the saints among what ``dataset_release._public`` gives."""
    return {r["id"]: r["name"] for r in public if r["record"] == "person" and r["sainthood"] == "confirmed" and not r.get("merged_into")}


class Model:
    """Everything the pages show, from one build. ``known`` includes the build's new ids."""

    def __init__(self, built: Built, decisions: Dict[str, dict], known: List[dict],
                 claims: List[dict], icons: List[dict], released: Dict[str, str],
                 rows: Iterable[dict] = (), records: Iterable[dict] = (), lines: Iterable[dict] = (),
                 questions: str = topics.QUESTIONS):
        self.built, self.decisions, self.known, self.icons = built, decisions, known, icons
        # The rows this was built from: a reader must not set them against newer ones.
        self.rows = list(rows)
        self.released = released
        now = saint_ids.current(known)
        # Who and what a release would have: confirmed, and not resting on a source held back.
        public = dataset_release._public(built)
        self.next = _released(public)
        self.unsettled = dataset_release.unsettled(public)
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
        self.lines = list(lines)            # every topic, also those nobody approved
        self.questions, self.damaged = [], None
        try:
            self.questions = topics.questions(self.lines, questions)
        except ValueError as exc:           # they only measure: everything else goes on
            self.damaged = str(exc)
        self.works = {w["id"]: w["title"] for w in self.by["work"] if not w.get("merged_into")}
        self.called = {**{id_: p["name"] for id_, p in self.place.items()}, **self.works, **{t["id"]: t["name"] for t in self.lines}}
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
        for r in self.rows:
            sid = self.id_at.get(r["qid"] or r["canonical_name"])
            if sid and not r["merged_into"]:
                self.id_at[r["canonical_name"]] = sid
        self.stored = {self.id_at.get(r["qid"] or r["canonical_name"]) for r in self.rows if not r["merged_into"]}
        self.records = list(records)
        self.pictured = {s for k, d in decisions.items() if k.startswith("icon:")
                         and d["status"] == curation.APPROVED for s in d["saints"]}
        self.saints = {id_: self._row(p) for id_, p in self.people.items()}

    importance = cached_property(insights.importance)
    overall = cached_property(insights.overall)         # only when asked for: a save has no time for it

    def lost_without(self, source: str) -> List[str]:
        """Saints the next release would lose if this source were held back: asked of the release itself."""
        held = [{**r, "may_release": "no"} if r["record"] == "source" and r["id"] == source else r for r in self.built.records]
        return sorted(self.next.keys() - _released(dataset_release._public(self.built._replace(records=held))).keys())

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

    def short(self) -> List[str]:
        """Confirmed saints with so little to read that 20 fit on one page, sorted to read alike."""
        found = []
        for s in self.saints.values():
            if s["sainthood"] != "confirmed" or s["state"] == "checked" or s["disputed"] or "text" not in s["missing"]:
                continue
            said = [f for f in self.facts_of(s["id"]) if f["status"] in SAID]      # what signing off says was seen
            if len(said) <= 6:
                found.append((sorted({e["source"] for f in said for e in f["evidence"]}), s["churches"], s["name"], s["id"]))
        return [x[-1] for x in sorted(found)]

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
        pairs = defaultdict(list)
        for f in self.by["link"]:
            row = {"id": fact_key(f), "a": f["person"], "kind": f["kind"], "b": f["other_person"], "status": f["status"],
                   "sources": sorted({e["source"] for e in f["evidence"]}), "evidence": f["evidence"]}
            pairs[frozenset((row["a"], row["b"]))].append(row)
        shown, progress = self._sample([r for them in pairs.values() for r in them], ("link",))
        return [{**r, "others": [o for o in pairs[frozenset((r["a"], r["b"]))] if o["id"] != r["id"]]} for r in shown], progress

    def _sample(self, rows: List[dict], kinds: Tuple[str, ...]) -> Tuple[List[dict], List[dict]]:
        """(facts to check, how far that is) for each source that gave records of these kinds."""
        sources, by_source = {r["source"] for r in self.records if r["kind"] in kinds}, defaultdict(list)
        for row in rows:
            for source in sources & set(row["sources"]):
                by_source[source].append(row)
        shown, progress = {}, []
        for source, rows in sorted(by_source.items()):
            sample = sorted(rows, key=lambda r: hashlib.sha1(r["id"].encode("utf-8")).hexdigest())[:TO_CHECK]
            for r in sample:
                written = self.written.get(f"fact:{r['id']}")
                shown[r["id"]] = {**r, "decided": written, "undo": self.without_move(written)}
            progress.append({"source": source, "all": len(rows), "items": [r["id"] for r in sample],
                             "checked": sum(r["status"] in ("accepted", "rejected", "disputed") for r in sample),
                             "right": sum(r["status"] == "accepted" for r in sample), "sample": len(sample)})
        return list(shown.values()), progress

    # --- books and topics ---

    def topic_rows(self) -> List[dict]:
        """Every topic, and the books it has or would have."""
        found, _ = topics.about(self.built.works, self.lines, self.lines)
        sure, maybe = defaultdict(set), defaultdict(set)
        for _, _, status, f in found:
            (maybe if status == "suggested" else sure)[f["topic"]].add(f["work"])
        out = []
        for t in self.lines:
            d, says = self.decisions.get(f"topic:{t['id']}"), digest(t)
            out.append({**t, "says": says, "state": "undecided" if not d else "changed" if d["says"] != says else d["status"], "decided": bool(d),
                        "books": len(sure[t["id"]]), "suggested": len(maybe[t["id"]] - sure[t["id"]])})
        return out

    def work_rows(self) -> List[dict]:
        out = {id_: {"id": id_, "title": title, "by": [], "topics": [], "kinds": [], "date": None, "level": None, "sources": set()}
               for id_, title in self.works.items()}
        for kind in ("authorship", "work_topic", "work_kind", "work_date", "work_level"):
            for f in self.by[kind]:
                w = out[f["work"]]
                w["sources"] |= {e["source"] for e in f["evidence"]}
                if kind == "work_topic":
                    w["topics"].append({"fact": fact_key(f), "topic": f["topic"], "status": f["status"], "depth": f.get("depth"),
                                        "decided": self.written.get(f"fact:{fact_key(f)}")})
                elif f["status"] not in LIVE:
                    continue
                elif kind == "authorship":
                    w["by"].append({"person": f["person"], "role": f["role"]})
                elif kind == "work_kind":
                    w["kinds"].append(f["kind"])
                else:
                    w[kind[len("work_"):]] = w[kind[len("work_"):]] or f[kind[len("work_"):]]
        return [{**w, "sources": sorted(w["sources"])} for w in sorted(out.values(), key=lambda w: (w["title"].casefold(), w["id"]))]

    def shelf(self, works: List[dict]) -> List[dict]:
        """What may be a book, or the same one twice: waiting, and what somebody decided. ``key`` is
        the decision's."""
        said = {}
        for r in self.records:
            if r["kind"] == "work":
                said.setdefault(r["value"]["ref"], r)
            elif r["kind"] == "holding":
                v = r["value"]
                said.setdefault(topics.library.shelf_ref(v), {**r, "locator": topics.library.page_of(v["ref"])})
        refs = defaultdict(list)                # a work's references, the one its decisions name first
        for ref, id_ in self.built.works.work_of.items():
            refs[id_].append(ref)
        same = defaultdict(list)
        for w in works:
            for a in w["by"]:
                for title in {topics.library.plain_title(t) for t, _ in self.built.works.titles.get(w["id"], ())}:
                    same[a["person"], title].append(w["id"])
        pairs = {(a, b) for ids in same.values() for a in ids for b in ids if a < b}
        out = [{"id": f"{a}={b}", "title": self.works[b], "a": a, "b": b, "key": f"work:{refs[b][0]}", "decision": None, "waiting": True}
               for a, b in sorted(pairs, key=lambda p: (self.works[p[1]].casefold(), p))
               if not any(f"work:{ref}" in self.decisions for x in (a, b) for ref in refs[x])]
        unsure = {u["ref"]: u for u in self.built.works.undecided}
        decided = {key[len("work:"):]: d for key, d in self.decisions.items() if key.startswith("work:")}
        for ref in sorted({*unsure, *decided}, key=lambda x: (said[x]["value"]["title"].casefold() if x in said else x)):
            r = unsure.get(ref) or {"title": said[ref]["value"]["title"] if ref in said else ref, "url": said[ref]["locator"] if ref in said else ""}
            out.append({"id": ref, "title": r["title"], "url": r["url"], "stranger": r.get("stranger", False), "key": f"work:{ref}",
                        "decision": decided.get(ref), "now": self.built.works.work_of.get(ref), "waiting": ref in unsure and ref not in decided})
        return out

    def authorships(self) -> Tuple[List[dict], List[dict]]:
        """(who wrote what, to check, how far that is for each source)."""
        return self._sample([{"id": fact_key(f), "person": f["person"], "work": f["work"], "role": f["role"], "status": f["status"],
                              "sources": sorted({e["source"] for e in f["evidence"]}), "evidence": f["evidence"]}
                             for f in self.by["authorship"]], ("work", "holding"))

    def reads(self) -> List[dict]:
        """Where works can be read, by title."""
        def decided(key):
            written = self.written.get(f"fact:{key}")
            return {"id": key, "decided": written, "undo": self.without_move(written)}
        return sorted(({**decided(fact_key(f)), "status": f["status"], **{k: f.get(k) for k in ("work", "title", "read_at", "language", "rights")}}
                       for f in self.by["edition"]),
                      key=lambda r: (self.works[r["work"]].casefold(), r["id"]))

    def _asked(self) -> Dict[str, int]:
        """{name of a topic a question is about: that question's place}"""
        out = {}
        for n, q in enumerate(self.questions):
            for name in q["topics"] if not q["held_out"] else ():
                out.setdefault(name, n)
        return out

    def book_queues(self, works: List[dict], rows: List[dict], shelf: List[dict], samples: List[dict], q) -> List[dict]:
        asked, open_ = self._asked(), {"imported", "suggested"}
        suggested = sorted(((asked.get(self.called[t["topic"]], len(asked) + 99), t["topic"], w["title"].casefold(), t["fact"])
                            for w in works for t in w["topics"] if t["status"] == "suggested"))
        have = {a["person"] for w in works for a in w["by"]}
        writes = {f["person"] for f in self.by["role"] if f["role"] in ("writer", "hymnographer") and f["status"] in LIVE}
        status = {fact_key(f): f["status"] for f in self.by["authorship"]}
        return [
            q("topics", "warning", "topic", "Topics to approve", "A program drafted them. Only the ones you approve are used. To change one, edit dataset/topics.jsonl; "
              "then it is asked again.", [t["id"] for t in rows if t["state"] in ("undecided", "changed")]),
            q("work_topics", "warning", "about", "Is this book about this?", "Its title suggests it. Topics our questions ask about come first.",
              [x[-1] for x in suggested]),
            q("read", "warning", "read", "Is this where to read it?", "Claude paired them by what they are about; the titles differ.",
              [r["id"] for r in self.reads() if r["status"] == "suggested"]),
            q("works", "warning", "shelf", "Books to settle", "Pages that may be a book, books by somebody we lack, and one author's books with the same title.",
              [x["id"] for x in shelf if x["waiting"]]),
            *(q(f"works:{x['source']}", "warning", "wrote", f"Books to check from {x['source']}", f"{x['checked']} of {x['sample']} checked, {x['right']} right. "
                "At least 95% should be.", [i for i in x["items"] if status[i] in open_]) for x in samples),
            q("writers", "info", "saint", "Writers without a Wikidata item or a book", "With an item, the next Books run can find what they wrote.",
              sorted((p for p in writes if p in self.people and (p not in self.qid or p not in have)), key=lambda p: (p in self.qid, self.people[p]["name"])))]

    def book_overview(self, works: List[dict], rows: List[dict], samples: List[dict]) -> dict:
        here = topics.approved(self.lines, self.decisions)
        score = topics.score(self.questions, here, self.built.records)
        held = [r for r in score.rows if r["held_out"]]
        authors, used = Counter(a["person"] for w in works for a in w["by"]), {t["topic"] for w in works for t in w["topics"] if t["status"] in LIVE}
        return {"damaged": self.damaged, "works": len(works), "about": sum(any(t["status"] in LIVE for t in w["topics"]) for w in works), "read": len({f["work"] for f in self.by["edition"] if f["status"] in LIVE}), "authors": authors.most_common(15), "writers": len(authors),
                "gender": Counter(self.saints[p]["gender"] for p in authors), "topics": Counter(t["state"] for t in rows),
                "without": [t["id"] for t in rows if t["id"] not in used],
                "score": {"passed": score.passed, "of": score.of, "approved": sum(r["approved"] for r in score.rows if not r["held_out"]),
                          "rows": [r for r in score.rows if not r["held_out"]]},
                # Only how many: whoever drafts topics mustn't see them.
                "held_out": {"passed": sum(r["passed"] for r in held), "of": len(held)},
                "samples": [{k: v for k, v in x.items() if k != "items"} for x in samples]}

    def work(self, id_: str) -> Optional[dict]:
        known = saint_ids.current(self.known)           # once, not for every id
        id_ = saint_ids.final(known, id_)
        if id_ not in self.works:
            return None
        return {"id": id_, "title": self.works[id_], "facts": [self._shown(f) for kind in FACTS for f in self.by[kind] if f.get("work") == id_],
                "refs": [{"ref": ref, "decided": f"work:{ref}" in self.decisions} for ref, w in self.built.works.work_of.items() if w == id_]}

    def fact_rows(self) -> List[dict]:
        return [{"id": fact_key(f), "kind": k, "saint": f.get("person"), "entry": f.get("commemoration"),
                 "work": f.get("work"), "says": _says(f, self.called), "status": f["status"], "note": f.get("note"),
                 "sources": sorted({e["source"] for e in f["evidence"]})}
                for k in FACTS for f in self.by[k]]

    def sources(self) -> List[dict]:
        """Every source, on what terms we have it, and how much rests on it."""
        facts = Counter(id_ for k in FACTS for f in self.by[k] if f["status"] != "rejected"
                        for id_ in {e["source"] for e in f["evidence"]})
        rows = [{**s, "facts": facts[s["id"]], "decision": self.decisions.get(f"source:{s['id']}"),
                 "state": dataset_sources.standing({"license": s["license"]}, s)} for s in self.by["source"]]
        return sorted(rows, key=lambda r: (r["id"] not in self.unsettled, -r["facts"], r["id"]))

    def queues(self, entries: List[dict], icons: List[dict], pairs: List[dict], disputes: List[dict], pages: List[dict], refs: List[dict],
               ties: List[dict], progress: List[dict], books) -> List[dict]:
        """What to do, in the order of ``GROUPS``. ``kind`` says what the items are."""
        saints = self.saints.values()
        confirmed = [s for s in saints if s["sainthood"] == "confirmed"]
        lost = dataset_release.disappeared(self.released, self.next,
                                           self.known, self.decisions, {s["id"] for s in confirmed})
        lost = [re.search(r"\(([sp]\d{6})\)$", x)[1] for x in lost]

        def q(id_, level, kind, title, why, items):
            return {"id": id_, "level": level, "kind": kind, "title": title, "why": why, "items": items}

        short = self.short()
        listed = set(short)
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
            q("disputed", "serious", "dispute", "Disputed facts",
              "Sources disagree on a birth, a repose or the like. Until you say which is right, all are released as disputed.",
              [d["id"] for d in disputes]),
            q("changed", "serious", "saint", "Changed since you checked them",
              "Something was imported or edited after the sign-off.",
              [s["id"] for s in saints if s["state"] == "changed" and s["sainthood"] != "not_a_saint"]),
            q("icons-changed", "serious", "icon", "Icons changed since you checked them",
              "Title, license, credit or image is no longer what you approved.",
              [i["key"] for i in icons if i["state"] == "changed"]),
            q("icons-broken", "serious", "icon", "Approved icons without an image file",
              "They can't be published.", [i["key"] for i in icons if not i["file"]
                                           and i["state"] in ("checked", "changed", "unchecked")]),
            q("pairs", "warning", "pair", "Pairs of names that may be one saint",
              "Joined names are one saint everywhere. What you decide changes the database when you press “Join or separate them now”.",
              [p["id"] for p in pairs]),
            q("likely", "warning", "entry", "Calendar entries with a likely saint",
              "Their title or day points to somebody. First those that could confirm a candidate, the most important candidate first.",
              insights.likely(self, [e for e in entries if e["unlinked"] and e["leads"]])),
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
            *books(q),
            q("unlinked", "warning", "entry", "Calendar entries without a saint",
              "They name several people, an event, or somebody who may be here under another name. "
              "Link the saints, or say it is about nobody; settle a name on the approval page.",
              [e["id"] for e in entries if e["unlinked"] and not e["leads"]]),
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
            q("short", "info", "saint", "Short saints to sign off in lists",
              "No life, nothing disputed and at most 6 facts: 20 are read and signed off on one page.", short),
            q("unchecked", "info", "saint", "Confirmed saints nobody has checked",
              "The sign-off itself, one page each.", [s["id"] for s in confirmed if s["state"] == "unchecked" and s["id"] not in listed])]
        order = {key: n for n, key in enumerate(GROUPS)}

        def keyed(x):
            source, colon, _ = x["id"].partition(":")
            return source + colon
        return [{**x, "group": GROUPS[keyed(x)]} for x in sorted(found, key=lambda x: order[keyed(x)]) if x["items"]]

    def overview(self, icons: List[dict], progress: List[dict]) -> dict:
        saints = list(self.saints.values())
        confirmed = [s for s in saints if s["sainthood"] == "confirmed"]
        facts = [f for k in FACTS for f in self.by[k]]
        now = self.next
        titles = {"feast": "Feast day", "names": "Other names", "text": "Life", "wikidata": "Wikidata id",
                  "icon": "Approved icon", "church": "A named church", "repose": "Date of repose",
                  "birth": "Date of birth", "place": "Place", "type": "Type of saint"}
        imported = {r["kind"] for r in self.records}        # our own list of where to read is no import
        kept_by = Counter(("slavic_tradition" in s["churches"], "greek_tradition" in s["churches"])
                          for s in confirmed)
        return {
            "joins": sum(map(len, dedupe.decided(self.rows, self.decisions, log.debug))),     # decided, database not changed yet
            "never_imported": [name for name, kinds in (("people", {"person", "link"}), ("books", {"work", "holding"}))
                               if not imported & kinds],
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

    def _shown(self, f: dict) -> dict:
        """A fact with what the page needs to change it."""
        key = fact_key(f)
        written = self.written.get(f"fact:{key}")
        ruling = self.decisions.get(written, {})
        by_hand = "record" in ruling and not {"same_as", "moved_to"} & ruling.keys()
        return {**f, "id": key, "undo": self.without_move(written), "arrived": [
                    {"saint": re.search(r"(?<=:)[sp]\d{6}", old)[0], "key": self.written[f"fact:{old}"],
                     "undo": self.without_move(self.written[f"fact:{old}"])} for old in self.arrived.get(key, ())],
                "says": _says(f, self.called), "decided": written,
                # ``unruled``: what to write to take back only the ruling on a fact added by hand.
                "by_hand": by_hand, "unruled": {"record": ruling["record"]} if by_hand and "status" in ruling else None,
                "entry_title": self.title.get(f.get("commemoration"))}

    def saint(self, sid: str) -> Optional[dict]:
        known = saint_ids.current(self.known)           # once, not for every id
        sid = saint_ids.final(known, sid)
        if sid not in self.people:
            return None

        lines = {line["id"]: line["keys"] for line in self.known
                 if saint_ids.final(known, line["id"]) == sid}
        qid = self.qid.get(sid)
        about = {"name": self.written.get(f"name:{sid}"), "sainthood": self.written.get(f"sainthood:{sid}"),
                 **{k: f"{k}:{qid}" if f"{k}:{qid}" in self.decisions else None for k in ("feast", "nofeast")}}
        return {**self.saints[sid], "stated": self.stated[sid], "sainthood_note": self.people[sid].get("sainthood_note"),
                "facts": [self._shown(f) for f in self.facts_of(sid)], "ids": lines,
                "more_books": sorted((b for b in self.built.works.leads if b["person"] == sid), key=lambda b: b["title"].casefold()),
                "decided": {k: {"key": key, **self.decisions[key]} for k, key in about.items() if key},
                "on": max((d.get("on") or "" for k, d in self.decisions.items() if curation.checked_person(k)
                           and saint_ids.final(known, curation.checked_person(k)) == sid), default=""),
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
        self.topics_path, self.questions_path = topics.PATH, topics.QUESTIONS
        self.released_path = os.path.join(os.path.dirname(os.path.abspath(ids_path)), "released.txt")
        self.lock = threading.RLock()       # also held for every write to the decisions file
        self.data, self.model, self.error, self._built_from = None, None, None, None
        # (pairs said to be different, maybe_known of the rows): slow, and nothing else changes it.
        self._doubtful = None

    def feed(self, saints: List[dict], claims: List[dict], bios: List[dict], icons: List[dict],
             records: Iterable[dict] = ()) -> None:
        """New rows from the database."""
        with self.lock:
            self.data, self._built_from = (saints, claims, bios, icons, records), None
            self._doubtful = None

    def _files(self) -> tuple:
        def stamp(path):
            return (os.stat(path).st_mtime_ns, os.stat(path).st_size) if os.path.exists(path) else None
        return tuple(map(stamp, (self.decisions_path, self.ids_path, self.works_path, self.released_path, self.topics_path,
                                 self.questions_path)))

    def _try(self, decisions: Dict[str, dict], more_ids: Iterable[dict] = (), more_works: Iterable[dict] = ()) -> tuple:
        """(model, why it can't be released or None)"""
        saints, claims, bios, icons, records = self.data
        known = saint_ids.load(self.ids_path) + list(more_ids)
        works = saint_ids.load(self.works_path, "w") + list(more_works)
        lines = topics.load(self.topics_path)
        different = sorted(curation.pairs(decisions, curation.DIFFERENT))
        if self._doubtful is None or self._doubtful[0] != different:
            self._doubtful = different, dataset_build.maybe_known(saints, claims, decisions)
        built = build(saints, claims, bios, decisions, known, icons, records, works, lines, self._doubtful[1])
        error = None
        try:
            dataset_release.load(built.records, ":memory:").close()
        except ValueError as exc:
            error = str(exc)
        return Model(built, decisions, known + built.new_ids + works + built.new_works, claims, icons,
                     dataset_release.read_released(self.released_path), saints, records, lines, self.questions_path), error

    def current(self) -> Model:
        with self.lock:
            files = self._files()
            if self._built_from != files:
                self.model, self.error = self._try(curation.load(self.decisions_path))
                self._built_from = files
            return self.model

    def model_now(self) -> Model:
        """``current``, or the last model while a save holds the lock. Only to read from."""
        if not self.lock.acquire(blocking=self.model is None):
            return self.model
        try:
            return self.current()
        finally:
            self.lock.release()

    def save(self, entries: Dict[str, dict], add: Iterable[dict] = (), again: bool = False,
             expect: Optional[Dict[str, dict]] = None) -> Dict[str, Optional[dict]]:
        """Write decisions, and new facts (``add``), if a release could still be made with
        them. ValueError if not. Returns what each key said before (``{"undo": True}``: nothing);
        saving that takes this save back. ``again``: the page sent this before and got no reply. Then
        None for a key that says so already: that may be the first try, and what was before is gone.
        ``expect``: what undo takes back, as the answer wrote it (``check_expected``)."""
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
            check_expected(before.decisions, entries, expect or {})
            for key, d in entries.items():
                curation.check(key, d)
                if key.partition(":")[0] not in _MAY_SAVE or key.startswith("checked:icon:"):
                    raise ValueError(f"{key} can't be decided here")
                if key.startswith("topic:") and not d.get("undo") and \
                        d["says"] not in {digest(t) for t in before.lines if t["id"] == key[len("topic:"):]}:
                    raise ValueError("this topic changed since you opened the page; reload and look again")
                if key.startswith("checked:") and not d.get("undo"):
                    sid = key[len("checked:"):]
                    if sid not in before.people or d["facts"] != before.check_of(sid):
                        raise ValueError("this saint changed since you opened the page; reload and look again")
                    entries[key] = {"facts": d["facts"], "on": d.get("on") or date.today().isoformat()}
            decisions = {**before.decisions, **entries}
            decisions = {k: d for k, d in decisions.items() if not d.get("undo")}
            held = self._check_pairs(before.decisions, decisions, entries)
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

            def same(k):                    # the first try may have been yesterday
                old, new = before.decisions.get(k, {"undo": True}), entries[k]
                return {**old, "on": None} == {**new, "on": None}
            return {k: None if again and same(k) else self._earlier(k, before.decisions.get(k), after, held) for k in entries}

    @staticmethod
    def _earlier(key: str, d: Optional[dict], after: Model, held: set) -> dict:
        """What to save to get ``d`` back. A sign-off or topic answer about what has changed since,
        or a pair answer that didn't hold, would be refused, so there is nothing to return to."""
        kind, _, ident = key.partition(":")
        stale = d is None \
            or kind == "pair" and key not in held \
            or kind == "checked" and (ident not in after.people or d["facts"] != after.check_of(ident)) \
            or kind == "topic" and d["says"] not in {digest(t) for t in after.lines if t["id"] == ident}
        return {"undo": True} if stale else dict(d)

    def _check_pairs(self, old: Dict[str, dict], new: Dict[str, dict], entries: Dict[str, dict]) -> set:
        """ValueError unless every pair answer of ``entries``, and every one that held before it,
        holds once carried out, and none takes back a join that the database has already. Returns the
        keys that held before."""
        said = {k for k in entries if k.startswith("pair:")}
        if not said:
            return set()
        joined = self._mains()
        for d in (old[k] for k in unjoining(old, entries)):
            if d["status"] == curation.SAME and _holds(joined, d):
                main = next(r["canonical_name"] for r in self.data[0] if r["id"] == joined(d["pair"][0]))
                raise ValueError(f"the database has joined them already; “Separate” on the page of {main} takes that back")
        main = self._mains(old)
        held = {k for k, d in old.items() if k.startswith("pair:") and _holds(main, d)}
        said = {k for k in said if k in new}
        if not said:                        # only taking back: nothing else can break
            return held
        main = self._mains(new)
        broken = [k for k, d in new.items() if k in held | said and not _holds(main, d)]
        if not broken:
            return held
        key = min(broken, key=lambda k: k in said)      # rather name an answer that was there
        d = new[key]
        gone = next((x for x in d["pair"] if main(x) is None), None)
        if gone:
            raise ValueError(f"{gone} is gone from the database; reload and look again")
        why = "that would join two Wikidata ids" if d["status"] == curation.SAME else "they would still be one saint"

        def named(o):                       # a pair needn't have a name
            return o.get("name") or " = ".join(o["pair"])
        if key not in said:
            raise ValueError(f"this goes against the answer {named(d)}: with both, {why}")
        # In the way: a ``same`` answer without which this one would hold.
        theirs = {main(x) for x in d["pair"]}
        other = next((named(o) for k, o in new.items() if k != key and k in held | said
                      and o["status"] == curation.SAME and theirs & {main(x) for x in o["pair"]}
                      and _holds(self._mains({j: v for j, v in new.items() if j != k}), d)), None)
        raise ValueError(f"{named(d)} can't be: {why}" + (f" (see the answer {other})" if other else ""))

    def _mains(self, decisions: Optional[Dict[str, dict]] = None):
        """Name or Wikidata id -> the row id of its main saint once ``decisions`` are carried
        out (without them: as the database is), or None if it has no such saint."""
        rows = self.data[0]
        if decisions is not None:
            claims = [c for c in self.data[1] if c["field"] == "feast_day"]
            rows = dedupe.carried_out(rows, *dedupe.decided(rows, decisions, log.debug), claims)
        by_id = {r["id"]: r for r in rows}
        find = {k: r for r in rows for k in (r["qid"], r["canonical_name"]) if k}

        def main(name):
            row = find.get(name)
            while row and row["merged_into"]:
                row = by_id[row["merged_into"]]
            return row and row["id"]
        return main

    def combine(self, keep: str, others: List[str]) -> Dict[str, Optional[dict]]:
        """Say that ``others`` are the fact ``keep`` in other words. Returns what ``save`` does."""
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
                # A fact added by hand, and what was ruled on it: taking this back must return both.
                entries[key] = {**({k: old[k] for k in ("record", "status", "note") if k in old} if "record" in old else {}), "same_as": keep}
            return self.save(entries)

    def move(self, id_: str, to: str) -> Dict[str, Optional[dict]]:
        """Say that a fact is about the saint ``to``. Only that fact moves. Returns what ``save`` does."""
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
            return self.save({key: {**m.decisions.get(key, {}), "moved_to": to}})

    def _row_of(self, sid: str, m: Optional[Model] = None) -> dict:
        """The database's saint behind an id. Writers leave ``m`` out, for the current one."""
        m = m or self.current()
        if sid not in m.people:
            raise ValueError("one of these saints is gone; reload and look again")
        now = saint_ids.current(m.known)
        keys = {k for line in m.known if saint_ids.final(now, line["id"]) == sid for k in line["keys"]}
        row = next((r for r in m.rows if not r["merged_into"]
                    and (r["qid"] in keys or r["canonical_name"] in keys)), None)
        if row is None:
            raise ValueError(f"{m.people[sid]['name']} came from a source, not from a list of saints; "
                             "say who they are on their own page")
        return row

    def saint(self, sid: str) -> Optional[dict]:
        m = self.model_now()
        found = m.saint(sid)
        if found:
            row = self._row_of(found["id"], m) if found["id"] in m.stored else {"id": 0}
            found["joined"] = [r["canonical_name"] for r in m.rows if r["merged_into"] == row["id"]]
        return found

    def work(self, id_: str) -> Optional[dict]:
        return self.model_now().work(id_)

    def insights(self) -> dict:
        return self.model_now().overall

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

    def summary(self, pairs: List[dict]) -> dict:
        """Everything the pages start from. ``pairs``: those of ``curate.build_pairs`` nobody decided."""
        with self.lock:
            m = self.current()
            entries, icons, pages, refs, (ties, progress) = m.entries(), m.icon_rows(), m.pages(), m.refs(), m.ties()
            works, rows, (wrote, samples) = m.work_rows(), m.topic_rows(), m.authorships()
            shelf, disputes = m.shelf(works), insights.disputes(m)
            pairs = insights.pair_rows(m, pairs, *self.data[:2])
            # Decided ones too, to change the answer.
            asked = [e for e in entries if e["unlinked"] or e["ruled"]]
            leads = insights.entry_leads(m, asked)
            several = insights.several(m, asked, leads)
            for e in entries:
                e.update(leads=leads.get(e["id"], []), several=e["id"] in several)
            return {"works": works, "topics": rows, "shelf": shelf, "wrote": wrote, "reads": m.reads(), "saints": list(m.saints.values()), "entries": entries, "icons": icons, "sources": m.sources(),
                    "places": list(m.place.values()), "pages": pages, "refs": refs, "ties": ties, "pairs": pairs, "disputes": disputes,
                    "queues": m.queues(entries, icons, pairs, disputes, pages, refs, ties, progress, lambda q: m.book_queues(works, rows, shelf, samples, q)),
                    "overview": {**m.overview(icons, progress), "books": m.book_overview(works, rows, samples)}, "error": self.error}
