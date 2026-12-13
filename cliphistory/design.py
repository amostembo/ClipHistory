"""Dark clipboard panel: tight rows, circular copy chips, Lucide icons."""

from __future__ import annotations

import io
import json
import sys
import time
import tkinter as tk
from pathlib import Path
from urllib.parse import urlparse

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageFont

Image.MAX_IMAGE_PIXELS = 20_000_000

from cliphistory.store import read_image

PANEL = "#2C2C2C"
SURFACE = "#1F1F1F"
SEARCH = "#1A1A1A"
TEXT = "#F3F3F3"
MUTED = "#9A9A9A"
HOVER = "#383838"
SELECTED = "#333333"
COPY = "#3A3A3A"
COPY_HOVER = "#4A4A4A"
ACCENT = "#60CDFF"
DIVIDER = "#5C5C5C"
TRACK = "#4E4E4E"
WHITE = SURFACE
NAVY = ACCENT
IS_LIGHT = False


_COLOR_NAMES = (
    "PANEL",
    "SURFACE",
    "SEARCH",
    "TEXT",
    "MUTED",
    "HOVER",
    "SELECTED",
    "COPY",
    "COPY_HOVER",
    "ACCENT",
    "DIVIDER",
    "TRACK",
    "WHITE",
    "NAVY",
)
_PAINT = (
    "fg_color",
    "text_color",
    "hover_color",
    "placeholder_text_color",
    "scrollbar_fg_color",
    "scrollbar_button_color",
    "scrollbar_button_hover_color",
    "button_color",
    "button_hover_color",
    "dropdown_fg_color",
    "dropdown_hover_color",
    "dropdown_text_color",
)


def colors() -> dict:
    return {name: globals()[name] for name in _COLOR_NAMES}


def repaint(widget, previous: dict) -> None:
    """Recolor an existing window. Nothing is destroyed, so the change does not flash.

    Colors are read from the whole tree before any widget is changed. Light panel
    and dark text share a hex, so writing as we walk would paint that text color
    back onto a background that had just been updated.
    """

    mapping = {}
    for name, old in previous.items():
        new = globals().get(name)
        if isinstance(old, str) and isinstance(new, str):
            mapping[old.lower()] = new
    planned: list[tuple] = []
    icons: list[tuple] = []
    _collect(widget, mapping, planned, icons)
    for target, option, value in planned:
        try:
            target.configure(**{option: value})
        except Exception:
            pass
    for label, name, size, color in icons:
        label._clip_icon = (name, size, color)
        try:
            label.configure(image=icon(name, size, color))
        except Exception:
            pass
    _sync_scroll_surfaces(widget)


def _mapped(value, mapping: dict):
    if isinstance(value, str):
        return mapping.get(value.lower())
    if isinstance(value, (tuple, list)):
        for item in value:
            if isinstance(item, str):
                found = mapping.get(item.lower())
                if found is not None:
                    return found
    return None


def _unchanged(current, new: str) -> bool:
    if isinstance(current, str):
        return current.lower() == new.lower()
    if isinstance(current, (tuple, list)) and current:
        return all(isinstance(item, str) and item.lower() == new.lower() for item in current)
    return False


def _collect(widget, mapping: dict, planned: list, icons: list) -> None:
    for option in (*_PAINT, "bg_color", "bg", "background", "fg"):
        try:
            current = widget.cget(option)
        except Exception:
            continue
        new = _mapped(current, mapping)
        if new is None or _unchanged(current, new):
            continue
        planned.append((widget, option, new))
    spec = getattr(widget, "_clip_icon", None)
    if isinstance(spec, tuple) and len(spec) == 3:
        name, size, color = spec
        painted = mapping.get(str(color).lower(), color)
        icons.append((widget, name, size, painted))
    for child in list(widget.winfo_children()):
        _collect(child, mapping, planned, icons)


def _sync_scroll_surfaces(widget) -> None:
    """The settings list draws on an inner canvas that only updates with its own fg."""

    if widget.__class__.__name__ == "CTkScrollableFrame":
        try:
            widget.configure(fg_color=widget.cget("fg_color"))
        except Exception:
            pass
    for child in list(widget.winfo_children()):
        _sync_scroll_surfaces(child)


