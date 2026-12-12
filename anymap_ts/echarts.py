"""Apache ECharts geographic and thematic map widget implementation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import traitlets

from .base import MapWidget, _redact_calls, _redact_sensitive_mapping
from .utils import to_geojson

STATIC_DIR = Path(__file__).parent / "static"

ECHARTS_THEMES: tuple[str, ...] = ("dark", "light")
ECHARTS_RENDERERS: tuple[str, ...] = ("canvas", "svg")


class EChartsMap(MapWidget):
    """Interactive Apache ECharts thematic and geographic map widget.

    Supports GeoJSON and custom SVG map registration, interactive choropleths
    with continuous ``visualMap`` sliders, animated flow lines with glowing
    particle trails, pulsing ``effectScatter`` hubs, scatter plots, heatmaps,
    markers, Canvas or SVG rendering, and a raw ``set_option()`` escape hatch.
    Requires no API keys and runs completely offline once GeoJSON or SVG data
    is supplied.
    """

    _esm = STATIC_DIR / "echarts.js"
    _css = STATIC_DIR / "echarts.css"

    theme = traitlets.Unicode("dark").tag(sync=True)
    renderer = traitlets.Unicode("canvas").tag(sync=True)
    background_color = traitlets.Unicode("").tag(sync=True)
    roam = traitlets.Any(True).tag(sync=True)
    title_text = traitlets.Unicode("").tag(sync=True)
    subtitle_text = traitlets.Unicode("").tag(sync=True)
    map_name = traitlets.Unicode("").tag(sync=True)

    def __init__(
        self,
        center: list[float] | tuple[float, float] = (0.0, 0.0),
        zoom: float = 1.15,
        width: str = "100%",
        height: str = "580px",
        theme: str = "dark",
        renderer: str = "canvas",
        background_color: str = "",
        roam: bool | str = True,
        title: str = "",
        subtitle: str = "",
        map_name: str = "",
        geojson: dict[str, Any] | str | Path | None = None,
        svg: str | None = None,
        name_column: str = "name",
        **kwargs: Any,
    ) -> None:
        """Initialize an Apache ECharts map widget.

        Args:
            center: Optional initial geo center ``[lng, lat]``. ``[0, 0]`` lets
                ECharts auto-fit the registered map extent.
            zoom: Initial ECharts geo zoom factor (``1.0`` fits the map).
            width: Widget CSS width.
            height: Widget CSS height.
            theme: Visual theme: ``"dark"`` or ``"light"``.
            renderer: Rendering backend: ``"canvas"`` (default) or ``"svg"``.
            background_color: Optional CSS background color override.
            roam: Enable interactive pan/zoom: ``True``, ``False``, ``"scale"``,
                or ``"move"``.
            title: Optional chart title text.
            subtitle: Optional chart subtitle text.
            map_name: Optional initial registered map name.
            geojson: Optional GeoJSON FeatureCollection, path, or GeoDataFrame
                to register immediately under ``map_name`` (defaults to ``"map"``).
            svg: Optional inline SVG XML string to register immediately as a
                custom non-geographic ECharts map.
            name_column: Property name used as region key when registering
                ``geojson``.
        """
        norm_theme = "light" if str(theme).lower() == "light" else "dark"
        norm_renderer = "svg" if str(renderer).lower() == "svg" else "canvas"
        kwargs.setdefault("style", norm_theme)
        super().__init__(
            center=list(center),
            zoom=float(zoom),
            width=width,
            height=height,
            theme=norm_theme,
            renderer=norm_renderer,
            background_color=str(background_color),
            roam=roam,
            title_text=str(title),
            subtitle_text=str(subtitle),
            map_name=str(map_name),
            **kwargs,
        )
        if svg:
            self.register_map(map_name or "custom_svg", svg=svg)
        elif geojson is not None:
            self.register_map(
                map_name or "map",
                geojson=geojson,
                name_column=name_column,
            )

    @staticmethod
    def _load_fc(data: Any) -> dict[str, Any]:
        if isinstance(data, Path) or (
            isinstance(data, str)
            and not data.strip().startswith("{")
            and Path(data).is_file()
        ):
            p = Path(data)
            if p.suffix.lower() in {".json", ".geojson"}:
                raw = json.loads(p.read_text(encoding="utf-8"))
            else:
                raw = to_geojson(data)
        elif isinstance(data, str) and data.strip().startswith("{"):
            raw = json.loads(data)
        else:
            raw = to_geojson(data)
        if isinstance(raw, dict):
            if raw.get("type") == "FeatureCollection":
                return raw
            if raw.get("type") == "Feature":
                return {"type": "FeatureCollection", "features": [raw]}
        raise ValueError(
            "Expected a GeoJSON FeatureCollection, Feature, or GeoDataFrame"
        )

    # -------------------------------------------------------------------------
    # Map Registration & Appearance
    # -------------------------------------------------------------------------

    def register_map(
        self,
        name: str,
        geojson: dict[str, Any] | str | Path | None = None,
        *,
        svg: str | None = None,
        name_column: str = "name",
        special_areas: dict[str, dict[str, float]] | None = None,
        set_active: bool = True,
        aspect_scale: float | None = None,
    ) -> str:
        """Register a GeoJSON or SVG map with ECharts under ``name``."""
        clean_name = str(name).strip()
        if not clean_name:
            raise ValueError("Map name must be a non-empty string.")
        if svg is None and geojson is None:
            raise ValueError("Provide either geojson or svg to register_map().")
        kwargs: dict[str, Any] = {
            "name": clean_name,
            "nameColumn": str(name_column),
            "setActive": bool(set_active),
        }
        if svg is not None:
            kwargs["svg"] = str(svg)
        else:
            kwargs["geoJson"] = self._load_fc(geojson)
        if special_areas is not None:
            kwargs["specialAreas"] = special_areas
        if aspect_scale is not None:
            kwargs["aspectScale"] = float(aspect_scale)
        self.call_js_method("registerMap", **kwargs)
        if set_active or not self.map_name:
            self.map_name = clean_name
        return clean_name

    def set_theme(self, theme: str = "dark") -> None:
        """Switch between ``"dark"`` and ``"light"`` themes."""
        norm = "light" if str(theme).lower() == "light" else "dark"
        self.theme = norm
        self.style = norm
        self.call_js_method("setTheme", theme=norm)

    def set_title(self, title: str, subtitle: str = "") -> None:
        """Set the chart title and optional subtitle."""
        self.title_text = str(title)
        self.subtitle_text = str(subtitle)
        self.call_js_method(
            "setTitle", title=self.title_text, subtitle=self.subtitle_text
        )

    def fly_to(
        self,
        lng: float,
        lat: float,
        zoom: float | None = None,
        duration: int = 1000,
    ) -> None:
        """Recenter and optionally zoom the ECharts geo coordinate system."""
        del duration
        self.center = [float(lng), float(lat)]
        payload: dict[str, Any] = {"lng": float(lng), "lat": float(lat)}
        if zoom is not None:
            self.zoom = float(zoom)
            payload["zoom"] = float(zoom)
        self.call_js_method("flyTo", **payload)

    # -------------------------------------------------------------------------
    # Thematic Layers
    # -------------------------------------------------------------------------

    def add_choropleth(
        self,
        data: dict[str, Any] | list[dict[str, Any]] | str | Path | None = None,
        value_column: str = "value",
        *,
        name: str | None = None,
        map_name: str | None = None,
        name_column: str = "name",
        values: dict[str, float] | list[dict[str, Any]] | None = None,
        cmap: str = "viridis",
        colors: list[str] | None = None,
        min_val: float | None = None,
        max_val: float | None = None,
        visual_map: bool = True,
        legend: bool | None = None,
        visual_map_position: str = "left",
        visual_map_title: str | None = None,
        border_color: str | None = None,
        emphasis_color: str = "#f59e0b",
        show_labels: bool = False,
        visible: bool = True,
    ) -> str:
        """Add an interactive choropleth map series with an ECharts visualMap.

        ``data`` may be a GeoJSON FeatureCollection / file / GeoDataFrame (which
        is automatically registered as a map), or ``None`` / a list of
        ``{"name": ..., "value": ...}`` rows paired with an already-registered
        ``map_name`` (including custom SVG maps).
        """
        layer_id = name or self._next_id("choropleth")
        show_visual_map = bool(legend) if legend is not None else bool(visual_map)
        has_geojson_input = False
        geo_fc: dict[str, Any] | None = None
        data_rows: list[dict[str, Any]] | None = None

        if isinstance(data, list):
            data_rows = list(data)
        elif isinstance(data, dict) and data.get("type") not in {
            "FeatureCollection",
            "Feature",
        }:
            data_rows = [{"name": str(k), "value": float(v)} for k, v in data.items()]
        elif data is not None:
            geo_fc = self._load_fc(data)
            has_geojson_input = True

        resolved_map = (
            str(map_name).strip()
            if map_name
            else (
                f"{layer_id}_map"
                if has_geojson_input
                else (self.map_name or f"{layer_id}_map")
            )
        )
        kwargs: dict[str, Any] = {
            "name": layer_id,
            "mapName": resolved_map,
            "nameColumn": str(name_column),
            "valueColumn": str(value_column),
            "cmap": str(cmap),
            "colors": colors,
            "minVal": float(min_val) if min_val is not None else None,
            "maxVal": float(max_val) if max_val is not None else None,
            "visualMap": show_visual_map,
            "visualMapPosition": str(visual_map_position),
            "visualMapTitle": visual_map_title or str(value_column),
            "borderColor": border_color,
            "emphasisColor": str(emphasis_color),
            "showLabels": bool(show_labels),
            "visible": bool(visible),
        }
        if geo_fc is not None:
            kwargs["geoJson"] = geo_fc
        if data_rows is not None:
            kwargs["data"] = data_rows

        if values is not None:
            if isinstance(values, dict):
                kwargs["data"] = [
                    {"name": str(k), "value": float(v)} for k, v in values.items()
                ]
            else:
                kwargs["data"] = list(values)

        self.call_js_method("addChoropleth", **kwargs)
        if has_geojson_input:
            self.map_name = resolved_map
        self._layers = {
            **self._layers,
            layer_id: {"id": layer_id, "type": "choropleth", "visible": bool(visible)},
        }
        return layer_id

    def add_flow_lines(
        self,
        data: list[dict[str, Any]],
        name: str | None = None,
        *,
        color: str = "#38bdf8",
        width: float = 1.8,
        opacity: float = 0.72,
        curveness: float = 0.25,
        effect: bool = True,
        effect_period: float = 4.0,
        effect_symbol: str = "arrow",
        effect_symbol_size: float = 6.0,
        trail_length: float = 0.25,
        effect_color: str = "#ffffff",
        visible: bool = True,
    ) -> str:
        """Add animated curved flow lines with glowing particle trails.

        Each item in ``data`` may supply ``from``/``to`` ``[lng, lat]`` pairs,
        ``coords: [[lng1, lat1], [lng2, lat2]]``, or
        ``startLng``/``startLat``/``endLng``/``endLat`` keys.
        """
        layer_id = name or self._next_id("flows")
        self.call_js_method(
            "addFlowLines",
            name=layer_id,
            data=list(data),
            color=color,
            width=float(width),
            opacity=float(opacity),
            curveness=float(curveness),
            effect=bool(effect),
            effectPeriod=float(effect_period),
            effectSymbol=str(effect_symbol),
            effectSymbolSize=float(effect_symbol_size),
            trailLength=float(trail_length),
            effectColor=effect_color,
            visible=bool(visible),
        )
        self._layers = {
            **self._layers,
            layer_id: {"id": layer_id, "type": "flow_lines", "visible": bool(visible)},
        }
        return layer_id

    def add_effect_scatter(
        self,
        data: list[dict[str, Any]],
        name: str | None = None,
        *,
        color: str = "#f472b6",
        symbol_size: float = 12.0,
        ripple_scale: float = 4.0,
        ripple_period: float = 4.0,
        brush_type: str = "stroke",
        show_labels: bool = True,
        label_position: str = "right",
        visible: bool = True,
    ) -> str:
        """Add animated pulsing ripple points (ECharts ``effectScatter``)."""
        layer_id = name or self._next_id("hubs")
        self.call_js_method(
            "addEffectScatter",
            name=layer_id,
            data=list(data),
            color=color,
            symbolSize=float(symbol_size),
            rippleScale=float(ripple_scale),
            ripplePeriod=float(ripple_period),
            brushType=str(brush_type),
            showLabels=bool(show_labels),
            labelPosition=str(label_position),
            visible=bool(visible),
        )
        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "effect_scatter",
                "visible": bool(visible),
            },
        }
        return layer_id

    def add_scatter(
        self,
        data: list[dict[str, Any]],
        name: str | None = None,
        *,
        color: str = "#38bdf8",
        symbol: str = "circle",
        symbol_size: float = 10.0,
        opacity: float = 0.88,
        show_labels: bool = False,
        visible: bool = True,
    ) -> str:
        """Add static geo scatter points."""
        layer_id = name or self._next_id("scatter")
        self.call_js_method(
            "addScatter",
            name=layer_id,
            data=list(data),
            color=color,
            symbol=str(symbol),
            symbolSize=float(symbol_size),
            opacity=float(opacity),
            showLabels=bool(show_labels),
            visible=bool(visible),
        )
        self._layers = {
            **self._layers,
            layer_id: {"id": layer_id, "type": "scatter", "visible": bool(visible)},
        }
        return layer_id

    def add_heatmap(
        self,
        data: list[dict[str, Any]],
        name: str | None = None,
        *,
        radius: float = 18.0,
        blur: float = 16.0,
        min_opacity: float = 0.2,
        cmap: str = "plasma",
        colors: list[str] | None = None,
        visual_map: bool = True,
        visible: bool = True,
    ) -> str:
        """Add a geographic heatmap layer."""
        layer_id = name or self._next_id("heatmap")
        self.call_js_method(
            "addHeatmap",
            name=layer_id,
            data=list(data),
            radius=float(radius),
            blur=float(blur),
            minOpacity=float(min_opacity),
            cmap=str(cmap),
            colors=colors,
            visualMap=bool(visual_map),
            visible=bool(visible),
        )
        self._layers = {
            **self._layers,
            layer_id: {"id": layer_id, "type": "heatmap", "visible": bool(visible)},
        }
        return layer_id

    def add_geojson(
        self,
        data: dict[str, Any] | str | Path,
        name: str | None = None,
        *,
        map_name: str | None = None,
        name_column: str = "name",
        fill_color: str | None = None,
        border_color: str | None = None,
        emphasis_color: str = "#38bdf8",
        symbol_size: float = 10.0,
        show_labels: bool = False,
        visible: bool = True,
        **kwargs: Any,
    ) -> str:
        """Add a GeoJSON dataset.

        Polygon features register a geo map, while points and lines become
        scatter and line series.
        """
        fc = self._load_fc(data)
        layer_id = name or self._next_id("geojson")
        resolved_map = str(map_name).strip() if map_name else f"{layer_id}_map"
        has_polygons = any(
            isinstance(f, dict)
            and isinstance(f.get("geometry"), dict)
            and f["geometry"].get("type") in {"Polygon", "MultiPolygon"}
            for f in (fc.get("features") or [])
        )
        self.call_js_method(
            "addGeoJSON",
            name=layer_id,
            data=fc,
            mapName=resolved_map,
            nameColumn=str(name_column),
            fillColor=fill_color,
            borderColor=border_color,
            emphasisColor=emphasis_color,
            symbolSize=float(symbol_size),
            showLabels=bool(show_labels),
            visible=bool(visible),
        )
        if has_polygons:
            self.map_name = resolved_map
        self._layers = {
            **self._layers,
            layer_id: {"id": layer_id, "type": "geojson", "visible": bool(visible)},
        }
        return layer_id

    def add_vector(self, data: Any, name: str | None = None, **kwargs: Any) -> str:
        """Add vector data (GeoDataFrame, GeoJSON, Shapefile, GeoPackage, etc.)."""
        return self.add_geojson(data, name=name, **kwargs)

    def add_svg_map(
        self,
        svg: str,
        map_name: str = "custom_svg",
        *,
        values: dict[str, float] | list[dict[str, Any]] | None = None,
        name: str | None = None,
        cmap: str = "blues",
        colors: list[str] | None = None,
        min_val: float | None = None,
        max_val: float | None = None,
        visual_map: bool = True,
        visual_map_title: str = "",
        visual_map_position: str = "left",
        emphasis_color: str = "#f59e0b",
        show_labels: bool = False,
        visible: bool = True,
    ) -> str:
        """Register an inline SVG diagram or floorplan as an interactive ECharts map.

        Named SVG elements (``name="Room A"``) can be colored dynamically by
        passing ``values={"Room A": 42, ...}``.
        """
        layer_id = name or map_name
        rows: list[dict[str, Any]] = []
        if isinstance(values, dict):
            rows = [{"name": str(k), "value": float(v)} for k, v in values.items()]
        elif isinstance(values, list):
            rows = list(values)
        self.call_js_method(
            "addSvgMap",
            svg=str(svg),
            mapName=str(map_name),
            name=layer_id,
            data=rows,
            cmap=str(cmap),
            colors=colors,
            minVal=float(min_val) if min_val is not None else None,
            maxVal=float(max_val) if max_val is not None else None,
            visualMap=bool(visual_map),
            visualMapTitle=str(visual_map_title),
            visualMapPosition=str(visual_map_position),
            emphasisColor=str(emphasis_color),
            showLabels=bool(show_labels),
            visible=bool(visible),
        )
        self.map_name = str(map_name)
        if rows:
            self._layers = {
                **self._layers,
                layer_id: {"id": layer_id, "type": "svg_map", "visible": bool(visible)},
            }
        return layer_id

    def add_marker(
        self,
        lng: float,
        lat: float,
        popup: str | None = None,
        title: str | None = None,
        color: str = "#ef4444",
        size: float = 28.0,
        marker_id: str | None = None,
        tooltip: str | None = None,
        **kwargs: Any,
    ) -> str:
        """Add a pin marker on the active ECharts geo coordinate system."""
        mid = marker_id or self._next_id("marker")
        self.call_js_method(
            "addMarker",
            id=mid,
            lng=float(lng),
            lat=float(lat),
            popup=popup or tooltip or "",
            title=title or tooltip or mid,
            color=color,
            size=float(size),
        )
        return mid

    def remove_marker(self, marker_id: str) -> None:
        """Remove a pin marker by ID."""
        self.call_js_method("removeMarker", marker_id)

    def set_option(self, option: dict[str, Any], not_merge: bool = False) -> None:
        """Merge or replace raw ECharts option configuration."""
        self.call_js_method("setOption", option=dict(option), notMerge=bool(not_merge))

    # -------------------------------------------------------------------------
    # Controls & Layer Management
    # -------------------------------------------------------------------------

    def add_toolbox(self, save_as_image: bool = True, restore: bool = True) -> None:
        """Add ECharts' built-in Save-as-Image / Restore toolbox."""
        self.call_js_method(
            "addToolbox",
            saveAsImage=bool(save_as_image),
            restore=bool(restore),
        )
        self._controls = {
            **self._controls,
            "toolbox": {"type": "toolbox", "position": "bottom-right"},
        }

    def add_layer_control(self, position: str = "top-right") -> None:
        """Add a floating layer visibility toggle control."""
        self.call_js_method("addLayerControl", position=position)
        self._controls = {
            **self._controls,
            "layer-control": {"type": "layer-control", "position": position},
        }

    def add_legend(
        self,
        title: str = "Legend",
        labels: list[str] | None = None,
        colors: list[str] | None = None,
        *,
        legend_dict: dict[str, str] | None = None,
        position: str = "bottom-right",
        name: str = "legend",
        **kwargs: Any,
    ) -> None:
        """Add a floating swatch legend overlay."""
        if legend_dict is not None:
            items = [{"label": k, "color": v} for k, v in legend_dict.items()]
        else:
            lbls = list(labels or [])
            cols = list(colors or [])
            items = [
                {"label": lbl, "color": cols[i] if i < len(cols) else "#38bdf8"}
                for i, lbl in enumerate(lbls)
            ]
        self.call_js_method(
            "addLegend", id=name, title=title, items=items, position=position
        )
        self._controls = {
            **self._controls,
            f"legend-{name}": {"type": "legend", "position": position},
        }

    def set_visibility(self, layer_id: str, visible: bool) -> None:
        """Show or hide a named ECharts layer."""
        self.call_js_method("setVisibility", layer_id, bool(visible))
        if layer_id in self._layers:
            updated = dict(self._layers)
            updated[layer_id] = {**updated[layer_id], "visible": bool(visible)}
            self._layers = updated

    def remove_layer(self, layer_id: str) -> None:
        """Remove a named ECharts layer."""
        self.call_js_method("removeLayer", layer_id)
        if layer_id in self._layers:
            updated = dict(self._layers)
            del updated[layer_id]
            self._layers = updated

    # -------------------------------------------------------------------------
    # Project Serialization & HTML Export
    # -------------------------------------------------------------------------

    def to_dict(self, include_calls: bool = True) -> dict[str, Any]:
        """Serialize this EChartsMap widget to a project spec."""
        spec = super().to_dict(include_calls=include_calls)
        spec["echarts_options"] = {
            "theme": str(self.theme),
            "renderer": str(self.renderer),
            "background_color": str(self.background_color),
            "roam": self.roam,
            "title_text": str(self.title_text),
            "subtitle_text": str(self.subtitle_text),
            "map_name": str(self.map_name),
        }
        return spec

    @classmethod
    def from_dict(
        cls,
        spec: dict[str, Any],
        *,
        allow_plugins: bool = False,
    ) -> EChartsMap:
        """Reconstruct an ``EChartsMap`` from a serialized project spec."""
        widget = super().from_dict(spec, allow_plugins=allow_plugins)
        assert isinstance(widget, EChartsMap)
        opts = spec.get("echarts_options")
        if isinstance(opts, dict):
            if opts.get("theme"):
                norm = "light" if str(opts["theme"]).lower() == "light" else "dark"
                widget.theme = norm
                widget.style = norm
            if opts.get("renderer"):
                widget.renderer = (
                    "svg" if str(opts["renderer"]).lower() == "svg" else "canvas"
                )
            if "background_color" in opts:
                widget.background_color = str(opts["background_color"])
            if "roam" in opts:
                widget.roam = opts["roam"]
            if "title_text" in opts:
                widget.title_text = str(opts["title_text"])
            if "subtitle_text" in opts:
                widget.subtitle_text = str(opts["subtitle_text"])
            if "map_name" in opts:
                widget.map_name = str(opts["map_name"])
        return widget

    def _generate_html_template(self) -> str:
        """Generate standalone HTML embedding the ECharts bundle."""
        state = {
            "center": list(self.center),
            "zoom": float(self.zoom),
            "width": self.width,
            "height": self.height,
            "theme": self.theme,
            "renderer": self.renderer,
            "background_color": self.background_color,
            "roam": self.roam,
            "title_text": self.title_text,
            "subtitle_text": self.subtitle_text,
            "map_name": self.map_name,
            "layers": _redact_sensitive_mapping(dict(self._layers)),
            "controls": _redact_sensitive_mapping(dict(self._controls)),
            "js_calls": _redact_calls(self._get_export_js_calls()),
        }
        return self._generate_bundle_html(state)


__all__ = ["ECHARTS_RENDERERS", "ECHARTS_THEMES", "EChartsMap"]
