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


def save_rgba_png(filepath: str, rgba_arr: np.ndarray) -> None:
    """Write an RGBA uint8 NumPy array to a PNG file safely (supports Unicode paths)."""
    bgra = cv2.cvtColor(rgba_arr, cv2.COLOR_RGBA2BGRA)
    ok, encoded = cv2.imencode(".png", bgra)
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

    return {
        "filename": format_tile_filename(row_1, col_1, params.file_prefix),
        "row": row_1,
        "col": col_1,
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
        "origin_lat": float(params.lat),
        "origin_lon": float(params.lon),
        "grid_dim": f"{params.grid_cols}x{params.grid_rows}",
        "total_tiles": params.total_tiles,
        "tile_size_meters": params.tile_size_meters,
        "meters_per_unit": params.meters_per_unit,
        "tile_size_units": params.tile_size_meters / params.meters_per_unit,
        "tile_resolution_px": params.img_size,
        "indexing": "1-based top-left (row_col)",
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