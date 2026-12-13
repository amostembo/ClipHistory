"""Capture clicks from the bundled wav files.

A new small clip plays soft-copy. A new large clip plays hard-copy.
A clip that is already in history plays existing-copy.
"""

from __future__ import annotations

import sys
import winsound
from pathlib import Path

HEAVY_TEXT_CHARS = 500
HEAVY_IMAGE_BYTES = 100_000

LIGHT = "soft"
HEAVY = "hard"
DUPLICATE = "existing"

_FILES = {
    LIGHT: "soft-copy.wav",
    HEAVY: "hard-copy.wav",
    DUPLICATE: "existing-copy.wav",
}


def clip_sound(status: str, *, heavy: bool) -> str | None:
    if status == "duplicate":
        return DUPLICATE
    if status == "new":
        return HEAVY if heavy else LIGHT
    return None


def is_heavy_text(text: str) -> bool:
    return len(text) >= HEAVY_TEXT_CHARS


def is_heavy_image(png: bytes) -> bool:
    return len(png) >= HEAVY_IMAGE_BYTES


def play(name: str) -> None:
    payload = SOUNDS.get(name)
    if not payload:
        return
    try:
        winsound.PlaySound(payload, winsound.SND_ASYNC | winsound.SND_MEMORY | winsound.SND_NODEFAULT)
    except RuntimeError:
        return


def _sound_path(filename: str) -> Path:
    frozen = getattr(sys, "_MEIPASS", None)
    if frozen:
        return Path(frozen) / "cliphistory" / "assets" / "sounds" / filename
    return Path(__file__).resolve().parent / "assets" / "sounds" / filename


def _load() -> dict[str, bytes]:
    sounds: dict[str, bytes] = {}
    for key, filename in _FILES.items():
        payload = _sound_path(filename).read_bytes()
        if not payload.startswith(b"RIFF"):
            raise ValueError(f"{filename} is not a wav file")
        sounds[key] = payload
    return sounds


SOUNDS = _load()
