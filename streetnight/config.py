"""Configuration, constants, palettes, paths, and parameter schema for StreetNight."""

from __future__ import annotations

import os
import sys
from dataclasses import asdict, dataclass, fields
import numpy as np

APP_NAME = "StreetNight"
APP_TITLE = "StreetNight — Procedural OSM Night Texture Generator"
CONFIG_SCHEMA_VERSION = 1

# Priority order used by the UI and defaults
SOURCE_MODES: tuple[str, ...] = ("geofabrik", "local", "overpass")

TILE_INDEXING_MODES: tuple[str, ...] = ("top_left", "center")
OUTPUT_MODES: tuple[str, ...] = ("rgba", "rgb_black")

GEOFABRIK_INDEX_URL = "https://download.geofabrik.de/index-v1.json"
GEOFABRIK_INDEX_MAX_AGE_DAYS = 7
GEOFABRIK_LARGE_FILE_WARN_MB = 500

OVERPASS_TIMEOUT_S = 180
OVERPASS_MIRRORS: tuple[str, ...] = (
    "https://overpass-api.de/api",
    "https://overpass.kumi.systems/api",
    "https://maps.mail.ru/osm/tools/overpass/api",
)

ALLOWED_HIGHWAYS: tuple[str, ...] = (
    "motorway",
    "trunk",
    "primary",
    "secondary",
    "tertiary",
    "residential",
)

OSM_TAGS: dict[str, list[str] | bool] = {
    "highway": list(ALLOWED_HIGHWAYS),
    "building": True,
}

VALID_RESOLUTIONS: tuple[int, ...] = (64, 128, 256, 512, 1024, 2048, 4096, 8192)
LIVE_SAMPLE_SIZES_M: tuple[int, ...] = (1024, 2048, 4096)
LIVE_SAMPLE_RESOLUTIONS: tuple[int, ...] = (256, 384, 512)

MIN_GRID_DIM = 1
MAX_GRID_DIM = 20
MAX_IN_MEMORY_PX = 8192

# Generic world scale (1.0 = meters; e.g., set to 4.0 if 1 engine unit = 4 meters)
DEFAULT_METERS_PER_UNIT = 1.0

WARM_PALETTE = np.array([
    [1.00, 0.56, 0.16],
    [1.00, 0.72, 0.30],
    [1.00, 0.84, 0.52],
    [0.95, 0.45, 0.12],
], dtype=np.float32)

COOL_PALETTE = np.array([
    [0.88, 0.94, 1.00],
    [0.72, 0.86, 1.00],
    [1.00, 0.96, 0.88],
    [1.00, 0.78, 0.42],
], dtype=np.float32)


def get_app_data_dir(create: bool = True) -> str:
    """Return the OS-standard per-user data directory for StreetNight."""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or os.path.expanduser("~")
        path = os.path.join(base, APP_NAME)
    elif sys.platform == "darwin":
        path = os.path.join(os.path.expanduser("~"), "Library", "Application Support", APP_NAME)
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
        path = os.path.join(base, "streetnight")

    if create:
        os.makedirs(path, exist_ok=True)
    return path


def get_geofabrik_dir(create: bool = True) -> str:
    """Return the folder where Geofabrik index and .osm.pbf files are stored."""
    path = os.path.join(get_app_data_dir(create=create), "geofabrik")
    if create:
        os.makedirs(path, exist_ok=True)
    return path


def get_cache_dir(create: bool = True) -> str:
    """Return the folder used for OSMnx HTTP cache files."""
    path = os.path.join(get_app_data_dir(create=create), "cache")
    if create:
        os.makedirs(path, exist_ok=True)
    return path


def normalize_source_mode(mode: str) -> str:
    """Normalize legacy or unknown source_mode values."""
    m = str(mode).strip().lower()
    if m == "online":
        return "overpass"
    if m in SOURCE_MODES:
        return m
    return "geofabrik"

