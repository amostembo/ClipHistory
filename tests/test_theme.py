import tempfile
import unittest
from pathlib import Path

from cliphistory import design
from cliphistory.settings import Settings
from cliphistory.theme import accent_from_dword, install, resolved
from cliphistory.ui import _toggle_bitmap


class ThemeTests(unittest.TestCase):
    def tearDown(self) -> None:
        install("dark")

    def test_windows_accent_bytes_are_read_in_order(self):
        self.assertEqual(accent_from_dword(0xFFC08010), "#1080c0")
        self.assertEqual(accent_from_dword(-4161520), "#1080c0")

    def test_light_and_dark_are_explicit_choices(self):
        self.assertEqual(resolved("light"), "light")
        self.assertEqual(resolved("dark"), "dark")

    def test_theme_choice_is_saved(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            settings = Settings(path)
            settings.theme = "light"
            settings.save()
            self.assertEqual(Settings(path).theme, "light")
            path.write_text(path.read_text(encoding="utf-8").replace('"light"', '"nope"'), encoding="utf-8")
            self.assertEqual(Settings(path).theme, "windows")

    def test_switch_corners_match_the_page(self):
        install("dark")
        image = _toggle_bitmap(0, 4)
        corner = image.getpixel((0, 0))
        self.assertEqual("#{:02x}{:02x}{:02x}".format(*corner[:3]), design.PANEL.lower())
        middle = image.getpixel((image.width // 2, image.height // 2))
        self.assertNotEqual("#{:02x}{:02x}{:02x}".format(*middle[:3]), design.PANEL.lower())
