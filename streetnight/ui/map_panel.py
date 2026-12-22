"""Interactive map selector powered by tkintermapview with client-side Toner filtering."""

from __future__ import annotations

import io
import math
import tkinter as tk
import urllib.request
from tkinter import ttk
from typing import Callable

import osmnx as ox
from PIL import Image, ImageEnhance, ImageOps, ImageTk

try:
    from tkintermapview import TkinterMapView
    HAS_MAPVIEW = True
except ImportError:
    HAS_MAPVIEW = False
    
from streetnight import __version__

OriginCallback = Callable[[float, float], None]
LogCallback = Callable[[str], None]

_OSM_USER_AGENT = f"StreetNight/{__version__} (+desktop-osm-renderer)"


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
                with urllib.request.urlopen(req, timeout=10) as resp:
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

        ttk.Label(search_bar, text="Search Place / Airport:").pack(side=tk.LEFT, padx=(0, 6))
        self.search_var = tk.StringVar(value="Provo, Utah")
        search_entry = ttk.Entry(search_bar, textvariable=self.search_var)
        search_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        search_entry.bind("<Return>", lambda _e: self._search_map())

        ttk.Button(search_bar, text="Go", width=8, command=self._search_map).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Label(
            search_bar, text="(Click or Right-click to set 0,0 origin)", style="Muted.TLabel"
        ).pack(side=tk.RIGHT)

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

    def _search_map(self) -> None:
        if self.map_widget is None:
            return
        query = self.search_var.get().strip()
        if not query:
            return
        self.log_fn(f"Geocoding search: '{query}'...")
        res = self.map_widget.set_address(query)
        if res:
            lat, lon = self.map_widget.get_position()
            self.on_origin_change(round(lat, 6), round(lon, 6))
            self.log_fn(f"Found '{query}' at {lat:.6f}, {lon:.6f}")
            return

        try:
            lat, lon = ox.geocode(query)
            self.map_widget.set_position(lat, lon)
            self.on_origin_change(round(lat, 6), round(lon, 6))
            self.log_fn(f"Found '{query}' via Nominatim at {lat:.6f}, {lon:.6f}")
        except Exception:
            self.log_fn(f"Location not found: '{query}'")

    def update_grid_box(self, lat: float, lon: float, tile_m: float, cols: int, rows: int) -> None:
        self._last_grid_args = (lat, lon, tile_m, cols, rows)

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

        label_txt = (
            f"{cols}x{rows} Grid ({total_tiles} tiles | {total_w_m / 1000:.1f}x{total_h_m / 1000:.1f} km)"
            if total_tiles > 1
            else f"{tile_m:.0f}m Tile (1_1)"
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