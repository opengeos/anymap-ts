# Modular Architecture & Dynamic Plugin Splitting

`anymap-ts` shares a unified modular foundation across its WebGL mapping backends (`MapLibreMap` and `MapboxMap`) in both TypeScript and Python, keeping code duplication low and CDN entry chunks fast to parse.

## Shared TypeScript GL Layer (`src/gl/`)

Both `MapLibreRenderer` and `MapboxRenderer` extend `BaseGLRenderer<TMap>` instead of duplicating low-level GL map wiring:

- **`src/gl/BaseGLRenderer.ts`**: Shared GL camera sync (`syncGLCameraToModel`), `flyTo`/`fitBounds` normalization, layer visibility, opacity property lookup, paint/layout/filter mutation helpers, and runtime plugin diagnostics (`getLoadedPlugins()`).
- **`src/gl/cameraHelpers.ts`**: Common `GLMapLike` interface and `buildFlyToOptions`, `buildFitBoundsOptions`, and `extractCameraState`.
- **`src/gl/layerHelpers.ts`**: Shared hover fallback expression sanitization (`hoverFallback`), RGBA-to-hex conversion, and layer-type opacity mapping.
- **`src/gl/lazyPlugins.ts`**: Promise-deduplicated dynamic `import()` registry for heavy optional dependencies (`@turf/*`, `pmtiles`, `@deck.gl/*`, `@carbonplan/zarr-layer`, `maplibre-gl-components`, `maplibre-gl-lidar`, `maplibre-gl-geophoto`, `maplibre-gl-geoagent`, Gaussian splatting).

## Shared Python Mixins (`anymap_ts/mixins/`)

`MapLibreMap` and `MapboxMap` compose focused, reusable Python mixins:

| Mixin | Responsibility |
|---|---|
| `GLLayersMixin` | Layer CRUD, visibility, opacity, paint/layout/filter updates, hover effects, popups, tooltips, feature queries, and GeoJSON/GeoPandas export |
| `GLControlsMixin` | Controls, layer control, colorbar, search, measure, print, coordinates, style switcher, opacity/time sliders, split/swipe maps, and data-loader controls |
| `GLDeckOverlayMixin` | 20+ Deck.gl GPU layer wrappers |
| `DataPipelineMixin` | GeoArrow, GeoParquet, DuckDB SQL, and xarray raster methods |
| `LidarMixin` | LiDAR/COPC point cloud visualization controls |
| `AnimationMixin` | Route animation playback controls |

## Code-Split CDN Budgets

When `ANYMAP_USE_CDN=1` is enabled, `anymap-ts` serves code-split ESM bundles from `anymap_ts/static/cdn/`. Heavy plugins stay in deferred chunks and are fetched only when invoked, keeping the initial entry chunks small:

```bash
npm run build:lib
node scripts/check_bundle_size.mjs --report
```
