# Third-Party Notices

StreetNight's source code is licensed under the MIT License (`LICENSE`).
Pre-built release bundles and source installs rely on third-party data, services, and libraries:

## Map Data & Services
- **OpenStreetMap** — Map data & preview tiles © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), available under the Open Database License (ODbL).
- **Geofabrik** — Regional `.osm.pbf` extracts from [Geofabrik](https://download.geofabrik.de/).
- **Nominatim** — Place geocoding via OpenStreetMap's [Nominatim](https://nominatim.org/) service.
- **Overpass API** — Optional fallback querying via public Overpass instances.

## Key Python Dependencies (direct & bundled)
- **TkinterMapView** — CC0-1.0
- **OSMnx** — MIT License
- **GeoPandas** — BSD-3-Clause
- **Shapely** — BSD-3-Clause (bundles **GEOS**, LGPL-2.1)
- **pyogrio** — MIT License (wraps **GDAL/OGR**)
- **pyproj** — MIT License
- **Pillow** — MIT-CMU
- **opencv-python** — MIT License (packaging scripts); **OpenCV** is Apache-2.0
- **certifi** — MPL-2.0 (Mozilla CA certificate bundle)

Additional transitive dependencies (such as NumPy and pandas) are distributed under their respective upstream open-source licenses. Inspect installed package metadata (`pip show <package>`) or wheel license files for full license texts.