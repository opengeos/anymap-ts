"""Microsoft Azure Maps Web SDK v3 widget implementation."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import traitlets

from .base import (
    MapWidget,
    _normalize_bounds,
    _redact_calls,
    _redact_sensitive_mapping,
)
from .basemaps import get_basemap_url
from .handles import LayerHandle
from .namespaces import AzureControlsNamespace
from .typing import ControlPosition
from .utils import get_bounds, load_feature_collection

STATIC_DIR = Path(__file__).parent / "static"

AZURE_MAPS_STYLES: tuple[str, ...] = (
    "road",
    "road_shaded_relief",
    "grayscale_light",
    "grayscale_dark",
    "night",
    "satellite",
    "satellite_road_labels",
    "high_contrast_dark",
    "high_contrast_light",
    "blank",
    "blank_accessible",
)


def get_azure_maps_key() -> str:
    """Return the Azure Maps subscription key from ``AZURE_MAPS_KEY``."""
    return os.environ.get("AZURE_MAPS_KEY", "")


class AzureMapsMap(MapWidget):
    """Interactive WebGL map powered by the Microsoft Azure Maps Web SDK v3.

    Loads ``atlas.min.js`` and ``atlas.min.css`` dynamically from
    ``atlas.microsoft.com`` at runtime (zero proprietary Microsoft SDK code
    bundled). Requires an Azure Maps subscription key via ``AZURE_MAPS_KEY``
    or ``subscription_key=...``, unlocking Azure road, night, satellite,
    shaded-relief basemaps, live traffic flow/incidents, weather radar/infrared
    overlays, GeoJSON/heatmaps, and custom XYZ tile layers.

    Security notes:
        - ``to_html()`` redacts ``subscription_key`` and URL query secrets by
          default (``include_api_key=False``).
        - ``to_dict()`` never serializes ``subscription_key``.
        - Because ``subscription_key`` is a synced widget trait for browser
          rendering, restrict keys in Azure Portal and clear notebook widget
          state before committing ``.ipynb`` files.
    """

    _esm = STATIC_DIR / "azuremaps.js"
    _css = STATIC_DIR / "azuremaps.css"

    subscription_key = traitlets.Unicode("").tag(sync=True)
    map_style = traitlets.Unicode("road").tag(sync=True)
    pitch = traitlets.Float(0.0).tag(sync=True)
    bearing = traitlets.Float(0.0).tag(sync=True)
    language = traitlets.Unicode("en-US").tag(sync=True)
    view = traitlets.Unicode("Auto").tag(sync=True)
    sdk_version = traitlets.Unicode("3").tag(sync=True)

    def __init__(
        self,
        center: tuple[float, float] | list[float] = (-122.3321, 47.6062),
        zoom: float = 4.0,
        width: str = "100%",
        height: str = "600px",
        *,
        style: str = "road",
        subscription_key: str | None = None,
        pitch: float = 0.0,
        bearing: float = 0.0,
        language: str = "en-US",
        view: str = "Auto",
        sdk_version: str = "3",
        **kwargs: Any,
    ) -> None:
        """Initialize an Azure Maps widget.

        Args:
            center: Initial map center ``[lng, lat]``.
            zoom: Initial zoom level (0 to 24).
            width: Widget CSS width.
            height: Widget CSS height.
            style: Azure Maps style name (``"road"``, ``"night"``,
                ``"satellite"``, ``"satellite_road_labels"``,
                ``"grayscale_dark"``, ``"road_shaded_relief"``, ``"blank"``,
                etc.).
            subscription_key: Optional Azure Maps subscription key. Defaults to
                the ``AZURE_MAPS_KEY`` environment variable.
            pitch: Camera pitch in degrees (0 to 60).
            bearing: Camera bearing in degrees (0 to 360).
            language: Azure Maps localization code (e.g. ``"en-US"``).
            view: Geopolitical view parameter (e.g. ``"Auto"``, ``"Unified"``).
            sdk_version: Azure Maps Web SDK major version (default ``"3"``).
        """
        resolved_key = (
            subscription_key if subscription_key is not None else get_azure_maps_key()
        )
        self._include_api_key_in_html: bool = False
        super().__init__(
            center=[float(center[0]), float(center[1])],
            zoom=float(zoom),
            width=width,
            height=height,
            style=str(style),
            map_style=str(style),
            subscription_key=str(resolved_key),
            pitch=float(pitch),
            bearing=float(bearing) % 360.0,
            language=str(language),
            view=str(view),
            sdk_version=str(sdk_version),
            **kwargs,
        )

    @staticmethod
    def _load_fc(data: Any) -> dict[str, Any]:
        return load_feature_collection(data)

    # -------------------------------------------------------------------------
    # Bound Namespaces
    # -------------------------------------------------------------------------

    @property
    def controls(self) -> AzureControlsNamespace:
        """Bound accessor for Azure Maps controls, layer control, and legends."""
        ns = self.__dict__.get("_controls_ns")
        if ns is None:
            ns = AzureControlsNamespace(self)
            self.__dict__["_controls_ns"] = ns
        return ns

    # -------------------------------------------------------------------------
    # Basemaps, Tiles & Overlays
    # -------------------------------------------------------------------------

    def set_style(self, style: str) -> None:
        """Switch the Azure Maps base style."""
        self.map_style = str(style)
        self.style = str(style)
        self.call_js_method("setStyle", style=str(style))

    def add_tile_layer(
        self,
        url: str,
        name: str | None = None,
        *,
        opacity: float = 1.0,
        min_zoom: int = 0,
        max_zoom: int = 22,
        tile_size: int = 256,
        visible: bool = True,
        **kwargs: Any,
    ) -> LayerHandle:
        """Add an XYZ raster tile layer on top of the Azure Maps base style."""
        self._validate_opacity(opacity)
        layer_id = name or self._next_id("tile")
        self.call_js_method(
            "addTileLayer",
            name=layer_id,
            url=str(url),
            opacity=float(opacity),
            minZoom=int(min_zoom),
            maxZoom=int(max_zoom),
            tileSize=int(tile_size),
            visible=bool(visible),
        )
        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "tile",
                "opacity": float(opacity),
                "visible": bool(visible),
            },
        }
        return LayerHandle(self, layer_id)

    def add_basemap(
        self,
        basemap: str = "OpenStreetMap",
        *,
        name: str | None = None,
        opacity: float = 1.0,
        **kwargs: Any,
    ) -> LayerHandle:
        """Apply a built-in Azure Maps style or add an xyzservices XYZ basemap layer."""
        normalized = str(basemap).strip().lower()
        if normalized in AZURE_MAPS_STYLES:
            self.set_style(normalized)
            return LayerHandle(self, normalized)
        url, _attr = get_basemap_url(basemap)
        return self.add_tile_layer(
            url,
            name=name or basemap,
            opacity=opacity,
            **kwargs,
        )

    def add_geojson(
        self,
        data: dict[str, Any] | str | Path,
        name: str | None = None,
        *,
        fill_color: str = "#38bdf8",
        fill_opacity: float = 0.45,
        stroke_color: str = "#0284c7",
        stroke_width: float = 2.0,
        circle_color: str = "#ef4444",
        circle_radius: float = 6.0,
        cluster: bool = False,
        cluster_radius: int = 45,
        popup: bool = True,
        visible: bool = True,
        **kwargs: Any,
    ) -> LayerHandle:
        """Add a GeoJSON layer (polygons, lines, and points) via ``atlas.source.DataSource``."""
        self._validate_opacity(fill_opacity, "fill_opacity")
        fc = self._load_fc(data)
        bounds = get_bounds(fc)
        layer_id = name or self._next_id("geojson")
        self.call_js_method(
            "addGeoJSON",
            name=layer_id,
            data=fc,
            fillColor=fill_color,
            fillOpacity=float(fill_opacity),
            strokeColor=stroke_color,
            strokeWidth=float(stroke_width),
            circleColor=circle_color,
            circleRadius=float(circle_radius),
            cluster=bool(cluster),
            clusterRadius=int(cluster_radius),
            popup=bool(popup),
            visible=bool(visible),
        )
        meta: dict[str, Any] = {
            "id": layer_id,
            "type": "geojson",
            "visible": bool(visible),
        }
        if bounds is not None:
            meta["bounds"] = bounds
        self._layers = {
            **self._layers,
            layer_id: meta,
        }
        return LayerHandle(self, layer_id)

    def add_vector(
        self, data: Any, name: str | None = None, **kwargs: Any
    ) -> LayerHandle:
        """Add vector data (GeoDataFrame, GeoJSON, Shapefile, GeoPackage, etc.)."""
        return self.add_geojson(data, name=name, **kwargs)

    def add_heatmap(
        self,
        data: dict[str, Any] | list[dict[str, Any]] | str | Path,
        name: str | None = None,
        *,
        radius: float = 20.0,
        opacity: float = 0.8,
        intensity: float = 1.0,
        weight_property: str | None = None,
        visible: bool = True,
    ) -> LayerHandle:
        """Add a GPU-accelerated ``HeatMapLayer`` from GeoJSON or point dicts."""
        self._validate_opacity(opacity)
        if isinstance(data, list):
            features = []
            for row in data:
                if not isinstance(row, dict):
                    continue
                lng = row.get("lng", row.get("lon", row.get("longitude")))
                lat = row.get("lat", row.get("latitude"))
                if lng is None or lat is None:
                    continue
                props = {
                    k: v
                    for k, v in row.items()
                    if k not in {"lng", "lon", "longitude", "lat", "latitude"}
                }
                features.append(
                    {
                        "type": "Feature",
                        "properties": props,
                        "geometry": {
                            "type": "Point",
                            "coordinates": [float(lng), float(lat)],
                        },
                    }
                )
            fc: dict[str, Any] = {"type": "FeatureCollection", "features": features}
        else:
            fc = self._load_fc(data)

        bounds = get_bounds(fc)
        layer_id = name or self._next_id("heatmap")
        self.call_js_method(
            "addHeatmap",
            name=layer_id,
            data=fc,
            radius=float(radius),
            opacity=float(opacity),
            intensity=float(intensity),
            weightProperty=weight_property,
            visible=bool(visible),
        )
        meta: dict[str, Any] = {
            "id": layer_id,
            "type": "heatmap",
            "opacity": float(opacity),
            "visible": bool(visible),
        }
        if bounds is not None:
            meta["bounds"] = bounds
        self._layers = {
            **self._layers,
            layer_id: meta,
        }
        return LayerHandle(self, layer_id)

    def add_marker(
        self,
        lng: float,
        lat: float,
        popup: str | None = None,
        title: str | None = None,
        color: str = "#0078d4",
        text: str | None = None,
        draggable: bool = False,
        marker_id: str | None = None,
        tooltip: str | None = None,
        *,
        name: str | None = None,
        **kwargs: Any,
    ) -> LayerHandle:
        """Add an ``atlas.HtmlMarker`` with an optional popup."""
        if name is not None and marker_id is not None:
            raise ValueError("Pass either 'name' or 'marker_id', not both")
        mid = name or marker_id or self._next_id("marker")
        self.call_js_method(
            "addMarker",
            id=mid,
            lng=float(lng),
            lat=float(lat),
            popup=popup or tooltip or "",
            title=title or tooltip or "",
            color=color,
            text=text,
            draggable=bool(draggable),
        )
        self._layers = {
            **self._layers,
            mid: {
                "id": mid,
                "type": "marker",
                "lngLat": [float(lng), float(lat)],
                "visible": True,
            },
        }
        return LayerHandle(self, mid)

    def remove_marker(self, marker_id: str) -> None:
        """Remove a marker by ID."""
        mid = str(marker_id)
        if mid in self._layers:
            updated = dict(self._layers)
            del updated[mid]
            self._layers = updated
        self.call_js_method("removeMarker", mid)

    def set_traffic(
        self,
        *,
        incidents: bool = True,
        flow: str = "relative",
    ) -> None:
        """Configure Azure Maps live traffic flow and incident overlays.

        Requires a valid ``AZURE_MAPS_KEY``. ``flow`` may be ``"none"``,
        ``"relative"``, ``"absolute"``, or ``"relative-delay"``.
        """
        self.call_js_method("setTraffic", incidents=bool(incidents), flow=str(flow))

    def add_weather(
        self,
        layer: str = "radar",
        *,
        opacity: float = 0.75,
        name: str | None = None,
        visible: bool = True,
    ) -> LayerHandle:
        """Add an Azure Maps Weather tile overlay (``"radar"`` or ``"infrared"``).

        Requires a valid ``AZURE_MAPS_KEY``.
        """
        self._validate_opacity(opacity)
        layer_id = name or f"weather-{layer}"
        self.call_js_method(
            "addWeather",
            layer=str(layer),
            opacity=float(opacity),
            name=layer_id,
            visible=bool(visible),
        )
        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "weather",
                "opacity": float(opacity),
                "visible": bool(visible),
            },
        }
        return LayerHandle(self, layer_id)

    # -------------------------------------------------------------------------
    # Navigation, Controls & Layer Management
    # -------------------------------------------------------------------------

    def fly_to(
        self,
        lng: float,
        lat: float,
        zoom: float | None = None,
        duration: int = 1200,
        *,
        pitch: float | None = None,
        bearing: float | None = None,
    ) -> None:
        """Smoothly animate the Azure Maps camera to a new target."""
        payload: dict[str, Any] = {
            "lng": float(lng),
            "lat": float(lat),
            "duration": int(duration),
        }
        if zoom is not None:
            payload["zoom"] = float(zoom)
        if pitch is not None:
            self.pitch = float(pitch)
            payload["pitch"] = float(pitch)
        if bearing is not None:
            self.bearing = float(bearing) % 360.0
            payload["bearing"] = self.bearing
        self.call_js_method("flyTo", **payload)

    def fit_bounds(
        self,
        bounds: list[Any],
        padding: int = 50,
        duration: int = 1000,
    ) -> None:
        """Fit the map camera to ``[west, south, east, north]`` or ``[[w, s], [e, n]]`` bounds."""
        del duration
        self.call_js_method(
            "fitBounds", bounds=_normalize_bounds(bounds), padding=int(padding)
        )

    def add_control(
        self,
        control_type: str = "zoom",
        position: ControlPosition = "top-right",
        **kwargs: Any,
    ) -> None:
        """Add a native Azure Maps control (zoom, compass, pitch, style, scale, fullscreen)."""
        self.call_js_method(
            "addControl",
            type=str(control_type),
            position=position,
            **kwargs,
        )
        self._controls = {
            **self._controls,
            f"{control_type}-{position}": {"type": control_type, "position": position},
        }

    def add_layer_control(
        self,
        position: ControlPosition = "top-right",
        collapsed: bool = False,
        layers: list[str] | None = None,
    ) -> None:
        """Add an interactive collapsible layer control panel."""
        self.call_js_method(
            "addLayerControl",
            position=position,
            collapsed=collapsed,
            layers=layers,
        )
        self._controls = {
            **self._controls,
            "layer-control": {
                "type": "layer-control",
                "position": position,
                "collapsed": collapsed,
            },
        }

    def remove_layer_control(self) -> None:
        """Remove the layer control panel."""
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
        *,
        legend_dict: dict[str, str] | None = None,
        items: list[dict[str, str]] | None = None,
        position: ControlPosition = "bottom-right",
        name: str = "legend",
        **kwargs: Any,
    ) -> None:
        """Add a floating swatch legend overlay."""
        if legend_dict is not None:
            resolved_items = [{"label": k, "color": v} for k, v in legend_dict.items()]
        elif items is not None:
            resolved_items = list(items)
        else:
            lbls = list(labels or [])
            cols = list(colors or [])
            resolved_items = [
                {"label": lbl, "color": cols[i] if i < len(cols) else "#0078d4"}
                for i, lbl in enumerate(lbls)
            ]
        self.call_js_method(
            "addLegend", id=name, title=title, items=resolved_items, position=position
        )
        self._controls = {
            **self._controls,
            f"legend-{name}": {"type": "legend", "position": position},
        }

    def set_visibility(self, layer_id: str, visible: bool) -> None:
        """Show or hide a named layer."""
        lid = str(layer_id)
        self._update_layer_meta(lid, visible=bool(visible))
        self.call_js_method("setVisibility", lid, bool(visible))

    def set_opacity(self, layer_id: str, opacity: float) -> None:
        """Adjust opacity (0.0 to 1.0) for a named layer."""
        lid = str(layer_id)
        self._validate_opacity(opacity)
        self._update_layer_meta(lid, opacity=float(opacity))
        self.call_js_method("setOpacity", lid, float(opacity))

    def remove_layer(self, layer_id: str) -> None:
        """Remove a named layer or marker and its underlying data source."""
        lid = str(layer_id)
        meta = self._layers.get(lid)
        if isinstance(meta, dict) and meta.get("type") == "marker":
            self.remove_marker(lid)
            return
        self.call_js_method("removeLayer", lid)
        if lid in self._layers:
            updated = dict(self._layers)
            del updated[lid]
            self._layers = updated

    # -------------------------------------------------------------------------
    # Project Serialization & HTML Export
    # -------------------------------------------------------------------------

    def to_dict(self, include_calls: bool = True) -> dict[str, Any]:
        """Serialize this AzureMapsMap to a project spec (omitting subscription_key)."""
        spec = super().to_dict(include_calls=include_calls)
        spec["azuremaps_options"] = {
            "map_style": str(self.map_style),
            "pitch": float(self.pitch),
            "bearing": float(self.bearing),
            "language": str(self.language),
            "view": str(self.view),
            "sdk_version": str(self.sdk_version),
        }
        return spec

    @classmethod
    def from_dict(
        cls,
        spec: dict[str, Any],
        *,
        allow_plugins: bool = False,
    ) -> AzureMapsMap:
        """Restore an :class:`AzureMapsMap` including non-secret Azure settings."""
        widget = super().from_dict(spec, allow_plugins=allow_plugins)
        assert isinstance(widget, AzureMapsMap)
        opts = spec.get("azuremaps_options")
        if isinstance(opts, dict):
            if opts.get("map_style"):
                widget.map_style = str(opts["map_style"])
                widget.style = str(opts["map_style"])
            if opts.get("pitch") is not None:
                widget.pitch = float(opts["pitch"])
            if opts.get("bearing") is not None:
                widget.bearing = float(opts["bearing"]) % 360.0
            if opts.get("language"):
                widget.language = str(opts["language"])
            if opts.get("view"):
                widget.view = str(opts["view"])
            if opts.get("sdk_version"):
                widget.sdk_version = str(opts["sdk_version"])
        return widget

    def _to_html_for_capture(
        self,
        title: str = "Azure Maps",
        use_cdn: bool | None = None,
        cdn_url: str | None = None,
    ) -> str | None:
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
        title: str = "Azure Maps",
        use_cdn: bool | None = None,
        cdn_url: str | None = None,
        *,
        include_api_key: bool = False,
    ) -> str | None:
        """Export the map to standalone HTML with ``subscription_key`` redacted by default."""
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
        state = {
            "center": list(self.center),
            "zoom": float(self.zoom),
            "width": self.width,
            "height": self.height,
            "style": self.map_style,
            "map_style": self.map_style,
            "pitch": float(self.pitch),
            "bearing": float(self.bearing),
            "language": self.language,
            "view": self.view,
            "sdk_version": self.sdk_version,
            "subscription_key": (
                self.subscription_key if self._include_api_key_in_html else ""
            ),
            "layers": _redact_sensitive_mapping(dict(self._layers)),
            "controls": _redact_sensitive_mapping(dict(self._controls)),
            "js_calls": _redact_calls(self._get_export_js_calls()),
        }
        return self._generate_bundle_html(state)


__all__ = ["AZURE_MAPS_STYLES", "AzureMapsMap", "get_azure_maps_key"]
