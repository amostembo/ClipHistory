"""Small preferences stored next to the clipboard history."""

from __future__ import annotations

import json
from pathlib import Path

from cliphistory.store import default_path


def settings_path(history_path: Path | None = None) -> Path:
    history = history_path if history_path is not None else default_path()
    return history.parent / "settings.json"


class Settings:
    def __init__(self, path: Path | None = None):
        self.path = path if path is not None else settings_path()
        self.sounds = True
        self.start_with_windows = False
        self.load()

    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, AttributeError, TypeError):
            return
        if not isinstance(data, dict):
            return
        if "sounds" in data:
            self.sounds = bool(data["sounds"])
        if "start_with_windows" in data:
            self.start_with_windows = bool(data["start_with_windows"])

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "sounds": self.sounds,
            "start_with_windows": self.start_with_windows,
        }
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        temporary.replace(self.path)
