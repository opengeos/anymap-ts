# Next-Gen 3D GIS, Anisotropic Gaussian Splatting & Reactive Brushing

## Anisotropic 3D Gaussian Splatting (`.splat`, `.ply`, `.spz`)

`MapLibreMap.add_gaussian_splat()` supports standard `.splat`, binary/ASCII `.ply`, and gzip-compressed `.spz` Gaussian Splat clouds. The renderer computes per-splat anisotropic screen-space covariance ellipses from 3D scales and unit quaternions and sorts splats back-to-front along the view direction for smooth alpha compositing.

## Solar Lighting, 3D Viewsheds, Measurements & Indoor Floor Switcher

- `solar_position(lat, lng, dt)` computes astronomical solar azimuth and altitude angles.
- `m.set_sun_position()` and `m.add_sun_control()` drive live directional 3D lighting on MapLibre.
- `compute_viewshed(elevations, bounds, observer_lng, observer_lat, observer_height=2.0)` runs 3D line-of-sight visibility analysis over a DEM grid (with optional Earth curvature/refraction drop), and `MapLibreMap.add_viewshed()` / `CesiumMap.add_viewshed()` render the visible terrain directly on the map.
- `measure_3d_distance(p1, p2)` computes horizontal, vertical, 3D slant distance, and slope angle.
- `estimate_cut_fill_volume(elevations, reference_elevation, cell_size)` estimates cut/fill earthwork volumes.
- `m.add_indoor_control(floors=[3, 2, 1], target_layers=["rooms"], floor_property="level")` adds an interactive floor switcher.

## Universal Reactive Brushing & Spatial Selection

- `m.add_selection_control()` adds Box and Lasso selection tools across MapLibre, Mapbox, DeckGL, Leaflet, and OpenLayers that write matching features into `selected_features`.
- All renderers (MapLibre, Mapbox, DeckGL, Leaflet, OpenLayers, Cesium) synchronize `viewport_bounds` alongside `hovered_feature` and `selected_features`.
- `link_brushing([map1, map2, chart_widget], sync_viewport=True)` synchronizes `hovered_feature`, `selected_features`, and `viewport_bounds` bidirectionally across any mix of `MapWidget` subclasses and external `anywidget` / `traitlets` charts.
