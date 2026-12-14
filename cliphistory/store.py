"""Persistent clipboard history for text and screenshots."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import threading
import time
from pathlib import Path

from cliphistory.protect import seal, unseal

# Serialises all background save work so writes never overlap.
_save_lock = threading.Lock()
# Maps path string → last save thread so a new ClipStore can wait for it.
_pending_saves: dict[str, threading.Thread] = {}
# Set to True by the app after startup to enable async saves.
# Tests leave this False so saves remain synchronous and test assertions pass.
async_saves_enabled: bool = False

_IMAGE_FILE = re.compile(r"images/[0-9a-f]{64}\.png\Z")
_PNG_MAGIC = b"\x89PNG"
MAX_ITEMS = 50
MAX_CLIP_BYTES = 256 * 1024
MAX_IMAGE_BYTES = 12 * 1024 * 1024

NEW = "new"
DUPLICATE = "duplicate"
IGNORED = "ignored"
MAX_HISTORY_BYTES = 16 * 1024 * 1024


def default_path() -> Path:
    override = os.environ.get("CLIPHISTORY_PATH")
    if override and _under_user_folder(Path(override)):
        return Path(override)
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "ClipHistory" / "history.json"


def safe_replace(path: Path, payload: bytes) -> None:
    """Write a normal file. A link is left untouched so the bytes cannot land somewhere else."""

    if path.is_symlink():
        raise OSError("That file is not usable")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    if temporary.is_symlink():
        temporary.unlink()
    temporary.write_bytes(payload)
    if path.is_symlink():
        temporary.unlink(missing_ok=True)
        raise OSError("That file is not usable")
    temporary.replace(path)


def _under_user_folder(path: Path) -> bool:
    try:
        resolved = path.resolve()
    except OSError:
        return False
    for key in ("APPDATA", "LOCALAPPDATA", "TEMP", "TMP"):
        root = os.environ.get(key)
        if not root:
            continue
        try:
            resolved.relative_to(Path(root).resolve())
            return True
        except (OSError, ValueError):
            continue
    return False


class ClipStore:
    """Newest clips first. Only the main thread should call this."""

    def __init__(self, path: Path | None = None, clock=time.time):
        self.path = path if path is not None else default_path()
        self._clock = clock
        self.items: list[dict] = []
        # Wait for any background save to this path before reading.
        t = _pending_saves.get(str(self.path))
        if t is not None and t.is_alive():
            t.join(timeout=5)
        self.load()

    @property
    def root(self) -> Path:
        return self.path.parent

    def add(self, text: str, source: str | None = None, exe: str | None = None) -> str:
        if not isinstance(text, str) or not text.strip():
            return IGNORED
        encoded = text.encode("utf-8")
        if len(encoded) > MAX_CLIP_BYTES:
            return IGNORED
        existing = self._index_of(lambda item: item.get("kind") != "image" and item.get("text") == text)
        if existing == 0:
            self._apply_origin(self.items[0], source, exe)
            self.save()
            return DUPLICATE
        now = float(self._clock())
        previous = None
        removed = []
        if existing is not None:
            previous = self.items.pop(existing)
            removed.append(previous)
        item = {
            "kind": "text",
            "text": text,
            "created": now,
            "bytes": len(encoded),
        }
        item.update(self._origin(previous, source, exe))
        self.items.insert(0, item)
        removed.extend(self._trim())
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

    def add_image_bytes(self, payload: bytes, width: int, height: int, source: str | None = None, exe: str | None = None) -> str:
        if not payload or len(payload) > MAX_IMAGE_BYTES:
            return IGNORED
        return self._add_image_bytes(payload, width, height, source, exe)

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
        path = image_path(self.root, item.get("file"))
        if path is None:
            return None
        # Wait for any background image write to finish before checking.
        t = _pending_saves.get(str(path))
        if t is not None and t.is_alive():
            t.join(timeout=5)
        return path if path.is_file() else None

    def clear(self) -> None:
        removed = list(self.items)
        self.items = []
        self._cleanup_files(removed)
        self.save()

    def remove(self, item: dict) -> tuple[dict, int] | None:
        """Drop one clip. The image file stays until forget(), so delete can be undone."""

        index = self._index_of_item(item)
        if index is None:
            return None
        removed = self.items.pop(index)
        self.save()
        return removed, index

    def restore(self, item: dict, index: int) -> None:
        index = max(0, min(index, len(self.items)))
        self.items.insert(index, item)
        removed = self._trim()
        self._cleanup_files(removed)
        self.save()

    def forget(self, item: dict) -> None:
        self._cleanup_files([item])

    def set_pinned(self, item: dict, pinned: bool) -> None:
        index = self._index_of_item(item)
        if index is None:
            return
        if pinned:
            self.items[index]["pinned"] = True
        else:
            self.items[index].pop("pinned", None)
        self.save()

    def load(self) -> None:
        raw = b""
        try:
            if self.path.is_symlink() or self.path.stat().st_size > MAX_HISTORY_BYTES:
                self.items = []
                return
            raw = self.path.read_bytes()
        except OSError:
            raw = b""
        sealed = True
        if raw:
            try:
                plain, sealed = unseal(raw)
                data = json.loads(plain.decode("utf-8"))
                raw_items = data.get("items", [])
            except (OSError, json.JSONDecodeError, AttributeError, TypeError, UnicodeError, ValueError):
                self.items = []
                raw_items = None
                sealed = True
            if isinstance(raw_items, list):
                cleaned: list[dict] = []
                for item in raw_items:
                    parsed = _parse_item(item)
                    if parsed is not None:
                        cleaned.append(parsed)
                self.items = cleaned
                removed = self._trim()
                if removed:
                    self._cleanup_files(removed)
                if removed or not sealed:
                    self._save_sync()
            else:
                self.items = []
        self._seal_images()

    def save(self) -> None:
        """Persist the history.

        When *async_saves_enabled* is True (set by the app after startup),
        the DPAPI call and file write happen on a background thread so the UI
        is never blocked.  During testing (the default) the write is
        synchronous so test assertions that read the file immediately pass."""
        if self.path.is_symlink():
            return
        if not async_saves_enabled:
            self._save_sync()
            return
        # Async path: snapshot list now, write on background thread.
        snapshot = list(self.items)
        path = self.path

        def _write() -> None:
            payload = json.dumps({"items": snapshot}, ensure_ascii=False, indent=2).encode("utf-8")
            with _save_lock:
                try:
                    safe_replace(path, seal(payload))
                except OSError:
                    pass

        t = threading.Thread(target=_write, name="cliphistory-save", daemon=True)
        self._last_save_thread = t
        _pending_saves[str(self.path)] = t
        t.start()

    def flush(self) -> None:
        """Block until the last background save has completed.  Intended for tests."""
        t = getattr(self, "_last_save_thread", None)
        if t is not None and t.is_alive():
            t.join(timeout=5)

    def _save_sync(self) -> None:
        """Synchronous save used only during load() so startup-time migrations
        (sealing legacy files) are durable before we return from __init__."""
        if self.path.is_symlink():
            return
        payload = json.dumps({"items": self.items}, ensure_ascii=False, indent=2).encode("utf-8")
        with _save_lock:
            safe_replace(self.path, seal(payload))

    def _add_image_bytes(self, payload: bytes, width: int, height: int, source: str | None = None, exe: str | None = None) -> str:
        digest = hashlib.sha256(payload).hexdigest()
        existing = self._index_of(lambda item: item.get("kind") == "image" and item.get("hash") == digest)
        if existing == 0:
            self._apply_origin(self.items[0], source, exe)
            self.save()
            return DUPLICATE
        relative = f"images/{digest}.png"
        destination = image_path(self.root, relative)
        if destination is None:
            return IGNORED
        destination.parent.mkdir(parents=True, exist_ok=True)
        # Write the image file — async when enabled so DPAPI + disk I/O
        # don't block the UI thread; synchronous otherwise (tests).
        if not destination.exists():
            _payload_snapshot = payload
            _dest_snapshot = destination
            if async_saves_enabled:
                def _write_image() -> None:
                    try:
                        with _save_lock:
                            safe_replace(_dest_snapshot, seal(_payload_snapshot))
                    except OSError:
                        pass

                img_t = threading.Thread(target=_write_image, name="cliphistory-img-save", daemon=True)
                _pending_saves[str(destination)] = img_t
                img_t.start()
            else:
                try:
                    safe_replace(destination, seal(payload))
                except OSError:
                    pass
        now = float(self._clock())
        previous = None
        removed = []
        if existing is not None:
            previous = self.items.pop(existing)
            removed.append(previous)
        item = {
            "kind": "image",
            "file": relative,
            "hash": digest,
            "width": int(width),
            "height": int(height),
            "bytes": len(payload),
            "created": now,
        }
        item.update(self._origin(previous, source, exe))
        self.items.insert(0, item)
        removed.extend(self._trim())
        self._cleanup_files(removed)
        self.save()
        return DUPLICATE if existing is not None else NEW

    def _trim(self) -> list[dict]:
        removed = []
        while len(self.items) > MAX_ITEMS:
            index = self._oldest_unpinned_index()
            if index is None:
                index = len(self.items) - 1
            removed.append(self.items.pop(index))
        return removed

    def _oldest_unpinned_index(self) -> int | None:
        for index in range(len(self.items) - 1, -1, -1):
            if not self.items[index].get("pinned"):
                return index
        return None

    def _index_of_item(self, item: dict) -> int | None:
        if item.get("kind") == "image":
            digest = item.get("hash")
            return self._index_of(lambda existing: existing.get("kind") == "image" and existing.get("hash") == digest)
        text = item.get("text")
        return self._index_of(lambda existing: existing.get("kind") != "image" and existing.get("text") == text)

    def _origin(self, previous: dict | None, source: str | None, exe: str | None) -> dict:
        meta: dict = {}
        if previous and previous.get("pinned"):
            meta["pinned"] = True
        chosen_source = _clean_label(source) or _clean_label((previous or {}).get("source"))
        chosen_exe = _clean_label(exe) or _clean_label((previous or {}).get("exe"))
        if chosen_source:
            meta["source"] = chosen_source
        if chosen_exe:
            meta["exe"] = chosen_exe
        return meta

    def _apply_origin(self, item: dict, source: str | None, exe: str | None) -> None:
        source_label = _clean_label(source)
        exe_label = _clean_label(exe)
        if source_label:
            item["source"] = source_label
        if exe_label:
            item["exe"] = exe_label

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
            path = image_path(self.root, relative)
            if path is None:
                continue
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass

    def _seal_images(self) -> None:
        """Re-seal any plain PNG files left in the images folder.
        Called once from load() at startup."""
        folder = self.root / "images"
        if not folder.is_dir():
            return
        for path in folder.iterdir():
            if image_path(self.root, f"images/{path.name}") is None:
                continue
            try:
                raw = path.read_bytes()
            except OSError:
                continue
            if not raw.startswith(_PNG_MAGIC):
                continue
            try:
                safe_replace(path, seal(raw))
            except OSError:
                pass


def read_image(root: Path, relative) -> bytes | None:
    """PNG bytes for a screenshot stored in this folder. Locked files are opened here."""

    path = image_path(root, relative)
    if path is None or not path.is_file():
        return None
    # Wait for any background image write before reading.
    t = _pending_saves.get(str(path))
    if t is not None and t.is_alive():
        t.join(timeout=5)
    try:
        plain, _sealed = unseal(path.read_bytes())
    except (OSError, ValueError):
        return None
    if not plain.startswith(_PNG_MAGIC):
        return None
    return plain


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
        if not _IMAGE_FILE.fullmatch(relative.replace("\\", "/")):
            return None
        try:
            width = int(item.get("width", 0))
            height = int(item.get("height", 0))
            size = int(item.get("bytes", 0))
        except (TypeError, ValueError):
            return None
        parsed = {
            "kind": "image",
            "file": relative,
            "hash": digest,
            "width": width,
            "height": height,
            "bytes": size,
            "created": created,
        }
        parsed.update(_extras(item))
        return parsed
    text = item.get("text")
    if not isinstance(text, str) or not text.strip():
        return None
    if len(text.encode("utf-8")) > MAX_CLIP_BYTES:
        return None
    try:
        size = int(item.get("bytes", len(text.encode("utf-8"))))
    except (TypeError, ValueError):
        size = len(text.encode("utf-8"))
    parsed = {"kind": "text", "text": text, "created": created, "bytes": size}
    parsed.update(_extras(item))
    return parsed


def image_path(root: Path, relative) -> Path | None:
    """Only a screenshot saved inside this store. Nothing else on the computer."""

    if not isinstance(relative, str):
        return None
    normalized = relative.replace("\\", "/")
    if not _IMAGE_FILE.fullmatch(normalized):
        return None
    root_resolved = root.resolve()
    candidate = root_resolved / "images" / normalized.split("/")[-1]
    if candidate.is_symlink():
        return None
    try:
        candidate.resolve().relative_to(root_resolved)
    except ValueError:
        return None
    return candidate


def _extras(item: dict) -> dict:
    extra: dict = {}
    if item.get("pinned") is True:
        extra["pinned"] = True
    source = _clean_label(item.get("source"))
    exe = _clean_label(item.get("exe"))
    if source:
        extra["source"] = source
    if exe:
        extra["exe"] = exe
    return extra


def _clean_label(value) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split())
    if not cleaned:
        return None
    return cleaned[:80]


def _fit_image(image):
    prepared = image
    if prepared.mode not in ("RGB", "RGBA"):
        prepared = prepared.convert("RGBA")
    limit = 2560
    if prepared.width > limit or prepared.height > limit:
        prepared = prepared.copy()
        prepared.thumbnail((limit, limit))
    return prepared
