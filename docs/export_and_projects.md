# Export, Declarative Projects & Linked Multi-Map Views

## Static Cartographic Export (PNG / JPEG / WEBP / PDF)

Every `MapWidget` subclass supports `to_image()` and `to_pdf()` powered by headless Chromium (`playwright` Python package or `playwright` CLI), with optional publication-ready cartographic overlays:

```python
from anymap_ts import Map

m = Map(center=[-122.4194, 37.7749], zoom=12)
m.add_basemap("CartoDB.Positron")

# High-resolution PNG with print overlays
m.to_image(
    "san_francisco.png",
    width=1280,
    height=720,
    dpi=300,
    title="San Francisco Bay Area",
    subtitle="2026 Transit Accessibility",
    legend_title="Index",
    legend_items=[
        {"label": "High", "color": "#16a34a"},
        {"label": "Medium", "color": "#eab308"},
        {"label": "Low", "color": "#dc2626"},
    ],
    north_arrow=True,
    scale_bar=True,
    attribution="OpenStreetMap contributors",
)

# Publication-ready PDF
m.to_pdf(
    "san_francisco.pdf",
    width=1280,
    height=720,
    title="San Francisco Bay Area",
    north_arrow=True,
    scale_bar=True,
)
```

Install export dependencies with:

```bash
pip install "anymap-ts[export]"
playwright install chromium
```

## Declarative Project Serialization (`to_dict`, `from_dict`, `save`, `load`)

Serialize any map widget into a versioned JSON or YAML specification (`schema_version == "1.0"`) and reconstruct the matching backend later:

```python
from anymap_ts import Map, MapWidget

m = Map(center=[-122.4, 37.8], zoom=11)
m.add_basemap("OpenStreetMap")
m.add_marker(-122.4, 37.8, popup="San Francisco")

# Save to JSON (or .yaml / .yml when PyYAML is installed)
m.save("project.json")

# Reconstruct automatically using the backend recorded in the spec
restored = MapWidget.load("project.json")
```

### Security & Credential Redaction

- `to_dict()` and `save()` automatically redact sensitive credentials including GeoAgent `apiKeys`, Earth Engine access tokens, and API keys embedded in tile or style URLs (`?key=...`).
- Project files should be treated as trusted input. `from_dict()` and `load()` refuse arbitrary code-loading replay calls (`loadPlugin`, `addScript`, `evalScript`) by default; pass `allow_plugins=True` only for trusted project files.

### Exporting to GeoLibre Projects

Convert any map widget's current view and layers into a `.geolibre.json` project dictionary:

```python
project = m.to_geolibre_project(name="Bay Area Study")
```

## Linked Multi-Map Synchronization & `GridMap`

Synchronize camera center, zoom, bearing, and pitch across any combination of backends (for example `MapLibreMap`, `LeafletMap`, `OpenLayersMap`, `DeckGLMap`, `CesiumMap`, and `KeplerGLMap`):

```python
from anymap_ts import GridMap, LeafletMap, Map, link_maps

m_gl = Map(center=[-122.4, 37.8], zoom=11)
m_gl.add_basemap("CartoDB.Positron")

m_leaf = LeafletMap(center=[-122.4, 37.8], zoom=11)
m_leaf.add_basemap("OpenStreetMap")

# Link cameras bidirectionally
controller = link_maps([m_gl, m_leaf])

# Display side by side in a responsive grid (and export as one standalone HTML page)
grid = GridMap([m_gl, m_leaf], cols=2, sync=True)
grid.to_html("comparison.html", title="MapLibre vs Leaflet")
grid
```

Use `controller.unlink()` to pause synchronization and `controller.relink()` to resume it.

## Replay Compaction & Local Static Asset Server

- **Replay compaction**: pass `auto_compact=True` when constructing a widget (or call `m.compact_js_calls()`) to prune calls for removed layers and coalesce repeated `setOpacity`, `setVisibility`, `setFilter`, and `setPaintProperty` calls before saving or exporting HTML.
- **Local static asset server**: in local Jupyter sessions, call `enable_local_static_server()` from `anymap_ts.static_server` to serve `anymap_ts/static/` over loopback HTTP (`127.0.0.1`), reducing initial widget WebSocket payloads from ~18 MB to ~1 KB.
