"""Google Maps JavaScript API map widget implementation."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import traitlets

from .base import MapWidget, _redact_calls, _redact_sensitive_mapping
from .basemaps import get_basemap_url
from .handles import LayerHandle
from .mixins import RasterOverlayMixin
from .namespaces import SimpleControlsNamespace
from .typing import ControlPosition
from .utils import fetch_geojson, get_bounds, to_geojson

STATIC_DIR = Path(__file__).parent / "static"

GOOGLE_MAP_TYPES: frozenset[str] = frozenset(
    {"roadmap", "satellite", "hybrid", "terrain"}
)


def get_google_maps_api_key() -> str:
    """Return the Google Maps API key from the ``GOOGLE_MAPS_API_KEY`` environment variable."""
    return os.environ.get("GOOGLE_MAPS_API_KEY", "")


class GoogleMapsMap(RasterOverlayMixin, MapWidget):
    """Interactive map widget powered by the Google Maps JavaScript API.

    Loads Google's JavaScript API dynamically at runtime using a user-supplied
    API key (via ``api_key=...`` or the ``GOOGLE_MAPS_API_KEY`` environment
    variable). Supports roadmap/satellite/hybrid/terrain basemaps, XYZ tile
    overlays, GeoJSON data layers, XSS-safe markers and info windows, vector
    shapes, ground overlays, heatmaps, Traffic/Transit/Bicycling layers,
    Street View panoramas, 3D tilt/heading, and box/lasso selection.

    Security notes:
        - Restrict your ``GOOGLE_MAPS_API_KEY`` by HTTP referrer in Google
          Cloud Console and clear notebook outputs/widget state before
          committing ``.ipynb`` files, because ``api_key`` is a synced widget
          trait.
        - ``to_html()`` redacts ``api_key`` and URL secrets by default
          (``include_api_key=False``).
        - ``to_image()`` / ``to_pdf()`` capture a temporary ``file://`` page
          in headless Chromium, which does not send an HTTP ``Referer`` header;
          website-restricted keys will be rejected by Google during ``file://``
          static capture.

    Example:
        >>> from anymap_ts import GoogleMapsMap
        >>> m = GoogleMapsMap(center=[-122.4194, 37.7749], zoom=12, map_type="hybrid")
        >>> m.add_marker(-122.4194, 37.7749, popup="San Francisco")
        >>> m.set_traffic_layer(True)
        >>> m
    """

    _esm = STATIC_DIR / "googlemaps.js"
    _css = STATIC_DIR / "googlemaps.css"

    # Google Maps specific traits
    api_key = traitlets.Unicode("").tag(sync=True)
    map_id = traitlets.Unicode("").tag(sync=True)
    map_type = traitlets.Unicode("roadmap").tag(sync=True)
    tilt = traitlets.Float(0.0).tag(sync=True)
    heading = traitlets.Float(0.0).tag(sync=True)
    map_styles = traitlets.List(traitlets.Dict(), default_value=[]).tag(sync=True)
    traffic_enabled = traitlets.Bool(False).tag(sync=True)
    transit_enabled = traitlets.Bool(False).tag(sync=True)
    bicycling_enabled = traitlets.Bool(False).tag(sync=True)

    def __init__(
        self,
        center: tuple[float, float] | list[float] = (0.0, 0.0),
        zoom: float = 2.0,
        width: str = "100%",
        height: str = "600px",
        map_type: str = "roadmap",
        tilt: float = 0.0,
        heading: float = 0.0,
        api_key: str | None = None,
        map_id: str = "",
        map_styles: list[dict[str, Any]] | None = None,
        traffic: bool = False,
        transit: bool = False,
        bicycling: bool = False,
        **kwargs: Any,
    ) -> None:
        """Initialize a Google Maps widget.

        Args:
            center: Map center as ``(longitude, latitude)`` (anymap-ts convention).
            zoom: Initial zoom level.
            width: CSS width string.
            height: CSS height string.
            map_type: One of ``"roadmap"``, ``"satellite"``, ``"hybrid"``, or ``"terrain"``.
            tilt: Camera tilt angle in degrees (0 to 67.5; 3D tilt requires a vector ``map_id`` or satellite zoom).
            heading: Camera compass heading in degrees (0 to 360).
            api_key: Google Maps JavaScript API key (defaults to ``GOOGLE_MAPS_API_KEY`` env var).
            map_id: Optional Google Cloud Map ID for vector 3D maps and Cloud Styling.
            map_styles: Optional list of Google Maps JSON style rules (when ``map_id`` is not set).
            traffic: Show live Google Traffic layer on load.
            transit: Show Google Transit layer on load.
            bicycling: Show Google Bicycling layer on load.
            **kwargs: Additional ``MapWidget`` keyword arguments.
        """
        resolved_key = api_key if api_key is not None else get_google_maps_api_key()
        norm_map_type = self._validate_map_type(map_type)
        self._include_api_key_in_html = False
        super().__init__(
            center=list(center),
            zoom=float(zoom),
            width=width,
            height=height,
            style=norm_map_type,
            api_key=resolved_key,
            map_id=map_id,
            map_type=norm_map_type,
            tilt=float(tilt),
            heading=float(heading),
            map_styles=list(map_styles or []),
            traffic_enabled=bool(traffic),
            transit_enabled=bool(transit),
            bicycling_enabled=bool(bicycling),
            **kwargs,
        )

    @staticmethod
    def _validate_map_type(map_type: str) -> str:
        norm = map_type.strip().lower()
        if norm not in GOOGLE_MAP_TYPES:
            raise ValueError(
                f"Invalid Google Maps map_type {map_type!r}. Choose from {sorted(GOOGLE_MAP_TYPES)}."
            )
        return norm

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
    # View & Camera Controls
    # -------------------------------------------------------------------------

    def set_map_type(self, map_type: str) -> None:
        """Switch the base Google map type (``roadmap``, ``satellite``, ``hybrid``, ``terrain``)."""
        norm = self._validate_map_type(map_type)
        self.map_type = norm
        self.style = norm
        self.call_js_method("setMapType", norm)

    def set_tilt(self, tilt: float) -> None:
        """Set the map camera tilt angle in degrees."""
        self.tilt = float(tilt)
        self.call_js_method("setTilt", float(tilt))

    def set_heading(self, heading: float) -> None:
        """Set the map camera compass heading in degrees (0-360)."""
        self.heading = float(heading) % 360.0
        self.call_js_method("setHeading", self.heading)

    def set_map_styles(self, styles: list[dict[str, Any]] | None) -> None:
        """Apply custom Google Maps JSON styling rules (when not using a Cloud ``map_id``)."""
        self.map_styles = list(styles or [])
        self.call_js_method("setMapStyles", styles)

    def fly_to(
        self,
        lng: float,
        lat: float,
        zoom: float | None = None,
        duration: int = 2000,
        *,
        tilt: float | None = None,
        heading: float | None = None,
    ) -> None:
        """Pan smoothly to ``(lng, lat)`` with optional zoom, tilt, and heading.

        ``duration`` is accepted for cross-backend ``MapWidget`` API parity;
        Google Maps' ``panTo()`` manages its own transition timing.
        """
        kwargs: dict[str, Any] = {"duration": duration}
        if zoom is not None:
            kwargs["zoom"] = float(zoom)
        if tilt is not None:
            kwargs["tilt"] = float(tilt)
        if heading is not None:
            kwargs["heading"] = float(heading)
        self.call_js_method("flyTo", float(lng), float(lat), **kwargs)

    # -------------------------------------------------------------------------
    # Basemaps & Tile Overlays
    # -------------------------------------------------------------------------

    def add_basemap(
        self,
        basemap: str = "roadmap",
        opacity: float = 1.0,
        **kwargs: Any,
    ) -> LayerHandle | None:
        """Set a native Google map type or overlay an ``xyzservices`` XYZ basemap.

        Args:
            basemap: ``"roadmap"``, ``"satellite"``, ``"hybrid"``, ``"terrain"``,
                or any ``xyzservices`` basemap name (for example ``"OpenStreetMap"``,
                ``"CartoDB.Positron"``).
            opacity: Opacity (0-1) for XYZ tile basemap overlays.
            **kwargs: Additional options forwarded to ``add_tile_layer``.

        Returns:
            :class:`~anymap_ts.handles.LayerHandle` when adding an XYZ tile
            layer, or ``None`` when switching the native Google map type.
        """
        lower = basemap.strip().lower()
        if lower in GOOGLE_MAP_TYPES:
            self.set_map_type(lower)
            return None
        url, _attribution = get_basemap_url(basemap)
        return self.add_tile_layer(url, name=basemap, opacity=opacity, **kwargs)

    def add_tile_layer(
        self,
        url: str,
        name: str | None = None,
        opacity: float = 1.0,
        min_zoom: int = 0,
        max_zoom: int = 20,
        *,
        visible: bool = True,
        **kwargs: Any,
    ) -> LayerHandle:
        """Overlay an XYZ raster tile layer on top of Google Maps."""
        self._validate_opacity(opacity)
        layer_id = name or self._next_id("tile")
        self.call_js_method(
            "addTileLayer",
            url,
            name=layer_id,
            opacity=float(opacity),
            minZoom=int(min_zoom),
            maxZoom=int(max_zoom),
            **kwargs,
        )
        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "tile",
                "url": url,
                "opacity": float(opacity),
                "visible": bool(visible),
            },
        }
        if not visible:
            self.set_visibility(layer_id, False)
        return LayerHandle(self, layer_id)

    # -------------------------------------------------------------------------
    # Vector / GeoJSON Layers
    # -------------------------------------------------------------------------

    def add_geojson(
        self,
        data: Any,
        style: dict[str, Any] | None = None,
        name: str | None = None,
        fit_bounds: bool = True,
        popup_properties: list[str] | bool = True,
        *,
        visible: bool = True,
        **kwargs: Any,
    ) -> LayerHandle:
        """Add GeoJSON, GeoDataFrame, DataFrame, or vector file as a Google Maps Data layer."""
        geojson = to_geojson(data)
        if geojson.get("type") == "url":
            geojson = fetch_geojson(geojson["url"])
        layer_id = name or self._next_id("geojson")
        bounds = get_bounds(geojson) if fit_bounds else None
        self.call_js_method(
            "addGeoJSON",
            data=geojson,
            name=layer_id,
            style=style or {},
            fitBounds=fit_bounds,
            bounds=bounds,
            popupProperties=popup_properties,
            **kwargs,
        )
        meta: dict[str, Any] = {
            "id": layer_id,
            "type": "geojson",
            "style": dict(style or {}),
            "visible": bool(visible),
        }
        if bounds is not None:
            meta["bounds"] = bounds
        self._layers = {
            **self._layers,
            layer_id: meta,
        }
        if not visible:
            self.set_visibility(layer_id, False)
        return LayerHandle(self, layer_id)

    def add_vector(
        self,
        data: Any,
        style: dict[str, Any] | None = None,
        name: str | None = None,
        fit_bounds: bool = True,
        popup_properties: list[str] | bool = True,
        *,
        visible: bool = True,
        **kwargs: Any,
    ) -> LayerHandle:
        """Alias for :meth:`add_geojson` accepting any vector input supported by ``to_geojson``."""
        return self.add_geojson(
            data,
            style=style,
            name=name,
            fit_bounds=fit_bounds,
            popup_properties=popup_properties,
            visible=visible,
            **kwargs,
        )

    # -------------------------------------------------------------------------
    # Markers & Popups
    # -------------------------------------------------------------------------

    def add_marker(
        self,
        lng: float,
        lat: float,
        popup: str | None = None,
        tooltip: str | None = None,
        title: str | None = None,
        label: str | None = None,
        draggable: bool = False,
        marker_id: str | None = None,
        allow_html: bool = False,
        *,
        name: str | None = None,
    ) -> LayerHandle:
        """Add a marker at ``(lng, lat)`` with optional XSS-safe popup InfoWindow."""
        if name is not None and marker_id is not None:
            raise ValueError("Pass either 'name' or 'marker_id', not both")
        mid = name or marker_id or self._next_id("marker")
        self.call_js_method(
            "addMarker",
            float(lng),
            float(lat),
            id=mid,
            popup=popup,
            tooltip=tooltip,
            title=title,
            label=label,
            draggable=bool(draggable),
            allowHtml=bool(allow_html),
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

    def add_markers(self, markers: list[dict[str, Any]]) -> list[LayerHandle]:
        """Add multiple markers from a list of dicts with ``lng``/``lon`` and ``lat`` keys."""
        ids: list[LayerHandle] = []
        for item in markers:
            lng = item.get("lng", item.get("lon", item.get("longitude")))
            lat = item.get("lat", item.get("latitude"))
            if lng is None or lat is None:
                continue
            ids.append(
                self.add_marker(
                    float(lng),
                    float(lat),
                    popup=item.get("popup"),
                    tooltip=item.get("tooltip"),
                    title=item.get("title"),
                    label=item.get("label"),
                    draggable=bool(item.get("draggable", False)),
                    marker_id=item.get("marker_id"),
                    name=item.get("name"),
                    allow_html=bool(item.get("allow_html", False)),
                )
            )
        return ids

    def remove_marker(self, marker_id: str) -> None:
        """Remove a marker by ID."""
        mid = str(marker_id)
        meta = self._layers.get(mid)
        if isinstance(meta, dict) and meta.get("type") == "marker":
            layers = dict(self._layers)
            del layers[mid]
            self._layers = layers
        self.call_js_method("removeMarker", mid)

    def show_popup(
        self,
        lng: float,
        lat: float,
        content: str,
        allow_html: bool = False,
    ) -> None:
        """Open a Google Maps InfoWindow at ``(lng, lat)``."""
        self.call_js_method(
            "showPopup",
            float(lng),
            float(lat),
            content,
            allowHtml=bool(allow_html),
        )

    # -------------------------------------------------------------------------
    # Shapes, GroundOverlay & Heatmap
    # -------------------------------------------------------------------------

    def add_polyline(
        self,
        coordinates: list[list[float] | tuple[float, float]],
        name: str | None = None,
        color: str = "#2563eb",
        weight: float = 3.0,
        opacity: float = 0.9,
    ) -> LayerHandle:
        """Add a polyline from ``[[lng, lat], ...]`` coordinates."""
        self._validate_opacity(opacity)
        layer_id = name or self._next_id("polyline")
        coords = [[float(c[0]), float(c[1])] for c in coordinates]
        self.call_js_method(
            "addPolyline",
            name=layer_id,
            coordinates=coords,
            color=color,
            weight=float(weight),
            opacity=float(opacity),
        )
        meta: dict[str, Any] = {
            "id": layer_id,
            "type": "polyline",
            "opacity": float(opacity),
            "visible": True,
        }
        if coords:
            lngs = [c[0] for c in coords]
            lats = [c[1] for c in coords]
            meta["bounds"] = [min(lngs), min(lats), max(lngs), max(lats)]
        self._layers = {**self._layers, layer_id: meta}
        return LayerHandle(self, layer_id)

    def add_polygon(
        self,
        coordinates: list[list[float] | tuple[float, float]],
        name: str | None = None,
        color: str = "#2563eb",
        fill_color: str = "#3b82f6",
        weight: float = 2.0,
        opacity: float = 0.9,
        fill_opacity: float = 0.35,
    ) -> LayerHandle:
        """Add a polygon from ``[[lng, lat], ...]`` ring coordinates."""
        self._validate_opacity(opacity)
        self._validate_opacity(fill_opacity, "fill_opacity")
        layer_id = name or self._next_id("polygon")
        coords = [[float(c[0]), float(c[1])] for c in coordinates]
        self.call_js_method(
            "addPolygon",
            name=layer_id,
            coordinates=coords,
            color=color,
            fillColor=fill_color,
            weight=float(weight),
            opacity=float(opacity),
            fillOpacity=float(fill_opacity),
        )
        meta: dict[str, Any] = {
            "id": layer_id,
            "type": "polygon",
            "opacity": float(opacity),
            "visible": True,
        }
        if coords:
            lngs = [c[0] for c in coords]
            lats = [c[1] for c in coords]
            meta["bounds"] = [min(lngs), min(lats), max(lngs), max(lats)]
        self._layers = {**self._layers, layer_id: meta}
        return LayerHandle(self, layer_id)

    def add_circle(
        self,
        lng: float,
        lat: float,
        radius: float = 1000.0,
        name: str | None = None,
        color: str = "#2563eb",
        fill_color: str = "#3b82f6",
        weight: float = 2.0,
        opacity: float = 0.9,
        fill_opacity: float = 0.35,
    ) -> LayerHandle:
        """Add a geographic circle centered at ``(lng, lat)`` with ``radius`` in meters."""
        self._validate_opacity(opacity)
        self._validate_opacity(fill_opacity, "fill_opacity")
        layer_id = name or self._next_id("circle")
        self.call_js_method(
            "addCircle",
            name=layer_id,
            lng=float(lng),
            lat=float(lat),
            radius=float(radius),
            color=color,
            fillColor=fill_color,
            weight=float(weight),
            opacity=float(opacity),
            fillOpacity=float(fill_opacity),
        )
        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "circle",
                "opacity": float(opacity),
                "visible": True,
            },
        }
        return LayerHandle(self, layer_id)

    def add_rectangle(
        self,
        bounds: list[float] | tuple[float, float, float, float],
        name: str | None = None,
        color: str = "#2563eb",
        fill_color: str = "#3b82f6",
        weight: float = 2.0,
        opacity: float = 0.9,
        fill_opacity: float = 0.3,
    ) -> LayerHandle:
        """Add a geographic rectangle for ``[west, south, east, north]``."""
        self._validate_opacity(opacity)
        self._validate_opacity(fill_opacity, "fill_opacity")
        layer_id = name or self._next_id("rectangle")
        norm_bounds = [float(b) for b in bounds]
        self.call_js_method(
            "addRectangle",
            name=layer_id,
            bounds=norm_bounds,
            color=color,
            fillColor=fill_color,
            weight=float(weight),
            opacity=float(opacity),
            fillOpacity=float(fill_opacity),
        )
        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "rectangle",
                "bounds": norm_bounds,
                "opacity": float(opacity),
                "visible": True,
            },
        }
        return LayerHandle(self, layer_id)

    def add_image_overlay(
        self,
        url: str,
        bounds: list[float] | tuple[float, float, float, float],
        name: str | None = None,
        opacity: float = 0.85,
        *,
        visible: bool = True,
    ) -> LayerHandle:
        """Overlay a georeferenced image (``GroundOverlay``) across ``[west, south, east, north]``."""
        self._validate_opacity(opacity)
        layer_id = name or self._next_id("image")
        norm_bounds = [float(b) for b in bounds]
        self.call_js_method(
            "addImageOverlay",
            name=layer_id,
            url=url,
            bounds=norm_bounds,
            opacity=float(opacity),
        )
        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "image",
                "url": url,
                "bounds": norm_bounds,
                "opacity": float(opacity),
                "visible": bool(visible),
            },
        }
        if not visible:
            self.set_visibility(layer_id, False)
        return LayerHandle(self, layer_id)

    def add_image_layer(
        self,
        url: str,
        bounds: list[float] | tuple[float, float, float, float] | None = None,
        *,
        coordinates: list[list[float]] | None = None,
        name: str | None = None,
        opacity: float = 0.85,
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

    def add_heatmap(
        self,
        data: list[list[float] | tuple[float, ...]],
        name: str | None = None,
        radius: float = 20.0,
        opacity: float = 0.7,
        max_intensity: float | None = None,
        dissipating: bool = True,
        *,
        visible: bool = True,
    ) -> LayerHandle:
        """Add a Google Maps Visualization HeatmapLayer from ``[[lng, lat] | [lng, lat, weight], ...]``."""
        self._validate_opacity(opacity)
        layer_id = name or self._next_id("heatmap")
        normalized = [
            (
                [float(p[0]), float(p[1]), float(p[2])]
                if len(p) >= 3
                else [float(p[0]), float(p[1])]
            )
            for p in data
        ]
        self.call_js_method(
            "addHeatmap",
            name=layer_id,
            data=normalized,
            radius=float(radius),
            opacity=float(opacity),
            maxIntensity=float(max_intensity) if max_intensity is not None else None,
            dissipating=bool(dissipating),
        )
        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "heatmap",
                "opacity": float(opacity),
                "visible": bool(visible),
            },
        }
        if not visible:
            self.set_visibility(layer_id, False)
        return LayerHandle(self, layer_id)

    # -------------------------------------------------------------------------
    # Google Native Layers & Street View
    # -------------------------------------------------------------------------

    def set_traffic_layer(self, visible: bool = True) -> None:
        """Toggle the live Google Traffic layer."""
        self.traffic_enabled = bool(visible)
        self.call_js_method("setTrafficLayer", visible=bool(visible))

    def set_transit_layer(self, visible: bool = True) -> None:
        """Toggle the Google Transit layer."""
        self.transit_enabled = bool(visible)
        self.call_js_method("setTransitLayer", visible=bool(visible))

    def set_bicycling_layer(self, visible: bool = True) -> None:
        """Toggle the Google Bicycling layer."""
        self.bicycling_enabled = bool(visible)
        self.call_js_method("setBicyclingLayer", visible=bool(visible))

    def set_street_view(
        self,
        lng: float | None = None,
        lat: float | None = None,
        heading: float = 0.0,
        pitch: float = 0.0,
        visible: bool = True,
    ) -> None:
        """Show or hide Google Street View at ``(lng, lat)``."""
        kwargs: dict[str, Any] = {
            "visible": bool(visible),
            "heading": float(heading),
            "pitch": float(pitch),
        }
        if lng is not None and lat is not None:
            kwargs["lng"] = float(lng)
            kwargs["lat"] = float(lat)
        self.call_js_method("setStreetView", **kwargs)

    # -------------------------------------------------------------------------
    # Layer Management & UI Controls
    # -------------------------------------------------------------------------

    def set_visibility(self, layer_id: str, visible: bool) -> None:
        """Toggle visibility of a tracked overlay layer."""
        lid = str(layer_id)
        self._update_layer_meta(lid, visible=bool(visible))
        self.call_js_method("setVisibility", lid, bool(visible))

    def set_opacity(self, layer_id: str, opacity: float) -> None:
        """Set opacity (0.0 to 1.0) of a tracked overlay layer."""
        lid = str(layer_id)
        clamped = self._clamp_opacity(opacity)
        self._update_layer_meta(lid, opacity=clamped)
        self.call_js_method("setOpacity", lid, clamped)

    def remove_layer(self, layer_id: str) -> None:
        """Remove a tracked overlay layer or marker by ID."""
        lid = str(layer_id)
        meta = self._layers.get(lid)
        if isinstance(meta, dict) and meta.get("type") == "marker":
            self.remove_marker(lid)
            return
        if lid in self._layers:
            layers = dict(self._layers)
            del layers[lid]
            self._layers = layers
        self.call_js_method("removeLayer", lid)

    def add_layer_control(
        self,
        position: ControlPosition = "top-right",
        collapsed: bool = False,
        layers: list[str] | None = None,
    ) -> None:
        """Add an interactive collapsible overlay layer control panel."""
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
        """Remove the layer toggle panel."""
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
        items: list[dict[str, str]] | None = None,
        position: ControlPosition = "bottom-right",
        name: str = "legend",
        *,
        legend_dict: dict[str, str] | None = None,
    ) -> str:
        """Add a map legend overlay."""
        if legend_dict is not None:
            resolved_items = [
                {"label": str(k), "color": str(v)} for k, v in legend_dict.items()
            ]
        elif items is not None:
            resolved_items = list(items)
        else:
            labels = labels or []
            colors = colors or []
            resolved_items = [
                {"label": lbl, "color": col} for lbl, col in zip(labels, colors)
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

    # -------------------------------------------------------------------------
    # Project Serialization & HTML Export (API key redacted by default)
    # -------------------------------------------------------------------------

    def to_dict(self, include_calls: bool = True) -> dict[str, Any]:
        """Serialize this Google Maps widget without exposing ``api_key``."""
        spec = super().to_dict(include_calls=include_calls)
        spec["googlemaps_options"] = {
            "map_type": str(self.map_type),
            "tilt": float(self.tilt),
            "heading": float(self.heading),
            "map_id": str(self.map_id),
            "map_styles": list(self.map_styles),
            "traffic": bool(self.traffic_enabled),
            "transit": bool(self.transit_enabled),
            "bicycling": bool(self.bicycling_enabled),
        }
        return spec

    @classmethod
    def from_dict(
        cls,
        spec: dict[str, Any],
        *,
        allow_plugins: bool = False,
    ) -> GoogleMapsMap:
        """Restore a :class:`GoogleMapsMap` including non-secret Google settings."""
        widget = super().from_dict(spec, allow_plugins=allow_plugins)
        assert isinstance(widget, GoogleMapsMap)
        opts = spec.get("googlemaps_options")
        if isinstance(opts, dict):
            if "map_type" in opts and opts["map_type"]:
                norm = cls._validate_map_type(str(opts["map_type"]))
                widget.map_type = norm
                widget.style = norm
            if "tilt" in opts and opts["tilt"] is not None:
                widget.tilt = float(opts["tilt"])
            if "heading" in opts and opts["heading"] is not None:
                widget.heading = float(opts["heading"]) % 360.0
            if "map_id" in opts and opts["map_id"] is not None:
                widget.map_id = str(opts["map_id"])
            if "map_styles" in opts and isinstance(opts["map_styles"], list):
                widget.map_styles = list(opts["map_styles"])
            if "traffic" in opts:
                widget.traffic_enabled = bool(opts["traffic"])
            if "transit" in opts:
                widget.transit_enabled = bool(opts["transit"])
            if "bicycling" in opts:
                widget.bicycling_enabled = bool(opts["bicycling"])
        elif (
            isinstance(spec.get("style"), str)
            and spec["style"].lower() in GOOGLE_MAP_TYPES
        ):
            norm = cls._validate_map_type(spec["style"])
            widget.map_type = norm
            widget.style = norm
        return widget

    def _to_html_for_capture(
        self,
        title: str = "Google Maps",
        use_cdn: bool | None = None,
        cdn_url: str | None = None,
    ) -> str | None:
        """Internal HTML export including ``api_key`` for short-lived Playwright PNG/PDF capture."""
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
        title: str = "Google Maps",
        use_cdn: bool | None = None,
        cdn_url: str | None = None,
        *,
        include_api_key: bool = False,
    ) -> str | None:
        """Export the map to standalone HTML.

        For safety, ``api_key`` is omitted from exported HTML by default so a
        Google Cloud key is not accidentally committed or published. Pass
        ``include_api_key=True`` only when exporting with a domain-restricted key
        or for local preview.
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
        """Generate standalone HTML for Google Maps using the built bundle."""
        state = {
            "center": self.center,
            "zoom": self.zoom,
            "width": self.width,
            "height": self.height,
            "map_type": self.map_type,
            "tilt": self.tilt,
            "heading": self.heading,
            "map_id": self.map_id,
            "map_styles": self.map_styles,
            "traffic_enabled": self.traffic_enabled,
            "transit_enabled": self.transit_enabled,
            "bicycling_enabled": self.bicycling_enabled,
            "api_key": self.api_key if self._include_api_key_in_html else "",
            "layers": _redact_sensitive_mapping(dict(self._layers)),
            "controls": _redact_sensitive_mapping(dict(self._controls)),
            "js_calls": _redact_calls(self._get_export_js_calls()),
        }
        return self._generate_bundle_html(state)


__all__ = ["GOOGLE_MAP_TYPES", "GoogleMapsMap", "get_google_maps_api_key"]
