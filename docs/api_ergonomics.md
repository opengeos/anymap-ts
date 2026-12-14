# Unified API Ergonomics & Namespaces

Every mapping backend in `anymap-ts` follows a consistent Python ergonomics layer designed to keep common workflows short, discoverable, and portable across all sixteen engines while staying backwards-compatible with existing flat methods.

## Fluent Layer Handles (`LayerHandle`)

Most layer-creating `add_*` methods return a `LayerHandle` (or `VideoLayerHandle` / `AnimationHandle`, all `str` subclasses) or `StreamLayerHandle` (returned by `add_stream_layer()`, a plain object rather than a `str`). Exceptions include analytical helpers like `add_viewshed()` (which returns a result dictionary), style-switching basemaps (for example `GoogleMapsMap.add_basemap("satellite")`, `MapboxMap.add_basemap("mapbox://...")`, and `GeoLibreMap.add_basemap("...style.json")` return `None`, while built-in style switches on `ArcGISMap`, `AzureMapsMap`, and `RustGISMap` and registration-only `EChartsMap.add_svg_map()` calls without `values` return a plain `str`), and control-adding methods such as `add_control_grid()` (which return `None`).

Because `LayerHandle`, `VideoLayerHandle`, and `AnimationHandle` subclass `str`, they compare equal to their string layer ID, serialize cleanly to JSON, and work anywhere a plain `layer_id` string is accepted, while enabling fluent chaining and live metadata inspection:

```python
from anymap_ts import MapLibreMap

m = MapLibreMap(center=[-122.4, 37.8], zoom=10)
base = m.add_basemap("CartoDB.Positron")
parcels = (
    m.add_vector(gdf, name="parcels", color="value", colormap="viridis", hover=True)
    .set_opacity(0.75)
    .show()
)

print(parcels == "parcels")  # True (str subclass)
print(parcels.exists)        # True
print(parcels.config)        # {'id': 'parcels', 'type': 'fill', 'opacity': 0.75, ...}

# Zoom lazily to the layer extent (even when added with fit_bounds=False)
parcels.zoom_to(padding=40)

# Reorder, filter, or remove directly from the handle
parcels.set_filter([">", ["get", "value"], 100])
parcels.move_before("labels")
parcels.remove()
print(parcels.exists)        # False
```

You can also inspect or retrieve handles at any time via `m.layers` and `m.layer(layer_id)`:

```python
for lid, handle in m.layers.items():
    print(lid, handle.config)

m.layer("parcels").hide()
```

### Specialized Handles

- **`VideoLayerHandle`** (MapLibre, Mapbox, Leaflet; `str` subclass): adds `.play()`, `.pause()`, and `.seek(seconds)` on top of `LayerHandle`.
- **`AnimationHandle`** (MapLibre, Mapbox; `str` subclass): adds `.pause()`, `.resume()`, `.set_speed(multiplier)`, and `.stop()` for animated route markers.
- **`StreamLayerHandle`** (MapLibre; plain class, not a `str`): provides `.push(record)`, `.stream_async(...)`, `.clear()`, `.to_feature_collection()`, `.trails_feature_collection()`, `.show()`, `.hide()`, `.set_opacity()`, and `.remove()` for real-time streaming layers.

### Unified Layer Removal

`m.remove_layer(layer_id)` and `handle.remove()` automatically dispatch to the right backend remover (vector layers, rasters, markers, DeckGL overlays, Cesium imagery/entities/3D tilesets, KeplerGL datasets vs. visualization layers, and Potree point clouds, annotations, or clip boxes) without requiring you to remember specialized removal methods.

## Bound Accessor Namespaces

Instead of searching dozens of flat methods on a map widget, related operations are grouped under bound namespace properties (`m.controls`, `m.deck`, `m.draw`, `m.lidar`, `m.animation`). All flat methods remain supported for backwards compatibility.

```python
from anymap_ts import DeckGLMap, MapboxMap

# Mapbox / MapLibre: full namespace suite
m = MapboxMap(center=[-122.4, 37.8], zoom=11)
m.controls.add("navigation")
m.controls.add_layer_control(collapsed=False)
m.deck.add_scatterplot(data=points, name="pts", get_radius=80)
m.draw.enable()
anim = m.animation.along_route(route_geojson, animation_id="trip", duration=20000)
m.animation.set_speed(anim, 2.0)

# Standalone DeckGL: controls + extended deck namespace
d = DeckGLMap(center=[-122.4, 37.8], zoom=10)
d.controls.add_layer_control()
h = d.deck.add_heatmap(data=points, name="density", colormap="viridis")
d.deck.update(h, opacity=0.6)
```

### Namespace Availability by Backend

| Backend | `controls` | `deck` | `draw` | `lidar` | `animation` |
|---|---|---|---|---|---|
| `MapLibreMap` | Yes (`ControlsNamespace`) | Yes (`DeckNamespace`) | Yes (`DrawNamespace`) | Yes (`LidarNamespace`) | Yes (`AnimationNamespace`) |
| `MapboxMap` | Yes (`MapboxControlsNamespace`) | Yes (`DeckNamespace`) | Yes (`DrawNamespace`) | Yes (`LidarNamespace`) | Yes (`AnimationNamespace`) |
| `DeckGLMap` | Yes (`DeckGLControlsNamespace`) | Yes (`DeckGLNamespace`) | No | No | No |
| `LeafletMap` | Yes (`LeafletControlsNamespace`) | No | Yes (`LeafletDrawNamespace`) | No | No |
| `OpenLayersMap` | Yes (`OpenLayersControlsNamespace`) | No | Yes (`OpenLayersDrawNamespace`) | No | No |
| `CesiumMap` | Yes (`SimpleControlsNamespace`) | No | No | No | No |
| `GoogleMapsMap` | Yes (`SimpleControlsNamespace`) | No | No | No | No |
| `ArcGISMap` | Yes (`ArcGISControlsNamespace`) | No | No | No | No |
| `D3GeoMap` | Yes (`SimpleControlsNamespace`) | No | No | No | No |
| `GlobeGLMap` | Yes (`LegendControlsNamespace`) | No | No | No | No |
| `AzureMapsMap` | Yes (`AzureControlsNamespace`) | No | No | No | No |
| `EChartsMap` | Yes (`EChartsControlsNamespace`) | No | No | No | No |
| `KeplerGLMap`, `PotreeViewer`, `GeoLibreMap`, `RustGISMap` | Built-in app UI | No | No | No | No |

