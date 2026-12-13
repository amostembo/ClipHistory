"""Persistent clipboard history for text and screenshots."""

from __future__ import annotations

import hashlib
import io
import json
import os
import time
from pathlib import Path

MAX_ITEMS = 50
MAX_CLIP_BYTES = 256 * 1024
MAX_IMAGE_BYTES = 12 * 1024 * 1024

NEW = "new"
DUPLICATE = "duplicate"
IGNORED = "ignored"


def default_path() -> Path:
    override = os.environ.get("CLIPHISTORY_PATH")
    if override:
        return Path(override)
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "ClipHistory" / "history.json"


class ClipStore:
    """Newest clips first. Only the main thread should call this."""

    def __init__(self, path: Path | None = None, clock=time.time):
        self.path = path if path is not None else default_path()
        self._clock = clock
        self.items: list[dict] = []
        self.load()

    @property
    def root(self) -> Path:
        return self.path.parent

    def add(self, text: str) -> str:
        if not isinstance(text, str) or not text.strip():
            return IGNORED
        encoded = text.encode("utf-8")
        if len(encoded) > MAX_CLIP_BYTES:
            return IGNORED
        existing = self._index_of(lambda item: item.get("kind") != "image" and item.get("text") == text)
        if existing == 0:
            return DUPLICATE
        now = float(self._clock())
        removed = []
        if existing is not None:
            removed.append(self.items.pop(existing))
        self.items.insert(
            0,
            {
                "kind": "text",
                "text": text,
                "created": now,
                "bytes": len(encoded),
            },
        )
        removed.extend(self.items[MAX_ITEMS:])
        del self.items[MAX_ITEMS:]
        self._cleanup_files(removed)
        self.save()
        return DUPLICATE if existing is not None else NEW

    def add_image(self, image) -> str:
        buffer = io.BytesIO()
        prepared = _fit_image(image)
        prepared.save(buffer, "PNG")
        payload = buffer.getvalue()
        if len(payload) > MAX_IMAGE_BYTES:
            return IGNORED
        return self._add_image_bytes(payload, prepared.width, prepared.height)

    def add_image_bytes(self, payload: bytes, width: int, height: int) -> str:
        if not payload or len(payload) > MAX_IMAGE_BYTES:
            return IGNORED
        return self._add_image_bytes(payload, width, height)

    def promote(self, item: dict) -> None:
        """Move a chosen clip to the front and mark it as the most recent."""

        if item.get("kind") == "image":
            digest = item.get("hash")
            index = self._index_of(
                lambda existing: existing.get("kind") == "image" and existing.get("hash") == digest
            )
        else:
            text = item.get("text")
            index = self._index_of(
                lambda existing: existing.get("kind") != "image" and existing.get("text") == text
            )
        if index is None:
            return
        chosen = self.items.pop(index)
        chosen["created"] = float(self._clock())
        self.items.insert(0, chosen)
        self.save()

    def resolve(self, item: dict) -> Path | None:
        relative = item.get("file")
        if not isinstance(relative, str) or not relative:
            return None
        path = self.root / relative
        return path if path.exists() else None

    def clear(self) -> None:
        removed = list(self.items)
        self.items = []
        self._cleanup_files(removed)
        self.save()

    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            raw_items = data.get("items", [])
        except (OSError, json.JSONDecodeError, AttributeError, TypeError):
            self.items = []
            return
        if not isinstance(raw_items, list):
            self.items = []
            return
        cleaned: list[dict] = []
        for item in raw_items:
            parsed = _parse_item(item)
            if parsed is not None:
                cleaned.append(parsed)
        self.items = cleaned[:MAX_ITEMS]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"items": self.items}
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temporary.replace(self.path)

    def _add_image_bytes(self, payload: bytes, width: int, height: int) -> str:
        digest = hashlib.sha256(payload).hexdigest()
        existing = self._index_of(lambda item: item.get("kind") == "image" and item.get("hash") == digest)
        if existing == 0:
            return DUPLICATE
        relative = f"images/{digest}.png"
        folder = self.root / "images"
        folder.mkdir(parents=True, exist_ok=True)
        destination = self.root / relative
        if not destination.exists():
            destination.write_bytes(payload)
        now = float(self._clock())
        removed = []
        if existing is not None:
            removed.append(self.items.pop(existing))
        self.items.insert(
            0,
            {
                "kind": "image",
                "file": relative,
                "hash": digest,
                "width": int(width),
                "height": int(height),
                "bytes": len(payload),
                "created": now,
            },
        )
        removed.extend(self.items[MAX_ITEMS:])
        del self.items[MAX_ITEMS:]
        self._cleanup_files(removed)
        self.save()
        return DUPLICATE if existing is not None else NEW

    def _index_of(self, predicate) -> int | None:
        for index, item in enumerate(self.items):
            if predicate(item):
                return index
        return None

    def _cleanup_files(self, removed: list[dict]) -> None:
        kept = {item.get("file") for item in self.items}
        for item in removed:
            relative = item.get("file")
            if not relative or relative in kept:
                continue
            try:
                (self.root / relative).unlink(missing_ok=True)
            except OSError:
                pass


def _parse_item(item) -> dict | None:
    if not isinstance(item, dict):
        return None
    try:
        created = float(item.get("created", 0))
    except (TypeError, ValueError):
        created = 0.0
    kind = item.get("kind")
    if kind == "image" or (kind is None and item.get("file")):
        relative = item.get("file")
        digest = item.get("hash")
        if not isinstance(relative, str) or not isinstance(digest, str):
            return None
        try:
            width = int(item.get("width", 0))
            height = int(item.get("height", 0))
            size = int(item.get("bytes", 0))
        except (TypeError, ValueError):
            return None
        return {
            "kind": "image",
            "file": relative,
            "hash": digest,
            "width": width,
            "height": height,
            "bytes": size,
            "created": created,
        }
    text = item.get("text")
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        size = int(item.get("bytes", len(text.encode("utf-8"))))
    except (TypeError, ValueError):
        size = len(text.encode("utf-8"))
    return {"kind": "text", "text": text, "created": created, "bytes": size}


def _fit_image(image):
    prepared = image
    if prepared.mode not in ("RGB", "RGBA"):
        prepared = prepared.convert("RGBA")
    limit = 2560
    if prepared.width > limit or prepared.height > limit:
        prepared = prepared.copy()
        prepared.thumbnail((limit, limit))
    return prepared