def normalize_tile_indexing(mode: str) -> str:
    """Normalize legacy or unknown tile_indexing values."""
    m = str(mode).strip().lower()
    if m in TILE_INDEXING_MODES:
        return m
    return "top_left"

def normalize_output_mode(mode: str) -> str:
    """Normalize unknown output_mode values."""
    m = str(mode).strip().lower()
    if m in OUTPUT_MODES:
        return m
    return "rgba"


@dataclass
class StreetNightParams:
    """Snapshot of every generation and export setting."""

    # Data source & world origin
    source_mode: str = "geofabrik"
    local_osm_path: str = ""
    lat: float = 40.218907
    lon: float = -111.722434

    # Grid & output
    tile_size_meters: int = 8192
    meters_per_unit: float = DEFAULT_METERS_PER_UNIT
    grid_cols: int = 1
    grid_rows: int = 1
    img_size: int = 2048
    file_prefix: str = ""
    tile_indexing: str = "top_left"
    output_mode: str = "rgba"

    # Light density, tiers & parametric size
    road_spacing: float = 55.0
    spacing_jitter: float = 0.75
    dark_chance: float = 0.28
    light_radius_m: float = 4.0
    size_var: float = 0.50
    color_var: float = 0.65
    cool_ratio: float = 0.50
    seed: int = 42
    include_highways: bool = True
    include_arterials: bool = True
    include_local_roads: bool = True
    include_buildings: bool = True
    building_density: float = 1.0

    # Bloom & alpha
    intensity: float = 1.0
    tight_bloom_m: float = 14.0
    tight_bloom_weight: float = 0.65
    wide_bloom_m: float = 75.0
    wide_bloom_weight: float = 0.28
    alpha_boost: float = 1.30

    def __post_init__(self) -> None:
        self.source_mode = normalize_source_mode(self.source_mode)
        self.grid_cols = max(MIN_GRID_DIM, int(self.grid_cols))
        self.grid_rows = max(MIN_GRID_DIM, int(self.grid_rows))
        self.tile_size_meters = max(1, int(self.tile_size_meters))
        self.meters_per_unit = max(1e-6, float(self.meters_per_unit))
        self.img_size = int(self.img_size)
        self.tile_indexing = normalize_tile_indexing(self.tile_indexing)
        self.output_mode = normalize_output_mode(self.output_mode)
        self.cool_ratio = max(0.0, min(1.0, float(self.cool_ratio)))
        self.building_density = max(0.0, min(1.0, float(self.building_density)))
        self.tight_bloom_weight = max(0.0, float(self.tight_bloom_weight))
        self.wide_bloom_weight = max(0.0, float(self.wide_bloom_weight))

    @property
    def total_tiles(self) -> int:
        return self.grid_cols * self.grid_rows

    @property
    def total_width_m(self) -> int:
        return self.tile_size_meters * self.grid_cols

    @property
    def total_height_m(self) -> int:
        return self.tile_size_meters * self.grid_rows

    @property
    def total_width_px(self) -> int:
        return self.img_size * self.grid_cols

    @property
    def total_height_px(self) -> int:
        return self.img_size * self.grid_rows

    def to_dict(self) -> dict:
        data = asdict(self)
        data["generator"] = APP_NAME
        data["schema_version"] = CONFIG_SCHEMA_VERSION
        return data

    @classmethod
    def from_dict(cls, raw: dict) -> "StreetNightParams":
        """Load a preset dict, keeping defaults for missing keys and ignoring unknown ones."""
        defaults = cls()
        valid_names = {f.name for f in fields(cls)}
        cleaned = {}

        for key in valid_names:
            if key not in raw:
                continue
            val = raw[key]
            default_val = getattr(defaults, key)
            if isinstance(default_val, bool):
                cleaned[key] = bool(val)
            elif isinstance(default_val, int):
                cleaned[key] = int(val)
            elif isinstance(default_val, float):
                cleaned[key] = float(val)
            else:
                cleaned[key] = str(val)

        return cls(**cleaned)