"""Tests for synthetic sample city rendering, filters, bloom, cleanup, and tiled streaming."""

import json

import geopandas as gpd
import numpy as np
from PIL import Image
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


def _empty_cloud() -> LightCloud:
    return LightCloud(
        xs=np.empty(0, dtype=np.float64),
        ys=np.empty(0, dtype=np.float64),
        is_major=np.empty(0, dtype=bool),
        base_bright_unit=np.empty(0, dtype=np.float32),
        tier_mult=np.empty(0, dtype=np.float32),
    )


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
    rgba = render_from_lights(
        _empty_cloud(), box(-100, -100, 100, 100), 200.0, 200.0, 64, 64, StreetNightParams()
    )
    assert rgba.shape == (64, 64, 4)
    assert rgba.dtype == np.uint8
    assert np.all(rgba == 0)


def test_render_empty_light_cloud_rgb_black_is_opaque():
    rgba = render_from_lights(
        _empty_cloud(),
        box(-100, -100, 100, 100),
        200.0,
        200.0,
        64,
        64,
        StreetNightParams(output_mode="rgb_black"),
    )
    assert rgba.shape == (64, 64, 4)
    assert rgba.dtype == np.uint8
    assert np.all(rgba[..., :3] == 0)
    assert np.all(rgba[..., 3] == 255)


def test_road_tier_and_building_filters():
    scene, _ = build_sample_city()
    base = build_light_cloud(scene, StreetNightParams(seed=42))

    no_hw = build_light_cloud(scene, StreetNightParams(seed=42, include_highways=False))
    no_art = build_light_cloud(scene, StreetNightParams(seed=42, include_arterials=False))
    no_loc = build_light_cloud(scene, StreetNightParams(seed=42, include_local_roads=False))
    no_bldg = build_light_cloud(scene, StreetNightParams(seed=42, include_buildings=False))
    none_all = build_light_cloud(
        scene,
        StreetNightParams(
            seed=42,
            include_highways=False,
            include_arterials=False,
            include_local_roads=False,
            include_buildings=False,
        ),
    )

    assert 0 < no_hw.count < base.count
    assert 0 < no_art.count < base.count
    assert 0 < no_loc.count < base.count
    assert 0 < no_bldg.count < base.count
    assert none_all.count == 0

    bldg_full = build_light_cloud(
        scene,
        StreetNightParams(
            seed=42,
            include_highways=False,
            include_arterials=False,
            include_local_roads=False,
            include_buildings=True,
            building_density=1.0,
        ),
    )
    bldg_half = build_light_cloud(
        scene,
        StreetNightParams(
            seed=42,
            include_highways=False,
            include_arterials=False,
            include_local_roads=False,
            include_buildings=True,
            building_density=0.5,
        ),
    )
    bldg_zero = build_light_cloud(
        scene,
        StreetNightParams(
            seed=42,
            include_highways=False,
            include_arterials=False,
            include_local_roads=False,
            include_buildings=True,
            building_density=0.0,
        ),
    )

    assert bldg_zero.count == 0
    assert 0 < bldg_half.count < bldg_full.count


def test_cool_ratio_shifts_color_balance():
    xs = np.linspace(-400.0, 400.0, 10)
    ys = np.zeros(10, dtype=np.float64)
    lights = LightCloud(
        xs=xs,
        ys=ys,
        is_major=np.ones(10, dtype=bool),
        base_bright_unit=np.full(10, 0.5, dtype=np.float32),
        tier_mult=np.ones(10, dtype=np.float32),
    )
    bbox = box(-500, -500, 500, 500)

    warm_params = StreetNightParams(
        img_size=200,
        color_var=0.0,
        cool_ratio=0.0,
        light_radius_m=10.0,
        size_var=0.0,
        tight_bloom_weight=0.0,
        wide_bloom_weight=0.0,
        output_mode="rgb_black",
    )
    cool_params = StreetNightParams(
        img_size=200,
        color_var=0.0,
        cool_ratio=1.0,
        light_radius_m=10.0,
        size_var=0.0,
        tight_bloom_weight=0.0,
        wide_bloom_weight=0.0,
        output_mode="rgb_black",
    )

    warm = render_from_lights(lights, bbox, 1000.0, 1000.0, 200, 200, warm_params)
    cool = render_from_lights(lights, bbox, 1000.0, 1000.0, 200, 200, cool_params)

    warm_sum = warm[..., :3].astype(np.float64).sum(axis=(0, 1))
    cool_sum = cool[..., :3].astype(np.float64).sum(axis=(0, 1))
    assert not np.array_equal(warm, cool)
    assert warm_sum[0] > 0 and cool_sum[0] > 0
    assert (cool_sum[2] / cool_sum[0]) > (warm_sum[2] / warm_sum[0])


