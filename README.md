<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/StreetNight_Banner_Dark.png" />
  <source media="(prefers-color-scheme: light)" srcset="assets/StreetNight_Banner.png" />
  <img src="assets/StreetNight_Banner.png" alt="StreetNight Banner" width="520" />
</picture>

# StreetNight

**Procedural OpenStreetMap Night Texture Generator**

Generate seamless, straight-alpha RGBA or opaque black-backed RGB city night-light textures and tile grids from OpenStreetMap road networks and building footprints — via desktop GUI or headless CLI.

<p>
  <a href="https://github.com/Pyrenol/StreetNight/releases/latest"><img src="https://img.shields.io/github/v/release/Pyrenol/StreetNight?style=flat-square&label=release&color=f59e0b" alt="Latest Release" /></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-3776ab?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/license-MIT-22c55e?style=flat-square" alt="MIT License" />
  <img src="https://img.shields.io/badge/data-OpenStreetMap-7ebc6f?style=flat-square&logo=openstreetmap&logoColor=white" alt="OpenStreetMap Data" />
  <img src="https://img.shields.io/badge/mode-GUI%20%2B%20CLI-64748b?style=flat-square" alt="GUI and CLI" />
</p>

<p>
  <a href="https://github.com/Pyrenol/StreetNight/releases/latest">
    <img src="https://img.shields.io/badge/%E2%AC%87%EF%B8%8F_Download_Latest_Release-GitHub_Releases-0067c0?style=for-the-badge" alt="Download Latest Release" />
  </a>
</p>

<img src="docs/StreetNight_Hero.png" alt="StreetNight Hero Screenshot" width="900" />
<br />
<sub><b>Note</b>: Shared <b><i>as-is</i></b> for personal use. Issues and pull requests aren't actively monitored—if you need changes or fixes, feel free to fork the repo.</sub>
</div>

---

## ✨ Features

- **Real-world OSM lighting synthesis** — Distributes deterministic, seeded lights along road tiers (`motorway`, `trunk`, `primary`, `secondary`, `tertiary`, `residential`) and building footprints with warm sodium and cool LED palettes, warm ↔ cool bias control, per-tier road toggles, and a building density slider.
- **Seamless multi-tile grids (up to `20×20`)** — World-space coordinate hashing keeps tile edges consistent across boundaries, with padded overlap, independent tight/wide Gaussian bloom weights, and `top_left` or `center` tile naming.
- **Flexible PNG export** — Export as straight-alpha **RGBA** (`rgba`) or opaque black-backed 3-channel **RGB** (`rgb_black`).
- **Automatic streaming for huge grids** — Grids larger than `8192 px` on a side stream tile-by-tile directly to disk with a downscaled preview mosaic and `grid_manifest.json`.
- **Three OSM data sources** — Auto-downloaded **Geofabrik** regional extracts (smallest covering `.osm.pbf`), **Local File** (`.osm`, `.xml`, `.pbf`, `.osm.pbf` via `pyogrio`), or **Overpass API** with mirror fallback.
- **Interactive Desktop GUI** —
  - Built-in **Interactive Map Selector** (`tkintermapview`) with async Nominatim place search, click/right-click origin picker, grid bounds overlay, and map styles (`Default`, `Light Toner`, `Dark Toner`, `Colored OSM`).
  - **Live Sample Tester** using an offline synthetic circular city so you can dial in spacing, jitter, filters, color bias, and bloom before downloading map data.
  - **Light / Dark / Follow System** theming (with Windows 10/11 dark title bar support) and **JSON preset import/export**.
  - Background **multiprocessing** loader for large Geofabrik `.osm.pbf` files so the UI stays responsive.
- **Headless CLI for pipelines** — Runs without importing `tkinter` or `tkintermapview`, supports JSON presets plus flag overrides, and writes logs to `stderr`.

---

## 📸 Screenshots

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/StreetNight_MapStyles.png" alt="Interactive Map Selector" width="100%" />
      <br />
      <sub><strong>Interactive Map Selector</strong> — Toner / Dark / Colored OSM preview with tile grid overlay</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/StreetNight_TexturePreview.png" alt="Generated Texture Preview" width="100%" />
      <br />
      <sub><strong>Texture Preview</strong> — Zoom/pan preview with toggleable tile cut lines & labels</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/StreetNight_LiveSample.png" alt="Live Sample Tester" width="100%" />
      <br />
      <sub><strong>Live Sample Tester</strong> — Instant offline tuning on the synthetic circular city</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/StreetNight_Result.png" alt="In-Engine Result" width="100%" />
      <br />
      <sub><strong>Dark Mode / Final Output</strong> — In-engine night overlay or dark-mode UI shot</sub>
    </td>
  </tr>
</table>

---

## 🚀 Quick Start

### Option 1: Download Pre-built Release

