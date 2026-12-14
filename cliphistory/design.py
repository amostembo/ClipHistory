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
from PIL import Image, ImageDraw, ImageFont, ImageTk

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
    if isinstance(widget, ClipRow):
        return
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
_thumb_pil_cache: dict[tuple[str, str, int], Image.Image] = {}
_chip_pil_cache: dict[tuple[str, int, int, str, str, str], Image.Image] = {}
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


def _window_photo(widget, key, builder) -> ImageTk.PhotoImage:
    top = widget.winfo_toplevel()
    cache = getattr(top, "_clip_photo_cache", None)
    if cache is None:
        cache = {}
        top._clip_photo_cache = cache
    photo = cache.get(key)
    if photo is None:
        photo = ImageTk.PhotoImage(builder())
        cache[key] = photo
    return photo


def _tk_icon(widget, name: str, size: int, color: str | None = None) -> ImageTk.PhotoImage:
    if color is None:
        color = TEXT
    return _window_photo(widget, ("icon", name, size, color), lambda: glyph_image(name, size, color))


def _chip_image(icon_name: str, size: int, glyph: int, bg_color: str, circle_color: str, glyph_color: str) -> Image.Image:
    key = (icon_name, size, glyph, bg_color, circle_color, glyph_color)
    cached = _chip_pil_cache.get(key)
    if cached is not None:
        return cached
    scale = 4
    big = size * scale
    canvas = Image.new("RGB", (big, big), bg_color)
    ImageDraw.Draw(canvas).ellipse((0, 0, big - 1, big - 1), fill=circle_color)
    rendered = canvas.resize((size, size), Image.Resampling.LANCZOS)
    fg = glyph_image(icon_name, glyph, glyph_color)
    offset = (size - glyph) // 2
    rendered.paste(fg, (offset, offset), fg)
    if len(_chip_pil_cache) > 200:
        _chip_pil_cache.clear()
    _chip_pil_cache[key] = rendered
    return rendered


class _ChipIconProxy:
    def __init__(self, chip: _ChipButton):
        self._chip = chip

    def configure(self, **kwargs) -> None:
        if "image" in kwargs:
            self._chip.set_custom_image(kwargs["image"])


class _ChipButton(tk.Label):
    def __init__(
        self,
        parent,
        icon_name: str,
        command,
        size: int = 30,
        glyph: int = 15,
        tip: str = "",
        glyph_color: str | None = None,
        bg_color: str | None = None,
    ):
        self._size = size
        self._glyph = glyph
        self.icon_name = icon_name
        self.glyph_color = glyph_color or TEXT
        self._bg_color = bg_color or PANEL
        self._hovered = False
        self._custom_image = None
        super().__init__(parent, bg=self._bg_color, bd=0, highlightthickness=0, cursor="hand2")
        self.icon_label = _ChipIconProxy(self)
        self._command = command
        self._tip_text = tip
        self._render()

        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)
        self._tip_state: dict = {"tip": None, "job": None}

    def _on_enter(self, _event=None) -> None:
        self._hovered = True
        self._render()
        if self._tip_text:
            self._cancel_tip()
            self._tip_state["job"] = self.after(400, self._place_tip)

    def _on_leave(self, _event=None) -> None:
        self._hovered = False
        self._render()
        self._cancel_tip()

    def _on_click(self, _event=None):
        self._cancel_tip()
        self._command()
        return "break"

    def _cancel_tip(self) -> None:
        job = self._tip_state.get("job")
        if job is not None:
            try:
                self.after_cancel(job)
            except Exception:
                pass
            self._tip_state["job"] = None
        tip = self._tip_state.get("tip")
        if tip is not None:
            try:
                tip.destroy()
            except Exception:
                pass
            self._tip_state["tip"] = None

    def _place_tip(self) -> None:
        self._tip_state["job"] = None
        if not self._tip_text:
            return
        tip = tk.Toplevel(self)
        tip.overrideredirect(True)
        try:
            tip.attributes("-topmost", True)
        except Exception:
            pass
        tk.Label(
            tip,
            text=self._tip_text,
            bg="#1A1A1A",
            fg="#F3F3F3",
            font=("Segoe UI", 9),
            padx=8,
            pady=3,
        ).pack()
        tip.update_idletasks()
        x = self.winfo_rootx() + self.winfo_width() // 2 - tip.winfo_width() // 2
        y = self.winfo_rooty() - tip.winfo_height() - 6
        tip.geometry(f"+{max(8, x)}+{max(8, y)}")
        self._tip_state["tip"] = tip

    def set_row_bg(self, bg_color: str) -> None:
        if self._bg_color == bg_color:
            return
        self._bg_color = bg_color
        super().configure(bg=bg_color)
        if self._custom_image is None:
            self._render()

    def set_state(self, icon_name: str | None = None, glyph_color: str | None = None, tip: str | None = None) -> None:
        changed = False
        if icon_name is not None and icon_name != self.icon_name:
            self.icon_name = icon_name
            changed = True
        if glyph_color is not None and glyph_color != self.glyph_color:
            self.glyph_color = glyph_color
            changed = True
        if tip is not None:
            self._tip_text = tip
        if self._custom_image is not None:
            self._custom_image = None
            changed = True
        if changed:
            self._render()

    def set_custom_image(self, image) -> None:
        self._custom_image = image
        super().configure(image=image)

    def _render(self) -> None:
        if self._custom_image is not None:
            return
        circle = COPY_HOVER if self._hovered else COPY
        photo = _window_photo(
            self,
            ("chip", self.icon_name, self._size, self._glyph, self._bg_color, circle, self.glyph_color),
            lambda: _chip_image(self.icon_name, self._size, self._glyph, self._bg_color, circle, self.glyph_color),
        )
        super().configure(image=photo)


