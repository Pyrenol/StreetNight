"""Light / Dark / System theme detection, persistence, and ttk styling."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tkinter as tk
from tkinter import ttk

from streetnight.config import get_app_data_dir

THEME_MODES: tuple[str, ...] = ("system", "light", "dark")

_SETTINGS_FILE = "settings.json"

LIGHT_PALETTE = {
    "bg": "#f3f3f3",
    "surface": "#ffffff",
    "fg": "#1a1a1a",
    "muted_fg": "#666666",
    "accent": "#0067c0",
    "accent_fg": "#ffffff",
    "border": "#d0d0d0",
    "entry_bg": "#ffffff",
    "log_bg": "#1e1e1e",
    "log_fg": "#d4d4d4",
    "warn_bg": "#fff4ce",
    "warn_fg": "#664d03",
    "select_bg": "#cde6f7",
    "select_fg": "#1a1a1a",
}

DARK_PALETTE = {
    "bg": "#1e1e1e",
    "surface": "#252526",
    "fg": "#e6e6e6",
    "muted_fg": "#a0a0a0",
    "accent": "#3794ff",
    "accent_fg": "#ffffff",
    "border": "#3c3c3c",
    "entry_bg": "#2d2d30",
    "log_bg": "#141414",
    "log_fg": "#d4d4d4",
    "warn_bg": "#3d3012",
    "warn_fg": "#f5d061",
    "select_bg": "#094771",
    "select_fg": "#ffffff",
}


def _settings_path() -> str:
    return os.path.join(get_app_data_dir(), _SETTINGS_FILE)


def load_ui_settings() -> dict:
    """Load persisted UI settings (e.g. theme_mode)."""
    path = _settings_path()
    if not os.path.isfile(path):
        return {"theme_mode": "system"}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {"theme_mode": "system"}
        return data
    except Exception:
        return {"theme_mode": "system"}


def save_ui_settings(data: dict) -> None:
    """Persist UI settings to the StreetNight app-data folder."""
    path = _settings_path()
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except OSError:
        pass


def detect_system_dark_mode() -> bool:
    """Return True if the OS appears to be using dark mode."""
    if sys.platform == "win32":
        try:
            import winreg
            key_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
                value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                return value == 0
        except Exception:
            return False

    if sys.platform == "darwin":
        try:
            res = subprocess.run(
                ["defaults", "read", "-g", "AppleInterfaceStyle"],
                capture_output=True,
                text=True,
                timeout=1.5,
            )
            return "dark" in res.stdout.strip().lower()
        except Exception:
            return False

    # Linux (GNOME / freedesktop)
    try:
        res = subprocess.run(
            ["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"],
            capture_output=True,
            text=True,
            timeout=1.5,
        )
        return "dark" in res.stdout.strip().lower()
    except Exception:
        return False


def resolve_palette(mode: str) -> tuple[str, dict[str, str]]:
    """Resolve 'system' / 'light' / 'dark' to (effective_name, palette_dict)."""
    m = mode.strip().lower()
    if m == "dark":
        return "dark", DARK_PALETTE
    if m == "light":
        return "light", LIGHT_PALETTE
    is_dark = detect_system_dark_mode()
    return ("dark", DARK_PALETTE) if is_dark else ("light", LIGHT_PALETTE)


def apply_ttk_theme(root: tk.Tk, mode: str) -> tuple[str, dict[str, str]]:
    """Apply the resolved Light/Dark palette to root and ttk widgets."""
    effective_name, p = resolve_palette(mode)
    style = ttk.Style(root)

    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    root.configure(bg=p["bg"])

    style.configure(".", background=p["bg"], foreground=p["fg"], fieldbackground=p["entry_bg"])
    style.configure("TFrame", background=p["bg"])
    style.configure("TLabel", background=p["bg"], foreground=p["fg"])
    style.configure("Muted.TLabel", background=p["bg"], foreground=p["muted_fg"])
    style.configure("TLabelframe", background=p["bg"], bordercolor=p["border"])
    style.configure("TLabelframe.Label", background=p["bg"], foreground=p["fg"])
    style.configure("TPanedwindow", background=p["bg"])

    style.configure(
        "TButton",
        background=p["surface"],
        foreground=p["fg"],
        bordercolor=p["border"],
        focusthickness=1,
        padding=(8, 4),
    )
    style.map(
        "TButton",
        background=[("active", p["select_bg"]), ("disabled", p["bg"])],
        foreground=[("disabled", p["muted_fg"])],
    )

    style.configure(
        "TRadiobutton",
        background=p["bg"],
        foreground=p["fg"],
    )
    style.map("TRadiobutton", background=[("active", p["bg"])])

    style.configure("TCheckbutton", background=p["bg"], foreground=p["fg"])
    style.map("TCheckbutton", background=[("active", p["bg"])])

    style.configure("TEntry", fieldbackground=p["entry_bg"], foreground=p["fg"], bordercolor=p["border"])
    style.configure("TSpinbox", fieldbackground=p["entry_bg"], foreground=p["fg"], bordercolor=p["border"])
    style.configure("TCombobox", fieldbackground=p["entry_bg"], foreground=p["fg"], bordercolor=p["border"])
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", p["entry_bg"])],
        foreground=[("readonly", p["fg"])],
        selectbackground=[("readonly", p["select_bg"])],
        selectforeground=[("readonly", p["select_fg"])],
    )

    style.configure("TNotebook", background=p["bg"], bordercolor=p["border"])
    style.configure("TNotebook.Tab", background=p["surface"], foreground=p["fg"], padding=(10, 4))
    style.map(
        "TNotebook.Tab",
        background=[("selected", p["bg"]), ("active", p["select_bg"])],
        foreground=[("selected", p["fg"])],
    )

    style.configure("TScale", background=p["bg"], troughcolor=p["border"])
    style.configure("TScrollbar", background=p["surface"], troughcolor=p["bg"], bordercolor=p["border"])
    style.configure("Horizontal.TProgressbar", background=p["accent"], troughcolor=p["border"])

    apply_windows_titlebar_theme(root, effective_name == "dark")
    
    return effective_name, p

def apply_windows_titlebar_theme(root: tk.Tk, is_dark: bool) -> None:
    """Enable/disable Windows 10/11 immersive dark mode on the native title bar."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        if not hwnd:
            hwnd = root.winfo_id()

        value = ctypes.c_int(1 if is_dark else 0)
        # Attribute 20 on Windows 11 / newer Win10; fallback to 19 on older Win10
        res = ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 20, ctypes.byref(value), ctypes.sizeof(value)
        )
        if res != 0:
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, 19, ctypes.byref(value), ctypes.sizeof(value)
            )

        # Force DWM to redraw the non-client title bar immediately
        SWP_FLAGS = 0x0001 | 0x0002 | 0x0004 | 0x0020  # NOSIZE | NOMOVE | NOZORDER | FRAMECHANGED
        ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, SWP_FLAGS)
    except Exception:
        pass