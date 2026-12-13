import tempfile
import time
import unittest
from pathlib import Path

import customtkinter as ctk
from PIL import ImageGrab

from cliphistory.design import clip_subtitle
from cliphistory.ui import HistoryPopup, POPUP_HEIGHT, POPUP_WIDTH, preview_line


class PopupTests(unittest.TestCase):
    def test_preview_and_selection(self):
        self.assertEqual(preview_line("  hello   world  "), "hello world")
        self.assertTrue(preview_line("first\nsecond").endswith("…"))
        created = time.mktime((2026, 12, 13, 16, 19, 0, 0, 0, -1))
        text_line = clip_subtitle({"kind": "text", "text": "hello", "created": created})
        self.assertTrue(text_line.startswith("Text · Copied 4:19 PM"))
        url_line = clip_subtitle(
            {"kind": "text", "text": "https://en.wikipedia.org/wiki/Mac_OS_X_Tiger", "created": created}
        )
        self.assertEqual(url_line, "URL · en.wikipedia.org · Copied 4:19 PM")
        sourced = clip_subtitle({"kind": "text", "text": "hello", "created": created, "source": "Chrome", "pinned": True})
        self.assertEqual(sourced, "Text · Pinned · Chrome · Copied 4:19 PM")

        chosen: list[dict] = []
        root = ctk.CTk()
        root.withdraw()
        popup = HistoryPopup(root, on_paste=chosen.append)
        now = time.time()
        try:
            popup.show(
                [
                    {"kind": "text", "text": "alpha clip", "created": now, "bytes": 10},
                    {"kind": "text", "text": "beta clip\nmore", "created": now - 120, "bytes": 14},
                ]
            )
            popup.set_shortcut("Ctrl+Alt+V")
            deadline = time.time() + 0.7
            while time.time() < deadline:
                root.update()
                time.sleep(0.02)
            self.assertTrue(popup.visible)
            self.assertEqual(popup.hint.cget("text").startswith("Ctrl+Alt+V"), True)
            popup.search.insert(0, "beta")
            popup._rebuild()
            self.assertEqual([item["text"] for item in popup._filtered], ["beta clip\nmore"])
            popup._copy_index(0)
            self.assertTrue(popup.visible)
            self.assertEqual(popup.hint.cget("text"), "Copied")
            popup._activate()
            self.assertEqual(chosen[0]["text"], "beta clip\nmore")
            self._save_screenshot(root)
            popup.hide()
            root.update()
        finally:
            root.destroy()

    def _save_screenshot(self, root: ctk.CTk) -> None:
        root.update()
        left = root.winfo_rootx()
        top = root.winfo_rooty()
        image = ImageGrab.grab(bbox=(left, top, left + POPUP_WIDTH, top + POPUP_HEIGHT))
        folder = Path(tempfile.gettempdir())
        image.save(folder / "cliphistory-popup.png")


if __name__ == "__main__":
    unittest.main()
