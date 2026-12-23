"""Headless command-line interface for StreetNight batch/pipeline rendering."""

from __future__ import annotations

import argparse
import os
import sys
import time
import traceback

from streetnight import __version__
from streetnight.config import (
    APP_NAME,
    MAX_GRID_DIM,
    MAX_IN_MEMORY_PX,
    MIN_GRID_DIM,
    OUTPUT_MODES,
    SOURCE_MODES,
    StreetNightParams,
    TILE_INDEXING_MODES,
    VALID_RESOLUTIONS,
)
from streetnight.data_loader import load_osm_data
from streetnight.exporter import (
    build_tile_meta,
    format_tile_filename,
    load_preset,
    save_preset,
    save_rgba_png,
    tile_label_coords,
    write_grid_manifest,
)
from streetnight.renderer import (
    build_light_cloud,
    render_from_lights,
    render_region_rgba,
    stream_grid_tiles,
)
from streetnight.sample_city import build_sample_city


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="streetnight",
        description=f"{APP_NAME} CLI — headless procedural OSM night-texture generator.",
    )
    parser.add_argument(
        "--version", action="version", version=f"{APP_NAME} {__version__}"
    )

    io_grp = parser.add_argument_group("input / output")
    io_grp.add_argument(
        "--preset",
        metavar="PATH",
        help="Load base settings from a StreetNight JSON preset (other flags override it).",
    )
    io_grp.add_argument(
        "-o",
        "--output",
        metavar="PATH",
        help=(
            "Output .png file path (single tile) or output directory "
            "(single tile or multi-tile grid with grid_manifest.json)."
        ),
    )
    io_grp.add_argument(
        "--save-preset",
        metavar="PATH",
        help="Write the resolved settings to a JSON preset file.",
    )
    io_grp.add_argument(
        "--sample",
        action="store_true",
        help="Render the offline synthetic circular test city (single tile, no OSM download).",
    )
    io_grp.add_argument(
        "--stream",
        action="store_true",
        help=(
            f"Force tile-by-tile streaming to disk for multi-tile grids "
            f"(auto-enabled above {MAX_IN_MEMORY_PX}px total)."
        ),
    )
    io_grp.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="Suppress progress and timing logs on stderr.",
    )

    src_grp = parser.add_argument_group("data source & grid")
    src_grp.add_argument(
        "--source",
        choices=list(SOURCE_MODES),
        help="OSM data source (default: geofabrik).",
    )
    src_grp.add_argument(
        "--local-file",
        metavar="PATH",
        help="Path to a local .osm / .osm.pbf file (selects --source local automatically).",
    )
    src_grp.add_argument("--lat", type=float, help="Origin latitude (0,0).")
    src_grp.add_argument("--lon", type=float, help="Origin longitude (0,0).")
    src_grp.add_argument(
        "--tile-size", type=int, metavar="METERS", help="Single tile width/height in meters."
    )
    src_grp.add_argument(
        "--indexing",
        choices=list(TILE_INDEXING_MODES),
        help="Tile naming convention: top_left (1_1) or center (-1_0, 0_0, 1_0).",
    )
    src_grp.add_argument(
        "--output-mode",
        choices=list(OUTPUT_MODES),
        help="PNG output format: rgba (straight-alpha) or rgb_black (opaque 3-channel RGB).",
    )
    src_grp.add_argument(
        "--meters-per-unit",
        type=float,
        help="Engine scale factor written to grid_manifest.json.",
    )
    src_grp.add_argument(
        "--cols",
        type=int,
        help=f"Grid columns ({MIN_GRID_DIM}..{MAX_GRID_DIM}).",
    )
    src_grp.add_argument(
        "--rows",
        type=int,
        help=f"Grid rows ({MIN_GRID_DIM}..{MAX_GRID_DIM}).",
    )
    src_grp.add_argument(
        "--res",
        type=int,
        choices=list(VALID_RESOLUTIONS),
        help="Per-tile pixel resolution.",
    )
    src_grp.add_argument("--prefix", type=str, help="Optional output filename prefix.")

    light_grp = parser.add_argument_group("lighting, filters & bloom")
    light_grp.add_argument("--road-spacing", type=float, help="Base road light spacing (m).")
    light_grp.add_argument("--spacing-jitter", type=float, help="Spacing irregularity (0..1).")
    light_grp.add_argument("--dark-chance", type=float, help="Unlit/dark ratio (0..1).")
    light_grp.add_argument("--light-radius", type=float, help="Light core radius (m).")
    light_grp.add_argument("--size-var", type=float, help="Light size variation (0..1).")
    light_grp.add_argument("--color-var", type=float, help="Color temperature variation (0..1).")
    light_grp.add_argument(
        "--cool-ratio", type=float, help="Warm-to-cool bias (0=warm, 0.5=default, 1=cool)."
    )
    light_grp.add_argument("--seed", type=int, help="Deterministic random seed.")
    light_grp.add_argument(
        "--highways",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Include/exclude motorway & trunk roads.",
    )
    light_grp.add_argument(
        "--arterials",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Include/exclude primary & secondary roads.",
    )
    light_grp.add_argument(
        "--local-roads",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Include/exclude tertiary & residential roads.",
    )
    light_grp.add_argument(
        "--buildings",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Include/exclude building lights.",
    )
    light_grp.add_argument(
        "--building-density", type=float, help="Fraction of lit buildings to keep (0..1)."
    )
    light_grp.add_argument("--intensity", type=float, help="Master brightness multiplier.")
    light_grp.add_argument("--tight-bloom", type=float, help="Tight halo radius (m).")
    light_grp.add_argument("--tight-bloom-weight", type=float, help="Tight halo blend weight.")
    light_grp.add_argument("--wide-bloom", type=float, help="Wide haze radius (m).")
    light_grp.add_argument("--wide-bloom-weight", type=float, help="Wide haze blend weight.")
    light_grp.add_argument(
        "--alpha-boost", type=float, help="Glow alpha opacity multiplier (RGBA mode only)."
    )

    return parser


