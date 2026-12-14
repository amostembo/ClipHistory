import time
import types
import unittest

import customtkinter as ctk

from cliphistory import design
from cliphistory.picker import QuickPicker
from cliphistory.theme import install


def _pump(root: ctk.CTk, seconds: float = 0.2) -> None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        root.update()
        time.sleep(0.01)


def _label_texts(widget) -> list[str]:
    texts = []
    try:
        text = widget.cget("text")
        if text:
            texts.append(text)
    except Exception:
        pass
    for child in widget.winfo_children():
        texts.extend(_label_texts(child))
    return texts


class QuickPickerTests(unittest.TestCase):
    def tearDown(self) -> None:
        install("dark")
        design._icons.clear()

    def test_search_is_on_top_without_heading_and_filters(self):
        install("dark")
        pasted: list[dict] = []
        opened_more: list[bool] = []
        root = ctk.CTk()
        root.withdraw()
        picker = QuickPicker(root, on_paste=pasted.append, on_more=lambda: opened_more.append(True))
        now = time.time()
        items = [
            {"kind": "text", "text": "alpha clip", "source": "Notepad", "created": now},
            {"kind": "text", "text": "beta report", "source": "Chrome", "created": now - 10},
            {"kind": "text", "text": "gamma beta note", "source": "VS Code", "created": now - 20},
        ]
        try:
            picker.show(items)
            _pump(root, 0.25)
            self.assertTrue(picker.visible)
            self.assertEqual(len(picker._filtered), 3)
            self.assertIs(root.focus_get(), picker.search._entry)

            # Search bar sits directly at the top with no heading above it.
            self.assertLessEqual(picker._header.winfo_y(), 8)
            self.assertLess(picker._header.winfo_rooty(), picker._list.winfo_rooty())
            self.assertTrue(picker._placeholder.winfo_ismapped())
            self.assertGreater(picker.search.winfo_width(), 340)
            self.assertIsNotNone(picker._more_button)
            self.assertTrue(picker._more_button.winfo_ismapped())
            self.assertFalse(picker._clear_button.winfo_ismapped())

            # Typing hides the placeholder, shows the clear button, and filters results.
            picker.search.insert(0, "beta")
            root.update()
            self.assertFalse(picker._placeholder.winfo_ismapped())
            self.assertTrue(picker._clear_button.winfo_ismapped())
            self.assertFalse(picker._more_button.winfo_ismapped())
            self.assertEqual([item["text"] for item in picker._filtered], ["beta report", "gamma beta note"])

            # Down/Return paste the filtered item.
            picker._on_key(types.SimpleNamespace(keysym="Down"))
            self.assertEqual(picker._selected, 1)
            picker._on_key(types.SimpleNamespace(keysym="Return"))
            self.assertEqual(len(pasted), 1)
            self.assertEqual(pasted[0]["text"], "gamma beta note")

            # Live updates keep the active filter.
            picker.set_items(
                [
                    {"kind": "text", "text": "delta beta", "source": "Terminal", "created": now + 5},
                    *items,
                ]
            )
            self.assertEqual(
                [item["text"] for item in picker._filtered],
                ["delta beta", "beta report", "gamma beta note"],
            )

            # Non-matching query displays "No matches".
            picker.search.delete(0, "end")
            picker.search.insert(0, "no-such-clip")
            self.assertEqual(picker._filtered, [])
            self.assertIn("No matches", _label_texts(picker._list))

            # Clearing restores all clips, brings back "Clipboard" placeholder and more button.
            picker._clear_query()
            root.update()
            self.assertEqual(len(picker._filtered), 4)
            self.assertTrue(picker._placeholder.winfo_ismapped())
            self.assertFalse(picker._clear_button.winfo_ismapped())
            self.assertTrue(picker._more_button.winfo_ismapped())

            # More button triggers on_more callback.
            picker._open_more()
            self.assertEqual(opened_more, [True])

            # Escape hides the picker, and re-opening clears any prior query.
            picker.search.insert(0, "alpha")
            self.assertEqual(len(picker._filtered), 1)
            picker._on_key(types.SimpleNamespace(keysym="Escape"))
            self.assertFalse(picker.visible)

            picker.show(items)
            _pump(root, 0.1)
            self.assertEqual(picker.search.get(), "")
            self.assertEqual(len(picker._filtered), 3)

            # Empty list shows "Nothing copied yet", and image clips match by screenshot/source.
            picker.set_items([])
            self.assertIn("Nothing copied yet", _label_texts(picker._list))
            picker.set_items([{"kind": "image", "width": 100, "height": 50, "source": "Snipping Tool", "created": now}])
            picker.search.insert(0, "screenshot")
            self.assertEqual(len(picker._filtered), 1)
            picker.hide()
        finally:
            root.destroy()

    def test_large_history_and_arrow_navigation(self):
        install("dark")
        root = ctk.CTk()
        root.withdraw()
        picker = QuickPicker(root, on_paste=lambda _item: None)
        items = [{"kind": "text", "text": f"clip {i}", "created": time.time() - i} for i in range(50)]
        try:
            picker.show(items)
            self.assertEqual(len(picker._rows), 50)
            self.assertGreater(picker.search.winfo_width(), 340)
            picker._move(25)
            self.assertEqual(picker._selected, 25)
            picker.search.insert(0, "clip 1")
            self.assertEqual(len(picker._rows), 11)
            picker.hide()
        finally:
            root.destroy()

    def test_retheme_updates_top_search_bar(self):
        install("dark")
        root = ctk.CTk()
        root.withdraw()
        picker = QuickPicker(root, on_paste=lambda _item: None, on_more=lambda: None)
        try:
            picker.show([{"kind": "text", "text": "hello", "created": time.time()}])
            _pump(root, 0.1)
            previous = design.colors()
            install("light")
            picker.retheme(previous)
            root.update()
            self.assertEqual(str(picker._header.cget("fg_color")).lower(), design.PANEL.lower())
            self.assertEqual(str(picker.search.cget("fg_color")).lower(), design.PANEL.lower())
            self.assertEqual(str(picker.search.cget("text_color")).lower(), design.TEXT.lower())
            self.assertEqual(str(picker._placeholder.cget("text_color")).lower(), design.MUTED.lower())
            picker.hide()
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
