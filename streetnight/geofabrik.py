"""Automatic Geofabrik index lookup, .osm.pbf caching, and download helpers."""

from __future__ import annotations

import json
import os
import shutil
import time
import urllib.request
from dataclasses import dataclass
from typing import Callable

from shapely.geometry import shape

from streetnight import __version__
from streetnight.config import (
    APP_NAME,
    GEOFABRIK_INDEX_MAX_AGE_DAYS,
    GEOFABRIK_INDEX_URL,
    get_geofabrik_dir,
)

LogFn = Callable[[str], None]
StatusFn = Callable[[float, str], None]

_INDEX_FILENAME = "index-v1.json"
_USER_AGENT = f"{APP_NAME}/{__version__} (+https://github.com/Pyrenol/StreetNight)"


@dataclass(frozen=True)
class GeofabrikRegion:
    """Metadata for a single Geofabrik extract polygon."""

    region_id: str
    name: str
    pbf_url: str
    local_path: str
    area_deg2: float

    @property
    def is_downloaded(self) -> bool:
        return os.path.isfile(self.local_path) and os.path.getsize(self.local_path) > 0


def _index_path() -> str:
    return os.path.join(get_geofabrik_dir(), _INDEX_FILENAME)


def _download_file(
    url: str,
    dest_path: str,
    label: str,
    status_fn: StatusFn | None = None,
    pct_start: float = 10.0,
    pct_end: float = 35.0,
) -> None:
    """Stream a remote file to disk atomically using a .part temp file."""
    tmp_path = dest_path + ".part"
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})

    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            total_bytes = int(resp.headers.get("Content-Length") or 0)
            downloaded = 0
            last_report = 0.0
            chunk_size = 1024 * 256  # 256 KB

            with open(tmp_path, "wb") as out:
                while True:
                    chunk = resp.read(chunk_size)
                    if not chunk:
                        break
                    out.write(chunk)
                    downloaded += len(chunk)

                    now = time.monotonic()
                    if status_fn and (now - last_report >= 0.25 or downloaded == total_bytes):
                        last_report = now
                        dl_mb = downloaded / (1024 * 1024)
                        if total_bytes > 0:
                            frac = min(1.0, downloaded / total_bytes)
                            tot_mb = total_bytes / (1024 * 1024)
                            pct = pct_start + frac * (pct_end - pct_start)
                            status_fn(pct, f"Downloading {label}: {dl_mb:.1f} / {tot_mb:.1f} MB")
                        else:
                            status_fn(pct_start, f"Downloading {label}: {dl_mb:.1f} MB")

        os.replace(tmp_path, dest_path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def load_geofabrik_index(
    force_refresh: bool = False,
    log_fn: LogFn | None = None,
    status_fn: StatusFn | None = None,
) -> dict:
    """Load the cached Geofabrik index-v1.json, downloading it if missing or stale."""
    idx_file = _index_path()
    max_age_s = GEOFABRIK_INDEX_MAX_AGE_DAYS * 86400
    is_stale = (
        not os.path.isfile(idx_file)
        or (time.time() - os.path.getmtime(idx_file)) > max_age_s
    )

    if force_refresh or is_stale:
        if log_fn:
            log_fn("Fetching Geofabrik region index...")
        try:
            _download_file(
                GEOFABRIK_INDEX_URL,
                idx_file,
                label="Geofabrik index",
                status_fn=status_fn,
                pct_start=10.0,
                pct_end=16.0,
            )
        except Exception as exc:
            # Fall back to stale local index if offline
            if os.path.isfile(idx_file):
                if log_fn:
                    log_fn(f"Could not refresh Geofabrik index ({exc}); using cached copy.")
            else:
                raise RuntimeError(
                    f"Failed to download Geofabrik index from {GEOFABRIK_INDEX_URL}:\n{exc}"
                ) from exc

    with open(idx_file, "r", encoding="utf-8") as f:
        return json.load(f)


def _region_filename(region_id: str) -> str:
    safe_id = region_id.strip("/").replace("/", "__").replace("\\", "__")
    return f"{safe_id}-latest.osm.pbf"


def find_smallest_region(
    bbox_wgs,
    index_data: dict,
) -> GeofabrikRegion | None:
    """Return the smallest-area Geofabrik region polygon that fully covers bbox_wgs."""
    features = index_data.get("features") or []
    best: GeofabrikRegion | None = None
    data_dir = get_geofabrik_dir()

    for feat in features:
        props = feat.get("properties") or {}
        urls = props.get("urls") or {}
        pbf_url = urls.get("pbf")
        geom_raw = feat.get("geometry")
        if not pbf_url or not geom_raw:
            continue

        try:
            geom = shape(geom_raw)
            if not geom.covers(bbox_wgs):
                continue
            area = float(geom.area)
        except Exception:
            continue

        if best is None or area < best.area_deg2:
            region_id = str(props.get("id") or "region")
            name = str(props.get("name") or region_id)
            local_path = os.path.join(data_dir, _region_filename(region_id))
            best = GeofabrikRegion(
                region_id=region_id,
                name=name,
                pbf_url=pbf_url,
                local_path=local_path,
                area_deg2=area,
            )

    return best


def ensure_geofabrik_pbf(
    bbox_wgs,
    log_fn: LogFn | None = None,
    status_fn: StatusFn | None = None,
) -> tuple[str, GeofabrikRegion]:
    """Find the smallest covering Geofabrik region, downloading its .osm.pbf if needed."""
    index_data = load_geofabrik_index(log_fn=log_fn, status_fn=status_fn)
    region = find_smallest_region(bbox_wgs, index_data)
    if region is None:
        raise RuntimeError(
            "No Geofabrik region covers the selected grid bounds. "
            "Try a smaller grid or switch to Local File / Overpass API."
        )

    if region.is_downloaded:
        size_mb = os.path.getsize(region.local_path) / (1024 * 1024)
        if log_fn:
            log_fn(f"Using cached Geofabrik extract: {region.name} ({size_mb:.1f} MB)")
        if status_fn:
            status_fn(24, f"Using cached Geofabrik region: {region.name}")
        return region.local_path, region

    if log_fn:
        log_fn(f"Downloading smallest covering Geofabrik extract: {region.name} ({region.pbf_url})")
    _download_file(
        region.pbf_url,
        region.local_path,
        label=f"{region.name} (.osm.pbf)",
        status_fn=status_fn,
        pct_start=16.0,
        pct_end=36.0,
    )
    if log_fn:
        size_mb = os.path.getsize(region.local_path) / (1024 * 1024)
        log_fn(f"Saved Geofabrik extract: {region.local_path} ({size_mb:.1f} MB)")
    return region.local_path, region


def get_dir_size_bytes(directory: str) -> int:
    """Return total byte size of all files under directory."""
    if not os.path.isdir(directory):
        return 0
    total = 0
    for root, _dirs, files in os.walk(directory):
        for name in files:
            fpath = os.path.join(root, name)
            try:
                total += os.path.getsize(fpath)
            except OSError:
                pass
    return total


def get_geofabrik_storage_stats() -> tuple[int, int]:
    """Return (file_count, total_bytes) for downloaded Geofabrik .osm.pbf extracts."""
    gdir = get_geofabrik_dir(create=False)
    if not os.path.isdir(gdir):
        return 0, 0
    count = 0
    total = 0
    for name in os.listdir(gdir):
        if name.endswith(".osm.pbf") or name.endswith(".part"):
            fpath = os.path.join(gdir, name)
            try:
                total += os.path.getsize(fpath)
                count += 1
            except OSError:
                pass
    return count, total


def clear_geofabrik_data() -> None:
    """Delete all downloaded Geofabrik extracts and cached index files."""
    gdir = get_geofabrik_dir(create=False)
    if os.path.isdir(gdir):
        shutil.rmtree(gdir, ignore_errors=True)