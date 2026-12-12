# KeplerGL

KeplerGL is a powerful data exploration tool built on deck.gl.

## Python Example

```python
from anymap_ts import KeplerGLMap
import pandas as pd
import random

m = KeplerGLMap(center=[-122.4, 37.8], zoom=10)

# Create sample data
df = pd.DataFrame({
    "latitude": [37.8 + random.uniform(-0.2, 0.2) for _ in range(100)],
    "longitude": [-122.4 + random.uniform(-0.2, 0.2) for _ in range(100)],
    "value": [random.randint(1, 100) for _ in range(100)],
    "category": [random.choice(["A", "B", "C"]) for _ in range(100)],
})

m.add_data(df, name="sample_points")
m
```

## Working with the map

Run the following in a second notebook cell to filter the points on the live map.

```python
m.add_filter("sample_points", "value", value=[25, 75])
m.to_html("sample_points.html")
```

Open the HTML file in a WebGL2-capable browser. Both the notebook and the
export load Kepler.gl and its dependencies from jsDelivr and basemap tiles
from CARTO. The default map needs no token. HTML exports omit the widget's
Mapbox token.

Each HTML display embeds all current rows and, by default, the widget
bundle. For large datasets, export once and share a link to the saved file.
For column-oriented dictionaries, pass `pd.DataFrame(columns)` to `add_data`.
Raw dictionaries must contain GeoJSON or Kepler.gl `fields` and `rows`.

Adding or removing data in a notebook sends the complete dataset collection
to each view. For large tables, batch rows into one DataFrame before calling
`add_data`. Missing paths and unsupported file types raise `ValueError`.
Use the Python methods to keep configuration and data synchronized. Direct
`call_js_method` calls affect the frontend and a later Python configuration
can replace those edits.

## TypeScript example

Run `npm run dev` and open [the Kepler.gl example](http://localhost:5173/keplergl/).
The example passes point records and a GeoJSON polygon to the same
`render({ model, el })` function used by the Python widget.

Each view has its own iframe and Redux store. The renderer converts records
and GeoJSON with Kepler.gl's processors and accepts preprocessed fields and
rows from pandas. The Python configuration can be a plain configuration or
a versioned Kepler.gl v1 document.

- The widget lives in `src/keplergl/index.ts`.
- The example lives in `examples/keplergl/main.ts`.
- See the [Python notebook](../../keplergl/keplergl.md) for a complete example.
