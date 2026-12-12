# anymap-ts

[![image](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/opengeos/anymap-ts/blob/main)
[![notebook-link](https://img.shields.io/badge/notebook-link-e2d610?logo=jupyter&logoColor=white)](https://notebook.link/github/opengeos/anymap-ts/)
[![image](https://img.shields.io/pypi/v/anymap-ts.svg)](https://pypi.python.org/pypi/anymap-ts)
[![image](https://static.pepy.tech/badge/anymap-ts)](https://pepy.tech/project/anymap-ts)
[![image](https://img.shields.io/conda/vn/conda-forge/anymap-ts.svg)](https://anaconda.org/conda-forge/anymap-ts)
[![Conda Downloads](https://img.shields.io/conda/dn/conda-forge/anymap-ts.svg)](https://anaconda.org/conda-forge/anymap-ts)
[![Conda Recipe](https://img.shields.io/badge/recipe-anymap--ts-green.svg)](https://github.com/conda-forge/anymap-ts-feedstock)
[![npm version](https://img.shields.io/npm/v/anymap-ts.svg)](https://www.npmjs.com/package/anymap-ts)
[![image](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

**A Python package for creating interactive maps with anywidget and TypeScript**

-   GitHub repo: <https://github.com/opengeos/anymap-ts>
-   Documentation: <https://ts.anymap.dev>
-   PyPI: <https://pypi.python.org/pypi/anymap-ts>
-   Free software: MIT License

## Features

-   **Nine unified mapping engines** behind a consistent Python `anywidget` API
-   **Zero-copy GeoArrow binary transport** (`add_geoarrow`) avoiding JSON serialization overhead for large point datasets
-   **Cloud-native GeoParquet & DuckDB-Wasm SQL** (`add_geoparquet`, `query_sql`) with HTTP range requests in the browser
-   **Scientific Python adapters** accepting `GeoDataFrame`, `pandas`, `Polars`, `PyArrow`, `DuckDB` relations, `PySTAC` items, and in-memory `xarray.DataArray` rasters directly
-   **Thematic cartography & spatial analysis** including bivariate choropleths, dot-density, proportional symbols, Fisher-Jenks / Head-Tail breaks, buffer, clip, spatial join, elevation profiles, and viewsheds
-   **OGC & enterprise GIS protocols** (OGC API Features/Tiles, WFS, ArcGIS REST, Overpass/OSM, and Overture Maps PMTiles)
-   **Unified spatiotemporal playback & 3D rendering** (`add_time_control`, GIF animation export, Cesium 3D GIS, and MapLibre 3D Gaussian Splatting)
-   **Linked multi-map views & grids** (`link_maps`, `GridMap`) synchronizing cameras across different backends
-   **Declarative project serialization** (`to_dict`, `from_dict`, `save`, `load`, `to_geolibre_project`) with automatic credential redaction
-   **Publication-ready exports & web app deployment** to standalone HTML, static PNG/PDF with cartographic overlays, Marimo, Panel, Streamlit, Gradio, Shiny, Solara, and JupyterLite

## Supported Libraries

| Library | Class | Description | Use Case |
|---------|-------|-------------|----------|
| **MapLibre GL JS** | `Map` / `MapLibreMap` | Open-source vector maps | Default, general-purpose mapping, COG/Zarr/LiDAR/PMTiles, 3D terrain & Gaussian splatting |
| **Mapbox GL JS** | `MapboxMap` | Commercial vector maps | Mapbox Studio styles, 3D terrain |
| **Leaflet** | `LeafletMap` | Lightweight, mobile-friendly | Simple 2D maps, clustering, draw/measure, smallest bundle |
| **OpenLayers** | `OpenLayersMap` | Feature-rich, enterprise | WMS/WMTS, custom projections, graticules |
| **DeckGL** | `DeckGLMap` | GPU-accelerated | Large-scale data visualization, GeoArrow binary layers, H3/hexagons |
| **Cesium** | `CesiumMap` | 3D globe | 3D Tiles, Google Photorealistic 3D Tiles, CZML/KML, glTF, clipping planes |
| **KeplerGL** | `KeplerGLMap` | Data exploration | Interactive visual analytics UI with bidirectional state sync |
| **Potree** | `PotreeViewer` | Point clouds | High-density LiDAR visualization (Potree 1.x/2.0) |
| **GeoLibre** | `GeoLibreMap` | Embedded GIS workbench | Full desktop-style web GIS via `postMessage` bridge |

See [Choosing a Backend](backend_comparison.md) for the full capability matrix and programmatic discovery (`recommend_backend`).

## Installation

```bash
pip install anymap-ts
```

## Quick Start

```python
from anymap_ts import Map

# Create a map centered on San Francisco
m = Map(center=[-122.4, 37.8], zoom=10)
m.add_basemap("OpenStreetMap")
m.add_draw_control()
m
```

## Explore Further

-   [Usage Guide](usage.md) for core workflows across all nine backends
-   [Data Pipelines](data_pipelines.md) for GeoArrow, GeoParquet, DuckDB SQL, and scientific Python adapters
-   [Geospatial Analytics & OGC](geospatial_analytics.md) for cartographic styling, spatial analysis, OGC/ArcGIS/Overpass/Overture, timelines, and Gaussian splatting
-   [Export, Projects & Linked Maps](export_and_projects.md) for HTML/PNG/PDF export, `save()`/`load()`, and cross-backend `link_maps()`/`GridMap`
-   [Web App Frameworks](webapps.md) for Marimo, Panel, Streamlit, Gradio, Shiny, and JupyterLite
