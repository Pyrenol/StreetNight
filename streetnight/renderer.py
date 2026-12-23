"""Vectorized procedural night-light renderer and tiled streaming engine."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import time
from typing import Callable

import cv2
import numpy as np
from shapely.geometry import box

from streetnight.config import COOL_PALETTE, StreetNightParams, WARM_PALETTE
from streetnight.exporter import (
    build_tile_meta,
    format_tile_filename,
    save_rgba_png,
    tile_label_coords,
    write_grid_manifest,
)

StatusFn = Callable[[float, str], None]
LogFn = Callable[[str], None]

_U64_MASK = 0xFFFFFFFFFFFFFFFF
_P1 = 0x9E3779B97F4A7C15
_P2 = 0xBF58476D1CE4E5B9
_P3 = 0x94D049BB133111EB
_P4 = 0xD6E8FEB86659FD93


def _hash_scalar_to_unit(x: float, y: float, seed: int, salt: int) -> float:
    """Fast deterministic SplitMix64 scalar hash returning a float in [0, 1)."""
    ix = int(round(x * 10.0)) & _U64_MASK
    iy = int(round(y * 10.0)) & _U64_MASK
    h = (
        (ix * _P1)
        ^ (iy * _P2)
        ^ (((int(seed) & 0xFFFFFFFF) * _P3 + int(salt) * _P1) & _U64_MASK)
    ) & _U64_MASK
    h = ((h ^ (h >> 30)) * _P2) & _U64_MASK
    h = ((h ^ (h >> 27)) * _P3) & _U64_MASK
    h = (h ^ (h >> 31)) & _U64_MASK
    return (h >> 11) * (1.0 / (1 << 53))


def _hash_scalar_int(x: float, y: float, seed: int, salt: int) -> int:
    """Fast deterministic 64-bit integer seed derived from world coordinates."""
    ix = int(round(x * 10.0)) & _U64_MASK
    iy = int(round(y * 10.0)) & _U64_MASK
    return (
        (ix * _P1)
        ^ (iy * _P2)
        ^ (((int(seed) & 0xFFFFFFFF) * _P3 + int(salt) * _P1) & _U64_MASK)
    ) & _U64_MASK


def _hash_index_to_unit(line_seed: int, indices: np.ndarray) -> np.ndarray:
    """Vectorized deterministic hash of integer indices into float64 [0, 1)."""
    with np.errstate(over="ignore"):
        h = np.uint64(line_seed) ^ (indices * np.uint64(_P4))
        h ^= h >> np.uint64(30)
        h *= np.uint64(_P2)
        h ^= h >> np.uint64(27)
        h *= np.uint64(_P3)
        h ^= h >> np.uint64(31)
        return (h >> np.uint64(11)).astype(np.float64) * (1.0 / (1 << 53))


def _hash_coords_to_unit(
    xs: np.ndarray,
    ys: np.ndarray,
    seed: int,
    salt: int,
    extra: np.ndarray | None = None,
) -> np.ndarray:
    """Vectorized deterministic hash mapping world coords to float32 [0, 1)."""
    salt_val = (
        (int(seed) & 0xFFFFFFFF) * _P3 + int(salt) * _P1
    ) & _U64_MASK
    with np.errstate(over="ignore"):
        ix = np.rint(xs * 10.0).astype(np.int64).view(np.uint64)
        iy = np.rint(ys * 10.0).astype(np.int64).view(np.uint64)
        h = (ix * np.uint64(_P1)) ^ (iy * np.uint64(_P2)) ^ np.uint64(salt_val)
        if extra is not None:
            h ^= extra.astype(np.uint64) * np.uint64(_P4)
        h ^= h >> np.uint64(30)
        h *= np.uint64(_P2)
        h ^= h >> np.uint64(27)
        h *= np.uint64(_P3)
        h ^= h >> np.uint64(31)
        # Top 24 bits give uniform float32 in [0, 1)
        return (h >> np.uint64(40)).astype(np.float32) * np.float32(1.0 / (1 << 24))


def _box_muller(u1: np.ndarray, u2: np.ndarray) -> np.ndarray:
    """Vectorized standard normal sample from two uniform float32 arrays."""
    return (
        np.sqrt(np.float32(-2.0) * np.log(np.maximum(u1, np.float32(1e-7))))
        * np.cos(np.float32(2.0 * np.pi) * u2)
    ).astype(np.float32)


@dataclass
class PreparedScene:
    """Pre-extracted geometry arrays so live re-sampling skips GeoPandas overhead."""

    # List of (coords_f64, is_highway, is_arterial, mid_x, mid_y)
    roads: list[tuple[np.ndarray, bool, bool, float, float]]
    b_cx: np.ndarray
    b_cy: np.ndarray
    b_area: np.ndarray
    b_bounds: np.ndarray  # (N, 4): minx, miny, maxx, maxy


@dataclass
class LightCloud:
    """Sampled world-space lights independent of master brightness, radius, color, and bloom."""

    xs: np.ndarray
    ys: np.ndarray
    is_major: np.ndarray
    base_bright_unit: np.ndarray  # Without master intensity multiplier
    tier_mult: np.ndarray

    @property
    def count(self) -> int:
        return int(self.xs.size)


def extract_scene_features(sub_gdf) -> PreparedScene:
    """Extract road coordinate arrays and building attributes from a GeoDataFrame slice."""
    if sub_gdf is None or sub_gdf.empty:
        return PreparedScene(
            roads=[],
            b_cx=np.empty(0, dtype=np.float64),
            b_cy=np.empty(0, dtype=np.float64),
            b_area=np.empty(0, dtype=np.float64),
            b_bounds=np.empty((0, 4), dtype=np.float64),
        )

    geom_types = sub_gdf.geometry.geom_type.values

    # --- Roads ---
    road_mask = np.isin(geom_types, ("LineString", "MultiLineString"))
    roads_gdf = sub_gdf.iloc[road_mask]
    road_items: list[tuple[np.ndarray, bool, bool, float, float]] = []

    if not roads_gdf.empty:
        hw_col = (
            roads_gdf["highway"].values
            if "highway" in roads_gdf.columns
            else np.full(len(roads_gdf), "", dtype=object)
        )
        for hw, geom in zip(hw_col, roads_gdf.geometry.values):
            if isinstance(hw, list):
                hw = hw[0] if hw else ""
            is_highway = hw in ("motorway", "trunk")
            is_arterial = hw in ("primary", "secondary")
            lines = geom.geoms if geom.geom_type == "MultiLineString" else (geom,)
            for line in lines:
                coords = np.asarray(line.coords, dtype=np.float64)
                if len(coords) < 2:
                    continue
                mid = coords[len(coords) // 2]
                road_items.append((coords, is_highway, is_arterial, float(mid[0]), float(mid[1])))

    # --- Buildings ---
    bldg_mask = np.isin(geom_types, ("Polygon", "MultiPolygon"))
    bldgs_gdf = sub_gdf.iloc[bldg_mask]
    if not bldgs_gdf.empty:
        areas = bldgs_gdf.geometry.area.values.astype(np.float64, copy=False)
        keep = areas >= 35.0
        if np.any(keep):
            kept_geom = bldgs_gdf.geometry.iloc[keep]
            cents = kept_geom.centroid
            b_cx = cents.x.values.astype(np.float64, copy=False)
            b_cy = cents.y.values.astype(np.float64, copy=False)
            b_area = areas[keep]
            b_bounds = kept_geom.bounds.values.astype(np.float64, copy=False)
        else:
            b_cx = np.empty(0, dtype=np.float64)
            b_cy = np.empty(0, dtype=np.float64)
            b_area = np.empty(0, dtype=np.float64)
            b_bounds = np.empty((0, 4), dtype=np.float64)
    else:
        b_cx = np.empty(0, dtype=np.float64)
        b_cy = np.empty(0, dtype=np.float64)
        b_area = np.empty(0, dtype=np.float64)
        b_bounds = np.empty((0, 4), dtype=np.float64)

    return PreparedScene(
        roads=road_items,
        b_cx=b_cx,
        b_cy=b_cy,
        b_area=b_area,
        b_bounds=b_bounds,
    )


def _sample_roads(scene: PreparedScene, params: StreetNightParams):
    if not scene.roads:
        return None

    base_seed = int(params.seed)
    road_spacing = float(params.road_spacing)
    jitter_ratio = float(params.spacing_jitter)
    dark_chance = float(params.dark_chance)

    xs_list: list[np.ndarray] = []
    ys_list: list[np.ndarray] = []
    class_list: list[np.ndarray] = []  # 0=local, 1=arterial, 2=highway

    for coords, is_highway, is_arterial, mid_x, mid_y in scene.roads:
        if is_highway:
            if not params.include_highways:
                continue
        elif is_arterial:
            if not params.include_arterials:
                continue
        elif not params.include_local_roads:
            continue
        diffs = np.diff(coords, axis=0)
        seg_lens = np.hypot(diffs[:, 0], diffs[:, 1])
        total_len = float(seg_lens.sum())
        if total_len <= 0.0:
            continue

        base_step = max(
            8.0,
            road_spacing * (0.75 if is_highway else (0.95 if is_arterial else 1.25)),
        )
        p_start = _hash_scalar_to_unit(mid_x, mid_y, base_seed, 1)
        est_count = int(total_len / base_step) + 1
        base_dists = (np.arange(est_count, dtype=np.float64) + p_start) * base_step
        if jitter_ratio > 0.0:
            line_seed = _hash_scalar_int(mid_x, mid_y, base_seed, 2)
            u_step = _hash_index_to_unit(line_seed, np.arange(est_count, dtype=np.uint64))
            base_dists += (u_step - 0.5) * base_step * jitter_ratio

        dists = base_dists[(base_dists >= 0.0) & (base_dists < total_len)]
        if dists.size == 0:
            continue

        cum_lens = np.concatenate(([0.0], np.cumsum(seg_lens)))
        xs_list.append(np.interp(dists, cum_lens, coords[:, 0]))
        ys_list.append(np.interp(dists, cum_lens, coords[:, 1]))
        cls_val = 2 if is_highway else (1 if is_arterial else 0)
        class_list.append(np.full(dists.size, cls_val, dtype=np.uint8))

    if not xs_list:
        return None

    xs = np.concatenate(xs_list)
    ys = np.concatenate(ys_list)
    r_cls = np.concatenate(class_list)

    # Vectorized dark-mask, positional jitter, and road-tier assignment
    dark_prob = np.where(r_cls == 2, dark_chance * 0.4, dark_chance * 1.1)
    lit = _hash_coords_to_unit(xs, ys, base_seed, 3) > dark_prob
    if not np.any(lit):
        return None

    xs = xs[lit]
    ys = ys[lit]
    r_cls = r_cls[lit]

    jitter_m = np.where(r_cls == 2, 2.5, 4.0)
    ux = _hash_coords_to_unit(xs, ys, base_seed, 4)
    uy = _hash_coords_to_unit(xs, ys, base_seed, 5)
    uz = _hash_coords_to_unit(xs, ys, base_seed, 6)
    xs = xs + _box_muller(ux, uy) * jitter_m
    ys = ys + _box_muller(uy, uz) * jitter_m

    u_maj = _hash_coords_to_unit(xs, ys, base_seed, 7)
    is_major = (r_cls == 2) | ((r_cls == 1) & (u_maj < 0.5))
    bright_unit = np.where(r_cls == 2, np.float32(1.35), np.float32(0.85))
    tier_mult = np.where(r_cls == 2, np.float32(1.35), np.float32(1.0))
    return xs, ys, is_major, bright_unit, tier_mult


def _sample_buildings(scene: PreparedScene, params: StreetNightParams):
    if not params.include_buildings or params.building_density <= 0.0 or scene.b_area.size == 0:
        return None

    base_seed = int(params.seed)
    dark_chance = float(params.dark_chance)
    density = float(params.building_density)

    # Completely vectorized across all buildings (no Python loop)
    lit = _hash_coords_to_unit(scene.b_cx, scene.b_cy, base_seed, 20) >= dark_chance
    if density < 1.0:
        lit &= _hash_coords_to_unit(scene.b_cx, scene.b_cy, base_seed, 23) < np.float32(density)
    if not np.any(lit):
        return None

    cx = scene.b_cx[lit]
    cy = scene.b_cy[lit]
    area = scene.b_area[lit]
    bnds = scene.b_bounds[lit]

    is_large = area > 900.0
    bright_unit = np.minimum(2.2, area / 450.0).astype(np.float32)
    tier_mult = np.where(is_large, np.float32(1.6), np.float32(0.9))

    # Extra lights distributed inside bounding boxes of large buildings
    n_extra = np.where(is_large, np.clip((area // 1400.0).astype(np.int32) - 1, 0, 5), 0)
    total_extra = int(n_extra.sum())

    if total_extra == 0:
        return cx, cy, is_large, bright_unit, tier_mult

    ex_cx = np.repeat(cx, n_extra)
    ex_cy = np.repeat(cy, n_extra)
    ex_bnds = np.repeat(bnds, n_extra, axis=0)
    starts = np.cumsum(n_extra) - n_extra
    local_k = (np.arange(total_extra) - np.repeat(starts, n_extra)).astype(np.uint64)

    rx = _hash_coords_to_unit(ex_cx, ex_cy, base_seed, 21, extra=local_k)
    ry = _hash_coords_to_unit(ex_cx, ex_cy, base_seed, 22, extra=local_k)
    ex_x = ex_bnds[:, 0] + rx * (ex_bnds[:, 2] - ex_bnds[:, 0])
    ex_y = ex_bnds[:, 1] + ry * (ex_bnds[:, 3] - ex_bnds[:, 1])

    xs = np.concatenate((cx, ex_x))
    ys = np.concatenate((cy, ex_y))
    maj = np.concatenate((is_large, np.ones(total_extra, dtype=bool)))
    bri = np.concatenate((bright_unit, np.repeat(bright_unit, n_extra)))
    tier = np.concatenate((tier_mult, np.repeat(tier_mult, n_extra)))
    return xs, ys, maj, bri, tier


def build_light_cloud(scene: PreparedScene, params: StreetNightParams) -> LightCloud:
    """Sample world-space road and building lights from a PreparedScene."""
    roads = _sample_roads(scene, params)
    bldgs = _sample_buildings(scene, params)

    if roads is None and bldgs is None:
        empty_f64 = np.empty(0, dtype=np.float64)
        empty_f32 = np.empty(0, dtype=np.float32)
        return LightCloud(
            xs=empty_f64,
            ys=empty_f64,
            is_major=np.empty(0, dtype=bool),
            base_bright_unit=empty_f32,
            tier_mult=empty_f32,
        )
    if roads is None:
        return LightCloud(*bldgs)
    if bldgs is None:
        return LightCloud(*roads)

    return LightCloud(
        xs=np.concatenate((roads[0], bldgs[0])),
        ys=np.concatenate((roads[1], bldgs[1])),
        is_major=np.concatenate((roads[2], bldgs[2])),
        base_bright_unit=np.concatenate((roads[3], bldgs[3])),
        tier_mult=np.concatenate((roads[4], bldgs[4])),
    )


def _blur_adaptive(img: np.ndarray, sigma_px: float) -> np.ndarray:
    """Gaussian blur using adaptive downsampling for large radii."""
    h, w = img.shape[:2]
    if sigma_px <= 6.0 or min(w, h) < 128:
        return cv2.GaussianBlur(img, (0, 0), sigmaX=sigma_px)
    ds = 2 if sigma_px <= 16.0 else (4 if sigma_px <= 48.0 else 8)
    sw, sh = max(32, w // ds), max(32, h // ds)
    small = cv2.resize(img, (sw, sh), interpolation=cv2.INTER_AREA)
    return cv2.GaussianBlur(small, (0, 0), sigmaX=sigma_px / ds)


def _merge_blur_inplace(canvas: np.ndarray, blur_buf: np.ndarray, weight: float) -> None:
    """Upsample (if needed) and add a blur buffer directly into canvas."""
    h, w = canvas.shape[:2]
    if blur_buf.shape[:2] != (h, w):
        full = cv2.resize(blur_buf, (w, h), interpolation=cv2.INTER_LINEAR)
        cv2.addWeighted(canvas, 1.0, full, weight, 0.0, dst=canvas)
    else:
        cv2.addWeighted(canvas, 1.0, blur_buf, weight, 0.0, dst=canvas)


def _plot_lights_batch(
    canvas: np.ndarray,
    lights: LightCloud,
    minx: float,
    maxy: float,
    scale_x: float,
    scale_y: float,
    px_per_m: float,
    params: StreetNightParams,
) -> None:
    """Plot all lights inside the canvas bounds in a single vectorized pass."""
    if lights.count == 0:
        return

    out_h_px, out_w_px = canvas.shape[:2]
    pxs = ((lights.xs - minx) * scale_x).astype(np.int32)
    pys = ((maxy - lights.ys) * scale_y).astype(np.int32)
    valid = (pxs >= 0) & (pxs < out_w_px) & (pys >= 0) & (pys < out_h_px)
    if not np.any(valid):
        return

    xs = lights.xs[valid]
    ys = lights.ys[valid]
    pxs = pxs[valid]
    pys = pys[valid]
    is_major = lights.is_major[valid]
    base_bright = lights.base_bright_unit[valid] * np.float32(params.intensity)
    tier_mult = lights.tier_mult[valid]

    base_seed = int(params.seed)
    color_var = float(params.color_var)
    size_var = float(params.size_var)
    base_radius_m = float(params.light_radius_m)
    max_rad_px = max(2, int(np.ceil(base_radius_m * 1.6 * 3.5 * px_per_m)))

    # World-space deterministic attributes keep tile borders seamless
    u_swap = _hash_coords_to_unit(xs, ys, base_seed, 30)
    u_pal = _hash_coords_to_unit(xs, ys, base_seed, 31)
    u_bri = _hash_coords_to_unit(xs, ys, base_seed, 32)

    # 0.0 = pure warm sodium-vapor, 0.5 = default tier mix, 1.0 = pure cool LED
    base_p_major = 1.0 - color_var * 0.35
    base_p_minor = color_var * 0.35
    cool_ratio = float(params.cool_ratio)
    if cool_ratio <= 0.5:
        t = np.float32(cool_ratio * 2.0)
        p_major = np.float32(base_p_major) * t
        p_minor = np.float32(base_p_minor) * t
    else:
        t = np.float32((cool_ratio - 0.5) * 2.0)
        p_major = np.float32(base_p_major) + np.float32(1.0 - base_p_major) * t
        p_minor = np.float32(base_p_minor) + np.float32(1.0 - base_p_minor) * t
    cool_prob = np.where(is_major, p_major, p_minor)
    use_cool = u_swap < cool_prob
    pal_idx = (u_pal * np.float32(len(WARM_PALETTE))).astype(np.int32)
    np.clip(pal_idx, 0, len(WARM_PALETTE) - 1, out=pal_idx)

    cols = np.where(use_cool[:, None], COOL_PALETTE[pal_idx], WARM_PALETTE[pal_idx])
    if color_var > 0.0:
        jitter_scale = np.float32(0.08 * color_var)
        u_c1 = _hash_coords_to_unit(xs, ys, base_seed, 33)
        u_c2 = _hash_coords_to_unit(xs, ys, base_seed, 34)
        u_c3 = _hash_coords_to_unit(xs, ys, base_seed, 35)
        u_c4 = _hash_coords_to_unit(xs, ys, base_seed, 36)
        cols[:, 0] += _box_muller(u_c1, u_c2) * jitter_scale
        cols[:, 1] += _box_muller(u_c2, u_c3) * jitter_scale
        cols[:, 2] += _box_muller(u_c3, u_c4) * jitter_scale
        np.clip(cols, 0.0, 1.0, out=cols)

    brights = base_bright * (np.float32(0.45) + u_bri * np.float32(1.00))
    if size_var <= 0.01:
        size_mults = np.ones(xs.size, dtype=np.float32)
    else:
        u_s1 = _hash_coords_to_unit(xs, ys, base_seed, 37)
        u_s2 = _hash_coords_to_unit(xs, ys, base_seed, 38)
        size_mults = np.exp(_box_muller(u_s1, u_s2) * np.float32(0.55 * size_var))
        np.clip(size_mults, 0.35, 3.5, out=size_mults)

    rad_px_arr = (base_radius_m * tier_mult * px_per_m) * size_mults
    weighted_cols = cols * brights[:, None]

    # Sub-pixel lights: in-place additive accumulation (fixes silent .ravel() copy bug)
    sub_mask = rad_px_arr < 0.75
    if np.any(sub_mask):
        e_scale = np.maximum(0.06, (rad_px_arr[sub_mask] / 0.75) ** 2).astype(np.float32)
        sub_cols = weighted_cols[sub_mask] * e_scale[:, None]
        np.add.at(canvas, (pys[sub_mask], pxs[sub_mask]), sub_cols)

    # 1px and multi-pixel lights
    rem_mask = ~sub_mask
    if np.any(rem_mask):
        r_pxs = pxs[rem_mask]
        r_pys = pys[rem_mask]
        r_cols = weighted_cols[rem_mask]
        r_ints = np.clip(np.rint(rad_px_arr[rem_mask]), 1, max_rad_px).astype(np.int32)

        one_mask = r_ints == 1
        if np.any(one_mask):
            np.maximum.at(canvas, (r_pys[one_mask], r_pxs[one_mask]), r_cols[one_mask])

        big_idx = np.flatnonzero(~one_mask)
        for i in big_idx:
            c = r_cols[i]
            cv2.circle(
                canvas,
                (int(r_pxs[i]), int(r_pys[i])),
                radius=int(r_ints[i]),
                color=(float(c[0]), float(c[1]), float(c[2])),
                thickness=-1,
            )


def render_from_lights(
    lights: LightCloud,
    region_bbox_utm,
    width_m: float,
    height_m: float,
    out_w_px: int,
    out_h_px: int,
    params: StreetNightParams,
    log_fn: LogFn | None = None,
    prep_s: float = 0.0,
    sample_s: float = 0.0,
) -> np.ndarray:
    """Rasterize a pre-sampled LightCloud into an RGBA uint8 texture."""
    if lights.count == 0:
        out = np.zeros((out_h_px, out_w_px, 4), dtype=np.uint8)
        if params.output_mode == "rgb_black":
            out[..., 3] = 255
        return out

    t_plot0 = time.perf_counter()
    canvas = np.zeros((out_h_px, out_w_px, 3), dtype=np.float32)
    minx, _miny, _maxx, maxy = region_bbox_utm.bounds
    scale_x = out_w_px / width_m
    scale_y = out_h_px / height_m
    px_per_m = 0.5 * (scale_x + scale_y)

    _plot_lights_batch(canvas, lights, minx, maxy, scale_x, scale_y, px_per_m, params)
    t_bloom0 = time.perf_counter()

    # Adaptive metric bloom computed from unblurred canvas, then merged in-place
    tight_w = float(params.tight_bloom_weight)
    wide_w = float(params.wide_bloom_weight)
    wide_buf = None
    tight_buf = None
    if wide_w > 1e-4:
        wide_sigma_px = max(0.8, params.wide_bloom_m * px_per_m)
        wide_buf = _blur_adaptive(canvas, wide_sigma_px)
    if tight_w > 1e-4:
        tight_sigma_px = max(0.35, params.tight_bloom_m * px_per_m)
        tight_buf = _blur_adaptive(canvas, tight_sigma_px)

    if tight_buf is not None:
        _merge_blur_inplace(canvas, tight_buf, tight_w)
        del tight_buf
    if wide_buf is not None:
        _merge_blur_inplace(canvas, wide_buf, wide_w)
        del wide_buf
    t_pack0 = time.perf_counter()

    if params.output_mode == "rgb_black":
        # Direct premultiplied black-backed RGB (alpha channel kept opaque for preview compatibility)
        np.clip(canvas, 0.0, 1.0, out=canvas)
        canvas *= 255.0
        out_rgba = np.empty((out_h_px, out_w_px, 4), dtype=np.uint8)
        out_rgba[..., :3] = canvas
        out_rgba[..., 3] = 255
    else:
        # In-place straight-alpha conversion & direct uint8 packing
        alpha = np.max(canvas, axis=2)
        alpha *= float(params.alpha_boost)
        np.clip(alpha, 0.0, 1.0, out=alpha)

        # Zero RGB for any pixel whose packed 8-bit alpha truncates to 0
        alpha_u8 = (alpha * np.float32(255.0)).astype(np.uint8)
        mask = alpha_u8 == 0
        safe_alpha = np.where(mask, np.float32(1.0), alpha)
        canvas /= safe_alpha[..., None]
        canvas[mask] = 0.0
        np.clip(canvas, 0.0, 1.0, out=canvas)

        canvas *= 255.0
        out_rgba = np.empty((out_h_px, out_w_px, 4), dtype=np.uint8)
        out_rgba[..., :3] = canvas
        out_rgba[..., 3] = alpha_u8
    t_end = time.perf_counter()

    if log_fn:
        log_fn(
            f"Render timing ({out_w_px}x{out_h_px}, {lights.count:,} lights): "
            f"prep={prep_s:.2f}s, sample={sample_s:.2f}s, plot={t_bloom0 - t_plot0:.2f}s, "
            f"bloom={t_pack0 - t_bloom0:.2f}s, pack={t_end - t_pack0:.2f}s"
        )
    return out_rgba


def render_region_rgba(
    gdf,
    region_bbox_utm,
    width_m: float,
    height_m: float,
    out_w_px: int,
    out_h_px: int,
    params: StreetNightParams,
    log_fn: LogFn | None = None,
) -> np.ndarray:
    """Render an RGBA uint8 night-light texture for the specified UTM region."""
    t0 = time.perf_counter()
    hit_idx = gdf.sindex.query(region_bbox_utm, predicate="intersects")
    if len(hit_idx) == 0:
        return np.zeros((out_h_px, out_w_px, 4), dtype=np.uint8)

    scene = extract_scene_features(gdf.iloc[hit_idx])
    t1 = time.perf_counter()
    lights = build_light_cloud(scene, params)
    t2 = time.perf_counter()

    return render_from_lights(
        lights,
        region_bbox_utm,
        width_m,
        height_m,
        out_w_px,
        out_h_px,
        params,
        log_fn=log_fn,
        prep_s=t1 - t0,
        sample_s=t2 - t1,
    )


def estimate_safe_workers(padded_tile_px: int, mem_budget_gb: float = 2.5) -> int:
    """Cap concurrent tile workers based on peak float32 RAM per tile."""
    bytes_per_tile = padded_tile_px * padded_tile_px * 3 * 4 * 3.5
    mem_safe = max(1, min(4, int((mem_budget_gb * 1024**3) // max(1, bytes_per_tile))))
    cpu_safe = max(1, (os.cpu_count() or 2) // 2)
    return min(mem_safe, cpu_safe)


def stream_grid_tiles(
    gdf,
    bbox_utm,
    params: StreetNightParams,
    stream_dir: str,
    status_fn: StatusFn | None = None,
) -> np.ndarray:
    """Render and stream a large multi-tile grid directly to disk, returning a preview mosaic."""
    cols, rows = params.grid_cols, params.grid_rows
    tile_m = params.tile_size_meters
    tile_px = params.img_size
    total_tiles = params.total_tiles

    overlap_m = max(60.0, params.wide_bloom_m * 3.0)
    overlap_px = max(4, int(np.ceil(overlap_m * (tile_px / tile_m))))
    padded_tile_px = tile_px + overlap_px * 2
    actual_overlap_m = overlap_px * (tile_m / tile_px)
    padded_tile_m = tile_m + actual_overlap_m * 2

    thumb_tile_px = max(64, min(256, 2048 // max(cols, rows)))
    mosaic_arr = np.zeros((thumb_tile_px * rows, thumb_tile_px * cols, 4), dtype=np.uint8)
    minx, _miny, _maxx, maxy = bbox_utm.bounds

    max_workers = estimate_safe_workers(padded_tile_px)
    if status_fn:
        status_fn(40, f"Streaming {total_tiles} tiles using {max_workers} worker(s)...")

    def _render_one(r: int, c: int):
        first_idx, second_idx = tile_label_coords(r, c, cols, rows, params.tile_indexing)
        fname = format_tile_filename(first_idx, second_idx, params.file_prefix)
        tx0 = minx + c * tile_m - actual_overlap_m
        tx1 = tx0 + padded_tile_m
        ty1 = maxy - r * tile_m + actual_overlap_m
        ty0 = ty1 - padded_tile_m

        padded_rgba = render_region_rgba(
            gdf, box(tx0, ty0, tx1, ty1), padded_tile_m, padded_tile_m, padded_tile_px, padded_tile_px, params
        )
        exact_rgba = padded_rgba[overlap_px:overlap_px + tile_px, overlap_px:overlap_px + tile_px]
        save_rgba_png(
            os.path.join(stream_dir, fname),
            exact_rgba,
            opaque_rgb=(params.output_mode == "rgb_black"),
        )

        thumb = cv2.resize(exact_rgba, (thumb_tile_px, thumb_tile_px), interpolation=cv2.INTER_AREA)
        meta = build_tile_meta(r, c, params)
        return r, c, thumb, meta

    manifest_tiles: list[dict | None] = [None] * total_tiles
    completed = 0

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {
            pool.submit(_render_one, r, c): (r, c)
            for r in range(rows) for c in range(cols)
        }
        for fut in as_completed(futures):
            r, c, thumb, meta = fut.result()
            completed += 1
            manifest_tiles[r * cols + c] = meta
            mosaic_arr[
                r * thumb_tile_px:(r + 1) * thumb_tile_px,
                c * thumb_tile_px:(c + 1) * thumb_tile_px,
            ] = thumb
            if status_fn:
                pct = 40 + (completed / total_tiles) * 58
                status_fn(pct, f"Streamed tile {completed}/{total_tiles} ({meta['filename']})")

    write_grid_manifest(stream_dir, params, manifest_tiles)
    return mosaic_arr