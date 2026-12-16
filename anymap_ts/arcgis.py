"""ArcGIS Maps SDK for JavaScript (4.x) map widget implementation."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import traitlets

from .base import (
    MapWidget,
    _redact_calls,
    _redact_sensitive_mapping,
    _redact_url_secrets,
)
from .basemaps import get_basemap_url
from .handles import LayerHandle
from .namespaces import ArcGISControlsNamespace
from .typing import ControlPosition
from .utils import fetch_geojson, get_bounds, to_geojson

STATIC_DIR = Path(__file__).parent / "static"

_SDK_VERSION_RE = re.compile(r"\d+(?:\.\d+){0,2}")


def _validate_sdk_version(version: str) -> str:
    cleaned = str(version or "").strip()
    if not _SDK_VERSION_RE.fullmatch(cleaned):
        raise ValueError(
            f"Invalid ArcGIS sdk_version {version!r}; expected numeric version like '4.32'."
        )
    return cleaned


ARCGIS_PUBLIC_BASEMAPS: frozenset[str] = frozenset(
    {
        "osm",
        "streets",
        "streets-vector",
        "streets-navigation-vector",
        "streets-night-vector",
        "streets-relief-vector",
        "topo",
        "topo-vector",
        "satellite",
        "hybrid",
        "terrain",
        "gray",
        "gray-vector",
        "dark-gray",
        "dark-gray-vector",
        "oceans",
        "national-geographic",
    }
)


def get_arcgis_api_key() -> str:
    """Return the ArcGIS API key from the ``ARCGIS_API_KEY`` environment variable."""
    return os.environ.get("ARCGIS_API_KEY", "")


class ArcGISMap(MapWidget):
    """Interactive 2D/3D GIS map powered by the ArcGIS Maps SDK for JavaScript.

    Loads Esri's ArcGIS Maps SDK (4.x) dynamically from ``js.arcgis.com`` at
    runtime (zero proprietary SDK code bundled). Works out of the box with
    public basemaps (``"osm"``, ``"topo-vector"``, ``"satellite"``,
    ``"hybrid"``, ``"gray-vector"``, ``"dark-gray-vector"``) and public ArcGIS
    FeatureServer/MapServer/VectorTileServer/WMS services. Pass ``api_key=...``
    or set ``ARCGIS_API_KEY`` for ``arcgis/*`` basemaps and private Portal items.

    Security notes:
        - ``to_html()`` redacts ``api_key`` and URL query secrets by default
          (``include_api_key=False``).
        - Because ``api_key`` is a synced widget trait for browser rendering,
          restrict keys by HTTP referrer and clear notebook outputs/widget
          state before committing ``.ipynb`` files.

    Example:
        >>> from anymap_ts import ArcGISMap
        >>> m = ArcGISMap(center=[-122.4194, 37.7749], zoom=11, basemap="topo-vector")
        >>> m.add_layer_control()
        >>> m
    """

    _esm = STATIC_DIR / "arcgis.js"
    _css = STATIC_DIR / "arcgis.css"

    api_key = traitlets.Unicode("").tag(sync=True)
    basemap = traitlets.Unicode("topo-vector").tag(sync=True)
    scene = traitlets.Bool(False).tag(sync=True)
    ground = traitlets.Unicode("").tag(sync=True)
    theme = traitlets.Unicode("light").tag(sync=True)
    webmap_id = traitlets.Unicode("").tag(sync=True)
    portal_url = traitlets.Unicode("").tag(sync=True)
    sdk_version = traitlets.Unicode("4.32").tag(sync=True)
    tilt = traitlets.Float(0.0).tag(sync=True)
    heading = traitlets.Float(0.0).tag(sync=True)

    def __init__(
        self,
        center: tuple[float, float] | list[float] = (0.0, 20.0),
        zoom: float = 2.0,
        width: str = "100%",
        height: str = "600px",
        *,
        basemap: str = "topo-vector",
        scene: bool = False,
        ground: str | None = None,
        theme: str = "light",
        api_key: str | None = None,
        webmap_id: str = "",
        portal_url: str = "",
        sdk_version: str = "4.32",
        tilt: float = 0.0,
        heading: float = 0.0,
        **kwargs: Any,
    ) -> None:
        resolved_key = api_key if api_key is not None else get_arcgis_api_key()
        resolved_ground = (
            ground if ground is not None else ("world-elevation" if scene else "")
        )
        norm_theme = "dark" if str(theme).strip().lower() == "dark" else "light"
        validated_sdk_version = _validate_sdk_version(sdk_version or "4.32")
        self._include_api_key_in_html: bool = False

        super().__init__(
            center=[float(center[0]), float(center[1])],
            zoom=float(zoom),
            width=width,
            height=height,
            style=str(basemap),
            api_key=resolved_key,
            basemap=str(basemap),
            scene=bool(scene),
            ground=str(resolved_ground),
            theme=norm_theme,
            webmap_id=str(webmap_id or ""),
            portal_url=str(portal_url or ""),
            sdk_version=validated_sdk_version,
            tilt=float(tilt),
            heading=float(heading),
            **kwargs,
        )

    # -------------------------------------------------------------------------
    # Bound Namespaces
    # -------------------------------------------------------------------------

    @property
    def controls(self) -> ArcGISControlsNamespace:
        """Bound accessor for Esri layer, legend, basemap gallery, and search widgets."""
        ns = self.__dict__.get("_controls_ns")
        if ns is None:
            ns = ArcGISControlsNamespace(self)
            self.__dict__["_controls_ns"] = ns
        return ns

    # -------------------------------------------------------------------------
    # View & Basemaps
    # -------------------------------------------------------------------------

    def set_basemap(self, basemap: str) -> None:
        """Set the ArcGIS basemap ID (e.g. ``"osm"``, ``"topo-vector"``, ``"satellite"``, ``"hybrid"``)."""
        self.basemap = str(basemap)
        self.style = str(basemap)
        self.call_js_method("setBasemap", str(basemap))

    def fly_to(
        self,
        lng: float,
        lat: float,
        zoom: float | None = None,
        duration: int = 1200,
        *,
        tilt: float | None = None,
        heading: float | None = None,
    ) -> None:
        """Animate the view camera to ``(lng, lat)``."""
        kwargs: dict[str, Any] = {"duration": int(duration)}
        if zoom is not None:
            kwargs["zoom"] = float(zoom)
        if tilt is not None:
            self.tilt = float(tilt)
            kwargs["tilt"] = float(tilt)
        if heading is not None:
            self.heading = float(heading) % 360.0
            kwargs["heading"] = self.heading
        self.call_js_method("flyTo", float(lng), float(lat), **kwargs)

    def add_basemap(
        self, basemap: str = "topo-vector", **kwargs: Any
    ) -> LayerHandle | str:
        """Set a built-in ArcGIS basemap or add an ``xyzservices`` tile layer."""
        norm = basemap.strip().lower()
        if norm in ARCGIS_PUBLIC_BASEMAPS or norm.startswith("arcgis/"):
            self.set_basemap(basemap)
            return basemap
        url, attribution = get_basemap_url(basemap)
        layer_name = str(kwargs.pop("name", basemap))
        return self.add_tile_layer(
            url,
            name=layer_name,
            attribution=str(kwargs.pop("attribution", attribution)),
            **kwargs,
        )

    # -------------------------------------------------------------------------
    # ArcGIS Enterprise & Web Layers
    # -------------------------------------------------------------------------

    def add_tile_layer(
        self,
        url: str,
        name: str | None = None,
        attribution: str = "",
        opacity: float = 1.0,
        visible: bool = True,
    ) -> LayerHandle:
        """Add an XYZ tile layer via Esri ``WebTileLayer``."""
        self._validate_opacity(opacity)
        layer_id = name or self._next_id("tile")
        self.call_js_method(
            "addTileLayer",
            url,
            name=layer_id,
            attribution=attribution,
            opacity=float(opacity),
            visible=bool(visible),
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
        return LayerHandle(self, layer_id)

    def add_feature_layer(
        self,
        url: str,
        name: str | None = None,
        *,
        definition_expression: str | None = None,
        out_fields: list[str] | None = None,
        renderer: dict[str, Any] | None = None,
        popup_template: dict[str, Any] | None = None,
        opacity: float = 1.0,
        visible: bool = True,
    ) -> LayerHandle:
        """Add an ArcGIS FeatureServer or MapServer sublayer via ``FeatureLayer``."""
        self._validate_opacity(opacity)
        layer_id = name or self._next_id("feature")
        kwargs: dict[str, Any] = {
            "name": layer_id,
            "opacity": float(opacity),
            "visible": bool(visible),
        }
        if definition_expression:
            kwargs["definitionExpression"] = definition_expression
        if out_fields is not None:
            kwargs["outFields"] = list(out_fields)
        if renderer is not None:
            kwargs["renderer"] = renderer
        if popup_template is not None:
            kwargs["popupTemplate"] = popup_template
        self.call_js_method("addFeatureLayer", url, **kwargs)
        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "feature",
                "url": url,
                "opacity": float(opacity),
                "visible": bool(visible),
            },
        }
        return LayerHandle(self, layer_id)

    def add_map_image_layer(
        self,
        url: str,
        name: str | None = None,
        opacity: float = 1.0,
        visible: bool = True,
    ) -> LayerHandle:
        """Add a dynamic ArcGIS MapServer layer via ``MapImageLayer``."""
        self._validate_opacity(opacity)
        layer_id = name or self._next_id("mapimage")
        self.call_js_method(
            "addMapImageLayer",
            url,
            name=layer_id,
            opacity=float(opacity),
            visible=bool(visible),
        )
        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "mapimage",
                "url": url,
                "opacity": float(opacity),
                "visible": bool(visible),
            },
        }
        return LayerHandle(self, layer_id)

    def add_tile_service_layer(
        self,
        url: str,
        name: str | None = None,
        opacity: float = 1.0,
        visible: bool = True,
    ) -> LayerHandle:
        """Add a cached ArcGIS REST MapServer tile service via ``TileLayer``."""
        self._validate_opacity(opacity)
        layer_id = name or self._next_id("tileservice")
        self.call_js_method(
            "addTileServiceLayer",
            url,
            name=layer_id,
            opacity=float(opacity),
            visible=bool(visible),
        )
        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "tileservice",
                "url": url,
                "opacity": float(opacity),
                "visible": bool(visible),
            },
        }
        return LayerHandle(self, layer_id)

    def add_vector_tile_layer(
        self,
        url: str,
        name: str | None = None,
        opacity: float = 1.0,
        visible: bool = True,
    ) -> LayerHandle:
        """Add an ArcGIS VectorTileServer layer via ``VectorTileLayer``."""
        self._validate_opacity(opacity)
        layer_id = name or self._next_id("vectortile")
        self.call_js_method(
            "addVectorTileLayer",
            url,
            name=layer_id,
            opacity=float(opacity),
            visible=bool(visible),
        )
        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "vectortile",
                "url": url,
                "opacity": float(opacity),
                "visible": bool(visible),
            },
        }
        return LayerHandle(self, layer_id)

    def add_wms_layer(
        self,
        url: str,
        layers: str | list[str] | None = None,
        name: str | None = None,
        opacity: float = 1.0,
        visible: bool = True,
    ) -> LayerHandle:
        """Add an OGC WMS service via Esri ``WMSLayer``."""
        self._validate_opacity(opacity)
        layer_id = name or self._next_id("wms")
        self.call_js_method(
            "addWmsLayer",
            url,
            name=layer_id,
            layers=layers,
            opacity=float(opacity),
            visible=bool(visible),
        )
        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "wms",
                "url": url,
                "opacity": float(opacity),
                "visible": bool(visible),
            },
        }
        return LayerHandle(self, layer_id)

    # -------------------------------------------------------------------------
    # GeoJSON & Markers
    # -------------------------------------------------------------------------

    def add_geojson(
        self,
        data: dict[str, Any] | str | Path,
        name: str | None = None,
        *,
        renderer: dict[str, Any] | None = None,
        opacity: float = 0.85,
        visible: bool = True,
        fit_bounds: bool = True,
        popup_properties: list[str] | bool = True,
    ) -> LayerHandle:
        """Add GeoJSON data as an ArcGIS ``GeoJSONLayer``."""
        self._validate_opacity(opacity)
        if isinstance(data, str) and (
            data.startswith("http://") or data.startswith("https://")
        ):
            fc = fetch_geojson(data)
        else:
            fc = to_geojson(data)
        layer_id = name or self._next_id("geojson")
        bounds = get_bounds(fc) if fit_bounds else None
        self.call_js_method(
            "addGeoJSON",
            data=fc,
            name=layer_id,
            renderer=renderer,
            opacity=float(opacity),
            visible=bool(visible),
            fitBounds=bool(fit_bounds),
            popupProperties=popup_properties,
        )
        meta: dict[str, Any] = {
            "id": layer_id,
            "type": "geojson",
            "opacity": float(opacity),
            "visible": bool(visible),
        }
        if bounds is not None:
            meta["bounds"] = bounds
        else:
            self._register_lazy_bounds(layer_id, fc)
        self._layers = {
            **self._layers,
            layer_id: meta,
        }
        return LayerHandle(self, layer_id)

    def add_vector(
        self,
        data: Any,
        name: str | None = None,
        **kwargs: Any,
    ) -> LayerHandle:
        """Add vector data (GeoDataFrame, GeoJSON, Shapefile, etc.)."""
        return self.add_geojson(data, name=name, **kwargs)

    def add_marker(
        self,
        lng: float,
        lat: float,
        popup: str | None = None,
        title: str | None = None,
        color: str = "#ef4444",
        size: float = 10.0,
        marker_id: str | None = None,
        tooltip: str | None = None,
        *,
        name: str | None = None,
        **kwargs: Any,
    ) -> LayerHandle:
        """Add a point marker on the Esri ``GraphicsLayer``."""
        if name is not None and marker_id is not None:
            raise ValueError("Pass either 'name' or 'marker_id', not both")
        mid = name or marker_id or self._next_id("marker")
        resolved_title = title or tooltip or "Marker"
        self.call_js_method(
            "addMarker",
            id=mid,
            lng=float(lng),
            lat=float(lat),
            popup=popup,
            title=resolved_title,
            color=color,
            size=float(size),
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

    # -------------------------------------------------------------------------
    # Layer Management & Esri Widgets
    # -------------------------------------------------------------------------

    def set_visibility(self, layer_id: str, visible: bool) -> None:
        """Show or hide a layer."""
        lid = str(layer_id)
        self._update_layer_meta(lid, visible=bool(visible))
        self.call_js_method("setVisibility", lid, bool(visible))

    def set_opacity(self, layer_id: str, opacity: float) -> None:
        """Set layer opacity in ``[0.0, 1.0]`` (clamped for backwards compatibility)."""
        lid = str(layer_id)
        clamped = max(0.0, min(1.0, float(opacity)))
        self._update_layer_meta(lid, opacity=clamped)
        self.call_js_method("setOpacity", lid, clamped)

    def remove_layer(self, layer_id: str) -> None:
        """Remove a layer or marker by ID."""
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

    def add_layer_control(
        self,
        position: ControlPosition = "top-right",
        collapsed: bool = True,
        layers: list[str] | None = None,
    ) -> None:
        """Add an interactive collapsible layer control panel."""
        self.call_js_method(
            "addLayerControl",
            position=position,
            collapsed=bool(collapsed),
            layers=layers,
        )
        self._controls = {
            **self._controls,
            "layer-control": {
                "type": "layer-control",
                "position": position,
                "collapsed": bool(collapsed),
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
        title: str | None = None,
        labels: list[str] | None = None,
        colors: list[str] | None = None,
        position: ControlPosition = "bottom-right",
        collapsed: bool = False,
        name: str = "legend",
        items: dict[str, str] | list[dict[str, str]] | None = None,
        *,
        legend_dict: dict[str, str] | None = None,
        **kwargs: Any,
    ) -> None:
        """Add the Esri ``Legend`` widget.

        Accepts ``title``, ``labels``, ``colors``, ``legend_dict``, and ``items``
        for API compatibility with ``MapWidget`` and ``ai_control``. Passing a
        corner name positionally (e.g. ``add_legend("bottom-left")``) is treated
        as ``position``.
        """
        valid_corners = {
            "top-left",
            "top-right",
            "bottom-left",
            "bottom-right",
            "manual",
        }
        resolved_position: str = position
        resolved_title = title
        resolved_items: dict[str, str] | list[dict[str, str]] | None = (
            legend_dict if legend_dict is not None else items
        )
        if (
            title is not None
            and labels is None
            and colors is None
            and resolved_items is None
            and title.strip().lower() in valid_corners
        ):
            resolved_position = title.strip().lower()
            resolved_title = None
        self.call_js_method(
            "addLegend",
            id=name,
            position=resolved_position,
            collapsed=bool(collapsed),
            title=resolved_title,
            labels=labels,
            colors=colors,
            items=resolved_items,
        )
        self._controls = {
            **self._controls,
            f"legend-{name}": {"type": "legend", "position": resolved_position},
        }

    def add_basemap_gallery(
        self,
        position: ControlPosition = "top-right",
        collapsed: bool = True,
    ) -> None:
        """Add the Esri ``BasemapGallery`` widget."""
        self.call_js_method(
            "addBasemapGallery", position=position, collapsed=bool(collapsed)
        )
        self._controls = {
            **self._controls,
            "basemap-gallery": {"type": "basemap-gallery", "position": position},
        }

    def add_search_control(self, position: ControlPosition = "top-right") -> None:
        """Add the Esri ``Search`` geocoding widget."""
        self.call_js_method("addSearchControl", position=position)
        self._controls = {
            **self._controls,
            "search": {"type": "search", "position": position},
        }

    # -------------------------------------------------------------------------
    # Project Serialization & HTML Export
    # -------------------------------------------------------------------------

    def to_dict(self, include_calls: bool = True) -> dict[str, Any]:
        """Serialize this ArcGIS widget without exposing ``api_key``."""
        spec = super().to_dict(include_calls=include_calls)
        spec["arcgis_options"] = {
            "basemap": str(self.basemap),
            "scene": bool(self.scene),
            "ground": str(self.ground),
            "theme": str(self.theme),
            "webmap_id": str(self.webmap_id),
            "portal_url": _redact_url_secrets(str(self.portal_url)),
            "sdk_version": str(self.sdk_version),
            "tilt": float(self.tilt),
            "heading": float(self.heading),
        }
        return spec

    @classmethod
    def from_dict(
        cls,
        spec: dict[str, Any],
        *,
        allow_plugins: bool = False,
    ) -> ArcGISMap:
        """Restore an :class:`ArcGISMap` including non-secret ArcGIS settings."""
        widget = super().from_dict(spec, allow_plugins=allow_plugins)
        assert isinstance(widget, ArcGISMap)
        opts = spec.get("arcgis_options")
        if isinstance(opts, dict):
            if opts.get("basemap"):
                widget.basemap = str(opts["basemap"])
                widget.style = str(opts["basemap"])
            if "scene" in opts:
                widget.scene = bool(opts["scene"])
            if "ground" in opts:
                widget.ground = str(opts["ground"])
            if opts.get("theme"):
                widget.theme = str(opts["theme"])
            if opts.get("webmap_id") is not None:
                widget.webmap_id = str(opts["webmap_id"])
            if opts.get("portal_url") is not None:
                widget.portal_url = str(opts["portal_url"])
            if opts.get("sdk_version"):
                widget.sdk_version = _validate_sdk_version(str(opts["sdk_version"]))
            if opts.get("tilt") is not None:
                widget.tilt = float(opts["tilt"])
            if opts.get("heading") is not None:
                widget.heading = float(opts["heading"]) % 360.0
        return widget

    def _to_html_for_capture(
        self,
        title: str = "ArcGIS Map",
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
        title: str = "ArcGIS Map",
        use_cdn: bool | None = None,
        cdn_url: str | None = None,
        *,
        include_api_key: bool = False,
    ) -> str | None:
        """Export the map to standalone HTML with ``api_key`` redacted by default."""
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
            "center": self.center,
            "zoom": self.zoom,
            "width": self.width,
            "height": self.height,
            "basemap": self.basemap,
            "scene": self.scene,
            "ground": self.ground,
            "theme": self.theme,
            "webmap_id": self.webmap_id,
            "portal_url": _redact_url_secrets(self.portal_url),
            "sdk_version": self.sdk_version,
            "tilt": self.tilt,
            "heading": self.heading,
            "api_key": self.api_key if self._include_api_key_in_html else "",
            "layers": _redact_sensitive_mapping(dict(self._layers)),
            "controls": _redact_sensitive_mapping(dict(self._controls)),
            "js_calls": _redact_calls(self._get_export_js_calls()),
        }
        return self._generate_bundle_html(state)


__all__ = ["ARCGIS_PUBLIC_BASEMAPS", "ArcGISMap", "get_arcgis_api_key"]
