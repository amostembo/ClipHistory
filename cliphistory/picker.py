"""Small hotkey list for choosing a recent clip and pasting it."""

from __future__ import annotations

import tkinter as tk

import customtkinter as ctk

from cliphistory import design
from cliphistory.design import (
    DIVIDER,
    HOVER,
    MUTED,
    PANEL,
    SELECTED,
    TEXT,
    TRACK,
    WHITE,
    ClipRow,
    circle_button,
    filter_clips,
    icon,
    reveal_row,
    sync_clip_rows,
)
from cliphistory.win32 import clip_window_corners, foreground_hwnd, related_hwnds, take_foreground, work_area

PICKER_WIDTH = 460
ROW_HEIGHT = 50
CHROME_HEIGHT = 68


class QuickPicker:
    def __init__(self, root: ctk.CTk, on_paste, on_more=None, media_root=None):
        self.root = root
        self.on_paste = on_paste
        self.on_more = on_more
        self.media_root = media_root
        self._items: list[dict] = []
        self._filtered: list[dict] = []
        self._pool: list[ClipRow] = []
        self._rows: list[ClipRow] = []
        self._empty_label: tk.Label | None = None
        self._last_query = ""
        self._selected = 0
        self._shown = False
        self._watch = False
        self._seen_foreground = False
        self._suppress_search = False
        self._arm_job = None
        self._watch_job = None
        self._focus_job = None
        self._hwnds: set[int] = set()
        self.window = ctk.CTkToplevel(root)
        self.window._deactivate_windows_window_header_manipulation = True
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.configure(fg_color=PANEL)
        self.window.title("Clipboard")
        self._query_var = tk.StringVar(self.window)
        self._query_var.trace_add("write", self._on_query_change)
        self._compose()
        for key in ("<Escape>", "<Down>", "<Up>", "<Return>"):
            self.window.bind(key, self._on_key)

    def _compose(self) -> None:
        for child in self.window.winfo_children():
            child.destroy()
        self._pool = []
        self._rows = []
        self._empty_label = None
        self.window.configure(fg_color=PANEL)

        top = ctk.CTkFrame(self.window, fg_color=PANEL, height=46, corner_radius=0)
        top.pack(fill="x", padx=0, pady=(4, 0))
        top.pack_propagate(False)
        top.grid_propagate(False)
        top.grid_columnconfigure(1, weight=1)
        top.grid_rowconfigure(0, minsize=46)
        self._header = top

        clip_icon = ctk.CTkLabel(
            top,
            text="",
            image=icon("clipboard", 18, MUTED),
            fg_color="transparent",
            cursor="xterm",
        )
        clip_icon._clip_icon = ("clipboard", 18, MUTED)
        clip_icon.grid(row=0, column=0, padx=(14, 8))
        clip_icon.bind("<Button-1>", lambda _event: self._focus_search())

        self.search = ctk.CTkEntry(
            top,
            textvariable=self._query_var,
            placeholder_text="",
            height=34,
            corner_radius=0,
            border_width=0,
            fg_color=PANEL,
            text_color=TEXT,
            font=ctk.CTkFont(family="Segoe UI", size=16),
        )
        self.search.grid(row=0, column=1, sticky="ew", padx=(0, 6))
        for key in ("<Escape>", "<Down>", "<Up>", "<Return>"):
            self.search.bind(key, self._on_key)

        self._placeholder = ctk.CTkLabel(
            top,
            text="Clipboard",
            text_color=MUTED,
            fg_color=PANEL,
            anchor="w",
            font=ctk.CTkFont(family="Segoe UI", size=16),
            cursor="xterm",
        )
        self._placeholder.bind("<Button-1>", lambda _event: self._focus_search())

        self._actions = ctk.CTkFrame(top, fg_color=PANEL, width=28, height=28)
        self._actions.pack_propagate(False)
        self._actions.grid(row=0, column=2, padx=(0, 12))
        self._clear_button = circle_button(
            self._actions,
            "x",
            self._clear_query,
            size=28,
            glyph=14,
            tip="Clear",
            glyph_color=MUTED,
        )
        self._more_button = None
        if self.on_more is not None:
            self._more_button = circle_button(
                self._actions,
                "x",
                self._open_more,
                size=28,
                glyph=14,
                tip="Close",
                glyph_color=MUTED,
            )

        divider = ctk.CTkFrame(self.window, height=1, fg_color=DIVIDER, corner_radius=0)
        divider.pack(fill="x", padx=12, pady=(0, 4))

        self._list = ctk.CTkScrollableFrame(
            self.window,
            corner_radius=0,
            border_width=0,
            fg_color=PANEL,
            scrollbar_fg_color=PANEL,
            scrollbar_button_color=TRACK,
            scrollbar_button_hover_color=WHITE,
        )
        self._list.pack(fill="both", expand=True, padx=2, pady=(0, 6))
        self._sync_header()

    def retheme(self, previous: dict | None = None) -> None:
        if not previous:
            return
        design.repaint(self.window, previous)
        for row in self._pool:
            row.retheme()
        if self._empty_label is not None:
            self._empty_label.configure(fg=design.MUTED, bg=design.PANEL)
        if self._shown:
            self._rebuild(force=True)

    @property
    def visible(self) -> bool:
        return self._shown

    def show(self, items: list[dict]) -> None:
        self._items = list(items)
        self._selected = 0
        self._last_query = ""
        self._cancel_jobs()
        self._reset_search()
        self._rebuild()
        self._place_near_pointer()
        self._shown = True
        self._watch = False
        self._seen_foreground = False
        self.window.deiconify()
        self.window.lift()
        self.window.attributes("-topmost", True)
        self.window.update_idletasks()
        clip_window_corners(int(self.window.winfo_id()), 18)
        self._hwnds = related_hwnds(self.window.winfo_id())
        self._claim_focus(force=True)
        self._focus_job = self.window.after(60, self._claim_focus)
        self._arm_job = self.window.after(180, self._arm_watch)

    def hide(self) -> None:
        self._shown = False
        self._watch = False
        self._cancel_jobs()
        self.window.withdraw()

    def set_items(self, items: list[dict]) -> None:
        if not self._shown:
            return
        self._items = list(items)
        self._selected = 0
        self._rebuild()

    def _focus_search(self) -> None:
        try:
            self.search.focus_set()
        except Exception:
            pass

    def _reset_search(self) -> None:
        self._suppress_search = True
        try:
            if self._query_var.get():
                self._query_var.set("")
        finally:
            self._suppress_search = False
        self._sync_header()

    def _sync_header(self) -> None:
        raw = self._query_var.get()
        if raw:
            self._placeholder.place_forget()
        else:
            self._placeholder.place(in_=self.search._entry, x=3, rely=0.5, anchor="w")
        if raw.strip():
            if self._more_button is not None:
                self._more_button.pack_forget()
            self._actions.grid()
            self._clear_button.pack(side="right")
        else:
            self._clear_button.pack_forget()
            if self._more_button is not None:
                self._actions.grid()
                self._more_button.pack(side="right")
            else:
                self._actions.grid_remove()

    def _on_query_change(self, *_args) -> None:
        self._sync_header()
        if self._suppress_search or not self._shown:
            return
        self._on_search()

    def _on_search(self, _event=None) -> None:
        query = self._query_var.get().casefold().strip()
        if query == self._last_query:
            return
        self._selected = 0
        self._rebuild()
        self._focus_search()

    def _clear_query(self) -> None:
        self._reset_search()
        self._selected = 0
        self._rebuild()
        self._focus_search()

    def _open_more(self) -> None:
        if self.on_more is not None:
            self.on_more()

    def _rebuild(self, force: bool = False) -> None:
        query = self._query_var.get().casefold().strip()
        self._last_query = query
        self._filtered = filter_clips(self._items, query)
        self._sync_header()
        if self._filtered:
            self._selected = max(0, min(self._selected, len(self._filtered) - 1))
        else:
            self._selected = 0
        try:
            self._list._parent_canvas.yview_moveto(0)
        except Exception:
            pass
        if not self._filtered:
            for row in self._pool:
                if row.winfo_ismapped():
                    row.pack_forget()
            self._rows = []
            message = "No matches" if query else "Nothing copied yet"
            if self._empty_label is None:
                self._empty_label = tk.Label(
                    self._list,
                    text=message,
                    fg=design.MUTED,
                    bg=design.PANEL,
                    font=("Segoe UI", 11),
                    bd=0,
                    highlightthickness=0,
                )
            else:
                self._empty_label.configure(text=message, fg=design.MUTED, bg=design.PANEL)
            if not self._empty_label.winfo_ismapped():
                self._empty_label.pack(anchor="w", padx=16, pady=16)
            return
        if self._empty_label is not None and self._empty_label.winfo_ismapped():
            self._empty_label.pack_forget()
        self._rows = sync_clip_rows(
            self._pool,
            self._filtered,
            self.media_root,
            make_row=self._make_row,
            title_limit=52,
            force=force,
        )
        self._style_rows()

    def _make_row(self, index: int) -> ClipRow:
        return ClipRow(
            self._list,
            on_press=lambda _event, i=index: self._paste_index(i),
            on_copy=lambda i=index: self._paste_index(i),
            copy_tip="Paste",
            on_enter=lambda _event, i=index: self._hover(i, True),
            on_leave=lambda _event, i=index: self._hover(i, False),
        )

    def _paste_index(self, index: int) -> None:
        if not self._filtered:
            return
        index = max(0, min(index, len(self._filtered) - 1))
        self._selected = index
        self.on_paste(self._filtered[index])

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
            self._paste_index(self._selected)
            return "break"
        return None

    def _move(self, delta: int) -> None:
        if not self._filtered:
            return
        self._selected = max(0, min(len(self._filtered) - 1, self._selected + delta))
        self._style_rows()
        reveal_row(self._list, self._rows, self._selected)

    def _style_rows(self) -> None:
        for index, row in enumerate(self._rows):
            row.configure(fg_color=SELECTED if index == self._selected else PANEL)

    def _hover(self, index: int, entering: bool) -> None:
        if index == self._selected or index >= len(self._rows):
            return
        self._rows[index].configure(fg_color=HOVER if entering else PANEL)

    def _place_near_pointer(self) -> None:
        left, top, right, bottom = work_area()
        height = min(520, bottom - top - 24, CHROME_HEIGHT + max(1, len(self._items)) * ROW_HEIGHT)
        x = self.window.winfo_pointerx()
        y = self.window.winfo_pointery()
        if x + PICKER_WIDTH > right - 12:
            x = right - PICKER_WIDTH - 12
        if y + height > bottom - 12:
            y = bottom - height - 12
        x = max(left + 12, x)
        y = max(top + 12, y)
        self.window.geometry(f"{PICKER_WIDTH}x{height}+{x}+{y}")

    def _claim_focus(self, force: bool = False) -> None:
        if not self._shown:
            return
        if force or foreground_hwnd() not in self._hwnds:
            take_foreground(int(self.window.winfo_id()))
        entry = getattr(self.search, "_entry", self.search)
        try:
            if self.window.focus_get() is not entry:
                self.search.focus_force()
        except Exception:
            pass

    def _arm_watch(self) -> None:
        if not self._shown:
            return
        self.window.update_idletasks()
        self._hwnds = related_hwnds(self.window.winfo_id())
        self._watch = True
        self._watch_job = self.window.after(120, self._watch_focus)

    def _watch_focus(self) -> None:
        if not self._shown or not self._watch:
            return
        foreground = foreground_hwnd()
        if foreground and foreground in self._hwnds:
            self._seen_foreground = True
        elif self._seen_foreground and foreground and foreground not in self._hwnds:
            self.hide()
            return
        self._watch_job = self.window.after(120, self._watch_focus)

    def _cancel_jobs(self) -> None:
        for job in (self._arm_job, self._watch_job, self._focus_job):
            if job is None:
                continue
            try:
                self.window.after_cancel(job)
            except Exception:
                pass
        self._arm_job = None
        self._watch_job = None
        self._focus_job = None
