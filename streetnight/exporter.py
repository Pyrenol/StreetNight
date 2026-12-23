"""PNG export, filename formatting, preset I/O, and grid_manifest.json builder."""

from __future__ import annotations

import json
import os
import cv2
import numpy as np

from streetnight.config import APP_NAME, StreetNightParams

_INVALID_FILENAME_CHARS = '<>:"/\\|?*'


def format_tile_filename(row_1based: int, col_1based: int, prefix: str = "") -> str:
    """Return a filesystem-safe tile filename such as '1_1.png' or 'city_1_1.png'."""
    clean_prefix = "".join(ch for ch in prefix if ch not in _INVALID_FILENAME_CHARS)
    return f"{clean_prefix}{row_1based}_{col_1based}.png"

def tile_label_coords(
    row_0based: int, col_0based: int, cols: int, rows: int, indexing: str = "top_left"
) -> tuple[int, int]:
    """Return the filename coordinate pair for a tile based on indexing mode."""
    if indexing == "center":
        return col_0based - (cols // 2), row_0based - (rows // 2)
    return row_0based + 1, col_0based + 1

def save_rgba_png(filepath: str, rgba_arr: np.ndarray, opaque_rgb: bool = False) -> None:
    """Write a uint8 RGBA (or opaque 3-channel RGB) NumPy array to PNG safely (Unicode paths)."""
    converted = (
        cv2.cvtColor(rgba_arr, cv2.COLOR_RGBA2BGR)
        if opaque_rgb
        else cv2.cvtColor(rgba_arr, cv2.COLOR_RGBA2BGRA)
    )
    ok, encoded = cv2.imencode(".png", converted)
    if not ok:
        raise IOError(f"OpenCV failed to encode PNG: {filepath}")
    # Using tofile() avoids cv2.imwrite's silent failure on non-ASCII Windows paths
    encoded.tofile(filepath)


def build_tile_meta(
    row_0based: int,
    col_0based: int,
    params: StreetNightParams,
) -> dict:
    """Build the manifest metadata entry for a single grid tile."""
    row_1 = row_0based + 1
    col_1 = col_0based + 1
    half_col_off = (params.grid_cols - 1) / 2.0
    half_row_off = (params.grid_rows - 1) / 2.0
    rel_x = col_0based - half_col_off
    rel_z = row_0based - half_row_off
    world_x = rel_x * params.tile_size_meters
    world_z = rel_z * params.tile_size_meters
    first_idx, second_idx = tile_label_coords(
        row_0based, col_0based, params.grid_cols, params.grid_rows, params.tile_indexing
    )

    return {
        "filename": format_tile_filename(first_idx, second_idx, params.file_prefix),
        "row": row_1,
        "col": col_1,
        "tile_x": col_0based - (params.grid_cols // 2),
        "tile_z": row_0based - (params.grid_rows // 2),
        "grid_offset_x": rel_x,
        "grid_offset_z": rel_z,
        "world_center_meters_x": world_x,
        "world_center_meters_z": world_z,
        "unit_center_x": world_x / params.meters_per_unit,
        "unit_center_z": world_z / params.meters_per_unit,
    }


def build_grid_manifest(params: StreetNightParams, tiles: list[dict]) -> dict:
    """Build the top-level grid_manifest.json dictionary."""
    return {
        "generator": APP_NAME,
        "attribution": "Map data © OpenStreetMap contributors (ODbL) — https://www.openstreetmap.org/copyright",
        "origin_lat": float(params.lat),
        "origin_lon": float(params.lon),
        "grid_dim": f"{params.grid_cols}x{params.grid_rows}",
        "total_tiles": params.total_tiles,
        "tile_size_meters": params.tile_size_meters,
        "meters_per_unit": params.meters_per_unit,
        "tile_size_units": params.tile_size_meters / params.meters_per_unit,
        "tile_resolution_px": params.img_size,
        "indexing": (
            "0-based center (x_z)"
            if params.tile_indexing == "center"
            else "1-based top-left (row_col)"
        ),
        "output_mode": params.output_mode,
        "tiles": tiles,
    }


def write_grid_manifest(out_dir: str, params: StreetNightParams, tiles: list[dict]) -> str:
    """Write grid_manifest.json into out_dir and return its path."""
    manifest_path = os.path.join(out_dir, "grid_manifest.json")
    manifest = build_grid_manifest(params, tiles)
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    return manifest_path


def save_preset(filepath: str, params: StreetNightParams) -> None:
    """Save a StreetNightParams object to a JSON preset file."""
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(params.to_dict(), f, indent=2)


def load_preset(filepath: str) -> StreetNightParams:
    """Load a StreetNightParams object from a JSON preset file."""
    with open(filepath, "r", encoding="utf-8") as f:
        raw = json.load(f)
    return StreetNightParams.from_dict(raw)