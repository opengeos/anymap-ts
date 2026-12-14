# Usage

## Map Classes

| Class | Base Library | Key Features |
|-------|--------------|--------------|
| `Map` / `MapLibreMap` | MapLibre GL JS | Vector tiles, COG/Zarr/LiDAR/PMTiles, GeoArrow, GeoParquet, 3D terrain, Gaussian splatting |
| `MapboxMap` | Mapbox GL JS | Mapbox styles, 3D terrain, DeckGL overlays, GeoArrow, GeoParquet |
| `LeafletMap` | Leaflet | Lightweight 2D maps, clustering, draw/measure/fullscreen/locate/minimap controls |
| `OpenLayersMap` | OpenLayers | WMS/WMTS, projections, vector tiles, graticules |
| `DeckGLMap` | DeckGL (`@deck.gl/core`) | Standalone GPU layers, aggregations, full-geometry binary GeoArrow (no MapLibre dependency) |
| `CesiumMap` | Cesium | 3D globe, terrain, 3D Tiles, Google Photorealistic 3D Tiles, CZML/KML, glTF, clipping planes |
| `KeplerGLMap` | KeplerGL | Interactive data exploration UI with bidirectional camera/filter/selection sync |
| `PotreeViewer` | Potree | High-density LiDAR point cloud visualization |
| `GeoLibreMap` | GeoLibre | Full web GIS workbench embedded via `postMessage` bridge |
| `GoogleMapsMap` | Google Maps JS API | Roadmap/satellite/hybrid/terrain, live traffic/transit/bicycling, Street View, GeoJSON, heatmaps |
| `RustGISMap` | RustGIS WebAssembly | 3D globe, Equal Earth/Robinson/EPSG projections, COG/PMTiles, `.rgis` project sync |
| `ArcGISMap` | ArcGIS Maps SDK 4.x | 2D MapView & 3D SceneView, FeatureLayer, MapImageLayer, WebMap/WebScene, Legend, LayerList |
| `D3GeoMap` | D3-Geo (`d3-geo`) | Offline pure-SVG cartography, 20+ projections, TopoJSON, choropleths, bubbles, native SVG export |
| `GlobeGLMap` | Globe.gl (Three.js) | Token-free 3D storytelling globe, animated arcs, pulsing rings, hex-bins, extruded polygons |
| `AzureMapsMap` | Azure Maps Web SDK v3 | Road/night/satellite styles, live traffic, weather radar, heatmaps, custom XYZ tiles |
| `EChartsMap` | Apache ECharts | Offline thematic choropleths with `visualMap`, animated flow lines, `effectScatter` hubs, custom SVG floorplans |

## MapLibre GL JS (Default)

```python
from anymap_ts import Map

m = Map(center=[-122.4, 37.8], zoom=10)
m.add_basemap("OpenStreetMap")
m.add_draw_control()
m
```

## Mapbox GL JS

```python
from anymap_ts import MapboxMap

# Uses MAPBOX_TOKEN environment variable when access_token is omitted
m = MapboxMap(center=[-122.4, 37.8], zoom=10)
m.add_basemap("OpenStreetMap")
m
```

## Leaflet

```python
from anymap_ts import LeafletMap

m = LeafletMap(center=[-122.4, 37.8], zoom=10)
m.add_basemap("OpenStreetMap")
m.add_marker(-122.4194, 37.7749, popup="San Francisco")
m.add_draw_control()
m.add_measure_control()
m.add_fullscreen_control()
m.add_minimap()
m
```

## OpenLayers

```python
from anymap_ts import OpenLayersMap

m = OpenLayersMap(center=[-122.4, 37.8], zoom=10)
m.add_basemap("OpenStreetMap")

m.add_wms_layer(
    url="https://example.com/wms",
    layers="layer_name",
    name="WMS Layer",
)
m
```

## DeckGL

```python
from anymap_ts import DeckGLMap

m = DeckGLMap(center=[-122.4, 37.8], zoom=10)
m.add_basemap("CartoDB.DarkMatter")

points = [{"coordinates": [-122.4, 37.8], "value": 100}]
m.add_scatterplot_layer(data=points, get_radius=100)
m.add_hexagon_layer(data=points, radius=500, extruded=True)
m
```

## Cesium (3D Globe)

```python
from anymap_ts import CesiumMap

# Set CESIUM_TOKEN (or GOOGLE_MAPS_API_KEY for Google 3D Tiles)
m = CesiumMap(center=[-122.4, 37.8], zoom=10)
m.add_basemap("OpenStreetMap")
m.set_terrain()
m.set_terrain_exaggeration(1.5)
m.add_layer_control()
m.fly_to(-122.4194, 37.7749, height=50000, heading=45, pitch=-45)
m
```

