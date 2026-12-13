import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from cliphistory.protect import SEAL
from cliphistory.settings import Settings
from cliphistory.store import (
    DUPLICATE,
    IGNORED,
    MAX_CLIP_BYTES,
    MAX_HISTORY_BYTES,
    MAX_ITEMS,
    NEW,
    ClipStore,
    default_path,
    read_image,
)
from cliphistory.win32 import parse_hotkey


class ClipStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.path = Path(self.temporary.name) / "history.json"
        self.clock = iter(range(1, 1000))
        self.store = ClipStore(self.path, clock=lambda: next(self.clock))

    def tearDown(self):
        self.temporary.cleanup()

    def test_dedupe_moves_existing_clip_to_the_top(self):
        self.assertEqual(self.store.add("a"), NEW)
        self.store.add("b")
        self.store.add("c")
        self.assertEqual(self.store.add("a"), DUPLICATE)
        self.assertEqual([item["text"] for item in self.store.items], ["a", "c", "b"])
        self.assertEqual(self.store.items[0]["created"], 4)
        self.assertEqual(self.store.add("a"), DUPLICATE)
        self.assertEqual(len(self.store.items), 3)
        self.assertEqual(self.store.items[0]["created"], 4)

    def test_fifty_first_clip_drops_the_oldest(self):
        for index in range(MAX_ITEMS + 1):
            self.store.add(f"clip-{index}")
        texts = [item["text"] for item in self.store.items]
        self.assertEqual(len(texts), MAX_ITEMS)
        self.assertEqual(texts[0], f"clip-{MAX_ITEMS}")
        self.assertNotIn("clip-0", texts)
        self.assertIn("clip-1", texts)

    def test_blank_text_is_rejected(self):
        for value in ("", "   ", "\n\t", None):
            self.assertEqual(self.store.add(value), IGNORED)
        self.assertEqual(self.store.items, [])
        self.assertFalse(self.path.exists())

    def test_oversized_text_is_rejected(self):
        self.assertEqual(self.store.add("x" * (MAX_CLIP_BYTES + 1)), IGNORED)
        self.assertEqual(self.store.items, [])
        self.assertEqual(self.store.add("x" * MAX_CLIP_BYTES), NEW)
        self.assertEqual(len(self.store.items), 1)

    def test_json_round_trip(self):
        self.store.add("hello")
        self.store.add("café\nnext line")
        reloaded = ClipStore(self.path)
        self.assertEqual(reloaded.items, self.store.items)
        self.assertEqual(reloaded.items[0]["text"], "café\nnext line")

    def test_clear_removes_saved_items(self):
        self.store.add("keep")
        self.store.clear()
        self.assertEqual(ClipStore(self.path).items, [])

    def test_choosing_an_older_clip_moves_it_to_the_top(self):
        self.store.add("oldest")
        self.store.add("middle")
        self.store.add("newest")
        chosen = next(item for item in self.store.items if item["text"] == "oldest")
        self.store.promote(chosen)
        self.assertEqual([item["text"] for item in self.store.items], ["oldest", "newest", "middle"])
        self.assertEqual(self.store.items[0]["created"], 4)
        reloaded = ClipStore(self.path)
        self.assertEqual(reloaded.items[0]["text"], "oldest")

    def test_screenshot_is_stored_and_deduped(self):
        image = Image.new("RGB", (24, 12), (12, 80, 200))
        self.assertEqual(self.store.add_image(image), NEW)
        self.assertEqual(self.store.items[0]["kind"], "image")
        self.assertEqual(self.store.items[0]["width"], 24)
        saved = self.store.resolve(self.store.items[0])
        self.assertIsNotNone(saved)
        assert saved is not None
        self.assertTrue(saved.exists())
        self.assertEqual(self.store.add_image(image), DUPLICATE)
        self.assertEqual(len(self.store.items), 1)
        reloaded = ClipStore(self.path)
        self.assertEqual(reloaded.items[0]["hash"], self.store.items[0]["hash"])
        self.assertIsNotNone(reloaded.resolve(reloaded.items[0]))

    def test_pinned_clip_is_kept_when_the_list_fills_up(self):
        self.store.add("keep me")
        self.store.set_pinned(self.store.items[0], True)
        for index in range(MAX_ITEMS):
            self.store.add(f"newer-{index}")
        texts = [item["text"] for item in self.store.items]
        self.assertEqual(len(texts), MAX_ITEMS)
        self.assertIn("keep me", texts)
        self.assertTrue(next(item["pinned"] for item in self.store.items if item["text"] == "keep me"))

    def test_delete_can_be_restored_and_then_forgotten(self):
        self.store.add("one", source="Notepad", exe="notepad.exe")
        self.store.add("two")
        removed, index = self.store.remove(self.store.items[1])
        self.assertEqual(removed["text"], "one")
        self.assertEqual(index, 1)
        self.assertEqual([item["text"] for item in self.store.items], ["two"])
        self.store.restore(removed, index)
        self.assertEqual(self.store.items[1]["source"], "Notepad")
        self.assertEqual(self.store.items[1]["exe"], "notepad.exe")
        reloaded = ClipStore(self.path)
        self.assertEqual(reloaded.items[1]["source"], "Notepad")

    def test_duplicate_keeps_a_pin(self):
        self.store.add("a")
        self.store.set_pinned(self.store.items[0], True)
        self.store.add("b")
        self.assertEqual(self.store.add("a", source="Chrome", exe="chrome.exe"), DUPLICATE)
        self.assertEqual(self.store.items[0]["text"], "a")
        self.assertTrue(self.store.items[0]["pinned"])
        self.assertEqual(self.store.items[0]["source"], "Chrome")

    def test_a_clip_cannot_point_outside_the_history_folder(self):
        secret = Path(self.temporary.name) / "secret.txt"
        secret.write_text("keep", encoding="utf-8")
        self.store.forget({"kind": "image", "file": "../secret.txt", "hash": "ab" * 32})
        self.store.forget({"kind": "image", "file": "images/../../secret.txt", "hash": "cd" * 32})
        self.assertTrue(secret.exists())
        self.assertEqual(secret.read_text(encoding="utf-8"), "keep")
        self.assertIsNone(self.store.resolve({"file": "../secret.txt"}))
        self.assertIsNone(self.store.resolve({"file": "images/../../secret.txt"}))
        self.assertIsNone(read_image(self.store.root, "../secret.txt"))

    def test_history_is_locked_to_this_windows_account(self):
        self.store.add("secret clipboard text")
        raw = self.path.read_bytes()
        self.assertTrue(raw.startswith(SEAL))
        self.assertNotIn(b"secret clipboard text", raw)
        reloaded = ClipStore(self.path)
        self.assertEqual(reloaded.items[0]["text"], "secret clipboard text")

    def test_an_older_plain_history_file_is_locked_on_open(self):
        self.path.write_text(
            json.dumps({"items": [{"kind": "text", "text": "legacy clip", "created": 1, "bytes": 11}]}),
            encoding="utf-8",
        )
        reloaded = ClipStore(self.path)
        self.assertEqual(reloaded.items[0]["text"], "legacy clip")
        raw = self.path.read_bytes()
        self.assertTrue(raw.startswith(SEAL))
        self.assertNotIn(b"legacy clip", raw)

    def test_screenshot_bytes_are_locked(self):
        image = Image.new("RGB", (8, 8), (1, 2, 3))
        self.store.add_image(image)
        saved = self.store.resolve(self.store.items[0])
        assert saved is not None
        self.assertFalse(saved.read_bytes().startswith(b"\x89PNG"))
        opened = read_image(self.store.root, self.store.items[0]["file"])
        assert opened is not None
        self.assertTrue(opened.startswith(b"\x89PNG"))
        with Image.open(io.BytesIO(opened)) as decoded:
            self.assertEqual(decoded.size, (8, 8))

    def test_a_leftover_screenshot_is_locked_on_open(self):
        folder = self.store.root / "images"
        folder.mkdir()
        leftover = folder / ("ab" * 32 + ".png")
        Image.new("RGB", (4, 4), (9, 9, 9)).save(leftover, "PNG")
        ClipStore(self.path)
        self.assertTrue(leftover.read_bytes().startswith(SEAL))
        opened = read_image(self.store.root, f"images/{leftover.name}")
        assert opened is not None
        self.assertTrue(opened.startswith(b"\x89PNG"))

    def test_a_linked_history_file_is_left_alone(self):
        secret = Path(self.temporary.name) / "secret.txt"
        secret.write_text("keep this", encoding="utf-8")
        try:
            self.path.symlink_to(secret)
        except OSError:
            self.skipTest("symlinks are not available")
        store = ClipStore(self.path)
        self.assertEqual(store.items, [])
        store.add("new clip")
        self.assertEqual(secret.read_text(encoding="utf-8"), "keep this")

    def test_an_oversized_history_file_is_left_unread(self):
        self.path.write_bytes(b"{" + b"x" * (MAX_HISTORY_BYTES + 1))
        store = ClipStore(self.path)
        self.assertEqual(store.items, [])
        self.assertGreater(self.path.stat().st_size, MAX_HISTORY_BYTES)

    def test_history_path_stays_in_a_user_folder(self):
        previous = os.environ.get("CLIPHISTORY_PATH")
        try:
            os.environ["CLIPHISTORY_PATH"] = r"C:\Windows\history.json"
            chosen = default_path()
        finally:
            if previous is None:
                os.environ.pop("CLIPHISTORY_PATH", None)
            else:
                os.environ["CLIPHISTORY_PATH"] = previous
        self.assertNotEqual(chosen, Path(r"C:\Windows\history.json"))
        self.assertTrue(chosen.name == "history.json")


