import queue
import threading
import time
import tkinter as tk
import unittest
import uuid

from cliphistory.win32 import (
    ClipboardListener,
    foreground_hwnd,
    read_clipboard_text,
    related_hwnds,
    write_clipboard_text,
)


class ClipboardWin32Tests(unittest.TestCase):
    def setUp(self):
        self.previous = read_clipboard_text()
        self.events: queue.Queue = queue.Queue()
        self.listener = ClipboardListener(self.events)
        self.listener.start()
        self.assertIsNone(self.listener.error, self.listener.error)
        self.assertTrue(self.listener.hotkey_ok)

    def tearDown(self):
        self.listener.stop()
        if self.previous is not None:
            write_clipboard_text(self.previous)

    def test_clipboard_round_trip(self):
        token = f"cliphistory-roundtrip-{uuid.uuid4().hex}-café"
        self.assertTrue(write_clipboard_text(token))
        self.assertEqual(read_clipboard_text(), token)

    def test_listener_ignores_own_writes(self):
        own = f"cliphistory-own-{uuid.uuid4().hex}"
        other = f"cliphistory-other-{uuid.uuid4().hex}"
        self.assertTrue(self.listener.write_text(own))
        time.sleep(0.35)
        self.assertNotIn(own, [_clip_text(payload) for kind, payload in self._drain() if kind == "clipboard"])
        self.assertTrue(write_clipboard_text(other))
        self.assertEqual(self._wait_for_text(other), other)

    def test_focus_and_paste_into_text_widget(self):
        token = f"cliphistory-paste-{uuid.uuid4().hex}"
        root = tk.Tk()
        root.title("ClipHistory paste test")
        root.geometry("360x140+80+80")
        widget = tk.Text(root, height=4)
        widget.pack(fill="both", expand=True)
        try:
            root.deiconify()
            root.lift()
            root.focus_force()
            widget.focus_set()
            root.update()
            hwnds = related_hwnds(root.winfo_id())
            foreground = foreground_hwnd()
            self.assertIn(foreground, hwnds, f"foreground {foreground} not in {hwnds}")
            self.assertTrue(self.listener.write_text(token))
            result: dict[str, bool] = {}

            def worker():
                result["ok"] = self.listener.focus_and_paste(foreground)

            thread = threading.Thread(target=worker)
            thread.start()
            deadline = time.time() + 4
            while thread.is_alive() and time.time() < deadline:
                root.update()
                time.sleep(0.01)
            thread.join(timeout=2)
            root.update()
            pasted = widget.get("1.0", "end").strip()
            self.assertTrue(result.get("ok"), "could not focus the text window")
            self.assertEqual(pasted, token)
        finally:
            root.destroy()

    def _drain(self) -> list[tuple]:
        found = []
        while True:
            try:
                found.append(self.events.get_nowait())
            except queue.Empty:
                return found

    def _wait_for_text(self, text: str) -> str:
        deadline = time.time() + 3
        while time.time() < deadline:
            try:
                kind, payload = self.events.get(timeout=0.2)
            except queue.Empty:
                continue
            if kind == "clipboard" and _clip_text(payload) == text:
                return text
        self.fail(f"clipboard listener did not report {text!r}")


def _clip_text(payload):
    if isinstance(payload, str):
        return payload
    if isinstance(payload, dict):
        return payload.get("text")
    return None


if __name__ == "__main__":
    unittest.main()
