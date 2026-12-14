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

**A comprehensive Python and TypeScript interactive mapping library built on anywidget.**

- GitHub repo: <https://github.com/opengeos/anymap-ts>
- Documentation: <https://ts.anymap.dev>
- PyPI: <https://pypi.python.org/pypi/anymap-ts>
- Free software: MIT License

## Features

- **Fluent `LayerHandle` API & bound namespaces**: Most layer-creating `add_*` methods return a chainable `LayerHandle` (`str` subclass with `.set_opacity()`, `.hide()`, `.show()`, `.zoom_to()`, `.remove()`, `.exists`, and `.config`; exceptions include `add_stream_layer()` returning `StreamLayerHandle`, analytical helpers like `add_viewshed()` returning a result dict, and style-switching basemaps such as `GoogleMapsMap.add_basemap("satellite")` returning `None` or a plain `str`), paired with `m.layers`, unified `remove_layer()`, bound namespaces (`m.controls`, `m.deck`, `m.draw`, `m.lidar`, `m.animation`), and typed `RasterRenderOptions` / `ControlGridOptions`
- **Sixteen unified mapping engines** behind a consistent Python `anywidget` API (`MapLibreMap`, `MapboxMap`, `LeafletMap`, `OpenLayersMap`, `DeckGLMap`, `CesiumMap`, `KeplerGLMap`, `PotreeViewer`, `GeoLibreMap`, `GoogleMapsMap`, `RustGISMap`, `ArcGISMap`, `D3GeoMap`, `GlobeGLMap`, `AzureMapsMap`, `EChartsMap`)
- **One-line `explore()` and declarative `MapSpec` grammar** accepting GeoDataFrames, pandas/Polars DataFrames, PyArrow Tables, DuckDB relations, xarray DataArrays, GeoJSON, and lists of coordinate dicts
- **Full-geometry zero-copy GeoArrow binary transport** (`add_geoarrow` for Points, LineStrings, and extruded Polygons/MultiPolygons) plus local spatial vector tiling (`add_local_vector_tiles` or opt-in `add_vector(..., auto_vector_tile=True)` for datasets exceeding 50 MB)
- **Real-time streaming & interactive data workbench** with WebSocket/SSE/`AsyncIterator` streams and trails (`add_stream_layer`), dockable Attribute Tables (`add_attribute_table`), DuckDB-Wasm Spatial SQL Console (`add_sql_console`), STAC search (`add_stac_search`), 4D Zarr dimension scrubbers (`add_zarr_scrubber`), and Python + WebGL GPU raster band math (`add_band_math_layer`, `add_gpu_band_math`)
- **Next-gen 3D GIS & universal reactive brushing** including anisotropic 3D Gaussian Splatting (`.splat`, `.ply`, `.spz`), solar lighting (`solar_position`, `add_sun_control`), 3D viewsheds (`compute_viewshed`, `add_viewshed`), 3D distance/slope/cut-fill measurements, indoor floor switching (`add_indoor_control`), and cross-renderer Box/Lasso selection + `link_brushing()`
- **Storytelling, print composer & AI/MCP control** with scrollytelling `StoryMap`, publication `PrintLayout` (inset maps, graticules, dynamic scale bars, clipped vector SVG, HTML, and PDF), typed `describe_state()`/`apply_action()`, and `MapMcpServer`
- **Code-split CDN bundles & air-gapped offline CLI** (`anymap-ts download-assets`, `verify-assets`, `serve`) mirroring local bundles, DuckDB-Wasm, CesiumJS, KeplerGL (SRI-verified), and Protomaps PMTiles with SHA-256 manifests
- **Web app framework integration** for Marimo, Panel, Streamlit, Gradio, Shiny, Solara, and JupyterLite

## Supported Libraries

