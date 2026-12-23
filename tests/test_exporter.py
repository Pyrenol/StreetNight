"""Tests for filename sanitization, tile indexing, manifests, preset I/O, and PNG export."""

import json

import numpy as np
from PIL import Image

from streetnight.config import StreetNightParams
from streetnight.exporter import (
    build_tile_meta,
    format_tile_filename,
    load_preset,
    save_preset,
    save_rgba_png,
    tile_label_coords,
    write_grid_manifest,
)


def test_format_tile_filename_sanitizes_prefix():
    assert format_tile_filename(1, 2) == "1_2.png"
    assert format_tile_filename(2, 3, 'city<>:"/\\|?*_') == "city_2_3.png"


def test_tile_label_coords_top_left_and_center():
    assert tile_label_coords(0, 0, 1, 1, "top_left") == (1, 1)
    assert tile_label_coords(0, 0, 1, 1, "center") == (0, 0)

    # Center indexing uses (x, z) = (col - cols//2, row - rows//2)
    assert tile_label_coords(0, 0, 3, 3, "center") == (-1, -1)
    assert tile_label_coords(1, 1, 3, 3, "center") == (0, 0)
    assert tile_label_coords(0, 2, 3, 3, "center") == (1, -1)
    assert tile_label_coords(2, 2, 3, 3, "center") == (1, 1)

    assert tile_label_coords(0, 0, 2, 2, "center") == (-1, -1)
    assert tile_label_coords(1, 1, 2, 2, "center") == (0, 0)


def test_build_tile_meta_and_manifest(tmp_path):
    params = StreetNightParams(
        lat=40.0,
        lon=-111.0,
        tile_size_meters=1000,
        meters_per_unit=2.0,
        grid_cols=2,
        grid_rows=2,
        img_size=256,
        file_prefix="t_",
    )
    top_left = build_tile_meta(0, 0, params)
    bottom_right = build_tile_meta(1, 1, params)

    assert top_left["filename"] == "t_1_1.png"
    assert top_left["tile_x"] == -1
    assert top_left["tile_z"] == -1
    assert top_left["grid_offset_x"] == -0.5
    assert top_left["grid_offset_z"] == -0.5
    assert top_left["world_center_meters_x"] == -500.0
    assert top_left["unit_center_x"] == -250.0

    assert bottom_right["filename"] == "t_2_2.png"
    assert bottom_right["world_center_meters_x"] == 500.0
    assert bottom_right["world_center_meters_z"] == 500.0

    tiles = [
        build_tile_meta(r, c, params)
        for r in range(params.grid_rows)
        for c in range(params.grid_cols)
    ]
    manifest_path = write_grid_manifest(str(tmp_path), params, tiles)
    data = json.loads((tmp_path / "grid_manifest.json").read_text(encoding="utf-8"))

    assert manifest_path.endswith("grid_manifest.json")
    assert data["grid_dim"] == "2x2"
    assert data["total_tiles"] == 4
    assert data["tile_size_units"] == 500.0
    assert data["indexing"] == "1-based top-left (row_col)"
    assert data["output_mode"] == "rgba"
    assert len(data["tiles"]) == 4


def test_build_tile_meta_and_manifest_center_rgb_black(tmp_path):
    params = StreetNightParams(
        tile_size_meters=1000,
        grid_cols=3,
        grid_rows=3,
        img_size=128,
        file_prefix="m_",
        tile_indexing="center",
        output_mode="rgb_black",
    )
    top_right = build_tile_meta(0, 2, params)
    center = build_tile_meta(1, 1, params)

    assert top_right["filename"] == "m_1_-1.png"
    assert top_right["row"] == 1
    assert top_right["col"] == 3
    assert top_right["tile_x"] == 1
    assert top_right["tile_z"] == -1
    assert center["filename"] == "m_0_0.png"
    assert center["tile_x"] == 0
    assert center["tile_z"] == 0

    tiles = [
        build_tile_meta(r, c, params)
        for r in range(params.grid_rows)
        for c in range(params.grid_cols)
    ]
    write_grid_manifest(str(tmp_path), params, tiles)
    data = json.loads((tmp_path / "grid_manifest.json").read_text(encoding="utf-8"))

    assert data["indexing"] == "0-based center (x_z)"
    assert data["output_mode"] == "rgb_black"


def test_preset_roundtrip(tmp_path):
    params = StreetNightParams(seed=77, road_spacing=42.5, file_prefix="metro_")
    preset_path = tmp_path / "preset.json"
    save_preset(str(preset_path), params)

    loaded = load_preset(str(preset_path))
    assert loaded.seed == 77
    assert loaded.road_spacing == 42.5
    assert loaded.file_prefix == "metro_"


def test_save_rgba_png_preserves_channels_and_unicode_path(tmp_path):
    rgba = np.array(
        [
            [[255, 128, 0, 255], [10, 20, 30, 128]],
            [[0, 200, 255, 64], [0, 0, 0, 0]],
        ],
        dtype=np.uint8,
    )
    out_path = tmp_path / "café_1_1.png"
    save_rgba_png(str(out_path), rgba)

    assert out_path.is_file()
    with Image.open(out_path) as img:
        assert img.mode == "RGBA"
        decoded = np.array(img.convert("RGBA"))
    assert np.array_equal(decoded, rgba)


def test_save_rgba_png_opaque_rgb_mode(tmp_path):
    rgba = np.array(
        [
            [[255, 128, 0, 255], [10, 20, 30, 128]],
            [[0, 200, 255, 64], [12, 34, 56, 0]],
        ],
        dtype=np.uint8,
    )
    out_path = tmp_path / "opaque_rgb.png"
    save_rgba_png(str(out_path), rgba, opaque_rgb=True)

    assert out_path.is_file()
    with Image.open(out_path) as img:
        assert img.mode == "RGB"
        assert img.size == (2, 2)
        decoded = np.array(img)
    assert np.array_equal(decoded, rgba[..., :3])