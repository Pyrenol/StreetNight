"""Interactive map selector powered by tkintermapview with client-side Toner filtering."""

from __future__ import annotations

import io
import json
import math
import ssl
import threading
import time
import tkinter as tk
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from tkinter import ttk
from typing import Callable

from PIL import Image, ImageEnhance, ImageOps, ImageTk

try:
    import certifi
except ImportError:
    certifi = None

try:
    from tkintermapview import TkinterMapView
    HAS_MAPVIEW = True
except ImportError:
    HAS_MAPVIEW = False

from streetnight import __version__

OriginCallback = Callable[[float, float], None]
LogCallback = Callable[[str], None]

_OSM_USER_AGENT = f"StreetNight/{__version__} (+https://github.com/Pyrenol/StreetNight)"
_OSM_COPYRIGHT_URL = "https://www.openstreetmap.org/copyright"
_NOMINATIM_SEARCH_URL = "https://nominatim.openstreetmap.org/search"
_GEOCODE_TIMEOUT_S = 10.0
_GEOCODE_MIN_INTERVAL_S = 1.1


def _ssl_context() -> ssl.SSLContext | None:
    """Use certifi's CA bundle when available (helps frozen macOS/Windows builds)."""
    if certifi is not None:
        return ssl.create_default_context(cafile=certifi.where())
    return None


def geocode_place(
    query: str, timeout: float = _GEOCODE_TIMEOUT_S
) -> tuple[float, float, str] | None:
    """Query OpenStreetMap Nominatim once and return (lat, lon, display_name) or None."""
    params = urllib.parse.urlencode({"q": query, "format": "jsonv2", "limit": 1})
    url = f"{_NOMINATIM_SEARCH_URL}?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": _OSM_USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if not data:
        return None
    top = data[0]
    return float(top["lat"]), float(top["lon"]), str(top.get("display_name") or query)


def apply_toner_filter(img: Image.Image, dark_mode: bool = False) -> Image.Image:
    """Apply a fast high-contrast monochrome (Toner-like) filter to a map tile."""
    gray = ImageOps.grayscale(img)
    # Boost contrast so roads and coastlines pop cleanly
    gray = ImageEnhance.Contrast(gray).enhance(2.1)

    if dark_mode:
        # Invert to dark canvas and soften extreme whites/blacks slightly for Dark Mode
        gray = ImageOps.invert(gray)
        gray = gray.point(lambda v: int(16 + (v / 255.0) * 214))
    else:
        # Slightly tighten light-mode levels toward crisp paper white & ink black
        gray = gray.point(lambda v: int(max(0, min(255, (v - 18) * 1.12))))

    return gray.convert("RGB")


if HAS_MAPVIEW:
    class TonerMapView(TkinterMapView):
        """TkinterMapView subclass that optionally applies a client-side Toner filter."""

        def __init__(self, *args, map_style: str = "light", **kwargs) -> None:
            self.map_style = map_style
            super().__init__(*args, **kwargs)

        def set_map_style(self, map_style: str) -> None:
            if self.map_style == map_style:
                return
            self.map_style = map_style
            self.tile_image_cache.clear()
            for tile in self.canvas_tile_array:
                if tile is not None:
                    try:
                        tile.set_image(self.not_loaded_tile_image)
                    except Exception:
                        pass
            self.draw_initial_array()

        def request_image(self, zoom: int, x: int, y: int, db_cursor=None):
            cache_key = f"{self.map_style}_{zoom}_{x}_{y}"
            if cache_key in self.tile_image_cache:
                return self.tile_image_cache[cache_key]

            try:
                url = self.tile_server.format(x=x, y=y, z=zoom)
                req = urllib.request.Request(url, headers={"User-Agent": _OSM_USER_AGENT})
                with urllib.request.urlopen(req, timeout=10, context=_ssl_context()) as resp:
                    raw = resp.read()
                pil_img = Image.open(io.BytesIO(raw)).convert("RGB")
                if self.map_style != "colored":
                    pil_img = apply_toner_filter(pil_img, dark_mode=(self.map_style == "dark"))
                photo = ImageTk.PhotoImage(pil_img)
                self.tile_image_cache[cache_key] = photo
                return photo
            except Exception:
                return self.not_loaded_tile_image


