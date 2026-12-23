"""Main Tkinter application window for StreetNight."""

from __future__ import annotations

import multiprocessing
import os
import queue as queue_mod
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import traceback
from concurrent.futures import ProcessPoolExecutor
from tkinter import filedialog, messagebox, scrolledtext, ttk

from PIL import Image, ImageOps, ImageTk

from streetnight import __version__
from streetnight.config import (
    APP_NAME,
    APP_TITLE,
    LIVE_SAMPLE_RESOLUTIONS,
    MAX_GRID_DIM,
    MAX_IN_MEMORY_PX,
    MIN_GRID_DIM,
    OUTPUT_MODES,
    TILE_INDEXING_MODES,
    StreetNightParams,
    VALID_RESOLUTIONS,
    get_app_data_dir,
    get_cache_dir,
)
from streetnight.data_loader import (
    CachedScene,
    clear_osmnx_cache,
    load_osm_data,
    load_osm_data_mp,
)
from streetnight.exporter import (
    build_tile_meta,
    format_tile_filename,
    load_preset,
    save_preset,
    save_rgba_png,
    tile_label_coords,
    write_grid_manifest,
)
from streetnight.geofabrik import (
    clear_geofabrik_data,
    get_dir_size_bytes,
    get_geofabrik_storage_stats,
)
from streetnight.renderer import (
    LightCloud,
    PreparedScene,
    build_light_cloud,
    render_from_lights,
    render_region_rgba,
    stream_grid_tiles,
)
from streetnight.sample_city import build_sample_city
from streetnight.ui.map_panel import MapPanel
from streetnight.ui.preview import PreviewPanel
from streetnight.ui.theme import (
    apply_ttk_theme,
    load_ui_settings,
    save_ui_settings,
)


def _format_bytes(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    if num_bytes < 1024 * 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.1f} MB"
    return f"{num_bytes / (1024 * 1024 * 1024):.2f} GB"


def _open_folder_in_os(path: str) -> None:
    norm_path = os.path.normpath(os.path.abspath(path))
    os.makedirs(norm_path, exist_ok=True)
    devnull_kwargs = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if sys.platform == "win32":
        try:
            os.startfile(norm_path, "explore")  # type: ignore[attr-defined]
        except OSError:
            subprocess.Popen(["explorer.exe", norm_path], **devnull_kwargs)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", norm_path], **devnull_kwargs)
    else:
        opener = shutil.which("xdg-open")
        if opener is None:
            raise FileNotFoundError(
                f"xdg-open is not installed. Open this folder manually:\n{norm_path}"
            )
        subprocess.Popen([opener, norm_path], **devnull_kwargs)


def _assets_dir() -> str:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return os.path.join(base, "assets")
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "assets",
    )


def _invert_rgba(img: Image.Image) -> Image.Image:
    """Invert RGB channels while preserving the alpha channel."""
    r, g, b, a = img.convert("RGBA").split()
    inv = ImageOps.invert(Image.merge("RGB", (r, g, b)))
    ir, ig, ib = inv.split()
    return Image.merge("RGBA", (ir, ig, ib, a))


class StreetNightApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("1220x820")
        self.root.minsize(1020, 700)

        self.ui_settings = load_ui_settings()
        self.theme_mode_var = tk.StringVar(value=str(self.ui_settings.get("theme_mode", "system")))
        self.map_style_var = tk.StringVar(value=str(self.ui_settings.get("map_style", "default")))
        self._effective_theme = "light"
        self._palette: dict[str, str] = {}
        self._menus: tuple[tk.Menu, ...] = ()

        self.generated_rgba = None
        self.generated_params: StreetNightParams | None = None
        self.streamed_export_dir: str | None = None
        self.scene_cache = CachedScene()

        # Synthetic circular test city state (offline, instant)
        self._sample_prepared: PreparedScene | None = None
        self._sample_bbox_utm = None
        self._sample_lights: LightCloud | None = None
        self._sample_lights_key: tuple | None = None
        self._sample_timer: str | None = None
        self._sample_busy = False
        self._sample_dirty = False
        self._sample_seq = 0
        self._sidebar_mode = "generator"  # "generator" | "sample"

        self._map_timer: str | None = None
        self.is_running = False
        self.spinner_idx = 0
        self.spinner_frames = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]

        # Advanced Settings collapsed by default in Generator mode
        self.adv_open = tk.BooleanVar(value=False)
        self.log_open = tk.BooleanVar(value=False)

        self._init_shared_vars()
        self._build_menu()
        self._build_ui()
        self._apply_theme(self.theme_mode_var.get(), save=False)
        self.root.after(50, lambda: self._apply_theme(self.theme_mode_var.get(), save=False))
        self._toggle_source_mode()
        self._log("StreetNight initialized. Ready.")

        # Pre-build synthetic circular city once
        self._sample_prepared, self._sample_bbox_utm = build_sample_city()
        self.root.after(250, lambda: self.trigger_live_sample(reset_view=True))

    def _init_shared_vars(self) -> None:
        defaults = StreetNightParams()
        self.source_mode_var = tk.StringVar(value=defaults.source_mode)
        self.local_osm_path_var = tk.StringVar(value=defaults.local_osm_path)
        self.lat_var = tk.DoubleVar(value=defaults.lat)
        self.lon_var = tk.DoubleVar(value=defaults.lon)
        self.size_m_var = tk.IntVar(value=defaults.tile_size_meters)
        self.meters_per_unit_var = tk.DoubleVar(value=defaults.meters_per_unit)
        self.grid_cols_var = tk.IntVar(value=defaults.grid_cols)
        self.grid_rows_var = tk.IntVar(value=defaults.grid_rows)
        self.res_var = tk.IntVar(value=defaults.img_size)
        self.prefix_var = tk.StringVar(value=defaults.file_prefix)
        self.tile_indexing_var = tk.StringVar(value=defaults.tile_indexing)
        self.output_mode_var = tk.StringVar(value=defaults.output_mode)

        # Shared light, filter & bloom parameters
        self.road_spacing_var = tk.DoubleVar(value=defaults.road_spacing)
        self.spacing_jitter_var = tk.DoubleVar(value=defaults.spacing_jitter)
        self.dark_chance_var = tk.DoubleVar(value=defaults.dark_chance)
        self.light_radius_m_var = tk.DoubleVar(value=defaults.light_radius_m)
        self.size_var_slider = tk.DoubleVar(value=defaults.size_var)
        self.color_var_slider = tk.DoubleVar(value=defaults.color_var)
        self.cool_ratio_var = tk.DoubleVar(value=defaults.cool_ratio)
        self.seed_var = tk.IntVar(value=defaults.seed)

        self.include_highways_var = tk.BooleanVar(value=defaults.include_highways)
        self.include_arterials_var = tk.BooleanVar(value=defaults.include_arterials)
        self.include_local_roads_var = tk.BooleanVar(value=defaults.include_local_roads)
        self.include_buildings_var = tk.BooleanVar(value=defaults.include_buildings)
        self.building_density_var = tk.DoubleVar(value=defaults.building_density)

        self.intensity_var = tk.DoubleVar(value=defaults.intensity)
        self.tight_bloom_m_var = tk.DoubleVar(value=defaults.tight_bloom_m)
        self.tight_bloom_weight_var = tk.DoubleVar(value=defaults.tight_bloom_weight)
        self.wide_bloom_m_var = tk.DoubleVar(value=defaults.wide_bloom_m)
        self.wide_bloom_weight_var = tk.DoubleVar(value=defaults.wide_bloom_weight)
        self.alpha_boost_var = tk.DoubleVar(value=defaults.alpha_boost)

        self.live_sample_var = tk.BooleanVar(value=True)
        self.sample_res_var = tk.IntVar(value=LIVE_SAMPLE_RESOLUTIONS[1])

    # ---------------- MENU BAR ----------------
    def _build_menu(self) -> None:
        # Custom slim menu bar so Light/Dark mode styles the strip itself (not just popups)
        self.menubar_frame = tk.Frame(self.root, bd=0, highlightthickness=0)
        self.menubar_frame.pack(side=tk.TOP, fill=tk.X)
        self.menubar_sep = tk.Frame(self.root, height=1, bd=0)
        self.menubar_sep.pack(side=tk.TOP, fill=tk.X)

        def _make_menu_button(label: str) -> tuple[tk.Menubutton, tk.Menu]:
            btn = tk.Menubutton(
                self.menubar_frame,
                text=label,
                relief=tk.FLAT,
                bd=0,
                padx=8,
                pady=3,
                anchor="w",
                font=("Segoe UI", 9),
                highlightthickness=0,
            )
            menu = tk.Menu(btn, tearoff=0)
            btn.configure(menu=menu)
            btn.pack(side=tk.LEFT)
            return btn, menu

        file_btn, file_menu = _make_menu_button("File")
        file_menu.add_command(label="Import Settings Preset...", command=self.import_settings)
        file_menu.add_command(label="Export Settings Preset...", command=self.export_settings)
        file_menu.add_separator()
        file_menu.add_command(label="Reset Settings to Defaults...", command=self._reset_to_defaults)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.root.quit)

        view_btn, view_menu = _make_menu_button("View")
        theme_menu = tk.Menu(view_menu, tearoff=0)
        theme_menu.add_radiobutton(
            label="Follow System",
            variable=self.theme_mode_var,
            value="system",
            command=lambda: self._apply_theme("system"),
        )
        theme_menu.add_radiobutton(
            label="Light",
            variable=self.theme_mode_var,
            value="light",
            command=lambda: self._apply_theme("light"),
        )
        theme_menu.add_radiobutton(
            label="Dark",
            variable=self.theme_mode_var,
            value="dark",
            command=lambda: self._apply_theme("dark"),
        )
        view_menu.add_cascade(label="Appearance", menu=theme_menu)
        map_style_menu = tk.Menu(view_menu, tearoff=0)
        for lbl, val in (
            ("Default (Follow Theme)", "default"),
            ("Light (Toner)", "light"),
            ("Dark (Toner Inverted)", "dark"),
            ("Colored (Standard OSM)", "colored"),
        ):
            map_style_menu.add_radiobutton(
                label=lbl,
                variable=self.map_style_var,
                value=val,
                command=lambda v=val: self._apply_map_style(v),
            )
        view_menu.add_cascade(label="Map Style", menu=map_style_menu)
        view_menu.add_separator()
        view_menu.add_command(label="Toggle Advanced Settings", command=self._toggle_advanced)
        view_menu.add_command(label="Toggle Detailed Logs", command=self._toggle_logs)

        data_btn, data_menu = _make_menu_button("Data")
        data_menu.add_command(label="Clear Cache...", command=self._confirm_clear_cache)
        data_menu.add_command(
            label="Clear Downloaded Geofabrik Data...", command=self._confirm_clear_geofabrik
        )
        data_menu.add_separator()
        data_menu.add_command(label="Open App Data Folder", command=self._open_app_data)

        help_btn, help_menu = _make_menu_button("Help")
        help_menu.add_command(label=f"About {APP_NAME}", command=self._show_about)

        self._menu_buttons = (file_btn, view_btn, data_btn, help_btn)
        self._menus = (file_menu, view_menu, theme_menu, map_style_menu, data_menu, help_menu)

    def _apply_theme(self, mode: str, save: bool = True) -> None:
        self.theme_mode_var.set(mode)
        effective, pal = apply_ttk_theme(self.root, mode)
        self._effective_theme = effective
        self._palette = pal

        # Update window & taskbar icons (invert for dark mode)
        icon_path = os.path.join(_assets_dir(), "StreetNight_Icon.png")
        if os.path.isfile(icon_path):
            try:
                base_img = Image.open(icon_path).convert("RGBA")
                if effective == "dark":
                    base_img = _invert_rgba(base_img)
                self._icon_photos = [
                    ImageTk.PhotoImage(base_img.resize((s, s), Image.Resampling.LANCZOS))
                    for s in (16, 32, 48, 256)
                ]
                self.root.iconphoto(True, *self._icon_photos)
            except Exception:
                pass

        if hasattr(self, "left_canvas"):
            self.left_canvas.configure(bg=pal["bg"])
        if hasattr(self, "log_text"):
            self.log_text.configure(bg=pal["log_bg"], fg=pal["log_fg"], insertbackground=pal["log_fg"])
        if hasattr(self, "overpass_warn_lbl"):
            self.overpass_warn_lbl.configure(bg=pal["warn_bg"], fg=pal["warn_fg"])
        if hasattr(self, "map_panel"):
            self.map_panel.set_map_style(self._resolve_map_style())

        for menu in self._menus:
            try:
                menu.configure(
                    bg=pal["surface"],
                    fg=pal["fg"],
                    activebackground=pal["select_bg"],
                    activeforeground=pal["select_fg"],
                    borderwidth=0,
                )
            except tk.TclError:
                pass

        if hasattr(self, "menubar_frame"):
            self.menubar_frame.configure(bg=pal["surface"])
            self.menubar_sep.configure(bg=pal["border"])
        for btn in getattr(self, "_menu_buttons", ()):
            btn.configure(
                bg=pal["surface"],
                fg=pal["fg"],
                activebackground=pal["select_bg"],
                activeforeground=pal["select_fg"],
            )

        if save:
            self.ui_settings["theme_mode"] = mode
            save_ui_settings(self.ui_settings)
            self._log(f"Theme set to '{mode}' (active: {effective}).")

    def _resolve_map_style(self, mode: str | None = None) -> str:
        m = (mode or self.map_style_var.get()).strip().lower()
        if m in ("light", "dark", "colored"):
            return m
        return self._effective_theme  # "default" follows app theme

    def _apply_map_style(self, mode: str, save: bool = True) -> None:
        self.map_style_var.set(mode)
        resolved = self._resolve_map_style(mode)
        if hasattr(self, "map_panel"):
            self.map_panel.set_map_style(resolved)
        if save:
            self.ui_settings["map_style"] = mode
            save_ui_settings(self.ui_settings)
            self._log(f"Map style set to '{mode}' (active: {resolved}).")

    def _confirm_clear_cache(self) -> None:
        cache_dir = get_cache_dir(create=False)
        size_bytes = get_dir_size_bytes(cache_dir)
        msg = (
            f"Clear StreetNight's in-memory geometry cache and OSMnx HTTP cache?\n\n"
            f"Disk cache size: {_format_bytes(size_bytes)}\n"
            f"Location: {cache_dir}"
        )
        if not messagebox.askyesno("Clear Cache", msg):
            return

        clear_osmnx_cache()
        self.scene_cache = CachedScene()
        self._update_status(0, "Cache cleared.")
        messagebox.showinfo("Cache Cleared", "In-memory and OSMnx HTTP caches have been cleared.")

    def _confirm_clear_geofabrik(self) -> None:
        count, total_bytes = get_geofabrik_storage_stats()
        msg = (
            f"Delete all downloaded Geofabrik .osm.pbf files and index data?\n\n"
            f"Files: {count}\n"
            f"Total size: {_format_bytes(total_bytes)}"
        )
        if not messagebox.askyesno("Clear Downloaded Geofabrik Data", msg):
            return

        clear_geofabrik_data()
        self._update_status(0, "Downloaded Geofabrik data cleared.")
        messagebox.showinfo(
            "Geofabrik Data Cleared",
            f"Deleted {count} Geofabrik extract file(s) ({_format_bytes(total_bytes)}).",
        )

    def _open_app_data(self) -> None:
        path = os.path.normpath(os.path.abspath(get_app_data_dir()))
        self._log(f"Opening app data folder: {path}")
        try:
            _open_folder_in_os(path)
        except Exception as e:
            messagebox.showerror(
                "Error", f"Could not open app data folder:\n{path}\n\n{e}"
            )

    def _show_about(self) -> None:
        pal = self._palette
        is_dark = self._effective_theme == "dark"

        win = tk.Toplevel(self.root)
        win.withdraw()
        win.title(f"About {APP_NAME}")
        win.configure(bg=pal["bg"])
        win.resizable(False, False)
        win.transient(self.root)
        win.grab_set()

        frame = ttk.Frame(win, padding=18)
        frame.pack(fill=tk.BOTH, expand=True)

        banner_path = os.path.join(_assets_dir(), "StreetNight_Banner.png")
        if os.path.isfile(banner_path):
            try:
                banner_img = Image.open(banner_path).convert("RGBA")
                if is_dark:
                    banner_img = _invert_rgba(banner_img)
                max_w = 380
                if banner_img.width > max_w:
                    scale = max_w / banner_img.width
                    banner_img = banner_img.resize(
                        (max_w, max(1, int(banner_img.height * scale))),
                        Image.Resampling.LANCZOS,
                    )
                win._banner_photo = ImageTk.PhotoImage(banner_img)  # keep reference
                ttk.Label(frame, image=win._banner_photo).pack(pady=(0, 12))
            except Exception:
                ttk.Label(frame, text=APP_NAME, font=("Segoe UI", 16, "bold")).pack(pady=(0, 8))
        else:
            ttk.Label(frame, text=APP_NAME, font=("Segoe UI", 16, "bold")).pack(pady=(0, 8))

        ttk.Label(
            frame,
            text=(
                f"Version {__version__}\n"
                "Procedural OSM Night Texture Generator\n\n"
                "Licensed under the MIT License.\n"
                "Map data © OpenStreetMap contributors (ODbL)\n"
                "openstreetmap.org/copyright\n"
                "Extracts: Geofabrik | Search: Nominatim | Fallback: Overpass API\n\n"
                f"App data folder:\n{get_app_data_dir(create=False)}"
            ),
            justify=tk.CENTER,
        ).pack(pady=(0, 14))

        ttk.Button(frame, text="Close", width=12, command=win.destroy).pack()

        win.update_idletasks()
        win_w = win.winfo_reqwidth()
        win_h = win.winfo_reqheight()

        # Center relative to the main StreetNight window (fallback to screen center)
        root_x = self.root.winfo_rootx()
        root_y = self.root.winfo_rooty()
        root_w = self.root.winfo_width()
        root_h = self.root.winfo_height()
        x = root_x + max(0, (root_w - win_w) // 2)
        y = root_y + max(0, (root_h - win_h) // 2)

        win.geometry(f"+{x}+{y}")
        win.deiconify()
        win.grab_set()

    # ---------------- MAIN UI ----------------
    def _build_ui(self) -> None:
        main_pane = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        main_pane.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        # ================= LEFT PANEL: SCROLLABLE SIDEBAR =================
        left_container = ttk.Frame(main_pane, width=385)
        main_pane.add(left_container, weight=0)

        self.left_canvas = tk.Canvas(left_container, highlightthickness=0, width=370)
        left_scroll = ttk.Scrollbar(left_container, orient=tk.VERTICAL, command=self.left_canvas.yview)
        self.ctrl_frame = ttk.Frame(self.left_canvas, padding=(4, 4, 8, 4))

        win_id = self.left_canvas.create_window((0, 0), window=self.ctrl_frame, anchor="nw")
        self.ctrl_frame.bind(
            "<Configure>", lambda _e: self.left_canvas.configure(scrollregion=self.left_canvas.bbox("all"))
        )
        self.left_canvas.bind("<Configure>", lambda e: self.left_canvas.itemconfigure(win_id, width=e.width))
        self.left_canvas.configure(yscrollcommand=left_scroll.set)

        self.left_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        left_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        # --- GENERATOR-ONLY SECTION (Data Source & World Origin) ---
        self.gen_top_frame = ttk.Frame(self.ctrl_frame)
        self.gen_top_frame.pack(fill=tk.X)

        loc_group = ttk.LabelFrame(self.gen_top_frame, text="Data Source & World Origin (0,0)", padding=8)
        loc_group.pack(fill=tk.X, pady=(0, 8))
        loc_group.columnconfigure(1, weight=1)

        # Priority order: Geofabrik -> Local File -> Overpass API
        mode_frame = ttk.Frame(loc_group)
        mode_frame.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        ttk.Radiobutton(
            mode_frame,
            text="Geofabrik (Auto)",
            variable=self.source_mode_var,
            value="geofabrik",
            command=self._toggle_source_mode,
        ).pack(side=tk.LEFT)
        ttk.Radiobutton(
            mode_frame,
            text="Local File",
            variable=self.source_mode_var,
            value="local",
            command=self._toggle_source_mode,
        ).pack(side=tk.LEFT, padx=(10, 0))
        ttk.Radiobutton(
            mode_frame,
            text="Overpass API",
            variable=self.source_mode_var,
            value="overpass",
            command=self._toggle_source_mode,
        ).pack(side=tk.LEFT, padx=(10, 0))

        self.overpass_warn_frame = tk.Frame(loc_group)
        self.overpass_warn_lbl = tk.Label(
            self.overpass_warn_frame,
            text="⚠ Overpass API can rate-limit or time out on large areas. Geofabrik or a local .osm.pbf file is recommended.",
            wraplength=325,
            justify=tk.LEFT,
            anchor="w",
            padx=8,
            pady=5,
            font=("Segoe UI", 8),
        )
        self.overpass_warn_lbl.pack(fill=tk.X)

        self.file_frame = ttk.Frame(loc_group)
        self.file_frame.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        self.file_entry = ttk.Entry(self.file_frame, textvariable=self.local_osm_path_var, state=tk.DISABLED)
        self.file_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.browse_btn = ttk.Button(
            self.file_frame, text="Browse...", width=9, command=self._browse_osm_file, state=tk.DISABLED
        )
        self.browse_btn.pack(side=tk.RIGHT, padx=(4, 0))

        self._add_entry(loc_group, "Origin Latitude (0,0):", self.lat_var, 3)
        self._add_entry(loc_group, "Origin Longitude (0,0):", self.lon_var, 4)
        self._add_entry(loc_group, "Single Tile Size (m):", self.size_m_var, 5)
        self._add_entry(loc_group, "Meters per Unit (scale):", self.meters_per_unit_var, 6)

        ttk.Label(loc_group, text="Grid Layout (Cols × Rows):").grid(row=7, column=0, sticky="w", pady=3)
        grid_dim_frame = ttk.Frame(loc_group)
        grid_dim_frame.grid(row=7, column=1, sticky="ew", pady=3)

        ttk.Spinbox(
            grid_dim_frame, from_=MIN_GRID_DIM, to=MAX_GRID_DIM, textvariable=self.grid_cols_var, width=5
        ).pack(side=tk.LEFT)
        ttk.Label(grid_dim_frame, text=" × ").pack(side=tk.LEFT)
        ttk.Spinbox(
            grid_dim_frame, from_=MIN_GRID_DIM, to=MAX_GRID_DIM, textvariable=self.grid_rows_var, width=5
        ).pack(side=tk.LEFT)

        self.tile_count_lbl = ttk.Label(grid_dim_frame, text="(1 tile)", style="Muted.TLabel")
        self.tile_count_lbl.pack(side=tk.RIGHT)

        ttk.Label(loc_group, text="Per-Tile Resolution:").grid(row=8, column=0, sticky="w", pady=3)
        ttk.Combobox(
            loc_group, textvariable=self.res_var, values=list(VALID_RESOLUTIONS), state="readonly"
        ).grid(row=8, column=1, sticky="ew", pady=3)

        self._add_entry(loc_group, "Filename Prefix (opt):", self.prefix_var, 9)

        ttk.Label(loc_group, text="Tile Naming:").grid(row=10, column=0, sticky="w", pady=3)
        ttk.Combobox(
            loc_group,
            textvariable=self.tile_indexing_var,
            values=list(TILE_INDEXING_MODES),
            state="readonly",
        ).grid(row=10, column=1, sticky="ew", pady=3)

        ttk.Label(loc_group, text="Output Format:").grid(row=11, column=0, sticky="w", pady=3)
        ttk.Combobox(
            loc_group,
            textvariable=self.output_mode_var,
            values=list(OUTPUT_MODES),
            state="readonly",
        ).grid(row=11, column=1, sticky="ew", pady=3)

        self.name_preview_lbl = ttk.Label(loc_group, text="Output example: 1_1.png", style="Muted.TLabel")
        self.name_preview_lbl.grid(row=12, column=0, columnspan=2, sticky="e", pady=(0, 2))

        self.prefix_var.trace_add("write", lambda *_: self._update_name_preview())
        self.tile_indexing_var.trace_add(
            "write", lambda *_: (self._update_name_preview(), self._schedule_map_box_update())
        )
        for var in (self.lat_var, self.lon_var, self.size_m_var, self.grid_cols_var, self.grid_rows_var):
            var.trace_add("write", lambda *_: self._on_grid_dim_changed())

        # --- SAMPLE-ONLY HEADER (shown instead of Data Source in Live Sample tab) ---
        self.sample_top_frame = ttk.LabelFrame(
            self.ctrl_frame, text="Live Sample Tester (Synthetic City)", padding=8
        )
        sample_desc = ttk.Label(
            self.sample_top_frame,
            text="Circular test grid covering all road tiers and building sizes. No OSM download required.",
            wraplength=325,
            style="Muted.TLabel",
        )
        sample_desc.pack(anchor="w", pady=(0, 6))

        sample_row = ttk.Frame(self.sample_top_frame)
        sample_row.pack(fill=tk.X, pady=(0, 4))
        ttk.Label(sample_row, text="Sample Res (px):").pack(side=tk.LEFT)
        ttk.Combobox(
            sample_row,
            textvariable=self.sample_res_var,
            values=list(LIVE_SAMPLE_RESOLUTIONS),
            state="readonly",
            width=7,
        ).pack(side=tk.LEFT, padx=(6, 0))
        self.sample_btn = ttk.Button(
            sample_row, text="Refresh", command=lambda: self.trigger_live_sample(reset_view=False)
        )
        self.sample_btn.pack(side=tk.RIGHT)

        ttk.Checkbutton(
            self.sample_top_frame,
            text="Auto-update on slider changes",
            variable=self.live_sample_var,
            command=self._on_live_sample_toggled,
        ).pack(anchor="w", pady=(0, 4))

        ttk.Button(
            self.sample_top_frame,
            text="← Back to Generator",
            command=lambda: self.notebook.select(0),
        ).pack(fill=tk.X)

        # --- SHARED: ADVANCED SETTINGS (collapsed in Generator, always open in Sample Tester) ---
        self.adv_toggle_btn = ttk.Button(
            self.ctrl_frame, text="▶ Advanced Settings (Light & Glow)", command=self._toggle_advanced
        )
        self.adv_toggle_btn.pack(fill=tk.X, pady=(0, 4))

        self.adv_container = ttk.Frame(self.ctrl_frame)

        var_group = ttk.LabelFrame(self.adv_container, text="Light Density & Parametric Size", padding=8)
        var_group.pack(fill=tk.X, pady=(0, 6))
        var_group.columnconfigure(1, weight=1)

        self._add_slider(var_group, "Base Road Spacing (m):", self.road_spacing_var, 15, 150, 0)
        self._add_slider(var_group, "Spacing Irregularity:", self.spacing_jitter_var, 0.0, 1.0, 1)
        self._add_slider(var_group, "Unlit / Dark Ratio:", self.dark_chance_var, 0.0, 0.85, 2)
        self._add_slider(var_group, "Light Core Radius (m):", self.light_radius_m_var, 0.5, 25.0, 3)
        self._add_slider(var_group, "Light Size Variation:", self.size_var_slider, 0.0, 1.0, 4)
        self._add_slider(var_group, "Color Temp Variation:", self.color_var_slider, 0.0, 1.0, 5)
        self._add_slider(var_group, "Warm ↔ Cool Bias:", self.cool_ratio_var, 0.0, 1.0, 6)
        self._add_entry(var_group, "Random Seed:", self.seed_var, 7)

        filter_group = ttk.LabelFrame(self.adv_container, text="Road Tiers & Buildings", padding=8)
        filter_group.pack(fill=tk.X, pady=(0, 6))
        filter_group.columnconfigure(1, weight=1)

        tier_row = ttk.Frame(filter_group)
        tier_row.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        ttk.Checkbutton(tier_row, text="Highways", variable=self.include_highways_var).pack(side=tk.LEFT)
        ttk.Checkbutton(tier_row, text="Arterials", variable=self.include_arterials_var).pack(
            side=tk.LEFT, padx=(10, 0)
        )
        ttk.Checkbutton(tier_row, text="Local", variable=self.include_local_roads_var).pack(
            side=tk.LEFT, padx=(10, 0)
        )
        ttk.Checkbutton(
            filter_group, text="Include Buildings", variable=self.include_buildings_var
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 2))
        self._add_slider(filter_group, "Building Density:", self.building_density_var, 0.0, 1.0, 2)

        bloom_group = ttk.LabelFrame(self.adv_container, text="Metric Bloom & Alpha Transparency", padding=8)
        bloom_group.pack(fill=tk.X, pady=(0, 4))
        bloom_group.columnconfigure(1, weight=1)

        self._add_slider(bloom_group, "Master Brightness:", self.intensity_var, 0.2, 3.0, 0)
        self._add_slider(bloom_group, "Tight Halo Radius (m):", self.tight_bloom_m_var, 1.0, 60.0, 1)
        self._add_slider(bloom_group, "Tight Halo Weight:", self.tight_bloom_weight_var, 0.0, 2.0, 2)
        self._add_slider(bloom_group, "Wide Haze Radius (m):", self.wide_bloom_m_var, 5.0, 250.0, 3)
        self._add_slider(bloom_group, "Wide Haze Weight:", self.wide_bloom_weight_var, 0.0, 1.5, 4)
        self._add_slider(bloom_group, "Glow Alpha (RGBA):", self.alpha_boost_var, 0.4, 3.0, 5)

        ttk.Button(
            self.adv_container,
            text="Reset All Settings to Defaults",
            command=self._reset_to_defaults,
        ).pack(fill=tk.X, pady=(2, 4))

        for v in (
            self.road_spacing_var,
            self.spacing_jitter_var,
            self.dark_chance_var,
            self.light_radius_m_var,
            self.size_var_slider,
            self.color_var_slider,
            self.cool_ratio_var,
            self.seed_var,
            self.include_highways_var,
            self.include_arterials_var,
            self.include_local_roads_var,
            self.include_buildings_var,
            self.building_density_var,
            self.intensity_var,
            self.tight_bloom_m_var,
            self.tight_bloom_weight_var,
            self.wide_bloom_m_var,
            self.wide_bloom_weight_var,
            self.alpha_boost_var,
            self.output_mode_var,
            self.sample_res_var,
        ):
            v.trace_add("write", lambda *_: self._schedule_live_sample())

        # --- GENERATOR-ONLY FOOTER (Generate/Export, Progress, Logs) ---
        self.gen_bottom_frame = ttk.Frame(self.ctrl_frame)
        self.gen_bottom_frame.pack(fill=tk.X, pady=(6, 0))

        btn_frame = ttk.Frame(self.gen_bottom_frame)
        btn_frame.pack(fill=tk.X, pady=(0, 6))

        self.gen_btn = ttk.Button(btn_frame, text="Generate Texture", command=self.start_generation)
        self.gen_btn.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))

        self.save_btn = ttk.Button(btn_frame, text="Export PNG(s)", command=self.save_image, state=tk.DISABLED)
        self.save_btn.pack(side=tk.RIGHT, fill=tk.X, expand=True, padx=(4, 0))

        status_frame = ttk.Frame(self.gen_bottom_frame)
        status_frame.pack(fill=tk.X, pady=(2, 0))

        self.throbber_lbl = ttk.Label(status_frame, text="●", font=("Segoe UI", 11))
        self.throbber_lbl.pack(side=tk.LEFT, padx=(0, 6))

        self.status_var = tk.StringVar(value="Ready.")
        ttk.Label(status_frame, textvariable=self.status_var).pack(side=tk.LEFT, fill=tk.X)

        self.progress_var = tk.DoubleVar(value=0.0)
        ttk.Progressbar(self.gen_bottom_frame, variable=self.progress_var, maximum=100).pack(
            fill=tk.X, pady=(4, 8)
        )

        self.log_toggle_btn = ttk.Button(
            self.gen_bottom_frame, text="▶ Detailed Logs", command=self._toggle_logs
        )
        self.log_toggle_btn.pack(fill=tk.X, pady=(0, 4))

        self.log_container = ttk.Frame(self.gen_bottom_frame)
        self.log_text = scrolledtext.ScrolledText(
            self.log_container,
            height=10,
            font=("Consolas", 8),
            state=tk.DISABLED,
            bg="#141414",
            fg="#d4d4d4",
        )
        self.log_text.pack(fill=tk.BOTH, expand=True)

        log_btn_bar = ttk.Frame(self.log_container)
        log_btn_bar.pack(fill=tk.X, pady=(3, 0))
        ttk.Button(log_btn_bar, text="Copy Logs", command=self._copy_logs).pack(side=tk.RIGHT, padx=(4, 0))
        ttk.Button(log_btn_bar, text="Clear Logs", command=self._clear_logs).pack(side=tk.RIGHT)

        # ================= RIGHT PANEL: NOTEBOOK =================
        self.notebook = ttk.Notebook(main_pane)
        main_pane.add(self.notebook, weight=3)

        self.map_panel = MapPanel(
            self.notebook,
            initial_lat=float(self.lat_var.get()),
            initial_lon=float(self.lon_var.get()),
            on_origin_change=self._set_origin_from_map,
            log_fn=self._log,
        )
        self.notebook.add(self.map_panel, text="Interactive Map Selector")

        self.preview_panel = PreviewPanel(self.notebook)
        self.notebook.add(self.preview_panel, text="Generated Texture Preview")

        self.sample_preview = PreviewPanel(self.notebook)
        self.notebook.add(self.sample_preview, text="Live Sample Tester")

        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)
        self.root.after(200, self._update_map_box)

    # ---------------- SIDEBAR MODE SWITCHING ----------------
    def _on_tab_changed(self, _event=None) -> None:
        tab_idx = self.notebook.index(self.notebook.select())
        desired_mode = "sample" if tab_idx == 2 else "generator"
        if desired_mode != self._sidebar_mode:
            self._set_sidebar_mode(desired_mode)

    def _set_sidebar_mode(self, mode: str) -> None:
        self._sidebar_mode = mode
        if mode == "sample":
            # Hide Generator sections, show Sample Tester header + open Advanced Settings
            self.gen_top_frame.pack_forget()
            self.gen_bottom_frame.pack_forget()
            self.adv_toggle_btn.pack_forget()

            self.sample_top_frame.pack(fill=tk.X, pady=(0, 8))
            self.adv_container.pack(fill=tk.X, pady=(0, 4))
            self.left_canvas.yview_moveto(0.0)
            self.trigger_live_sample(reset_view=False)
        else:
            # Restore Generator layout respecting the user's Advanced Settings toggle
            self.sample_top_frame.pack_forget()
            self.adv_container.pack_forget()

            self.gen_top_frame.pack(fill=tk.X)
            self.adv_toggle_btn.pack(fill=tk.X, pady=(0, 4))
            if self.adv_open.get():
                self.adv_container.pack(fill=tk.X, pady=(0, 4))
            self.gen_bottom_frame.pack(fill=tk.X, pady=(6, 0))

    # ---------------- UI HELPERS ----------------
    def _add_entry(self, parent, label_text: str, var, row: int) -> None:
        ttk.Label(parent, text=label_text).grid(row=row, column=0, sticky="w", pady=3)
        ttk.Entry(parent, textvariable=var).grid(row=row, column=1, sticky="ew", pady=3)

    def _add_slider(
        self, parent, label_text: str, var: tk.DoubleVar, min_v: float, max_v: float, row: int
    ) -> None:
        ttk.Label(parent, text=label_text).grid(row=row, column=0, sticky="w", pady=2)
        sub = ttk.Frame(parent)
        sub.grid(row=row, column=1, sticky="ew", pady=2)
        val_lbl = ttk.Label(sub, text=f"{var.get():.2f}", width=5, anchor="e")

        def _sync_label(*_args):
            try:
                val_lbl.config(text=f"{var.get():.2f}")
            except tk.TclError:
                pass

        var.trace_add("write", _sync_label)
        ttk.Scale(sub, from_=min_v, to=max_v, variable=var).pack(side=tk.LEFT, fill=tk.X, expand=True)
        val_lbl.pack(side=tk.RIGHT, padx=(4, 0))

    def _set_origin_from_map(self, lat: float, lon: float) -> None:
        self.lat_var.set(lat)
        self.lon_var.set(lon)
        self._log(f"Grid origin (0,0) set to: {lat:.6f}, {lon:.6f}")

    def _get_grid_dims(self) -> tuple[int, int]:
        try:
            c = max(MIN_GRID_DIM, int(self.grid_cols_var.get()))
            r = max(MIN_GRID_DIM, int(self.grid_rows_var.get()))
            return c, r
        except Exception:
            return 1, 1

    def _update_name_preview(self) -> None:
        c, r = self._get_grid_dims()
        prefix = self.prefix_var.get()
        idx_mode = self.tile_indexing_var.get()
        a1, b1 = tile_label_coords(0, 0, c, r, idx_mode)
        sample1 = format_tile_filename(a1, b1, prefix)
        if c > 1 or r > 1:
            al, bl = tile_label_coords(r - 1, c - 1, c, r, idx_mode)
            last = format_tile_filename(al, bl, prefix)
            if idx_mode == "center":
                ac, bc = tile_label_coords(r // 2, c // 2, c, r, idx_mode)
                mid = format_tile_filename(ac, bc, prefix)
                self.name_preview_lbl.config(text=f"Output: {sample1} … {mid} … {last}")
            else:
                self.name_preview_lbl.config(text=f"Output: {sample1} … {last}")
        else:
            self.name_preview_lbl.config(text=f"Output example: {sample1}")

    def _on_grid_dim_changed(self) -> None:
        c, r = self._get_grid_dims()
        total = c * r
        self.tile_count_lbl.config(text=f"({total} tile{'s' if total > 1 else ''})")
        self._update_name_preview()
        self._schedule_map_box_update()

    def _schedule_map_box_update(self) -> None:
        if self._map_timer:
            self.root.after_cancel(self._map_timer)
        self._map_timer = self.root.after(200, self._update_map_box)

    def _update_map_box(self) -> None:
        try:
            lat = float(self.lat_var.get())
            lon = float(self.lon_var.get())
            tile_m = float(self.size_m_var.get())
            cols, rows = self._get_grid_dims()
            self.map_panel.update_grid_box(
                lat, lon, tile_m, cols, rows, self.tile_indexing_var.get()
            )
        except Exception:
            pass

    def _toggle_advanced(self) -> None:
        if self._sidebar_mode == "sample":
            return
        if self.adv_open.get():
            self.adv_container.pack_forget()
            self.adv_toggle_btn.config(text="▶ Advanced Settings (Light & Glow)")
            self.adv_open.set(False)
        else:
            self.adv_container.pack(fill=tk.X, after=self.adv_toggle_btn, pady=(0, 4))
            self.adv_toggle_btn.config(text="▼ Advanced Settings (Light & Glow)")
            self.adv_open.set(True)

    def _toggle_logs(self) -> None:
        if self.log_open.get():
            self.log_container.pack_forget()
            self.log_toggle_btn.config(text="▶ Detailed Logs")
            self.log_open.set(False)
        else:
            self.log_container.pack(fill=tk.BOTH, expand=True, after=self.log_toggle_btn)
            self.log_toggle_btn.config(text="▼ Detailed Logs")
            self.log_open.set(True)

    def _toggle_source_mode(self) -> None:
        mode = self.source_mode_var.get()
        is_local = mode == "local"
        state = tk.NORMAL if is_local else tk.DISABLED
        self.file_entry.config(state=state)
        self.browse_btn.config(state=state)

        if is_local:
            self.file_frame.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        else:
            self.file_frame.grid_remove()

        if mode == "overpass":
            self.overpass_warn_frame.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        else:
            self.overpass_warn_frame.grid_remove()

    def _browse_osm_file(self) -> None:
        path = filedialog.askopenfilename(
            title="Select Local OSM or PBF File",
            filetypes=[("OSM / PBF Map Data", "*.osm.pbf *.pbf *.osm *.xml"), ("All Files", "*.*")],
        )
        if path:
            self.local_osm_path_var.set(path)
            self._log(f"Selected local map file: {path}")

    def _log(self, msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        line = f"[{ts}] {msg}\n"

        def append():
            self.log_text.config(state=tk.NORMAL)
            self.log_text.insert(tk.END, line)
            if int(self.log_text.index("end-1c").split(".")[0]) > 500:
                self.log_text.delete("1.0", "100.0")
            self.log_text.see(tk.END)
            self.log_text.config(state=tk.DISABLED)

        self.root.after(0, append)

    def _copy_logs(self) -> None:
        content = self.log_text.get("1.0", tk.END).strip()
        self.root.clipboard_clear()
        self.root.clipboard_append(content)
        self.status_var.set("Logs copied to clipboard.")

    def _clear_logs(self) -> None:
        self.log_text.config(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        self.log_text.config(state=tk.DISABLED)

    # ---------------- LIVE SAMPLE TESTER (OFFLINE) ----------------
    def _on_live_sample_toggled(self) -> None:
        if self.live_sample_var.get():
            self.trigger_live_sample(reset_view=False)

    def _schedule_live_sample(self) -> None:
        if not self.live_sample_var.get() or self._sidebar_mode != "sample":
            return
        if self._sample_timer:
            self.root.after_cancel(self._sample_timer)
        self._sample_timer = self.root.after(140, lambda: self.trigger_live_sample(reset_view=False))

    def _build_sample_params(self) -> StreetNightParams:
        res_px = int(self.sample_res_var.get())
        return StreetNightParams(
            tile_size_meters=2048,
            img_size=res_px,
            output_mode=self.output_mode_var.get(),
            road_spacing=float(self.road_spacing_var.get()),
            spacing_jitter=float(self.spacing_jitter_var.get()),
            dark_chance=float(self.dark_chance_var.get()),
            light_radius_m=float(self.light_radius_m_var.get()),
            size_var=float(self.size_var_slider.get()),
            color_var=float(self.color_var_slider.get()),
            cool_ratio=float(self.cool_ratio_var.get()),
            seed=int(self.seed_var.get()),
            include_highways=bool(self.include_highways_var.get()),
            include_arterials=bool(self.include_arterials_var.get()),
            include_local_roads=bool(self.include_local_roads_var.get()),
            include_buildings=bool(self.include_buildings_var.get()),
            building_density=float(self.building_density_var.get()),
            intensity=float(self.intensity_var.get()),
            tight_bloom_m=float(self.tight_bloom_m_var.get()),
            tight_bloom_weight=float(self.tight_bloom_weight_var.get()),
            wide_bloom_m=float(self.wide_bloom_m_var.get()),
            wide_bloom_weight=float(self.wide_bloom_weight_var.get()),
            alpha_boost=float(self.alpha_boost_var.get()),
        )

    def trigger_live_sample(self, reset_view: bool = False) -> None:
        if self._sample_prepared is None or self._sample_bbox_utm is None:
            return
        try:
            sp = self._build_sample_params()
        except ValueError:
            return

        if self._sample_busy:
            self._sample_dirty = True
            return

        self._sample_busy = True
        self._sample_dirty = False
        self._sample_seq += 1
        seq = self._sample_seq

        threading.Thread(
            target=self._sample_worker, args=(sp, seq, reset_view), daemon=True
        ).start()

    def _sample_worker(self, sp: StreetNightParams, seq: int, reset_view: bool) -> None:
        try:
            lights_key = (
                round(sp.road_spacing, 2),
                round(sp.spacing_jitter, 3),
                round(sp.dark_chance, 3),
                sp.seed,
                sp.include_highways,
                sp.include_arterials,
                sp.include_local_roads,
                sp.include_buildings,
                round(sp.building_density, 3),
            )
            if self._sample_lights is None or self._sample_lights_key != lights_key:
                self._sample_lights = build_light_cloud(self._sample_prepared, sp)
                self._sample_lights_key = lights_key

            minx, miny, maxx, maxy = self._sample_bbox_utm.bounds
            rgba = render_from_lights(
                self._sample_lights,
                self._sample_bbox_utm,
                maxx - minx,
                maxy - miny,
                sp.img_size,
                sp.img_size,
                sp,
            )
            pil_img = Image.fromarray(rgba, mode="RGBA")
            label = f"Test City ({sp.img_size}px)"

            def finish():
                self._sample_busy = False
                if seq == self._sample_seq:
                    self.sample_preview.set_image(pil_img, 1, 1, label=label, reset_view=reset_view)
                if self._sample_dirty and self.live_sample_var.get() and self._sidebar_mode == "sample":
                    self.trigger_live_sample(reset_view=False)

            self.root.after(0, finish)
        except Exception as e:
            self._log(f"Sample render error: {e}")
            self.root.after(0, lambda: setattr(self, "_sample_busy", False))

    # ---------------- PRESETS ----------------
    def _collect_params(self) -> StreetNightParams:
        cols, rows = self._get_grid_dims()
        return StreetNightParams(
            source_mode=self.source_mode_var.get(),
            local_osm_path=self.local_osm_path_var.get(),
            lat=float(self.lat_var.get()),
            lon=float(self.lon_var.get()),
            tile_size_meters=int(self.size_m_var.get()),
            meters_per_unit=float(self.meters_per_unit_var.get()),
            grid_cols=cols,
            grid_rows=rows,
            img_size=int(self.res_var.get()),
            file_prefix=self.prefix_var.get(),
            tile_indexing=self.tile_indexing_var.get(),
            output_mode=self.output_mode_var.get(),
            road_spacing=float(self.road_spacing_var.get()),
            spacing_jitter=float(self.spacing_jitter_var.get()),
            dark_chance=float(self.dark_chance_var.get()),
            light_radius_m=float(self.light_radius_m_var.get()),
            size_var=float(self.size_var_slider.get()),
            color_var=float(self.color_var_slider.get()),
            cool_ratio=float(self.cool_ratio_var.get()),
            seed=int(self.seed_var.get()),
            include_highways=bool(self.include_highways_var.get()),
            include_arterials=bool(self.include_arterials_var.get()),
            include_local_roads=bool(self.include_local_roads_var.get()),
            include_buildings=bool(self.include_buildings_var.get()),
            building_density=float(self.building_density_var.get()),
            intensity=float(self.intensity_var.get()),
            tight_bloom_m=float(self.tight_bloom_m_var.get()),
            tight_bloom_weight=float(self.tight_bloom_weight_var.get()),
            wide_bloom_m=float(self.wide_bloom_m_var.get()),
            wide_bloom_weight=float(self.wide_bloom_weight_var.get()),
            alpha_boost=float(self.alpha_boost_var.get()),
        )

    def _apply_params(self, p: StreetNightParams) -> None:
        self.source_mode_var.set(p.source_mode)
        self.local_osm_path_var.set(p.local_osm_path)
        self.lat_var.set(p.lat)
        self.lon_var.set(p.lon)
        self.size_m_var.set(p.tile_size_meters)
        self.meters_per_unit_var.set(p.meters_per_unit)
        self.grid_cols_var.set(p.grid_cols)
        self.grid_rows_var.set(p.grid_rows)
        self.res_var.set(p.img_size)
        self.prefix_var.set(p.file_prefix)
        self.tile_indexing_var.set(p.tile_indexing)
        self.output_mode_var.set(p.output_mode)
        self.road_spacing_var.set(p.road_spacing)
        self.spacing_jitter_var.set(p.spacing_jitter)
        self.dark_chance_var.set(p.dark_chance)
        self.light_radius_m_var.set(p.light_radius_m)
        self.size_var_slider.set(p.size_var)
        self.color_var_slider.set(p.color_var)
        self.cool_ratio_var.set(p.cool_ratio)
        self.seed_var.set(p.seed)
        self.include_highways_var.set(p.include_highways)
        self.include_arterials_var.set(p.include_arterials)
        self.include_local_roads_var.set(p.include_local_roads)
        self.include_buildings_var.set(p.include_buildings)
        self.building_density_var.set(p.building_density)
        self.intensity_var.set(p.intensity)
        self.tight_bloom_m_var.set(p.tight_bloom_m)
        self.tight_bloom_weight_var.set(p.tight_bloom_weight)
        self.wide_bloom_m_var.set(p.wide_bloom_m)
        self.wide_bloom_weight_var.set(p.wide_bloom_weight)
        self.alpha_boost_var.set(p.alpha_boost)
        self._toggle_source_mode()
        self._on_grid_dim_changed()
        self.map_panel.set_position(p.lat, p.lon)

    def _reset_to_defaults(self) -> None:
        if not messagebox.askyesno(
            "Reset to Defaults",
            "Reset all location, grid, lighting, and bloom settings back to default values?",
        ):
            return
        self._apply_params(StreetNightParams())
        self._log("All settings reset to defaults.")
        if self._sidebar_mode == "sample":
            self.trigger_live_sample(reset_view=False)

    def export_settings(self) -> None:
        try:
            params = self._collect_params()
        except ValueError:
            messagebox.showerror("Error", "Invalid numeric value in fields.")
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".json",
            filetypes=[("JSON Preset", "*.json")],
            initialfile="streetnight_preset.json",
        )
        if path:
            save_preset(path, params)
            self._log(f"Exported settings preset to {path}")

    def import_settings(self) -> None:
        path = filedialog.askopenfilename(filetypes=[("JSON Preset", "*.json")])
        if not path:
            return
        try:
            params = load_preset(path)
            self._apply_params(params)
            self._log(f"Imported settings preset from {path}")
        except Exception as e:
            messagebox.showerror("Import Error", f"Failed to load preset:\n{e}")

    # ---------------- GENERATION WORKER ----------------
    def _animate_throbber(self) -> None:
        if not self.is_running:
            self.throbber_lbl.config(text="✔")
            return
        self.throbber_lbl.config(text=self.spinner_frames[self.spinner_idx % len(self.spinner_frames)])
        self.spinner_idx += 1
        self.root.after(90, self._animate_throbber)

    def _update_status(self, pct: float, msg: str) -> None:
        self._log(msg)
        self.root.after(0, lambda: (self.progress_var.set(pct), self.status_var.set(msg)))

    def start_generation(self) -> None:
        if self.is_running:
            return
        try:
            params = self._collect_params()
        except ValueError:
            messagebox.showerror("Invalid Input", "Please make sure all numeric fields contain valid numbers.")
            return

        if params.source_mode == "local" and not os.path.isfile(params.local_osm_path):
            messagebox.showerror("Missing File", "Please select a valid local .osm or .osm.pbf file first.")
            return

        stream_dir = None
        if max(params.total_width_px, params.total_height_px) > MAX_IN_MEMORY_PX:
            sa, sb = tile_label_coords(0, 0, params.grid_cols, params.grid_rows, params.tile_indexing)
            sample = format_tile_filename(sa, sb, params.file_prefix)
            if not messagebox.askyesno(
                "Large Grid Streaming Mode",
                f"A {params.grid_cols}×{params.grid_rows} grid ({params.total_tiles} tiles at "
                f"{params.img_size}px each = {params.total_width_px}×{params.total_height_px}px) "
                f"exceeds single-image RAM limits.\n\n"
                f"StreetNight will stream each seamless tile directly to disk (named {sample}, etc.) "
                f"and build a preview mosaic.\n\nChoose an export folder now?",
            ):
                return
            stream_dir = filedialog.askdirectory(
                title=f"Select Folder to Stream {params.total_tiles} Grid Tiles"
            )
            if not stream_dir:
                return

        self.is_running = True
        self.gen_btn.config(state=tk.DISABLED)
        self.save_btn.config(state=tk.DISABLED)
        self._animate_throbber()

        threading.Thread(target=self._worker, args=(params, stream_dir), daemon=True).start()

    def _load_osm_in_subprocess(self, params: StreetNightParams):
        """Check scene_cache first; on miss, run load_osm_data() in a separate process."""
        pad_m = max(250.0, params.tile_size_meters * 0.05, params.wide_bloom_m * 3.5)
        fetch_w_m = params.total_width_m + pad_m * 2
        fetch_h_m = params.total_height_m + pad_m * 2
        cache_key = (
            params.source_mode,
            params.local_osm_path if params.source_mode == "local" else "",
            round(params.lat, 6),
            round(params.lon, 6),
            round(fetch_w_m, 1),
            round(fetch_h_m, 1),
        )
        if self.scene_cache.cache_key == cache_key and self.scene_cache.gdf is not None:
            self._update_status(35, f"Using cached geometry ({len(self.scene_cache.gdf)} features)...")
            return self.scene_cache.gdf, self.scene_cache.bbox_utm

        ctx = multiprocessing.get_context("spawn")
        with ctx.Manager() as manager:
            event_q = manager.Queue()
            with ProcessPoolExecutor(max_workers=1, mp_context=ctx) as pool:
                fut = pool.submit(load_osm_data_mp, params, event_q)
                while not fut.done():
                    try:
                        kind, payload = event_q.get(timeout=0.1)
                        if kind == "log":
                            self._log(payload)
                        elif kind == "status":
                            pct, msg = payload
                            self._update_status(pct, msg)
                    except queue_mod.Empty:
                        pass

                # Drain any remaining messages before returning
                while True:
                    try:
                        kind, payload = event_q.get_nowait()
                        if kind == "log":
                            self._log(payload)
                        elif kind == "status":
                            pct, msg = payload
                            self._update_status(pct, msg)
                    except queue_mod.Empty:
                        break

                gdf, bbox_utm = fut.result()

        self.scene_cache.cache_key = cache_key
        self.scene_cache.gdf = gdf
        self.scene_cache.bbox_utm = bbox_utm
        return gdf, bbox_utm

    def _worker(self, params: StreetNightParams, stream_dir: str | None) -> None:
        try:
            t0 = time.time()
            gdf, bbox_utm = self._load_osm_in_subprocess(params)

            if stream_dir is None:
                self._update_status(
                    55,
                    f"Rendering seamless {params.grid_cols}x{params.grid_rows} canvas "
                    f"({params.total_width_px}x{params.total_height_px} px)...",
                )
                rgba = render_region_rgba(
                    gdf,
                    bbox_utm,
                    params.total_width_m,
                    params.total_height_m,
                    params.total_width_px,
                    params.total_height_px,
                    params,
                    log_fn=self._log,
                )
                preview_pil = Image.fromarray(rgba, mode="RGBA")
            else:
                mosaic_arr = stream_grid_tiles(
                    gdf, bbox_utm, params, stream_dir, status_fn=self._update_status
                )
                rgba = None
                preview_pil = Image.fromarray(mosaic_arr, mode="RGBA")

            elapsed = time.time() - t0
            self._log(
                f"Completed {params.grid_cols}x{params.grid_rows} "
                f"({params.total_tiles} tiles @ {params.img_size}px) in {elapsed:.2f}s."
            )
            self.root.after(
                0,
                lambda r=rgba, p=params, sd=stream_dir, img=preview_pil: self._on_complete(r, p, sd, img),
            )
        except Exception as e:
            self._log(f"ERROR: {traceback.format_exc()}")
            self.root.after(0, lambda err=str(e): self._on_error(err))

    def _on_complete(
        self, rgba, params: StreetNightParams, stream_dir: str | None, preview_pil: Image.Image
    ) -> None:
        self.is_running = False
        self.gen_btn.config(state=tk.NORMAL)
        self.generated_rgba = rgba
        self.generated_params = params
        self.streamed_export_dir = stream_dir

        if stream_dir:
            self.save_btn.config(state=tk.DISABLED, text="Streamed to Folder")
            self._update_status(100, f"Streamed {params.total_tiles} tiles + manifest to folder!")
            label = f"Streamed Mosaic ({params.grid_cols}×{params.grid_rows})"
        else:
            mode_tag = "RGB" if params.output_mode == "rgb_black" else "RGBA"
            btn_label = (
                f"Export {params.total_tiles} Grid PNGs"
                if params.total_tiles > 1
                else f"Save PNG ({mode_tag})"
            )
            self.save_btn.config(state=tk.NORMAL, text=btn_label)
            self._update_status(
                100,
                f"Ready! {params.grid_cols}×{params.grid_rows} "
                f"({params.total_tiles} tile{'s' if params.total_tiles > 1 else ''}, {mode_tag}).",
            )
            label = (
                f"{params.grid_cols}×{params.grid_rows} Grid "
                f"({params.total_width_px}×{params.total_height_px}px | {mode_tag})"
                if params.total_tiles > 1
                else f"Single Tile ({params.img_size}px | {mode_tag})"
            )

        self.notebook.select(1)
        self.preview_panel.set_image(
            preview_pil,
            params.grid_cols,
            params.grid_rows,
            label=label,
            tile_indexing=params.tile_indexing,
        )

    def _on_error(self, err_msg: str) -> None:
        self.is_running = False
        self.gen_btn.config(state=tk.NORMAL)
        self.throbber_lbl.config(text="✖")
        self.status_var.set("Error occurred (check Detailed Logs).")
        messagebox.showerror("Generation Error", err_msg)

    # ---------------- SINGLE OR GRID EXPORT ----------------
    def save_image(self) -> None:
        if self.generated_rgba is None or self.generated_params is None or self.is_running:
            return

        params = self.generated_params
        rgba_ref = self.generated_rgba
        cols, rows = params.grid_cols, params.grid_rows
        opaque_rgb = params.output_mode == "rgb_black"

        if cols == 1 and rows == 1:
            a, b = tile_label_coords(0, 0, 1, 1, params.tile_indexing)
            default_name = format_tile_filename(a, b, params.file_prefix)
            ft_label = "PNG Image (Opaque Black RGB)" if opaque_rgb else "PNG Image (Transparent RGBA)"
            path = filedialog.asksaveasfilename(
                defaultextension=".png",
                filetypes=[(ft_label, "*.png")],
                initialfile=default_name,
            )
            if not path:
                return
            self.save_btn.config(state=tk.DISABLED)
            self._update_status(50, f"Saving {os.path.basename(path)}...")

            def write_single():
                try:
                    save_rgba_png(path, rgba_ref, opaque_rgb=opaque_rgb)
                    self.root.after(
                        0,
                        lambda: (
                            self.save_btn.config(state=tk.NORMAL),
                            self._update_status(100, f"Saved: {os.path.basename(path)}"),
                        ),
                    )
                except Exception as e:
                    self.root.after(
                        0,
                        lambda err=str(e): (
                            self.save_btn.config(state=tk.NORMAL),
                            messagebox.showerror("Export Error", err),
                        ),
                    )

            threading.Thread(target=write_single, daemon=True).start()
            return

        out_dir = filedialog.askdirectory(
            title=f"Select Folder to Export {cols}x{rows} ({params.total_tiles}) Grid Tiles"
        )
        if not out_dir:
            return

        tile_px = rgba_ref.shape[1] // cols
        self.save_btn.config(state=tk.DISABLED)
        self.gen_btn.config(state=tk.DISABLED)

        def write_grid():
            try:
                tiles_meta = []
                total = params.total_tiles
                count = 0

                for r in range(rows):
                    for c in range(cols):
                        y0, y1 = r * tile_px, (r + 1) * tile_px
                        x0, x1 = c * tile_px, (c + 1) * tile_px
                        tile_arr = rgba_ref[y0:y1, x0:x1]

                        meta = build_tile_meta(r, c, params)
                        save_rgba_png(
                            os.path.join(out_dir, meta["filename"]),
                            tile_arr,
                            opaque_rgb=opaque_rgb,
                        )
                        tiles_meta.append(meta)

                        count += 1
                        pct = (count / total) * 100
                        fname = meta["filename"]
                        self.root.after(
                            0,
                            lambda p=pct, n=count, fn=fname: (
                                self.progress_var.set(p),
                                self.status_var.set(f"Exporting {n}/{total}: {fn}..."),
                            ),
                        )

                write_grid_manifest(out_dir, params, tiles_meta)

                def finish_ui():
                    self.save_btn.config(state=tk.NORMAL)
                    self.gen_btn.config(state=tk.NORMAL)
                    fa, fb = tile_label_coords(0, 0, cols, rows, params.tile_indexing)
                    la, lb = tile_label_coords(rows - 1, cols - 1, cols, rows, params.tile_indexing)
                    first_f = format_tile_filename(fa, fb, params.file_prefix)
                    last_f = format_tile_filename(la, lb, params.file_prefix)
                    self._update_status(100, f"Exported {count} tiles ({first_f} .. {last_f})")
                    messagebox.showinfo(
                        "Grid Export Complete",
                        f"Exported {count} seamless tiles ({first_f} to {last_f}) and "
                        f"'grid_manifest.json' to:\n{out_dir}",
                    )

                self.root.after(0, finish_ui)
            except Exception as e:
                self.root.after(
                    0,
                    lambda err=str(e): (
                        self.save_btn.config(state=tk.NORMAL),
                        self.gen_btn.config(state=tk.NORMAL),
                        messagebox.showerror("Export Error", err),
                    ),
                )

        threading.Thread(target=write_grid, daemon=True).start()