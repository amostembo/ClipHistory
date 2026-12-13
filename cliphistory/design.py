"""Dark clipboard panel: tight rows, circular copy chips, Lucide icons."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageFont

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
TRACK = "#3A3A3A"
WHITE = SURFACE
NAVY = ACCENT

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
    if kind == "image":
        return f"Image · {copied}"
    if kind == "url":
        first = (item.get("text") or "").strip().split()[0]
        host = urlparse(first).netloc.removeprefix("www.")
        if host:
            return f"URL · {host} · {copied}"
        return f"URL · {copied}"
    return f"Text · {copied}"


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


def icon(name: str, size: int, color: str = TEXT) -> ctk.CTkImage:
    key = (name, size, color)
    cached = _icons.get(key)
    if cached is None:
        image = glyph_image(name, size, color)
        cached = ctk.CTkImage(light_image=image, dark_image=image, size=(size, size))
        _icons[key] = cached
    return cached


def circle_button(parent, icon_name: str, command, size: int = 30, glyph: int = 15) -> ctk.CTkFrame:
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
        image=icon(icon_name, glyph),
        width=glyph,
        height=glyph,
        fg_color="transparent",
        cursor="hand2",
    )
    label.place(relx=0.5, rely=0.5, anchor="center")
    button.icon_label = label

    def paint(color: str) -> None:
        button.configure(fg_color=color)

    def click(_event=None):
        command()
        return "break"

    for widget in (button, label):
        widget.bind("<Enter>", lambda _event: paint(COPY_HOVER))
        widget.bind("<Leave>", lambda _event: paint(COPY))
        widget.bind("<Button-1>", click)
    return button


def mount_clip_row(parent, item: dict, photos: list, media_root, on_press, on_copy, on_enter=None, on_leave=None, on_double=None, title_limit: int = 64) -> ctk.CTkFrame:
    row = ctk.CTkFrame(parent, fg_color=PANEL, corner_radius=6, height=50)
    row.pack(fill="x", padx=4, pady=0)
    row.pack_propagate(False)
    glyph = _row_glyph(item, media_root, photos)
    ctk.CTkLabel(row, image=glyph, text="", fg_color="transparent").pack(side="left", padx=(8, 8))
    button = circle_button(row, "copy", on_copy, size=30, glyph=15)
    button.pack(side="right", padx=(0, 8), pady=10)
    row.copy_button = button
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
        if target is not button:
            target.bind("<Button-1>", on_press)
            if on_double is not None:
                target.bind("<Double-Button-1>", on_double)
            for child in target.winfo_children():
                bind_tree(child)

    bind_tree(row)
    return row


def brand(parent, size: int = 16) -> ctk.CTkFrame:
    row = ctk.CTkFrame(parent, fg_color="transparent")
    ctk.CTkLabel(row, image=icon("clipboard", 18), text="", fg_color="transparent").pack(side="left")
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
    if item.get("kind") != "image":
        return None
    relative = item.get("file")
    if not isinstance(relative, str):
        return None
    path = Path(relative)
    if not path.is_absolute() and media_root is not None:
        path = Path(media_root) / relative
    if not path.exists():
        return None
    try:
        with Image.open(path) as image:
            return image.convert("RGBA")
    except OSError:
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


