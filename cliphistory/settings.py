"""Small preferences stored next to the clipboard history."""

from __future__ import annotations

import json
from pathlib import Path

from cliphistory.store import default_path, safe_replace
from cliphistory.win32 import parse_hotkey

DEFAULT_HOTKEY = "ctrl+shift+v"
THEMES = ("windows", "light", "dark")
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
        self.theme = "windows"
        self.ignored_apps = list(DEFAULT_IGNORED)
        self.listed_apps = list(DEFAULT_IGNORED)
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
        name = _exe_name(exe)
        if name is None:
            return
        changed = self._remember(name)
        if not self.skips(name):
            self.ignored_apps.append(name)
            changed = True
        if changed:
            self.save()

    def allow_app(self, exe: str) -> None:
        name = _exe_name(exe)
        if name is None:
            return
        changed = self._remember(name)
        folded = name.casefold()
        kept = [item for item in self.ignored_apps if item.casefold() != folded]
        if len(kept) != len(self.ignored_apps):
            self.ignored_apps = kept
            changed = True
        if changed:
            self.save()

    def _remember(self, exe: str) -> bool:
        folded = exe.casefold()
        if any(name.casefold() == folded for name in self.listed_apps):
            return False
        self.listed_apps.append(exe)
        return True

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
        theme = data.get("theme")
        if isinstance(theme, str) and theme in THEMES:
            self.theme = theme
        ignored = data.get("ignored_apps")
        if isinstance(ignored, list):
            self.ignored_apps = _exe_names(ignored)
        listed = data.get("listed_apps")
        if isinstance(listed, list):
            self.listed_apps = _exe_names(listed)
        self.listed_apps = _exe_names([*DEFAULT_IGNORED, *self.listed_apps, *self.ignored_apps])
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
            "theme": self.theme,
            "ignored_apps": self.ignored_apps,
            "listed_apps": self.listed_apps,
            "window_x": self.window_x,
            "window_y": self.window_y,
            "window_width": self.window_width,
            "window_height": self.window_height,
        }
        if self.path.is_symlink():
            raise OSError("That file is not usable")
        safe_replace(self.path, json.dumps(payload, indent=2).encode("utf-8"))


def _exe_name(value) -> str | None:
    if not isinstance(value, str):
        return None
    name = Path(value.replace("\\", "/")).name.strip()
    if not name or name in {".", ".."} or any(character in name for character in "\r\n\x00"):
        return None
    if len(name) > 120:
        return None
    return name


def _exe_names(values) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()
    for value in values:
        name = _exe_name(value)
        if name is None:
            continue
        folded = name.casefold()
        if folded in seen:
            continue
        seen.add(folded)
        names.append(name)
    return names


def _whole(value) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value