## KeplerGL

```python
import pandas as pd
from anymap_ts import KeplerGLMap

m = KeplerGLMap(center=[-122.4, 37.8], zoom=10)
df = pd.DataFrame({
    "latitude": [37.7749, 37.8044],
    "longitude": [-122.4194, -122.2712],
    "value": [100, 200],
})
m.add_data(df, name="points")
m
```

## Potree (Point Clouds)

```python
from anymap_ts import PotreeViewer

viewer = PotreeViewer(point_budget=1_000_000, edl_enabled=True)
viewer.load_point_cloud("path/to/pointcloud/cloud.js", name="lidar")
viewer
```

## GeoLibre (Embedded Web GIS)

```python
from anymap_ts import GeoLibreMap

m = GeoLibreMap(center=[-122.4, 37.8], zoom=10)
m.add_basemap("OpenStreetMap")
m
```

## Google Maps

```python
from anymap_ts import GoogleMapsMap

# Reads GOOGLE_MAPS_API_KEY from the environment when api_key is omitted
m = GoogleMapsMap(center=[-122.4194, 37.7749], zoom=12, map_type="hybrid", traffic=True)
m.add_marker(-122.4194, 37.7749, popup="San Francisco")
m.add_layer_control()
m
```

## RustGIS (Embedded WebAssembly GIS)

```python
from anymap_ts import RustGISMap

m = RustGISMap(center=[-122.4194, 37.7749], zoom=10, projection="globe", basemap="Atlas")
m.add_basemap("OpenStreetMap")
m
```

## ArcGIS Maps SDK

```python
from anymap_ts import ArcGISMap

# Public basemaps work without a key; set ARCGIS_API_KEY for arcgis/* basemaps
m = ArcGISMap(center=[-122.4194, 37.7749], zoom=11, basemap="topo-vector")
m.add_layer_control()
m.add_legend()
m
```

## D3-Geo (Pure-SVG Cartography)

```python
from anymap_ts import D3GeoMap

m = D3GeoMap(projection="equalEarth", graticule=True)
m.add_choropleth(regions_geojson, column="value", cmap="viridis")
m.add_layer_control()
m
```

## Globe.gl (Three.js 3D Storytelling Globe)

```python
from anymap_ts import GlobeGLMap

m = GlobeGLMap(center=[-40, 28], globe_texture="night", auto_rotate=True)
m.add_arcs([{"startLat": 40.71, "startLng": -74.01, "endLat": 51.51, "endLng": -0.13}])
m.add_layer_control()
m
```

## Azure Maps

```python
from anymap_ts import AzureMapsMap

# Requires AZURE_MAPS_KEY environment variable (or pass subscription_key="...")
m = AzureMapsMap(center=[-122.33, 47.61], zoom=11, style="road")
m.set_traffic(incidents=True, flow="relative")
m.add_marker(-122.33, 47.61, title="Seattle", popup="Azure Maps Web SDK v3")
m.add_control("zoom", position="top-left")
m
```

## Apache ECharts

```python
from anymap_ts import EChartsMap

m = EChartsMap(theme="dark", title="Global Network Flows")
m.add_choropleth(world_geojson, value_column="gdp", cmap="teal")
m.add_flow_lines(routes, color="#38bdf8", effect=True)
m.add_effect_scatter(hubs, color="#f472b6")
m
```

## Common Methods

| Method | Description |
|--------|-------------|
| `add_basemap(name)` | Add a basemap layer via `xyzservices` |
| `add_vector(data, name)` | Add vector data (GeoJSON, GeoDataFrame, pandas, Polars, PyArrow, DuckDB, PySTAC, Parquet) |
| `add_geojson(data, name)` | Add GeoJSON data |
| `add_geoarrow(data, name)` | Add Point, LineString, and Polygon data over zero-copy binary comm buffers |
| `add_local_vector_tiles(data)` | Index oversized local vector datasets (or opt in via `add_vector(..., auto_vector_tile=True)`) |
| `add_geoparquet(source, ...)` | Query local or remote GeoParquet with SQL/WHERE/limit |
| `add_stream_layer(...)` | Stream live WebSocket, SSE, `AsyncIterator`, or Python updates with trails |
| `add_gpu_band_math(...)` | Evaluate WebGL GPU raster band math (NDVI, NDWI, EVI, hillshade, slope) |
| `add_viewshed(...)` | Compute and render 3D line-of-sight viewsheds over DEM grids |
| `add_selection_control()` | Enable interactive Box/Lasso spatial selection syncing `selected_features` |
| `add_tile_layer(url, name)` | Add an XYZ tile layer |
| `layer(layer_id)` / `layers` | Access fluent `LayerHandle` objects for chaining visibility, opacity, filter, zoom, and removal |
| `remove_layer(layer_id)` | Unified removal dispatching across vectors, rasters, markers, DeckGL layers, entities, and point clouds |
| `controls` / `deck` / `draw` / `lidar` / `animation` | Bound accessor namespaces grouping backend controls and layer operations |
| `fly_to(lng, lat, zoom)` | Smoothly fly camera to a location |
| `fit_bounds(bounds)` | Fit map viewport to `[west, south, east, north]` |
| `set_visibility(layer, visible)` | Toggle layer visibility |
| `set_opacity(layer, opacity)` | Adjust layer opacity |
| `save(path)` / `MapWidget.load(path)` | Save and reload declarative JSON/YAML map projects |
| `to_html(filepath)` | Export to standalone HTML |
| `to_image(filepath)` / `to_pdf(filepath)` | Render static PNG/JPEG/WEBP or PDF with cartographic overlays |