## Declarative Vector Styling & Interactivity

On `MapLibreMap` and `MapboxMap`, `add_vector()` and `add_geojson()` accept declarative styling and interactivity shorthands alongside raw paint dicts or `explore.Layer` / `Encoding` objects:

```python
from anymap_ts import Encoding, Layer, MapboxMap

m = MapboxMap(center=[-98.5, 39.8], zoom=4)

# Shorthand styling + interactivity in one call
m.add_vector(
    states_gdf,
    name="states",
    color="population",
    colormap="plasma",
    classification="equal_interval",
    k=5,
    opacity=0.8,
    legend=True,
    legend_title="Population",
    tooltip=["name", "population"],
    popup="<b>{name}</b>: {population}",
    hover=True,
    before_id="waterway-label",
)

# Or pass a declarative Layer + Encoding directly (also supported on DeckGL, Leaflet, OpenLayers)
layer = Layer(
    data=states_gdf,
    name="pop-layer",
    encoding=Encoding(color="population", cmap="viridis", scheme="quantiles", k=5, opacity=0.75),
    tooltip=["name", "population"],
)
m.add_vector(layer)
```

On `DeckGLMap`, `add_vector(Layer(...))` also forwards 3D geometry encodings (`extruded`, `elevation`, and `size`) into `extruded`, `get_elevation`, and `get_point_radius` while preserving explicit keyword arguments as overrides.

## Typed Option Dataclasses

High-arity raster and control grid APIs accept reusable typed dataclasses from `anymap_ts.options`:

```python
from anymap_ts import ControlGridOptions, Map, RasterRenderOptions

m = Map(center=[-122.4, 37.8], zoom=10)

cog_opts = RasterRenderOptions(
    indexes=[1],
    colormap="terrain",
    vmin=0,
    vmax=3000,
    opacity=0.85,
)
m.add_cog_layer("https://example.com/dem.tif", name="dem", options=cog_opts)

grid_opts = ControlGridOptions(
    default_controls=["north", "fullscreen", "globe"],
    collapsed=False,
    rows=1,
    gap=4,
)
m.controls.add_grid(position="top-right", options=grid_opts)
```

Explicit keyword arguments always override fields on `options` when both are provided.

## Standardized Parameters & Opacity Policy

Across the sixteen backends, canonical parameter names are standardized while legacy aliases remain accepted on the APIs that support them. Most methods raise `ValueError` when conflicting canonical and legacy aliases are both passed, while a few APIs give the canonical parameter precedence (for example, `CesiumMap.add_geojson` prefers `fit_bounds` over `fly_to`, and `MapLibreMap.add_choropleth` prefers `opacity` over `fill_opacity`):

| Canonical Parameter | Legacy Aliases (Scoped by API) |
|---|---|
| `name` | `layer_id`, `marker_id`, `legend_id`, `colorbar_id`, `annotation_id`, `box_id`, `label` |
| `colormap` | `cmap` (choropleths/colorbars), `gradient` (Potree point clouds; note Leaflet heatmap `gradient` takes a `{stop: color}` dict), `ramp` (RustGIS heatmaps) |
| `opacity` | `alpha` (Cesium imagery), `fill_opacity` (choropleth layers; note `GoogleMapsMap.add_polygon()` accepts `opacity` and `fill_opacity` separately) |
| `fit_bounds` | `fly_to` (Cesium GeoJSON) |
| `bounds` | `coordinates` (GL image/video layers) |

**Opacity behavior:**

- Most `add_*` methods with explicit opacity validation check `[0.0, 1.0]` at creation time and raise `ValueError` for out-of-range values (a few backwards-compatible or passthrough methods, such as `RustGISMap.add_tile_layer()` and `DeckGLMap.add_tile_layer()`, clamp or forward values directly).
- `set_opacity()` on GL backends (`MapLibreMap`, `MapboxMap`) validates `[0.0, 1.0]`, while non-GL map backends (`CesiumMap`, `LeafletMap`, `OpenLayersMap`, `DeckGLMap`, `GoogleMapsMap`, `ArcGISMap`, `AzureMapsMap`, `D3GeoMap`, `EChartsMap`, `GeoLibreMap`, `RustGISMap`) clamp dynamic updates to `[0.0, 1.0]` for backwards compatibility (`PotreeViewer.set_opacity()` forwards the value unchanged).

## Async RPC Queries (MapLibre & Mapbox)

Both `MapLibreMap` and `MapboxMap` provide non-blocking `*_async()` RPC methods for Jupyter top-level `await` or `asyncio` scripts, avoiding deprecated blocking `time.sleep()` round-trips:

```python
# Works identically on MapLibreMap and MapboxMap
rendered = await m.query_rendered_features_async(layers=["parcels"])
source_feats = await m.query_source_features_async("parcels")
visible_fc = await m.get_visible_features_async(layers=["parcels"])
layer_fc = await m.to_geojson_async("parcels")
drawn_fc = await m.get_draw_data_async()
```
