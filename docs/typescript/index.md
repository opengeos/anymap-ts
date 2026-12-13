# TypeScript Examples

anymap-ts is built with TypeScript, providing type-safe interactive maps through the anywidget framework. This section demonstrates how to use the TypeScript renderers directly.

## Architecture Overview

anymap-ts uses the **anywidget** pattern for Python-JavaScript communication:

```
Python (anymap_ts)  <-->  anywidget model  <-->  TypeScript Renderer
```

Each map type has a corresponding TypeScript renderer that:

1. Receives a `model` object for state synchronization with Python
2. Receives an `el` DOM element for rendering
3. Handles method calls from Python via `_js_calls`
4. Sends events back to Python via `_js_events`

## Available Renderers

| Renderer | Library | Source File |
|----------|---------|-------------|
| `MapLibreRenderer` | MapLibre GL JS | `src/maplibre/MapLibreRenderer.ts` |
| `MapboxRenderer` | Mapbox GL JS | `src/mapbox/MapboxRenderer.ts` |
| `LeafletRenderer` | Leaflet | `src/leaflet/LeafletRenderer.ts` |
| `OpenLayersRenderer` | OpenLayers | `src/openlayers/OpenLayersRenderer.ts` |
| `DeckGLRenderer` | Standalone DeckGL (`@deck.gl/core`) | `src/deckgl/DeckGLRenderer.ts` |
| `CesiumRenderer` | Cesium | `src/cesium/CesiumRenderer.ts` |
| `KeplerGL` widget | Kepler.gl | `src/keplergl/index.ts` |
| `PotreeViewerWidget` | Potree (`potree-core`) | `src/potree/PotreeViewerWidget.ts` |
| `GeoLibreRenderer` | GeoLibre (iframe bridge) | `src/geolibre/GeoLibreRenderer.ts` |
| `GoogleMapsRenderer` | Google Maps JS API | `src/googlemaps/GoogleMapsRenderer.ts` |
| `RustGISRenderer` | RustGIS (iframe bridge) | `src/rustgis/RustGISRenderer.ts` |
| `ArcGISRenderer` | ArcGIS Maps SDK for JavaScript | `src/arcgis/ArcGISRenderer.ts` |
| `D3GeoRenderer` | D3-Geo (`d3-geo`) | `src/d3geo/D3GeoRenderer.ts` |
| `GlobeGLRenderer` | Globe.gl (`globe.gl`) | `src/globegl/GlobeGLRenderer.ts` |
| `AzureMapsRenderer` | Azure Maps Web SDK v3 | `src/azuremaps/AzureMapsRenderer.ts` |
| `EChartsRenderer` | Apache ECharts (`echarts`) | `src/echarts/EChartsRenderer.ts` |

## Examples by Category

### Basic Mapping

- [MapLibre GL JS](examples/maplibre.md) - Vector maps with drawing and layer control
- [Leaflet](examples/leaflet.md) - Lightweight, mobile-friendly maps
- [Mapbox GL JS](examples/mapbox.md) - Commercial vector maps (requires token)
- [OpenLayers](examples/openlayers.md) - Feature-rich with WMS/WMTS support

### 3D Visualization

- [Cesium](examples/cesium.md) - 3D globe with terrain and 3D Tiles

### GPU-Accelerated Layers

- [DeckGL](examples/deckgl.md) - ScatterplotLayer, HexagonLayer, HeatmapLayer, ArcLayer
- [Arc Layer](examples/arc_layer.md) - Origin-destination arcs with DeckGL
- [Point Cloud Layer](examples/pointcloud_layer.md) - 3D point clouds with DeckGL

### Scientific Data

- [COG Layer](examples/cog_layer.md) - Cloud Optimized GeoTIFF visualization
- [COG WASM Layer](examples/cog_wasm_layer.md) - Client-side WASM COG rendering
- [Zarr Layer](examples/zarr_layer.md) - Multi-dimensional dataset visualization

### Specialized Viewers

- [Potree](examples/potree.md) - Point cloud visualization for LiDAR
- [KeplerGL](examples/keplergl.md) - Interactive data exploration

## Core Types

The anywidget communication types are defined in `src/types/anywidget.ts`:

```typescript
// Method call from Python to JavaScript
interface JsCall {
  id: number;
  method: string;
  args: unknown[];
  kwargs: Record<string, unknown>;
}

// Event from JavaScript to Python
interface JsEvent {
  type: string;
  data: unknown;
  timestamp: number;
}

// Render context provided by anywidget
interface RenderContext {
  model: MapWidgetModel;
  el: HTMLElement;
}
```

## TypeScript Source Files

Standalone Vite example files are available in `examples/`:

| Path | Description |
|------|-------------|
| `examples/maplibre/` | MapLibre with draw and layer control |
| `examples/leaflet/` | Leaflet with markers and GeoJSON |
| `examples/mapbox/` | Mapbox GL JS example |
| `examples/cesium/` | Cesium 3D globe |
| `examples/deckgl/` | Standalone DeckGL visualization layers |
| `examples/openlayers/` | OpenLayers mapping |
| `examples/potree/` | Potree point cloud viewer |
| `examples/keplergl/` | KeplerGL data exploration |
| `examples/cog/` | COG layer visualization |
| `examples/zarr/` | Zarr layer visualization |
