# Architecture

This document describes the architecture of anymap-ts, a TypeScript/Python hybrid package that provides interactive maps in Jupyter notebooks via [anywidget](https://anywidget.dev/).

## Overview

anymap-ts consists of two halves:

1. **TypeScript frontend** (`src/`): renders interactive maps in the browser across 16 mapping libraries (MapLibre, Mapbox, Leaflet, OpenLayers, Deck.gl, Cesium, Kepler.gl, Potree, GeoLibre, Google Maps, RustGIS, ArcGIS, D3-Geo, Globe.gl, Azure Maps, and Apache ECharts).
2. **Python backend** (`anymap_ts/`): provides the Jupyter widget API and communicates with the frontend via traitlets.

The two halves communicate through anywidget's bidirectional model synchronization.

## Directory Structure

```
src/
  core/             # Abstract base classes and state management
  types/            # TypeScript type definitions for each library
  utils/            # Shared utility functions (color conversion, geo helpers)
  styles/           # CSS stylesheets
  maplibre/         # MapLibre GL JS renderer (primary implementation)
    adapters/       # Layer control adapters (COG, Deck, Zarr, Marker, LiDAR)
    plugins/        # Optional plugins (GeoEditor, LayerControl)
    layers/         # Custom layer implementations
  mapbox/           # Mapbox GL JS renderer
  leaflet/          # Leaflet renderer
  openlayers/       # OpenLayers renderer
  deckgl/           # Standalone Deck.gl renderer (@deck.gl/core)
  cesium/           # Cesium 3D globe renderer
  keplergl/         # Kepler.gl renderer
  potree/           # Potree point cloud viewer
  geolibre/         # GeoLibre iframe bridge renderer
  googlemaps/       # Google Maps JS API renderer
  rustgis/          # RustGIS WebAssembly iframe bridge renderer
  arcgis/           # ArcGIS Maps SDK for JavaScript renderer
  d3geo/            # Offline pure-SVG D3-Geo renderer
  globegl/          # Three.js Globe.gl 3D storytelling globe renderer
  azuremaps/        # Microsoft Azure Maps Web SDK v3 renderer
  echarts/          # Offline Apache ECharts thematic/SVG map renderer
```

## Python-JS Communication

Communication between Python and JavaScript uses anywidget's traitlet system:

### Python to JS (Method Calls)

Python calls JS methods by appending to the `_js_calls` traitlet:

```
Python                          JavaScript
------                          ----------
m.add_layer(...)  -->  _js_calls: [{id, method, args, kwargs}]
                                    |
                       BaseMapRenderer.processJsCalls()
                                    |
                       methodHandlers.get(method)(args, kwargs)
```

Each call has a unique `id` for deduplication. Calls made before the map is ready are queued in `pendingCalls` and processed once the map fires its `load` event.

### JS to Python (Events)

JS sends events to Python via the `_js_events` traitlet:

```
JavaScript                      Python
----------                      ------
sendEvent('click', data)  -->  _js_events: [{type, data, timestamp}]
                                    |
                               model.observe(callback)
```

### State Persistence

The `_layers`, `_sources`, and `_controls` traitlets persist widget state. When a map widget is displayed in a subsequent Jupyter cell, `restoreState()` replays sources and layers from these traitlets to recreate the map. The `StateManager` class manages updates to these traitlets.

## BaseMapRenderer

`BaseMapRenderer<TMap>` (`src/core/BaseMapRenderer.ts`) is the abstract base class for all renderers. It provides:

- **Model communication**: `processJsCalls()`, `sendEvent()`, `setupModelListeners()`
- **Handler registry**: `registerMethod(name, handler)` / `executeMethod(method, args, kwargs)`
- **State restoration**: `restoreState()` for multi-cell rendering
- **Lifecycle**: `initialize()` (abstract), `destroy()` (abstract)

Subclasses implement `createMap()`, `onCenterChange()`, `onZoomChange()`, `onStyleChange()`, and register their method handlers.

## Renderer Hierarchy

```
BaseMapRenderer<TMap>
  |
  +-- BaseGLRenderer          (shared GL controls, legends, Deck/COG helpers)
  |     +-- MapLibreRenderer  (primary, ~80+ handlers)
  |     +-- MapboxRenderer    (commercial Mapbox GL JS via CDN loader)
  +-- DeckGLRenderer          (standalone @deck.gl/core with TileLayer basemaps & 30+ GPU layers)
  +-- LeafletRenderer         (lightweight 2D maps)
  +-- OpenLayersRenderer      (WMS/WMTS, projections, vector tiles)
  +-- CesiumRenderer          (3D WGS84 globe, terrain, 3D Tiles)
  +-- GeoLibreRenderer        (embedded web GIS iframe postMessage bridge)
  +-- GoogleMapsRenderer      (Google Maps JS API via CDN loader)
  +-- RustGISRenderer         (embedded RustGIS WASM iframe postMessage bridge)
  +-- ArcGISRenderer          (Esri 2D MapView & 3D SceneView via CDN loader)
  +-- D3GeoRenderer           (offline pure-SVG multi-projection cartography)
  +-- GlobeGLRenderer         (Three.js 3D storytelling globe)
  +-- AzureMapsRenderer       (Microsoft Azure Maps Web SDK v3 via CDN loader)
  +-- EChartsRenderer         (offline Apache ECharts thematic & SVG maps)
```

KeplerGL and Potree use standalone widget entry points (`src/keplergl/index.ts` and `src/potree/PotreeViewerWidget.ts`).

## Handler Registration

Each renderer registers its handlers in a `registerMethods()` method called from the constructor:

```typescript
private registerMethods(): void {
  this.registerMethod('flyTo', this.handleFlyTo.bind(this));
  this.registerMethod('addLayer', this.handleAddLayer.bind(this));
  // ...
}
```

Handlers follow a consistent signature: `(args: unknown[], kwargs: Record<string, unknown>) => void`

## Adapter Pattern (Layer Control)

The layer control plugin (`maplibre-gl-layer-control`) only understands native MapLibre layers. To integrate non-native layer types (Deck.gl, COG, Zarr, LiDAR, Markers), adapters provide a translation layer:

```
LayerControlPlugin
  |
  +-- COGLayerAdapter      -- wraps deck.gl COG layers
  +-- DeckLayerAdapter     -- wraps generic deck.gl layers
  +-- ZarrLayerAdapter     -- wraps @carbonplan/zarr-layer
  +-- MarkerLayerAdapter   -- wraps marker groups
  +-- LidarLayerAdapter    -- wraps LiDAR point cloud layers
```

Each adapter implements the interface expected by the layer control, mapping visibility toggles and metadata queries to the underlying layer type.

## Plugin System

Users can load private JavaScript plugins at runtime via `handleLoadPlugin`. Plugins can be loaded from:

- **URL**: `js_url` / `css_url` for external scripts and styles
- **Inline code**: `js_code` / `css_code` for embedded JavaScript and CSS

Plugin instances are stored in `pluginInstances` and can be called from Python via `callPluginMethod`.

## Build System

Each renderer is bundled independently using esbuild via the unified `scripts/build.mjs` runner (which also builds the code-split `anymap_ts/static/cdn/` entries and runs `scripts/isolateMaplibreRegistry.mjs` automatically on MapLibre-carrying bundles):

```
npm run build:lib       -->  all 16 backend bundles + anymap_ts/static/cdn/
npm run build:maplibre  -->  anymap_ts/static/maplibre.js
npm run build:mapbox    -->  anymap_ts/static/mapbox.js
npm run build:leaflet   -->  anymap_ts/static/leaflet.js
...
```

This keeps bundle sizes manageable since users only load the renderer they need. The Python build system (hatchling + hatch-jupyter-builder) automatically runs `npm run build:prod` when building wheels.

Mapbox GL JS v2+ is proprietary, so it must never enter a bundle. `src/mapbox/mapboxGlLoader.ts` loads it from Mapbox's CDN when a Mapbox widget renders, and the npm package is a pinned dev dependency used only for types. To upgrade it, update the version in `package.json` and the version and both SRI hashes in the loader; `tests/typescript/mapboxGlLoader.test.ts` fails until they match. The `--alias:mapbox-gl=...` flag in `scripts/build.mjs` points at a path that does not exist, so a runtime import of `mapbox-gl`, direct or transitive, fails the build. Bundles that carry MapLibre run `scripts/isolateMaplibreRegistry.mjs` automatically via an esbuild plugin in `scripts/build.mjs` (including during `npm run watch`), because MapLibre and Mapbox GL JS collide on a `_classRegistryKey` property when they share a page. CI has no Mapbox token, so after upgrading either library, load a Mapbox style with a real token and check that tiles render.

## Adding a New Mapping Library

1. Create a new directory under `src/` (e.g., `src/newlib/`)
2. Implement a renderer class extending `BaseMapRenderer<NewLibMap>`:
   - Implement `createMap()`, `initialize()`, `destroy()`
   - Implement `onCenterChange()`, `onZoomChange()`, `onStyleChange()`
   - Register method handlers in the constructor
3. Create an `index.ts` that exports an anywidget-compatible render function
4. Add a build script in `package.json`
5. Create a corresponding Python class in `anymap_ts/` extending `MapWidget`
6. Add type definitions in `src/types/` if needed

## Testing

- **TypeScript unit tests**: `tests/typescript/` using Vitest with jsdom environment
- **Python unit tests**: `tests/python/` using pytest with coverage
- **E2E tests**: `tests/e2e/` using Playwright in JupyterLab
- **Notebook tests**: `tests/notebooks/` using nbmake