def use_palette(colors: dict, light: bool) -> None:
    global PANEL, SURFACE, SEARCH, TEXT, MUTED, HOVER, SELECTED, COPY, COPY_HOVER, ACCENT, DIVIDER, TRACK, WHITE, NAVY, IS_LIGHT
    PANEL = colors["PANEL"]
    SURFACE = colors["SURFACE"]
    SEARCH = colors["SEARCH"]
    TEXT = colors["TEXT"]
    MUTED = colors["MUTED"]
    HOVER = colors["HOVER"]
    SELECTED = colors["SELECTED"]
    COPY = colors["COPY"]
    COPY_HOVER = colors["COPY_HOVER"]
    ACCENT = colors["ACCENT"]
    DIVIDER = colors["DIVIDER"]
    TRACK = colors["TRACK"]
    WHITE = colors["WHITE"]
    NAVY = colors["NAVY"]
    IS_LIGHT = light

_icons: dict[tuple[str, int, str], ctk.CTkImage] = {}
_codepoints: dict[str, int] | None = None
_fonts: dict[int, ImageFont.FreeTypeFont] = {}
_ICON_NAMES = {
    "url": "link",
    "text": "file-text",
    "more": "ellipsis",
}


def preview_line(text: str, limit: int = 42) -> str:
    first, _, rest = text.partition("\n")
    collapsed = " ".join(first.split()) or " ".join(text.split())
    truncated = len(collapsed) > limit
    if truncated:
        collapsed = collapsed[: limit - 1].rstrip() + "…"
    if rest.strip() and not collapsed.endswith("…"):
        collapsed += " …"
    return collapsed or "(empty)"


def format_clock(created: float) -> str:
    stamp = time.strftime("%I:%M %p", time.localtime(created or time.time()))
    return stamp.lstrip("0")


def clip_kind(item: dict) -> str:
    if item.get("kind") == "image":
        return "image"
    text = (item.get("text") or "").strip()
    first = text.split()[0] if text else ""
    if first.startswith(("http://", "https://")):
        return "url"
    return "text"


def clip_title(item: dict, limit: int = 64) -> str:
    if item.get("kind") == "image":
        return "Screenshot"
    return preview_line(item.get("text") or "", limit)


def clip_subtitle(item: dict) -> str:
    copied = f"Copied {format_clock(float(item.get('created') or time.time()))}"
    kind = clip_kind(item)
    parts = ["Image" if kind == "image" else "URL" if kind == "url" else "Text"]
    if kind == "url":
        first = (item.get("text") or "").strip().split()[0]
        host = urlparse(first).netloc.removeprefix("www.")
        if host:
            parts.append(host)
    if item.get("pinned"):
        parts.append("Pinned")
    source = item.get("source")
    if isinstance(source, str) and source.strip():
        parts.append(source.strip())
    parts.append(copied)
    return " · ".join(parts)


def _asset(name: str) -> Path:
    frozen = getattr(sys, "_MEIPASS", None)
    if frozen:
        return Path(frozen) / "cliphistory" / "assets" / name
    return Path(__file__).resolve().parent / "assets" / name


def _icon_font(px: int) -> ImageFont.FreeTypeFont:
    cached = _fonts.get(px)
    if cached is None:
        cached = ImageFont.truetype(str(_asset("lucide.ttf")), px)
        _fonts[px] = cached
    return cached


def _icon_code(name: str) -> int:
    global _codepoints
    if _codepoints is None:
        _codepoints = json.loads(_asset("lucide.json").read_text(encoding="utf-8"))
    key = _ICON_NAMES.get(name, name)
    if key not in _codepoints:
        key = "file-text"
    return _codepoints[key]


