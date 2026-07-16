"""Two-pass Android export of the Icon & Saints data layer (docs/cli-export-prd.md).

Pass 1 (:func:`consolidate`) queries the source DB's licensing-filtered subset
and inlines each exported icon's image bytes. Pass 2 (:func:`_flatten`) writes
a fresh, self-contained SQLite file for the app to bundle/download. No schema
change to the source DB — this is a read-only export.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
from dataclasses import dataclass, field
from typing import List

from content_store import read_bytes
from storage import Storage

log = logging.getLogger("ortho_scraper.export")


@dataclass
class ExportData:
    saints: List[dict] = field(default_factory=list)
    icons: List[dict] = field(default_factory=list)          # gains an "image_data" key
    tags: List[dict] = field(default_factory=list)
    icon_saints: List[dict] = field(default_factory=list)
    icon_tags: List[dict] = field(default_factory=list)
    saint_tags: List[dict] = field(default_factory=list)


async def consolidate(db: Storage) -> ExportData:
    """Pass 1: the export-eligible subset, with image bytes read off disk.

    An icon that passed the license gate but whose file is missing from disk
    (never happens in normal operation, but disk state can drift) is dropped
    here rather than failing the whole export; its m2m links are dropped too
    so the flattened DB has no dangling references.
    """
    saints = await db.export_saints()
    icons = await db.export_icons()
    tags = await db.export_tags()
    icon_saints = await db.export_icon_saints()
    icon_tags = await db.export_icon_tags()
    saint_tags = await db.export_saint_tags()

    kept_icons = []
    for icon in icons:
        path = icon.get("local_path")
        if not path or not os.path.exists(path):
            log.warning("[export] icon %d (%r) has no image on disk at %r; skipping.",
                        icon["id"], icon["title"], path)
            continue
        icon["image_data"] = await asyncio.to_thread(read_bytes, path)
        kept_icons.append(icon)
    kept_ids = {i["id"] for i in kept_icons}
    icon_saints = [r for r in icon_saints if r["icon_id"] in kept_ids]
    icon_tags = [r for r in icon_tags if r["icon_id"] in kept_ids]

    log.info("[export] consolidated %d saint(s), %d icon(s) (%d skipped: no image on "
             "disk), %d tag(s).", len(saints), len(kept_icons),
             len(icons) - len(kept_icons), len(tags))
    return ExportData(saints=saints, icons=kept_icons, tags=tags,
                      icon_saints=icon_saints, icon_tags=icon_tags,
                      saint_tags=saint_tags)


_SCHEMA = """
CREATE TABLE saints (
    id             INTEGER PRIMARY KEY,
    canonical_name TEXT NOT NULL,
    qid            TEXT,
    description    TEXT,
    alt_names      TEXT,
    feast_day      TEXT,
    bio_text       TEXT,
    bio_license    TEXT
);

CREATE TABLE icons (
    id          INTEGER PRIMARY KEY,
    title       TEXT NOT NULL,
    description TEXT,
    license     TEXT NOT NULL,
    attribution TEXT NOT NULL,
    image_data  BLOB NOT NULL
);

CREATE TABLE tags (
    id   INTEGER PRIMARY KEY,
    name TEXT NOT NULL
);

CREATE TABLE icon_saints (
    icon_id  INTEGER NOT NULL REFERENCES icons(id),
    saint_id INTEGER NOT NULL REFERENCES saints(id),
    PRIMARY KEY (icon_id, saint_id)
);

CREATE TABLE icon_tags (
    icon_id INTEGER NOT NULL REFERENCES icons(id),
    tag_id  INTEGER NOT NULL REFERENCES tags(id),
    PRIMARY KEY (icon_id, tag_id)
);

CREATE TABLE saint_tags (
    saint_id INTEGER NOT NULL REFERENCES saints(id),
    tag_id   INTEGER NOT NULL REFERENCES tags(id),
    PRIMARY KEY (saint_id, tag_id)
);
"""


def _flatten(data: ExportData, output_path: str) -> None:
    """Pass 2 (blocking; run via ``asyncio.to_thread``): full rebuild of
    ``output_path`` as a fresh, self-contained SQLite file."""
    if os.path.exists(output_path):
        os.remove(output_path)
    parent = os.path.dirname(output_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(output_path)
    try:
        conn.executescript(_SCHEMA)
        conn.executemany(
            "INSERT INTO saints VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [(s["id"], s["canonical_name"], s["qid"], s["description"],
              s["alt_names"], s["feast_day"], s["bio_text"], s["bio_license"])
             for s in data.saints])
        conn.executemany(
            "INSERT INTO icons VALUES (?, ?, ?, ?, ?, ?)",
            [(i["id"], i["title"], i["description"], i["license"], i["attribution"],
              i["image_data"]) for i in data.icons])
        conn.executemany("INSERT INTO tags VALUES (?, ?)",
                         [(t["id"], t["name"]) for t in data.tags])
        conn.executemany("INSERT INTO icon_saints VALUES (?, ?)",
                         [(r["icon_id"], r["saint_id"]) for r in data.icon_saints])
        conn.executemany("INSERT INTO icon_tags VALUES (?, ?)",
                         [(r["icon_id"], r["tag_id"]) for r in data.icon_tags])
        conn.executemany("INSERT INTO saint_tags VALUES (?, ?)",
                         [(r["saint_id"], r["tag_id"]) for r in data.saint_tags])
        conn.commit()
    finally:
        conn.close()


async def run_export(db: Storage, output_path: str) -> None:
    """Consolidate (Pass 1) then flatten (Pass 2) into ``output_path``."""
    data = await consolidate(db)
    await asyncio.to_thread(_flatten, data, output_path)
    log.info("[export] wrote %s: %d saint(s), %d icon(s), %d tag(s), "
             "%d icon-saint link(s), %d icon-tag link(s), %d saint-tag link(s).",
             output_path, len(data.saints), len(data.icons), len(data.tags),
             len(data.icon_saints), len(data.icon_tags), len(data.saint_tags))
