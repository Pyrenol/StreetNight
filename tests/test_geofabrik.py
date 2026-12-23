"""Tests for Geofabrik region selection, offline index fallback, and cache cleanup."""

import json
import os
import time
import urllib.error

from shapely.geometry import box, mapping

from streetnight import geofabrik


def _feature(region_id: str, name: str, geom_box, pbf_url: str | None = None) -> dict:
    urls = {"pbf": pbf_url} if pbf_url else {}
    return {
        "type": "Feature",
        "properties": {"id": region_id, "name": name, "urls": urls},
        "geometry": mapping(geom_box),
    }


def test_find_smallest_region_picks_smallest_covering(tmp_path, monkeypatch):
    monkeypatch.setattr(geofabrik, "get_geofabrik_dir", lambda create=True: str(tmp_path))

    index_data = {
        "type": "FeatureCollection",
        "features": [
            _feature("world/big", "Big", box(-20, -20, 20, 20), "https://example.com/big.pbf"),
            _feature("world/small", "Small", box(-2, -2, 2, 2), "https://example.com/small.pbf"),
            _feature("world/other", "Other", box(50, 50, 60, 60), "https://example.com/other.pbf"),
            _feature("world/nopbf", "NoPBF", box(-1, -1, 1, 1), None),
        ],
    }

    region = geofabrik.find_smallest_region(box(-0.5, -0.5, 0.5, 0.5), index_data)
    assert region is not None
    assert region.region_id == "world/small"
    assert region.local_path.endswith("world__small-latest.osm.pbf")


def test_load_geofabrik_index_falls_back_to_stale_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(geofabrik, "get_geofabrik_dir", lambda create=True: str(tmp_path))
    idx_file = tmp_path / "index-v1.json"
    payload = {"type": "FeatureCollection", "features": []}
    idx_file.write_text(json.dumps(payload), encoding="utf-8")

    old_ts = time.time() - (30 * 86400)
    os.utime(idx_file, (old_ts, old_ts))

    def _fail(*_args, **_kwargs):
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(geofabrik, "_download_file", _fail)
    loaded = geofabrik.load_geofabrik_index()
    assert loaded == payload


def test_geofabrik_storage_stats_and_clear(tmp_path, monkeypatch):
    gdir = tmp_path / "geofabrik"
    gdir.mkdir()
    monkeypatch.setattr(geofabrik, "get_geofabrik_dir", lambda create=True: str(gdir))

    (gdir / "a.osm.pbf").write_bytes(b"0" * 10)
    (gdir / "b.osm.pbf.part").write_bytes(b"1" * 5)
    (gdir / "index-v1.json").write_bytes(b"{}" * 20)  # excluded from extract count

    count, total_bytes = geofabrik.get_geofabrik_storage_stats()
    assert count == 2
    assert total_bytes == 15

    geofabrik.clear_geofabrik_data()
    assert not gdir.exists()
    assert geofabrik.get_geofabrik_storage_stats() == (0, 0)