class ClipRow(tk.Frame):
    """Lightweight pooled clip row rendered with native Tk widgets."""

    def __init__(
        self,
        parent,
        on_press,
        on_copy,
        on_enter=None,
        on_leave=None,
        on_double=None,
        on_paste=None,
        on_pin=None,
        on_menu=None,
        copy_tip: str = "Copy",
    ):
        scale = ctk.ScalingTracker.get_widget_scaling(parent)
        row_h = max(44, round(50 * scale))
        btn_size = max(24, round(30 * scale))
        glyph_px = max(12, round(15 * scale))
        self._thumb_px = max(20, round(26 * scale))
        self._fg_color = PANEL
        self._signature = None

        super().__init__(parent, bg=PANEL, height=row_h, bd=0, highlightthickness=0)
        self.pack_propagate(False)

        self._glyph_label = tk.Label(self, bg=PANEL, bd=0, highlightthickness=0)
        self._glyph_label.pack(side="left", padx=(8, 8))

        self.copy_button = _ChipButton(
            self,
            "copy",
            on_copy,
            size=btn_size,
            glyph=glyph_px,
            tip=copy_tip,
            glyph_color=TEXT,
            bg_color=PANEL,
        )
        pad_y = max(4, (row_h - btn_size) // 2)
        self.copy_button.pack(side="right", padx=(0, 8), pady=pad_y)
        self._buttons: list[_ChipButton] = [self.copy_button]

        self.paste_button: _ChipButton | None = None
        if on_paste is not None:
            self.paste_button = _ChipButton(
                self,
                "clipboard-paste",
                on_paste,
                size=btn_size,
                glyph=glyph_px,
                tip="Paste",
                glyph_color=TEXT,
                bg_color=PANEL,
            )
            self.paste_button.pack(side="right", padx=(0, 4), pady=pad_y)
            self._buttons.append(self.paste_button)

        self.pin_button: _ChipButton | None = None
        if on_pin is not None:
            self.pin_button = _ChipButton(
                self,
                "pin",
                on_pin,
                size=btn_size,
                glyph=glyph_px,
                tip="Pin",
                glyph_color=TEXT,
                bg_color=PANEL,
            )
            self.pin_button.pack(side="right", padx=(0, 4), pady=pad_y)
            self._buttons.append(self.pin_button)

        self._body = tk.Frame(self, bg=PANEL, bd=0, highlightthickness=0)
        self._body.pack(side="left", fill="both", expand=True)

        title_font = ("Segoe UI", -max(11, round(13 * scale)), "bold")
        sub_font = ("Segoe UI", -max(9, round(11 * scale)))
        self._title_label = tk.Label(
            self._body,
            text="",
            anchor="w",
            fg=TEXT,
            bg=PANEL,
            font=title_font,
            bd=0,
            highlightthickness=0,
        )
        self._title_label.pack(fill="x", pady=(max(4, round(6 * scale)), 0))
        self._subtitle_label = tk.Label(
            self._body,
            text="",
            anchor="w",
            fg=MUTED,
            bg=PANEL,
            font=sub_font,
            bd=0,
            highlightthickness=0,
        )
        self._subtitle_label.pack(fill="x")

        self._surfaces = (self, self._glyph_label, self._body, self._title_label, self._subtitle_label)

        def bind_tree(target) -> None:
            if on_enter is not None:
                target.bind("<Enter>", on_enter)
            if on_leave is not None:
                target.bind("<Leave>", on_leave)
            if target not in self._buttons:
                target.bind("<Button-1>", on_press)
                if on_double is not None:
                    target.bind("<Double-Button-1>", on_double)
                if on_menu is not None:
                    target.bind("<Button-3>", lambda _event: on_menu())
                for child in target.winfo_children():
                    bind_tree(child)

        bind_tree(self)

    def configure(self, cnf=None, **kwargs):
        if "fg_color" in kwargs:
            self.set_bg(kwargs.pop("fg_color"))
        if kwargs or cnf is not None:
            return super().configure(cnf, **kwargs)
        return None

    config = configure

    def cget(self, key: str):
        if key == "fg_color":
            return self._fg_color
        return super().cget(key)

    def set_bg(self, color: str) -> None:
        if color == self._fg_color:
            return
        self._fg_color = color
        tk.Frame.configure(self, bg=color)
        for widget in self._surfaces[1:]:
            widget.configure(bg=color)
        for button in self._buttons:
            button.set_row_bg(color)

    def update_item(self, item: dict, media_root, title_limit: int = 64, force: bool = False) -> None:
        title = clip_title(item, title_limit)
        subtitle = clip_subtitle(item)
        pinned = bool(item.get("pinned"))
        kind = clip_kind(item)
        file_key = item.get("file") if kind == "image" else None
        sig = (title, subtitle, kind, file_key, pinned, PANEL, TEXT, MUTED, COPY, COPY_HOVER, ACCENT)
        if not force and sig == self._signature:
            return
        self._signature = sig
        self._title_label.configure(text=title, fg=TEXT)
        self._subtitle_label.configure(text=subtitle, fg=MUTED)
        self._glyph_label.configure(image=_row_tk_glyph(self, item, media_root, self._thumb_px))
        if self.copy_button.icon_name != "copy" or force:
            self.copy_button.set_state(icon_name="copy", glyph_color=TEXT)
        if self.paste_button is not None and force:
            self.paste_button.set_state(icon_name="clipboard-paste", glyph_color=TEXT)
        if self.pin_button is not None:
            self.pin_button.set_state(
                icon_name="pin",
                glyph_color=ACCENT if pinned else TEXT,
                tip="Unpin" if pinned else "Pin",
            )
        if force:
            self._fg_color = ""
            self.set_bg(PANEL)
            for button in self._buttons:
                button._render()

    def retheme(self) -> None:
        self._signature = None
        self._fg_color = ""
        self.set_bg(PANEL)
        self._title_label.configure(fg=TEXT)
        self._subtitle_label.configure(fg=MUTED)
        for button in self._buttons:
            button.glyph_color = ACCENT if (button is self.pin_button and button.glyph_color != TEXT) else TEXT
            button._render()


def sync_clip_rows(
    pool: list[ClipRow],
    items: list[dict],
    media_root,
    *,
    make_row,
    title_limit: int = 64,
    force: bool = False,
) -> list[ClipRow]:
    while len(pool) < len(items):
        pool.append(make_row(len(pool)))
    active = pool[: len(items)]
    for row in pool[len(items) :]:
        if row.winfo_ismapped():
            row.pack_forget()
    for index, item in enumerate(items):
        row = active[index]
        row.update_item(item, media_root, title_limit=title_limit, force=force)
        if not row.winfo_ismapped():
            row.pack(fill="x", padx=4, pady=0)
    return active


def mount_clip_row(parent, item: dict, photos: list, media_root, on_press, on_copy, on_enter=None, on_leave=None, on_double=None, on_paste=None, on_pin=None, on_menu=None, title_limit: int = 64, copy_tip: str = "Copy") -> ClipRow:
    row = ClipRow(
        parent,
        on_press=on_press,
        on_copy=on_copy,
        on_enter=on_enter,
        on_leave=on_leave,
        on_double=on_double,
        on_paste=on_paste,
        on_pin=on_pin,
        on_menu=on_menu,
        copy_tip=copy_tip,
    )
    row.update_item(item, media_root, title_limit=title_limit, force=True)
    row.pack(fill="x", padx=4, pady=0)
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


def _row_tk_glyph(widget, item: dict, media_root, size: int = 26) -> ImageTk.PhotoImage:
    file_name = item.get("file")
    if item.get("kind") == "image" and media_root is not None and isinstance(file_name, str) and file_name:
        key = (str(media_root), file_name, size)
        fitted = _thumb_pil_cache.get(key)
        if fitted is None:
            image = _open_image(item, media_root)
            if image is not None:
                fitted = _rounded_thumb(image, size, 6)
                if len(_thumb_pil_cache) > 120:
                    _thumb_pil_cache.clear()
                _thumb_pil_cache[key] = fitted
        if fitted is not None:
            return _window_photo(widget, ("thumb", key), lambda: fitted)
    return _tk_icon(widget, clip_kind(item), size)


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


_SEARCH_IGNORED_KEYS = {
    "Up",
    "Down",
    "Return",
    "Escape",
    "Shift_L",
    "Shift_R",
    "Control_L",
    "Control_R",
    "Alt_L",
    "Alt_R",
}


def searchable(item: dict) -> str:
    """Return the searchable text for a clip item."""

    source = item.get("source") or ""
    if item.get("kind") == "image":
        return f"screenshot image {item.get('width', 0)}x{item.get('height', 0)} {source}"
    return f"{item.get('text') or ''} {source}"


def filter_clips(items: list[dict], query: str) -> list[dict]:
    """Filter clips by case-insensitive substring match against searchable text."""

    needle = query.casefold().strip()
    if not needle:
        return list(items)
    return [item for item in items if needle in searchable(item).casefold()]


def reveal_row(scroll_frame: ctk.CTkScrollableFrame, rows: list, index: int) -> None:
    """Scroll a CTkScrollableFrame only as much as needed to show the selected row."""

    if not rows or not (0 <= index < len(rows)):
        return
    try:
        canvas = scroll_frame._parent_canvas
    except AttributeError:
        return
    canvas.update_idletasks()
    total = max(scroll_frame.winfo_height(), 1)
    row = rows[index]
    view_top, view_bottom = canvas.yview()
    top = row.winfo_y() / total
    bottom = (row.winfo_y() + row.winfo_height()) / total
    if top < view_top:
        canvas.yview_moveto(max(0.0, top))
    elif bottom > view_bottom:
        canvas.yview_moveto(max(0.0, bottom - (view_bottom - view_top)))


class SearchBar(ctk.CTkFrame):
    """Rounded search pill with a leading search icon, entry, and clear button."""

    def __init__(self, parent, on_change, on_key=None, on_clear=None, height: int = 36):
        super().__init__(parent, fg_color=SEARCH, corner_radius=height // 2, height=height)
        self.grid_propagate(False)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, minsize=height)
        self._on_change = on_change
        self._on_clear = on_clear

        search_icon = ctk.CTkLabel(
            self,
            text="",
            image=icon("search", 16, MUTED),
            fg_color="transparent",
            cursor="xterm",
        )
        search_icon._clip_icon = ("search", 16, MUTED)
        search_icon.grid(row=0, column=0, padx=(12, 2))
        search_icon.bind("<Button-1>", lambda _event: self.focus_entry())

        self.entry = ctk.CTkEntry(
            self,
            placeholder_text="Search",
            placeholder_text_color=MUTED,
            height=max(28, height - 4),
            corner_radius=0,
            border_width=0,
            fg_color=SEARCH,
            text_color=TEXT,
            font=ctk.CTkFont(family="Segoe UI", size=13),
        )
        self.entry.grid(row=0, column=1, sticky="ew", padx=(0, 4))

        self.clear_button = ctk.CTkLabel(
            self,
            text="",
            image=icon("x", 14, MUTED),
            fg_color="transparent",
            cursor="hand2",
        )
        self.clear_button._clip_icon = ("x", 14, MUTED)
        self.clear_button.grid(row=0, column=2, padx=(0, 12))
        self.clear_button.grid_remove()
        self.clear_button.bind("<Button-1>", lambda _event: self.clear())

        self.entry.bind("<KeyRelease>", self._handle_release)
        if on_key is not None:
            for key in ("<Escape>", "<Down>", "<Up>", "<Return>"):
                self.entry.bind(key, on_key)

    def get(self) -> str:
        return self.entry.get()

    def focus_entry(self) -> None:
        self.entry.focus_set()

    def sync_clear(self) -> None:
        if self.entry.get().strip():
            self.clear_button.grid()
        else:
            self.clear_button.grid_remove()

    def reset(self) -> None:
        if self.entry.get():
            self.entry.delete(0, "end")
        self.sync_clear()

    def clear(self) -> None:
        self.reset()
        if self._on_clear is not None:
            self._on_clear()
        self.focus_entry()

    def _handle_release(self, event) -> None:
        if event.keysym in _SEARCH_IGNORED_KEYS:
            return
        self.sync_clear()
        self._on_change(event)



