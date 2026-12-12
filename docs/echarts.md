# EChartsMap (`echarts`)

`EChartsMap` wraps [Apache ECharts](https://echarts.apache.org/) (using a tree-shaken `echarts/core` bundle) for offline thematic cartography, interactive `visualMap` choropleths, animated flow lines, pulsing `effectScatter` hubs, geographic heatmaps, and custom non-geographic SVG floorplans or diagrams.

## Key Capabilities

- **Zero API keys, 100% offline**: Self-contained tree-shaken bundle (~740 KB minified) supporting both `canvas` and `svg` renderers.
- **Interactive Choropleths**: Auto-registers GeoJSON FeatureCollections or GeoDataFrames and pairs them with draggable `visualMap` color sliders.
- **Animated Flows & Pulsing Hubs**: Built-in `add_flow_lines()` particle trails and `add_effect_scatter()` ripple points synchronized on a shared pan/zoom `geo` coordinate system.
- **Custom SVG Maps**: `add_svg_map()` turns any SVG floorplan, stadium seating chart, or diagram with named elements into a live interactive choropleth.
- **Power-User Escape Hatch**: `set_option()` merges or replaces raw ECharts configuration directly.

## Quick Example

```python
from anymap_ts import EChartsMap

m = EChartsMap(theme="dark", title="Global Network Flows", height="600px")
m.add_choropleth(world_geojson, value_column="gdp", name="GDP", cmap="teal")
m.add_flow_lines(
    [
        {"from": [-74.01, 40.71], "to": [-0.13, 51.51], "fromName": "NYC", "toName": "London"},
        {"from": [-0.13, 51.51], "to": [139.65, 35.68], "fromName": "London", "toName": "Tokyo"},
    ],
    name="Routes",
    color="#38bdf8",
)
m.add_effect_scatter(
    [
        {"name": "New York", "lng": -74.01, "lat": 40.71, "value": 95},
        {"name": "London", "lng": -0.13, "lat": 51.51, "value": 90},
        {"name": "Tokyo", "lng": 139.65, "lat": 35.68, "value": 88},
    ],
    name="Hubs",
)
m.add_layer_control()
m
```

## API Reference

::: anymap_ts.echarts.EChartsMap
