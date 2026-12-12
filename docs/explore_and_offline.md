# One-Line `explore()`, Declarative `MapSpec` & Air-Gapped Offline CLI

## One-Line `anymap_ts.explore()`

Visualize any GeoDataFrame, pandas/polars DataFrame, PyArrow Table, DuckDB relation, xarray DataArray, or GeoJSON dataset in a single call with automatic basemap, tooltips, legends, and viewport fitting:

```python
import anymap_ts

m = anymap_ts.explore(
    gdf,
    column="population",
    cmap="viridis",
    scheme="quantiles",
    k=5,
    tooltip=["name", "population"],
    basemap="CartoDB.Positron",
)
m
```

## Declarative `MapSpec` Grammar

Compose portable, JSON-serializable map specs with `MapSpec`, `Layer`, and `Encoding`:

```python
from anymap_ts import Encoding, Layer, MapSpec

spec = MapSpec(
    basemap="CartoDB.DarkMatter",
    layers=[
        Layer(
            data=gdf,
            name="regions",
            encoding=Encoding(color="density", cmap="plasma", scheme="quantiles", k=5),
        )
    ],
)
m = spec.build()
```

## Air-Gapped Offline Asset CLI (`anymap-ts`)

Prepare, verify (SHA-256 `manifest.json` with path-traversal and unexpected-file checks), and serve offline map runtime bundles (`static`, `duckdb`, `cesium`, `keplergl` with pinned SRI integrity checks, plus optional Protomaps `.pmtiles`) in restricted or air-gapped environments:

```bash
# List available packs
anymap-ts list-assets

# Bundle local static assets + remote runtimes + optional Protomaps PMTiles
anymap-ts download-assets ./offline-assets --packs static duckdb cesium keplergl

# Optionally mirror a local Protomaps basemap
anymap-ts download-assets ./offline-assets --packs static --pmtiles-url https://example.com/world.pmtiles

# Verify SHA-256 integrity
anymap-ts verify-assets ./offline-assets

# Serve over loopback HTTP for ANYMAP_USE_CDN=1 / ANYMAP_CDN_URL
anymap-ts serve ./offline-assets --port 8765
```

!!! note "Offline runtime configuration"
    - Set `ANYMAP_USE_CDN=1` and `ANYMAP_CDN_URL=http://127.0.0.1:8765` to load mirrored widget bundles from the local server.
    - For offline DuckDB-Wasm browser queries, configure `window.__anymapDuckDBBaseUrl = "http://127.0.0.1:8765"` (or call `configureDuckDBBaseUrl(...)` in TypeScript). Note that DuckDB's `spatial` extension requires network access unless pre-cached.
    - The `cesium` pack mirrors `Cesium.js`, `widgets.css`, and `package.json`; full air-gapped 3D globe deployments should also host Cesium's `Workers/` and `Assets/` directories.
    - The `keplergl` pack mirrors the pinned SRI-verified scripts locally for self-hosted deployments; default `KeplerGLMap` notebooks load from jsDelivr unless configured to point to a custom mirror.
