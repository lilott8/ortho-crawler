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
from typing import Dict, List

import curation
import dataset
import saint_ids
from dataset_build import Built, build

log = logging.getLogger("ortho_scraper.dataset")

_SOURCES = [
    {"title": "orthocal.info (MIT)", "path": "https://github.com/brianglass/orthocal-python"},
    {"title": "Wikidata (CC0)", "path": "https://www.wikidata.org"},
    {"title": "Wikipedia (texts, CC BY-SA 4.0)", "path": "https://en.wikipedia.org"},
    {"title": "OrthodoxWiki (texts, CC BY-SA 2.5 and GFDL)", "path": "https://orthodoxwiki.org"}]
_TYPES = {"INTEGER": "integer", "REAL": "number"}


def load(records: List[dict], path: str) -> sqlite3.Connection:
    conn = dataset.create(path)
    for r in records:
        dataset.add(conn, r)
    dataset.check(conn)
    return conn


def _public(built: Built) -> List[dict]:
    """The records of confirmed saints, without rejected facts."""
    people = {r["id"]: r for r in built.records if r["record"] == "person"}

    def shown(id_: str) -> bool:
        while people[id_].get("merged_into"):
            id_ = people[id_]["merged_into"]
        return people[id_]["sainthood"] == "confirmed"
    ids = {id_ for id_ in people if shown(id_)}
    about = ("person", "other_person", "group", "member")
    out = [r for r in built.records
           if r.get("status") not in ("rejected", "suggested") and (r["record"] != "person" or r["id"] in ids)
           and all(r[f] in ids for f in about if f in r)]
    places = {r["place"] for r in out if r["record"] == "life_event" and r.get("place")}
    return [r for r in out if r["record"] != "place" or r["id"] in places]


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
          decisions: Dict[str, dict]) -> List[str]:
    """Saints that disappeared although nobody joined them or ruled them out."""
    now = saint_ids.current(known)

    def explained(id_: str) -> bool:
        return (saint_ids.final(known, id_) in flat or f"sainthood:{id_}" in decisions
                or any(k.startswith("fact:commemoration_saint:") and k.endswith(f":{id_}")
                       and "moved_to" in d for k, d in decisions.items())
                or any(f"entry:{key}" in decisions
                       or decisions.get(curation.saint_key(key), {}).get("status") == curation.REJECTED
                       for key in now.get(id_, {"keys": ()})["keys"]))
    return [f"{name} ({id_})" for id_, name in released.items() if not explained(id_)]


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
        "SELECT id FROM person WHERE merged_into IS NULL ORDER BY id").fetchall()}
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
        json.dump({"name": "orthodox-saints", "title": "Saints of the Eastern Orthodox Church",
                   "version": version, "description":
                   "Blank always means unknown, never no. No license has been chosen for the "
                   "facts yet: don't pass them on. Each text has its own license.",
                   "sources": _SOURCES, "resources": resources}, fh, ensure_ascii=False, indent=1)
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
            ("Calendar entries without a saint (link them with entry:)", built.report["unlinked"]),
            ("Candidates: no church is known to keep them", candidates),
            ("Feast days left out, because the source names no church", built.report["no_church"])):
        out += [f"# {title}: {len(lines)}", "", *lines, ""]
    return "\n".join(out)


async def run_dataset(db, out_dir: str, decisions_path: str, ids_path: str, version: str,
                      allow_losses: bool = False) -> None:
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError(f"the version must look like 1.2.0, not {version!r}")
    out_dir = os.path.abspath(out_dir)
    if os.path.isdir(out_dir) and os.listdir(out_dir) and not os.path.exists(
            os.path.join(out_dir, "datapackage.json")):
        raise ValueError(f"{out_dir} is not a release; it would be replaced")
    decisions, known = curation.load(decisions_path), saint_ids.load(ids_path)
    built = build(await db.all_saint_names(include_merged=True), await db.dataset_claims(),
                  await db.export_saints(), decisions, known)
    load(built.records, ":memory:").close()            # the hidden ones must be right too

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
        lost = disappeared(released, flat, known + built.new_ids, decisions)
        if lost and not allow_losses:
            raise ValueError(f"{len(lost)} of {len(released)} saints would disappear; nothing was "
                             f"released. If that is right, use --allow-losses:\n" + "\n".join(lost))
        with open(os.path.join(tmp, "CHANGES.md"), "w", encoding="utf-8") as fh:
            fh.write(_changes(old, flat, merged, version))
        # The ids first: a release with ids that nobody wrote down would be worse than none.
        saint_ids.append(ids_path, built.new_ids)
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
    if built.report["unused"]:
        log.warning("[dataset] decisions that match nothing any more: %s",
                    ", ".join(built.report["unused"]))
    review = os.path.join(os.path.dirname(out_dir), "review.txt")
    with open(review, "w", encoding="utf-8") as fh:
        fh.write(_review(built))
    log.info("[dataset] %s: %d saint(s) released in %s; %d new id(s) in %s, commit them; "
             "%d calendar entries without a saint, see %s", version, len(flat), out_dir,
             len(built.new_ids), os.path.dirname(os.path.abspath(ids_path)), len(built.report["unlinked"]), review)
