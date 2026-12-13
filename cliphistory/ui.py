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
)
from cliphistory.win32 import use_dark_titlebar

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
    if item.get("kind") == "image":
        return f"screenshot image {item.get('width', 0)}x{item.get('height', 0)}"
    return item.get("text") or ""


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
        self.media_root = media_root
        self._copied_job = None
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

        self.hint = ctk.CTkLabel(
            self.root,
            text="Enter pastes. Esc hides the window.",
            text_color=MUTED,
            anchor="w",
            font=ctk.CTkFont(family="Segoe UI", size=12),
        )
        self.hint.grid(row=4, column=0, sticky="ew", padx=14, pady=(2, 8))
        self.root.withdraw()

    def _focus_search(self) -> None:
        self.search.focus_set()

    def set_shortcut(self, label: str) -> None:
        self._shortcut = label or ""
        self._refresh_hint()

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
            self._center()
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
        self._shown = False
        self.root.withdraw()

    def set_items(self, items: list[dict]) -> None:
        self._items = list(items)
        self._rebuild()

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
                on_enter=lambda _event, i=index: self._hover(i, True),
                on_leave=lambda _event, i=index: self._hover(i, False),
                on_double=lambda _event, i=index: self._paste_index(i),
                title_limit=56,
            )
            self._rows.append(row)
        self._style_rows()

    def _choose(self, index: int) -> None:
        self._selected = index
        self._style_rows()

    def _paste_index(self, index: int) -> None:
        self._selected = index
        self._activate()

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
        self.hint.configure(text="Copied")
        self._copied_job = self.root.after(1400, self._restore_copy_icons)

    def _restore_copy_icons(self) -> None:
        self._copied_job = None
        for row in self._rows:
            label = getattr(getattr(row, "copy_button", None), "icon_label", None)
            if label is not None:
                label.configure(image=icon("copy", 15))
        self._refresh_hint()

    def _hover(self, index: int, entering: bool) -> None:
        if index == self._selected or index >= len(self._rows):
            return
        self._rows[index].configure(fg_color=HOVER if entering else PANEL)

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
