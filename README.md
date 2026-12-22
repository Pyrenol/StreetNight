<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/StreetNight_Banner_Dark.png" />
  <source media="(prefers-color-scheme: light)" srcset="assets/StreetNight_Banner.png" />
  <img src="assets/StreetNight_Banner.png" alt="StreetNight Banner" width="520" />
</picture>

# StreetNight

**Procedural OpenStreetMap Night Texture Generator**

Generate seamless, straight-alpha RGBA city night-light textures and tile grids from OpenStreetMap road networks and building footprints — via desktop GUI or headless CLI.

<p>
  <img src="https://img.shields.io/badge/version-1.0-f59e0b?style=flat-square" alt="Version 1.0" />
  <img src="https://img.shields.io/badge/python-3.10%2B-3776ab?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/license-MIT-22c55e?style=flat-square" alt="MIT License" />
  <img src="https://img.shields.io/badge/data-OpenStreetMap-7ebc6f?style=flat-square&logo=openstreetmap&logoColor=white" alt="OpenStreetMap Data" />
  <img src="https://img.shields.io/badge/mode-GUI%20%2B%20CLI-64748b?style=flat-square" alt="GUI and CLI" />
</p>

<!-- TODO: Replace with a hero screenshot of StreetNight or a rendered city texture -->
<img src="docs/StreetNight_hero.png" alt="StreetNight Hero Screenshot Placeholder" width="900" />
<br />
<sub><b>Note</b>: Shared <b><i>as-is</i></b> for personal use. Issues and pull requests aren't actively monitored—if you need changes or fixes, feel free to fork the repo.</sub>
</div>



---

## ✨ Features

- **Real-world OSM lighting synthesis** — Distributes deterministic, seeded lights along road tiers (`motorway`, `trunk`, `primary`, `secondary`, `tertiary`, `residential`) and building footprints with warm sodium and cool LED palettes.
- **Seamless multi-tile grids (up to `20×20`)** — World-space coordinate hashing keeps tile edges consistent across boundaries, with padded overlap and adaptive Gaussian bloom.
- **Automatic streaming for huge grids** — Grids larger than `8192 px` on a side stream tile-by-tile directly to disk with a downscaled preview mosaic and `grid_manifest.json`.
- **Three OSM data sources** — Auto-downloaded **Geofabrik** regional extracts (smallest covering `.osm.pbf`), **Local File** (`.osm`, `.xml`, `.pbf`, `.osm.pbf` via `pyogrio`), or **Overpass API** with mirror fallback.
- **Interactive Desktop GUI** —
  - Built-in **Interactive Map Selector** (`tkintermapview`) with geocoding search, click/right-click origin picker, grid bounds overlay, and map styles (`Default`, `Light Toner`, `Dark Toner`, `Colored OSM`).
  - **Live Sample Tester** using an offline synthetic circular city so you can dial in spacing, jitter, color variation, and bloom before downloading map data.
  - **Light / Dark / Follow System** theming (with Windows 10/11 dark title bar support) and **JSON preset import/export**.
  - Background **multiprocessing** loader for large Geofabrik `.osm.pbf` files so the UI stays responsive.
- **Headless CLI for pipelines** — Runs without importing `tkinter` or `tkintermapview`, supports JSON presets plus flag overrides, and writes logs to `stderr`.

---

## 📸 Screenshots

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/StreetNight_MapStyles.png" alt="Interactive Map Selector Placeholder" width="100%" />
      <br />
      <sub><strong>Interactive Map Selector</strong> — Toner / Dark / Colored OSM preview with tile grid overlay</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/StreetNight_TexturePreview.png" alt="Generated Texture Preview Placeholder" width="100%" />
      <br />
      <sub><strong>Texture Preview</strong> — Zoom/pan RGBA preview with toggleable <code>row_col</code> cut lines</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/StreetNight_LiveSample.png" alt="Live Sample Tester Placeholder" width="100%" />
      <br />
      <sub><strong>Live Sample Tester</strong> — Instant offline tuning on the synthetic circular city</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/StreetNight_Result.png" alt="In-Engine Result Placeholder" width="100%" />
      <br />
      <sub><strong>Dark Mode / Final Output</strong> — Drop in an in-engine night overlay or dark-mode UI shot</sub>
    </td>
  </tr>
</table>

---

## 🚀 Quick Start

### Requirements

