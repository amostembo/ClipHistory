import unittest

from cliphistory.sounds import DUPLICATE, HEAVY, LIGHT, SOUNDS, clip_sound, is_heavy_image, is_heavy_text


class SoundTests(unittest.TestCase):
    def test_small_copy_is_a_light_click(self):
        self.assertEqual(clip_sound("new", heavy=False), LIGHT)

    def test_long_text_and_images_are_heavy(self):
        self.assertTrue(is_heavy_text("a" * 500))
        self.assertFalse(is_heavy_text("short note"))
        self.assertEqual(clip_sound("new", heavy=True), HEAVY)
        self.assertTrue(is_heavy_image(b"x" * 100_000))
        self.assertFalse(is_heavy_image(b"x" * 1000))

    def test_repeat_has_its_own_sound(self):
        self.assertEqual(clip_sound("duplicate", heavy=True), DUPLICATE)
        self.assertIsNone(clip_sound("ignored", heavy=False))

    def test_sound_bytes_are_wavs(self):
        for name, payload in SOUNDS.items():
            self.assertTrue(payload.startswith(b"RIFF"), name)
            self.assertIn(b"WAVE", payload[:16])


if __name__ == "__main__":
    unittest.main()
