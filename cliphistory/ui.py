"""ClipHistory window: a clip list with startup and sound settings."""

from __future__ import annotations

from pathlib import Path
import tkinter as tk

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageTk

from cliphistory.design import (
    ACCENT,
    HOVER,
    MUTED,
    NAVY,
    PANEL,
    SEARCH,
    SELECTED,
    SURFACE,
    TEXT,
    TRACK,
    brand,
    circle_button,
    clip_subtitle,
    glyph_image,
    icon,
    mount_clip_row,
    preview_line,
    _open_image,
)
from cliphistory.win32 import parse_hotkey, use_dark_titlebar

BG = PANEL
CARD = PANEL
CARD_HOVER = HOVER
WINDOW_WIDTH = 480
WINDOW_HEIGHT = 640
POPUP_WIDTH = WINDOW_WIDTH
POPUP_HEIGHT = WINDOW_HEIGHT


def format_meta(item: dict) -> str:
    return clip_subtitle(item)


def _mix(start: str, end: str, amount: float) -> str:
    def channel(index: int) -> int:
        left = int(start[index : index + 2], 16)
        right = int(end[index : index + 2], 16)
        return int(left + (right - left) * amount)

    return f"#{channel(1):02x}{channel(3):02x}{channel(5):02x}"


def _toggle_bitmap(amount: float, knob_x: float) -> Image.Image:
    """Draw the switch several times larger, then shrink it so the curves stay smooth."""

    scale = 8
    width = Toggle._track_w * scale
    height = Toggle._track_h * scale
    knob = Toggle._knob * scale
    image = Image.new("RGB", (width, height), SURFACE)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, width - 1, height - 1), radius=height // 2, fill=_mix("#3A3A3A", ACCENT, amount))
    left = knob_x * scale
    top = (height - knob) / 2
    draw.ellipse((left, top, left + knob - 1, top + knob - 1), fill="#F4F4F4")
    return image


def searchable(item: dict) -> str:
    source = item.get("source") or ""
    if item.get("kind") == "image":
        return f"screenshot image {item.get('width', 0)}x{item.get('height', 0)} {source}"
    return f"{item.get('text') or ''} {source}"


class Toggle(ctk.CTkFrame):
    """Pill track with a full circle that slides between off and on."""

    _track_w = 44
    _track_h = 26
    _knob = 18
    _pad = 4

    def __init__(self, master, command=None):
        super().__init__(master, fg_color="transparent", width=46, height=28)
        self.grid_propagate(False)
        self.pack_propagate(False)
        self._command = command
        self._on = False
        self._job = None
        self._photo = None
        self._x = float(self._pad)
        self._target = self._x
        self._face = ctk.CTkLabel(self, text="", width=self._track_w, height=self._track_h, fg_color="transparent")
        self._face.place(relx=0.5, rely=0.5, anchor="center")
        self._face.bind("<Button-1>", self._click)
        self.bind("<Button-1>", self._click)
        self._render()

    def get(self) -> int:
        return 1 if self._on else 0

    def select(self) -> None:
        self._move(True, animate=False)

    def deselect(self) -> None:
        self._move(False, animate=False)

    def _click(self, _event=None) -> None:
        self._move(not self._on, animate=True)
        if self._command:
            self._command()

    def _end(self) -> float:
        if self._on:
            return float(self._track_w - self._pad - self._knob)
        return float(self._pad)

    def _move(self, on: bool, animate: bool) -> None:
        self._on = on
        self._target = self._end()
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except Exception:
                pass
            self._job = None
        if not animate:
            self._x = self._target
            self._render()
            return
        self._step()

    def _step(self) -> None:
        delta = self._target - self._x
        if abs(delta) < 0.4:
            self._x = self._target
            self._render()
            self._job = None
            return
        self._x += delta * 0.38
        self._render()
        self._job = self.after(16, self._step)

    def _render(self) -> None:
        span = (self._track_w - self._pad - self._knob) - self._pad
        amount = 0 if span <= 0 else (self._x - self._pad) / span
        amount = max(0.0, min(1.0, amount))
        image = _toggle_bitmap(amount, self._x)
        self._photo = ctk.CTkImage(light_image=image, dark_image=image, size=(self._track_w, self._track_h))
        self._face.configure(image=self._photo)


