# Changelog

All notable changes to **StreetNight** will be documented in this file.

## [1.1] - 2026-12-23

### Added
- **Output Formats (`rgba` & `rgb_black`)**: Added support for exporting opaque 3-channel black-backed RGB PNGs (`--output-mode rgb_black`) alongside straight-alpha RGBA (`--output-mode rgba`). In `rgb_black` mode, `alpha_boost` is ignored to prevent color shifting.
- **Tile Indexing Modes (`top_left` & `center`)**: Added support for 0-based center-indexed tile naming (`{prefix}{x}_{z}.png`, e.g., `-1_0.png`, `0_0.png`, `1_0.png`) in addition to the default 1-based top-left naming (`1_1.png`). Added `tile_x` and `tile_z` fields to `grid_manifest.json`.
- **Road Tier & Building Filters**: Added independent toggles to include/exclude highways (`motorway`/`trunk`), arterials (`primary`/`secondary`), local roads (`tertiary`/`residential`), and buildings, plus a `building_density` slider (`0.0`–`1.0`) in both the GUI and CLI (`--highways`/`--no-highways`, `--arterials`/`--no-arterials`, `--local-roads`/`--no-local-roads`, `--buildings`/`--no-buildings`, `--building-density`).
- **Warm ↔ Cool Color Bias**: Added a `--cool-ratio` parameter (`0.0` = warm sodium-vapor, `0.5` = default tier mix, `1.0` = cool LED) to shift the overall lighting color balance.
- **Independent Bloom Weights**: Exposed `--tight-bloom-weight` and `--wide-bloom-weight` controls in the GUI and CLI, allowing independent tuning or disabling of tight halos and wide haze.
- **Reset to Defaults**: Added a "Reset Settings to Defaults..." action to the **File** menu and a "Reset All Settings to Defaults" button in the Advanced Settings panel.
- **macOS Apple Silicon Release Builds**: Added a `build-macos-arm64` job in `.github/workflows/release.yml` to build, smoke-test, and publish `.app` GUI and CLI PyInstaller bundles on `macos-15`.
- **Tag Version Verification**: Added a release workflow check to ensure the Git release tag matches `streetnight.__version__`.
- **Third-Party Notices & Attribution**: Added `THIRD_PARTY_NOTICES.md`, a clickable OpenStreetMap attribution bar in the map panel, updated the About dialog, and included an `attribution` field in `grid_manifest.json`.
- **Expanded Test Suite**: Added unit tests in `tests/test_geofabrik.py` and `tests/test_ui_helpers.py`, plus new test coverage for tile indexing, RGB output, filters, cool ratio, bloom weights, straight-alpha invariants, and border continuity.

### Changed
- **Async Nominatim Geocoding**: Replaced blocking `ox.geocode()` / `set_address()` calls in the interactive map selector with a rate-limited, cached, background-threaded Nominatim lookup using `certifi` SSL context support.
- **Conditional Local File Picker**: In the GUI, the Local File path entry and Browse button are now hidden unless the "Local File" data source is selected.
- **Preview & Export Labels**: Updated preview canvas cut-line labels, map panel single-tile markers, and save/export button labels to reflect the active `tile_indexing` and `output_mode`.
- **User-Agent Headers**: Updated HTTP `User-Agent` strings across OSMnx, Geofabrik, and Nominatim requests to reference the GitHub repository URL.
- **Documentation**: Updated `README.md` with pre-built release download instructions (including macOS Gatekeeper notes), new CLI flags, output format examples, and updated badges/screenshots.
- **Package Version**: Bumped `__version__` from `"1.0"` to `"1.1"`.

### Fixed
- **Straight-Alpha Truncation**: Zeroed RGB channels for any pixel whose packed 8-bit alpha value truncates to `0` in `rgba` mode.
- **Empty Light Cloud Rendering**: Ensured empty renders in `rgb_black` mode return an opaque black canvas (`alpha = 255`) rather than transparent pixels.
- **Bloom Computation**: Computed tight and wide Gaussian blurs from the unblurred canvas before merging in-place, preventing compounding blur artifacts.
- **Cross-Platform Folder Opening**: Hardened `_open_folder_in_os` with normalized absolute paths, `DEVNULL` stdio handling, Windows `explorer.exe` fallback, and a clear error message if `xdg-open` is missing on Linux.

## [1.0] - Initial Release
- Initial public release with desktop GUI, headless CLI, Geofabrik/Local/Overpass loaders, live synthetic city tester, and Windows release bundles.