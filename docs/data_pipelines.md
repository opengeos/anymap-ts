# Data Pipelines: GeoArrow, GeoParquet, DuckDB SQL & Scientific Adapters

`anymap-ts` natively ingests modern columnar and scientific Python geospatial objects without manual GeoJSON conversion, and ships zero-copy binary transport plus browser-side DuckDB-Wasm SQL querying.

## Zero-Copy GeoArrow Binary Transport

For large point datasets, GeoJSON serialization creates high memory and JSON parsing overhead. `add_geoarrow()` packs coordinates (`Float64`), RGBA colors (`Uint8`), and per-feature radii (`Float32`) into compact little-endian binary buffers transmitted over `anywidget` binary comm frames.

Supported on `MapLibreMap`, `MapboxMap`, and `DeckGLMap` (where DeckGL receives binary attributes directly on `ScatterplotLayer`):

```python
import pandas as pd
from anymap_ts import DeckGLMap

df = pd.DataFrame({
    "lng": [-122.4194, -122.2712, -121.8863],
    "lat": [37.7749, 37.8044, 37.3382],
    "size": [6.0, 10.0, 14.0],
})

m = DeckGLMap(center=[-122.2, 37.6], zoom=9)
m.add_basemap("CartoDB.DarkMatter")
m.add_geoarrow(
    df,
    name="bay-area-points",
    color="#ff5722",
    radius_column="size",
)
m
```

`add_geoarrow()` accepts `GeoDataFrame`, `pyarrow.Table`, `polars.DataFrame`, `pandas.DataFrame`, `duckdb.DuckDBPyRelation`, GeoJSON `FeatureCollection`, or Python coordinate lists. In live notebook sessions, binary buffers are sent without base64 duplication; `to_html()` and `save()` encode fallback buffers lazily on export.

## Cloud-Native GeoParquet & DuckDB-Wasm SQL

`add_geoparquet()` supports both remote URLs and local Parquet files:

- **Remote `http(s)://` URLs** run directly inside the browser using lazy-loaded DuckDB-Wasm with HTTP range requests (requires network access to jsDelivr to load the DuckDB-Wasm worker).
- **Local `.parquet` / `.geoparquet` paths** are queried in Python via DuckDB (when `sql`, `where`, or `limit` is provided), GeoPandas (for CRS reprojection), or PyArrow.

```python
from anymap_ts import Map

m = Map(center=[-122.4, 37.8], zoom=11)
m.add_basemap("CartoDB.Positron")

# Remote GeoParquet queried in the browser via DuckDB-Wasm
m.add_geoparquet(
    "https://example.com/buildings.parquet",
    name="tall-buildings",
    where="height > 30",
    columns=["name", "height", "geometry"],
    limit=2000,
)

# Local Parquet file with SQL filtering (requires duckdb)
m.add_geoparquet(
    "local_points.parquet",
    name="filtered-local",
    where="score >= 50",
    limit=500,
)
m
```

### Spatial SQL Queries (`query_sql`)

Execute arbitrary trusted DuckDB spatial SQL queries either in browser DuckDB-Wasm (`local=False`, default) or in local Python DuckDB (`local=True`):

```python
# Execute in local Python DuckDB and add results to the map
m.query_sql(
    "SELECT 'San Francisco' AS city, -122.4194 AS lng, 37.7749 AS lat",
    name="sql-city",
    local=True,
)
```

## Scientific Python Data Adapters

`add_vector()` and `to_geojson()` automatically recognize scientific Python objects without manual conversion:

| Input Type | Automatic Handling |
|---|---|
| `geopandas.GeoDataFrame` | Reprojects to WGS84 (`EPSG:4326`) and serializes to GeoJSON |
| `pandas.DataFrame` | Auto-detects `lng`/`lon`/`longitude`/`x` + `lat`/`latitude`/`y` or WKT/WKB geometry columns |
| `polars.DataFrame` | Native `.to_dicts()` conversion (does not require `pyarrow`) |
| `pyarrow.Table` / `RecordBatch` / `__arrow_c_stream__` | Converts Arrow columns and WKT/WKB geometries to GeoJSON |
| `duckdb.DuckDBPyRelation` | Materializes relation and detects coordinate or geometry columns |
| `pystac.Item` / `ItemCollection` | Extracts STAC footprint geometries and properties directly |
| Local `.parquet` / `.geoparquet` path | Reads via GeoPandas, DuckDB, or PyArrow |

### Direct In-Memory `xarray.DataArray` Rasters

Pass an `xarray.DataArray` (including `rioxarray` rasters) directly to `add_xarray()`, `add_raster()`, or `add_cog_layer()` without starting an external tile server:

```python
import numpy as np
import xarray as xr
from anymap_ts import Map

da = xr.DataArray(
    np.linspace(0, 100, 100).reshape(10, 10),
    coords={
        "lat": np.linspace(37.0, 38.5, 10),
        "lon": np.linspace(-123.0, -121.5, 10),
    },
    dims=("lat", "lon"),
)

m = Map(center=[-122.25, 37.75], zoom=8)
m.add_raster(da, name="temperature", colormap="viridis", opacity=0.8)
m
```

If `rioxarray` is attached with a projected CRS, the raster is automatically reprojected to WGS84 (`EPSG:4326`), and descending coordinate axes are oriented correctly. Multi-band 3D `DataArray` objects support 1-based band selection via `indexes` / `bidx`.
