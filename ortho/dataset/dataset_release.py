"""The ``dataset`` command: builds the curated data set of saints, checks it, compares it
with the previous release and writes the files. All of them are made from scratch.

What can't be made again is in git: the decisions, and the ids handed out here.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sqlite3
from collections import Counter, defaultdict
from typing import Collection, Dict, List, Optional, Set

from ortho.review import curation
from ortho.dataset import dataset
from ortho.dataset import dataset_sources
from ortho.dataset import saint_ids
from ortho.books import topics
from ortho.dataset.dataset_build import Built, build, confirmed, included
from ortho.saints.orthocal import clean_commemoration

log = logging.getLogger("ortho_scraper.dataset")

_TYPES = {"INTEGER": "integer", "REAL": "number"}


def load(records: List[dict], path: str) -> sqlite3.Connection:
    conn = dataset.create(path)
    for r in records:
        dataset.add(conn, r)
    dataset.check(conn)
    return conn


def _title(text: str) -> str:
    return clean_commemoration(text) or text


def _public(built: Built) -> List[dict]:
    """The records of everybody with a reason to be here, without rejected facts, and without anything that
    rests on a source which is held back or said no. Sources nobody settled yet still
    count here: ``unsettled`` names them, and then there is no release."""
    sources = {r["id"]: r for r in built.records if r["record"] == "source"}
    facts, gone = [], set()
    for r in built.records:
        if "evidence" in r:
            left = [e for e in r["evidence"]
                    if dataset_sources.standing(e, sources[e["source"]]) not in ("no", "held")]
            if len(left) < len(r["evidence"]) and not any(e.get("supports", True) for e in left):
                if r["record"] == "observance":
                    gone.add(r["commemoration"])
            elif r["status"] not in ("rejected", "suggested"):
                facts.append({**r, "evidence": left})
    # An entry that no calendar is left to give goes too: its title is the calendar's words.
    gone -= {f["commemoration"] for f in facts if f["record"] == "observance"}
    facts = [f for f in facts if f.get("commemoration") not in gone]

    people = {r["id"]: r for r in built.records if r["record"] == "person"}

    def main(id_: str) -> str:
        while people[id_].get("merged_into"):
            id_ = people[id_]["merged_into"]
        return id_
    names = _names(built, facts, gone)
    # Judged again by the facts that are left: a saint whose calendar is held back may still be here
    # for another reason, but not as a saint.
    saints = confirmed(facts)
    people = {id_: {**p, "sainthood": "candidate"} if p["sainthood"] == "confirmed" and main(id_) not in saints else p
              for id_, p in people.items()}
    here = [p for id_, p in people.items() if names.get(id_) and not p.get("merged_into")]
    named = {p["id"] for p in here}
    why = included(here, [f for f in facts if f["record"] != "link" or {f["person"], f["other_person"]} <= named])
    kept = {r["person"] for r in why}
    ids = {id_ for id_ in people if main(id_) in kept}
    about = ("person", "other_person", "group", "member")
    plain = [{**people[r["id"]], "name": names[r["id"]] or names[main(r["id"])]} if r["record"] == "person" else r
             for r in built.records if "evidence" not in r and (r["record"] != "person" or r["id"] in ids)
             and r["record"] != "included_for"
             # Somebody's id at a source that isn't settled, is held back, or says no.
             and not (r["record"] in ("external_id", "work_external_id") and r["scheme"] in sources and dataset_sources.standing(
                 sources[r["scheme"]], sources[r["scheme"]]) not in ("yes", "shown"))
             and not (r["record"] == "commemoration" and r["id"] in gone)
             and not (r["record"] == "icon" and dataset_sources.standing(r, sources[r["source"]]) in ("no", "held"))]
    icons = {r["id"] for r in plain if r["record"] == "icon"}
    called = _titles(built, facts, sources)
    plain = [{**r, "title": called[r["id"]]} if r["record"] == "work" else r for r in plain]
    works = {w for w in _works(built, plain + facts, ids) if called.get(w)} | {""}        # most records are about none
    out = [r for r in plain + why + facts if all(r[f] in ids for f in about if f in r)
           and (r["record"] != "depicts" or r["icon"] in icons)
           and (r["record"] != "work" or (r.get("merged_into") or r["id"]) in works) and r.get("work", "") in works]
    places = {r["place"] for r in out if r["record"] == "life_event" and r.get("place")}
    cited = {e["source"] for r in out for e in r.get("evidence", ())} | {
        r["source"] for r in out if r["record"] == "icon"} | {
        r["scheme"] for r in out if r["record"] in ("external_id", "work_external_id")}
    return [r for r in out if (r["record"] != "place" or r["id"] in places)
            and (r["record"] != "source" or r["id"] in cited)]


def _works(built: Built, left: List[dict], people: Collection[str]) -> Set[str]:
    """Works by somebody released, and those nobody ever named an author of, if anything about them is ``left``."""
    by = {r["work"] for r in built.records if r["record"] == "authorship"}
    return {r["work"] for r in left if "work" in r and (
        r["work"] not in by or r["record"] == "authorship" and r["person"] in people and r["status"] in ("imported", "accepted"))}


def _titles(built: Built, left: List[dict], sources: Dict[str, dict]) -> Dict[str, Optional[str]]:
    """{work: the title to release}: like ``_names``, one in the words of a source that is left, or None."""
    fine = defaultdict(set)
    for f in left:
        if f["record"] == "work_name":
            fine[f["work"]].add(f["text"])
    named = {(r["work"], r["text"]) for r in built.records if r["record"] == "work_name"}
    given = built.works.titles if built.works else {}

    def of(r: dict) -> Optional[str]:
        id_ = r.get("merged_into") or r["id"]
        may = [text for text, e in given.get(id_, ()) if (text in fine[id_] if (id_, text) in named else
               dataset_sources.standing(e, sources[e["source"]]) not in ("no", "held"))]
        return r["title"] if id_ not in given or r["title"] in may else next(iter(may), None)
    return {r["id"]: of(r) for r in built.records if r["record"] == "work"}


def _names(built: Built, facts: List[dict], gone: Set[str]) -> Dict[str, Optional[str]]:
    """{person: the name to release}. Who only has one in the words of a calendar that is left
    out gets another that is left, or None: without a name there is nobody to release."""
    title = {r["id"]: _title(r["title"]) for r in built.records if r["record"] == "commemoration"}
    lost = {title[id_] for id_ in gone} - {t for id_, t in title.items() if id_ not in gone}
    # Wikipedia or a person named these.
    known = {r["person"] for r in built.records if r["record"] == "external_id"
             and r["scheme"] == "wikidata"} | set(built.named)
    other = {}
    for f in sorted((f for f in facts if f["record"] in ("commemoration_saint", "name")
                     and f["status"] in ("imported", "accepted")),
                    key=lambda f: (f["record"], f.get("commemoration") or f["text"])):
        other.setdefault(f["person"], title[f["commemoration"]] if f["record"] != "name" else f["text"])
    return {r["id"]: r["name"] if r["name"] not in lost or r["id"] in known else other.get(r["id"])
            for r in built.records if r["record"] == "person"}


def unsettled(public: List[dict]) -> Dict[str, int]:
    """Sources a release would use although nobody knows their license or chose to show or
    hold them, with the number of facts, most first. ``public``: what ``_public`` gives."""
    sources = {r["id"]: r for r in public if r["record"] == "source"}
    return dict(Counter(id_ for r in public for id_ in {
        id_ for id_, e in ([(r["source"], r)] if r["record"] == "icon" else
                           [(e["source"], e) for e in r.get("evidence", ())])
        if dataset_sources.standing(e, sources[id_]) == "undecided"}).most_common())


def _write_lines(path: str, rows: List[dict]) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        fh.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)


def _read_flat(out_dir: str) -> Dict[str, dict]:
    path = os.path.join(out_dir, "saints.jsonl")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        return {s["id"]: s for s in map(json.loads, fh)}


def read_released(path: str) -> Dict[str, str]:
    """{id: name} of the last release, from the committed list next to the ids. The
    release itself isn't in git, so another clone would have nothing to compare with."""
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        return dict(line.rstrip("\n").split(" ", 1) for line in fh if line.strip())


