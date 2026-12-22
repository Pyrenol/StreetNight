"""Tests for synthetic sample city rendering, geometry cleanup, and tiled streaming."""

import json

import geopandas as gpd
import numpy as np
from shapely.geometry import LineString, Polygon, box

from streetnight.config import StreetNightParams
from streetnight.data_loader import clean_and_filter_gdf
from streetnight.renderer import (
    LightCloud,
    build_light_cloud,
    estimate_safe_workers,
    render_from_lights,
    stream_grid_tiles,
)
from streetnight.sample_city import build_sample_city


def test_sample_city_render_is_deterministic_and_non_empty():
    scene, bbox_utm = build_sample_city()
    assert len(scene.roads) > 0
    assert scene.b_cx.size > 0
    assert scene.b_bounds.shape == (scene.b_cx.size, 4)

    params = StreetNightParams(img_size=128, seed=42)
    lights_a = build_light_cloud(scene, params)
    lights_b = build_light_cloud(scene, params)
    lights_other = build_light_cloud(scene, StreetNightParams(img_size=128, seed=99))

    assert lights_a.count > 0
    assert np.array_equal(lights_a.xs, lights_b.xs)
    assert np.array_equal(lights_a.ys, lights_b.ys)
    assert not np.array_equal(lights_a.xs, lights_other.xs)

    minx, miny, maxx, maxy = bbox_utm.bounds
    rgba_a = render_from_lights(lights_a, bbox_utm, maxx - minx, maxy - miny, 128, 128, params)
    rgba_b = render_from_lights(lights_b, bbox_utm, maxx - minx, maxy - miny, 128, 128, params)

    assert rgba_a.shape == (128, 128, 4)
    assert rgba_a.dtype == np.uint8
    assert rgba_a[..., 3].max() > 0
    assert np.array_equal(rgba_a, rgba_b)


def test_render_empty_light_cloud_returns_transparent():
    empty = LightCloud(
        xs=np.empty(0, dtype=np.float64),
        ys=np.empty(0, dtype=np.float64),
        is_major=np.empty(0, dtype=bool),
        base_bright_unit=np.empty(0, dtype=np.float32),
        tier_mult=np.empty(0, dtype=np.float32),
    )
    rgba = render_from_lights(
        empty, box(-100, -100, 100, 100), 200.0, 200.0, 64, 64, StreetNightParams()
    )
    assert rgba.shape == (64, 64, 4)
    assert rgba.dtype == np.uint8
    assert np.all(rgba == 0)


def test_clean_and_filter_gdf_drops_invalid_and_outside():
    # Self-intersecting bowtie polygon inside bbox, empty polygon, None, and outside polygon
    bowtie = Polygon([(0, 0), (10, 10), (10, 0), (0, 10), (0, 0)])
    gdf = gpd.GeoDataFrame(
        {"geometry": [bowtie, Polygon(), None, box(500, 500, 550, 550)]},
        crs="EPSG:32612",
    )
    cleaned = clean_and_filter_gdf(gdf, box(-50, -50, 50, 50))
    assert len(cleaned) == 1
    assert cleaned.geometry.iloc[0].is_valid


def test_stream_grid_tiles_writes_tiles_and_manifest(tmp_path):
    params = StreetNightParams(
        tile_size_meters=1000,
        grid_cols=2,
        grid_rows=2,
        img_size=64,
        file_prefix="s_",
    )
    gdf = gpd.GeoDataFrame(
        {
            "highway": ["motorway", None],
            "building": [None, "yes"],
            "geometry": [
                LineString([(-900, -900), (900, 900)]),
                box(-200, -200, 200, 200),
            ],
        },
        crs="EPSG:32612",
    )
    bbox_utm = box(-1000, -1000, 1000, 1000)

    mosaic = stream_grid_tiles(gdf, bbox_utm, params, str(tmp_path))
    assert mosaic.ndim == 3 and mosaic.shape[2] == 4
    assert mosaic.shape[0] == mosaic.shape[1]

    for r in (1, 2):
        for c in (1, 2):
            assert (tmp_path / f"s_{r}_{c}.png").is_file()

    manifest = json.loads((tmp_path / "grid_manifest.json").read_text(encoding="utf-8"))
    assert manifest["total_tiles"] == 4
    assert len(manifest["tiles"]) == 4


def test_estimate_safe_workers_bounds():
    workers = estimate_safe_workers(512)
    assert isinstance(workers, int)
    assert 1 <= workers <= 4