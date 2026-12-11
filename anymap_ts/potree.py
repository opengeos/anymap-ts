"""Potree point cloud viewer widget implementation.

Uses potree-core (npm) + Three.js for bundled point cloud rendering.
Supports Potree 1.x (cloud.js) and Potree 2.0 (metadata.json) formats
with Eye Dome Lighting (EDL), multiple color modes, 3D annotations,
clipping boxes, point picking, and an interactive overlay control panel.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import traitlets

from .base import MapWidget

# Path to bundled static assets
STATIC_DIR = Path(__file__).parent / "static"


class PotreeViewer(MapWidget):
    """Interactive point cloud viewer using Potree.

    Potree is a WebGL-based point cloud renderer for large-scale LiDAR
    datasets. This class provides a Python interface for loading and
    visualizing Potree 1.x (``cloud.js``) and Potree 2.0 (``metadata.json``)
    point clouds using potree-core + Three.js (bundled).

    Example:
        >>> from anymap_ts import PotreeViewer
        >>> viewer = PotreeViewer()
        >>> viewer.load_point_cloud("https://potree.github.io/potree/pointclouds/lion_takanawa/cloud.js")
        >>> viewer
    """

    # ESM module for frontend
    _esm = STATIC_DIR / "potree.js"

    # Potree-specific traits
    point_budget = traitlets.Int(1000000).tag(sync=True)
    point_size = traitlets.Float(1.0).tag(sync=True)
    fov = traitlets.Float(60.0).tag(sync=True)
    background = traitlets.Unicode("#000000").tag(sync=True)
    show_controls = traitlets.Bool(True).tag(sync=True)

    # EDL (Eye Dome Lighting) settings
    edl_enabled = traitlets.Bool(True).tag(sync=True)
    edl_radius = traitlets.Float(1.4).tag(sync=True)
    edl_strength = traitlets.Float(0.4).tag(sync=True)

    # Point clouds, annotations, and clipping
    point_clouds = traitlets.Dict({}).tag(sync=True)
    annotations = traitlets.Dict({}).tag(sync=True)
    clip_boxes = traitlets.List([]).tag(sync=True)
    clip_mode = traitlets.Unicode("disabled").tag(sync=True)

    # Camera (native Potree Z-up coordinates)
    camera_position = traitlets.List([0, 0, 100]).tag(sync=True)
    camera_target = traitlets.List([0, 0, 0]).tag(sync=True)

    def __init__(
        self,
        width: str = "100%",
        height: str = "600px",
        point_budget: int = 1000000,
        point_size: float = 1.0,
        fov: float = 60.0,
        background: str = "#000000",
        edl_enabled: bool = True,
        edl_radius: float = 1.4,
        edl_strength: float = 0.4,
        show_controls: bool = True,
        **kwargs,
    ):
        """Initialize a Potree viewer.

        Args:
            width: Widget width as CSS string.
            height: Widget height as CSS string.
            point_budget: Maximum number of points to render.
            point_size: Default point size.
            fov: Field of view in degrees.
            background: Background color (hex string).
            edl_enabled: Enable Eye Dome Lighting.
            edl_radius: Eye Dome Lighting neighborhood radius.
            edl_strength: Eye Dome Lighting shading strength.
            show_controls: Show the built-in toolbar, controls drawer, and HUD.
            **kwargs: Additional widget arguments.
        """
        # Potree uses 3D Z-up coordinates rather than 2D map center/zoom
        super().__init__(
            center=[0, 0],
            zoom=1,
            width=width,
            height=height,
            point_budget=point_budget,
            point_size=point_size,
            fov=fov,
            background=background,
            edl_enabled=edl_enabled,
            edl_radius=edl_radius,
            edl_strength=edl_strength,
            show_controls=show_controls,
            **kwargs,
        )
        self.point_clouds = {}
        self.annotations = {}
        self.clip_boxes = []

    # -------------------------------------------------------------------------
    # Point Cloud Methods
    # -------------------------------------------------------------------------

    def load_point_cloud(
        self,
        url: str,
        name: Optional[str] = None,
        visible: bool = True,
        point_size: Optional[float] = None,
        point_size_type: str = "adaptive",
        shape: str = "circle",
        color: Optional[str] = None,
        point_color_type: Optional[str] = None,
        gradient: Optional[str] = None,
        elevation_range: Optional[Tuple[float, float]] = None,
        opacity: Optional[float] = None,
        fit_to_screen: bool = True,
        **kwargs,
    ) -> str:
        """Load a Potree 1.x (``cloud.js``) or Potree 2.0 (``metadata.json``) point cloud.

        Args:
            url: URL to point cloud metadata (``cloud.js`` or ``metadata.json``).
            name: Point cloud name (auto-generated if omitted).
            visible: Whether point cloud is visible.
            point_size: Point size (overrides viewer default).
            point_size_type: ``'fixed'``, ``'attenuated'``, or ``'adaptive'``.
            shape: Point shape (``'square'``, ``'circle'``, or ``'paraboloid'``).
            color: Solid point color hex string (switches color mode to ``'color'``
                unless ``point_color_type`` is specified).
            point_color_type: Color attribute mode (``'rgb'``, ``'elevation'``,
                ``'intensity'``, ``'intensity_gradient'``, ``'classification'``,
                ``'normal'``, ``'lod'``, ``'color'``, ``'depth'``,
                ``'return_number'``, ``'source'``, ``'composite'``).
            gradient: Color gradient name for elevation/intensity modes
                (``'spectral'``, ``'viridis'``, ``'plasma'``, ``'inferno'``,
                ``'rainbow'``, ``'grayscale'``, ``'yellow_green'``).
            elevation_range: Optional ``(min_z, max_z)`` tuple for elevation coloring.
            opacity: Point opacity between 0.0 and 1.0.
            fit_to_screen: Automatically frame the camera on the loaded point cloud.
            **kwargs: Additional material options.

        Returns:
            The point cloud identifier.
        """
        cloud_id = name or self._next_id("pointcloud", sep="_")

        material: Dict[str, Any] = {
            "size": point_size if point_size is not None else self.point_size,
            "pointSizeType": point_size_type,
            "shape": shape,
            "color": color,
            **kwargs,
        }
        if point_color_type is not None:
            material["pointColorType"] = point_color_type
        if gradient is not None:
            material["gradient"] = gradient
        if elevation_range is not None:
            material["elevationRange"] = list(elevation_range)
        if opacity is not None:
            material["opacity"] = opacity

        self.point_clouds = {
            **self.point_clouds,
            cloud_id: {
                "url": url,
                "name": cloud_id,
                "visible": visible,
                "fit_to_screen": fit_to_screen,
                "material": material,
            },
        }

        self.call_js_method(
            "loadPointCloud",
            url=url,
            name=cloud_id,
            visible=visible,
            fitToScreen=fit_to_screen,
            material=material,
        )
        return cloud_id

    def remove_point_cloud(self, name: str) -> None:
        """Remove a point cloud.

        Args:
            name: Point cloud name to remove.
        """
        if name in self.point_clouds:
            clouds = dict(self.point_clouds)
            del clouds[name]
            self.point_clouds = clouds
        self.call_js_method("removePointCloud", name=name)

    def set_point_cloud_visibility(self, name: str, visible: bool) -> None:
        """Set point cloud visibility.

        Args:
            name: Point cloud name.
            visible: Whether to show the point cloud.
        """
        if name in self.point_clouds:
            clouds = {
                k: ({**v, "visible": visible} if k == name else v)
                for k, v in self.point_clouds.items()
            }
            self.point_clouds = clouds
        self.call_js_method("setPointCloudVisibility", name=name, visible=visible)

    def _update_stored_material(
        self, patch: Dict[str, Any], name: Optional[str] = None
    ) -> None:
        """Mirror material updates into ``self.point_clouds`` for HTML export."""
        if not self.point_clouds:
            return
        updated: Dict[str, Any] = {}
        for k, v in self.point_clouds.items():
            if name is None or k == name:
                mat = {**(v.get("material") or {}), **patch}
                updated[k] = {**v, "material": mat}
            else:
                updated[k] = v
        self.point_clouds = updated

    # -------------------------------------------------------------------------
    # Camera Methods
    # -------------------------------------------------------------------------

    def set_camera_position(
        self,
        x: float,
        y: float,
        z: float,
    ) -> None:
        """Set camera position in Z-up world coordinates.

        Args:
            x: X coordinate.
            y: Y coordinate.
            z: Z coordinate (elevation).
        """
        self.camera_position = [x, y, z]
        self.call_js_method("setCameraPosition", x=x, y=y, z=z)

    def set_camera_target(
        self,
        x: float,
        y: float,
        z: float,
    ) -> None:
        """Set camera target (look-at point) in Z-up world coordinates.

        Args:
            x: X coordinate.
            y: Y coordinate.
            z: Z coordinate (elevation).
        """
        self.camera_target = [x, y, z]
        self.call_js_method("setCameraTarget", x=x, y=y, z=z)

    def set_camera_view(self, preset: str, duration: int = 350) -> None:
        """Move camera to a standard orthographic-style view preset.

        Args:
            preset: One of ``'isometric'``, ``'top'``, ``'bottom'``,
                ``'front'``, ``'back'``, ``'left'``, ``'right'``.
            duration: Animation duration in milliseconds (0 for instant).
        """
        self.call_js_method("setCameraView", preset=preset, duration=duration)

    def fly_to_point_cloud(
        self,
        name: Optional[str] = None,
        duration: int = 350,
    ) -> None:
        """Fly to a point cloud or all loaded point clouds.

        Args:
            name: Point cloud name (None to frame all visible clouds).
            duration: Animation duration in milliseconds (0 for instant).
        """
        self.call_js_method("flyToPointCloud", name=name, duration=duration)

    def reset_camera(self) -> None:
        """Reset camera to frame the active point cloud(s)."""
        self.call_js_method("resetCamera")

    # -------------------------------------------------------------------------
    # Visualization Settings
    # -------------------------------------------------------------------------

    def set_point_budget(self, budget: int) -> None:
        """Set the point budget (max points to render).

        Args:
            budget: Maximum number of points.
        """
        self.point_budget = budget
        self.call_js_method("setPointBudget", budget=budget)

    def set_point_size(self, size: float, name: Optional[str] = None) -> None:
        """Set point size globally or for a specific point cloud.

        Args:
            size: Point size.
            name: Optional point cloud name (None applies to all).
        """
        if name is None:
            self.point_size = size
        self._update_stored_material({"size": size}, name=name)
        kwargs: Dict[str, Any] = {"size": size}
        if name is not None:
            kwargs["name"] = name
        self.call_js_method("setPointSize", **kwargs)

    def set_point_size_type(self, size_type: str, name: Optional[str] = None) -> None:
        """Set point size attenuation mode.

        Args:
            size_type: ``'fixed'``, ``'attenuated'``, or ``'adaptive'``.
            name: Optional point cloud name (None applies to all).
        """
        self._update_stored_material({"pointSizeType": size_type}, name=name)
        kwargs: Dict[str, Any] = {"sizeType": size_type}
        if name is not None:
            kwargs["name"] = name
        self.call_js_method("setPointSizeType", **kwargs)

    def set_point_shape(self, shape: str, name: Optional[str] = None) -> None:
        """Set point shape.

        Args:
            shape: ``'square'``, ``'circle'``, or ``'paraboloid'``.
            name: Optional point cloud name (None applies to all).
        """
        self._update_stored_material({"shape": shape}, name=name)
        kwargs: Dict[str, Any] = {"shape": shape}
        if name is not None:
            kwargs["name"] = name
        self.call_js_method("setPointShape", **kwargs)

    def set_point_color_type(self, color_type: str, name: Optional[str] = None) -> None:
        """Set point coloring mode.

        Args:
            color_type: One of ``'rgb'``, ``'elevation'``, ``'intensity'``,
                ``'intensity_gradient'``, ``'classification'``, ``'normal'``,
                ``'lod'``, ``'color'``, ``'depth'``, ``'return_number'``,
                ``'source'``, ``'composite'``.
            name: Optional point cloud name (None applies to all).
        """
        self._update_stored_material({"pointColorType": color_type}, name=name)
        kwargs: Dict[str, Any] = {"colorType": color_type}
        if name is not None:
            kwargs["name"] = name
        self.call_js_method("setPointColorType", **kwargs)

    def set_solid_color(self, color: str, name: Optional[str] = None) -> None:
        """Color points with a uniform hex color.

        Args:
            color: Hex color string (e.g. ``'#ff5500'``).
            name: Optional point cloud name (None applies to all).
        """
        self._update_stored_material(
            {"color": color, "pointColorType": "color"}, name=name
        )
        kwargs: Dict[str, Any] = {"color": color}
        if name is not None:
            kwargs["name"] = name
        self.call_js_method("setSolidColor", **kwargs)

    def set_gradient(self, gradient: str, name: Optional[str] = None) -> None:
        """Set color gradient used for elevation or intensity_gradient coloring.

        Args:
            gradient: One of ``'spectral'``, ``'viridis'``, ``'plasma'``,
                ``'inferno'``, ``'rainbow'``, ``'grayscale'``, ``'yellow_green'``.
            name: Optional point cloud name (None applies to all).
        """
        self._update_stored_material({"gradient": gradient}, name=name)
        kwargs: Dict[str, Any] = {"gradient": gradient}
        if name is not None:
            kwargs["name"] = name
        self.call_js_method("setGradient", **kwargs)

    def set_elevation_range(
        self,
        min_height: float,
        max_height: float,
        name: Optional[str] = None,
    ) -> None:
        """Set elevation range used for elevation-based coloring.

        Args:
            min_height: Minimum Z elevation.
            max_height: Maximum Z elevation.
            name: Optional point cloud name (None applies to all).
        """
        self._update_stored_material(
            {"elevationRange": [min_height, max_height]}, name=name
        )
        kwargs: Dict[str, Any] = {"min": min_height, "max": max_height}
        if name is not None:
            kwargs["name"] = name
        self.call_js_method("setElevationRange", **kwargs)

    def set_opacity(self, opacity: float, name: Optional[str] = None) -> None:
        """Set point cloud opacity.

        Args:
            opacity: Opacity value in ``[0.0, 1.0]``.
            name: Optional point cloud name (None applies to all).
        """
        self._update_stored_material({"opacity": opacity}, name=name)
        kwargs: Dict[str, Any] = {"opacity": opacity}
        if name is not None:
            kwargs["name"] = name
        self.call_js_method("setOpacity", **kwargs)

    def set_fov(self, fov: float) -> None:
        """Set field of view.

        Args:
            fov: Field of view in degrees.
        """
        self.fov = fov
        self.call_js_method("setFOV", fov=fov)

    def set_background(self, color: str) -> None:
        """Set background color.

        Args:
            color: Background color (hex string).
        """
        self.background = color
        self.call_js_method("setBackground", color=color)

    def set_edl(
        self,
        enabled: bool = True,
        radius: float = 1.4,
        strength: float = 0.4,
    ) -> None:
        """Configure Eye Dome Lighting.

        Args:
            enabled: Whether to enable EDL.
            radius: EDL radius.
            strength: EDL strength.
        """
        self.edl_enabled = enabled
        self.edl_radius = radius
        self.edl_strength = strength
        self.call_js_method(
            "setEDL",
            enabled=enabled,
            radius=radius,
            strength=strength,
        )

    def set_controls_visible(self, visible: bool) -> None:
        """Show or hide the built-in overlay toolbar, controls drawer, and HUD.

        Args:
            visible: Whether controls should be visible.
        """
        self.show_controls = visible
        self.call_js_method("setControlsVisible", visible=visible)

    # -------------------------------------------------------------------------
    # Annotations
    # -------------------------------------------------------------------------

    def add_annotation(
        self,
        position: Sequence[float],
        title: str,
        description: str = "",
        camera_position: Optional[Sequence[float]] = None,
        camera_target: Optional[Sequence[float]] = None,
        annotation_id: Optional[str] = None,
    ) -> str:
        """Add a 3D annotation marker in world coordinates.

        Args:
            position: ``(x, y, z)`` position in point cloud coordinates.
            title: Marker label.
            description: Optional popup description shown on click.
            camera_position: Optional ``(x, y, z)`` camera position to fly to on click.
            camera_target: Optional ``(x, y, z)`` camera target to look at on click.
            annotation_id: Optional unique identifier (auto-generated if omitted).

        Returns:
            The annotation identifier.
        """
        ann_id = annotation_id or self._next_id("annotation", sep="_")
        entry: Dict[str, Any] = {
            "id": ann_id,
            "position": [float(position[0]), float(position[1]), float(position[2])],
            "title": title,
            "description": description,
        }
        if camera_position is not None:
            entry["cameraPosition"] = [
                float(camera_position[0]),
                float(camera_position[1]),
                float(camera_position[2]),
            ]
        if camera_target is not None:
            entry["cameraTarget"] = [
                float(camera_target[0]),
                float(camera_target[1]),
                float(camera_target[2]),
            ]

        self.annotations = {**self.annotations, ann_id: entry}
        self.call_js_method("addAnnotation", **entry)
        return ann_id

    def remove_annotation(self, annotation_id: str) -> None:
        """Remove a 3D annotation by identifier.

        Args:
            annotation_id: Annotation ID returned by :meth:`add_annotation`.
        """
        if annotation_id in self.annotations:
            anns = dict(self.annotations)
            del anns[annotation_id]
            self.annotations = anns
        self.call_js_method("removeAnnotation", id=annotation_id)

    def clear_annotations(self) -> None:
        """Remove all 3D annotations."""
        self.annotations = {}
        self.call_js_method("clearAnnotations")

    # -------------------------------------------------------------------------
    # Clip Boxes
    # -------------------------------------------------------------------------

    def add_clip_box(
        self,
        center: Sequence[float],
        size: Sequence[float],
        mode: Optional[str] = None,
        box_id: Optional[str] = None,
    ) -> str:
        """Add a 3D clipping box volume.

        Args:
            center: ``(x, y, z)`` center of the box in world coordinates.
            size: ``(width, depth, height)`` dimensions of the box.
            mode: Optional per-box mode (``'include'`` or ``'exclude'``). When
                omitted, inherits the global :meth:`set_clip_mode`.
            box_id: Optional identifier for replacing/tracking the box.

        Returns:
            The clip box identifier.
        """
        cid = box_id or self._next_id("clipbox", sep="_")
        entry: Dict[str, Any] = {
            "id": cid,
            "center": [float(center[0]), float(center[1]), float(center[2])],
            "size": [float(size[0]), float(size[1]), float(size[2])],
        }
        if mode is not None:
            entry["mode"] = mode

        existing = [b for b in self.clip_boxes if b.get("id") != cid]
        self.clip_boxes = existing + [entry]
        if self.clip_mode == "disabled":
            self.clip_mode = "clip_outside"
        self.call_js_method("addClipBox", **entry)
        return cid

    def set_clip_mode(self, mode: str) -> None:
        """Set the global clipping mode for clip boxes.

        Args:
            mode: One of ``'disabled'``, ``'clip_outside'``, ``'clip_inside'``,
                or ``'highlight_inside'``.
        """
        self.clip_mode = mode
        self.call_js_method("setClipMode", mode=mode)

    def clear_clip_boxes(self) -> None:
        """Remove all clipping boxes and disable clipping."""
        self.clip_boxes = []
        self.clip_mode = "disabled"
        self.call_js_method("clearClipBoxes")

    # -------------------------------------------------------------------------
    # HTML Export
    # -------------------------------------------------------------------------

    def _generate_html_template(self) -> str:
        """Generate standalone HTML for Potree viewer using the built bundle."""
        state = {
            "point_budget": self.point_budget,
            "point_size": self.point_size,
            "fov": self.fov,
            "background": self.background,
            "show_controls": self.show_controls,
            "edl_enabled": self.edl_enabled,
            "edl_radius": self.edl_radius,
            "edl_strength": self.edl_strength,
            "point_clouds": self.point_clouds,
            "annotations": self.annotations,
            "clip_boxes": self.clip_boxes,
            "clip_mode": self.clip_mode,
            "camera_position": self.camera_position,
            "camera_target": self.camera_target,
            "width": self.width,
            "height": self.height,
            "js_calls": self._js_calls,
        }
        return self._generate_bundle_html(state)
