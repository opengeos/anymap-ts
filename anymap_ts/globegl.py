"""Globe.gl (Three.js) 3D storytelling globe widget implementation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import traitlets

from .base import (
    MapWidget,
    _redact_calls,
    _redact_sensitive_mapping,
    _redact_url_secrets,
)
from .handles import LayerHandle
from .namespaces import LegendControlsNamespace
from .typing import ColormapName, ControlPosition
from .utils import fetch_geojson, get_bounds, to_geojson

STATIC_DIR = Path(__file__).parent / "static"

GLOBE_TEXTURES: tuple[str, ...] = (
    "blue-marble",
    "night",
    "day",
    "dark",
    "topology",
    "none",
)


GLOBE_COLOR_RAMPS: tuple[str, ...] = (
    "viridis",
    "plasma",
    "blues",
    "reds",
    "greens",
    "oranges",
    "ylorrd",
    "spectral",
)


class GlobeGLMap(MapWidget):
    """Interactive Three.js 3D globe widget powered by ``globe.gl``.

    Token-free WebGL storytelling globe supporting animated 3D great-circle
    arcs, extruded points/spikes, pulsing ripple rings, 3D elevated GeoJSON
    polygons and choropleths, 3D hex-bin columns, animated paths, 3D surface
    labels, atmosphere glow, and auto-rotation.

    Example:
        >>> from anymap_ts import GlobeGLMap
        >>> m = GlobeGLMap(globe_texture="night", auto_rotate=True)
        >>> m.add_arcs([{"startLat": 40.7, "startLng": -74.0, "endLat": 51.5, "endLng": -0.1}])
        >>> m
    """

    _esm = STATIC_DIR / "globegl.js"
    _css = STATIC_DIR / "globegl.css"

    globe_texture = traitlets.Unicode("blue-marble").tag(sync=True)
    globe_image_url = traitlets.Unicode("").tag(sync=True)
    bump_image_url = traitlets.Unicode("").tag(sync=True)
    background_image_url = traitlets.Unicode("").tag(sync=True)
    background_color = traitlets.Unicode("#020617").tag(sync=True)
    show_atmosphere = traitlets.Bool(True).tag(sync=True)
    atmosphere_color = traitlets.Unicode("#38bdf8").tag(sync=True)
    atmosphere_altitude = traitlets.Float(0.18).tag(sync=True)
    show_graticules = traitlets.Bool(False).tag(sync=True)
    auto_rotate = traitlets.Bool(False).tag(sync=True)
    auto_rotate_speed = traitlets.Float(0.6).tag(sync=True)
    altitude = traitlets.Float(0.0).tag(sync=True)

    def __init__(
        self,
        center: tuple[float, float] | list[float] = (-40.0, 25.0),
        zoom: float = 2.0,
        width: str = "100%",
        height: str = "580px",
        *,
        globe_texture: str = "blue-marble",
        globe_image_url: str = "",
        bump_image_url: str = "",
        background_image_url: str = "",
        background_color: str = "#020617",
        show_atmosphere: bool = True,
        atmosphere_color: str = "#38bdf8",
        atmosphere_altitude: float = 0.18,
        show_graticules: bool = False,
        auto_rotate: bool = False,
        auto_rotate_speed: float = 0.6,
        altitude: float | None = None,
        **kwargs: Any,
    ) -> None:
        tex = str(globe_texture or "blue-marble").strip().lower()
        if tex not in GLOBE_TEXTURES:
            raise ValueError(
                f"Unknown globe_texture {globe_texture!r}; "
                f"expected one of {', '.join(GLOBE_TEXTURES)}"
            )
        super().__init__(
            center=[float(center[0]), float(center[1])],
            zoom=float(zoom),
            width=width,
            height=height,
            style=tex,
            globe_texture=tex,
            globe_image_url=str(globe_image_url),
            bump_image_url=str(bump_image_url),
            background_image_url=str(background_image_url),
            background_color=str(background_color),
            show_atmosphere=bool(show_atmosphere),
            atmosphere_color=str(atmosphere_color),
            atmosphere_altitude=float(atmosphere_altitude),
            show_graticules=bool(show_graticules),
            auto_rotate=bool(auto_rotate),
            auto_rotate_speed=float(auto_rotate_speed),
            altitude=float(altitude) if altitude is not None else 0.0,
            **kwargs,
        )

    # -------------------------------------------------------------------------
    # Bound Namespaces
    # -------------------------------------------------------------------------

    @property
    def controls(self) -> LegendControlsNamespace:
        """Bound accessor for layer and legend controls."""
        ns = self.__dict__.get("_controls_ns")
        if ns is None:
            ns = LegendControlsNamespace(self)
            self.__dict__["_controls_ns"] = ns
        return ns

    # -------------------------------------------------------------------------
    # Camera & Appearance
    # -------------------------------------------------------------------------

    def set_point_of_view(
        self,
        lat: float,
        lng: float,
        altitude: float | None = None,
        duration: int = 1000,
    ) -> None:
        """Animate the camera to ``(lat, lng, altitude)`` (Globe.gl lat-first order; use ``fly_to(lng, lat)`` for lng-first)."""
        self.center = [float(lng), float(lat)]
        kwargs: dict[str, Any] = {
            "lat": float(lat),
            "lng": float(lng),
            "duration": int(duration),
        }
        if altitude is not None:
            self.altitude = float(altitude)
            kwargs["altitude"] = float(altitude)
        self.call_js_method("setPointOfView", **kwargs)

    def fly_to(
        self,
        lng: float,
        lat: float,
        zoom: float | None = None,
        duration: int = 1200,
        *,
        altitude: float | None = None,
    ) -> None:
        """Animate the camera to ``(lng, lat)``."""
        self.center = [float(lng), float(lat)]
        kwargs: dict[str, Any] = {"duration": int(duration)}
        if zoom is not None:
            self.zoom = float(zoom)
            kwargs["zoom"] = float(zoom)
        if altitude is not None:
            self.altitude = float(altitude)
            kwargs["altitude"] = float(altitude)
        self.call_js_method("flyTo", float(lng), float(lat), **kwargs)

    def set_auto_rotate(self, enabled: bool = True, speed: float | None = None) -> None:
        """Enable or disable continuous globe auto-rotation."""
        self.auto_rotate = bool(enabled)
        kwargs: dict[str, Any] = {"enabled": bool(enabled)}
        if speed is not None:
            self.auto_rotate_speed = float(speed)
            kwargs["speed"] = float(speed)
        self.call_js_method("setAutoRotate", bool(enabled), **kwargs)

    def set_globe_texture(
        self,
        texture: str = "blue-marble",
        *,
        globe_image_url: str = "",
        bump_image_url: str = "",
    ) -> None:
        """Switch globe texture preset or supply custom equirectangular image URLs."""
        tex = str(texture or "blue-marble").strip().lower()
        if tex not in GLOBE_TEXTURES:
            raise ValueError(
                f"Unknown globe_texture {texture!r}; "
                f"expected one of {', '.join(GLOBE_TEXTURES)}"
            )
        self.globe_texture = tex
        self.style = tex
        self.globe_image_url = str(globe_image_url)
        self.bump_image_url = str(bump_image_url)
        self.call_js_method(
            "setGlobeTexture",
            tex,
            globeImageUrl=str(globe_image_url),
            bumpImageUrl=str(bump_image_url),
        )

    def set_atmosphere(
        self,
        show: bool = True,
        color: str | None = None,
        altitude: float | None = None,
    ) -> None:
        """Configure the atmospheric halo around the globe."""
        self.show_atmosphere = bool(show)
        kwargs: dict[str, Any] = {"show": bool(show)}
        if color is not None:
            self.atmosphere_color = str(color)
            kwargs["color"] = str(color)
        if altitude is not None:
            self.atmosphere_altitude = float(altitude)
            kwargs["altitude"] = float(altitude)
        self.call_js_method("setAtmosphere", **kwargs)

    # -------------------------------------------------------------------------
    # 3D Data Layers
    # -------------------------------------------------------------------------

    def _load_fc(self, data: dict[str, Any] | str | Path) -> dict[str, Any]:
        if isinstance(data, str) and (
            data.startswith("http://") or data.startswith("https://")
        ):
            return fetch_geojson(data)
        return to_geojson(data)

    def add_arcs(
        self,
        data: list[dict[str, Any]],
        name: str | None = None,
        *,
        color: str | list[str] = ("#38bdf8", "#f43f5e"),  # type: ignore[assignment]
        stroke: float = 0.6,
        altitude: float | None = None,
        dash_length: float = 0.45,
        dash_gap: float = 0.25,
        dash_animate_time: int = 2200,
        visible: bool = True,
    ) -> LayerHandle:
        """Add animated 3D great-circle arcs (flight routes, network links, flows)."""
        layer_id = name or self._next_id("arcs")
        norm_color = list(color) if isinstance(color, (list, tuple)) else str(color)
        kwargs: dict[str, Any] = {
            "name": layer_id,
            "data": list(data),
            "color": norm_color,
            "stroke": float(stroke),
            "dashLength": float(dash_length),
            "dashGap": float(dash_gap),
            "dashAnimateTime": int(dash_animate_time),
            "visible": bool(visible),
        }
        if altitude is not None:
            kwargs["altitude"] = float(altitude)
        self.call_js_method("addArcs", **kwargs)
        self._layers = {
            **self._layers,
            layer_id: {"id": layer_id, "type": "arcs", "visible": bool(visible)},
        }
        return LayerHandle(self, layer_id)

    def add_points(
        self,
        data: list[dict[str, Any]],
        name: str | None = None,
        *,
        color: str = "#f59e0b",
        radius: float = 0.4,
        altitude: float = 0.1,
        visible: bool = True,
    ) -> LayerHandle:
        """Add 3D extruded point columns/spikes on the globe surface."""
        layer_id = name or self._next_id("points")
        self.call_js_method(
            "addPoints",
            name=layer_id,
            data=list(data),
            color=color,
            radius=float(radius),
            altitude=float(altitude),
            visible=bool(visible),
        )
        self._layers = {
            **self._layers,
            layer_id: {"id": layer_id, "type": "points", "visible": bool(visible)},
        }
        return LayerHandle(self, layer_id)

    def add_rings(
        self,
        data: list[dict[str, Any]],
        name: str | None = None,
        *,
        color: str = "#38bdf8",
        max_radius: float = 4.0,
        propagation_speed: float = 2.0,
        repeat_period: int = 1200,
        visible: bool = True,
    ) -> LayerHandle:
        """Add pulsing animated ripple rings (earthquakes, events, hubs)."""
        layer_id = name or self._next_id("rings")
        self.call_js_method(
            "addRings",
            name=layer_id,
            data=list(data),
            color=color,
            maxRadius=float(max_radius),
            propagationSpeed=float(propagation_speed),
            repeatPeriod=int(repeat_period),
            visible=bool(visible),
        )
        self._layers = {
            **self._layers,
            layer_id: {"id": layer_id, "type": "rings", "visible": bool(visible)},
        }
        return LayerHandle(self, layer_id)

    def add_polygons(
        self,
        data: dict[str, Any] | str | Path,
        name: str | None = None,
        *,
        cap_color: str = "rgba(56,189,248,0.75)",
        side_color: str = "rgba(15,23,42,0.55)",
        stroke_color: str = "#e2e8f0",
        altitude: float = 0.02,
        label_property: str = "name",
        visible: bool = True,
    ) -> LayerHandle:
        """Add 3D elevated GeoJSON polygons onto the globe."""
        fc = self._load_fc(data)
        bounds = get_bounds(fc)
        layer_id = name or self._next_id("polygons")
        self.call_js_method(
            "addPolygons",
            name=layer_id,
            data=fc,
            capColor=cap_color,
            sideColor=side_color,
            strokeColor=stroke_color,
            altitude=float(altitude),
            labelProperty=str(label_property),
            visible=bool(visible),
        )
        meta: dict[str, Any] = {
            "id": layer_id,
            "type": "polygons",
            "visible": bool(visible),
        }
        if bounds is not None:
            meta["bounds"] = bounds
        self._layers = {
            **self._layers,
            layer_id: meta,
        }
        return LayerHandle(self, layer_id)

    def add_geojson(
        self,
        data: dict[str, Any] | str | Path,
        name: str | None = None,
        *,
        color: str = "rgba(56,189,248,0.75)",
        stroke_color: str = "#e2e8f0",
        altitude: float = 0.02,
        radius: float = 0.45,
        label_property: str = "name",
        visible: bool = True,
        **kwargs: Any,
    ) -> LayerHandle:
        """Add GeoJSON polygons and/or points onto the 3D globe."""
        fc = self._load_fc(data)
        bounds = get_bounds(fc)
        layer_id = name or self._next_id("geojson")
        self.call_js_method(
            "addGeoJSON",
            name=layer_id,
            data=fc,
            color=color,
            strokeColor=stroke_color,
            altitude=float(altitude),
            radius=float(radius),
            labelProperty=str(label_property),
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

    def add_choropleth(
        self,
        data: dict[str, Any] | str | Path,
        column: str,
        name: str | None = None,
        *,
        cmap: ColormapName | str | None = None,
        colormap: ColormapName | str | None = None,
        layer_id: str | None = None,
        colors: list[str] | None = None,
        extrude: bool = True,
        base_altitude: float = 0.01,
        max_altitude: float = 0.14,
        stroke_color: str = "#e2e8f0",
        side_color: str = "rgba(15,23,42,0.5)",
        label_property: str = "name",
        legend: bool = True,
        legend_title: str | None = None,
        legend_position: ControlPosition = "bottom-right",
        visible: bool = True,
    ) -> LayerHandle:
        """Add a 3D extruded choropleth polygon layer colored by a numeric column."""
        if name is not None and layer_id is not None:
            raise ValueError("Pass either 'name' or 'layer_id', not both")
        if cmap is not None and colormap is not None:
            raise ValueError("Pass either 'colormap' or 'cmap', not both")
        resolved_cmap = (
            str(colormap)
            if colormap is not None
            else (str(cmap) if cmap is not None else "viridis")
        )
        cmap_norm = resolved_cmap.strip().lower()
        if colors is None and cmap_norm not in GLOBE_COLOR_RAMPS:
            raise ValueError(
                f"Unknown cmap {resolved_cmap!r}; expected one of {', '.join(GLOBE_COLOR_RAMPS)}"
            )
        fc = self._load_fc(data)
        bounds = get_bounds(fc)
        resolved_id = name or layer_id or self._next_id("choropleth")
        self.call_js_method(
            "addChoropleth",
            name=resolved_id,
            data=fc,
            column=str(column),
            cmap=resolved_cmap,
            colors=colors,
            extrude=bool(extrude),
            baseAltitude=float(base_altitude),
            maxAltitude=float(max_altitude),
            strokeColor=stroke_color,
            sideColor=side_color,
            labelProperty=str(label_property),
            legend=bool(legend),
            legendTitle=legend_title or str(column),
            legendPosition=legend_position,
            visible=bool(visible),
        )
        meta: dict[str, Any] = {
            "id": resolved_id,
            "type": "choropleth",
            "visible": bool(visible),
        }
        if bounds is not None:
            meta["bounds"] = bounds
        self._layers = {
            **self._layers,
            resolved_id: meta,
        }
        if legend:
            self._controls = {
                **self._controls,
                f"legend-__choropleth-{resolved_id}": {
                    "type": "legend",
                    "position": legend_position,
                },
            }
        return LayerHandle(self, resolved_id)

    def add_hex_bins(
        self,
        data: list[dict[str, Any]],
        name: str | None = None,
        *,
        resolution: int = 3,
        margin: float = 0.25,
        top_color: str = "#f59e0b",
        side_color: str = "#b45309",
        altitude_scale: float = 0.005,
        visible: bool = True,
    ) -> LayerHandle:
        """Add 3D hexagonal bin aggregation columns on the globe."""
        layer_id = name or self._next_id("hexbins")
        self.call_js_method(
            "addHexBins",
            name=layer_id,
            data=list(data),
            resolution=int(resolution),
            margin=float(margin),
            topColor=top_color,
            sideColor=side_color,
            altitudeScale=float(altitude_scale),
            visible=bool(visible),
        )
        self._layers = {
            **self._layers,
            layer_id: {"id": layer_id, "type": "hexbins", "visible": bool(visible)},
        }
        return LayerHandle(self, layer_id)

    def add_paths(
        self,
        data: list[dict[str, Any]],
        name: str | None = None,
        *,
        color: str = "#34d399",
        stroke: float = 1.5,
        dash_length: float = 0.1,
        dash_gap: float = 0.02,
        dash_animate_time: int = 4000,
        visible: bool = True,
    ) -> LayerHandle:
        """Add 3D elevated paths/trajectories (e.g. satellite tracks, shipping lanes)."""
        layer_id = name or self._next_id("paths")
        self.call_js_method(
            "addPaths",
            name=layer_id,
            data=list(data),
            color=color,
            stroke=float(stroke),
            dashLength=float(dash_length),
            dashGap=float(dash_gap),
            dashAnimateTime=int(dash_animate_time),
            visible=bool(visible),
        )
        self._layers = {
            **self._layers,
            layer_id: {"id": layer_id, "type": "paths", "visible": bool(visible)},
        }
        return LayerHandle(self, layer_id)

    def add_labels(
        self,
        data: list[dict[str, Any]],
        name: str | None = None,
        *,
        color: str = "#f8fafc",
        size: float = 0.8,
        dot_radius: float = 0.35,
        altitude: float = 0.015,
        visible: bool = True,
    ) -> LayerHandle:
        """Add 3D text labels placed on the globe surface."""
        layer_id = name or self._next_id("labels")
        self.call_js_method(
            "addLabels",
            name=layer_id,
            data=list(data),
            color=color,
            size=float(size),
            dotRadius=float(dot_radius),
            altitude=float(altitude),
            visible=bool(visible),
        )
        self._layers = {
            **self._layers,
            layer_id: {"id": layer_id, "type": "labels", "visible": bool(visible)},
        }
        return LayerHandle(self, layer_id)

    def add_marker(
        self,
        lng: float,
        lat: float,
        popup: str | None = None,
        title: str | None = None,
        color: str = "#ef4444",
        radius: float = 0.5,
        altitude: float = 0.08,
        marker_id: str | None = None,
        tooltip: str | None = None,
        *,
        name: str | None = None,
        **kwargs: Any,
    ) -> LayerHandle:
        """Add a 3D point marker on the globe."""
        if name is not None and marker_id is not None:
            raise ValueError("Pass either 'name' or 'marker_id', not both")
        mid = name or marker_id or self._next_id("marker")
        self.call_js_method(
            "addMarker",
            id=mid,
            lng=float(lng),
            lat=float(lat),
            popup=popup or tooltip,
            title=title or tooltip or "",
            color=color,
            radius=float(radius),
            altitude=float(altitude),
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
    # Layer Management & Controls
    # -------------------------------------------------------------------------

    def set_visibility(self, layer_id: str, visible: bool) -> None:
        """Show or hide a named globe layer."""
        lid = str(layer_id)
        self._update_layer_meta(lid, visible=bool(visible))
        self.call_js_method("setVisibility", lid, bool(visible))

    def remove_layer(self, layer_id: str) -> None:
        """Remove a named globe layer or marker (and any auto-generated choropleth legend)."""
        lid = str(layer_id)
        layer_meta = self._layers.get(lid)
        if isinstance(layer_meta, dict) and layer_meta.get("type") == "marker":
            self.remove_marker(lid)
            return
        self.call_js_method("removeLayer", lid)
        if lid in self._layers:
            updated = dict(self._layers)
            del updated[lid]
            self._layers = updated
        if layer_meta and layer_meta.get("type") == "choropleth":
            legend_key = f"legend-__choropleth-{lid}"
            if legend_key in self._controls:
                updated_controls = dict(self._controls)
                del updated_controls[legend_key]
                self._controls = updated_controls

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
                {"label": lbl, "color": cols[i] if i < len(cols) else "#38bdf8"}
                for i, lbl in enumerate(lbls)
            ]
        self.call_js_method(
            "addLegend", id=name, title=title, items=resolved_items, position=position
        )
        self._controls = {
            **self._controls,
            f"legend-{name}": {"type": "legend", "position": position},
        }

    # -------------------------------------------------------------------------
    # Project Serialization & HTML Export
    # -------------------------------------------------------------------------

    def to_dict(self, include_calls: bool = True) -> dict[str, Any]:
        """Serialize this Globe.gl widget to a project spec."""
        spec = super().to_dict(include_calls=include_calls)
        spec["globegl_options"] = {
            "globe_texture": str(self.globe_texture),
            "globe_image_url": _redact_url_secrets(str(self.globe_image_url)),
            "bump_image_url": _redact_url_secrets(str(self.bump_image_url)),
            "background_image_url": _redact_url_secrets(str(self.background_image_url)),
            "background_color": str(self.background_color),
            "show_atmosphere": bool(self.show_atmosphere),
            "atmosphere_color": str(self.atmosphere_color),
            "atmosphere_altitude": float(self.atmosphere_altitude),
            "show_graticules": bool(self.show_graticules),
            "auto_rotate": bool(self.auto_rotate),
            "auto_rotate_speed": float(self.auto_rotate_speed),
            "altitude": float(self.altitude),
        }
        return spec

    @classmethod
    def from_dict(
        cls,
        spec: dict[str, Any],
        *,
        allow_plugins: bool = False,
    ) -> GlobeGLMap:
        """Reconstruct a ``GlobeGLMap`` from a serialized project spec."""
        widget = super().from_dict(spec, allow_plugins=allow_plugins)
        assert isinstance(widget, GlobeGLMap)
        opts = spec.get("globegl_options")
        if isinstance(opts, dict):
            if opts.get("globe_texture"):
                widget.globe_texture = str(opts["globe_texture"])
                widget.style = str(opts["globe_texture"])
            if "globe_image_url" in opts:
                widget.globe_image_url = str(opts["globe_image_url"])
            if "bump_image_url" in opts:
                widget.bump_image_url = str(opts["bump_image_url"])
            if "background_image_url" in opts:
                widget.background_image_url = str(opts["background_image_url"])
            if opts.get("background_color"):
                widget.background_color = str(opts["background_color"])
            if "show_atmosphere" in opts:
                widget.show_atmosphere = bool(opts["show_atmosphere"])
            if opts.get("atmosphere_color"):
                widget.atmosphere_color = str(opts["atmosphere_color"])
            if "atmosphere_altitude" in opts:
                widget.atmosphere_altitude = float(opts["atmosphere_altitude"])
            if "show_graticules" in opts:
                widget.show_graticules = bool(opts["show_graticules"])
            if "auto_rotate" in opts:
                widget.auto_rotate = bool(opts["auto_rotate"])
            if "auto_rotate_speed" in opts:
                widget.auto_rotate_speed = float(opts["auto_rotate_speed"])
            if "altitude" in opts:
                widget.altitude = float(opts["altitude"])
        return widget

    def _generate_html_template(self) -> str:
        """Generate standalone HTML embedding the Globe.gl bundle."""
        state = {
            "center": list(self.center),
            "zoom": float(self.zoom),
            "width": self.width,
            "height": self.height,
            "globe_texture": self.globe_texture,
            "globe_image_url": _redact_url_secrets(self.globe_image_url),
            "bump_image_url": _redact_url_secrets(self.bump_image_url),
            "background_image_url": _redact_url_secrets(self.background_image_url),
            "background_color": self.background_color,
            "show_atmosphere": self.show_atmosphere,
            "atmosphere_color": self.atmosphere_color,
            "atmosphere_altitude": self.atmosphere_altitude,
            "show_graticules": self.show_graticules,
            "auto_rotate": self.auto_rotate,
            "auto_rotate_speed": self.auto_rotate_speed,
            "altitude": self.altitude,
            "layers": _redact_sensitive_mapping(dict(self._layers)),
            "controls": _redact_sensitive_mapping(dict(self._controls)),
            "js_calls": _redact_calls(self._get_export_js_calls()),
        }
        return self._generate_bundle_html(state)
