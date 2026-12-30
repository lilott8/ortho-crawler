"""Downloaded files on disk, named by the hash of their bytes.

Files live at ``<root>/<sha1[:2]>/<sha1><ext>``, each with a ``.json`` sidecar
holding its credit and license. Identical bytes are one file, whatever they were
called; a file that is there is complete.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import uuid
from dataclasses import dataclass
from typing import Optional


class TooLarge(Exception):
    """The bytes exceed the store's size limit; nothing was written."""


@dataclass
class Stored:
    path: str
    sha1: str
    new: bool                   # False: these bytes were already here


class ContentStore:
    def __init__(self, root: str, max_size: int = 0):
        self._root = root
        self._max_size = max_size                # 0 = no limit

    async def find(self, sha1: str) -> Optional[str]:
        """Path of the file with this hash, if we have it."""
        return await asyncio.to_thread(self._find, sha1)

    async def put(self, data: bytes, ext: str, sidecar: dict) -> Stored:
        """Store the bytes (once) and their sidecar (always the latest)."""
        return await asyncio.to_thread(self._put, data, ext, sidecar)

    async def describe(self, path: str, sidecar: dict) -> None:
        """Replace the sidecar of a stored file."""
        await asyncio.to_thread(_write_sidecar, path, sidecar)

    def _find(self, sha1: str) -> Optional[str]:
        shard = os.path.join(self._root, sha1[:2])
        if not os.path.isdir(shard):
            return None
        names = sorted(n for n in os.listdir(shard)
                       if n.startswith(sha1) and not n.endswith((".json", ".tmp")))
        return os.path.join(shard, names[0]) if names else None

    def _put(self, data: bytes, ext: str, sidecar: dict) -> Stored:
        if self._max_size and len(data) > self._max_size:
            raise TooLarge(f"{len(data)} bytes")
        sha1 = hashlib.sha1(data).hexdigest()
        path = self._find(sha1)
        new = path is None
        if new:
            path = os.path.join(self._root, sha1[:2], sha1 + ext)
            _write(path, data)
        _write_sidecar(path, sidecar)
        return Stored(path, sha1, new)


def _write_sidecar(path: str, sidecar: dict) -> None:
    _write(path + ".json", json.dumps(sidecar, indent=2, ensure_ascii=False).encode("utf-8"))


def _write(path: str, data: bytes) -> None:
    """All or nothing: an interrupted write leaves only a ``.tmp`` file."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{uuid.uuid4().hex}.tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)
