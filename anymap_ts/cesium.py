"""Cesium 3D globe widget implementation."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any
from urllib.parse import quote

import traitlets

from .base import (
    MapWidget,
    _redact_calls,
    _redact_sensitive_mapping,
    _redact_url_secrets,
)
from .basemaps import get_basemap_url
from .handles import LayerHandle
from .mixins import RasterOverlayMixin
from .namespaces import SimpleControlsNamespace
from .typing import ControlPosition, LegendItem
from .utils import get_bounds, to_geojson

# Path to bundled static assets
STATIC_DIR = Path(__file__).parent / "static"


def get_cesium_token() -> str:
    """Get Cesium Ion access token from environment variable.

    Returns:
        Cesium Ion access token or empty string if not set.
    """
    return os.environ.get("CESIUM_TOKEN", "")


class CesiumMap(RasterOverlayMixin, MapWidget):
    """Interactive 3D globe widget using Cesium.

    This class provides a Python interface to Cesium for 3D globe
    visualization with terrain, 3D Tiles, and imagery layer support.

    Example:
        >>> from anymap_ts import CesiumMap
        >>> m = CesiumMap(center=[-122.4, 37.8], zoom=10)
        >>> m.set_terrain()  # Enable Cesium World Terrain
        >>> m.add_3d_tileset(url="path/to/tileset.json")
        >>> m
    """

    # ESM module for frontend
    _esm = STATIC_DIR / "cesium.js"
    _css = STATIC_DIR / "cesium.css"

    _serialized_traits = ("terrain_enabled", "camera_height", "heading", "roll")
    _secret_traits = ("access_token",)

    # Cesium-specific traits
    access_token = traitlets.Unicode("").tag(sync=True)

    # Camera position traits
    camera_height = traitlets.Float(10000000).tag(sync=True)
    heading = traitlets.Float(0.0).tag(sync=True)
    pitch = traitlets.Float(-90.0).tag(sync=True)
    roll = traitlets.Float(0.0).tag(sync=True)

    # Terrain
    terrain_enabled = traitlets.Bool(False).tag(sync=True)

    def __init__(
        self,
        center: tuple[float, float] = (0.0, 0.0),
        zoom: float = 2.0,
        width: str = "100%",
        height: str = "600px",
        access_token: str | None = None,
        terrain: bool = False,
        **kwargs,
    ):
        """Initialize a Cesium 3D globe.

        Args:
            center: Globe center as (longitude, latitude).
            zoom: Initial zoom level (converted to camera height).
            width: Widget width as CSS string.
            height: Widget height as CSS string.
            access_token: Cesium Ion access token (uses CESIUM_TOKEN env var if not provided).
            terrain: Whether to enable terrain on initialization.
            **kwargs: Additional widget arguments.
        """
        # Get access token from env if not provided
        if access_token is None:
            access_token = get_cesium_token()

        self._include_api_key_in_html: bool = False

        super().__init__(
            center=list(center),
            zoom=zoom,
            width=width,
            height=height,
            access_token=access_token,
            terrain_enabled=terrain,
            **kwargs,
        )

        # Enable terrain if requested
        if terrain:
            self.set_terrain()

    # -------------------------------------------------------------------------
    # Bound Namespaces
    # -------------------------------------------------------------------------

    @property
    def controls(self) -> SimpleControlsNamespace:
        """Bound accessor for layer and legend controls."""
        ns = self.__dict__.get("_controls_ns")
        if ns is None:
            ns = SimpleControlsNamespace(self)
            self.__dict__["_controls_ns"] = ns
        return ns

    # -------------------------------------------------------------------------
    # Basemap/Imagery Methods
    # -------------------------------------------------------------------------

    def add_basemap(
        self,
        basemap: str = "OpenStreetMap",
        attribution: str | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add a basemap imagery layer using ``xyzservices`` or a direct tile URL.

        Args:
            basemap: Name of basemap (e.g., ``"OpenStreetMap"``,
                ``"CartoDB.Positron"``, ``"Esri.WorldImagery"``) or direct XYZ
                tile URL template.
            attribution: Optional attribution override.
            **kwargs: Additional options.

        Returns:
            :class:`~anymap_ts.handles.LayerHandle` for the basemap.
        """
        if basemap.startswith(("http://", "https://")):
            url = basemap
            default_attr = ""
        else:
            try:
                url, default_attr = get_basemap_url(basemap)
            except ValueError:
                url, default_attr = get_basemap_url("OpenStreetMap")

        self.call_js_method(
            "addBasemap",
            url,
            name=basemap,
            attribution=attribution or default_attr,
            **kwargs,
        )
        self._layers = {
            **self._layers,
            basemap: {
                "id": basemap,
                "type": "imagery",
                "url": url,
                "visible": True,
            },
        }
        return LayerHandle(self, basemap)

    def add_imagery_layer(
        self,
        url: str,
        name: str | None = None,
        layer_type: str = "xyz",
        alpha: float | None = None,
        *,
        opacity: float | None = None,
        visible: bool = True,
        **kwargs,
    ) -> LayerHandle:
        """Add an imagery layer.

        Args:
            url: Imagery URL or service endpoint.
            name: Layer name.
            layer_type: Type of imagery ('xyz', 'wms', 'wmts', 'arcgis').
            alpha: Legacy alias for ``opacity`` (0-1).
            opacity: Layer opacity (0-1). Defaults to 1.0.
            visible: Initial layer visibility.
            **kwargs: Additional options (layers, parameters for WMS, etc.).

        Returns:
            :class:`~anymap_ts.handles.LayerHandle` for the imagery layer.
        """
        if alpha is not None and opacity is not None:
            raise ValueError("Pass either 'opacity' or 'alpha', not both")
        resolved_alpha = (
            float(opacity)
            if opacity is not None
            else (float(alpha) if alpha is not None else 1.0)
        )
        self._validate_opacity(
            resolved_alpha, "opacity" if opacity is not None else "alpha"
        )
        layer_id = name or self._next_id("imagery")

        self.call_js_method(
            "addImageryLayer",
            url=url,
            name=layer_id,
            type=layer_type,
            alpha=resolved_alpha,
            **kwargs,
        )

        meta: dict[str, Any] = {
            "id": layer_id,
            "type": "imagery",
            "opacity": resolved_alpha,
            "visible": bool(visible),
        }
        if "bounds" in kwargs and kwargs["bounds"] is not None:
            meta["bounds"] = kwargs["bounds"]
        self._layers = {
            **self._layers,
            layer_id: meta,
        }
        if not visible:
            self.set_visibility(layer_id, False)
        return LayerHandle(self, layer_id)

    def remove_imagery_layer(self, name: str) -> None:
        """Remove an imagery layer.

        Args:
            name: Layer name to remove.
        """
        lid = str(name)
        if lid in self._layers:
            layers = dict(self._layers)
            del layers[lid]
            self._layers = layers
        self.call_js_method("removeImageryLayer", lid)

    def add_image_overlay(
        self,
        url: str,
        bounds: list[float] | tuple[float, float, float, float],
        name: str | None = None,
        opacity: float = 1.0,
        *,
        visible: bool = True,
    ) -> LayerHandle:
        """Overlay a single georeferenced image onto the Cesium globe.

        Args:
            url: Image URL or ``data:image/...`` URI.
            bounds: Bounding box as ``[west, south, east, north]`` in degrees.
            name: Optional layer name.
            opacity: Layer opacity (0-1).
            visible: Initial layer visibility.

        Returns:
            :class:`~anymap_ts.handles.LayerHandle` for the image overlay.
        """
        import math

        self._validate_opacity(opacity)
        if not isinstance(bounds, (list, tuple)) or len(bounds) != 4:
            raise ValueError(
                "bounds must be a 4-element sequence [west, south, east, north]"
            )
        norm_bounds: list[float] = []
        for coord in bounds:
            if isinstance(coord, bool) or not isinstance(coord, (int, float)):
                raise ValueError(f"Invalid bounds coordinate: {coord!r}")
            val = float(coord)
            if not math.isfinite(val):
                raise ValueError(f"bounds coordinates must be finite, got {coord!r}")
            norm_bounds.append(val)
        west, south, east, north = norm_bounds
        if west >= east or south >= north:
            raise ValueError(
                f"Invalid bounds [west, south, east, north]={norm_bounds}: "
                "expected west < east and south < north"
            )
        layer_id = name or self._next_id("image")
        return self.add_imagery_layer(
            url=url,
            name=layer_id,
            layer_type="single_tile",
            opacity=float(opacity),
            visible=visible,
            bounds=norm_bounds,
        )

    def add_image_layer(
        self,
        url: str,
        bounds: list[float] | tuple[float, float, float, float] | None = None,
        *,
        coordinates: list[list[float]] | None = None,
        name: str | None = None,
        opacity: float = 1.0,
        visible: bool = True,
    ) -> LayerHandle:
        """Cross-backend alias for :meth:`add_image_overlay`.

        Accepts either ``bounds=[west, south, east, north]`` or 4-corner
        ``coordinates=[[w, n], [e, n], [e, s], [w, s]]``.
        """
        if bounds is not None and coordinates is not None:
            raise ValueError("Pass either 'bounds' or 'coordinates', not both")
        if bounds is None and coordinates is None:
            raise ValueError("Either 'bounds' or 'coordinates' must be provided")
        if coordinates is not None:
            if len(coordinates) != 4:
                raise ValueError(
                    "coordinates must be a 4-corner list [[w, n], [e, n], [e, s], [w, s]]"
                )
            lngs = [float(pt[0]) for pt in coordinates]
            lats = [float(pt[1]) for pt in coordinates]
            resolved_bounds: list[float] | tuple[float, float, float, float] = [
                min(lngs),
                min(lats),
                max(lngs),
                max(lats),
            ]
        else:
            assert bounds is not None
            resolved_bounds = bounds
        return self.add_image_overlay(
            url=url,
            bounds=resolved_bounds,
            name=name,
            opacity=opacity,
            visible=visible,
        )

    # -------------------------------------------------------------------------
    # Terrain Methods
    # -------------------------------------------------------------------------

    def set_terrain(
        self,
        url: str | None = None,
        request_vertex_normals: bool = True,
        request_water_mask: bool = True,
    ) -> None:
        """Enable terrain.

        Args:
            url: Terrain provider URL. If None, uses Cesium World Terrain (requires Ion token).
            request_vertex_normals: Request vertex normals for lighting.
            request_water_mask: Request water mask for water effects.
        """
        self.terrain_enabled = True
        self.call_js_method(
            "setTerrain",
            url=url or "cesium-world-terrain",
            requestVertexNormals=request_vertex_normals,
            requestWaterMask=request_water_mask,
        )

    def remove_terrain(self) -> None:
        """Disable terrain and use ellipsoid."""
        self.terrain_enabled = False
        self.call_js_method("removeTerrain")

    # -------------------------------------------------------------------------
    # 3D Tiles Methods
    # -------------------------------------------------------------------------

    def add_3d_tileset(
        self,
        url: str | int,
        name: str | None = None,
        maximum_screen_space_error: float = 16,
        fly_to: bool = True,
        *,
        visible: bool = True,
        **kwargs,
    ) -> LayerHandle:
        """Add a 3D Tileset.

        Args:
            url: URL to tileset.json or Cesium Ion asset ID.
            name: Tileset name.
            maximum_screen_space_error: Maximum screen space error for LOD.
            fly_to: Whether to fly to the tileset after loading.
            visible: Initial tileset visibility.
            **kwargs: Additional options.

        Returns:
            :class:`~anymap_ts.handles.LayerHandle` for the 3D tileset.
        """
        layer_id = name or self._next_id("tileset")

        self.call_js_method(
            "add3DTileset",
            url=str(url),
            name=layer_id,
            maximumScreenSpaceError=maximum_screen_space_error,
            flyTo=fly_to,
            visible=bool(visible),
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {"id": layer_id, "type": "3dtiles", "visible": bool(visible)},
        }
        return LayerHandle(self, layer_id)

    def remove_3d_tileset(self, name: str) -> None:
        """Remove a 3D Tileset.

        Args:
            name: Tileset name to remove.
        """
        lid = str(name)
        if lid in self._layers:
            layers = dict(self._layers)
            del layers[lid]
            self._layers = layers
        self.call_js_method("remove3DTileset", lid)

    # -------------------------------------------------------------------------
    # GeoJSON Methods
    # -------------------------------------------------------------------------

    def add_geojson(
        self,
        data: Any,
        name: str | None = None,
        stroke: str = "#3388ff",
        stroke_width: float = 2,
        fill: str = "rgba(51, 136, 255, 0.5)",
        clamp_to_ground: bool = True,
        fly_to: bool = True,
        *,
        fit_bounds: bool | None = None,
        visible: bool = True,
        **kwargs,
    ) -> LayerHandle:
        """Add GeoJSON data.

        Args:
            data: GeoJSON dict, file path, or URL.
            name: Data source name.
            stroke: Stroke color.
            stroke_width: Stroke width.
            fill: Fill color.
            clamp_to_ground: Whether to clamp features to terrain.
            fly_to: Whether to fly to the data after loading.
            fit_bounds: Cross-backend alias for ``fly_to``.
            visible: Initial layer visibility.
            **kwargs: Additional options.

        Returns:
            :class:`~anymap_ts.handles.LayerHandle` for the GeoJSON layer.
        """
        geojson = to_geojson(data)
        resolved_fly_to = bool(fit_bounds) if fit_bounds is not None else bool(fly_to)
        bounds = (
            get_bounds(geojson)
            if resolved_fly_to and isinstance(geojson, dict)
            else None
        )
        if isinstance(geojson, dict) and geojson.get("type") == "url":
            # Cesium's GeoJsonDataSource.load fetches a URL string itself.
            geojson = geojson["url"]
            bounds = None
        layer_id = name or self._next_id("geojson")

        self.call_js_method(
            "addGeoJSON",
            data=geojson,
            name=layer_id,
            stroke=stroke,
            strokeWidth=stroke_width,
            fill=fill,
            clampToGround=clamp_to_ground,
            flyTo=resolved_fly_to,
            visible=bool(visible),
            **kwargs,
        )

        meta: dict[str, Any] = {
            "id": layer_id,
            "type": "geojson",
            "visible": bool(visible),
        }
        if bounds is not None:
            meta["bounds"] = bounds
        elif isinstance(geojson, dict):
            self._register_lazy_bounds(layer_id, geojson)
        self._layers = {
            **self._layers,
            layer_id: meta,
        }
        return LayerHandle(self, layer_id)

    def remove_data_source(self, name: str) -> None:
        """Remove a data source (GeoJSON, etc.).

        Args:
            name: Data source name to remove.
        """
        lid = str(name)
        if lid in self._layers:
            layers = dict(self._layers)
            del layers[lid]
            self._layers = layers
        self.call_js_method("removeDataSource", lid)

    # -------------------------------------------------------------------------
    # Camera Methods
    # -------------------------------------------------------------------------

    def fly_to(  # type: ignore[override]
        self,
        lng: float,
        lat: float,
        height: float | None = None,
        zoom: float | None = None,
        heading: float = 0,
        pitch: float = -90,
        roll: float = 0,
        duration: float = 2,
    ) -> None:
        """Fly to a location.

        Args:
            lng: Target longitude.
            lat: Target latitude.
            height: Camera height in meters (overrides zoom).
            zoom: Zoom level (converted to height if height not provided).
            heading: Camera heading in degrees.
            pitch: Camera pitch in degrees (default -90 = looking down).
            roll: Camera roll in degrees.
            duration: Flight duration in seconds.
        """
        self.call_js_method(
            "flyTo",
            lng,
            lat,
            height=height,
            zoom=zoom,
            heading=heading,
            pitch=pitch,
            roll=roll,
            duration=duration,
        )

    def zoom_to(self, target: str) -> None:
        """Zoom to a layer or data source.

        Args:
            target: Name of the layer or data source to zoom to.
        """
        self.call_js_method("zoomTo", target=target)

    def set_camera(
        self,
        longitude: float = 0,
        latitude: float = 0,
        height: float = 10000000,
        heading: float = 0,
        pitch: float = -90,
        roll: float = 0,
    ) -> None:
        """Set the camera position immediately (no animation).

        Args:
            longitude: Camera longitude.
            latitude: Camera latitude.
            height: Camera height in meters.
            heading: Camera heading in degrees.
            pitch: Camera pitch in degrees.
            roll: Camera roll in degrees.
        """
        self.call_js_method(
            "setCamera",
            longitude=longitude,
            latitude=latitude,
            height=height,
            heading=heading,
            pitch=pitch,
            roll=roll,
        )

    def reset_view(self, duration: float = 2) -> None:
        """Reset camera to home position.

        Args:
            duration: Animation duration in seconds.
        """
        self.call_js_method("resetView", duration=duration)

    # -------------------------------------------------------------------------
    # Layer Management
    # -------------------------------------------------------------------------

    def remove_layer(self, layer_id: str) -> None:
        """Remove a tracked layer by dispatching to the matching Cesium remover.

        Dispatches based on ``self._layers[layer_id]["type"]`` to
        :meth:`remove_imagery_layer`, :meth:`remove_3d_tileset`,
        :meth:`remove_data_source`, or :meth:`remove_entity`.

        Args:
            layer_id: Layer, tileset, data source, or entity identifier.
        """
        lid = str(layer_id)
        meta = self._layers.get(lid)
        layer_type = meta.get("type") if isinstance(meta, dict) else None
        if layer_type is None:
            return
        if layer_type == "imagery":
            self.remove_imagery_layer(lid)
        elif layer_type == "3dtiles":
            self.remove_3d_tileset(lid)
        elif layer_type in ("geojson", "czml", "kml"):
            self.remove_data_source(lid)
        elif layer_type == "gltf" or (
            isinstance(layer_type, str) and layer_type.startswith("entity")
        ):
            self.remove_entity(lid)

    def set_visibility(self, name: str, visible: bool) -> None:
        """Set layer visibility.

        Args:
            name: Layer name.
            visible: Whether layer should be visible.
        """
        lid = str(name)
        self._update_layer_meta(lid, visible=bool(visible))
        self.call_js_method("setVisibility", lid, bool(visible))

    def set_opacity(self, name: str, opacity: float) -> None:
        """Set layer opacity (imagery layers only).

        Args:
            name: Layer name.
            opacity: Opacity value (0-1).
        """
        lid = str(name)
        clamped = self._clamp_opacity(opacity)
        self._update_layer_meta(lid, opacity=clamped)
        self.call_js_method("setOpacity", lid, clamped)

    # -------------------------------------------------------------------------
    # Extended 3D GIS, CZML/KML, glTF, Terrain, Clock, Clipping, and UI Methods
    # -------------------------------------------------------------------------

    def add_vector(
        self,
        data: Any,
        name: str | None = None,
        stroke: str = "#3388ff",
        stroke_width: float = 2,
        fill: str = "rgba(51, 136, 255, 0.5)",
        clamp_to_ground: bool = True,
        *,
        fit_bounds: bool | None = None,
        visible: bool = True,
        **kwargs: Any,
    ) -> LayerHandle:
        """Add vector data (GeoDataFrame, GeoJSON, Parquet, DataFrame, or path)."""
        layer_id = name or self._next_id("vector")
        return self.add_geojson(
            data,
            name=layer_id,
            stroke=stroke,
            stroke_width=stroke_width,
            fill=fill,
            clamp_to_ground=clamp_to_ground,
            fit_bounds=fit_bounds,
            visible=visible,
            **kwargs,
        )

    def add_czml(
        self,
        source: str | list[dict[str, Any]],
        name: str | None = None,
        fly_to: bool = True,
        *,
        visible: bool = True,
        **kwargs: Any,
    ) -> LayerHandle:
        """Load a CZML document or URL for time-dynamic 3D tracks and scenes."""
        layer_id = name or self._next_id("czml")
        self.call_js_method(
            "addCZML",
            source=source,
            name=layer_id,
            flyTo=fly_to,
            visible=bool(visible),
            **kwargs,
        )
        self._layers = {
            **self._layers,
            layer_id: {"id": layer_id, "type": "czml", "visible": bool(visible)},
        }
        return LayerHandle(self, layer_id)

    def add_kml(
        self,
        source: str,
        name: str | None = None,
        clamp_to_ground: bool = True,
        fly_to: bool = True,
        *,
        visible: bool = True,
        **kwargs: Any,
    ) -> LayerHandle:
        """Load a KML or KMZ URL onto the globe."""
        layer_id = name or self._next_id("kml")
        self.call_js_method(
            "addKML",
            source=source,
            name=layer_id,
            clampToGround=clamp_to_ground,
            flyTo=fly_to,
            visible=bool(visible),
            **kwargs,
        )
        self._layers = {
            **self._layers,
            layer_id: {"id": layer_id, "type": "kml", "visible": bool(visible)},
        }
        return LayerHandle(self, layer_id)

    def add_gltf_model(
        self,
        url: str,
        lng: float,
        lat: float,
        height: float = 0.0,
        scale: float = 1.0,
        heading: float = 0.0,
        pitch: float = 0.0,
        roll: float = 0.0,
        minimum_pixel_size: float = 64.0,
        name: str | None = None,
        fly_to: bool = False,
        **kwargs: Any,
    ) -> LayerHandle:
        """Place a 3D glTF/GLB model at the specified geographic position."""
        entity_id = name or self._next_id("gltf")
        self.call_js_method(
            "addGltfModel",
            url=url,
            lng=lng,
            lat=lat,
            height=height,
            scale=scale,
            heading=heading,
            pitch=pitch,
            roll=roll,
            minimumPixelSize=minimum_pixel_size,
            name=entity_id,
            flyTo=fly_to,
            **kwargs,
        )
        self._layers = {
            **self._layers,
            entity_id: {"id": entity_id, "type": "gltf", "url": url, "visible": True},
        }
        return LayerHandle(self, entity_id)

    def add_entity(
        self,
        entity_type: str,
        lng: float,
        lat: float,
        height: float = 0.0,
        name: str | None = None,
        label: str | None = None,
        color: str = "#3388ff",
        properties: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> LayerHandle:
        """Add a Cesium 3D entity (``point``, ``box``, ``cylinder``, ``ellipsoid``, ``billboard``)."""
        entity_id = name or self._next_id("entity")
        self.call_js_method(
            "addEntity",
            id=entity_id,
            entityType=entity_type,
            lng=lng,
            lat=lat,
            height=height,
            label=label,
            color=color,
            properties=properties or {},
            **kwargs,
        )
        self._layers = {
            **self._layers,
            entity_id: {
                "id": entity_id,
                "type": f"entity-{entity_type}",
                "visible": True,
            },
        }
        return LayerHandle(self, entity_id)

    def remove_entity(self, name: str) -> None:
        """Remove a Cesium entity or glTF model by ID."""
        lid = str(name)
        self.call_js_method("removeEntity", lid)
        if lid in self._layers:
            layers = dict(self._layers)
            del layers[lid]
            self._layers = layers

    def add_google_photorealistic_3d_tiles(
        self,
        api_key: str | None = None,
        ion_asset_id: int = 2275207,
        name: str = "google-3d-tiles",
        **kwargs: Any,
    ) -> LayerHandle:
        """Load Google Photorealistic 3D Tiles via Google Maps API key or Cesium Ion.

        If ``api_key`` is omitted, checks ``GOOGLE_MAPS_API_KEY`` before falling
        back to Cesium Ion asset ``ion_asset_id``. Note that API keys embedded
        in tile URLs are redacted by ``to_dict()`` and ``save()``.
        """
        resolved_key = (
            api_key if api_key is not None else os.environ.get("GOOGLE_MAPS_API_KEY")
        )
        if resolved_key:
            encoded_key = quote(resolved_key, safe="")
            url = f"https://tile.googleapis.com/v1/3dtiles/root.json?key={encoded_key}"
            handle = self.add_3d_tileset(url=url, name=name, **kwargs)
            # Redact the key in synced _layers metadata while keeping live call working
            if name in self._layers and isinstance(self._layers[name], dict):
                safe_layer = {
                    **self._layers[name],
                    "url": "https://tile.googleapis.com/v1/3dtiles/root.json?key=REDACTED",
                }
                self._layers = {**self._layers, name: safe_layer}
            return handle
        return self.add_3d_tileset(url=ion_asset_id, name=name, **kwargs)

    def set_terrain_exaggeration(
        self,
        exaggeration: float = 1.0,
        relative_height: float = 0.0,
    ) -> None:
        """Set vertical terrain exaggeration factor on the 3D globe."""
        self.call_js_method(
            "setTerrainExaggeration",
            exaggeration=exaggeration,
            relativeHeight=relative_height,
        )

    def set_clock(
        self,
        start_time: str | None = None,
        stop_time: str | None = None,
        current_time: str | None = None,
        multiplier: float = 1.0,
        should_animate: bool = True,
    ) -> None:
        """Configure Cesium's simulation clock for temporal playback."""
        self.call_js_method(
            "setClock",
            startTime=start_time,
            stopTime=stop_time,
            currentTime=current_time,
            multiplier=multiplier,
            shouldAnimate=should_animate,
        )

    def add_clipping_planes(
        self,
        target: str,
        planes: list[dict[str, Any]],
        edge_color: str = "#ffffff",
        edge_width: float = 1.0,
    ) -> None:
        """Apply 3D clipping planes to a named 3D Tileset or ``"globe"``."""
        self.call_js_method(
            "addClippingPlanes",
            target=target,
            planes=planes,
            edgeColor=edge_color,
            edgeWidth=edge_width,
        )

    def remove_clipping_planes(self, target: str) -> None:
        """Remove clipping planes from a named 3D Tileset or ``"globe"``."""
        self.call_js_method("removeClippingPlanes", target=target)

    def add_layer_control(
        self,
        position: ControlPosition = "top-right",
        collapsed: bool = False,
        layers: list[str] | None = None,
    ) -> None:
        """Add an interactive collapsible layer control toggling imagery, tilesets, and data sources."""
        self.call_js_method(
            "addLayerControl",
            position=position,
            collapsed=collapsed,
            layers=layers,
        )
        self._controls = {
            **self._controls,
            "layer-control": {
                "position": position,
                "collapsed": collapsed,
            },
        }

    def remove_layer_control(self) -> None:
        """Remove the Cesium layer control panel."""
        self.call_js_method("removeLayerControl")
        if "layer-control" in self._controls:
            ctrls = dict(self._controls)
            del ctrls["layer-control"]
            self._controls = ctrls

    def add_legend(
        self,
        title: str = "Legend",
        labels: list[str] | None = None,
        colors: list[str] | None = None,
        position: ControlPosition = "bottom-right",
        name: str = "legend",
        *,
        items: list[LegendItem] | list[dict[str, str]] | None = None,
        legend_dict: dict[str, str] | None = None,
    ) -> str:
        """Add a legend overlay to the Cesium globe."""
        if legend_dict is not None:
            resolved_items: list[dict[str, str]] = [
                {"label": str(k), "color": str(v)} for k, v in legend_dict.items()
            ]
        elif items is not None:
            resolved_items = [
                {"label": str(it["label"]), "color": str(it["color"])} for it in items
            ]
        else:
            lbls = list(labels or [])
            cols = list(colors or [])
            if len(lbls) != len(cols):
                raise ValueError("labels and colors must have the same length")
            resolved_items = [
                {"label": lbl, "color": col} for lbl, col in zip(lbls, cols)
            ]
        self.call_js_method(
            "addLegend",
            id=name,
            title=title,
            items=resolved_items,
            position=position,
        )
        self._controls = {
            **self._controls,
            f"legend-{name}": {
                "title": title,
                "items": resolved_items,
                "position": position,
            },
        }
        return name

    def remove_legend(self, name: str = "legend") -> None:
        """Remove a legend overlay by name."""
        self.call_js_method("removeLegend", id=name)
        key = f"legend-{name}"
        if key in self._controls:
            ctrls = dict(self._controls)
            del ctrls[key]
            self._controls = ctrls

    def add_viewshed(
        self,
        elevations: Any,
        bounds: list[float] | tuple[float, float, float, float],
        observer_lng: float,
        observer_lat: float,
        *,
        observer_height: float = 2.0,
        target_height: float = 0.0,
        max_distance_m: float | None = None,
        earth_curvature: bool = True,
        name: str | None = None,
        fill: str = "rgba(34, 197, 94, 0.45)",
        stroke: str = "#16a34a",
        fly_to: bool = True,
    ) -> dict[str, Any]:
        """Compute and drape a 3D line-of-sight viewshed over Cesium terrain."""
        from .solar import compute_viewshed

        result = compute_viewshed(
            elevations,
            bounds=bounds,
            observer_lng=observer_lng,
            observer_lat=observer_lat,
            observer_height=observer_height,
            target_height=target_height,
            max_distance_m=max_distance_m,
            earth_curvature=earth_curvature,
        )
        layer_id = name or self._next_id("viewshed")
        self.add_geojson(
            result["geojson"],
            name=layer_id,
            fill=fill,
            stroke=stroke,
            clamp_to_ground=True,
            fly_to=fly_to,
        )
        return result

    # -------------------------------------------------------------------------
    # HTML Export
    # -------------------------------------------------------------------------

    def _to_html_for_capture(
        self,
        title: str = "Cesium Globe",
        use_cdn: bool | None = None,
        cdn_url: str | None = None,
    ) -> str | None:
        """Internal HTML export including ``access_token`` for short-lived Playwright capture."""
        return self.to_html(
            filepath=None,
            title=title,
            use_cdn=use_cdn,
            cdn_url=cdn_url,
            include_api_key=True,
        )

    def to_html(
        self,
        filepath: str | Path | None = None,
        title: str = "Cesium Globe",
        use_cdn: bool | None = None,
        cdn_url: str | None = None,
        *,
        include_api_key: bool = False,
    ) -> str | None:
        """Export the globe to standalone HTML with ``access_token`` redacted by default.

        Pass ``include_api_key=True`` if you explicitly want the Cesium Ion
        access token embedded in the exported HTML file so Ion terrain and
        imagery render without supplying a token externally.
        """
        prev = self._include_api_key_in_html
        self._include_api_key_in_html = bool(include_api_key)
        try:
            return super().to_html(
                filepath=filepath,
                title=title,
                use_cdn=use_cdn,
                cdn_url=cdn_url,
            )
        finally:
            self._include_api_key_in_html = prev

    def _generate_html_template(self) -> str:
        """Generate standalone HTML for the globe using the built Cesium bundle."""
        redacted_style = (
            _redact_url_secrets(self.style)
            if isinstance(self.style, str)
            else (
                _redact_sensitive_mapping(dict(self.style))
                if isinstance(self.style, dict)
                else self.style
            )
        )
        state = {
            "center": self.center,
            "zoom": self.zoom,
            "style": redacted_style,
            "access_token": self.access_token if self._include_api_key_in_html else "",
            "terrain_enabled": self.terrain_enabled,
            "width": self.width,
            "height": self.height,
            "layers": _redact_sensitive_mapping(dict(self._layers)),
            "sources": _redact_sensitive_mapping(dict(self._sources)),
            "controls": _redact_sensitive_mapping(dict(self._controls)),
            "plugins": _redact_sensitive_mapping(dict(self._plugins)),
            "js_calls": _redact_calls(self._get_export_js_calls()),
        }
        return self._generate_bundle_html(state)
