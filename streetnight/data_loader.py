"""OSM data loading (Geofabrik auto-download, local .osm/.pbf, Overpass bbox) and caching."""

from __future__ import annotations

import os
import shutil
import time
from dataclasses import dataclass
from typing import Callable

import geopandas as gpd
import osmnx as ox
import pandas as pd
from shapely.geometry import box

from streetnight import __version__
from streetnight.config import (
    ALLOWED_HIGHWAYS,
    APP_NAME,
    OSM_TAGS,
    OVERPASS_MIRRORS,
    OVERPASS_TIMEOUT_S,
    StreetNightParams,
    get_cache_dir,
)
from streetnight.geofabrik import ensure_geofabrik_pbf

LogFn = Callable[[str], None]
StatusFn = Callable[[float, str], None]


def configure_osmnx() -> None:
    """Apply default caching folder, timeout, and User-Agent settings to OSMnx."""
    ox.settings.use_cache = True
    ox.settings.cache_folder = get_cache_dir()
    if hasattr(ox.settings, "http_user_agent"):
        ox.settings.http_user_agent = f"{APP_NAME}/{__version__} (+https://github.com/Pyrenol/StreetNight)"
    if hasattr(ox.settings, "requests_timeout"):
        ox.settings.requests_timeout = OVERPASS_TIMEOUT_S
    else:
        ox.settings.timeout = OVERPASS_TIMEOUT_S


def clear_osmnx_cache() -> None:
    """Delete all cached OSMnx HTTP responses."""
    cdir = get_cache_dir(create=False)
    if os.path.isdir(cdir):
        shutil.rmtree(cdir, ignore_errors=True)


def clean_and_filter_gdf(gdf: gpd.GeoDataFrame, bbox_utm) -> gpd.GeoDataFrame:
    """Drop empty/null geometries, fix invalid polygons, and clip via spatial index."""
    if gdf.empty:
        return gdf
    gdf = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty].copy()
    if gdf.empty:
        return gdf
    invalid_mask = ~gdf.geometry.is_valid
    if invalid_mask.any():
        gdf.loc[invalid_mask, "geometry"] = gdf.loc[invalid_mask, "geometry"].make_valid()
    idx = gdf.sindex.query(bbox_utm, predicate="intersects")
    return gdf.iloc[idx].reset_index(drop=True)


def _features_from_bbox_compat(bbox_wgs, tags: dict) -> gpd.GeoDataFrame:
    """Call ox.features_from_bbox using the argument format expected by the installed OSMnx version."""
    west, south, east, north = bbox_wgs.bounds
    major_version = int(getattr(ox, "__version__", "2.0.0").split(".")[0])
    if major_version >= 2:
        # OSMnx 2.x expects (left, bottom, right, top)
        return ox.features_from_bbox(bbox=(west, south, east, north), tags=tags)
    return ox.features_from_bbox(north=north, south=south, east=east, west=west, tags=tags)


def fetch_osm_with_fallback(
    bbox_wgs,
    utm_crs,
    bbox_utm,
    tags: dict = OSM_TAGS,
    log_fn: LogFn | None = None,
    status_fn: StatusFn | None = None,
) -> gpd.GeoDataFrame:
    """Query Overpass mirrors in sequence until one succeeds."""
    last_err: Exception | None = None
    for attempt, mirror in enumerate(OVERPASS_MIRRORS):
        host = mirror.split("//")[1].split("/")[0]
        try:
            if status_fn:
                status_fn(
                    25 + attempt * 8,
                    f"Querying Overpass mirror [{attempt + 1}/{len(OVERPASS_MIRRORS)}]: {host}",
                )
            ox.settings.overpass_url = mirror
            gdf = _features_from_bbox_compat(bbox_wgs, tags=tags).to_crs(utm_crs)
            return clean_and_filter_gdf(gdf, bbox_utm)
        except Exception as exc:
            last_err = exc
            if log_fn:
                log_fn(f"Mirror {host} failed: {exc}")
            time.sleep(2 * (attempt + 1))

    raise RuntimeError(f"All Overpass mirrors failed.\nLast error:\n{last_err}")


def load_local_pbf_or_osm(
    filepath: str,
    bbox_wgs,
    utm_crs,
    bbox_utm,
    log_fn: LogFn | None = None,
) -> gpd.GeoDataFrame:
    """Load road lines and building polygons from a local .osm/.pbf file within bbox_wgs."""
    allowed_set = set(ALLOWED_HIGHWAYS)
    wgs_bounds = bbox_wgs.bounds
    frames: list[gpd.GeoDataFrame] = []

    for layer_name in ("lines", "multipolygons"):
        if log_fn:
            log_fn(f"Reading local layer '{layer_name}' within grid bounds...")
        read_kwargs = {"layer": layer_name, "bbox": wgs_bounds}
        try:
            cols = ["highway"] if layer_name == "lines" else ["building", "other_tags"]
            sub = gpd.read_file(filepath, engine="pyogrio", columns=cols, **read_kwargs)
        except Exception as exc:
            if log_fn:
                log_fn(f"Column-filtered pyogrio read failed ({exc}); retrying full layer...")
            sub = gpd.read_file(filepath, engine="pyogrio", **read_kwargs)

        if sub.empty:
            continue

        if layer_name == "lines" and "highway" in sub.columns:
            sub = sub[sub["highway"].isin(allowed_set)]
        elif layer_name == "multipolygons":
            if "building" in sub.columns:
                sub = sub[sub["building"].notna()]
            elif "other_tags" in sub.columns:
                sub = sub[sub["other_tags"].str.contains('"building"=>', na=False)]

        if not sub.empty:
            frames.append(sub)

    if not frames:
        raise RuntimeError(
            "No roads or buildings found inside the selected coordinates in this local file."
        )

    combined = gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs="EPSG:4326").to_crs(utm_crs)
    return clean_and_filter_gdf(combined, bbox_utm)


