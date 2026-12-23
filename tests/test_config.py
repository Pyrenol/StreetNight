"""Tests for configuration defaults, normalization, and StreetNightParams serialization."""

from streetnight.config import (
    APP_NAME,
    CONFIG_SCHEMA_VERSION,
    MIN_GRID_DIM,
    StreetNightParams,
    normalize_output_mode,
    normalize_source_mode,
    normalize_tile_indexing,
)


def test_normalize_source_mode():
    assert normalize_source_mode("ONLINE") == "overpass"
    assert normalize_source_mode("  Local ") == "local"
    assert normalize_source_mode("geofabrik") == "geofabrik"
    assert normalize_source_mode("something-else") == "geofabrik"


def test_normalize_tile_indexing_and_output_mode():
    assert normalize_tile_indexing("top_left") == "top_left"
    assert normalize_tile_indexing("  CENTER ") == "center"
    assert normalize_tile_indexing("unknown") == "top_left"

    assert normalize_output_mode("rgba") == "rgba"
    assert normalize_output_mode("  RGB_BLACK ") == "rgb_black"
    assert normalize_output_mode("bmp") == "rgba"


def test_params_clamping_and_derived_properties():
    p = StreetNightParams(
        source_mode="online",
        tile_size_meters=0,
        meters_per_unit=0.0,
        grid_cols=0,
        grid_rows=-3,
        img_size=512,
        tile_indexing="invalid",
        output_mode="invalid",
        cool_ratio=1.8,
        building_density=-0.2,
        tight_bloom_weight=-1.0,
        wide_bloom_weight=-0.5,
    )
    assert p.source_mode == "overpass"
    assert p.tile_indexing == "top_left"
    assert p.output_mode == "rgba"
    assert p.cool_ratio == 1.0
    assert p.building_density == 0.0
    assert p.tight_bloom_weight == 0.0
    assert p.wide_bloom_weight == 0.0
    assert p.tile_size_meters == 1
    assert p.meters_per_unit == 1e-6
    assert p.grid_cols == MIN_GRID_DIM
    assert p.grid_rows == MIN_GRID_DIM
    assert p.total_tiles == 1
    assert p.total_width_m == 1
    assert p.total_height_m == 1
    assert p.total_width_px == 512
    assert p.total_height_px == 512

    low = StreetNightParams(cool_ratio=-0.5, building_density=2.5)
    assert low.cool_ratio == 0.0
    assert low.building_density == 1.0


def test_params_dict_roundtrip_and_unknown_keys():
    original = StreetNightParams(
        lat=35.0,
        lon=-120.0,
        grid_cols=2,
        grid_rows=3,
        seed=99,
        tile_indexing="center",
        output_mode="rgb_black",
        cool_ratio=0.25,
        include_highways=False,
        include_arterials=True,
        include_local_roads=False,
        include_buildings=False,
        building_density=0.4,
        tight_bloom_weight=1.1,
        wide_bloom_weight=0.05,
    )
    raw = original.to_dict()
    assert raw["generator"] == APP_NAME
    assert raw["schema_version"] == CONFIG_SCHEMA_VERSION

    restored = StreetNightParams.from_dict(raw)
    assert restored == original

    # Simulate partial/legacy preset with string numbers, explicit False, and unknown field
    loaded = StreetNightParams.from_dict(
        {
            "seed": "123",
            "img_size": "1024",
            "cool_ratio": "0.8",
            "include_buildings": False,
            "unknown_future_key": True,
        }
    )
    defaults = StreetNightParams()
    assert loaded.seed == 123
    assert loaded.img_size == 1024
    assert loaded.cool_ratio == 0.8
    assert loaded.include_buildings is False
    assert loaded.lat == defaults.lat
    assert loaded.source_mode == defaults.source_mode
    assert loaded.tile_indexing == defaults.tile_indexing
    assert loaded.output_mode == defaults.output_mode