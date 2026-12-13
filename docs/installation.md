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
# Vector GIS support (geopandas, shapely)
pip install "anymap-ts[vector]"

# Local raster support (localtileserver, matplotlib, rasterio)
pip install "anymap-ts[raster]"

# High-performance columnar & scientific data (pyarrow, duckdb, shapely, xarray, mapclassify)
pip install "anymap-ts[analytics]"

# Static PNG/PDF & GIF export (playwright, pillow)
pip install "anymap-ts[export]"
playwright install chromium

# Web app framework integration (solara)
pip install "anymap-ts[webapps]"

# All optional extras (vector, raster, webapps, analytics, export)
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
| `GOOGLE_MAPS_API_KEY` | `GoogleMapsMap`, `CesiumMap` | Google Maps JS API key (also used optionally for Cesium `add_google_photorealistic_3d_tiles()`) |
| `RUSTGIS_WEB_URL` | `RustGISMap` | Optional self-hosted or local RustGIS web app URL (defaults to `https://web.rustgis.app/`) |
| `ARCGIS_API_KEY` | `ArcGISMap` | Optional ArcGIS Platform API key for `arcgis/*` basemaps and private Portal items |
| `AZURE_MAPS_KEY` | `AzureMapsMap` | Azure Maps subscription key for Azure Maps Web SDK v3 basemaps, traffic, and weather overlays |
| `ANYMAP_MCP_WORKSPACE` | `anymap-ts-mcp` | Workspace directory confining MCP file reads and writes (defaults to current working directory) |
| `ANYMAP_USE_CDN` | All `MapWidget` subclasses | Enable external CDN bundle loading (`1`/`true`/`yes`/`on`) |
| `ANYMAP_CDN_URL` | All `MapWidget` subclasses | Custom base URL for `anymap-ts` ES module bundles (defaults to jsDelivr) |