def compute_grid_bounds(params: StreetNightParams, pad_m: float):
    """Return (utm_crs, bbox_utm, fetch_bbox_utm, fetch_bbox_wgs) for the given grid."""
    total_w_m = params.total_width_m
    total_h_m = params.total_height_m

    center = gpd.GeoSeries([gpd.points_from_xy([params.lon], [params.lat])[0]], crs="EPSG:4326")
    utm_crs = center.estimate_utm_crs()
    center_utm = center.to_crs(utm_crs).iloc[0]

    bbox_utm = box(
        center_utm.x - total_w_m / 2.0,
        center_utm.y - total_h_m / 2.0,
        center_utm.x + total_w_m / 2.0,
        center_utm.y + total_h_m / 2.0,
    )
    fetch_bbox_utm = box(
        bbox_utm.bounds[0] - pad_m,
        bbox_utm.bounds[1] - pad_m,
        bbox_utm.bounds[2] + pad_m,
        bbox_utm.bounds[3] + pad_m,
    )
    fetch_bbox_wgs = gpd.GeoSeries([fetch_bbox_utm], crs=utm_crs).to_crs("EPSG:4326").iloc[0]
    return utm_crs, bbox_utm, fetch_bbox_utm, fetch_bbox_wgs


@dataclass
class CachedScene:
    """In-memory cache for the most recently loaded OSM geometry."""

    cache_key: tuple | None = None
    gdf: gpd.GeoDataFrame | None = None
    bbox_utm: object | None = None


def load_osm_data(
    params: StreetNightParams,
    cache: CachedScene | None = None,
    log_fn: LogFn | None = None,
    status_fn: StatusFn | None = None,
) -> tuple[gpd.GeoDataFrame, object]:
    """Load (or reuse cached) OSM GeoDataFrame and exact grid UTM bounding box."""
    configure_osmnx()

    # Pad wide enough so outer grid edge bloom never clips awkwardly
    pad_m = max(250.0, params.tile_size_meters * 0.05, params.wide_bloom_m * 3.5)
    fetch_w_m = params.total_width_m + pad_m * 2
    fetch_h_m = params.total_height_m + pad_m * 2

    cache_key = (
        params.source_mode,
        params.local_osm_path if params.source_mode == "local" else "",
        round(params.lat, 6),
        round(params.lon, 6),
        round(fetch_w_m, 1),
        round(fetch_h_m, 1),
    )

    if cache is not None and cache.cache_key == cache_key and cache.gdf is not None:
        if status_fn:
            status_fn(35, f"Using cached geometry ({len(cache.gdf)} features)...")
        return cache.gdf, cache.bbox_utm

    if status_fn:
        status_fn(
            10,
            f"Computing {params.grid_cols}x{params.grid_rows} grid "
            f"({params.total_width_m / 1000:.1f}km x {params.total_height_m / 1000:.1f}km)...",
        )

    utm_crs, bbox_utm, fetch_bbox_utm, fetch_bbox_wgs = compute_grid_bounds(params, pad_m)

    if params.source_mode == "geofabrik":
        pbf_path, region = ensure_geofabrik_pbf(
            fetch_bbox_wgs, log_fn=log_fn, status_fn=status_fn
        )
        if status_fn:
            status_fn(38, f"Reading Geofabrik extract: {region.name}...")
        gdf = load_local_pbf_or_osm(
            pbf_path, fetch_bbox_wgs, utm_crs, fetch_bbox_utm, log_fn=log_fn
        )
    elif params.source_mode == "local":
        fpath = params.local_osm_path
        fname = os.path.basename(fpath)
        if status_fn:
            status_fn(22, f"Loading local file: {fname}...")
        if fpath.lower().endswith(".pbf"):
            gdf = load_local_pbf_or_osm(
                fpath, fetch_bbox_wgs, utm_crs, fetch_bbox_utm, log_fn=log_fn
            )
        else:
            try:
                gdf = ox.features_from_xml(fpath, polygon=fetch_bbox_wgs, tags=OSM_TAGS).to_crs(utm_crs)
                gdf = clean_and_filter_gdf(gdf, fetch_bbox_utm)
            except Exception:
                gdf = load_local_pbf_or_osm(
                    fpath, fetch_bbox_wgs, utm_crs, fetch_bbox_utm, log_fn=log_fn
                )
    else:
        gdf = fetch_osm_with_fallback(
            fetch_bbox_wgs,
            utm_crs,
            fetch_bbox_utm,
            tags=OSM_TAGS,
            log_fn=log_fn,
            status_fn=status_fn,
        )

    if log_fn:
        log_fn(f"Loaded {len(gdf)} OSM features inside grid.")

    if cache is not None:
        cache.cache_key = cache_key
        cache.gdf = gdf
        cache.bbox_utm = bbox_utm

    return gdf, bbox_utm

def load_osm_data_mp(params: StreetNightParams, event_queue) -> tuple[gpd.GeoDataFrame, object]:
    """Process-pool entry point for load_osm_data() that forwards logs/status via a queue."""
    def _q_log(msg: str) -> None:
        event_queue.put(("log", msg))

    def _q_status(pct: float, msg: str) -> None:
        event_queue.put(("status", (pct, msg)))

    return load_osm_data(params, cache=None, log_fn=_q_log, status_fn=_q_status)