def test_bloom_weights_control_halo():
    lights = LightCloud(
        xs=np.array([0.0], dtype=np.float64),
        ys=np.array([0.0], dtype=np.float64),
        is_major=np.array([True]),
        base_bright_unit=np.array([2.0], dtype=np.float32),
        tier_mult=np.array([1.0], dtype=np.float32),
    )
    bbox = box(-100, -100, 100, 100)
    common = dict(
        img_size=200,
        light_radius_m=8.0,
        size_var=0.0,
        intensity=2.0,
        tight_bloom_m=6.0,
        wide_bloom_m=20.0,
        output_mode="rgb_black",
    )

    no_bloom = render_from_lights(
        lights,
        bbox,
        200.0,
        200.0,
        200,
        200,
        StreetNightParams(tight_bloom_weight=0.0, wide_bloom_weight=0.0, **common),
    )
    tight_only = render_from_lights(
        lights,
        bbox,
        200.0,
        200.0,
        200,
        200,
        StreetNightParams(tight_bloom_weight=1.5, wide_bloom_weight=0.0, **common),
    )
    wide_only = render_from_lights(
        lights,
        bbox,
        200.0,
        200.0,
        200,
        200,
        StreetNightParams(tight_bloom_weight=0.0, wide_bloom_weight=1.5, **common),
    )

    yy, xx = np.ogrid[:200, :200]
    dist = np.hypot(xx - 100, yy - 100)
    ring_near = (dist >= 10) & (dist <= 16)
    ring_far = (dist >= 25) & (dist <= 45)

    assert no_bloom[ring_near, :3].sum() == 0
    assert no_bloom[ring_far, :3].sum() == 0
    assert tight_only[ring_near, :3].sum() > 0
    assert wide_only[ring_far, :3].sum() > 0
    assert wide_only[ring_far, :3].sum() > tight_only[ring_far, :3].sum()


def test_rgb_black_mode_opaque_and_ignores_alpha_boost():
    scene, bbox_utm = build_sample_city()
    minx, miny, maxx, maxy = bbox_utm.bounds
    lights = build_light_cloud(scene, StreetNightParams(img_size=128, seed=42))

    low_a = render_from_lights(
        lights,
        bbox_utm,
        maxx - minx,
        maxy - miny,
        128,
        128,
        StreetNightParams(img_size=128, seed=42, output_mode="rgb_black", alpha_boost=0.4),
    )
    high_a = render_from_lights(
        lights,
        bbox_utm,
        maxx - minx,
        maxy - miny,
        128,
        128,
        StreetNightParams(img_size=128, seed=42, output_mode="rgb_black", alpha_boost=3.0),
    )

    assert np.all(low_a[..., 3] == 255)
    assert low_a[..., :3].max() > 0
    assert np.array_equal(low_a, high_a)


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
    assert manifest["output_mode"] == "rgba"
    assert len(manifest["tiles"]) == 4


def test_stream_grid_tiles_center_indexing_and_rgb_black(tmp_path):
    params = StreetNightParams(
        tile_size_meters=1000,
        grid_cols=2,
        grid_rows=2,
        img_size=64,
        tile_indexing="center",
        output_mode="rgb_black",
    )
    gdf = gpd.GeoDataFrame(
        {"highway": ["motorway"], "geometry": [LineString([(-900, -900), (900, 900)])]},
        crs="EPSG:32612",
    )
    stream_grid_tiles(gdf, box(-1000, -1000, 1000, 1000), params, str(tmp_path))

    for name in ("-1_-1.png", "0_-1.png", "-1_0.png", "0_0.png"):
        path = tmp_path / name
        assert path.is_file()
        with Image.open(path) as img:
            assert img.mode == "RGB"
            assert img.size == (64, 64)

    manifest = json.loads((tmp_path / "grid_manifest.json").read_text(encoding="utf-8"))
    assert manifest["indexing"] == "0-based center (x_z)"
    assert manifest["output_mode"] == "rgb_black"


def test_estimate_safe_workers_bounds():
    workers = estimate_safe_workers(512)
    assert isinstance(workers, int)
    assert 1 <= workers <= 4


def test_straight_alpha_invariant_and_subpixel_lights():
    lights = LightCloud(
        xs=np.array([0.0], dtype=np.float64),
        ys=np.array([0.0], dtype=np.float64),
        is_major=np.array([False]),
        base_bright_unit=np.array([1.5], dtype=np.float32),
        tier_mult=np.array([1.0], dtype=np.float32),
    )
    # 2000m across 100px => 0.05 px/m => 4m radius is 0.2px (< 0.75px sub-pixel branch)
    params = StreetNightParams(light_radius_m=4.0, img_size=100)
    rgba = render_from_lights(lights, box(-1000, -1000, 1000, 1000), 2000.0, 2000.0, 100, 100, params)

    assert rgba[..., 3].max() > 0
    zero_alpha = rgba[..., 3] == 0
    assert np.all(rgba[zero_alpha, :3] == 0)


def test_stream_grid_tiles_border_continuity(tmp_path):
    params = StreetNightParams(
        tile_size_meters=1000,
        grid_cols=2,
        grid_rows=1,
        img_size=128,
        wide_bloom_m=40.0,
    )
    gdf = gpd.GeoDataFrame(
        {"highway": ["motorway"], "geometry": [LineString([(-800, 0), (800, 0)])]},
        crs="EPSG:32612",
    )
    stream_grid_tiles(gdf, box(-1000, -500, 1000, 500), params, str(tmp_path))

    left = np.array(Image.open(tmp_path / "1_1.png"))
    right = np.array(Image.open(tmp_path / "1_2.png"))
    seam_diff = np.abs(left[:, -1, 3].astype(np.int16) - right[:, 0, 3].astype(np.int16))
    assert seam_diff.max() <= 35