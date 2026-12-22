"""Entry point for launching StreetNight (GUI by default, CLI when arguments are passed)."""

from __future__ import annotations

import multiprocessing
import sys


def _launch_gui() -> None:
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Pyrenol.StreetNight.1")
        except Exception:
            pass

    import tkinter as tk
    from streetnight.ui.app import StreetNightApp

    root = tk.Tk()
    StreetNightApp(root)
    root.mainloop()


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else list(argv)
    if args:
        from streetnight.cli import run_cli
        return run_cli(args)

    _launch_gui()
    return 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())