def glyph_image(name: str, size: int, color: str = TEXT) -> Image.Image:
    px = max(size * 4, 32)
    canvas = Image.new("RGBA", (px * 2, px * 2), (0, 0, 0, 0))
    ImageDraw.Draw(canvas).text(
        (px // 4, px // 4),
        chr(_icon_code(name)),
        font=_icon_font(px),
        fill=color,
    )
    bbox = canvas.getbbox()
    if bbox is None:
        return Image.new("RGBA", (size, size), (0, 0, 0, 0))
    cropped = canvas.crop(bbox)
    inner = max(1, size - 2)
    cropped.thumbnail((inner, inner), Image.Resampling.LANCZOS)
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    image.paste(cropped, ((size - cropped.width) // 2, (size - cropped.height) // 2), cropped)
    return image


def icon(name: str, size: int, color: str | None = None) -> ctk.CTkImage:
    if color is None:
        color = TEXT
    key = (name, size, color)
    cached = _icons.get(key)
    if cached is None:
        image = glyph_image(name, size, color)
        cached = ctk.CTkImage(light_image=image, dark_image=image, size=(size, size))
        _icons[key] = cached
    return cached


def circle_button(parent, icon_name: str, command, size: int = 30, glyph: int = 15, tip: str = "", glyph_color: str | None = None) -> ctk.CTkFrame:
    if glyph_color is None:
        glyph_color = TEXT
    button = ctk.CTkFrame(
        parent,
        width=size,
        height=size,
        corner_radius=size // 2,
        fg_color=COPY,
        cursor="hand2",
    )
    button.pack_propagate(False)
    button.grid_propagate(False)
    label = ctk.CTkLabel(
        button,
        text="",
        image=icon(icon_name, glyph, glyph_color),
        width=glyph,
        height=glyph,
        fg_color="transparent",
        cursor="hand2",
    )
    label._clip_icon = (icon_name, glyph, glyph_color)
    label.place(relx=0.5, rely=0.5, anchor="center")
    button.icon_label = label
    button.icon_name = icon_name
    button.glyph_color = glyph_color

    def paint(color: str) -> None:
        button.configure(fg_color=color)

    def click(_event=None):
        command()
        return "break"

    for widget in (button, label):
        widget.bind("<Enter>", lambda _event: paint(COPY_HOVER))
        widget.bind("<Leave>", lambda _event: paint(COPY))
        widget.bind("<Button-1>", click)
    if tip:
        _attach_tip(button, label, tip)
    return button


def _attach_tip(button, label, text: str) -> None:
    state: dict = {"tip": None, "job": None}

    def hide(_event=None) -> None:
        job = state.get("job")
        if job is not None:
            try:
                button.after_cancel(job)
            except Exception:
                pass
            state["job"] = None
        tip = state.get("tip")
        if tip is not None:
            try:
                tip.destroy()
            except Exception:
                pass
            state["tip"] = None

    def show(_event=None) -> None:
        hide()
        state["job"] = button.after(400, place)

    def place() -> None:
        state["job"] = None
        tip = tk.Toplevel(button)
        tip.overrideredirect(True)
        try:
            tip.attributes("-topmost", True)
        except Exception:
            pass
        tk.Label(
            tip,
            text=text,
            bg="#1A1A1A",
            fg="#F3F3F3",
            font=("Segoe UI", 9),
            padx=8,
            pady=3,
        ).pack()
        tip.update_idletasks()
        x = button.winfo_rootx() + button.winfo_width() // 2 - tip.winfo_width() // 2
        y = button.winfo_rooty() - tip.winfo_height() - 6
        tip.geometry(f"+{max(8, x)}+{max(8, y)}")
        state["tip"] = tip

    for widget in (button, label):
        widget.bind("<Enter>", show, add="+")
        widget.bind("<Leave>", hide, add="+")
        widget.bind("<Button-1>", hide, add="+")


def mount_clip_row(parent, item: dict, photos: list, media_root, on_press, on_copy, on_enter=None, on_leave=None, on_double=None, on_paste=None, on_pin=None, on_menu=None, title_limit: int = 64, copy_tip: str = "Copy") -> ctk.CTkFrame:
    row = ctk.CTkFrame(parent, fg_color=PANEL, corner_radius=6, height=50)
    row.pack(fill="x", padx=4, pady=0)
    row.pack_propagate(False)
    glyph = _row_glyph(item, media_root, photos)
    ctk.CTkLabel(row, image=glyph, text="", fg_color="transparent").pack(side="left", padx=(8, 8))
    pinned = bool(item.get("pinned"))
    button = circle_button(row, "copy", on_copy, size=30, glyph=15, tip=copy_tip)
    button.pack(side="right", padx=(0, 8), pady=10)
    row.copy_button = button
    actions = [button]
    if on_paste is not None:
        paste = circle_button(row, "clipboard-paste", on_paste, size=30, glyph=15, tip="Paste")
        paste.pack(side="right", padx=(0, 4), pady=10)
        row.paste_button = paste
        actions.append(paste)
    if on_pin is not None:
        pin = circle_button(
            row,
            "pin",
            on_pin,
            size=30,
            glyph=15,
            tip="Unpin" if pinned else "Pin",
            glyph_color=ACCENT if pinned else TEXT,
        )
        pin.pack(side="right", padx=(0, 4), pady=10)
        row.pin_button = pin
        actions.append(pin)
    body = ctk.CTkFrame(row, fg_color="transparent")
    body.pack(side="left", fill="both", expand=True)
    ctk.CTkLabel(
        body,
        text=clip_title(item, title_limit),
        anchor="w",
        text_color=TEXT,
        fg_color="transparent",
        font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
    ).pack(fill="x", pady=(6, 0))
    ctk.CTkLabel(
        body,
        text=clip_subtitle(item),
        anchor="w",
        text_color=MUTED,
        fg_color="transparent",
        font=ctk.CTkFont(family="Segoe UI", size=11),
    ).pack(fill="x")

    def bind_tree(target) -> None:
        if on_enter is not None:
            target.bind("<Enter>", on_enter)
        if on_leave is not None:
            target.bind("<Leave>", on_leave)
        if target not in actions:
            target.bind("<Button-1>", on_press)
            if on_double is not None:
                target.bind("<Double-Button-1>", on_double)
            if on_menu is not None:
                target.bind("<Button-3>", lambda _event: on_menu())
            for child in target.winfo_children():
                bind_tree(child)

    bind_tree(row)
    return row


def brand(parent, size: int = 16) -> ctk.CTkFrame:
    row = ctk.CTkFrame(parent, fg_color="transparent")
    mark = ctk.CTkLabel(row, image=icon("clipboard", 18), text="", fg_color="transparent")
    mark._clip_icon = ("clipboard", 18, TEXT)
    mark.pack(side="left")
    rule = ctk.CTkFrame(row, width=2, height=16, fg_color="#8A8A8A")
    rule.pack(side="left", padx=10)
    rule.pack_propagate(False)
    ctk.CTkLabel(
        row,
        text="Clipboard",
        text_color=TEXT,
        fg_color="transparent",
        font=ctk.CTkFont(family="Segoe UI", size=size, weight="bold"),
    ).pack(side="left")
    return row


def _row_glyph(item: dict, media_root, photos: list) -> ctk.CTkImage:
    image = _open_image(item, media_root)
    if image is None:
        return icon(clip_kind(item), 26)
    fitted = _rounded_thumb(image, 26, 6)
    photo = ctk.CTkImage(light_image=fitted, dark_image=fitted, size=(26, 26))
    photos.append(photo)
    return photo


def _open_image(item: dict, media_root) -> Image.Image | None:
    if item.get("kind") != "image" or media_root is None:
        return None
    payload = read_image(Path(media_root), item.get("file"))
    if not payload:
        return None
    try:
        with Image.open(io.BytesIO(payload)) as image:
            if image.width * image.height > Image.MAX_IMAGE_PIXELS:
                return None
            return image.convert("RGBA")
    except (OSError, Image.DecompressionBombError):
        return None


def _rounded_thumb(image: Image.Image, size: int, radius: int) -> Image.Image:
    fitted = image.copy()
    fitted.thumbnail((size, size))
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    left = (size - fitted.width) // 2
    top = (size - fitted.height) // 2
    canvas.paste(fitted, (left, top))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, fill=255)
    canvas.putalpha(mask)
    return canvas