## Fluent LayerHandle API & Bound Namespaces

Most layer-creating `add_*` methods across all sixteen backends return a `LayerHandle` (or `VideoLayerHandle` / `AnimationHandle`, all `str` subclasses) or `StreamLayerHandle` (returned by `add_stream_layer()`, a plain class rather than a `str`); exceptions include analytical helpers like `add_viewshed()` (returning a result dict) and style-switching basemaps (such as `GoogleMapsMap.add_basemap("satellite")`, which return `None`, or built-in style switches returning a plain `str`). `LayerHandle` supports fluent chaining, metadata inspection, lazy `zoom_to()`, and unified removal:

```python
from anymap_ts import ControlGridOptions, Map, RasterRenderOptions

m = Map(center=[-122.4, 37.8], zoom=10)
m.add_basemap("CartoDB.Positron")

handle = (
    m.add_vector(
        gdf,
        name="parcels",
        color="value",
        colormap="viridis",
        tooltip=["name", "value"],
        hover=True,
    )
    .set_opacity(0.7)
    .show()
)
print(handle.exists, handle.config)
handle.zoom_to()

# Bound namespaces organize controls, overlays, drawing, LiDAR, and animation
m.controls.add_layer_control(collapsed=False)
m.controls.add_grid(
    options=ControlGridOptions(default_controls=["north", "fullscreen"], rows=1)
)
m.draw.enable()
m.add_cog_layer(
    "https://example.com/dem.tif",
    name="dem",
    options=RasterRenderOptions(colormap="terrain", opacity=0.8),
)

# Inspect or remove via m.layers or the handle directly
print(list(m.layers))
handle.remove()
```

See [Unified API & Namespaces](api_ergonomics.md) for the full namespace availability matrix, declarative `Layer`/`Encoding` support, and standardized parameter conventions across all sixteen backends.

!!! note "Popup and tooltip HTML escaping"
    Marker popups and tooltips on MapLibre, Leaflet, and OpenLayers escape HTML by default so untrusted text cannot execute script. If you intentionally pass rich HTML markup (such as `<b>San Francisco</b>`), pass `allow_html=True` to `add_marker(...)` to render sanitized HTML.

## Reactive Brushing & Async RPC Queries

Subscribe to hover and selection traits or query rendered/source features asynchronously from Python (supported on both `MapLibreMap` and `MapboxMap`):

```python
m.on_hover(lambda feat: print("Hovered:", feat.get("properties")))
m.on_select(lambda feats: print("Selected count:", len(feats)))

# Inside an async notebook cell (Jupyter supports top-level await):
rendered = await m.query_rendered_features_async(layers=["parcels"])
layer_fc = await m.to_geojson_async("parcels")
drawn_fc = await m.get_draw_data_async()
snapshot_data_url = await m.get_canvas_data_url_async()
```

## Saving, Loading & Exporting

```python
# Standalone HTML
m.to_html("map.html", title="My Interactive Map")

# Static PNG and PDF with print cartography
m.to_image("map.png", title="San Francisco", north_arrow=True, scale_bar=True)
m.to_pdf("map.pdf", title="San Francisco", attribution="OpenStreetMap contributors")

# Declarative JSON/YAML project serialization
m.save("project.json")
restored = Map.load("project.json")
```

For deeper guides, see [Unified API & Namespaces](api_ergonomics.md), [Data Pipelines](data_pipelines.md), [Geospatial Analytics & OGC](geospatial_analytics.md), [Export, Projects & Linked Maps](export_and_projects.md), and [Web App Frameworks](webapps.md).
