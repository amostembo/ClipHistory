"""Wire the clipboard listener, history, preview window, and tray icon together."""

from __future__ import annotations

import queue
import sys
import time
import traceback

import customtkinter as ctk
from PIL import Image

from cliphistory import sounds
from cliphistory.settings import Settings
from cliphistory.startup import apply_startup
from cliphistory.store import IGNORED, ClipStore
from cliphistory.picker import QuickPicker
from cliphistory.tray import TrayIcon
from cliphistory.ui import HistoryPopup
from cliphistory.win32 import ClipboardListener, ShowSignal, foreground_hwnd

HOTKEY_INTERVAL = 0.3


class App:
    def __init__(self):
        ctk.set_appearance_mode("dark")
        self.events: queue.Queue = queue.Queue()
        self.show_signal = ShowSignal(self.events)
        self.store = ClipStore()
        self.settings = Settings()
        self.listener = ClipboardListener(self.events)
        self.paused = False
        self._closing = False
        self._drain_job = None
        self._paste_target = 0
        self._last_hotkey = 0.0
        self.root = ctk.CTk()
        self.root.withdraw()
        self.popup = HistoryPopup(
            self.root,
            on_paste=self._paste,
            on_startup=self._set_startup,
            on_sounds=self._set_sounds,
            on_pause=lambda: self.events.put(("pause", None)),
            on_clear=lambda: self.events.put(("clear", None)),
            on_quit=lambda: self.events.put(("quit", None)),
            on_copy=self._copy_clip,
            sounds_enabled=self.settings.sounds,
            startup_enabled=self.settings.start_with_windows,
            media_root=self.store.root,
        )
        self.picker = QuickPicker(self.root, on_paste=self._paste_from_picker, media_root=self.store.root)
        self.tray = TrayIcon(
            on_show=self._request_show,
            on_toggle_pause=lambda: self.events.put(("pause", None)),
            on_clear=lambda: self.events.put(("clear", None)),
            on_quit=lambda: self.events.put(("quit", None)),
            is_paused=lambda: self.paused,
        )

    def run(self, background: bool = False) -> int:
        self.listener.start()
        if self.listener.error:
            print(self.listener.error, file=sys.stderr)
        else:
            self._capture(self.listener.read_current(), play_sound=False)
        self.tray.start()
        self._refresh_title()
        self._drain_job = self.root.after(50, self._drain)
        self._announce()
        self.popup.set_shortcut(self.listener.hotkey_label)
        if not background:
            self.root.after(200, lambda: self._show(foreground_hwnd()))
        try:
            self.root.mainloop()
        finally:
            self._shutdown()
        return 0

    def _announce(self) -> None:
        if self.listener.hotkey_ok and self.listener.hotkey_label == "Ctrl+Shift+V":
            print("ClipHistory is running. Press Ctrl+Shift+V.", flush=True)
        elif self.listener.hotkey_ok:
            print(
                f"ClipHistory is running. Ctrl+Shift+V is already in use, so press {self.listener.hotkey_label}.",
                flush=True,
            )
        else:
            print(
                "ClipHistory is running. Ctrl+Shift+V is already in use; open history from the tray icon.",
                flush=True,
            )

    def _drain(self) -> None:
        if self._closing:
            return
        try:
            while True:
                event = self.events.get_nowait()
                try:
                    self._dispatch(event)
                except Exception:
                    traceback.print_exc()
        except queue.Empty:
            pass
        if not self._closing:
            self._drain_job = self.root.after(50, self._drain)

    def _dispatch(self, event) -> None:
        kind, payload = event
        if kind == "clipboard":
            if self.paused:
                return
            self._capture(payload, play_sound=True)
            return
        if kind == "hotkey":
            self._on_hotkey(int(payload or 0))
            return
        if kind == "show":
            self._show(int(payload or 0) or foreground_hwnd())
            return
        if kind == "pause":
            self.paused = not self.paused
            self._refresh_title()
            self.popup.set_paused(self.paused)
            return
        if kind == "clear":
            self.store.clear()
            if self.popup.visible:
                self.popup.set_items(self.store.items)
            return
        if kind == "quit":
            self._quit()

    def _capture(self, payload, play_sound: bool) -> None:
        if payload is None:
            return
        if isinstance(payload, str):
            status = self.store.add(payload)
            heavy = sounds.is_heavy_text(payload)
        elif isinstance(payload, dict) and payload.get("kind") == "image":
            status = self.store.add_image_bytes(payload["png"], payload["width"], payload["height"])
            heavy = sounds.is_heavy_image(payload["png"])
        else:
            return
        if play_sound and self.settings.sounds:
            sound = sounds.clip_sound(status, heavy=heavy)
            if sound:
                sounds.play(sound)
        if status != IGNORED and self.popup.visible:
            self.popup.set_items(self.store.items)
        if status != IGNORED:
            self.picker.set_items(self.store.items)

    def _request_show(self) -> None:
        self.events.put(("show", foreground_hwnd()))

    def _on_hotkey(self, hwnd: int) -> None:
        now = time.monotonic()
        if now - self._last_hotkey < HOTKEY_INTERVAL:
            return
        self._last_hotkey = now
        if self.picker.visible:
            self.picker.hide()
            return
        self._paste_target = hwnd or foreground_hwnd()
        self.picker.show(self.store.items)

    def _show(self, hwnd: int) -> None:
        self._paste_target = hwnd or 0
        self.picker.hide()
        self.popup.show(self.store.items)

    def _paste_from_picker(self, item: dict) -> None:
        self.store.promote(item)
        if self.popup.visible:
            self.popup.set_items(self.store.items)
        self._paste(item, hide_main=False)

    def _paste(self, item: dict, hide_main: bool = True) -> None:
        target = self._paste_target
        self.picker.hide()
        if hide_main:
            self.store.promote(item)
            self.popup.hide()
        self.root.update_idletasks()
        if not self._write_clip(item):
            return
        self.root.after(80, lambda: self._paste_into(target))

    def _copy_clip(self, item: dict) -> bool:
        return self._write_clip(item)

    def _write_clip(self, item: dict) -> bool:
        if item.get("kind") == "image":
            path = self.store.resolve(item)
            if path is None:
                print("That screenshot is no longer on disk.", file=sys.stderr)
                return False
            with Image.open(path) as image:
                prepared = image.copy()
            if not self.listener.write_image(prepared):
                print("Couldn't put the screenshot on the clipboard.", file=sys.stderr)
                return False
            return True
        if not self.listener.write_text(item.get("text") or ""):
            print("Couldn't update the clipboard.", file=sys.stderr)
            return False
        return True

    def _paste_into(self, target: int) -> None:
        if self._closing:
            return
        pasted = self.listener.focus_and_paste(target)
        if not pasted:
            print("Copied the clip. The previous window could not be focused.", flush=True)

    def _set_sounds(self, enabled: bool) -> None:
        self.settings.sounds = enabled
        self.settings.save()

    def _set_startup(self, enabled: bool) -> bool:
        try:
            apply_startup(enabled)
        except OSError as exc:
            print(exc, file=sys.stderr)
            return False
        self.settings.start_with_windows = enabled
        self.settings.save()
        return True

    def _refresh_title(self) -> None:
        if self.listener.error:
            title = "ClipHistory - clipboard capture failed"
        elif not self.listener.hotkey_ok:
            title = "ClipHistory - Ctrl+Shift+V is already in use"
        elif self.paused:
            title = f"ClipHistory - paused ({self.listener.hotkey_label})"
        elif self.listener.hotkey_label != "Ctrl+Shift+V":
            title = f"ClipHistory - {self.listener.hotkey_label} (Ctrl+Shift+V is in use)"
        else:
            title = "ClipHistory - Ctrl+Shift+V"
        self.tray.set_title(title)

    def _quit(self) -> None:
        if self._closing:
            return
        self._closing = True
        self.root.quit()

    def _shutdown(self) -> None:
        self._closing = True
        if self._drain_job is not None:
            try:
                self.root.after_cancel(self._drain_job)
            except Exception:
                pass
        self.popup.hide()
        self.picker.hide()
        self.listener.stop()
        self.show_signal.stop()
        self.tray.stop()
        try:
            self.root.destroy()
        except Exception:
            pass


def run(background: bool = False) -> int:
    return App().run(background=background)
