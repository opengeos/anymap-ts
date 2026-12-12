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

Prepare, verify (SHA-256 `manifest.json`), and serve offline map runtime bundles in restricted or air-gapped environments:

```bash
# List available packs
anymap-ts list-assets

# Bundle local static assets and write SHA-256 manifest.json
anymap-ts download-assets ./offline-assets --packs static

# Verify SHA-256 integrity
anymap-ts verify-assets ./offline-assets

# Serve over loopback HTTP for ANYMAP_CDN_URL
anymap-ts serve ./offline-assets --port 8765
```
