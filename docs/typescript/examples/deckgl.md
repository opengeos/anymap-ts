# DeckGL

DeckGL provides standalone GPU-accelerated WebGL visualization powered directly by `@deck.gl/core`, with native `TileLayer` basemaps, 30+ layer types, 3D views (`MapView`, `GlobeView`, `OrbitView`), lighting effects, interactive hover tooltips, and built-in navigation and layer controls (no MapLibre or Mapbox dependency).

## Python Example

```python
from anymap_ts import DeckGLMap
import random

# Create standalone DeckGL map with native TileLayer dark basemap
m = DeckGLMap(center=[-122.4, 37.8], zoom=10, pitch=35)
m.add_basemap("CartoDB.DarkMatter")

# Generate sample data
points = [
    {
        "coordinates": [
            -122.4 + random.uniform(-0.2, 0.2),
            37.8 + random.uniform(-0.2, 0.2),
        ],
        "value": random.randint(1, 100),
    }
    for _ in range(1000)
]

# Add scatterplot and 3D hexagon layers
m.add_scatterplot_layer(
    data=points, name="scatterplot", get_radius=100, get_fill_color=[255, 140, 0, 200]
)
m.add_hexagon_layer(
    data=points, name="hexagons", radius=500, elevation_scale=10, extruded=True
)
m.add_layer_control()
m
```

## TypeScript Implementation

The `DeckGLRenderer` extends `BaseMapRenderer<Deck<View>>` directly and mounts a standalone `Deck` instance from `@deck.gl/core`:

```typescript
import { Deck, MapView, LightingEffect, AmbientLight, DirectionalLight } from '@deck.gl/core';
import { TileLayer } from '@deck.gl/geo-layers';
import { BitmapLayer, ScatterplotLayer } from '@deck.gl/layers';
import { BaseMapRenderer } from '../core/BaseMapRenderer';

export class DeckGLRenderer extends BaseMapRenderer<Deck<View>> {
  protected createMap(): Deck<View> {
    return new Deck({
      parent: this.canvasHost!,
      width: '100%',
      height: '100%',
      views: new MapView({ id: 'map', repeat: true }),
      viewState: this.buildDeckViewState(),
      controller: true,
      layers: [],
      effects: [this.lightingEffect],
    });
  }
}
```

## Available Layers

| Layer | Description |
|-------|-------------|
| `ScatterplotLayer` | Render points as circles |
| `ArcLayer` | Render arcs between source and target positions |
| `LineLayer` | Render straight line segments |
| `PathLayer` | Render paths/polylines |
| `PolygonLayer` / `SolidPolygonLayer` | Render filled and/or extruded polygons |
| `HexagonLayer` | Aggregate points into 3D hexagonal bins |
| `HeatmapLayer` | Render density heatmap |
| `GridLayer` / `GridCellLayer` | Rectangular grid aggregation |
| `ScreenGridLayer` | Screen-space grid aggregation |
| `ContourLayer` | Isoline / isoband contour aggregation |
| `IconLayer` | Render custom marker icons |
| `TextLayer` | Render text labels |
| `GeoJsonLayer` | Render GeoJSON features (2D & 3D extruded) |
| `PointCloudLayer` | Render 3D point clouds |
| `TripsLayer` | Animated trajectory paths |
| `BitmapLayer` / `TileLayer` / `MVTLayer` / `WMSLayer` | Raster & vector tile layers |
| `TerrainLayer` / `Tile3DLayer` | 3D terrain and 3D Tiles |
| `H3HexagonLayer` / `H3ClusterLayer` / `S2Layer` / `QuadkeyLayer` / `GeohashLayer` | Spatial index layers |
| `SimpleMeshLayer` / `ScenegraphLayer` | 3D OBJ/glTF/GLB mesh rendering |
| `COGLayer` | GPU-accelerated Cloud Optimized GeoTIFF rendering |

## Source Files

- **Renderer**: `src/deckgl/DeckGLRenderer.ts`
- **Layer Factory**: `src/deckgl/DeckGLLayerFactory.ts`
- **UI Controls**: `src/deckgl/DeckGLUI.ts`
- **Styles**: `src/deckgl/styles.css`
- **Types**: `src/types/deckgl.ts`