def _resolve_params(args: argparse.Namespace) -> StreetNightParams:
    base = load_preset(args.preset).to_dict() if args.preset else StreetNightParams().to_dict()

    overrides = {
        "source_mode": args.source,
        "local_osm_path": args.local_file,
        "lat": args.lat,
        "lon": args.lon,
        "tile_size_meters": args.tile_size,
        "meters_per_unit": args.meters_per_unit,
        "grid_cols": args.cols,
        "grid_rows": args.rows,
        "img_size": args.res,
        "tile_indexing": args.indexing,
        "output_mode": args.output_mode,
        "file_prefix": args.prefix,
        "road_spacing": args.road_spacing,
        "spacing_jitter": args.spacing_jitter,
        "dark_chance": args.dark_chance,
        "light_radius_m": args.light_radius,
        "size_var": args.size_var,
        "color_var": args.color_var,
        "cool_ratio": args.cool_ratio,
        "seed": args.seed,
        "include_highways": args.highways,
        "include_arterials": args.arterials,
        "include_local_roads": args.local_roads,
        "include_buildings": args.buildings,
        "building_density": args.building_density,
        "intensity": args.intensity,
        "tight_bloom_m": args.tight_bloom,
        "tight_bloom_weight": args.tight_bloom_weight,
        "wide_bloom_m": args.wide_bloom,
        "wide_bloom_weight": args.wide_bloom_weight,
        "alpha_boost": args.alpha_boost,
    }
    for key, val in overrides.items():
        if val is not None:
            base[key] = val

    if args.local_file is not None and args.source is None:
        base["source_mode"] = "local"

    return StreetNightParams.from_dict(base)