def disappeared(released: Dict[str, str], flat: Dict[str, dict], known: List[dict],
          decisions: Dict[str, dict], saints: Collection[str]) -> List[str]:
    """Saints that disappeared although nobody joined them or ruled them out. ``saints`` are
    the confirmed ones: if one of them is missing, a source was held back, and no decision
    about the saint explains that."""
    now = saint_ids.current(known)

    def explained(id_: str) -> bool:
        final = saint_ids.final(now, id_)
        if final in flat or final in saints:
            return final in flat
        return (f"sainthood:{id_}" in decisions
                or any(k.startswith("fact:commemoration_saint:") and k.endswith(f":{id_}")
                       and "moved_to" in d for k, d in decisions.items())
                or any(f"entry:{key}" in decisions
                       or decisions.get(curation.saint_key(key), {}).get("status") == curation.REJECTED
                       for key in now.get(id_, {"keys": ()})["keys"]))
    return [f"{name} ({id_})" for id_, name in released.items() if not explained(id_)]


def _source(r: dict) -> dict:
    unknown = r["may_release"] != "yes"
    return {"title": f"{r['name']} ({'license unknown: not covered by our license' if unknown else r['license']})",
            **({"path": r["url"]} if r["url"] else {})}


def _write(records: List[dict], folder: str, version: str) -> Dict[str, dict]:
    """All files but the list of changes; returns the flat saints."""
    with open(os.path.join(dataset.HERE, "fields.json"), encoding="utf-8") as fh:
        described = json.load(fh)
    os.makedirs(os.path.join(folder, "records"))
    # Texts have stricter licenses than facts, so they stay out of everything else.
    conn = load([r for r in records if r["record"] != "text"], os.path.join(folder, "saints.sqlite"))
    conn.execute("DROP TABLE text")
    conn.commit()
    resources = []

    def resource(path: str, about: dict, types: Dict[str, str], **more) -> None:
        resources.append({
            "name": re.sub(r"\W+", "-", os.path.splitext(path)[0]).lower(), "path": path,
            "description": about[""], **more, "schema": {"fields": [
                {"name": f, "type": types.get(f, "any"), "description": text}
                for f, text in about.items() if f]}})
    resources.append({"name": "sqlite", "path": "saints.sqlite", "format": "sqlite",
                      "description": "Every table of records/ in one SQLite file."})
    for table, in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
        columns = {c[1]: _TYPES.get(c[2], "string") for c in conn.execute(f"PRAGMA table_info({table})")}
        rows = conn.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
        path = f"records/{table}.jsonl"
        _write_lines(os.path.join(folder, path), [dict(zip(columns, row)) for row in rows])
        resource(path, {k: described[table][k] for k in ["", *columns]}, columns)

    flat = {id_: dataset.flat(conn, id_) for id_, in conn.execute(
        "SELECT id FROM person WHERE merged_into IS NULL AND sainthood = 'confirmed' ORDER BY id").fetchall()}
    conn.close()
    _write_lines(os.path.join(folder, "saints.jsonl"), list(flat.values()))
    resource("saints.jsonl", described["saints.jsonl"], {})
    _write_lines(os.path.join(folder, "texts.jsonl"), [
        {"fact": dataset.fact_key(r), **{k: v for k, v in r.items() if k != "record"}}
        for r in records if r["record"] == "text"])
    resource("texts.jsonl", described["texts.jsonl"], {}, licenses=[
        {"name": "CC-BY-SA-4.0", "title": "Texts from Wikipedia; see each text"},
        {"name": "CC-BY-SA-2.5", "title": "Texts from OrthodoxWiki, also under the GFDL; see each text"}])
    with open(os.path.join(folder, "datapackage.json"), "w", encoding="utf-8") as fh:
        json.dump({"name": "orthodox-saints", "title": "Saints, teachers and writers of the Eastern Orthodox Church",
                   "version": version, "description":
                   "Blank always means unknown, never no. Our own work is under CC BY 4.0. That "
                   "doesn't cover evidence whose license is unknown, nor the texts, which each "
                   "have their own.",
                   "licenses": [{"name": "CC-BY-4.0", "title": "Our own work in this data set",
                                 "path": "https://creativecommons.org/licenses/by/4.0/"}],
                   "sources": [_source(r) for r in records if r["record"] == "source"],
                   "resources": resources}, fh, ensure_ascii=False, indent=1)
    return flat


