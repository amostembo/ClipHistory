"""Small preferences stored next to the clipboard history."""

from __future__ import annotations

import json
from pathlib import Path

from cliphistory.store import default_path
from cliphistory.win32 import parse_hotkey

DEFAULT_HOTKEY = "ctrl+shift+v"
DEFAULT_IGNORED = (
    "keepass.exe",
    "keepassxc.exe",
    "1password.exe",
    "bitwarden.exe",
    "lastpass.exe",
    "nordpass.exe",
    "dashlane.exe",
    "protonpass.exe",
)


def settings_path(history_path: Path | None = None) -> Path:
    history = history_path if history_path is not None else default_path()
    return history.parent / "settings.json"


class Settings:
    def __init__(self, path: Path | None = None):
        self.path = path if path is not None else settings_path()
        self.sounds = True
        self.start_with_windows = False
        self.hotkey = DEFAULT_HOTKEY
        self.ignored_apps = list(DEFAULT_IGNORED)
        self.window_x: int | None = None
        self.window_y: int | None = None
        self.window_width: int | None = None
        self.window_height: int | None = None
        self.load()

    def skips(self, exe: str | None) -> bool:
        if not isinstance(exe, str) or not exe.strip():
            return False
        folded = exe.casefold()
        return any(name.casefold() == folded for name in self.ignored_apps)

    def ignore_app(self, exe: str) -> None:
        if not isinstance(exe, str) or not exe.strip() or self.skips(exe):
            return
        self.ignored_apps.append(exe.strip())
        self.save()

    def allow_app(self, exe: str) -> None:
        if not isinstance(exe, str) or not exe.strip():
            return
        folded = exe.strip().casefold()
        kept = [name for name in self.ignored_apps if name.casefold() != folded]
        if len(kept) == len(self.ignored_apps):
            return
        self.ignored_apps = kept
        self.save()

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
        hotkey = data.get("hotkey")
        if isinstance(hotkey, str) and parse_hotkey(hotkey):
            self.hotkey = hotkey.strip().lower()
        ignored = data.get("ignored_apps")
        if isinstance(ignored, list):
            names = []
            for name in ignored:
                if isinstance(name, str) and name.strip():
                    names.append(name.strip())
            self.ignored_apps = names
        self.window_x = _whole(data.get("window_x"))
        self.window_y = _whole(data.get("window_y"))
        self.window_width = _whole(data.get("window_width"))
        self.window_height = _whole(data.get("window_height"))

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "sounds": self.sounds,
            "start_with_windows": self.start_with_windows,
            "hotkey": self.hotkey,
            "ignored_apps": self.ignored_apps,
            "window_x": self.window_x,
            "window_y": self.window_y,
            "window_width": self.window_width,
            "window_height": self.window_height,
        }
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        temporary.replace(self.path)


def _whole(value) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value
