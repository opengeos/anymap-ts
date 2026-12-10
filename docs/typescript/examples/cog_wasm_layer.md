# COG WASM Layer (cog-tiler-wasm)

Render Cloud Optimized GeoTIFFs (COGs) client-side in WebAssembly via [`cog-tiler-wasm`](https://www.npmjs.com/package/cog-tiler-wasm) with zero tile server. Supports both remote CORS-enabled COG URLs and in-memory GeoTIFF/COG bytes (ideal for Pyodide / JupyterLite and serverless notebooks).

## Python Example

```python
from anymap_ts import Map

COG_URL = "https://data.source.coop/giswqs/opengeos/dem.tif"

m = Map(center=[-120.5, 44.0], zoom=5, style="dark-matter")
m.add_cog_wasm_layer(
    COG_URL,
    name="dem",
    colormap="terrain",
    vmin=0,
    vmax=1600,
    opacity=0.9,
)

# Restyle in place without reloading the COG
m.update_cog_wasm_layer("dem", colormap="turbo", vmin=200, vmax=1400, stretch="sqrt")
m
```

You can also pass raw in-memory COG bytes (for example from `terrio.Raster.to_bytes(driver="COG", compress="DEFLATE")`):

```python
m.add_raster(cog_bytes, name="in-memory-cog", colormap="viridis", vmin=0, vmax=1)
```

## TypeScript Implementation

`CogWasmLayerManager` lazily loads `cog-tiler-wasm` (defaulting to `esm.sh` so `.wasm` assets resolve even when `anywidget` serves the bundle from a `blob:` URL) and registers a shared `cog-wasm://` MapLibre custom protocol supporting multiple concurrent layers and dynamic restyling.

```typescript
import maplibregl from 'maplibre-gl';
import { CogWasmLayerManager } from '../../src/maplibre/cogTilerWasm';

const map = new maplibregl.Map({
  container: 'map',
  style: 'https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json',
  center: [-120.5, 44.0],
  zoom: 5,
});

const cogManager = new CogWasmLayerManager(map);

map.on('load', async () => {
  // Works with a remote COG URL or a local Uint8Array / ArrayBuffer
  await cogManager.addLayer({
    id: 'cog-wasm-dem',
    source: 'https://data.source.coop/giswqs/opengeos/dem.tif',
    colormap: 'terrain',
    vmin: 0,
    vmax: 1600,
    opacity: 0.9,
    fitBounds: true,
  });

  // Update rendering parameters in place (refreshes MapLibre tiles without reopening the COG)
  cogManager.updateLayer({
    id: 'cog-wasm-dem',
    colormap: 'viridis',
    stretch: 'sqrt',
    gamma: 1.2,
  });
});

// Sample pixel values at a clicked WGS84 coordinate
map.on('click', async (e) => {
  const sample = await cogManager.queryPoint('cog-wasm-dem', e.lngLat.lng, e.lngLat.lat);
  console.log(sample);
});
```

## Configuration Options

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `source` | `string \| Uint8Array \| ArrayBuffer` | required | Remote COG URL, base64 payload (with `isBase64: true`), or raw COG bytes |
| `id` | `string` | auto | Layer identifier |
| `bidx` | `number[]` | auto | 1-based band indices (1 band for colormap, 3 bands for RGB) |
| `colormap` | `string` | `'viridis'` | Single-band colormap (`terrain`, `viridis`, `turbo`, `magma`, `plasma`, `inferno`, `cividis`, `spectral`, `rdylgn`, `blues`, `greens`, `reds`, `gray`) |
| `vmin` / `vmax` | `number` | auto | Rescale minimum and maximum values |
| `rescale` | `[number, number]` or `[number, number][]` | auto | Global or per-band rescale range |
| `stretch` | `'linear' \| 'sqrt' \| 'log'` | `'linear'` | Transfer curve applied after rescaling |
| `gamma` | `number` | `1.0` | Power-law gamma correction |
| `reversed` | `boolean` | `false` | Reverse the single-band colormap |
| `nodata` | `number` | source nodata | Override transparent NoData value |
| `opacity` | `number` | `1.0` | Layer opacity (`0` to `1`) |
| `fitBounds` | `boolean` | `true` | Fit map view to COG bounds on load |
| `cogTilerUrl` | `string` | `https://esm.sh/cog-tiler-wasm@0.6.1` | Custom ESM URL for `cog-tiler-wasm` |
