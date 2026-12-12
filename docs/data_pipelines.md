# Data Pipelines: GeoArrow, GeoParquet, DuckDB SQL & Scientific Adapters

`anymap-ts` natively ingests modern columnar and scientific Python geospatial objects without manual GeoJSON conversion, and ships zero-copy binary transport plus browser-side DuckDB-Wasm SQL querying.

## Zero-Copy GeoArrow Binary Transport (Points, Lines, and Polygons)

For large vector datasets, GeoJSON serialization creates high memory and JSON parsing overhead. `add_geoarrow()` automatically detects **Point**, **LineString / MultiLineString**, and **Polygon / MultiPolygon** geometries and packs coordinates (`Float64`), geometry `startIndices` (`Uint32`), per-feature RGBA colors (`Uint8`), and radii, line widths, or 3D extrusion elevations (`Float32`) into compact little-endian binary buffers transmitted over `anywidget` binary comm frames.

On both `MapLibreMap` (via its native Deck.gl overlay) and `DeckGLMap`, binary typed arrays flow directly into GPU `ScatterplotLayer`, `PathLayer`, and `SolidPolygonLayer` instances with zero GeoJSON conversion and optional compact columnar `tooltip_properties` for GPU hover/click picking. `MapboxMap` unpacks all three geometry families cleanly into native circle, line, fill, and fill-extrusion layers.

```python
import pandas as pd
from anymap_ts import MapLibreMap

df = pd.DataFrame({
    "lng": [-122.4194, -122.2712, -121.8863],
    "lat": [37.7749, 37.8044, 37.3382],
    "size": [6.0, 10.0, 14.0],
    "score": [25.0, 65.0, 95.0],
    "city": ["San Francisco", "Oakland", "San Jose"],
})

m = MapLibreMap(center=[-122.2, 37.6], zoom=9)
m.add_basemap("CartoDB.DarkMatter")
m.add_geoarrow(
    df,
    name="bay-area-points",
    color_column="score",
    colormap="viridis",
    radius_column="size",
    tooltip_properties=["city", "score"],
)
m
```

### LineStrings and 3D Extruded Polygons

```python
polygons = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "geometry": {
                "type": "Polygon",
                "coordinates": [[
                    [-122.42, 37.78], [-122.41, 37.78],
                    [-122.41, 37.79], [-122.42, 37.79],
                    [-122.42, 37.78],
                ]],
            },
            "properties": {"district": "Downtown", "height": 320},
        }
    ],
}

m.add_geoarrow(
    polygons,
    name="buildings-3d",
    color_column="height",
    colormap="plasma",
    elevation_column="height",
    extruded=True,
    tooltip_properties=["district", "height"],
)
```

`add_geoarrow()` accepts `GeoDataFrame`, `pyarrow.Table`, `polars.DataFrame`, `pandas.DataFrame`, `duckdb.DuckDBPyRelation`, GeoJSON `FeatureCollection`, or Python coordinate lists. In live notebook sessions, binary buffers are sent without base64 duplication; `to_html()` and `save()` encode fallback buffers lazily on export.

> **Polygon holes limitation:** Binary polygon packing currently encodes exterior rings only. Polygons with interior holes trigger a one-time `UserWarning` and render as filled exterior rings; use `add_geojson()` or `add_vector()` when interior holes must be preserved.

## Local Spatial Vector Tile Server (`add_local_vector_tiles`)

For oversized local GeoDataFrames or GeoJSON datasets that should not be serialized into notebook widget state, `add_local_vector_tiles()` indexes features in an in-memory spatial grid and serves tile slices (`/{token}/tiles/{layer_id}/{z}/{x}/{y}.geojson`) and viewport bbox slices (`/{token}/bbox/{layer_id}?bbox=w,s,e,n`) over a loopback-only HTTP server (`127.0.0.1` / `::1`).

- **Capped preview vs. tile endpoints:** The initial map layer loads a capped preview from `bbox_url` (up to `max_features_per_tile` features, emitting a `UserWarning` if the dataset exceeds that cap) rather than streaming tiles dynamically on pan/zoom. Both `tile_url` and `bbox_url` are stored on `m._layers[layer_id]` for custom tile or viewport bbox queries.
- **Threat model & security:** The server binds strictly to loopback, embeds a per-session random URL token, validates the `Host` header against loopback hosts, and restricts CORS to loopback origins. It is designed for single-user local notebooks where the Python kernel and browser share a host (not remote JupyterHub/Colab instances or untrusted multi-user hosts):

```python
from anymap_ts import MapLibreMap, stop_vector_tile_server

m = MapLibreMap(center=[-122.4, 37.8], zoom=10)
m.add_local_vector_tiles(large_gdf, name="parcels", max_features_per_tile=5000)

# Stop the background loopback server when finished
stop_vector_tile_server()
```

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
