# Which Backend Should I Choose?

`anymap-ts` ships sixteen distinct mapping backends behind a consistent Python widget API. Use this guide and capability matrix to choose the best engine for your project, or try all sixteen side by side in the [All Backends Showcase](showcase/all_backends.md) notebook.

## Quick Decision Guide

- **General-purpose interactive maps, vector tiles, COG/Zarr/LiDAR/PMTiles, 3D terrain & globe:** Use **`Map` (`MapLibreMap`)**. Open-source, no API token required, and our most feature-rich backend.
- **Commercial Mapbox Styles or Mapbox Studio tokens:** Use **`MapboxMap`**.
- **Millions of GPU-accelerated points, arcs, hex bins, H3/S2/Quadkey, GeoArrow binary buffers, 3D views without MapLibre:** Use **`DeckGLMap`**.
- **True 3D WGS84 globe, Cesium World Terrain, Google Photorealistic 3D Tiles, CZML/KML, glTF 3D models, clipping planes:** Use **`CesiumMap`**.
- **Ultra-lightweight 2D maps, simple markers/shapes, smallest bundle size (~180 KB):** Use **`LeafletMap`**.
- **Enterprise GIS projections, WMS/WMTS, vector tiles, graticules, rotation:** Use **`OpenLayersMap`**.
- **Interactive no-code data exploration UI with built-in filters and time playback:** Use **`KeplerGLMap`**.
- **High-density LiDAR point clouds (Potree 1.x / 2.0, Eye Dome Lighting, 3D clip boxes):** Use **`PotreeViewer`**.
- **Full desktop-style web GIS workbench embedded via iframe (`postMessage` bridge):** Use **`GeoLibreMap`**.
- **Google Maps imagery, live traffic/transit/bicycling overlays, and Street View (with your `GOOGLE_MAPS_API_KEY`):** Use **`GoogleMapsMap`**.
- **Embedded RustGIS WebAssembly GIS workbench (3D globe, custom EPSG/Equal Earth/Robinson projections, COG/PMTiles, `.rgis` projects):** Use **`RustGISMap`**.
- **Esri ArcGIS FeatureServer/MapServer/WebMap, 2D MapView & 3D SceneView:** Use **`ArcGISMap`**.
- **Publication-grade pure-SVG multi-projection thematic maps (Equal Earth, Robinson, Albers USA, Orthographic globe, zero WebGL, 100% offline):** Use **`D3GeoMap`**.
- **Token-free Three.js 3D storytelling globes (animated great-circle arcs, pulsing rings, 3D hex-bins, extruded choropleths):** Use **`GlobeGLMap`**.
- **Microsoft Azure enterprise workflows (Azure Maps road/night/satellite styles, live traffic flow & incidents, weather radar/infrared, requires `AZURE_MAPS_KEY`):** Use **`AzureMapsMap`**.
- **Interactive thematic dashboards with continuous `visualMap` sliders, animated flow trails, pulsing `effectScatter` hubs, and custom SVG floorplans/diagrams:** Use **`EChartsMap`**.

## Programmatic Discovery

```python
from anymap_ts import get_backend_capabilities, recommend_backend

# Find backends supporting both COG rasters and 3D globe views
print(recommend_backend(["cog_raster", "globe_3d"]))
# ['maplibre', 'mapbox', 'geolibre', 'deckgl', 'rustgis']

# Inspect a specific backend
print(get_backend_capabilities("cesium"))
```

## Feature Capability Matrix

| Feature | MapLibre | Mapbox | DeckGL | Cesium | Leaflet | OpenLayers | KeplerGL | Potree | GeoLibre | Google Maps | RustGIS | ArcGIS | D3-Geo | Globe.gl | Azure Maps | ECharts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Fluent `LayerHandle` & Unified `remove_layer` | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes |
| Bound Namespaces | `controls`, `deck`, `draw`, `lidar`, `animation` | `controls`, `deck`, `draw`, `lidar`, `animation` | `controls`, `deck` | `controls` | `controls`, `draw` | `controls`, `draw` | App UI | App UI | App UI | `controls` | App UI | `controls` | `controls` | `controls` | `controls` | `controls` |
| Async GL Feature RPCs (`*_async`) | Yes | Yes | No | No | No | No | No | No | No | No | No | No | No | No | No | No |
| Basemaps (`xyzservices`) | Yes | Yes | Yes | Yes | Yes | Yes | Yes | No | Yes | Yes | Yes | Yes | No (SVG) | Globe Textures | Yes | No (GeoJSON/SVG) |
| GeoJSON / GeoDataFrame | Yes | Yes | Yes | Yes | Yes | Yes | Yes | No | Yes | Yes | Yes | Yes | Yes (+TopoJSON) | Yes (3D Extrude) | Yes | Yes (+Custom SVG) |
| GeoArrow Binary Buffers | Yes | Yes | Yes | No | No | No | No | No | No | No | No | No | No | No | No | No |
| GeoParquet & DuckDB-Wasm SQL | Yes | Yes | Yes | No | No | No | No | No | Yes | No | No | No | No | No | No | No |
| COG / Zarr / Vector Tiles / PMTiles | Yes | Yes | COG/MVT | No | No | MVT | No | No | Yes | No | Yes | VectorTileServer (no PMTiles) | No | No | No | No |
| 3D Terrain / Globe | Yes | Yes | Yes | Yes | No | No | No | Point Cloud | Yes | Tilt/3D Vector | Yes | Yes (SceneView) | Orthographic Globe | Yes (Three.js) | Tilt/Pitch | No |
| 3D Gaussian Splatting | Yes | No | No | No | No | No | No | No | No | No | No | No | No | No | No | No |
| Drawing & Measurement | Yes | Yes | No | No | Yes | Yes | No | No | Yes | No | App UI | No | No | No | No | No |
| OGC API / WFS / ArcGIS | Yes | Yes | Yes | Yes | Yes | Yes | No | No | Yes | No | App UI | Yes (Native) | No | No | Traffic/Weather | No |
| Linked Multi-Map Sync | Yes | Yes | Yes | Yes | Yes | Yes | Yes | No | Yes | Yes | No | Yes | No | No | Yes | No |
| Standalone HTML / PNG / PDF Export | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes (Key Redacted) | HTML Only (iframe) | Yes (Key Redacted) | Yes (+Native SVG) | Yes | Yes (Key Redacted) | Yes (Canvas/SVG) |
| Offline Self-Contained Bundle | Yes | No (CDN) | Yes | No (Ion/CDN) | Yes | Yes | Optional | Yes | No (App URL) | No (Google CDN) | No (App URL) | No (Esri CDN) | Yes (Zero WebGL) | Yes (JS; presets use CDN) | No (Azure CDN) | Yes (Tree-shaken) |
