"""Register ClipHistory to start with Windows, hidden in the tray."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

CREATE_NO_WINDOW = 0x08000000


def startup_shortcut() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Microsoft/Windows/Start Menu/Programs/Startup/ClipHistory.lnk"


def launch_target() -> tuple[str, str, str]:
    """Return the shortcut target, arguments, and working directory."""

    if getattr(sys, "frozen", False):
        executable = Path(sys.executable)
        return str(executable), "--background", str(executable.parent)
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.exists():
        pythonw = Path(sys.executable)
    workdir = str(Path(__file__).resolve().parents[1])
    return str(pythonw), "-m cliphistory --background", workdir


def apply_startup(enabled: bool, shortcut: Path | None = None) -> None:
    destination = shortcut if shortcut is not None else startup_shortcut()
    if not enabled:
        destination.unlink(missing_ok=True)
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    target, arguments, workdir = launch_target()
    script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$shortcut = $shell.CreateShortcut({_ps_quote(str(destination))})",
            f"$shortcut.TargetPath = {_ps_quote(target)}",
            f"$shortcut.Arguments = {_ps_quote(arguments)}",
            f"$shortcut.WorkingDirectory = {_ps_quote(workdir)}",
            "$shortcut.WindowStyle = 7",
            "$shortcut.Description = 'ClipHistory clipboard manager'",
            "$shortcut.Save()",
        ]
    )
    completed = subprocess.run(
        [_powershell(), "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        creationflags=CREATE_NO_WINDOW,
        check=False,
    )
    if completed.returncode != 0 or not destination.exists():
        detail = (completed.stderr or completed.stdout or "").strip()
        raise OSError(detail or "Could not create the startup shortcut")


def _powershell() -> str:
    system = os.environ.get("SystemRoot", r"C:\Windows")
    candidate = Path(system) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if candidate.is_file():
        return str(candidate)
    return "powershell"


def _ps_quote(value: str) -> str:
    if any(character in value for character in ("\n", "\r", "\x00")):
        raise OSError("The startup path is not usable")
    return "'" + value.replace("'", "''") + "'"
