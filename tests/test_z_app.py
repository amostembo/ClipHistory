import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path

from cliphistory.win32 import read_clipboard_text, write_clipboard_text

ROOT = Path(__file__).resolve().parents[1]
CREATE_NO_WINDOW = 0x08000000


class AppSmokeTests(unittest.TestCase):
    def setUp(self):
        self.previous = read_clipboard_text()
        self.temporary = tempfile.TemporaryDirectory()
        self.history_path = Path(self.temporary.name) / "history.json"
        self.output: list[str] = []
        env = os.environ.copy()
        env["CLIPHISTORY_PATH"] = str(self.history_path)
        env["PYTHONUNBUFFERED"] = "1"
        self.process = subprocess.Popen(
            [sys.executable, "-m", "cliphistory"],
            cwd=ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=CREATE_NO_WINDOW,
        )
        self.reader = threading.Thread(target=self._read_output, daemon=True)
        self.reader.start()

    def tearDown(self):
        self._stop(self.process)
        self.reader.join(timeout=2)
        if self.process.stdout is not None:
            self.process.stdout.close()
        if self.previous is not None:
            write_clipboard_text(self.previous)
        self.temporary.cleanup()

    def _read_output(self) -> None:
        assert self.process.stdout is not None
        for line in self.process.stdout:
            self.output.append(line)

    def test_running_app_records_two_clips(self):
        self._wait_until_running(self.process)
        first = f"cliphistory-one-{uuid.uuid4().hex}"
        second = f"cliphistory-two-{uuid.uuid4().hex}"
        self.assertTrue(write_clipboard_text(first))
        self._wait_for_clip(first)
        self.assertTrue(write_clipboard_text(second))
        items = self._wait_for_clip(second)
        texts = [item["text"] for item in items]
        self.assertEqual(texts[0], second)
        self.assertIn(first, texts)

    def test_second_instance_exits(self):
        self._wait_until_running(self.process)
        env = os.environ.copy()
        env["CLIPHISTORY_PATH"] = str(Path(self.temporary.name) / "other.json")
        env["PYTHONUNBUFFERED"] = "1"
        other = subprocess.Popen(
            [sys.executable, "-m", "cliphistory"],
            cwd=ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=CREATE_NO_WINDOW,
        )
        try:
            output, _ = other.communicate(timeout=15)
        except subprocess.TimeoutExpired:
            other.kill()
            output, _ = other.communicate()
            self.fail(f"second instance did not exit\n{output}")
        self.assertEqual(other.returncode, 0, output)
        self.assertIn("already running", output)
        self.assertIsNone(self.process.poll())

    def _wait_until_running(self, process: subprocess.Popen) -> None:
        deadline = time.time() + 20
        while time.time() < deadline:
            if process.poll() is not None:
                self.fail(f"app exited {process.returncode}\n{self._log()}")
            if "ClipHistory is running" in self._log():
                return
            time.sleep(0.1)
        self.fail(f"app did not report ready\n{self._log()}")

    def _wait_for_clip(self, text: str) -> list[dict]:
        deadline = time.time() + 8
        while time.time() < deadline:
            if self.process.poll() is not None:
                self.fail(f"app exited {self.process.returncode}\n{self._log()}")
            if self.history_path.exists():
                items = json.loads(self.history_path.read_text(encoding="utf-8")).get("items", [])
                if any(item.get("text") == text for item in items):
                    return items
            time.sleep(0.1)
        self.fail(f"history never stored {text!r}\n{self._log()}")

    def _log(self) -> str:
        return "".join(self.output)

    @staticmethod
    def _stop(process: subprocess.Popen) -> None:
        if process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
