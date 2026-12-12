# AzureMapsMap (Microsoft Azure Maps Web SDK v3)

`AzureMapsMap` wraps the [Microsoft Azure Maps Web SDK v3](https://learn.microsoft.com/en-us/azure/azure-maps/about-azure-maps) loaded dynamically at runtime from `atlas.microsoft.com` (zero proprietary Microsoft SDK code is bundled into `anymap-ts`).

## Key Capabilities

- **Azure Basemap Styles**: Supports `road`, `road_shaded_relief`, `grayscale_light`, `grayscale_dark`, `night`, `satellite`, `satellite_road_labels`, `high_contrast_dark`, `high_contrast_light`, `blank`, and `blank_accessible`.
- **Custom XYZ Overlays**: Overlay OpenStreetMap or any custom XYZ tile server via `add_basemap("OpenStreetMap")` or `add_tile_layer(...)`.
- **Enterprise Overlays**: Enable live traffic flow and incidents via `set_traffic()` and weather radar/infrared tiles via `add_weather()`.
- **Vector & GPU Layers**: `add_geojson()` / `add_vector()` (polygons, lines, bubbles, click popups), `add_heatmap()`, `add_marker()`, 3D camera pitch/bearing, and native Azure controls (`zoom`, `compass`, `pitch`, `style`, `scale`, `fullscreen`).

## Authentication & Security

Microsoft Azure Maps Web SDK v3 requires an Azure Maps subscription key. Set the `AZURE_MAPS_KEY` environment variable or pass `subscription_key="..."`:

```bash
export AZURE_MAPS_KEY="your-azure-maps-subscription-key"
```

- `to_html()` redacts `subscription_key` and URL query secrets by default (`include_api_key=False`).
- `to_dict()` never writes `subscription_key` into serialized specs.
- Because `subscription_key` is synced to the browser widget state for live rendering, restrict keys in Azure Portal and clear notebook widget state before committing `.ipynb` files.

## Quick Example

```python
from anymap_ts import AzureMapsMap

# Requires AZURE_MAPS_KEY environment variable (or pass subscription_key="...")
m = AzureMapsMap(center=[-122.3321, 47.6062], zoom=11, pitch=35, style="road")
m.set_traffic(incidents=True, flow="relative")
m.add_marker(-122.3321, 47.6062, title="Seattle", popup="Azure Maps Web SDK v3")
m.add_control("zoom", position="top-left")
m.add_control("compass", position="top-left")
m.add_layer_control(position="top-right")
m
```

## API Reference

::: anymap_ts.azuremaps.AzureMapsMap
