# Installation

## Stable release

To install `anymap-ts` from PyPI:

```bash
pip install anymap-ts
```

To install `anymap-ts` from conda-forge:

```bash
conda install -c conda-forge anymap-ts
```

## From sources

```bash
pip install git+https://github.com/opengeos/anymap-ts
```

## Optional dependencies

`anymap-ts` keeps its core install lightweight and exposes focused optional extras:

```bash
# Vector GIS support (geopandas, shapely, pyproj, fiona, mapclassify)
pip install "anymap-ts[vector]"

# Local raster support (localtileserver, rasterio, matplotlib)
pip install "anymap-ts[raster]"

# High-performance columnar & scientific data (pyarrow, duckdb, xarray, rioxarray)
pip install "anymap-ts[analytics]"

# Static PNG/PDF & GIF export (playwright, pillow)
pip install "anymap-ts[export]"
playwright install chromium

# Web app framework integrations (marimo, panel, streamlit, gradio, shiny, shinywidgets)
pip install "anymap-ts[webapps]"

# Standard combined install (vector + raster + webapps)
pip install "anymap-ts[all]"
```

## Development installation

```bash
git clone https://github.com/opengeos/anymap-ts.git
cd anymap-ts
pip install -e ".[dev]"
npm install --legacy-peer-deps
npm run build:lib
```

## Environment Variables

| Variable | Used By | Description |
|----------|---------|-------------|
| `MAPBOX_TOKEN` | `MapboxMap`, `KeplerGLMap` | Mapbox access token |
| `CESIUM_TOKEN` | `CesiumMap` | Cesium Ion access token |
| `GOOGLE_MAPS_API_KEY` | `CesiumMap` | Optional Google Maps API key for `add_google_photorealistic_3d_tiles()` |
| `ANYMAP_USE_CDN` | All `MapWidget` subclasses | Enable external CDN bundle loading (`1`/`true`/`yes`/`on`) |
| `ANYMAP_CDN_URL` | All `MapWidget` subclasses | Custom base URL for `anymap-ts` ES module bundles (defaults to jsDelivr) |
