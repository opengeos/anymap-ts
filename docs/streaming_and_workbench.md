# Real-Time Streaming, Data Workbench, Band Math & STAC

`anymap-ts` turns Jupyter maps and standalone HTML exports into live analytical workbenches with real-time streaming feeds, dockable attribute tables, DuckDB Spatial SQL consoles, safe raster band math, STAC catalog search, and 4D Zarr dimension scrubbers.

## Real-Time Streaming Layers

Create a bounded ring-buffered streaming layer with optional per-entity trails (`trail_length`) and push live updates from Python, async iterators, WebSockets (`ws://`/`wss://`), or Server-Sent Events (`EventSource`):

```python
from anymap_ts import MapLibreMap

m = MapLibreMap(center=[-122.41, 37.785], zoom=12)
stream = m.add_stream_layer(
    name="vehicles",
    id_field="vehicle_id",
    trail_length=25,
    max_features=500,
)
stream.push({"vehicle_id": "A1", "lng": -122.42, "lat": 37.78, "speed": 32})
```

## Dockable Attribute Table & SQL Console

Attach an interactive sortable, filterable Attribute Table (with numeric summary statistics, sparkbar histograms, click-to-zoom, and CSV download) and a DuckDB Spatial SQL Console directly inside the map container:

```python
m.add_attribute_table(cities_fc, title="US Cities")
m.add_sql_console(collapsed=False)
```

## Safe Raster Band Math (Python & WebGL GPU)

Compute spectral indices (`ndvi`, `ndwi`, `ndbi`, `evi`, `savi`, `nbr`), terrain derivatives (`hillshade`, `slope`), or custom AST-validated formulas over 2D NumPy band arrays, either in Python (`add_band_math_layer`) or directly in the browser via WebGL fragment shaders (`add_gpu_band_math`):

```python
import numpy as np
from anymap_ts import compute_band_math

ndvi = compute_band_math({"red": red_arr, "nir": nir_arr}, preset="ndvi")
m.add_band_math_layer(
    {"red": red_arr, "nir": nir_arr},
    bounds=[-122.5, 37.7, -122.3, 37.9],
    preset="ndvi",
    colormap="rdylgn",
)

# Or ship float32 band buffers to the browser for WebGL GPU evaluation:
m.add_gpu_band_math(
    {"nir": nir_arr, "red": red_arr},
    bounds=[-122.5, 37.7, -122.3, 37.9],
    preset="ndvi",
    colormap="rdylgn",
)
```

## STAC Search & 4D Zarr Dimension Scrubber

Query any STAC API `/search` endpoint from Python (`search_stac_catalog` / `m.search_stac`) or interactively from the map (`m.add_stac_search`), and scrub multi-axis 4D Zarr dimensions with `m.add_zarr_scrubber`.
