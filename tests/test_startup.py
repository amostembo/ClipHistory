import tempfile
import unittest
from pathlib import Path

from cliphistory.startup import _powershell, apply_startup, launch_target


class StartupTests(unittest.TestCase):
    def test_launch_target_runs_in_the_background(self):
        _target, arguments, workdir = launch_target()
        self.assertIn("--background", arguments)
        self.assertTrue(Path(workdir).exists())
        self.assertTrue(_powershell().lower().endswith("powershell.exe"))

    def test_shortcut_can_be_created_and_removed(self):
        with tempfile.TemporaryDirectory() as folder:
            shortcut = Path(folder) / "ClipHistory.lnk"
            apply_startup(True, shortcut)
            self.assertTrue(shortcut.exists())
            self.assertGreater(shortcut.stat().st_size, 0)
            apply_startup(False, shortcut)
            self.assertFalse(shortcut.exists())


if __name__ == "__main__":
    unittest.main()