def run_cli(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    def log(msg: str) -> None:
        if not args.quiet:
            ts = time.strftime("%H:%M:%S")
            print(f"[{ts}] {msg}", file=sys.stderr, flush=True)

    def status(pct: float, msg: str) -> None:
        log(f"[{pct:5.1f}%] {msg}")

    if not args.output and not args.save_preset:
        parser.error("Provide -o/--output to render textures (or --save-preset to write config only).")

    try:
        params = _resolve_params(args)
    except Exception as exc:
        print(f"Error loading parameters: {exc}", file=sys.stderr)
        return 2

    if not (MIN_GRID_DIM <= params.grid_cols <= MAX_GRID_DIM) or not (
        MIN_GRID_DIM <= params.grid_rows <= MAX_GRID_DIM
    ):
        print(
            f"Error: --cols and --rows must be between {MIN_GRID_DIM} and {MAX_GRID_DIM}.",
            file=sys.stderr,
        )
        return 2

    if not args.sample and params.source_mode == "local":
        if not params.local_osm_path or not os.path.isfile(params.local_osm_path):
            print(
                f"Error: Local OSM/PBF file not found: {params.local_osm_path!r}",
                file=sys.stderr,
            )
            return 2

    if args.save_preset:
        preset_dir = os.path.dirname(os.path.abspath(args.save_preset))
        os.makedirs(preset_dir, exist_ok=True)
        save_preset(args.save_preset, params)
        log(f"Saved preset to {args.save_preset}")
        if not args.output:
            return 0

    opaque_rgb = params.output_mode == "rgb_black"

    try:
        t0 = time.time()

        # --- Offline synthetic sample city ---
        if args.sample:
            if params.grid_cols != 1 or params.grid_rows != 1:
                log("Note: --sample renders a single tile; ignoring --cols/--rows > 1.")
            scene, bbox_utm = build_sample_city()
            minx, miny, maxx, maxy = bbox_utm.bounds
            lights = build_light_cloud(scene, params)
            rgba = render_from_lights(
                lights,
                bbox_utm,
                maxx - minx,
                maxy - miny,
                params.img_size,
                params.img_size,
                params,
                log_fn=log,
            )
            a, b = tile_label_coords(0, 0, 1, 1, params.tile_indexing)
            out_path = (
                args.output
                if args.output.lower().endswith(".png")
                else os.path.join(args.output, format_tile_filename(a, b, params.file_prefix))
            )
            os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
            save_rgba_png(out_path, rgba, opaque_rgb=opaque_rgb)
            log(f"Saved synthetic sample texture to {out_path} in {time.time() - t0:.2f}s.")
            return 0

        # --- Real OSM data ---
        gdf, bbox_utm = load_osm_data(params, log_fn=log, status_fn=status)

        if params.grid_cols == 1 and params.grid_rows == 1:
            rgba = render_region_rgba(
                gdf,
                bbox_utm,
                params.total_width_m,
                params.total_height_m,
                params.img_size,
                params.img_size,
                params,
                log_fn=log,
            )
            a, b = tile_label_coords(0, 0, 1, 1, params.tile_indexing)
            out_path = (
                args.output
                if args.output.lower().endswith(".png")
                else os.path.join(args.output, format_tile_filename(a, b, params.file_prefix))
            )
            os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
            save_rgba_png(out_path, rgba, opaque_rgb=opaque_rgb)
            log(f"Saved {out_path} in {time.time() - t0:.2f}s.")
            return 0

        # --- Multi-tile grid ---
        if args.output.lower().endswith(".png"):
            print(
                "Error: Multi-tile grids require an output directory path, not a .png file.",
                file=sys.stderr,
            )
            return 2

        out_dir = args.output
        os.makedirs(out_dir, exist_ok=True)
        use_stream = (
            args.stream or max(params.total_width_px, params.total_height_px) > MAX_IN_MEMORY_PX
        )

        if use_stream:
            stream_grid_tiles(gdf, bbox_utm, params, out_dir, status_fn=status)
        else:
            log(
                f"Rendering seamless {params.grid_cols}x{params.grid_rows} canvas "
                f"({params.total_width_px}x{params.total_height_px} px)..."
            )
            rgba = render_region_rgba(
                gdf,
                bbox_utm,
                params.total_width_m,
                params.total_height_m,
                params.total_width_px,
                params.total_height_px,
                params,
                log_fn=log,
            )
            tile_px = rgba.shape[1] // params.grid_cols
            tiles_meta = []
            for r in range(params.grid_rows):
                for c in range(params.grid_cols):
                    y0, y1 = r * tile_px, (r + 1) * tile_px
                    x0, x1 = c * tile_px, (c + 1) * tile_px
                    meta = build_tile_meta(r, c, params)
                    save_rgba_png(
                        os.path.join(out_dir, meta["filename"]),
                        rgba[y0:y1, x0:x1],
                        opaque_rgb=opaque_rgb,
                    )
                    tiles_meta.append(meta)
            write_grid_manifest(out_dir, params, tiles_meta)

        log(
            f"Exported {params.total_tiles} tiles + grid_manifest.json to "
            f"{out_dir} in {time.time() - t0:.2f}s."
        )
        return 0

    except Exception as exc:
        if not args.quiet:
            traceback.print_exc(file=sys.stderr)
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(run_cli())