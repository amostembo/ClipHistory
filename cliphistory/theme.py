"""Light, dark, and Windows appearance for ClipHistory."""

from __future__ import annotations

import sys
import winreg

DEFAULT = "windows"
CHOICES = ("windows", "light", "dark")

DARK = {
    "PANEL": "#2C2C2C",
    "SURFACE": "#1F1F1F",
    "SEARCH": "#1A1A1A",
    "TEXT": "#F3F3F3",
    "MUTED": "#9A9A9A",
    "HOVER": "#383838",
    "SELECTED": "#333333",
    "COPY": "#3A3A3A",
    "COPY_HOVER": "#4A4A4A",
    "DIVIDER": "#5C5C5C",
    "TRACK": "#4E4E4E",
}
LIGHT = {
    "PANEL": "#F3F3F3",
    "SURFACE": "#FFFFFF",
    "SEARCH": "#E6E6E6",
    "TEXT": "#1A1A1A",
    "MUTED": "#616161",
    "HOVER": "#E4E4E4",
    "SELECTED": "#DCDCDC",
    "COPY": "#EFEFEF",
    "COPY_HOVER": "#D4D4D4",
    "DIVIDER": "#D0D0D0",
    "TRACK": "#C8C8C8",
}
FALLBACK_ACCENT = "#60CDFF"


def windows_prefers_light() -> bool:
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            value, _kind = winreg.QueryValueEx(key, "AppsUseLightTheme")
        return bool(int(value))
    except (OSError, TypeError, ValueError):
        return False


def accent_from_dword(value: int) -> str:
    value &= 0xFFFFFFFF
    red = value & 0xFF
    green = (value >> 8) & 0xFF
    blue = (value >> 16) & 0xFF
    return f"#{red:02x}{green:02x}{blue:02x}"


def windows_accent() -> str:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\DWM") as key:
            value, _kind = winreg.QueryValueEx(key, "AccentColor")
        return accent_from_dword(int(value))
    except (OSError, TypeError, ValueError):
        return FALLBACK_ACCENT


def resolved(choice: str) -> str:
    if choice == "light":
        return "light"
    if choice == "dark":
        return "dark"
    return "light" if windows_prefers_light() else "dark"


def system_look() -> tuple[str, str]:
    """Windows app theme and accent color, so the app can follow a live change.
    
    Results are cached for 200 ms so back-to-back calls (e.g. from the
    startup check and from a quick WM_SETTINGCHANGE) don't re-open the
    registry unnecessarily."""
    import time as _time
    now = _time.monotonic()
    cached = _system_look_cache.get("v")
    if cached is not None and now - cached[0] < 0.2:
        return cached[1]
    result = resolved("windows"), windows_accent()
    _system_look_cache["v"] = (now, result)
    return result

_system_look_cache: dict = {}


def windows_theme_changed(choice: str, previous: tuple[str, str], current: tuple[str, str]) -> bool:
    return choice == "windows" and previous != current


def install(choice: str) -> str:
    """Apply a theme choice to the colors the windows are drawn with."""

    from cliphistory import design

    mode = resolved(choice)
    colors = dict(LIGHT if mode == "light" else DARK)
    colors["ACCENT"] = windows_accent()
    colors["NAVY"] = colors["ACCENT"]
    colors["WHITE"] = colors["SURFACE"]
    design.use_palette(colors, mode == "light")
    for module_name in ("cliphistory.ui", "cliphistory.picker"):
        module = sys.modules.get(module_name)
        if module is None:
            continue
        for name, value in colors.items():
            if hasattr(module, name):
                setattr(module, name, value)
        if hasattr(module, "BG"):
            module.BG = colors["PANEL"]
        if hasattr(module, "CARD"):
            module.CARD = colors["PANEL"]
        if hasattr(module, "CARD_HOVER"):
            module.CARD_HOVER = colors["HOVER"]
    return mode