- **Python 3.10+**
- `numpy`, `opencv-python`, `Pillow`, `geopandas`, `pandas`, `shapely`, `osmnx`, `pyogrio`
- Optional (for the interactive map tab in the GUI): `tkintermapview`

### Installation

```bash
git clone https://github.com/Pyrenol/StreetNight.git
cd StreetNight

python -m venv .venv
# Windows (PowerShell):
.venv\Scripts\Activate.ps1
# macOS / Linux:
source .venv/bin/activate

pip install -r requirements.txt
```

### Launch the GUI

```bash
python -m streetnight.main
```

### Quick Offline CLI Smoke Test

No map download or GUI libraries required:

```bash
python -m streetnight.main --sample --res 512 -o out/test_city.png
```

---

## 🖥️ GUI Workflow

1. **Pick an origin** — Search a place/airport in **Interactive Map Selector**, or click / right-click directly on the map to set `(0, 0)`. Switch tile aesthetics via **View → Map Style** (`Default`, `Light`, `Dark`, `Colored`).
2. **Choose a data source**:
   - **Geofabrik (Auto)** *(recommended)* — Fetches the cached `index-v1.json` (refreshed after 7 days) and downloads the smallest `.osm.pbf` extract covering your grid.
   - **Local File** — Point at your own `.osm`, `.xml`, `.pbf`, or `.osm.pbf` file.
   - **Overpass API** — Good for quick small areas; may rate-limit or time out on large grids.
3. **Configure grid & export scale** — Set **Single Tile Size (m)**, **Meters per Unit**, **Grid Layout (Cols × Rows)**, **Per-Tile Resolution**, and optional **File Prefix**.
4. **Tune look & feel** — Switch to the **Live Sample Tester** tab (or expand **Advanced Settings**) to tweak spacing, jitter, unlit ratio, core radius, color/size variation, seed, and bloom radii.
5. **Generate & Export** — Click **Generate Texture**, inspect the result on a solid black canvas with optional cut lines, then click **Export PNG(s)**. Save/load repeatable setups via **File → Export/Import Settings Preset...**.

> **Tip:** Manage cached OSMnx responses and downloaded Geofabrik extracts from the **Data** menu (**Clear Cache...**, **Clear Downloaded Geofabrik Data...**, or **Open App Data Folder**).

---

## ⚙️ Headless CLI

Passing any argument to `streetnight.main` (or invoking `streetnight.cli` directly) runs in headless mode without importing `tkinter`. All progress logs go to `stderr`.

### Examples

```bash
# Show all flags
python -m streetnight.main --help

# Export a resolved preset without rendering
python -m streetnight.main --lat 40.218907 --lon -111.722434 --seed 99 --save-preset presets/provo.json

# Render from a GUI-exported preset and override seed + resolution
python -m streetnight.main --preset presets/provo.json --seed 123 --res 1024 -o out/tiles/

# Multi-tile render from a local PBF with forced tile-by-tile streaming
python -m streetnight.main --local-file region.osm.pbf \
  --lat 40.218907 --lon -111.722434 \
  --tile-size 4096 --cols 3 --rows 3 --res 2048 --prefix utah_ \
  --stream -o out/utah_grid/
```

### CLI Reference

<details>
<summary><strong>Input / Output</strong></summary>

| Flag | Description |
| :--- | :--- |
| `--version` | Show StreetNight version and exit |
| `--preset PATH` | Load base settings from a JSON preset (other flags override it) |
| `-o`, `--output PATH` | Output `.png` path (single tile) or output directory (single or multi-tile) |
| `--save-preset PATH` | Write the resolved parameters to a JSON preset file |
| `--sample` | Render the offline synthetic circular test city (single tile) |
| `--stream` | Force disk streaming for multi-tile grids (auto-enabled above `8192 px`) |
| `-q`, `--quiet` | Suppress progress and timing logs on `stderr` |

</details>

