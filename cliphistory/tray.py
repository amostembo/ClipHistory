"""System tray icon and menu."""

from __future__ import annotations

import pystray
from PIL import Image, ImageDraw

from cliphistory.design import glyph_image


def make_icon() -> Image.Image:
    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    ImageDraw.Draw(image).rounded_rectangle((4, 4, 60, 60), radius=16, fill=(44, 44, 44, 255))
    glyph = glyph_image("clipboard", 36, "#F3F3F3")
    image.paste(glyph, (14, 14), glyph)
    return image


class TrayIcon:
    def __init__(self, on_show, on_toggle_pause, on_clear, on_quit, is_paused):
        self._is_paused = is_paused
        self._stopped = False
        menu = pystray.Menu(
            pystray.MenuItem("Show history", self._wrap(on_show), default=True),
            pystray.MenuItem(
                "Pause capturing",
                self._wrap(on_toggle_pause),
                checked=lambda *_args: self._is_paused(),
            ),
            pystray.MenuItem("Clear history", self._wrap(on_clear)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", self._wrap(on_quit)),
        )
        self.icon = pystray.Icon("cliphistory", make_icon(), "ClipHistory", menu)

    def start(self) -> None:
        self.icon.run_detached()

    def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        try:
            self.icon.stop()
        except Exception:
            pass

    def set_title(self, title: str) -> None:
        self.icon.title = title

    @staticmethod
    def _wrap(callback):
        def inner(*_args):
            callback()

        return inner
