"""Small hotkey list for choosing a recent clip and pasting it."""

from __future__ import annotations

import customtkinter as ctk

from cliphistory.design import HOVER, MUTED, PANEL, SELECTED, TRACK, WHITE, brand, mount_clip_row
from cliphistory.win32 import clip_window_corners, foreground_hwnd, related_hwnds, take_foreground, work_area

PICKER_WIDTH = 460
ROW_HEIGHT = 50


class QuickPicker:
    def __init__(self, root: ctk.CTk, on_paste, media_root=None):
        self.root = root
        self.on_paste = on_paste
        self.media_root = media_root
        self._items: list[dict] = []
        self._rows: list[ctk.CTkFrame] = []
        self._photos: list[ctk.CTkImage] = []
        self._selected = 0
        self._shown = False
        self._watch = False
        self._seen_foreground = False
        self._arm_job = None
        self._watch_job = None
        self._focus_job = None
        self._hwnds: set[int] = set()
        self.window = ctk.CTkToplevel(root)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.configure(fg_color=PANEL)
        self.window.title("Clipboard")
        self._compose()
        for key in ("<Escape>", "<Down>", "<Up>", "<Return>"):
            self.window.bind(key, self._on_key)

    def _compose(self) -> None:
        for child in self.window.winfo_children():
            child.destroy()
        self.window.configure(fg_color=PANEL)
        brand(self.window, size=15).pack(anchor="w", padx=12, pady=(8, 2))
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

    def retheme(self) -> None:
        items = list(self._items)
        selected = self._selected
        self._compose()
        self._items = items
        self._selected = selected
        if self._shown:
            self._rebuild()

    @property
    def visible(self) -> bool:
        return self._shown

    def show(self, items: list[dict]) -> None:
        self._items = list(items)
        self._selected = 0
        self._rebuild()
        self._place_near_pointer()
        self._cancel_jobs()
        self._shown = True
        self._watch = False
        self._seen_foreground = False
        self.window.deiconify()
        self.window.lift()
        self.window.attributes("-topmost", True)
        self.window.update_idletasks()
        clip_window_corners(int(self.window.winfo_id()), 18)
        self._claim_focus()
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

    def _rebuild(self) -> None:
        for child in self._list.winfo_children():
            child.destroy()
        self._rows = []
        self._photos = []
        if not self._items:
            ctk.CTkLabel(
                self._list,
                text="Nothing copied yet",
                text_color=MUTED,
                fg_color="transparent",
                font=ctk.CTkFont(family="Segoe UI", size=14),
            ).pack(anchor="w", padx=16, pady=16)
            return
        for index, item in enumerate(self._items):
            row = mount_clip_row(
                self._list,
                item,
                self._photos,
                self.media_root,
                on_press=lambda _event, i=index: self._paste_index(i),
                on_copy=lambda i=index: self._paste_index(i),
                copy_tip="Paste",
                on_enter=lambda _event, i=index: self._hover(i, True),
                on_leave=lambda _event, i=index: self._hover(i, False),
                title_limit=52,
            )
            self._rows.append(row)
        self._style_rows()

    def _paste_index(self, index: int) -> None:
        if not self._items:
            return
        self._selected = index
        self.on_paste(self._items[index])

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
        if not self._items:
            return
        self._selected = max(0, min(len(self._items) - 1, self._selected + delta))
        self._style_rows()

    def _style_rows(self) -> None:
        for index, row in enumerate(self._rows):
            row.configure(fg_color=SELECTED if index == self._selected else PANEL)

    def _hover(self, index: int, entering: bool) -> None:
        if index == self._selected or index >= len(self._rows):
            return
        self._rows[index].configure(fg_color=HOVER if entering else PANEL)

    def _place_near_pointer(self) -> None:
        self.window.update_idletasks()
        left, top, right, bottom = work_area()
        height = min(520, bottom - top - 24, 44 + max(1, len(self._items)) * ROW_HEIGHT)
        x = self.window.winfo_pointerx()
        y = self.window.winfo_pointery()
        if x + PICKER_WIDTH > right - 12:
            x = right - PICKER_WIDTH - 12
        if y + height > bottom - 12:
            y = bottom - height - 12
        x = max(left + 12, x)
        y = max(top + 12, y)
        self.window.geometry(f"{PICKER_WIDTH}x{height}+{x}+{y}")
        self.window.update_idletasks()
        clip_window_corners(int(self.window.winfo_id()), 18)

    def _claim_focus(self) -> None:
        if not self._shown:
            return
        self.window.update_idletasks()
        take_foreground(int(self.window.winfo_id()))
        self.window.focus_force()
        try:
            self.window.focus_set()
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
