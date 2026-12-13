"""Launch ClipHistory. Opening it again shows the window that is already running."""

from __future__ import annotations

import sys

from cliphistory.app import run
from cliphistory.win32 import SingleInstance, signal_running_instance


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    background = "--background" in args
    lock = SingleInstance()
    if not lock.acquire():
        signal_running_instance()
        print("ClipHistory is already running.")
        return 0
    try:
        return run(background=background)
    finally:
        lock.release()


if __name__ == "__main__":
    sys.exit(main())