class PreferenceTests(unittest.TestCase):
    def test_password_managers_are_skipped_until_the_list_is_saved(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Settings(Path(folder) / "settings.json")
            self.assertTrue(settings.skips("KeePass.exe"))
            self.assertFalse(settings.skips("notepad.exe"))
            settings.ignore_app("notepad.exe")
            reloaded = Settings(Path(folder) / "settings.json")
            self.assertTrue(reloaded.skips("notepad.exe"))
            reloaded.allow_app("NOTEPAD.EXE")
            reloaded.allow_app("KeePass.exe")
            kept = Settings(Path(folder) / "settings.json")
            self.assertFalse(kept.skips("notepad.exe"))
            self.assertFalse(kept.skips("keepass.exe"))
            self.assertTrue(kept.skips("bitwarden.exe"))
            listed = [name.casefold() for name in kept.listed_apps]
            self.assertIn("notepad.exe", listed)
            self.assertIn("keepass.exe", listed)
            kept.ignore_app("notepad.exe")
            self.assertTrue(Settings(Path(folder) / "settings.json").skips("notepad.exe"))
            self.assertIsNone(parse_hotkey("v"))
            self.assertEqual(parse_hotkey("ctrl+shift+v")[2], "Ctrl+Shift+V")


if __name__ == "__main__":
    unittest.main()
