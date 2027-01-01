# Changelog

All notable changes to Chorokit will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Planned for v0.4.0 - Convince and scale
- Metro and non-US example maps
- Tested SVG and PDF output
- Gallery-driven docs site, ColorBrewer guide, CLI tutorials
- Smarter classification defaults and palette `k` guardrails
- More named projections as examples need them
- Layout presets distilled from the example gallery

---

## [0.3.1] - 2027-01-01

### Changed
- A warning reports values outside the legend breaks, including zero and negative
  values with `log=True`. They still take the nearest end color
- A warning reports a `palette` set on a continuous legend, which uses `cmap`
- Overlays no longer widen the map view. Parts beyond the main layer are cropped
- Theme fonts and colors no longer stay in Matplotlib's global settings. Text added
  to a figure afterward uses your own settings instead of Barlow

### Fixed
- A palette without a count, such as `--palette Blues` or `palette=("Blues", None)`,
  was ignored on binned maps. It now fits the number of classes
- The CLI rejects a malformed palette count such as `Blues:x`
- A binned map with a scheme no longer fails when every value is missing
- The Los Angeles County example is labeled by census tract, not block

---

## [0.3.0] - 2026-12-25

### Added
- `plot_us_choropleth()` for national state or county maps with Alaska and
  Hawaii scaled and repositioned in one composite map with one classification
  and legend
- General-purpose `Inset` panels for `plot_choropleth()`
- CLI `--us-composite FIPS_COLUMN` support (`--us-insets` remains an alias)
- A 50-state population example using official 2020 Census resident counts
- County demographic examples updated to include Alaska and Hawaii
- `LegendConfig(kind="categorical")` with `categories`, drawn as labeled swatches,
  and CLI `--categories`
- `Overlay.hatch` for hatched areas and `Overlay.label` for a legend swatch

### Changed
- Long titles, subtitles, sources and credits wrap to the content width, and the
  figure grows by the added lines
- Automatic breaks are rounded to readable numbers, and the map and legend use the
  same rounded values. Places close to a class edge can change color. Explicit
  `breaks` are used as given
- Binning a text column raises an error that points to `kind="categorical"`
- The source package on PyPI holds only the code, README, changelog and license

### Fixed
- 31 ColorBrewer palette and class-count combinations that did not match the
  reference values, in `RdYlGn`, `PuRd`, `PuBuGn`, `PuBu`, `YlGn` and `Oranges`.
  Maps that use these through `palette` change color
- Short black marks at the class edges of binned legends
- Legend labels for automatic breaks no longer show long decimals, such as
  `0.000000–21.829736`
- `plot_choropleth()` no longer changes the `LayoutConfig` passed to it
- Repository links in the README and package metadata, and README images on PyPI
- The package includes the license for the bundled Barlow fonts

---

## [0.2.0] - 2026-07-20

### Added
- Deterministic inches-based layout engine (`layout.py`): figure height is derived
  from the projected map's aspect ratio plus fixed-size text and legend bands
- `LayoutConfig.width` replaces `figure_size`; optional `max_height` caps tall maps
- Visual regression suite (`pytest-mpl`) covering wide, tall and square geographies
  across legend and text variants, with committed baselines
- `tools/gallery.py` contact-sheet renderer for eyeballing the full case matrix
- Unit tests for classification, labeling, projection and layout math
- GitHub Actions workflow running the test suite on Python 3.10 and 3.12
- `Overlay` for drawing boundary layers (e.g. state lines) on top of the choropleth
- Legend options: `align` (center/left), `log` classification, `round_breaks`,
  `label_style` (interval/boundary), `compact` and `percent` label formats,
  and an automatic "No data" swatch when the value column has missing values
- USDA Census of Agriculture county-map examples (`examples/ag_census_maps.py`)
- Bundled Barlow typeface as the default theme font (falls back to DejaVu Sans)

### Changed
- Top and bottom legends are always horizontal; `orientation` on `LegendConfig`
  is ignored (kept for compatibility)
- CLI `--width` replaces `--figsize`; saved images use the exact canvas size
  (no `bbox_inches="tight"`)
- Interval labels use thousands separators and shared decimal precision
- Default theme font is Barlow (bundled); falls back to DejaVu Sans

### Fixed
- Map alignment for tall/narrow geographies: map is centered, figure height
  follows the data aspect instead of a fixed canvas
- `compute_breaks` dedupes colliding quantile edges and clamps `k` to the number
  of unique values
- Replaced deprecated `matplotlib.cm.get_cmap` with `matplotlib.colormaps`

### Removed
- Fraction-based `legend_rectangles` helper (layout now owns rectangle math)

---

## [0.1.0] - 2025-11-19

### Added
- ColorBrewer 2.0 integration with 35 palettes (sequential, diverging, qualitative)
- Layout system with title, subtitle, legend, map and source hierarchy
- Auto-projection: UTM for local/regional data, EPSG:5070 for CONUS
- `plot_choropleth()` API with `LegendConfig` and `LayoutConfig`
- CLI (`chorokit` / `ckit`) mirroring the Python API
- LA County demographics and US population examples

## [0.0.1] - 2024-11-17

### Added
- Initial project structure
- Basic choropleth plotting functionality
- Legend and layout configuration classes
- Auto-projection for geographic data