class HistoryPopup:
    def __init__(
        self,
        root: ctk.CTk,
        on_paste,
        on_startup=None,
        on_sounds=None,
        on_pause=None,
        on_clear=None,
        on_quit=None,
        on_copy=None,
        on_pin=None,
        on_delete=None,
        on_undo=None,
        on_ignore=None,
        on_hotkey=None,
        on_geometry=None,
        geometry: tuple | None = None,
        sounds_enabled: bool = True,
        startup_enabled: bool = False,
        media_root: Path | None = None,
    ):
        self.root = root
        self.on_paste = on_paste
        self.on_startup = on_startup
        self.on_sounds = on_sounds
        self.on_pause = on_pause
        self.on_clear = on_clear
        self.on_quit = on_quit
        self.on_copy = on_copy
        self.on_pin = on_pin
        self.on_delete = on_delete
        self.on_undo = on_undo
        self.on_ignore = on_ignore
        self.on_hotkey = on_hotkey
        self.on_geometry = on_geometry
        self._geometry = geometry
        self.media_root = media_root
        self._copied_job = None
        self._status = ""
        self._capturing_keys = False
        self._preview = None
        self._preview_label = None
        self._preview_photo = None
        self._preview_job = None
        self._geometry_job = None
        self._shortcut = ""
        self._paused = False
        self._items: list[dict] = []
        self._filtered: list[dict] = []
        self._rows: list[ctk.CTkFrame] = []
        self._photos: list[ctk.CTkImage] = []
        self._selected = 0
        self._shown = False
        self._placed = False
        self._build(sounds_enabled, startup_enabled)

    def _build(self, sounds_enabled: bool, startup_enabled: bool) -> None:
        ctk.set_appearance_mode("dark")
        self.root.title("ClipHistory")
        self.root.configure(fg_color=PANEL)
        self.root.geometry(f"{WINDOW_WIDTH}x{WINDOW_HEIGHT}")
        self.root.minsize(400, 420)
        self.root.grid_columnconfigure(0, weight=1)
        self.root.grid_rowconfigure(2, weight=1)
        self.root.protocol("WM_DELETE_WINDOW", self.hide)

        header = ctk.CTkFrame(self.root, fg_color=PANEL)
        header.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 0))
        header.grid_columnconfigure(1, weight=1)
        brand(header, size=18).grid(row=0, column=0, sticky="w")
        self.paused_mark = ctk.CTkLabel(
            header,
            text="Paused",
            text_color=ACCENT,
            fg_color="transparent",
            font=ctk.CTkFont(family="Segoe UI", size=12),
        )
        self.paused_mark.grid(row=0, column=1, sticky="w", padx=(10, 0))
        self.paused_mark.grid_remove()
        self.more = circle_button(header, "more", self._open_menu, size=28, glyph=16)
        self.more.grid(row=0, column=2, sticky="e")
        self._build_menu()

        pill = ctk.CTkFrame(self.root, fg_color=SEARCH, corner_radius=18, height=36)
        pill.grid(row=1, column=0, sticky="ew", padx=16, pady=(10, 8))
        pill.grid_propagate(False)
        pill.grid_columnconfigure(1, weight=1)
        pill.grid_rowconfigure(0, minsize=36)
        search_icon = ctk.CTkLabel(
            pill,
            text="",
            image=icon("search", 16, MUTED),
            fg_color="transparent",
            cursor="xterm",
        )
        search_icon.grid(row=0, column=0, padx=(12, 2))
        search_icon.bind("<Button-1>", lambda _event: self._focus_search())
        self.search = ctk.CTkEntry(
            pill,
            placeholder_text="Search",
            placeholder_text_color=MUTED,
            height=32,
            corner_radius=0,
            border_width=0,
            fg_color=SEARCH,
            text_color=TEXT,
            font=ctk.CTkFont(family="Segoe UI", size=13),
        )
        self.search.grid(row=0, column=1, sticky="ew", padx=(0, 4))
        self._clear_search = ctk.CTkLabel(
            pill,
            text="",
            image=icon("x", 14, MUTED),
            fg_color="transparent",
            cursor="hand2",
        )
        self._clear_search.grid(row=0, column=2, padx=(0, 12))
        self._clear_search.grid_remove()
        self._clear_search.bind("<Button-1>", lambda _event: self._clear_query())
        self.search.bind("<KeyRelease>", self._on_search)
        for key in ("<Escape>", "<Down>", "<Up>", "<Return>"):
            self.search.bind(key, self._on_key)
            self.root.bind(key, self._on_key)

        body = ctk.CTkFrame(self.root, fg_color=PANEL)
        body.grid(row=2, column=0, sticky="nsew", padx=8, pady=0)
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)

        self.scroll = ctk.CTkScrollableFrame(
            body,
            corner_radius=0,
            border_width=0,
            fg_color=PANEL,
            scrollbar_fg_color=PANEL,
            scrollbar_button_color=TRACK,
            scrollbar_button_hover_color=NAVY,
        )
        self.scroll.grid(row=0, column=0, sticky="nsew")

        settings = ctk.CTkFrame(self.root, fg_color=SURFACE, corner_radius=12)
        settings.grid(row=3, column=0, sticky="ew", padx=12, pady=(8, 0))
        settings.grid_columnconfigure(0, weight=1)
        settings.grid_columnconfigure(1, weight=1)
        self.startup_switch = self._setting(settings, 0, "Start when Windows starts", self._toggle_startup)
        self.sounds_switch = self._setting(settings, 1, "Sounds", self._toggle_sounds)
        if startup_enabled:
            self.startup_switch.select()
        if sounds_enabled:
            self.sounds_switch.select()
        shortcut = ctk.CTkFrame(settings, fg_color="transparent")
        shortcut.grid(row=1, column=0, columnspan=2, sticky="ew", padx=12, pady=(0, 2))
        ctk.CTkLabel(
            shortcut,
            text="Shortcut",
            anchor="w",
            text_color=TEXT,
            font=ctk.CTkFont(family="Segoe UI", size=12),
        ).pack(side="left")
        self.shortcut_button = ctk.CTkButton(
            shortcut,
            text="Ctrl+Shift+V",
            width=128,
            height=28,
            corner_radius=14,
            fg_color=SEARCH,
            hover_color=HOVER,
            text_color=TEXT,
            font=ctk.CTkFont(family="Segoe UI", size=12),
            command=self._arm_shortcut,
        )
        self.shortcut_button.pack(side="right")
        ctk.CTkLabel(
            settings,
            text="Password managers are skipped. Right-click a clip for more.",
            text_color=MUTED,
            anchor="w",
            font=ctk.CTkFont(family="Segoe UI", size=11),
        ).grid(row=2, column=0, columnspan=2, sticky="w", padx=12, pady=(0, 10))

        footer = ctk.CTkFrame(self.root, fg_color="transparent")
        footer.grid(row=4, column=0, sticky="ew", padx=14, pady=(2, 8))
        self.hint = ctk.CTkLabel(
            footer,
            text="Enter pastes. Esc hides the window.",
            text_color=MUTED,
            anchor="w",
            font=ctk.CTkFont(family="Segoe UI", size=12),
        )
        self.hint.pack(side="left")
        self.undo_button = ctk.CTkButton(
            footer,
            text="Undo",
            width=64,
            height=24,
            corner_radius=12,
            fg_color=SEARCH,
            hover_color=HOVER,
            text_color=TEXT,
            font=ctk.CTkFont(family="Segoe UI", size=12),
            command=self._undo,
        )
        self.root.bind("<Configure>", self._on_configure)
        self.root.withdraw()

    def _focus_search(self) -> None:
        self.search.focus_set()

    def set_shortcut(self, label: str) -> None:
        self._shortcut = label or ""
        self._capturing_keys = False
        if self._shortcut:
            self.shortcut_button.configure(text=self._shortcut)
        self._refresh_hint()

    def show_deleted(self) -> None:
        self._status = "Deleted"
        self.hint.configure(text="Deleted")
        self.undo_button.pack(side="left", padx=(8, 0))

    def clear_status(self) -> None:
        self._status = ""
        self.undo_button.pack_forget()
        self._refresh_hint()

    def _undo(self) -> None:
        if self.on_undo:
            self.on_undo()

    def _arm_shortcut(self) -> None:
        self._capturing_keys = True
        self.shortcut_button.configure(text="Press shortcut")

    def set_paused(self, paused: bool) -> None:
        self._paused = paused
        if paused:
            self.paused_mark.grid()
            self._menu.entryconfigure(0, label="Resume capturing", image=self._play_icon)
            self.root.title("ClipHistory - paused")
        else:
            self.paused_mark.grid_remove()
            self._menu.entryconfigure(0, label="Pause capturing", image=self._pause_icon)
            self.root.title("ClipHistory")

    def _refresh_hint(self) -> None:
        if self._status:
            self.hint.configure(text=self._status)
            return
        count = len(self._items)
        noun = "clip" if count == 1 else "clips"
        if self._shortcut:
            text = f"{self._shortcut} opens recent clips. Enter pastes, Esc hides. {count} {noun}."
        else:
            text = f"Enter pastes. Esc hides the window. {count} {noun}."
        self.hint.configure(text=text)

    def _build_menu(self) -> None:
        self._menu_photos: list[ImageTk.PhotoImage] = []
        self._pause_icon = self._menu_photo("pause")
        self._play_icon = self._menu_photo("play")
        self._menu = tk.Menu(
            self.root,
            tearoff=0,
            bg="#2A2A2A",
            fg=TEXT,
            activebackground="#3A3A3A",
            activeforeground=TEXT,
            bd=0,
            relief="flat",
            font=("Segoe UI", 10),
        )
        self._menu.add_command(
            label="Pause capturing",
            image=self._pause_icon,
            compound="left",
            command=self._menu_pause,
        )
        self._menu.add_command(
            label="Clear history",
            image=self._menu_photo("trash-2"),
            compound="left",
            command=self._menu_clear,
        )
        self._menu.add_separator()
        self._menu.add_command(
            label="Quit",
            image=self._menu_photo("power"),
            compound="left",
            command=self._menu_quit,
        )

    def _menu_photo(self, name: str) -> ImageTk.PhotoImage:
        photo = ImageTk.PhotoImage(glyph_image(name, 16))
        self._menu_photos.append(photo)
        return photo

    def _open_menu(self) -> None:
        self.more.update_idletasks()
        x = self.more.winfo_rootx()
        y = self.more.winfo_rooty() + self.more.winfo_height() + 4
        self._menu.tk_popup(x, y)
        self._menu.grab_release()

    def _menu_pause(self) -> None:
        if self.on_pause:
            self.on_pause()

    def _menu_clear(self) -> None:
        if self.on_clear:
            self.on_clear()

    def _menu_quit(self) -> None:
        if self.on_quit:
            self.on_quit()

    def _clear_query(self) -> None:
        self.search.delete(0, "end")
        self._selected = 0
        self._rebuild()
        self.search.focus_set()

    def _sync_clear(self) -> None:
        if self.search.get().strip():
            self._clear_search.grid()
        else:
            self._clear_search.grid_remove()

    def set_startup(self, enabled: bool) -> None:
        if enabled:
            self.startup_switch.select()
        else:
            self.startup_switch.deselect()

    @property
    def visible(self) -> bool:
        return self._shown

    def show(self, items: list[dict]) -> None:
        self._items = list(items)
        self._selected = 0
        self.search.delete(0, "end")
        self._rebuild()
        if not self._placed:
            self._restore_geometry()
            self._placed = True
        self._shown = True
        self.root.deiconify()
        self.root.update_idletasks()
        use_dark_titlebar(int(self.root.winfo_id()))
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.focus_force()
        self.root.after(250, lambda: self.root.attributes("-topmost", False))

    def hide(self) -> None:
        self._hide_preview()
        self._store_geometry()
        self._shown = False
        self.root.withdraw()

    def set_items(self, items: list[dict]) -> None:
        self._items = list(items)
        self._rebuild()

    def _restore_geometry(self) -> None:
        saved = self._geometry
        if not saved or any(value is None for value in saved):
            self._center()
            return
        x, y, width, height = saved
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        on_screen = -20 <= x <= screen_w - 80 and -20 <= y <= screen_h - 80
        if width < 400 or height < 420 or not on_screen:
            self._center()
            return
        self.root.geometry(f"{int(width)}x{int(height)}+{int(x)}+{int(y)}")

    def _on_configure(self, event) -> None:
        if event.widget is not self.root or not self._shown:
            return
        if self._geometry_job is not None:
            try:
                self.root.after_cancel(self._geometry_job)
            except Exception:
                pass
        self._geometry_job = self.root.after(400, self._store_geometry)

    def _store_geometry(self) -> None:
        self._geometry_job = None
        if not self._shown or not self.on_geometry:
            return
        self.on_geometry(
            int(self.root.winfo_x()),
            int(self.root.winfo_y()),
            int(self.root.winfo_width()),
            int(self.root.winfo_height()),
        )

    def _center(self) -> None:
        self.root.update_idletasks()
        width = WINDOW_WIDTH
        height = WINDOW_HEIGHT
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        x = max(12, (screen_w - width) // 2)
        y = max(12, (screen_h - height) // 3)
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def _setting(self, parent, column: int, title: str, command):
        line = ctk.CTkFrame(parent, fg_color="transparent")
        line.grid(row=0, column=column, sticky="w" if column == 0 else "e", padx=12, pady=10)
        ctk.CTkLabel(
            line,
            text=title,
            anchor="w",
            text_color=TEXT,
            font=ctk.CTkFont(family="Segoe UI", size=12),
        ).pack(side="left")
        switch = Toggle(line, command=command)
        switch.pack(side="left", padx=(8, 0))
        return switch

    def _toggle_startup(self) -> None:
        enabled = bool(self.startup_switch.get())
        if self.on_startup and self.on_startup(enabled) is False:
            self.set_startup(not enabled)

    def _toggle_sounds(self) -> None:
        enabled = bool(self.sounds_switch.get())
        if self.on_sounds:
            self.on_sounds(enabled)
        if enabled:
            from cliphistory import sounds

            sounds.play(sounds.LIGHT)

    def _on_search(self, event) -> None:
        if event.keysym in {"Up", "Down", "Return", "Escape", "Shift_L", "Shift_R", "Control_L", "Control_R"}:
            return
        self._selected = 0
        self._rebuild()
        self.search.focus_set()

    def _on_key(self, event):
        if self._capturing_keys:
            return self._capture_shortcut(event)
        if event.keysym == "Escape":
            self.hide()
            return "break"
        if event.keysym == "Down":
            self._move(1)
            return "break"
        if event.keysym == "Up":
            self._move(-1)
            return "break"
        if event.keysym == "Return":
            self._activate()
            return "break"
        return None

    def _move(self, delta: int) -> None:
        if not self._filtered:
            return
        self._selected = max(0, min(len(self._filtered) - 1, self._selected + delta))
        self._style_rows()
        self._reveal_selection()

    def _activate(self) -> None:
        if not self._filtered:
            return
        index = max(0, min(self._selected, len(self._filtered) - 1))
        self.on_paste(self._filtered[index])

    def _rebuild(self) -> None:
        query = self.search.get().casefold().strip()
        if query:
            self._filtered = [item for item in self._items if query in searchable(item).casefold()]
        else:
            self._filtered = list(self._items)
        self._sync_clear()
        self._refresh_hint()
        if self._filtered:
            self._selected = max(0, min(self._selected, len(self._filtered) - 1))
        else:
            self._selected = 0
        if self._copied_job is not None:
            try:
                self.root.after_cancel(self._copied_job)
            except Exception:
                pass
            self._copied_job = None
        for child in self.scroll.winfo_children():
            child.destroy()
        self._rows = []
        self._photos = []
        if not self._filtered:
            message = "No matches" if query else "Nothing copied yet"
            ctk.CTkLabel(
                self.scroll,
                text=message,
                text_color=MUTED,
                font=ctk.CTkFont(family="Segoe UI", size=14),
            ).pack(anchor="w", padx=10, pady=16)
            return
        for index, item in enumerate(self._filtered):
            row = mount_clip_row(
                self.scroll,
                item,
                self._photos,
                self.media_root,
                on_press=lambda _event, i=index: self._choose(i),
                on_copy=lambda i=index: self._copy_index(i),
                on_paste=lambda i=index: self._paste_index(i),
                on_pin=lambda i=index: self._pin_index(i),
                on_menu=lambda i=index: self._open_row_menu(i),
                on_enter=lambda _event, i=index: self._hover(i, True),
                on_leave=lambda _event, i=index: self._hover(i, False),
                on_double=lambda _event, i=index: self._paste_index(i),
                title_limit=36,
            )
            self._rows.append(row)
        self._style_rows()

    def _choose(self, index: int) -> None:
        self._selected = index
        self._style_rows()

    def _paste_index(self, index: int) -> None:
        self._hide_preview()
        self._selected = index
        self._activate()

    def _pin_index(self, index: int) -> None:
        if not self._filtered or not self.on_pin:
            return
        index = max(0, min(index, len(self._filtered) - 1))
        item = self._filtered[index]
        self.on_pin(item, not bool(item.get("pinned")))

    def _delete_index(self, index: int) -> None:
        if not self._filtered or not self.on_delete:
            return
        index = max(0, min(index, len(self._filtered) - 1))
        self._hide_preview()
        self.on_delete(self._filtered[index])

    def _open_row_menu(self, index: int) -> None:
        if not self._filtered:
            return
        index = max(0, min(index, len(self._filtered) - 1))
        item = self._filtered[index]
        menu = tk.Menu(
            self.root,
            tearoff=0,
            bg="#2A2A2A",
            fg=TEXT,
            activebackground="#3A3A3A",
            activeforeground=TEXT,
            bd=0,
            relief="flat",
            font=("Segoe UI", 10),
        )
        menu.add_command(
            label="Unpin" if item.get("pinned") else "Pin",
            command=lambda: self._pin_index(index),
        )
        menu.add_command(label="Delete", command=lambda: self._delete_index(index))
        exe = item.get("exe")
        source = item.get("source") or exe
        if exe and self.on_ignore:
            menu.add_command(
                label=f"Don't capture from {source}",
                command=lambda name=exe: self.on_ignore(name),
            )
        menu.tk_popup(self.root.winfo_pointerx(), self.root.winfo_pointery())
        menu.grab_release()

    def _capture_shortcut(self, event):
        if event.keysym in {"Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R"}:
            return "break"
        if event.keysym == "Escape":
            self._capturing_keys = False
            self.shortcut_button.configure(text=self._shortcut or "Ctrl+Shift+V")
            return "break"
        parts = []
        if event.state & 0x4:
            parts.append("ctrl")
        if event.state & 0x1:
            parts.append("shift")
        if event.state & 0x20000:
            parts.append("alt")
        key = event.keysym.lower()
        if not parts:
            return "break"
        spec = "+".join(parts + [key])
        parsed = parse_hotkey(spec)
        if parsed is None:
            return "break"
        self.set_shortcut(parsed[2])
        if self.on_hotkey:
            self.on_hotkey(spec)
        return "break"

    def _copy_index(self, index: int) -> None:
        if not self._filtered:
            return
        index = max(0, min(index, len(self._filtered) - 1))
        self._selected = index
        self._style_rows()
        if self.on_copy and self.on_copy(self._filtered[index]) is False:
            return
        self._show_copied(index)

    def _show_copied(self, index: int) -> None:
        if self._copied_job is not None:
            try:
                self.root.after_cancel(self._copied_job)
            except Exception:
                pass
            self._restore_copy_icons()
        if 0 <= index < len(self._rows):
            label = getattr(getattr(self._rows[index], "copy_button", None), "icon_label", None)
            if label is not None:
                label.configure(image=icon("check", 15))
        self._status = "Copied"
        self.hint.configure(text="Copied")
        self._copied_job = self.root.after(1400, self._restore_copy_icons)

    def _restore_copy_icons(self) -> None:
        self._copied_job = None
        if self._status == "Copied":
            self._status = ""
        for row in self._rows:
            label = getattr(getattr(row, "copy_button", None), "icon_label", None)
            if label is not None:
                label.configure(image=icon("copy", 15))
        self._refresh_hint()

    def _hover(self, index: int, entering: bool) -> None:
        if entering:
            self._schedule_preview(index)
        else:
            self._hide_preview()
        if index == self._selected or index >= len(self._rows):
            return
        self._rows[index].configure(fg_color=HOVER if entering else PANEL)

    def _schedule_preview(self, index: int) -> None:
        self._hide_preview()
        if index >= len(self._filtered) or self._filtered[index].get("kind") != "image":
            return
        self._preview_job = self.root.after(280, lambda i=index: self._open_preview(i))

    def _hide_preview(self) -> None:
        if self._preview_job is not None:
            try:
                self.root.after_cancel(self._preview_job)
            except Exception:
                pass
            self._preview_job = None
        if self._preview is not None:
            try:
                self._preview.withdraw()
            except Exception:
                pass

    def _open_preview(self, index: int) -> None:
        self._preview_job = None
        if not self._shown or index >= len(self._filtered):
            return
        image = _open_image(self._filtered[index], self.media_root)
        if image is None:
            return
        fitted = image.copy()
        fitted.thumbnail((320, 240))
        self._preview_photo = ctk.CTkImage(light_image=fitted, dark_image=fitted, size=(fitted.width, fitted.height))
        if self._preview is None:
            self._preview = ctk.CTkToplevel(self.root)
            self._preview.withdraw()
            self._preview.overrideredirect(True)
            self._preview.configure(fg_color=SURFACE, corner_radius=12)
            try:
                self._preview.attributes("-topmost", True)
            except Exception:
                pass
            self._preview_label = ctk.CTkLabel(self._preview, text="", fg_color="transparent")
            self._preview_label.pack(padx=8, pady=8)
        self._preview_label.configure(image=self._preview_photo)
        self._preview.update_idletasks()
        x = self.root.winfo_rootx() + self.root.winfo_width() + 8
        y = self.root.winfo_rooty() + 72
        screen_w = self.root.winfo_screenwidth()
        if x + fitted.width + 24 > screen_w:
            x = max(8, self.root.winfo_rootx() - fitted.width - 24)
        self._preview.geometry(f"+{x}+{y}")
        self._preview.deiconify()
        self._preview.lift()

    def _style_rows(self) -> None:
        for index, row in enumerate(self._rows):
            row.configure(fg_color=SELECTED if index == self._selected else PANEL)

    def _reveal_selection(self) -> None:
        if not self._rows:
            return
        try:
            canvas = self.scroll._parent_canvas
        except AttributeError:
            return
        canvas.update_idletasks()
        span = max(1, len(self._rows) - 1)
        canvas.yview_moveto(self._selected / span)
