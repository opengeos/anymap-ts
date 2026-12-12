# Potree

Potree is a WebGL-based point cloud viewer for large-scale LiDAR datasets.
In `anymap-ts`, Potree is bundled directly with `potree-core` and Three.js
(no external CDN script required) and supports both Potree 1.x (`cloud.js`)
and Potree 2.0 (`metadata.json`) point clouds.

## Python Example

```python
from anymap_ts import PotreeViewer

viewer = PotreeViewer(
    point_budget=1_000_000,
    point_size=1.0,
    background="#1a1a2e",
    edl_enabled=True,
    show_controls=True,
)

# Load a remote or local Potree 1.x (cloud.js) or 2.0 (metadata.json) point cloud
viewer.load_point_cloud(
    "https://potree.github.io/potree/pointclouds/lion_takanawa/cloud.js",
    name="lion",
    point_size_type="adaptive",
    shape="circle",
)

# Local Potree directories or metadata files are served automatically on 127.0.0.1
# (requires the browser to run on the same machine as the Python kernel):
# viewer.load_local_point_cloud("/path/to/pointcloud_dir")

# Adjust visualization settings
viewer.set_point_budget(2_000_000)
viewer.set_point_size(1.5)
viewer.set_point_color_type("elevation")
viewer.set_gradient("viridis")
viewer.set_edl(enabled=True, radius=1.8, strength=0.5)

# Camera controls (Z-up world coordinates)
viewer.set_camera_view("isometric")
viewer.fly_to_point_cloud("lion")

# Add 3D annotation
viewer.add_annotation(
    position=(0.8, -0.6, 5.5),
    title="Lion Head",
    description="Detail view of the Takanawa lion statue.",
)

# Add a clipping box
viewer.add_clip_box(center=(0.8, -0.6, 4.8), size=(3.0, 3.0, 4.0), mode="include")

viewer
```

## TypeScript Architecture

The Potree frontend is organized into three focused modules under `src/potree/`:

- **`PotreeViewerWidget`** (`src/potree/PotreeViewerWidget.ts`): Manages the Three.js Z-up `Scene`, `PerspectiveCamera` (`camera.up.set(0, 0, 1)`), `OrbitControls`, `Potree` octree manager, `PotreeRenderer` (with multi-pass Eye Dome Lighting), material styling, 3D annotations, clip boxes, and GPU point picking (`Potree.pick`).
- **`PotreeRequestManager`** (`src/potree/PotreeRequestManager.ts`): Custom `RequestManager` for `potree-core` that preserves query strings across node fetches, strips invalid `content-type` headers on Potree 2.0 `GET` Range requests, caches and slices full responses when a server ignores `Range` headers, and circuit-breaks permanent HTTP failures.
- **`PotreeUI`** (`src/potree/PotreeUI.ts`): Self-contained overlay toolbar (camera presets and controls toggle), collapsible settings drawer (point budget, size, shape, color mode, gradient, EDL, background, cloud visibility), bottom-left stats/coordinate HUD, loading indicator, error banner, and 3D annotation layer.

## Supported Color Modes & Gradients

- **Color modes**: `rgb`, `elevation` (`height`), `intensity`, `intensity_gradient`, `classification`, `normal`, `lod`, `depth`, `color` (solid hex color), `return_number`, `source`, `phong`, `rgb_height`, `composite`.
- **Gradients**: `spectral`, `viridis`, `plasma`, `inferno`, `rainbow`, `yellow_green`, `grayscale`.

## Source Files

- **Widget Entry**: `src/potree/index.ts`
- **Viewer Widget**: `src/potree/PotreeViewerWidget.ts`
- **Request Manager**: `src/potree/PotreeRequestManager.ts`
- **Overlay UI**: `src/potree/PotreeUI.ts`
- **Types**: `src/types/potree.ts`
- **Python Widget**: `anymap_ts/potree.py`
- **Live Example**: `examples/potree/`

See also: [Python notebook example](../../potree/potree.md)
