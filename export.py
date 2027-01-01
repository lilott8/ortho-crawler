"""Publishes the approved catalog for the Android app (the ``export`` subcommand).

Writes a small SQLite file (text, links, credits) and a folder of resized images.
Only what ``decisions.jsonl`` approves is exported, on top of the license gate the
``Storage.export_*`` queries already apply. Full rebuild of the database each run.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import sqlite3
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageOps

import curation
import dataset_sources
from storage import Storage

log = logging.getLogger("ortho_scraper.export")

MAX_SIDE = 1200
QUALITY = 75

_SCHEMA = """
CREATE TABLE entries (
    id         TEXT PRIMARY KEY,
    category   TEXT NOT NULL,
    name       TEXT NOT NULL,
    alt_names  TEXT NOT NULL,   -- one per line, for search; '' when none
    body       TEXT NOT NULL,
    feast_days TEXT NOT NULL,   -- comma-separated MM-DD, '' when none
    image      TEXT,            -- file name in the images folder; icons only
    credit     TEXT NOT NULL
);
CREATE TABLE icon_saints (
    icon_id  TEXT NOT NULL REFERENCES entries(id),
    saint_id TEXT NOT NULL REFERENCES entries(id),
    PRIMARY KEY (icon_id, saint_id)
);
"""


def image_name(local_path: str) -> str:
    """Stored files are already named by the hash of their bytes, so a changed
    image gets a new name and phones never show a stale copy."""
    return os.path.splitext(os.path.basename(local_path))[0] + ".webp"


def publish_image(local_path: str, images_dir: str) -> Optional[str]:
    """Writes the phone-sized copy once; None when the image can't be read."""
    name = image_name(local_path)
    out = os.path.join(images_dir, name)
    if not os.path.exists(out):
        try:
            with Image.open(local_path) as im:
                im = ImageOps.exif_transpose(im)
                im.thumbnail((MAX_SIDE, MAX_SIDE))
                if im.mode not in ("RGB", "RGBA"):
                    im = im.convert("RGBA" if "transparency" in im.info else "RGB")
                im.save(out + ".tmp", "WEBP", quality=QUALITY)
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            log.warning("[export] can't read image %s: %s", local_path, exc)
            return None
        os.replace(out + ".tmp", out)
    return name


def _saint_credit(saint: dict) -> str:
    credit = f"Text (shortened): {saint['bio_attribution']}"
    version = re.fullmatch(r"CC-BY-SA-(\d\.\d)", saint["bio_license"] or "")
    if version:
        credit += f"\nLicense: https://creativecommons.org/licenses/by-sa/{version[1]}/"
    return credit


def _has_page(icon: dict) -> bool:
    """Openverse icons carry their source page where a description would be."""
    return (icon["description"] or "").startswith(("http://", "https://"))


def _icon_credit(icon: dict) -> str:
    credit = f"Image (resized): {icon['attribution']}"
    if icon["license"] == "PD":
        credit += "\nPublic domain."
    return f"{credit}\nSource: {icon['description'] if _has_page(icon) else icon['uri']}"


def build(saints: List[dict], icons: List[dict], decisions: Dict[str, dict],
          images_dir: str) -> Tuple[List[dict], List[Tuple[str, str]]]:
    """Approved entries and their links; writes and removes image files."""
    os.makedirs(images_dir, exist_ok=True)

    def approved(key: str) -> bool:
        return decisions.get(key, {}).get("status") == curation.APPROVED

    entries, links = [], []
    for s in saints:
        key = curation.saint_key(s["qid"]) if s["qid"] else ""
        if not approved(key):
            continue
        if not curation.can_ship(s):
            log.warning("[export] %s is approved but has no credited bio; left out.", key)
            continue
        entries.append({
            "id": key, "category": "saint", "name": decisions[key]["name"],
            "alt_names": "\n".join(s["alt_names"]),
            "body": s["bio_text"], "feast_days": ",".join(s["feast_day"]),
            "image": None, "credit": _saint_credit(s)})
    saint_ids = {e["id"] for e in entries}

    rejected_images = set()
    for i in icons:
        key = curation.icon_key(i["uri"])
        if not approved(key):
            if decisions.get(key, {}).get("status") == curation.REJECTED and i["local_path"]:
                rejected_images.add(image_name(i["local_path"]))
            continue
        image = publish_image(i["local_path"], images_dir) if i["local_path"] else None
        if not (image and i["attribution"]):
            log.warning("[export] %s (%s) has no usable image or credit; left out.",
                        key, i["title"])
            continue
        entries.append({
            "id": key, "category": "icon", "name": decisions[key]["name"], "alt_names": "",
            "body": "" if _has_page(i) else i["description"] or "", "feast_days": "", "image": image,
            "credit": _icon_credit(i)})
        links += [(key, s) for s in dict.fromkeys(decisions[key]["saints"]) if s in saint_ids]

    # Taking an image down means rejecting it. Files that are merely no longer
    # used stay, because app versions already installed still ask for them.
    for name in rejected_images - {e["image"] for e in entries}:
        path = os.path.join(images_dir, name)
        if os.path.exists(path):
            os.remove(path)
            log.info("[export] removed rejected image %s", name)

    missing = [k for k in decisions if approved(k)
               and k not in {e["id"] for e in entries}]
    if missing:
        log.warning("[export] approved but not exported: %s", ", ".join(sorted(missing)))
    return entries, links


def write(entries: List[dict], links: List[Tuple[str, str]], path: str) -> None:
    tmp = path + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    conn = sqlite3.connect(tmp)
    try:
        conn.executescript(_SCHEMA)
        conn.executemany(
            "INSERT INTO entries VALUES (:id, :category, :name, :alt_names, :body, :feast_days, "
            ":image, :credit)", entries)
        conn.executemany("INSERT INTO icon_saints VALUES (?, ?)", links)
        conn.commit()
    finally:
        conn.close()
    os.replace(tmp, path)


def without_refused(saints: List[dict], claims: List[dict], decisions: Dict[str, dict]) -> List[dict]:
    """The saints without the feast days and names that only a source gives which told us no."""
    refused = {s["id"] for s in dataset_sources.records(decisions, ()) if s["may_release"] == "no"}
    given = {False: set(), True: set()}         # refused or not -> (saint, field, value)
    for c in claims:
        # The ledger also lists the name a source gave somebody who was joined to this saint.
        given[dataset_sources.of_claim(c["source"]) in refused] |= {
            (c["saint_id"], c["field"], c["value"]), (c["saint_id"], "alt_names", c["claimed_as"])}
    out = given[True] - given[False]
    return [{**s, **{f: [v for v in s[f] if (s["id"], f, v) not in out] for f in ("feast_day", "alt_names")}}
            for s in saints]


async def run_export(db: Storage, output_path: str, decisions_path: str,
                     images_dir: str) -> None:
    decisions = curation.load(decisions_path)
    saints = without_refused(await db.export_saints(), await db.dataset_claims(), decisions)
    entries, links = await asyncio.to_thread(
        build, saints, await db.export_icons(), decisions, images_dir)
    write(entries, links, output_path)
    log.info("[export] wrote %s: %d saint(s), %d icon(s), %d link(s); images in %s",
             output_path, sum(e["category"] == "saint" for e in entries),
             sum(e["category"] == "icon" for e in entries), len(links), images_dir)