def _changes(old: Dict[str, dict], new: Dict[str, dict], merged: Dict[str, str], version: str) -> str:
    if not old:
        return f"# {version}\n\nFirst release: {len(new)} saints.\n"
    added, removed = sorted(new.keys() - old.keys()), sorted(old.keys() - new.keys())
    changed = sorted(i for i in new.keys() & old.keys() if new[i] != old[i])
    out = [f"# {version}", "", f"{len(new)} saints: {len(added)} added, {len(removed)} removed, "
           f"{len(changed)} changed since the last release."]
    for title, ids, saints in (("Added", added, new), ("Removed", removed, old), ("Changed", changed, new)):
        if ids:
            out += ["", f"## {title}", ""] + [
                f"- {saints[i]['name']} ({i})" + (f", now {merged[i]}" if i in merged else "") for i in ids]
    return "\n".join(out) + "\n"


def _review(built: Built) -> str:
    """What a person could settle next; the ids are for decisions.jsonl."""
    qids = {r["person"]: r["value"] for r in built.records
            if r["record"] == "external_id" and r["scheme"] == "wikidata"}
    candidates = [f"{r['id']} {r['name']} ({qids.get(r['id'], 'no Wikidata id')})" for r in built.records
                  if r["record"] == "person" and r["sainthood"] == "candidate" and not r.get("merged_into")]
    out = []
    for title, lines in (
            ("Decisions that match nothing any more", built.report["unused"]),
            ("Icons showing somebody or a feast that is gone", built.report["lost_links"]),
            ("Calendar entries without a saint (link them with entry:)", built.report["unlinked"]),
            ("Candidates: no church is known to keep them", candidates),
            ("Feast days left out, because the source names no church", built.report["no_church"])):
        out += [f"# {title}: {len(lines)}", "", *lines, ""]
    return "\n".join(out)


