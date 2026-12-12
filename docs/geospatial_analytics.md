# Geospatial Analytics, Cartography, OGC & 3D

`anymap-ts` includes Python-side cartographic styling helpers, spatial analysis functions, OGC/enterprise GIS protocol clients, a unified spatiotemporal timeline controller, and 3D Gaussian Splatting for MapLibre.

## Thematic Cartography (`anymap_ts.styling`)

Generate publication-ready paint specifications, data classifications, and legend items from any supported vector dataset:

- **Classification methods** (`compute_breaks`): `quantile`, `equal_interval`, `natural_breaks`, `fisher_jenks`, and `headtail_breaks`
- **Choropleth paint** (`choropleth_paint`): builds MapLibre/Mapbox `step` expressions with automatic legend items
- **Proportional symbols** (`proportional_symbol_style`): scales circle radii continuously between `min_radius` and `max_radius`
- **Bivariate choropleths** (`bivariate_choropleth`): 3x3 bivariate palettes (`teal_rose`, `blue_orange`, `purple_green`)
- **Dot-density maps** (`dot_density_features`): deterministic seeded dot sampling inside polygon geometries

```python
from anymap_ts import Map
from anymap_ts.styling import bivariate_choropleth, dot_density_features

styled_fc, paint, legend = bivariate_choropleth(
    tracts_gdf,
    col_x="median_income",
    col_y="transit_access",
    palette="teal_rose",
)

m = Map(center=[-122.4, 37.8], zoom=11)
m.add_basemap("CartoDB.Positron")
m.add_geojson(styled_fc, name="bivariate", layer_type="fill", paint=paint)
m.add_legend(title="Income vs. Transit", items=legend)
m
```

## Spatial Analysis (`anymap_ts.analysis`)

Run common GIS operations in Python and add the results directly to any backend:

| Function | Description |
|---|---|
| `buffer_features(data, distance_m)` | Metric buffer using automatic local UTM projection |
| `clip_features(data, mask)` | Clip vector features to a polygon mask or `[west, south, east, north]` bbox |
| `spatial_join(left, right, predicate="intersects")` | Spatial join returning GeoJSON |
| `compute_elevation_profile(coords, elevation_fn, num_samples=50)` | Distance-elevation profile with total gain and loss |
| `viewshed_analysis(lng, lat, height, elevation_fn, radius_m=2000)` | Radial line-of-sight visibility grid as GeoJSON |
| `inspect_raster_point(source, lng, lat)` | Point pixel sampling on `xarray.DataArray` or `rasterio` files (auto-reprojects WGS84 to raster CRS) |

```python
from anymap_ts.analysis import buffer_features, compute_elevation_profile

buffered = buffer_features(points_geojson, distance_m=500)
m.add_geojson(buffered, name="500m-buffer", layer_type="fill")

profile = compute_elevation_profile(
    [[-122.45, 37.76], [-122.42, 37.78]],
    elevation_fn=lambda lng, lat: 100.0 + (lat - 37.75) * 2000.0,
    num_samples=25,
)
print(f"Distance: {profile['total_distance_m']:.0f} m, Gain: {profile['total_gain']:.1f} m")
```

## OGC & Enterprise GIS Protocols (`anymap_ts.ogc`)

All `MapWidget` subclasses inherit convenience methods for standard geospatial web services:

```python
from anymap_ts import Map

m = Map(center=[-122.42, 37.78], zoom=14)
m.add_basemap("CartoDB.Positron")

# OGC API Features
m.add_ogc_features(
    "https://demo.pygeoapi.io/master",
    collection="lakes",
    bbox=[-125, 35, -120, 40],
    limit=50,
    name="ogc-lakes",
)

# OGC API Tiles
m.add_ogc_tiles("https://tiles.example.com", collection="ortho", name="ogc-tiles")

# WFS GetFeature (GeoJSON)
m.add_wfs_layer("https://wfs.example.com/ows", type_name="ns:roads", name="wfs-roads")

# ArcGIS REST MapServer tiles or FeatureServer query
m.add_arcgis_layer(
    "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer",
    name="esri-imagery",
)

# OpenStreetMap Overpass API
m.add_overpass_layer(
    tags={"amenity": "cafe"},
    bbox=[-122.45, 37.75, -122.40, 37.80],
    name="sf-cafes",
)

# Overture Maps PMTiles (buildings, places, transportation, base, divisions, addresses)
m.add_overture_layer(theme="buildings", name="overture-buildings")
m
```

## Unified Spatiotemporal Timeline & GIF Export (`anymap_ts.timeline`)

Attach a single accessible playback bar across MapLibre, Mapbox, Leaflet, OpenLayers, DeckGL, and Cesium with `add_time_control()`:

- `mode="filter"`: updates MapLibre/Mapbox layer filter `["==", ["get", time_property], value]`
- `mode="opacity"`: fades a sequence of per-step layer IDs
- `mode="cesium_clock"`: updates the Cesium viewer clock timestamp
- `mode="trips"`: advances DeckGL `TripsLayer` `currentTime`
- `mode="callback"`: invokes a Python `on_step(index, value)` hook

```python
from anymap_ts import Map
from anymap_ts.timeline import export_animation

m = Map(center=[-122.4, 37.8], zoom=10)
ctrl = m.add_time_control(
    steps=[2020, 2021, 2022, 2023],
    target_layer="events",
    time_property="year",
    interval_ms=700,
    on_step=lambda idx, year: print(f"Active year: {year}"),
)

# Programmatic playback control
ctrl.next_step()
ctrl.set_step(3)

# Stitch exported PNG frames into an animated GIF (requires Pillow)
export_animation(["frame_0.png", "frame_1.png", "frame_2.png"], "timeline.gif", fps=4.0)
```

## 3D Gaussian Splatting (`MapLibreMap.add_gaussian_splat`)

Render standard `.splat` 3D Gaussian Splatting scenes directly inside a MapLibre 3D map canvas via a custom Three.js WebGL layer:

```python
from anymap_ts import Map

m = Map(center=[-122.4194, 37.7749], zoom=17, pitch=60, bearing=-20)
m.add_basemap("CartoDB.Positron")
m.add_gaussian_splat(
    url="https://example.com/scene.splat",
    lng=-122.4194,
    lat=37.7749,
    altitude=0.0,
    scale=1.0,
    name="building-splat",
)
m
```