class MapPanel(ttk.Frame):
    """Interactive map tab for picking the grid origin and previewing tile bounds."""

    def __init__(
        self,
        parent,
        initial_lat: float,
        initial_lon: float,
        on_origin_change: OriginCallback,
        log_fn: LogCallback,
        map_style: str = "light",
        **kwargs,
    ) -> None:
        super().__init__(parent, padding=6, **kwargs)

        self.on_origin_change = on_origin_change
        self.log_fn = log_fn
        self.map_overlays: list = []
        self.map_markers: list = []
        self.map_style = map_style
        self._last_grid_args: tuple[float, float, float, int, int] | None = None
        self._search_busy = False
        self._last_geocode_ts = 0.0
        self._geocode_cache: dict[str, tuple[float, float, str]] = {}
        self.map_widget = None

        if not HAS_MAPVIEW:
            ttk.Label(
                self,
                text=(
                    "Interactive map requires 'tkintermapview'.\n"
                    "Install via terminal:\n\n"
                    "pip install tkintermapview"
                ),
                justify=tk.CENTER,
            ).pack(expand=True)
            return

        search_bar = ttk.Frame(self)
        search_bar.pack(fill=tk.X, pady=(0, 6))

        ttk.Label(search_bar, text="Search Place:").pack(side=tk.LEFT, padx=(0, 6))
        self.search_var = tk.StringVar(value="Provo, Utah")
        search_entry = ttk.Entry(search_bar, textvariable=self.search_var)
        search_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        search_entry.bind("<Return>", lambda _e: self._search_map())

        self.search_btn = ttk.Button(
            search_bar, text="Go", width=11, command=self._search_map
        )
        self.search_btn.pack(side=tk.LEFT, padx=(0, 6))
        ttk.Label(
            search_bar, text="(Click or Right-click to set 0,0 origin)", style="Muted.TLabel"
        ).pack(side=tk.RIGHT)

        # Visible attribution bar packed at the bottom first so it never clips off-screen
        attr_bar = ttk.Frame(self)
        attr_bar.pack(side=tk.BOTTOM, fill=tk.X, pady=(4, 0))
        attr_lbl = ttk.Label(
            attr_bar,
            text="Map data © OpenStreetMap contributors (ODbL) — openstreetmap.org/copyright",
            style="Muted.TLabel",
            cursor="hand2",
        )
        attr_lbl.pack(side=tk.RIGHT)
        attr_lbl.bind("<Button-1>", lambda _e: webbrowser.open(_OSM_COPYRIGHT_URL))

        self.map_widget = TonerMapView(self, corner_radius=0, map_style=map_style)
        self.map_widget.pack(fill=tk.BOTH, expand=True)
        self.map_widget.set_position(initial_lat, initial_lon)
        self.map_widget.set_zoom(10)
        self.map_widget.add_left_click_map_command(self._handle_click)
        self.map_widget.add_right_click_menu_command(
            label="Set Grid Origin (0,0) Here",
            command=self._handle_click,
            pass_coords=True,
        )

    def set_map_style(self, map_style: str) -> None:
        """Switch map tiles and grid overlay colors ('light', 'dark', or 'colored')."""
        self.map_style = map_style
        if self.map_widget is not None:
            self.map_widget.set_map_style(map_style)
            if self._last_grid_args is not None:
                self.update_grid_box(*self._last_grid_args)

    def _handle_click(self, coords: tuple[float, float]) -> None:
        lat, lon = coords
        self.on_origin_change(round(lat, 6), round(lon, 6))

    def set_position(self, lat: float, lon: float) -> None:
        if self.map_widget is not None:
            self.map_widget.set_position(lat, lon)

    def _apply_search_result(
        self, query: str, lat: float, lon: float, display_name: str, cached: bool = False
    ) -> None:
        if self.map_widget is None:
            return
        self.map_widget.set_position(lat, lon)
        self.on_origin_change(round(lat, 6), round(lon, 6))
        tag = " (cached)" if cached else ""
        self.log_fn(f"Found '{query}'{tag}: {display_name} ({lat:.6f}, {lon:.6f})")

    def _search_map(self) -> None:
        if self.map_widget is None or self._search_busy:
            return
        query = self.search_var.get().strip()
        if not query:
            return

        cache_key = query.lower()
        if cache_key in self._geocode_cache:
            lat, lon, display_name = self._geocode_cache[cache_key]
            self._apply_search_result(query, lat, lon, display_name, cached=True)
            return

        self._search_busy = True
        self.search_btn.config(state=tk.DISABLED, text="Searching...")
        self.log_fn(f"Geocoding search: '{query}'...")

        threading.Thread(
            target=self._geocode_worker, args=(query, cache_key), daemon=True
        ).start()

    def _geocode_worker(self, query: str, cache_key: str) -> None:
        result: tuple[float, float, str] | None = None
        err_msg: str | None = None

        try:
            wait_s = _GEOCODE_MIN_INTERVAL_S - (time.monotonic() - self._last_geocode_ts)
            if wait_s > 0:
                time.sleep(wait_s)
            self._last_geocode_ts = time.monotonic()
            result = geocode_place(query)
        except urllib.error.HTTPError as exc:
            err_msg = f"Geocoding failed (HTTP {exc.code}): {exc.reason}"
        except Exception as exc:
            err_msg = f"Geocoding failed for '{query}': {exc}"

        def finish() -> None:
            try:
                if not self.winfo_exists():
                    return
            except tk.TclError:
                return
            self._search_busy = False
            self.search_btn.config(state=tk.NORMAL, text="Go")
            if err_msg is not None:
                self.log_fn(err_msg)
            elif result is None:
                self.log_fn(f"Location not found: '{query}'")
            else:
                lat, lon, display_name = result
                self._geocode_cache[cache_key] = result
                self._apply_search_result(query, lat, lon, display_name)

        try:
            self.after(0, finish)
        except tk.TclError:
            pass

    def update_grid_box(
        self,
        lat: float,
        lon: float,
        tile_m: float,
        cols: int,
        rows: int,
        tile_indexing: str = "top_left",
    ) -> None:
        self._last_grid_args = (lat, lon, tile_m, cols, rows, tile_indexing)

        if self.map_style == "dark":
            grid_outline = "#C98A3E"      # muted warm amber
            center_outline = "#FFC466"    # bright amber
            marker_text_color = "#F0F0F0"
            marker_outer = "#C97A1E"
            marker_circle = "#FFB347"
        elif self.map_style == "colored":
            grid_outline = "#D9480F"      # crisp orange-red over colored OSM
            center_outline = "#00B4D8"    # bright cyan
            marker_text_color = "#1A1A1A"
            marker_outer = "#A63603"
            marker_circle = "#FF6B35"
        else:
            grid_outline = "#4A7EB5"      # muted accent blue
            center_outline = "#005A9E"    # deep accent blue
            marker_text_color = "#1A1A1A"
            marker_outer = "#004E92"
            marker_circle = "#0067C0"

        if self.map_widget is None:
            return
        if tile_m <= 0 or not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
            return

        for obj in self.map_overlays:
            obj.delete()
        for m in self.map_markers:
            m.delete()
        self.map_overlays.clear()
        self.map_markers.clear()

        deg_per_m_lat = 1.0 / 111320.0
        deg_per_m_lon = 1.0 / (111320.0 * max(0.05, math.cos(math.radians(lat))))

        tile_dlat = tile_m * deg_per_m_lat
        tile_dlon = tile_m * deg_per_m_lon
        total_w_m = tile_m * cols
        total_h_m = tile_m * rows

        start_lon = lon - (tile_dlon * cols) / 2.0
        end_lon = start_lon + tile_dlon * cols
        top_lat = lat + (tile_dlat * rows) / 2.0
        bottom_lat = top_lat - tile_dlat * rows

        total_tiles = cols * rows
        if total_tiles <= 64:
            for r in range(rows):
                lat1 = top_lat - r * tile_dlat
                lat0 = lat1 - tile_dlat
                for c in range(cols):
                    lon0 = start_lon + c * tile_dlon
                    lon1 = lon0 + tile_dlon
                    is_center = cols % 2 == 1 and rows % 2 == 1 and r == rows // 2 and c == cols // 2
                    outline = center_outline if is_center else grid_outline
                    poly = self.map_widget.set_polygon(
                        [(lat1, lon0), (lat1, lon1), (lat0, lon1), (lat0, lon0)],
                        outline_color=outline,
                        fill_color="",
                        border_width=3 if is_center else 2,
                    )
                    self.map_overlays.append(poly)
        else:
            # Lightweight outer box + grid lines for large grids (up to 20x20)
            outer = self.map_widget.set_polygon(
                [(top_lat, start_lon), (top_lat, end_lon), (bottom_lat, end_lon), (bottom_lat, start_lon)],
                outline_color=grid_outline,
                fill_color="",
                border_width=2,
            )
            self.map_overlays.append(outer)
            for c in range(1, cols):
                gx = start_lon + c * tile_dlon
                self.map_overlays.append(
                    self.map_widget.set_path([(top_lat, gx), (bottom_lat, gx)], color=grid_outline, width=1)
                )
            for r in range(1, rows):
                gy = top_lat - r * tile_dlat
                self.map_overlays.append(
                    self.map_widget.set_path([(gy, start_lon), (gy, end_lon)], color=grid_outline, width=1)
                )

        single_label = "0_0" if tile_indexing == "center" else "1_1"
        label_txt = (
            f"{cols}x{rows} Grid ({total_tiles} tiles | {total_w_m / 1000:.1f}x{total_h_m / 1000:.1f} km)"
            if total_tiles > 1
            else f"{tile_m:.0f}m Tile ({single_label})"
        )
        self.map_markers.append(
            self.map_widget.set_marker(
                lat,
                lon,
                text=label_txt,
                text_color=marker_text_color,
                marker_color_circle=marker_circle,
                marker_color_outside=marker_outer,
            )
        )