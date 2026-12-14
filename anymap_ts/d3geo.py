"""D3-Geo pure-SVG multi-projection thematic cartography widget implementation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import traitlets

from .base import MapWidget, _redact_calls, _redact_sensitive_mapping
from .handles import LayerHandle
from .namespaces import SimpleControlsNamespace
from .typing import ColormapName, ControlPosition
from .utils import fetch_geojson, get_bounds, load_feature_collection

STATIC_DIR = Path(__file__).parent / "static"

D3GEO_PROJECTIONS: tuple[str, ...] = (
    "naturalEarth1",
    "equalEarth",
    "mercator",
    "equirectangular",
    "orthographic",
    "globe",
    "stereographic",
    "azimuthalEqualArea",
    "azimuthalEquidistant",
    "gnomonic",
    "conicEqualArea",
    "conicConformal",
    "conicEquidistant",
    "albers",
    "albersUsa",
    "transverseMercator",
    "robinson",
    "winkel3",
    "mollweide",
    "eckert4",
    "sinusoidal",
    "kavrayskiy7",
    "hammer",
    "homolosine",
)


_PROJECTION_LOOKUP: dict[str, str] = {
    p.lower().replace(" ", "").replace("_", "").replace("-", ""): p
    for p in D3GEO_PROJECTIONS
}


def _validate_projection(projection: str) -> str:
    """Validate and normalize a D3-Geo projection name against ``D3GEO_PROJECTIONS``."""
    raw = str(projection or "").strip()
    key = raw.lower().replace(" ", "").replace("_", "").replace("-", "")
    canonical = _PROJECTION_LOOKUP.get(key)
    if canonical is None:
        raise ValueError(
            f"Unknown D3-Geo projection {projection!r}; "
            f"expected one of {', '.join(D3GEO_PROJECTIONS)}"
        )
    return canonical


def _normalize_rotate(
    rotate: tuple[float, float, float] | list[float],
) -> list[float]:
    if len(rotate) < 2:
        raise ValueError(
            f"rotate must have 2 or 3 numeric values (lon, lat[, roll]); got {rotate!r}"
        )
    return [
        float(rotate[0]),
        float(rotate[1]),
        float(rotate[2]) if len(rotate) >= 3 else 0.0,
    ]


class D3GeoMap(MapWidget):
    """Pure-SVG multi-projection cartographic widget powered by ``d3-geo``.

    100% offline self-contained bundle with zero WebGL requirement. Supports
    20+ projections (Natural Earth, Equal Earth, Robinson, Winkel III,
    Mollweide, Albers USA with Alaska/Hawaii insets, rotatable Orthographic
    globe, Interrupted Goode Homolosine, etc.), GeoJSON & TopoJSON layers,
    choropleths, proportional bubbles, graticules, XSS-safe hover tooltips,
    and native vector SVG export.

    Example:
        >>> from anymap_ts import D3GeoMap
        >>> m = D3GeoMap(projection="equalEarth", graticule=True)
        >>> m.add_geojson(world_geojson, name="countries", fit_bounds=True)
        >>> m
    """

    _esm = STATIC_DIR / "d3geo.js"
    _css = STATIC_DIR / "d3geo.css"

    projection = traitlets.Unicode("naturalEarth1").tag(sync=True)
    rotate = traitlets.List(traitlets.Float(), default_value=[0.0, 0.0, 0.0]).tag(
        sync=True
    )
    graticule = traitlets.Bool(True).tag(sync=True)
    sphere = traitlets.Bool(True).tag(sync=True)
    background = traitlets.Unicode("#f8fafc").tag(sync=True)
    ocean_color = traitlets.Unicode("#dbeafe").tag(sync=True)
    _last_svg = traitlets.Unicode("").tag(sync=True)

    def __init__(
        self,
        center: tuple[float, float] | list[float] = (0.0, 0.0),
        zoom: float = 1.0,
        width: str = "100%",
        height: str = "520px",
        *,
        projection: str = "naturalEarth1",
        rotate: tuple[float, float, float] | list[float] | None = None,
        graticule: bool = True,
        sphere: bool = True,
        background: str = "#f8fafc",
        ocean_color: str = "#dbeafe",
        **kwargs: Any,
    ) -> None:
        canonical_proj = _validate_projection(projection)
        rot = (
            _normalize_rotate(rotate)
            if rotate is not None
            else [-float(center[0]), -float(center[1]), 0.0]
        )
        super().__init__(
            center=[float(center[0]), float(center[1])],
            zoom=float(zoom),
            width=width,
            height=height,
            style=canonical_proj,
            projection=canonical_proj,
            rotate=rot,
            graticule=bool(graticule),
            sphere=bool(sphere),
            background=str(background),
            ocean_color=str(ocean_color),
            **kwargs,
        )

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
    # Projection & Cartographic Frame
    # -------------------------------------------------------------------------

    def set_projection(
        self,
        projection: str,
        rotate: tuple[float, float, float] | list[float] | None = None,
    ) -> None:
        """Switch projection (e.g. ``"equalEarth"``, ``"robinson"``, ``"albersUsa"``, ``"orthographic"``)."""
        canonical = _validate_projection(projection)
        self.projection = canonical
        self.style = canonical
        kwargs: dict[str, Any] = {}
        if rotate is not None:
            rot = _normalize_rotate(rotate)
            self.rotate = rot
            kwargs["rotate"] = rot
        else:
            c = self.center
            self.rotate = [-float(c[0]), -float(c[1]), 0.0]
        self.call_js_method("setProjection", canonical, **kwargs)

    def set_rotate(self, lon: float, lat: float = 0.0, roll: float = 0.0) -> None:
        """Set projection 3-axis Euler rotation ``[lambda, phi, gamma]`` in degrees."""
        self.rotate = [float(lon), float(lat), float(roll)]
        self.call_js_method("setRotate", float(lon), float(lat), float(roll))

    def set_graticule(
        self,
        visible: bool = True,
        step: tuple[float, float] | list[float] | None = None,
    ) -> None:
        """Toggle degree graticule lines with optional ``(lon_step, lat_step)`` spacing."""
        self.graticule = bool(visible)
        kwargs: dict[str, Any] = {"visible": bool(visible)}
        if step is not None:
            lon_s, lat_s = float(step[0]), float(step[1])
            if lon_s <= 0 or lat_s <= 0:
                raise ValueError("Graticule step values must be positive numbers")
            kwargs["step"] = [
                max(1.0, min(90.0, lon_s)),
                max(1.0, min(90.0, lat_s)),
            ]
        self.call_js_method("setGraticule", bool(visible), **kwargs)

    def set_sphere(
        self,
        visible: bool = True,
        fill: str | None = None,
        stroke: str | None = None,
    ) -> None:
        """Toggle or restyle the projected Earth sphere outline and ocean fill."""
        self.sphere = bool(visible)
        kwargs: dict[str, Any] = {"visible": bool(visible)}
        if fill is not None:
            self.ocean_color = str(fill)
            kwargs["fill"] = str(fill)
        if stroke is not None:
            kwargs["stroke"] = str(stroke)
        self.call_js_method("setSphere", bool(visible), **kwargs)

    # -------------------------------------------------------------------------
    # Vector, TopoJSON, Choropleth, Bubbles & Markers
    # -------------------------------------------------------------------------

    def _load_fc(self, data: dict[str, Any] | str | Path) -> dict[str, Any]:
        return load_feature_collection(data)

    def add_geojson(
        self,
        data: dict[str, Any] | str | Path,
        name: str | None = None,
        *,
        color: str = "#60a5fa",
        stroke_color: str = "#1e3a8a",
        stroke_width: float = 0.8,
        opacity: float = 0.9,
        point_radius: float = 4.0,
        visible: bool = True,
        fit_bounds: bool = False,
        tooltip_properties: list[str] | bool = True,
    ) -> LayerHandle:
        """Add GeoJSON data rendered as crisp native SVG paths."""
        self._validate_opacity(opacity)
        fc = self._load_fc(data)
        bounds = get_bounds(fc) if fit_bounds else None
        layer_id = name or self._next_id("geojson")
        self.call_js_method(
            "addGeoJSON",
            data=fc,
            name=layer_id,
            color=color,
            strokeColor=stroke_color,
            strokeWidth=float(stroke_width),
            opacity=float(opacity),
            pointRadius=float(point_radius),
            visible=bool(visible),
            fitBounds=bool(fit_bounds),
            tooltipProperties=tooltip_properties,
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
        self, data: Any, name: str | None = None, **kwargs: Any
    ) -> LayerHandle:
        """Add vector data (GeoDataFrame, GeoJSON, Shapefile, GeoPackage, etc.)."""
        return self.add_geojson(data, name=name, **kwargs)

    def add_topojson(
        self,
        topology: dict[str, Any] | str | Path,
        object_name: str | None = None,
        name: str | None = None,
        *,
        color: str = "#60a5fa",
        stroke_color: str = "#1e3a8a",
        stroke_width: float = 0.8,
        opacity: float = 0.9,
        fit_bounds: bool = False,
        visible: bool = True,
    ) -> LayerHandle:
        """Add a TopoJSON topology (dict, URL, JSON string, or local JSON file) decoded client-side via ``topojson-client``."""
        self._validate_opacity(opacity)
        if isinstance(topology, str) and topology.startswith(("http://", "https://")):
            topo_dict = fetch_geojson(topology)
        elif isinstance(topology, str) and topology.strip().startswith("{"):
            try:
                topo_dict = json.loads(topology)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid TopoJSON string: {exc}") from exc
        elif isinstance(topology, (str, Path)):
            try:
                topo_dict = json.loads(Path(topology).read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid TopoJSON file: {exc}") from exc
        else:
            topo_dict = dict(topology)
        layer_id = name or object_name or self._next_id("topojson")
        self.call_js_method(
            "addTopoJSON",
            topology=topo_dict,
            objectName=object_name or "",
            name=layer_id,
            color=color,
            strokeColor=stroke_color,
            strokeWidth=float(stroke_width),
            opacity=float(opacity),
            fitBounds=bool(fit_bounds),
        )
        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "topojson",
                "opacity": float(opacity),
                "visible": bool(visible),
            },
        }
        if not visible:
            self.set_visibility(layer_id, False)
        return LayerHandle(self, layer_id)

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
        stroke_color: str = "#ffffff",
        stroke_width: float = 0.7,
        opacity: float = 0.92,
        legend: bool = True,
        legend_title: str | None = None,
        legend_position: ControlPosition = "bottom-right",
        fit_bounds: bool = False,
        visible: bool = True,
        tooltip_properties: list[str] | bool = True,
    ) -> LayerHandle:
        """Add a thematic SVG choropleth map colored by a numeric property column."""
        if name is not None and layer_id is not None:
            raise ValueError("Pass either 'name' or 'layer_id', not both")
        if cmap is not None and colormap is not None:
            raise ValueError("Pass either 'colormap' or 'cmap', not both")
        self._validate_opacity(opacity)
        resolved_cmap = (
            str(colormap)
            if colormap is not None
            else (str(cmap) if cmap is not None else "viridis")
        )
        fc = self._load_fc(data)
        bounds = get_bounds(fc) if fit_bounds else None
        resolved_id = name or layer_id or self._next_id("choropleth")
        self.call_js_method(
            "addChoropleth",
            data=fc,
            name=resolved_id,
            column=str(column),
            cmap=resolved_cmap,
            colors=colors,
            strokeColor=stroke_color,
            strokeWidth=float(stroke_width),
            opacity=float(opacity),
            legend=bool(legend),
            legendTitle=legend_title or str(column),
            legendPosition=legend_position,
            fitBounds=bool(fit_bounds),
            tooltipProperties=tooltip_properties,
        )
        meta: dict[str, Any] = {
            "id": resolved_id,
            "type": "choropleth",
            "opacity": float(opacity),
            "visible": bool(visible),
        }
        if bounds is not None:
            meta["bounds"] = bounds
        else:
            self._register_lazy_bounds(resolved_id, fc)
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
        else:
            legend_key = f"legend-__choropleth-{resolved_id}"
            if legend_key in self._controls:
                updated_controls = dict(self._controls)
                del updated_controls[legend_key]
                self._controls = updated_controls
        if not visible:
            self.set_visibility(resolved_id, False)
        return LayerHandle(self, resolved_id)

    def add_bubbles(
        self,
        data: dict[str, Any] | str | Path,
        column: str,
        name: str | None = None,
        *,
        color: str = "#ef4444",
        stroke_color: str = "#ffffff",
        stroke_width: float = 1.0,
        opacity: float = 0.78,
        min_radius: float = 4.0,
        max_radius: float = 28.0,
        visible: bool = True,
        tooltip_properties: list[str] | bool = True,
    ) -> LayerHandle:
        """Add proportional SVG bubble symbols sized by a numeric property column."""
        self._validate_opacity(opacity)
        fc = self._load_fc(data)
        layer_id = name or self._next_id("bubbles")
        self.call_js_method(
            "addBubbles",
            data=fc,
            name=layer_id,
            column=str(column),
            color=color,
            strokeColor=stroke_color,
            strokeWidth=float(stroke_width),
            opacity=float(opacity),
            minRadius=float(min_radius),
            maxRadius=float(max_radius),
            tooltipProperties=tooltip_properties,
        )
        meta: dict[str, Any] = {
            "id": layer_id,
            "type": "bubbles",
            "opacity": float(opacity),
            "visible": bool(visible),
        }
        self._layers = {
            **self._layers,
            layer_id: meta,
        }
        if not visible:
            self.set_visibility(layer_id, False)
        return LayerHandle(self, layer_id)

    def add_marker(
        self,
        lng: float,
        lat: float,
        popup: str | None = None,
        *,
        tooltip: str | None = None,
        title: str = "",
        color: str = "#ef4444",
        radius: float = 5.0,
        marker_id: str | None = None,
        name: str | None = None,
    ) -> LayerHandle:
        """Add an SVG point marker at ``(lng, lat)``.

        When ``popup`` is omitted, ``D3GeoRenderer`` falls back to ``title``
        (which defaults to ``tooltip`` when ``title`` is empty) for the marker label.
        """
        if name is not None and marker_id is not None:
            raise ValueError("Pass either 'name' or 'marker_id', not both")
        mid = name or marker_id or self._next_id("marker")
        self.call_js_method(
            "addMarker",
            id=mid,
            lng=float(lng),
            lat=float(lat),
            popup=popup,
            title=title or tooltip or "",
            color=color,
            radius=float(radius),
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
        """Toggle visibility of a layer."""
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
        """Remove a layer or marker by ID (and any auto-generated choropleth legend)."""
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
                {"label": lbl, "color": cols[i] if i < len(cols) else "#60a5fa"}
                for i, lbl in enumerate(lbls)
            ]
        self.call_js_method(
            "addLegend", id=name, title=title, items=resolved_items, position=position
        )
        self._controls = {
            **self._controls,
            f"legend-{name}": {"type": "legend", "position": position},
        }

    def remove_legend(self, name: str = "legend") -> None:
        """Remove a legend overlay by name."""
        self.call_js_method("removeLegend", id=name)
        key = f"legend-{name}"
        if key in self._controls:
            ctrls = dict(self._controls)
            del ctrls[key]
            self._controls = ctrls

    # -------------------------------------------------------------------------
    # Native SVG Export, Serialization & Offline HTML Export
    # -------------------------------------------------------------------------

    def to_svg(self, filepath: str | Path | None = None) -> str | Path:
        """Return or save the last rendered vector SVG markup from the widget."""
        svg_text = str(self._last_svg or "")
        if filepath is not None:
            out = Path(filepath)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(svg_text, encoding="utf-8")
            return out
        return svg_text

    def to_dict(self, include_calls: bool = True) -> dict[str, Any]:
        """Serialize this D3-Geo widget to a declarative project spec."""
        spec = super().to_dict(include_calls=include_calls)
        spec["d3geo_options"] = {
            "projection": str(self.projection),
            "rotate": [float(v) for v in self.rotate],
            "graticule": bool(self.graticule),
            "sphere": bool(self.sphere),
            "background": str(self.background),
            "ocean_color": str(self.ocean_color),
        }
        return spec

    @classmethod
    def from_dict(
        cls,
        spec: dict[str, Any],
        *,
        allow_plugins: bool = False,
    ) -> D3GeoMap:
        """Restore a :class:`D3GeoMap` including its projection and cartographic frame."""
        widget = super().from_dict(spec, allow_plugins=allow_plugins)
        assert isinstance(widget, D3GeoMap)
        opts = spec.get("d3geo_options")
        if isinstance(opts, dict):
            if opts.get("projection"):
                widget.projection = str(opts["projection"])
                widget.style = str(opts["projection"])
            if isinstance(opts.get("rotate"), list) and len(opts["rotate"]) >= 2:
                widget.rotate = [
                    float(opts["rotate"][0]),
                    float(opts["rotate"][1]),
                    float(opts["rotate"][2]) if len(opts["rotate"]) >= 3 else 0.0,
                ]
            if "graticule" in opts:
                widget.graticule = bool(opts["graticule"])
            if "sphere" in opts:
                widget.sphere = bool(opts["sphere"])
            if opts.get("background"):
                widget.background = str(opts["background"])
            if opts.get("ocean_color"):
                widget.ocean_color = str(opts["ocean_color"])
        return widget

    def _generate_html_template(self) -> str:
        state = {
            "center": self.center,
            "zoom": self.zoom,
            "width": self.width,
            "height": self.height,
            "projection": self.projection,
            "rotate": list(self.rotate),
            "graticule": self.graticule,
            "sphere": self.sphere,
            "background": self.background,
            "ocean_color": self.ocean_color,
            "layers": _redact_sensitive_mapping(dict(self._layers)),
            "controls": _redact_sensitive_mapping(dict(self._controls)),
            "js_calls": _redact_calls(self._get_export_js_calls()),
        }
        return self._generate_bundle_html(state)


__all__ = ["D3GEO_PROJECTIONS", "D3GeoMap"]
