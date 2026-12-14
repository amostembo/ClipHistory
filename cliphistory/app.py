"""Wire the clipboard listener, history, preview window, and tray icon together."""

from __future__ import annotations

import io
import queue
import sys
import time
import traceback

import customtkinter as ctk
from PIL import Image

from cliphistory import sounds
from cliphistory.settings import Settings
from cliphistory.startup import apply_startup
from cliphistory.store import IGNORED, ClipStore, read_image
import cliphistory.store as _store
from cliphistory.theme import install, system_look, windows_theme_changed
from cliphistory import design
from cliphistory.picker import QuickPicker
from cliphistory.tray import TrayIcon
from cliphistory.ui import HistoryPopup
from cliphistory.win32 import ClipboardListener, ShowSignal, foreground_hwnd

HOTKEY_INTERVAL = 0.3


class App:
    def __init__(self):
        self.events: queue.Queue = queue.Queue()
        self.show_signal = ShowSignal(self.events)
        self.store = ClipStore()
        self.settings = Settings()
        install(self.settings.theme)
        ctk.set_appearance_mode("light" if design.IS_LIGHT else "dark")
        self._system_look = system_look()
        self.listener = ClipboardListener(self.events)
        self.paused = False
        self._closing = False
        self._drain_job = None
        self._paste_target = 0
        self._last_hotkey = 0.0
        self._undo: tuple[dict, int] | None = None
        self._undo_job = None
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
            on_pin=self._pin_clip,
            on_delete=self._delete_clip,
            on_undo=self._undo_delete,
            on_ignore=self._ignore_app,
            on_app=self._set_app_capture,
            on_hotkey=self._set_hotkey,
            on_geometry=self._save_geometry,
            on_theme=self._set_theme,
            theme=self.settings.theme,
            geometry=self._saved_geometry(),
            sounds_enabled=self.settings.sounds,
            startup_enabled=self.settings.start_with_windows,
            ignored_apps=self.settings.ignored_apps,
            listed_apps=self.settings.listed_apps,
            media_root=self.store.root,
        )
        self.picker = QuickPicker(
            self.root,
            on_paste=self._paste_from_picker,
            on_more=lambda: self._show(self._paste_target),
            media_root=self.store.root,
        )
        self.tray = TrayIcon(
            on_show=self._request_show,
            on_toggle_pause=lambda: self.events.put(("pause", None)),
            on_clear=lambda: self.events.put(("confirm-clear", None)),
            on_quit=lambda: self.events.put(("confirm-quit", None)),
            is_paused=lambda: self.paused,
        )

    def run(self, background: bool = False) -> int:
        self.listener.use_hotkey(self.settings.hotkey)
        self.listener.start()
        if self.listener.error:
            print(self.listener.error, file=sys.stderr)
        else:
            self._capture(self.listener.read_current(), play_sound=False)
        self.tray.start()
        self._refresh_title()
        # Enable async saves now that startup I/O is done.
        _store.async_saves_enabled = True
        self._drain_job = self.root.after(50, self._drain)
        self.root.after(500, self._watch_system_theme)  # one-shot startup check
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
        if kind == "hotkey-changed":
            label = str(payload or "")
            self.popup.set_shortcut(label)
            self._note_hotkey(label)
            self._refresh_title()
            return
        if kind == "pause":
            self.paused = not self.paused
            self._refresh_title()
            self.popup.set_paused(self.paused)
            return
        if kind == "confirm-clear":
            self._show(foreground_hwnd())
            self.popup.ask_clear()
            return
        if kind == "confirm-quit":
            self._show(foreground_hwnd())
            self.popup.ask_quit()
            return
        if kind == "clear":
            self._finish_undo(discard=True)
            self.store.clear()
            if self.popup.visible:
                self.popup.set_items(self.store.items)
            return
        if kind == "quit":
            self._quit()
        if kind == "theme-changed":
            self._on_theme_changed()

    def _capture(self, payload, play_sound: bool) -> None:
        kind, text, image, source, exe = _describe(payload)
        if kind is None or self.settings.skips(exe):
            return
        if kind == "text":
            status = self.store.add(text or "", source=source, exe=exe)
            heavy = sounds.is_heavy_text(text or "")
        else:
            status = self.store.add_image_bytes(
                image["png"],
                image["width"],
                image["height"],
                source=source,
                exe=exe,
            )
            heavy = sounds.is_heavy_image(image["png"])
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

    def _pin_clip(self, item: dict, pinned: bool) -> None:
        self.store.set_pinned(item, pinned)
        self._refresh_open_lists()

    def _delete_clip(self, item: dict) -> None:
        found = self.store.remove(item)
        if found is None:
            return
        removed, index = found
        self._finish_undo(discard=True)
        self._undo = (removed, index)
        self._undo_job = self.root.after(4000, lambda: self._finish_undo(discard=True))
        self._refresh_open_lists()
        self.popup.show_deleted()

    def _undo_delete(self) -> None:
        if self._undo is None:
            return
        item, index = self._undo
        self._finish_undo(discard=False)
        self.store.restore(item, index)
        self._refresh_open_lists()
        self.popup.clear_status()

    def _finish_undo(self, discard: bool) -> None:
        pending = self._undo
        self._undo = None
        if self._undo_job is not None:
            try:
                self.root.after_cancel(self._undo_job)
            except Exception:
                pass
            self._undo_job = None
        if pending is not None and discard:
            self.store.forget(pending[0])
            self.popup.clear_status()

    def _ignore_app(self, exe: str) -> None:
        self.settings.ignore_app(exe)
        self.popup.set_apps(self.settings.listed_apps, self.settings.ignored_apps)

    def _set_app_capture(self, exe: str, capture: bool) -> None:
        if capture:
            self.settings.allow_app(exe)
        else:
            self.settings.ignore_app(exe)

    def _set_hotkey(self, spec: str) -> None:
        self.settings.hotkey = spec.strip().lower()
        self.settings.save()
        self.listener.use_hotkey(self.settings.hotkey)

    def _note_hotkey(self, label: str) -> None:
        from cliphistory.win32 import parse_hotkey

        parsed = parse_hotkey(self.settings.hotkey)
        wanted = parsed[2] if parsed else ""
        if label and wanted and label.casefold() != wanted.casefold():
            self.popup.hint.configure(text="That shortcut is already in use")

    def _saved_geometry(self) -> tuple | None:
        settings = self.settings
        values = (settings.window_x, settings.window_y, settings.window_width, settings.window_height)
        if any(value is None for value in values):
            return None
        return values

    def _save_geometry(self, x: int, y: int, width: int, height: int) -> None:
        self.settings.window_x = x
        self.settings.window_y = y
        self.settings.window_width = width
        self.settings.window_height = height
        self.settings.save()

    def _refresh_open_lists(self) -> None:
        if self.popup.visible:
            self.popup.set_items(self.store.items)
        self.picker.set_items(self.store.items)

    def _write_clip(self, item: dict) -> bool:
        if item.get("kind") == "image":
            payload = read_image(self.store.root, item.get("file"))
            if not payload:
                print("That screenshot is no longer on disk.", file=sys.stderr)
                return False
            with Image.open(io.BytesIO(payload)) as image:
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

        def _done(pasted: bool) -> None:
            if not pasted:
                print("Copied the clip. The previous window could not be focused.", flush=True)

        self.listener.focus_and_paste(target, callback=_done)

    def _watch_system_theme(self) -> None:
        """Legacy periodic check kept only as a fallback for the first 5 seconds
        after launch, in case WM_SETTINGCHANGE was missed during startup.
        After that the event-driven path (theme-changed event from win32) takes over."""
        if self._closing:
            return
        try:
            look = system_look()
            if windows_theme_changed(self.settings.theme, self._system_look, look):
                self._apply_theme_change(look)
        except Exception:
            pass
        # Only run once at startup; after that rely on WM_SETTINGCHANGE.

    def _on_theme_changed(self) -> None:
        """Called when WM_SETTINGCHANGE is received from the Win32 thread."""
        if self._closing:
            return
        try:
            look = system_look()
            if windows_theme_changed(self.settings.theme, self._system_look, look):
                self._apply_theme_change(look)
        except Exception:
            pass

    def _apply_theme_change(self, look) -> None:
        previous = design.colors()
        install("windows")
        self.popup.retheme(previous)
        self.picker.retheme(previous)
        self._apply_appearance()
        self._system_look = look

    def _apply_appearance(self) -> None:
        mode = "light" if design.IS_LIGHT else "dark"
        if ctk.get_appearance_mode().lower() != mode:
            ctk.set_appearance_mode(mode)

    def _set_theme(self, choice: str, previous: dict | None = None) -> None:
        if previous is None:
            previous = design.colors()
        self.settings.theme = choice
        self.settings.save()
        install(choice)
        self.popup.retheme(previous)
        self.picker.retheme(previous)
        self._apply_appearance()
        self._system_look = system_look()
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
        self._finish_undo(discard=True)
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


def _describe(payload):
    if isinstance(payload, str):
        return "text", payload, None, None, None
    if not isinstance(payload, dict):
        return None, None, None, None, None
    source = payload.get("source") if isinstance(payload.get("source"), str) else None
    exe = payload.get("exe") if isinstance(payload.get("exe"), str) else None
    if payload.get("kind") == "image" and isinstance(payload.get("png"), (bytes, bytearray)):
        return "image", None, payload, source, exe
    if isinstance(payload.get("text"), str):
        return "text", payload.get("text"), None, source, exe
    return None, None, None, None, None
