"""Tests for configuration defaults, normalization, and StreetNightParams serialization."""

from streetnight.config import (
    APP_NAME,
    CONFIG_SCHEMA_VERSION,
    MIN_GRID_DIM,
    StreetNightParams,
    normalize_source_mode,
)


def test_normalize_source_mode():
    assert normalize_source_mode("ONLINE") == "overpass"
    assert normalize_source_mode("  Local ") == "local"
    assert normalize_source_mode("geofabrik") == "geofabrik"
    assert normalize_source_mode("something-else") == "geofabrik"


def test_params_clamping_and_derived_properties():
    p = StreetNightParams(
        source_mode="online",
        tile_size_meters=0,
        meters_per_unit=0.0,
        grid_cols=0,
        grid_rows=-3,
        img_size=512,
    )
    assert p.source_mode == "overpass"
    assert p.tile_size_meters == 1
    assert p.meters_per_unit == 1e-6
    assert p.grid_cols == MIN_GRID_DIM
    assert p.grid_rows == MIN_GRID_DIM
    assert p.total_tiles == 1
    assert p.total_width_m == 1
    assert p.total_height_m == 1
    assert p.total_width_px == 512
    assert p.total_height_px == 512


def test_params_dict_roundtrip_and_unknown_keys():
    raw = StreetNightParams(lat=35.0, lon=-120.0, grid_cols=2, grid_rows=3, seed=99).to_dict()
    assert raw["generator"] == APP_NAME
    assert raw["schema_version"] == CONFIG_SCHEMA_VERSION

    # Simulate partial/legacy preset with string numbers and an unknown field
    loaded = StreetNightParams.from_dict(
        {
            "seed": "123",
            "img_size": "1024",
            "unknown_future_key": True,
        }
    )
    defaults = StreetNightParams()
    assert loaded.seed == 123
    assert loaded.img_size == 1024
    assert loaded.lat == defaults.lat
    assert loaded.source_mode == defaults.source_mode