Grab the latest standalone GUI or CLI bundle from **[GitHub Releases →](https://github.com/Pyrenol/StreetNight/releases/latest)** (no Python install required).

- **Windows:** Extract `StreetNight-windows-gui.zip` (or `-cli.zip`) and launch `StreetNight.exe`.
- **macOS (Apple Silicon, experimental/unsigned):** Extract `StreetNight-macos-arm64-gui.zip` (if included in the release). Because builds are not code-signed or notarized, macOS Gatekeeper will block the first launch. Try opening `StreetNight.app` once, then go to **System Settings → Privacy & Security → Open Anyway** (or run `xattr -cr /path/to/StreetNight.app` in Terminal).

### Option 2: Run from Source

#### Requirements

- **Python 3.10+**
- `numpy`, `opencv-python`, `Pillow`, `geopandas`, `pandas`, `shapely`, `osmnx`, `pyogrio`
- Optional (for the interactive map tab in the GUI): `tkintermapview`

#### Installation

```bash
git clone [https://github.com/Pyrenol/StreetNight.git](https://github.com/Pyrenol/StreetNight.git)
cd StreetNight

python -m venv .venv
# Windows (PowerShell):
.venv\Scripts\Activate.ps1
# macOS / Linux:
source .venv/bin/activate

pip install -r requirements.txt
```

#### Launch the GUI

```bash
python -m streetnight.main
```

#### Quick Offline CLI Smoke Test

No map download or GUI libraries required:

```bash
python -m streetnight.main --sample --res 512 -o out/test_city.png
```

---

## 🖥️ GUI Workflow

1. **Pick an origin** — Search a place in **Interactive Map Selector**, or click / right-click directly on the map to set `(0, 0)`. Switch tile aesthetics via **View → Map Style** (`Default`, `Light`, `Dark`, `Colored`).
2. **Choose a data source**:
   - **Geofabrik (Auto)** *(recommended)* — Fetches the cached `index-v1.json` (refreshed after 7 days) and downloads the smallest `.osm.pbf` extract covering your grid.
   - **Local File** — Point at your own `.osm`, `.xml`, `.pbf`, or `.osm.pbf` file.
   - **Overpass API** — Good for quick small areas; may rate-limit or time out on large grids.
3. **Configure grid & export options** — Set **Single Tile Size (m)**, **Meters per Unit**, **Grid Layout (Cols × Rows)**, **Per-Tile Resolution**, optional **Filename Prefix**, **Tile Naming** (`top_left` or `center`), and **Output Format** (`rgba` or `rgb_black`).
4. **Tune look & feel** — Switch to the **Live Sample Tester** tab (or expand **Advanced Settings**) to tweak spacing, jitter, unlit ratio, core radius, size/color variation, **Warm ↔ Cool Bias**, seed, **Road Tiers & Buildings** toggles + density, master brightness, tight/wide halo radii & weights, and **Glow Alpha (RGBA)**.
5. **Generate & Export** — Click **Generate Texture**, inspect the result on a solid black canvas with optional cut lines, then click **Save PNG (RGBA/RGB)** or **Export N Grid PNGs**. Save/load repeatable setups via **File → Export/Import Settings Preset...**.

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

# Multi-tile center-indexed opaque RGB render from a local PBF with forced streaming
python -m streetnight.main --local-file region.osm.pbf \
  --lat 40.218907 --lon -111.722434 \
  --tile-size 4096 --cols 3 --rows 3 --res 2048 --prefix utah_ \
  --indexing center --output-mode rgb_black --cool-ratio 0.35 \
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
| `--indexing` | `top_left` | Tile naming: `top_left` (`1_1`) or `center` (`-1_0`, `0_0`, `1_0`) |
| `--output-mode` | `rgba` | PNG format: `rgba` (straight-alpha) or `rgb_black` (opaque 3-channel RGB) |
| `--meters-per-unit` | `1.0` | Engine scale factor written to `grid_manifest.json` |
| `--cols` | `1` | Grid columns (`1`..`20`) |
| `--rows` | `1` | Grid rows (`1`..`20`) |
| `--res` | `2048` | Per-tile resolution (`64`, `128`, `256`, `512`, `1024`, `2048`, `4096`, `8192`) |
| `--prefix` | `""` | Optional filename prefix |

</details>

<details>
<summary><strong>Lighting, Filters & Bloom</strong></summary>

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--road-spacing` | `55.0` | Base road light spacing (m) |
| `--spacing-jitter` | `0.75` | Spacing irregularity (`0`..`1`) |
| `--dark-chance` | `0.28` | Unlit / dark ratio (`0`..`1`) |
| `--light-radius` | `4.0` | Light core radius (m) |
| `--size-var` | `0.50` | Light size variation (`0`..`1`) |
| `--color-var` | `0.65` | Color temperature variation (`0`..`1`) |
| `--cool-ratio` | `0.50` | Warm-to-cool bias (`0` = warm, `0.5` = default tier mix, `1` = cool) |
| `--seed` | `42` | Deterministic random seed |
| `--highways` / `--no-highways` | enabled | Include/exclude `motorway` & `trunk` roads |
| `--arterials` / `--no-arterials` | enabled | Include/exclude `primary` & `secondary` roads |
| `--local-roads` / `--no-local-roads` | enabled | Include/exclude `tertiary` & `residential` roads |
| `--buildings` / `--no-buildings` | enabled | Include/exclude building lights |
| `--building-density` | `1.0` | Fraction of lit buildings to keep (`0`..`1`) |
| `--intensity` | `1.0` | Master brightness multiplier |
| `--tight-bloom` | `14.0` | Tight halo radius (m) |
| `--tight-bloom-weight` | `0.65` | Tight halo blend weight |
| `--wide-bloom` | `75.0` | Wide haze radius (m) |
| `--wide-bloom-weight` | `0.28` | Wide haze blend weight |
| `--alpha-boost` | `1.30` | Glow alpha opacity multiplier (`rgba` mode only) |

</details>

---

## 📦 Output Format

Tiles can be exported in two formats:

- **`rgba` (default):** Straight-alpha 4-channel PNGs with RGB zeroed wherever 8-bit alpha is `0`.
- **`rgb_black`:** Opaque 3-channel 24-bit RGB PNGs on a solid black background (`alpha_boost` is ignored so colors aren't shifted).

Tile naming supports two indexing modes:

- **`top_left` (default):** `{prefix}{row}_{col}.png`, 1-based from top-left (for example, `1_1.png`, `1_2.png`).
- **`center`:** `{prefix}{x}_{z}.png`, 0-based around the center (`x = col - cols // 2`, `z = row - rows // 2`; for example, `-1_-1.png` … `0_0.png` … `1_1.png` on a `3×3` grid).

Multi-tile exports also write a `grid_manifest.json` describing world-space tile centers:

```json
{
  "generator": "StreetNight",
  "attribution": "Map data © OpenStreetMap contributors (ODbL) — [https://www.openstreetmap.org/copyright](https://www.openstreetmap.org/copyright)",
  "origin_lat": 40.218907,
  "origin_lon": -111.722434,
  "grid_dim": "2x2",
  "total_tiles": 4,
  "tile_size_meters": 8192,
  "meters_per_unit": 1.0,
  "tile_size_units": 8192.0,
  "tile_resolution_px": 2048,
  "indexing": "1-based top-left (row_col)",
  "output_mode": "rgba",
  "tiles": [
    {
      "filename": "1_1.png",
      "row": 1,
      "col": 1,
      "tile_x": -1,
      "tile_z": -1,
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
├── .github/workflows/   # CI test matrix & release bundle builds
├── assets/              # App icons & light/dark banners
├── docs/                # README screenshots
├── streetnight/
│   ├── __init__.py      # Package version metadata
│   ├── main.py          # Entry point (GUI by default, CLI when flags are passed)
│   ├── cli.py           # Headless argparse CLI
│   ├── config.py        # Constants, palettes, paths, StreetNightParams schema
│   ├── geofabrik.py     # Geofabrik index lookup & atomic .osm.pbf downloads
│   ├── data_loader.py   # OSM loading (Geofabrik / Local / Overpass) + MP worker
│   ├── renderer.py      # Vectorized light sampler, bloom, & tiled streamer
│   ├── sample_city.py   # Offline synthetic circular test city
│   ├── exporter.py      # Unicode-safe RGBA/RGB PNG export, presets, grid_manifest.json
│   └── ui/
│       ├── __init__.py
│       ├── app.py       # Main Tkinter window & subprocess orchestration
│       ├── map_panel.py # Interactive tkintermapview panel + Toner filters
│       ├── preview.py   # Zoom/pan preview canvas with cut lines
│       └── theme.py     # Light / Dark / System detection & ttk styling
├── tests/               # pytest unit & smoke tests
├── .gitattributes
├── .gitignore
├── LICENSE
├── THIRD_PARTY_NOTICES.md
├── pyproject.toml
├── README.md
├── repomix.config.json
└── requirements.txt
```

---

## 📜 License & Attribution

- Code is licensed under the [MIT License](LICENSE).
- Third-party library notices are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- Map data and preview tiles © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) (ODbL). If you publicly publish textures generated from OSM data, include OpenStreetMap attribution.
- Regional extracts provided by [Geofabrik](https://download.geofabrik.de/). Place search powered by [Nominatim](https://nominatim.org/); optional fallback queries use the Overpass API.

## Status / Support

This is a personal tool shared **as-is**. I'm not actively maintaining it, monitoring issues, or taking feature requests—feel free to fork it and adapt it to your own needs.