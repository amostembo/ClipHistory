import tempfile
import unittest
from pathlib import Path

import customtkinter as ctk

from cliphistory import design
from cliphistory.settings import Settings
from cliphistory.theme import accent_from_dword, install, resolved, windows_theme_changed
from cliphistory.ui import HistoryPopup, _toggle_bitmap


def _color(value) -> str:
    if isinstance(value, (tuple, list)) and value:
        value = value[0]
    return str(value).lower()


def _label_text(widget, text):
    try:
        if widget.cget("text") == text:
            return widget
    except Exception:
        pass
    for child in widget.winfo_children():
        found = _label_text(child, text)
        if found is not None:
            return found
    return None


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

    def test_switching_theme_keeps_the_same_window(self):
        root = ctk.CTk()
        root.withdraw()
        try:
            popup = HistoryPopup(root, on_paste=lambda _item: None)
            stage = popup.stage
            previous = design.colors()
            install("light")
            popup.retheme(previous)
            self.assertIs(popup.stage, stage)
            self.assertEqual(popup.theme_menu.cget("corner_radius"), 16)
            self.assertEqual(popup.theme_menu.get(), "Windows")
        finally:
            root.destroy()
            design._icons.clear()

    def test_light_page_keeps_its_own_color(self):
        install("dark")
        root = ctk.CTk()
        root.withdraw()
        try:
            popup = HistoryPopup(root, on_paste=lambda _item: None, theme="dark", listed_apps=["keepass.exe"])
            previous = design.colors()
            install("light")
            popup.retheme(previous)
            canvas = popup._settings_body._parent_canvas
            self.assertEqual(str(canvas.cget("bg")).lower(), design.PANEL.lower())
            self.assertNotEqual(design.PANEL.lower(), design.TEXT.lower())
            apps = _label_text(popup._settings_body, "Apps")
            self.assertIsNotNone(apps)
            self.assertEqual(_color(apps.cget("text_color")), design.TEXT.lower())
            self.assertEqual(_color(apps.cget("bg_color")), design.PANEL.lower())
            back = popup.settings_page.winfo_children()[0].winfo_children()[0]
            self.assertEqual(_color(back.cget("fg_color")), design.COPY.lower())
        finally:
            root.destroy()
            design._icons.clear()

    def test_windows_theme_updates_only_while_following_windows(self):
        self.assertFalse(windows_theme_changed("light", ("dark", "#112233"), ("light", "#112233")))
        self.assertTrue(windows_theme_changed("windows", ("dark", "#112233"), ("light", "#112233")))
        self.assertTrue(windows_theme_changed("windows", ("dark", "#112233"), ("dark", "#445566")))
        self.assertFalse(windows_theme_changed("windows", ("dark", "#112233"), ("dark", "#112233")))

    def test_switch_corners_match_the_page(self):
        install("dark")
        image = _toggle_bitmap(0, 4)
        corner = image.getpixel((0, 0))
        self.assertEqual("#{:02x}{:02x}{:02x}".format(*corner[:3]), design.PANEL.lower())
        middle = image.getpixel((image.width // 2, image.height // 2))
        self.assertNotEqual("#{:02x}{:02x}{:02x}".format(*middle[:3]), design.PANEL.lower())
