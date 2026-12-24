# anymap-ts Developer Guide

This document provides essential information for AI coding agents working on the anymap-ts project.

## Project Overview

**anymap-ts** is a Python package for creating interactive maps in Jupyter notebooks using [anywidget](https://anywidget.dev/) and TypeScript. It provides a unified Python interface to multiple JavaScript mapping libraries.

### Supported Mapping Libraries

| Library | Module | Use Case |
|---------|--------|----------|
| MapLibre GL JS | `MapLibreMap` | Default, general-purpose vector maps |
| Mapbox GL JS | `MapboxMap` | Advanced styling, 3D terrain |
| Leaflet | `LeafletMap` | Lightweight, mobile-friendly maps |
| OpenLayers | `OpenLayersMap` | Enterprise, WMS/WMTS, projections |
| DeckGL | `DeckGLMap` | GPU-accelerated data visualization |
| Cesium | `CesiumMap` | 3D globe, terrain, 3D Tiles |
| KeplerGL | `KeplerGLMap` | Data exploration UI |
| Potree | `PotreeViewer` | LiDAR point cloud visualization |
| GeoLibre | `GeoLibreMap` | Full GIS web app embedded via iframe postMessage bridge |
| Google Maps | `GoogleMapsMap` | Google Maps JS API (CDN), traffic/transit/bicycling, Street View |
| RustGIS | `RustGISMap` | Embedded RustGIS WebAssembly GIS workbench via iframe postMessage bridge |
| ArcGIS Maps SDK | `ArcGISMap` | Esri 2D MapView & 3D SceneView (CDN), FeatureLayer/MapServer/WebMap |
| D3-Geo | `D3GeoMap` | Offline pure-SVG multi-projection thematic cartography (`d3-geo`) |
| Globe.gl | `GlobeGLMap` | Token-free Three.js 3D storytelling globe (`globe.gl`) with arcs, rings, hex-bins, and extruded polygons |
| Azure Maps | `AzureMapsMap` | Microsoft Azure Maps Web SDK v3 (CDN), traffic, weather radar, heatmaps, 3D pitch |
| Apache ECharts | `EChartsMap` | Offline thematic choropleths, animated flow lines, pulsing hubs, and custom SVG maps (`echarts/core`) |

### Architecture

The project follows a hybrid Python/TypeScript architecture:

- **Python side (`anymap_ts/`)**: Widget classes extending `anywidget.AnyWidget` with traitlets for state synchronization
- **TypeScript side (`src/`)**: Renderer classes extending `BaseMapRenderer` that handle the actual map rendering
- **Communication**: Bidirectional via anywidget's traitlet synchronization (`_js_calls`, `_js_events`)

## Project Structure

```
anymap-ts/
├── src/                          # TypeScript source code
│   ├── index.ts                  # Main entry point (exports MapLibre by default)
│   ├── core/                     # Base classes
│   │   ├── BaseMapRenderer.ts    # Abstract base for all renderers
│   │   └── StateManager.ts       # State persistence
│   ├── maplibre/                 # MapLibre implementation
│   │   ├── MapLibreRenderer.ts   # Main renderer class
│   │   ├── adapters/             # Layer adapters (COG, Zarr, DeckGL)
│   │   ├── plugins/              # UI plugins (GeoEditor, LayerControl)
│   │   └── index.ts              # Widget entry point (render function)
│   ├── mapbox/, leaflet/, ...    # Other library implementations
│   └── types/                    # TypeScript type definitions
│       ├── anywidget.ts          # Widget communication types
│       ├── maplibre.ts           # MapLibre-specific types
│       └── ...
├── anymap_ts/                    # Python package
│   ├── __init__.py               # Exports all map classes
│   ├── base.py                   # MapWidget base class
│   ├── maplibre.py               # MapLibreMap widget
│   ├── mapbox.py, leaflet.py...  # Other widget implementations
│   ├── basemaps.py               # Basemap URL utilities
│   ├── utils.py                  # Helper functions
│   └── static/                   # Built JavaScript/CSS bundles
├── examples/                     # HTML examples for development
├── docs/                         # Zensical documentation
├── tests/                        # Test suites
│   ├── python/                   # pytest tests
│   └── typescript/               # vitest tests
└── package.json                  # npm scripts and dependencies
```

## Technology Stack

### Python
- **Python**: 3.10+
- **Build system**: hatchling + hatch-jupyter-builder
- **Core dependencies**: anywidget>=0.9.0, traitlets>=5.0.0, xyzservices>=2023.10.0
- **Optional**: geopandas (vector), localtileserver (raster)
- **Testing**: pytest, pytest-cov
- **Linting**: ruff, black, mypy

### TypeScript/JavaScript
- **Target**: ES2022, ESNext modules
- **Build tools**: esbuild (library bundles), Vite (examples)
- **Testing**: vitest with jsdom environment
- **Key dependencies**:
  - maplibre-gl ^6.22.0 (ESM only; its worker is inlined by `src/core/maplibreWorker.ts`)
  - mapbox-gl 3.37.1 (loaded from Mapbox's CDN, see `src/mapbox/mapboxGlLoader.ts`)
  - leaflet ^1.9.4
  - deck.gl 9.4.2 (MapLibre maps use `MapLibreOverlay` from `@deck.gl/maplibre`)
  - cesium ^1.148.1 (keep the CDN URL in `build:cesium` on the same minor)
  - ol (OpenLayers) ^10.8.0

### Updating JavaScript Dependencies

- **Bundles are single files.** Each `anymap_ts/static/<lib>.js` is one ESM file served by
  Jupyter or embedded in exported HTML, so a dependency that starts a worker from
  `new URL('./worker.js', import.meta.url)` breaks silently at runtime, not at build time.
  Inline the worker (as `src/core/maplibreWorker.ts` does for MapLibre) or run the work on
  the main thread (as `src/core/cogDecoderPool.ts` does for deck.gl-geotiff).
  The Vite-built examples get MapLibre's worker through a `maplibre-gl` alias in
  `vite.config.ts` (`examples/maplibre-gl-with-worker.ts`), and Vite bundles workers as ES
  modules (`worker.format: 'es'`) because deck.gl-geotiff's uses top-level await.
- **deck.gl and luma.gl move together.** They are pinned in both `dependencies` and
  `overrides` so plugins cannot pull in a second copy; bump every `@deck.gl/*` and
  `@luma.gl/*` entry at once, and check `npm ls @deck.gl/core @luma.gl/core` shows one version.
- **Deliberately held back**: TypeScript on 6.0.x (typescript-eslint supports `<6.1`),
  three on 0.178 (`@dvt3d/maplibre-three-plugin` pins it; `three-render-objects` is pinned to `1.40.5` in `overrides` for `globe.gl` compatibility), loaders.gl on 4.x (deck.gl 9.4),
  leaflet on 1.9 (2.0 is beta). Check these constraints before bumping. The TypeScript and
  loaders.gl holds are also `ignore` rules in `.github/dependabot.yml`; remove the rule when
  lifting a hold.
- **`xmlhttprequest-ssl` override**: pinned to 2.1.2 in `overrides` because the npm registry
  lists 2.1.3 (pulled in by `@google/earthengine`) but serves 404 for its tarball, which breaks
  every `npm install`. Drop the override once 2.1.3 downloads again or earthengine moves on.
- **MapLibre 6 compatibility shim**: `src/maplibre/legacyTransformShim.ts` restores
  `map.painter.transform` for `@dvt3d/maplibre-three-plugin`. Remove it once that plugin
  supports MapLibre 6.
- **CDN-loaded libraries**: bumping `mapbox-gl` means updating `MAPBOX_GL_VERSION` and both
  SRI hashes in `src/mapbox/mapboxGlLoader.ts` (the vitest suite fails until they match);
  bumping `cesium` means updating `CESIUM_BASE_URL` in `scripts/build.mjs`.
- **Verify beyond CI.** CI runs `npm run typecheck`, `eslint`, `vitest`, `npm run build:lib`,
  `scripts/check_bundle_size.mjs`, `scripts/benchmark_perf.mjs`, `ruff`, `mypy`,
  `scripts/check_release_sync.py`, and `pytest`, though unit tests cannot catch every runtime
  failure in browser plugins. After a major bump, load the built bundles in a browser and watch
  the console.

## Build Commands

### Setup
```bash
# Install Python package in editable mode
pip install -e ".[dev]"

# Install Node.js dependencies
npm install --legacy-peer-deps
```

### Build JavaScript Bundles
```bash
# Build all library bundles (production)
npm run build:lib
# or
npm run build:prod

# Build specific libraries
npm run build:maplibre    # Primary target, builds by default
npm run build:mapbox
npm run build:leaflet
npm run build:deckgl
npm run build:openlayers
npm run build:cesium
npm run build:keplergl
npm run build:potree
npm run build:geolibre
npm run build:googlemaps
npm run build:rustgis
npm run build:arcgis
npm run build:d3geo
npm run build:globegl
npm run build:azuremaps
npm run build:echarts

# Build all including examples
npm run build:all

# Watch mode (development)
npm run watch
```

### Python Package Build
The Python package build automatically triggers npm builds via `hatch-jupyter-builder`:
```bash
# Build wheel (includes JS bundles)
pip install build
python -m build
```

### Development Server
```bash
# Start Vite dev server for examples
npm run dev           # Serves examples/ directory on port 5173
```

## Testing

### Python Tests
```bash
# Run all Python tests with coverage
pytest

# Run specific test file
pytest tests/python/test_basemaps.py
```

Configuration in `pyproject.toml`:
- Test path: `tests/python/`
- Coverage includes: `anymap_ts/` module
- Coverage omits: tests, `__pycache__`

### TypeScript Tests
```bash
# Run all TypeScript tests once
npm run test

# Run in watch mode
npm run test:watch
```

Configuration in `vitest.config.ts`:
- Environment: jsdom
- Setup file: `tests/typescript/setup.ts`
- Test pattern: `tests/typescript/**/*.test.ts`
- Path aliases: `@core`, `@maplibre`, `@types`

## Code Style Guidelines

### Python
- **Line length**: 88 characters (ruff default)
- **Target version**: Python 3.10+
- **Import style**: Use `from __future__ import annotations`
- **Type hints**: Encouraged, use `typing` imports
- **Formatting**: Black (via pre-commit)
- **Linting**: ruff with rules E, F, I, N, W, UP

### TypeScript
- **Strict mode**: Enabled
- **Module resolution**: bundler
- **Path aliases**:
  - `@core/*` → `src/core/*`
  - `@maplibre/*` → `src/maplibre/*`
  - `@types/*` → `src/types/*`
- **No `baseUrl`**: TypeScript 6 deprecates it, so `paths` in `tsconfig.json` are relative to
  the config file. Import packages by their bare name (e.g. `'leaflet'`), never by a path
  into `dist/`.
- **Non-TS imports** (CSS, inlined worker text) are declared in `src/types/assets.d.ts`.
- **File naming**: PascalCase for classes (e.g., `MapLibreRenderer.ts`)

### Pre-commit Hooks
Installed hooks (see `.pre-commit-config.yaml`):
- check-toml, check-yaml
- end-of-file-fixer, trailing-whitespace
- black-jupyter (Python formatting)
- codespell (spell checking)
- nbstripout (notebook output stripping)

Run manually: `pre-commit run --all-files`

## Adding a New Map Library

To add support for a new mapping library:

1. **TypeScript side** (`src/`):
   - Create `src/<library>/` directory
   - Create `<Library>Renderer.ts` extending `BaseMapRenderer<TMap>`
   - Implement abstract methods: `initialize()`, `destroy()`, `createMap()`, `onCenterChange()`, `onZoomChange()`, `onStyleChange()`
   - Create `index.ts` with the anywidget `render()` function
   - Add npm build script in `package.json`

2. **Python side** (`anymap_ts/`):
   - Create `<library>.py` with widget class extending `MapWidget`
   - Set `_esm` and `_css` to point to built bundles in `static/`
   - Add library-specific traitlets as needed
   - Export class in `__init__.py`

3. **Build**:
   - Add library to `build:lib` script
   - Update hatchling `ensured-targets` if needed

4. **Tests**:
   - Add Python tests in `tests/python/`
   - Add TypeScript tests if applicable

## Widget Communication Protocol

### Python → JavaScript
Python calls JavaScript methods via the `_js_calls` traitlet:

```python
# In Python (base.py)
def call_js_method(self, method: str, *args, **kwargs) -> None:
    self._js_method_counter += 1
    call = {
        "id": self._js_method_counter,
        "method": method,
        "args": list(args),
        "kwargs": kwargs,
    }
    self._js_calls = self._js_calls + [call]  # Triggers sync
```

JavaScript processes calls in `BaseMapRenderer.processJsCalls()`.

### JavaScript → Python
JavaScript sends events via the `_js_events` traitlet:

```typescript
// In TypeScript (BaseMapRenderer.ts)
protected sendEvent(type: string, data: unknown): void {
    const event: JsEvent = {
        type,
        data,
        timestamp: Date.now(),
    };
    this.eventQueue.push(event);
    this.model.set('_js_events', [...this.eventQueue]);
    this.model.save_changes();
}
```

Python handles events in `MapWidget._handle_js_events()`.

## Environment Variables

| Variable | Used By | Description |
|----------|---------|-------------|
| `MAPBOX_TOKEN` | MapboxMap, KeplerGLMap | Mapbox access token |
| `CESIUM_TOKEN` | CesiumMap | Cesium Ion access token |
| `GOOGLE_MAPS_API_KEY` | GoogleMapsMap, CesiumMap | Google Maps JS API key (and optional Google 3D Tiles key for Cesium) |
| `RUSTGIS_WEB_URL` | RustGISMap | Optional self-hosted or local RustGIS web app URL (defaults to `https://web.rustgis.app/`) |
| `ARCGIS_API_KEY` | ArcGISMap | Optional ArcGIS Platform API key for `arcgis/*` basemaps and private Portal items |
| `AZURE_MAPS_KEY` | AzureMapsMap | Azure Maps subscription key for Azure Maps Web SDK v3 basemaps, traffic, and weather overlays |
| `ANYMAP_MCP_WORKSPACE` | `anymap-ts-mcp` / `MapMcpServer` | Workspace directory confining MCP file reads and writes (defaults to current working directory) |
| `ANYMAP_USE_CDN` | All MapWidget subclasses | Enable external CDN bundle loading (`1`/`true`/`yes`/`on`) |
| `ANYMAP_CDN_URL` | All MapWidget subclasses | Custom base URL for anymap-ts bundles (defaults to jsDelivr). Kepler.gl and its integrity-checked third-party dependencies load separately from jsDelivr. |

## Documentation

Documentation is built with [Zensical](https://zensical.org) (configured in `zensical.toml`).
Zensical does not support mkdocs-jupyter, so notebooks are converted to Markdown pages first;
the generated `docs/<backend>/*.md` files are git-ignored:

```bash
# Install docs dependencies
pip install -e ".[docs]"

# Convert notebooks to Markdown (rerun after editing a notebook)
python scripts/convert_notebooks.py

# Serve docs locally
zensical serve

# Build docs
zensical build
```

- Source: `docs/`
- Notebooks: organized by backend under `docs/` (e.g., `docs/maplibre/`, `docs/deckgl/`, etc.); a new notebook needs a `.md` entry in the `nav` of `zensical.toml`
- API docs: Auto-generated via mkdocstrings

## Security Considerations

- Kepler.gl uses a same-origin iframe to access React and Redux directly. Its pinned
  third-party scripts run with notebook privileges. Verify the SHA-384 integrity
  hashes against jsDelivr when updating the runtime.
- HTML export (`to_html()`) generates standalone files with embedded JavaScript
- User-provided URLs for tiles/WMS are passed through to the frontend
- No sanitization of GeoJSON properties (displayed as-is in popups)
- **MCP server**: `anymap-ts-mcp` / `anymap-ts mcp` confines file reads/writes strictly to `--workspace` (`ANYMAP_MCP_WORKSPACE`), blocks secret constructor parameters, redacts secrets on exports, and restricts `--transport http` and the live preview server to loopback hosts with `Host`/`Origin` validation.

## Release Process

1. Update version in both `anymap_ts/_version.py` and `package.json`
2. Verify release metadata sync: `python scripts/check_release_sync.py`
3. Update CHANGELOG
4. Build and test: `npm run typecheck && npm test && npm run build:lib && node scripts/check_bundle_size.mjs && pytest`
5. Create git tag: `git tag vX.Y.Z`
6. Push tag: `git push origin vX.Y.Z`
7. Create the GitHub Release; GitHub Actions validates `scripts/check_release_sync.py` and publishes to PyPI and npm

The conda-forge package is maintained separately at [conda-forge/anymap-ts-feedstock](https://github.com/conda-forge/anymap-ts-feedstock).

## Useful Resources

- [anywidget documentation](https://anywidget.dev/)
- [MapLibre GL JS docs](https://maplibre.org/maplibre-gl-js/docs/)
- [traitlets documentation](https://traitlets.readthedocs.io/)
- Project docs: https://ts.anymap.dev