async def run_dataset(db, out_dir: str, decisions_path: str, ids_path: str, version: str,
                      allow_losses: bool = False, records: Optional[List[dict]] = None) -> None:
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError(f"the version must look like 1.2.0, not {version!r}")
    out_dir = os.path.abspath(out_dir)
    if os.path.isdir(out_dir) and os.listdir(out_dir) and not os.path.exists(
            os.path.join(out_dir, "datapackage.json")):
        raise ValueError(f"{out_dir} is not a release; it would be replaced")
    decisions, known = curation.load(decisions_path), saint_ids.load(ids_path)
    works_path = saint_ids.works_path(ids_path)
    built = build(await db.all_saint_names(include_merged=True), await db.dataset_claims(),
                  await db.export_saints(), decisions, known, await db.audit_icons(),
                  await db.source_records() if records is None else records, saint_ids.load(works_path, "w"), topics.load())
    load(built.records, ":memory:").close()            # the hidden ones must be right too
    flagged = unsettled(_public(built))
    if flagged:
        raise ValueError(
            "nobody knows yet whether we may pass these sources on; nothing was released. Settle each on "
            "the review site, or with a source:<id> decision: "
            + ", ".join(f"{id_} ({n} facts)" for id_, n in flagged.items()))

    tmp = out_dir + ".tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        flat, old = _write(_public(built), tmp, version), _read_flat(out_dir)
        if not flat:
            raise ValueError("no saint is confirmed; has `calendar` been run?")
        merged = {line["id"]: line["merged_into"] for line in saint_ids.current(
            known + built.new_ids).values() if "merged_into" in line}
        released_path = os.path.join(os.path.dirname(os.path.abspath(ids_path)), "released.txt")
        released = read_released(released_path)
        lost = disappeared(released, flat, known + built.new_ids, decisions,
                           {r["id"] for r in built.records if r["record"] == "person" and r["sainthood"] == "confirmed"})
        if lost and not allow_losses:
            raise ValueError(f"{len(lost)} of {len(released)} saints would disappear; nothing was "
                             f"released. If that is right, use --allow-losses:\n" + "\n".join(lost))
        with open(os.path.join(tmp, "CHANGES.md"), "w", encoding="utf-8") as fh:
            fh.write(_changes(old, flat, merged, version))
        # The ids first: a release with ids that nobody wrote down would be worse than none.
        saint_ids.append(ids_path, built.new_ids)
        saint_ids.append(works_path, built.new_works)
        old_dir = out_dir + ".old"
        shutil.rmtree(old_dir, ignore_errors=True)
        if os.path.exists(out_dir):
            os.rename(out_dir, old_dir)
        os.rename(tmp, out_dir)
        shutil.rmtree(old_dir, ignore_errors=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    with open(released_path, "w", encoding="utf-8") as fh:
        fh.writelines(f"{id_} {s['name']}\n" for id_, s in flat.items())
    if built.report["lost_links"]:
        log.warning("[dataset] icons showing somebody or a feast that is gone: %s",
                    ", ".join(built.report["lost_links"]))
    if built.report["unused"]:
        log.warning("[dataset] decisions that match nothing any more: %s",
                    ", ".join(built.report["unused"]))
    review = os.path.join(os.path.dirname(out_dir), "review.txt")
    with open(review, "w", encoding="utf-8") as fh:
        fh.write(_review(built))
    log.info("[dataset] %s: %d saint(s) released in %s; %d new id(s) in %s, commit them; "
             "%d calendar entries without a saint, see %s", version, len(flat), out_dir,
             len(built.new_ids) + len(built.new_works), os.path.dirname(os.path.abspath(ids_path)), len(built.report["unlinked"]), review)
