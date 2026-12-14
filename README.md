# anymap-ts

A comprehensive Python and TypeScript interactive mapping library built on [anywidget](https://anywidget.dev/). Create GPU-accelerated 2D/3D maps, live analytical workbenches, scrollytelling stories, and publication-ready print layouts across **sixteen mapping engines** (MapLibre GL JS, Mapbox GL JS, Leaflet, OpenLayers, DeckGL, Cesium, KeplerGL, Potree, GeoLibre, Google Maps, RustGIS, ArcGIS Maps SDK, D3-Geo, Globe.gl, Azure Maps, and Apache ECharts) with one unified API.

[![image](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/opengeos/anymap-ts/blob/main)
[![notebook-link](https://img.shields.io/badge/notebook-link-e2d610?logo=jupyter&logoColor=white)](https://notebook.link/github/opengeos/anymap-ts/)
[![image](https://img.shields.io/pypi/v/anymap-ts.svg)](https://pypi.python.org/pypi/anymap-ts)
[![image](https://static.pepy.tech/badge/anymap-ts)](https://pepy.tech/project/anymap-ts)
[![image](https://img.shields.io/conda/vn/conda-forge/anymap-ts.svg)](https://anaconda.org/conda-forge/anymap-ts)
[![Conda Downloads](https://img.shields.io/conda/dn/conda-forge/anymap-ts.svg)](https://anaconda.org/conda-forge/anymap-ts)
[![Conda Recipe](https://img.shields.io/badge/recipe-anymap--ts-green.svg)](https://github.com/conda-forge/anymap-ts-feedstock)
[![npm version](https://img.shields.io/npm/v/anymap-ts.svg)](https://www.npmjs.com/package/anymap-ts)
[![image](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

- **Documentation:** <https://ts.anymap.dev>
- **Source Code:** <https://github.com/opengeos/anymap-ts>
- **PyPI:** <https://pypi.org/project/anymap-ts>

## Key Capabilities

- **Fluent `LayerHandle` API & bound namespaces**: Most layer-creating `add_*` methods return a chainable `LayerHandle` (`str` subclass with `.set_opacity()`, `.hide()`, `.show()`, `.zoom_to()`, `.remove()`, `.exists`, and `.config`; exceptions include `add_stream_layer()` returning `StreamLayerHandle`, analytical helpers like `add_viewshed()` returning a result dict, and style-switching basemaps), paired with `m.layers`, unified `remove_layer()`, and organized namespaces (`m.controls`, `m.deck`, `m.draw`, `m.lidar`, `m.animation`) on backends that expose them.
- **One-line `explore()` and declarative styling**: Explore any GeoDataFrame, pandas/Polars DataFrame, PyArrow Table, DuckDB relation, xarray DataArray, GeoJSON dict, or list of coordinate dicts in one call, or style layers declaratively with `MapSpec` / `Layer` / `Encoding`, `color=` / `colormap=` / `tooltip=` / `popup=` / `hover=True`, and typed `RasterRenderOptions` / `ControlGridOptions`.
- **Sixteen unified mapping engines**: Switch seamlessly between MapLibre, Mapbox, Leaflet, OpenLayers, standalone DeckGL, Cesium, KeplerGL, Potree, GeoLibre, Google Maps, RustGIS, ArcGIS, D3-Geo, Globe.gl, Azure Maps, and Apache ECharts behind a shared `MapWidget` protocol (`recommend_backend()`).
- **Zero-copy GeoArrow binary transport & local vector tiling**: Stream Points, LineStrings, and extruded Polygons/MultiPolygons directly over binary anywidget comm buffers (`add_geoarrow()`) with zero JSON round-tripping, and tile oversized local datasets (> 50 MB) via `add_local_vector_tiles()` or opt-in `add_vector(..., auto_vector_tile=True)`.
- **Real-time streaming & interactive data workbench**: Render WebSocket, SSE, `AsyncIterator`, and Python-pushed feeds with bounded GPU ring buffers and trails (`add_stream_layer()`), inspect data with dockable Attribute Tables (`add_attribute_table()`), run DuckDB-Wasm spatial SQL (`add_sql_console()`, `add_geoparquet()`), search STAC catalogs (`add_stac_search()`), scrub 4D Zarr dimensions (`add_zarr_scrubber()`), and compute safe Python or WebGL GPU raster band math (`add_band_math_layer()`, `add_gpu_band_math()`).
- **Next-gen 3D GIS & universal reactive brushing**: Render anisotropic 3D Gaussian Splats (`.splat`, `.ply`, `.spz`), run solar shadow lighting (`solar_position()`, `add_sun_control()`), 3D viewsheds (`compute_viewshed()`, `add_viewshed()`), 3D distance/slope/cut-fill volume measurements, indoor floor switching (`add_indoor_control()`), and cross-backend Box/Lasso selection + brushing (`add_selection_control()`, `link_brushing()`).
- **Storytelling, print composer & AI/MCP control**: Build scrollytelling web maps (`StoryMap`), export multi-map figures with vector GeoJSON SVG, graticules, inset locators, scale bars, and PDF (`PrintLayout`), and connect LLM agents safely via typed `describe_state()` / `apply_action()` and `MapMcpServer`.
- **Modular CDN bundles & air-gapped offline CLI**: Use code-split CDN bundles (`ANYMAP_USE_CDN=1`, 260 KB MapLibre entry chunk) or prepare, SHA-256/SRI verify, and serve 100% air-gapped offline runtime packs (`static`, `duckdb`, `cesium`, `keplergl`, and Protomaps `.pmtiles`) with the `anymap-ts` CLI.

## Supported Libraries

| Library | Class | Description | Best Use Case |
|---------|-------|-------------|---------------|
| **MapLibre GL JS** | `Map` / `MapLibreMap` | Open-source WebGL vector maps | Default general-purpose mapping, COG/Zarr/PMTiles/LiDAR, GeoArrow, 3D terrain & Gaussian splatting |
| **Mapbox GL JS** | `MapboxMap` | Commercial WebGL vector maps | Mapbox Studio styles, 3D terrain, DeckGL overlays |
| **Leaflet** | `LeafletMap` | Lightweight 2D DOM/Canvas maps | Smallest bundle, clustering, draw/measure/fullscreen/locate/minimap controls |
| **OpenLayers** | `OpenLayersMap` | Enterprise GIS mapping | WMS/WMTS, custom projections, vector tiles, graticules |
| **DeckGL** | `DeckGLMap` | Standalone GPU layers (`@deck.gl/core`) | High-volume point/line/polygon GeoArrow, H3/hexagons, 3D views (no MapLibre dependency) |
| **Cesium** | `CesiumMap` | 3D geospatial globe | 3D Tiles, Google Photorealistic 3D Tiles, terrain, viewsheds, CZML/KML, glTF |
| **KeplerGL** | `KeplerGLMap` | Visual data exploration UI | Interactive filtering, visual analytics, bidirectional state sync |
| **Potree** | `PotreeViewer` | Point cloud renderer | High-density LiDAR visualization (Potree 1.x / 2.0) |
| **GeoLibre** | `GeoLibreMap` | Embedded web GIS workbench | Full desktop-style web GIS via `postMessage` bridge & `.geolibre.json` export |
| **Google Maps** | `GoogleMapsMap` | Google Maps JS API (CDN) | Roadmap/Satellite/Hybrid/Terrain, live traffic/transit/bicycling, Street View, heatmaps |
| **RustGIS** | `RustGISMap` | Embedded RustGIS WebAssembly GIS | 3D globe, Equal Earth/Robinson/EPSG projections, COG/PMTiles/Zarr, `.rgis` project sync |
| **ArcGIS Maps SDK** | `ArcGISMap` | Esri ArcGIS Maps SDK (CDN) | 2D MapView & 3D SceneView, FeatureServer/MapServer/WebMap, Living Atlas, native Legend/LayerList |
| **D3-Geo** | `D3GeoMap` | Offline pure-SVG cartography (`d3-geo`) | 20+ projections (Equal Earth, Robinson, Albers USA, Orthographic), choropleths, bubbles, native SVG export |
| **Globe.gl** | `GlobeGLMap` | Three.js 3D storytelling globe (`globe.gl`) | Token-free 3D animated arcs, pulsing rings, hex-bins, extruded choropleths, paths, labels, atmosphere |
| **Azure Maps** | `AzureMapsMap` | Microsoft Azure Maps Web SDK v3 (CDN) | Road/night/satellite styles, live traffic, weather radar/infrared, heatmaps, 3D camera pitch, custom XYZ tiles |
| **Apache ECharts** | `EChartsMap` | Offline thematic & SVG cartography (`echarts`) | Interactive `visualMap` choropleths, animated flow lines, pulsing `effectScatter` hubs, heatmaps, custom SVG floorplans |

## Installation

```bash
# PyPI
pip install anymap-ts

# conda-forge
conda install -c conda-forge anymap-ts

# Optional extras
pip install "anymap-ts[vector]"    # GeoPandas / Shapely
pip install "anymap-ts[raster]"    # localtileserver / matplotlib / rasterio
pip install "anymap-ts[analytics]" # PyArrow / DuckDB / xarray / mapclassify
pip install "anymap-ts[export]"    # Playwright / Pillow
pip install "anymap-ts[webapps]"   # Solara
pip install "anymap-ts[all]"       # All optional dependencies (vector, raster, webapps, analytics, export)
```

## Quick Start

### One-Line `explore()` & Declarative `MapSpec`

```python
import anymap_ts

cities = [
    {"name": "San Francisco", "lng": -122.4194, "lat": 37.7749, "pop": 870_000},
    {"name": "Austin", "lng": -97.7431, "lat": 30.2672, "pop": 960_000},
    {"name": "New York", "lng": -74.0060, "lat": 40.7128, "pop": 8_300_000},
]

# Auto-selects backend, basemap, tooltips, popups, and viewport bounds
m = anymap_ts.explore(cities, column="pop", cmap="viridis", tooltip=["name", "pop"])
m
```

### Fluent Handles, Namespaces & Declarative Styling

```python
from anymap_ts import ControlGridOptions, Map, RasterRenderOptions

cities_geojson = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [c["lng"], c["lat"]]},
            "properties": {"name": c["name"], "pop": c["pop"]},
        }
        for c in cities
    ],
}

m = Map(center=[-122.4, 37.8], zoom=10)
m.add_basemap("CartoDB.Positron")

# Declarative styling + interactivity returns a chainable LayerHandle
cities_layer = (
    m.add_vector(
        cities_geojson,
        name="cities",
        color="pop",
        colormap="viridis",
        tooltip=["name", "pop"],
        hover=True,
        legend=True,
    )
    .set_opacity(0.85)
)

# Organized namespaces for controls, deck.gl overlays, drawing, LiDAR, and animation
m.controls.add_layer_control(collapsed=False)
m.controls.add_grid(options=ControlGridOptions(default_controls=["north", "fullscreen"], rows=1))
m.draw.enable()
m.add_cog_layer("https://example.com/dem.tif", name="dem", options=RasterRenderOptions(colormap="terrain", opacity=0.7))

# Inspect live state, zoom lazily, or remove directly from the handle
print(cities_layer.exists, cities_layer.config)
cities_layer.zoom_to()
m
```

### Zero-Copy GeoArrow Binary Layers & DeckGL Namespace

```python
from anymap_ts import DeckGLMap

m = DeckGLMap(center=[-98.5, 39.8], zoom=4)
m.add_basemap("CartoDB.DarkMatter")
h = m.add_geoarrow(
    cities,
    name="us-cities",
    color_column="pop",
    colormap="plasma",
    radius=8.0,
    tooltip_properties=["name", "pop"],
)
heatmap_points = [
    {"coordinates": [c["lng"], c["lat"]], "weight": c["pop"]} for c in cities
]
hm = m.deck.add_heatmap(heatmap_points, name="density", get_weight="weight", colormap="viridis")
m.deck.update(hm, opacity=0.6)
m.controls.add_layer_control()
m
```

### Streaming, Attribute Table, SQL Console & GPU Band Math

```python
import numpy as np
from anymap_ts import MapLibreMap

m = MapLibreMap(center=[-122.41, 37.785], zoom=12)

# Real-time streaming layer with animated trails
stream = m.add_stream_layer(name="fleet", id_field="vid", trail_length=25)
stream.push({"vid": "V1", "lng": -122.42, "lat": 37.78, "speed": 34})

# Dockable workbench drawers
m.add_attribute_table(cities, title="Cities")
m.add_sql_console(collapsed=False)

# GPU WebGL band-math overlay (NDVI)
nir = np.full((64, 64), 0.75, dtype=np.float32)
red = np.full((64, 64), 0.20, dtype=np.float32)
m.add_gpu_band_math({"nir": nir, "red": red}, bounds=[-122.5, 37.7, -122.3, 37.9], preset="ndvi")
m
```

### 3D Viewshed, Solar Lighting & Reactive Brushing

```python
from anymap_ts import MapLibreMap, link_brushing

m1 = MapLibreMap(center=[-122.45, 37.75], zoom=12, pitch=50)
m2 = MapLibreMap(center=[-122.45, 37.75], zoom=12)

m1.add_sun_control(initial_hour=15.0)
m1.add_indoor_control(floors=[3, 2, 1], target_layers=["rooms"], active_floor=1)
m1.add_selection_control()

# Sync hover, box/lasso selection, and viewport across maps and charts
brush = link_brushing([m1, m2], sync_viewport=True)
```

### StoryMap, Publication PrintLayout & AI / MCP Control

```python
from anymap_ts import MapMcpServer, PrintLayout, StoryMap, apply_action, describe_state

story = (
    StoryMap(m1, title="San Francisco Tour", theme="dark")
    .add_chapter(id="ggb", title="Golden Gate", center=[-122.4783, 37.8199], zoom=13.5, pitch=55)
    .add_chapter(id="dt", title="Downtown", center=[-122.399, 37.792], zoom=14.0, alignment="right")
)
story.to_html("storymap.html")

layout = PrintLayout(
    m1,
    title="Figure 1: Bay Area Analysis",
    graticule=True,
    inset_map=True,
    legend_items=[{"label": "Visible Viewshed", "color": "#22c55e"}],
)
layout.to_svg("figure1.svg")   # Clipped native vector SVG
layout.to_html("figure1.html") # Print-ready live HTML
# layout.to_pdf("figure1.pdf") # PDF via Playwright or WeasyPrint

# Typed AI agent control & MCP server
state = describe_state(m1)
apply_action(m1, {"type": "fly_to", "lng": -122.4, "lat": 37.8, "zoom": 13})
server = MapMcpServer({"primary": m1})
```

### MCP Server for AI Assistants (`anymap-ts-mcp`)

Run the built-in zero-dependency Model Context Protocol server over `stdio` (default) or loopback HTTP to let Claude Desktop, Claude Code, Cursor, Antigravity, or VS Code build, preview, and export maps across all 16 backends:

```bash
# Default stdio transport
anymap-ts-mcp --workspace /path/to/your/project

# Or via the main CLI / loopback Streamable HTTP transport
anymap-ts mcp --transport http --host 127.0.0.1 --port 8765
```

Add to Claude Desktop, Cursor, or Antigravity (`mcpServers`):

```json
{
  "mcpServers": {
    "anymap-ts": {
      "command": "anymap-ts-mcp",
      "args": ["--workspace", "/path/to/your/project"]
    }
  }
}
```

### Air-Gapped Offline Asset CLI (`anymap-ts`)

```bash
# List available offline runtime packs (static, duckdb, cesium, keplergl)
anymap-ts list-assets

# Mirror local bundles + DuckDB-Wasm / Cesium / KeplerGL runtimes + optional Protomaps PMTiles
anymap-ts download-assets ./offline-assets --packs static duckdb cesium keplergl

# Verify SHA-256 integrity (detects missing, corrupted, unexpected, or traversal entries)
anymap-ts verify-assets ./offline-assets

# Serve over loopback HTTP for ANYMAP_USE_CDN=1 and ANYMAP_CDN_URL
anymap-ts serve ./offline-assets --port 8765
```

## Environment Variables

| Variable | Used By | Description |
|----------|---------|-------------|
| `MAPBOX_TOKEN` | `MapboxMap`, `KeplerGLMap` | Mapbox access token |
| `CESIUM_TOKEN` | `CesiumMap` | Cesium Ion access token |
| `GOOGLE_MAPS_API_KEY` | `GoogleMapsMap`, `CesiumMap` | Google Maps JS API key (restrict by HTTP referrer in Google Cloud Console; also used optionally for Cesium Google 3D Tiles) |
| `RUSTGIS_WEB_URL` | `RustGISMap` | Optional self-hosted or local RustGIS web app URL (defaults to `https://web.rustgis.app/`) |
| `ARCGIS_API_KEY` | `ArcGISMap` | Optional ArcGIS Platform API key for `arcgis/*` basemaps and private Portal items |
| `AZURE_MAPS_KEY` | `AzureMapsMap` | Azure Maps subscription key for Azure Maps Web SDK v3 basemaps, traffic, and weather overlays |
| `ANYMAP_MCP_WORKSPACE` | `anymap-ts-mcp` | Workspace directory confining MCP file reads/writes (defaults to current working directory) |
| `ANYMAP_USE_CDN` | All `MapWidget` subclasses | Load code-split ESM bundles (`1`/`true`/`yes`/`on`) |
| `ANYMAP_CDN_URL` | All `MapWidget` subclasses | Custom base URL for bundles (defaults to jsDelivr; point to `anymap-ts serve` for offline use) |

## Documentation

Browse full guides, notebooks, and API docs at <https://ts.anymap.dev>:

- [Unified API & Namespaces](https://ts.anymap.dev/api_ergonomics/): fluent `LayerHandle`, bound namespaces (`controls`, `deck`, `draw`, `lidar`, `animation`), declarative styling, typed options, and async GL RPCs
- [Choosing a Backend](https://ts.anymap.dev/backend_comparison/): capability matrix across all 16 engines and `recommend_backend()`
- [Quick Explore & Offline CLI](https://ts.anymap.dev/explore_and_offline/): `explore()`, `MapSpec`, and air-gapped `anymap-ts` asset packs
- [Data Pipelines](https://ts.anymap.dev/data_pipelines/) & [Streaming & Workbench](https://ts.anymap.dev/streaming_and_workbench/): GeoArrow, local vector tiles, DuckDB-Wasm SQL, live streams, and GPU band math
- [MCP Server](https://ts.anymap.dev/mcp/): connecting Claude Desktop, Claude Code, Cursor, Antigravity, and VS Code via `anymap-ts-mcp`

## Development

```bash
git clone https://github.com/opengeos/anymap-ts.git
cd anymap-ts
pip install -e ".[dev]"
npm install --legacy-peer-deps

# Build all JS/CSS bundles + code-split CDN chunks
npm run build:lib

# Verify TypeScript, lint, bundle budgets, zero-copy benchmark, and tests
npm run typecheck
npx eslint src/ --quiet
npm run test
node scripts/check_bundle_size.mjs
node scripts/benchmark_perf.mjs --points 100000 --assert-budget
pytest

# Build Zensical documentation
pip install -e ".[docs]"
python scripts/convert_notebooks.py
zensical build
```

## License

MIT License. See [LICENSE](LICENSE) for details.

## Credits

- [MapLibre GL JS](https://maplibre.org/)
- [Mapbox GL JS](https://www.mapbox.com/mapbox-gljs)
- [Leaflet](https://leafletjs.com/)
- [OpenLayers](https://openlayers.org/)
- [DeckGL](https://deck.gl/)
- [Cesium](https://cesium.com/)
- [KeplerGL](https://kepler.gl/)
- [Potree](https://potree.github.io/)
- [GeoLibre](https://geolibre.app/)
- [Google Maps Platform](https://developers.google.com/maps)
- [RustGIS](https://rustgis.app/)
- [ArcGIS Maps SDK for JavaScript](https://developers.arcgis.com/javascript/latest/)
- [D3-Geo](https://d3js.org/d3-geo)
- [Globe.gl](https://globe.gl/)
- [Azure Maps](https://azure.microsoft.com/products/azure-maps)
- [Apache ECharts](https://echarts.apache.org/)
- [anywidget](https://anywidget.dev/)