<details>
<summary><strong>Data Source & Grid</strong></summary>

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--source` | `geofabrik` | OSM source: `geofabrik`, `local`, or `overpass` |
| `--local-file PATH` | `""` | Path to local `.osm` / `.osm.pbf` (auto-selects `--source local`) |
| `--lat` | `40.218907` | Origin latitude `(0, 0)` |
| `--lon` | `-111.722434` | Origin longitude `(0, 0)` |
| `--tile-size METERS` | `8192` | Width/height of one tile in meters |
| `--meters-per-unit` | `1.0` | Engine scale factor written to `grid_manifest.json` |
| `--cols` | `1` | Grid columns (`1`..`20`) |
| `--rows` | `1` | Grid rows (`1`..`20`) |
| `--res` | `2048` | Per-tile resolution (`64`, `128`, `256`, `512`, `1024`, `2048`, `4096`, `8192`) |
| `--prefix` | `""` | Optional filename prefix |

</details>

<details>
<summary><strong>Lighting & Bloom</strong></summary>

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--road-spacing` | `55.0` | Base road light spacing (m) |
| `--spacing-jitter` | `0.75` | Spacing irregularity (`0`..`1`) |
| `--dark-chance` | `0.28` | Unlit / dark ratio (`0`..`1`) |
| `--light-radius` | `4.0` | Light core radius (m) |
| `--size-var` | `0.50` | Light size variation (`0`..`1`) |
| `--color-var` | `0.65` | Color temperature variation (`0`..`1`) |
| `--seed` | `42` | Deterministic random seed |
| `--intensity` | `1.0` | Master brightness multiplier |
| `--tight-bloom` | `14.0` | Tight halo radius (m) |
| `--wide-bloom` | `75.0` | Wide haze radius (m) |
| `--alpha-boost` | `1.30` | Glow alpha opacity multiplier |

</details>

---

## 📦 Output Format

Tiles are exported as straight-alpha **RGBA PNGs** named `{prefix}{row}_{col}.png` using 1-based top-left indexing (for example, `1_1.png`, `1_2.png`). Multi-tile exports also write a `grid_manifest.json` describing world-space tile centers:

```json
{
  "generator": "StreetNight",
  "origin_lat": 40.218907,
  "origin_lon": -111.722434,
  "grid_dim": "2x2",
  "total_tiles": 4,
  "tile_size_meters": 8192,
  "meters_per_unit": 1.0,
  "tile_size_units": 8192.0,
  "tile_resolution_px": 2048,
  "indexing": "1-based top-left (row_col)",
  "tiles": [
    {
      "filename": "1_1.png",
      "row": 1,
      "col": 1,
      "grid_offset_x": -0.5,
      "grid_offset_z": -0.5,
      "world_center_meters_x": -4096.0,
      "world_center_meters_z": -4096.0,
      "unit_center_x": -4096.0,
      "unit_center_z": -4096.0
    }
  ]
}
```

---

## 💾 Data Storage & Caching

| OS | App Data Directory |
| :--- | :--- |
| **Windows** | `%LOCALAPPDATA%\StreetNight` |
| **macOS** | `~/Library/Application Support/StreetNight` |
| **Linux** | `$XDG_DATA_HOME/streetnight` *(default `~/.local/share/streetnight`)* |

Inside that directory: `geofabrik/` holds the region index and downloaded `.osm.pbf` extracts, `cache/` holds OSMnx HTTP responses, and `settings.json` persists your UI theme and map style preferences.

---

## 🗂️ Project Structure

```text
StreetNight/
├── assets/
├── streetnight/
│   ├── __init__.py      # Package version metadata
│   ├── main.py          # Entry point (GUI by default, CLI when flags are passed)
│   ├── cli.py           # Headless argparse CLI
│   ├── config.py        # Constants, palettes, paths, StreetNightParams schema
│   ├── geofabrik.py     # Geofabrik index lookup & atomic .osm.pbf downloads
│   ├── data_loader.py   # OSM loading (Geofabrik / Local / Overpass) + MP worker
│   ├── renderer.py      # Vectorized light sampler, bloom, & tiled streamer
│   ├── sample_city.py   # Offline synthetic circular test city
│   ├── exporter.py      # Unicode-safe RGBA PNG export, presets, grid_manifest.json
│   └── ui/
│       ├── __init__.py
│       ├── app.py       # Main Tkinter window & subprocess orchestration
│       ├── map_panel.py # Interactive tkintermapview panel + Toner filters
│       ├── preview.py   # Zoom/pan RGBA preview canvas with cut lines
│       └── theme.py     # Light / Dark / System detection & ttk styling
├── .gitattributes
├── .gitignore
├── LICENSE
├── pyproject.toml
├── README.md
├── repomix.config.json
└── requirements.txt
```

---

## 📜 License & Attribution

- Code is licensed under the [MIT License](LICENSE).
- Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) (ODbL).
- Regional extracts provided by [Geofabrik](https://download.geofabrik.de/).

## Status / Support

This is a personal tool shared **as-is**. I'm not actively maintaining it, monitoring issues, or taking feature requests—feel free to fork it and adapt it to your own needs.