| Library | Class | Description | Use Case |
|---------|-------|-------------|----------|
| **MapLibre GL JS** | `Map` / `MapLibreMap` | Open-source vector maps | Default, general-purpose mapping, COG/Zarr/LiDAR/PMTiles, 3D terrain & Gaussian splatting |
| **Mapbox GL JS** | `MapboxMap` | Commercial vector maps | Mapbox Studio styles, 3D terrain |
| **Leaflet** | `LeafletMap` | Lightweight, mobile-friendly | Simple 2D maps, clustering, draw/measure, smallest bundle |
| **OpenLayers** | `OpenLayersMap` | Feature-rich, enterprise | WMS/WMTS, custom projections, graticules |
| **DeckGL** | `DeckGLMap` | Standalone GPU engine | Large-scale GeoArrow binary layers, H3/hexagons, 3D views |
| **Cesium** | `CesiumMap` | 3D globe | 3D Tiles, Google Photorealistic 3D Tiles, viewsheds, CZML/KML, glTF, clipping planes |
| **KeplerGL** | `KeplerGLMap` | Data exploration | Interactive visual analytics UI with bidirectional state sync |
| **Potree** | `PotreeViewer` | Point clouds | High-density LiDAR visualization (Potree 1.x/2.0) |
| **GeoLibre** | `GeoLibreMap` | Embedded GIS workbench | Full desktop-style web GIS via `postMessage` bridge |
| **Google Maps** | `GoogleMapsMap` | Google Maps JS API (CDN) | Satellite/hybrid/terrain imagery, live traffic/transit/bicycling, Street View, heatmaps |
| **RustGIS** | `RustGISMap` | Embedded WebAssembly GIS | 3D globe, custom EPSG projections, COG/PMTiles/Zarr, `.rgis` project sync |
| **ArcGIS Maps SDK** | `ArcGISMap` | Esri ArcGIS Maps SDK (CDN) | 2D MapView & 3D SceneView, FeatureServer/MapServer/WebMap, Legend/LayerList |
| **D3-Geo** | `D3GeoMap` | Offline pure-SVG cartography | 20+ projections (Equal Earth, Robinson, Albers USA, Orthographic), choropleths, bubbles, native SVG |
| **Globe.gl** | `GlobeGLMap` | Three.js 3D storytelling globe | Token-free 3D animated arcs, pulsing rings, hex-bins, extruded choropleths, paths, and labels |
| **Azure Maps** | `AzureMapsMap` | Microsoft Azure Maps Web SDK v3 (CDN) | Road/night/satellite styles, traffic, weather radar/infrared, heatmaps, custom XYZ tiles |
| **Apache ECharts** | `EChartsMap` | Offline thematic & SVG maps | Interactive `visualMap` choropleths, animated flow lines, pulsing hubs, heatmaps, custom SVG maps |

See [Choosing a Backend](backend_comparison.md) for the full capability matrix and programmatic discovery (`recommend_backend`).

## Installation

```bash
pip install anymap-ts
```

## Quick Start

```python
import anymap_ts
from anymap_ts import Map

# One-line explorer
m = anymap_ts.explore(
    [{"name": "San Francisco", "lng": -122.4194, "lat": 37.7749, "pop": 870000}],
    column="pop",
    tooltip=["name", "pop"],
)

# Fluent LayerHandle & bound namespaces
places = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [-122.4194, 37.7749]},
            "properties": {"name": "San Francisco", "value": 870000},
        }
    ],
}
m2 = Map(center=[-122.4, 37.8], zoom=10)
m2.add_basemap("CartoDB.Positron")
layer = m2.add_vector(places, name="places", color="value", colormap="viridis", hover=True)
layer.set_opacity(0.8).zoom_to()
m2.controls.add_layer_control(collapsed=False)
m2
```

## Explore Further

- [Unified API & Namespaces](api_ergonomics.md) for fluent `LayerHandle`, bound namespaces (`controls`, `deck`, `draw`, `lidar`, `animation`), declarative styling, typed options, and async GL RPCs
- [Quick Explore & Offline CLI](explore_and_offline.md) for `explore()`, `MapSpec`, and air-gapped `anymap-ts` CLI
- [Usage Guide](usage.md) for core workflows across all sixteen backends
- [Data Pipelines](data_pipelines.md) for full-geometry GeoArrow, automatic vector tiling, GeoParquet, and DuckDB SQL
- [Streaming & Data Workbench](streaming_and_workbench.md) for live streams, Attribute Tables, SQL Console, GPU band math, STAC, and 4D Zarr
- [3D GIS & Reactive Brushing](three_d_and_brushing.md) for `.splat`/`.ply`/`.spz` Gaussian splats, solar/viewshed/3D measurements, indoor floors, and `link_brushing()`
- [StoryMap, Print & AI Control](storymap_print_ai.md) for scrollytelling, `PrintLayout` SVG/HTML/PDF, and typed AI actions
- [MCP Server](mcp.md) for connecting Claude Desktop, Claude Code, Cursor, Antigravity, and VS Code to `anymap-ts-mcp`
- [Modular Architecture](architecture.md) for `BaseGLRenderer`, lazy plugins, and code-split CDN bundles
- [Geospatial Analytics & OGC](geospatial_analytics.md) for cartographic styling, spatial analysis, OGC/ArcGIS/Overpass/Overture, and timelines
- [Export, Projects & Linked Maps](export_and_projects.md) for HTML/PNG/PDF export, `save()`/`load()`, `to_geolibre_project()`, and `link_maps()`/`GridMap`
- [Web App Frameworks](webapps.md) for Marimo, Panel, Streamlit, Gradio, Shiny, and JupyterLite
