"""Synthetic circular gridded test city for instant, offline Live Sample Preview."""

from __future__ import annotations

import math
import numpy as np
from shapely.geometry import box

from streetnight.renderer import PreparedScene


def _circle_coords(radius: float, segments: int = 96) -> np.ndarray:
    angles = np.linspace(0.0, 2.0 * math.pi, segments + 1)
    return np.column_stack((np.cos(angles) * radius, np.sin(angles) * radius))


def build_sample_city(city_radius_m: float = 950.0) -> tuple[PreparedScene, object]:
    """Build a synthetic circular gridded city centered at (0, 0) covering all road & building tiers."""
    half_extent = city_radius_m * 1.18
    bbox_utm = box(-half_extent, -half_extent, half_extent, half_extent)

    roads: list[tuple[np.ndarray, bool, bool, float, float]] = []

    # 1. Concentric ring roads: outer highway, mid arterial, inner downtown loop
    outer_r = city_radius_m * 0.92
    mid_r = city_radius_m * 0.56
    inner_r = city_radius_m * 0.24
    for radius, is_hw, is_art in (
        (outer_r, True, False),
        (mid_r, False, True),
        (inner_r, False, False),
    ):
        pts = _circle_coords(radius, segments=96)
        roads.append((pts, is_hw, is_art, float(radius), 0.0))

    # 2. Cross-city expressway / arterial spokes
    for angle_deg in (0, 45, 90, 135):
        rad = math.radians(angle_deg)
        dx, dy = math.cos(rad), math.sin(rad)
        is_hw = angle_deg in (0, 90)
        span = outer_r if is_hw else mid_r * 1.55
        pts = np.array([[-dx * span, -dy * span], [dx * span, dy * span]], dtype=np.float64)
        roads.append((pts, is_hw, not is_hw, 0.0, 0.0))

    # 3. Rectangular residential street grid clipped inside the outer ring
    grid_step = 110.0
    max_line = int(outer_r // grid_step) * grid_step
    offsets = np.arange(-max_line, max_line + 1.0, grid_step)
    for off in offsets:
        if abs(off) < 1.0 or abs(off) >= outer_r - 20.0:
            continue
        chord = math.sqrt(max(0.0, outer_r * outer_r - off * off)) - 12.0
        if chord <= 40.0:
            continue
        # Horizontal residential street
        roads.append((np.array([[-chord, off], [chord, off]], dtype=np.float64), False, False, 0.0, float(off)))
        # Vertical residential street
        roads.append((np.array([[off, -chord], [off, chord]], dtype=np.float64), False, False, float(off), 0.0))

    # 4. Buildings arranged inside grid blocks (large downtown, medium mid-ring, small outer ring)
    b_cx: list[float] = []
    b_cy: list[float] = []
    b_area: list[float] = []
    b_bounds: list[tuple[float, float, float, float]] = []

    half_step = grid_step * 0.5
    rng = np.random.default_rng(1337)
    centers = np.arange(-max_line + half_step, max_line, grid_step)

    for bx in centers:
        for by in centers:
            dist = math.hypot(bx, by)
            if dist > outer_r - 45.0:
                continue

            if dist < inner_r:
                # Downtown core: large multi-light buildings
                w, h = float(rng.uniform(46.0, 74.0)), float(rng.uniform(46.0, 74.0))
                b_cx.append(float(bx))
                b_cy.append(float(by))
                b_area.append(w * h)
                b_bounds.append((bx - w / 2, by - h / 2, bx + w / 2, by + h / 2))
            elif dist < mid_r:
                # Mid-ring: pairs of commercial buildings
                for sx in (-20.0, 20.0):
                    w, h = float(rng.uniform(24.0, 36.0)), float(rng.uniform(26.0, 44.0))
                    cx, cy = float(bx + sx), float(by)
                    b_cx.append(cx)
                    b_cy.append(cy)
                    b_area.append(w * h)
                    b_bounds.append((cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2))
            else:
                # Outer residential ring: clusters of small houses
                for sx, sy in ((-22.0, -22.0), (22.0, -22.0), (-22.0, 22.0), (22.0, 22.0)):
                    w, h = float(rng.uniform(11.0, 18.0)), float(rng.uniform(11.0, 18.0))
                    cx, cy = float(bx + sx), float(by + sy)
                    b_cx.append(cx)
                    b_cy.append(cy)
                    b_area.append(w * h)
                    b_bounds.append((cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2))

    scene = PreparedScene(
        roads=roads,
        b_cx=np.array(b_cx, dtype=np.float64),
        b_cy=np.array(b_cy, dtype=np.float64),
        b_area=np.array(b_area, dtype=np.float64),
        b_bounds=np.array(b_bounds, dtype=np.float64),
    )
    return scene, bbox_utm