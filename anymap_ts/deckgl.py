"""Standalone DeckGL map widget implementation powered directly by deck.gl."""

from __future__ import annotations

import json
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import traitlets

from .base import MapWidget, _redact_calls, _redact_sensitive_mapping
from .basemaps import get_basemap_url
from .mixins import DataPipelineMixin
from .ogc import OGCMixin
from .utils import gdf_to_geojson, get_choropleth_colors, to_geojson

# Path to bundled static assets
STATIC_DIR = Path(__file__).parent / "static"

# Backward-compatible mapping from style aliases or Carto style URLs to XYZ basemaps
_STYLE_TO_BASEMAP: dict[str, str] = {
    "dark-matter": "CartoDB.DarkMatter",
    "dark_matter": "CartoDB.DarkMatter",
    "darkmatter": "CartoDB.DarkMatter",
    "positron": "CartoDB.Positron",
    "voyager": "CartoDB.Voyager",
    "osm": "OpenStreetMap",
    "openstreetmap": "OpenStreetMap",
    "satellite": "Esri.WorldImagery",
}


def _redact_secret_fields(config: dict[str, Any]) -> dict[str, Any]:
    """Return a shallow copy of a control/call kwargs dict without credential fields."""
    redacted = {k: v for k, v in config.items() if k != "apiKeys"}
    earth_engine = redacted.get("earthEngine")
    if isinstance(earth_engine, dict):
        redacted["earthEngine"] = {
            k: v
            for k, v in earth_engine.items()
            if k not in ("accessToken", "tokenType", "tokenExpiresIn")
        }
    return redacted


def _redact_controls_for_export(controls: dict[str, Any]) -> dict[str, Any]:
    """Strip credential fields from serialized control configs before HTML export."""
    return {
        k: (_redact_secret_fields(v) if isinstance(v, dict) else v)
        for k, v in controls.items()
    }


def _redact_calls_for_export(calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Strip credential fields from serialized JS calls before HTML export."""
    result: list[dict[str, Any]] = []
    for call in calls:
        kwargs = call.get("kwargs")
        if isinstance(kwargs, dict) and (
            "apiKeys" in kwargs or "earthEngine" in kwargs
        ):
            call = {**call, "kwargs": _redact_secret_fields(kwargs)}
        result.append(call)
    return result


def _resolve_style_basemap(style: str | dict[str, Any] | None) -> str | None:
    """Map legacy style strings to a native DeckGL raster basemap name or URL."""
    if style is None:
        return None
    if not isinstance(style, str):
        warnings.warn(
            "DeckGLMap no longer uses MapLibre style dicts; pass `basemap=` or "
            "call `add_basemap(...)` with a raster basemap name or XYZ tile URL.",
            UserWarning,
            stacklevel=3,
        )
        return None
    cleaned = style.strip()
    if not cleaned:
        return None
    # Preserve direct XYZ tile template URLs verbatim before matching aliases
    if "{z}" in cleaned and "{x}" in cleaned and "{y}" in cleaned:
        return cleaned
    lower = cleaned.lower()
    if lower in _STYLE_TO_BASEMAP:
        return _STYLE_TO_BASEMAP[lower]
    if "basemaps.cartocdn.com" in lower:
        if "dark-matter" in lower:
            return "CartoDB.DarkMatter"
        if "positron" in lower:
            return "CartoDB.Positron"
        if "voyager" in lower:
            return "CartoDB.Voyager"
    # Named xyzservices provider
    try:
        get_basemap_url(cleaned)
        return cleaned
    except (ValueError, KeyError, AttributeError):
        warnings.warn(
            f"Unrecognized DeckGLMap style {style!r} was ignored. DeckGLMap renders "
            "natively with deck.gl and does not load MapLibre style JSON; pass "
            "`basemap=` or call `add_basemap(...)` instead.",
            UserWarning,
            stacklevel=3,
        )
        return None


class DeckGLMap(DataPipelineMixin, OGCMixin, MapWidget):
    """Interactive GPU-accelerated map widget powered directly by deck.gl.

    Uses standalone ``@deck.gl/core`` (``Deck``, ``MapView``, ``GlobeView``,
    ``OrbitView``, ``WebMercatorViewport``) with native ``TileLayer`` basemaps,
    30+ deck.gl visualization layers, lighting effects, interactive hover
    tooltips, and built-in navigation and layer controls without requiring
    MapLibre or Mapbox.

    Example:
        >>> from anymap_ts import DeckGLMap
        >>> m = DeckGLMap(center=[-122.4, 37.8], zoom=10)
        >>> m.add_basemap("CartoDB.DarkMatter")
        >>> m.add_scatterplot_layer(
        ...     data=[{"coordinates": [-122.4, 37.8], "radius": 100}],
        ...     get_position="coordinates",
        ...     get_radius="radius",
        ...     get_fill_color=[255, 140, 0, 200],
        ... )
        >>> m
    """

    # Standalone DeckGL ESM and CSS bundles
    _esm = STATIC_DIR / "deckgl.js"
    _css = STATIC_DIR / "deckgl.css"

    @classmethod
    def _cdn_asset_paths(cls) -> tuple[str | None, str | None, str | None]:
        """Use the code-split DeckGL CDN entry with flat-bundle fallback."""
        js_name, css_name, _ = super()._cdn_asset_paths()
        if js_name != "deckgl.js":
            return (js_name, css_name, None)
        return ("cdn/deckgl.js", css_name, "deckgl.js")

    # DeckGL view state traits
    bearing = traitlets.Float(0.0).tag(sync=True)
    pitch = traitlets.Float(0.0).tag(sync=True)
    min_zoom = traitlets.Float(0.0).tag(sync=True)
    min_pitch = traitlets.Float(0.0).tag(sync=True)
    view_type = traitlets.Unicode("map").tag(sync=True)
    background_color = traitlets.Unicode("#0d1117").tag(sync=True)
    hover_tooltip = traitlets.Union(
        [traitlets.Bool(), traitlets.Unicode(), traitlets.Dict()],
        default_value=True,
    ).tag(sync=True)

    # DeckGL layer tracking & initial camera snapshot for live + exported resets
    _deck_layers = traitlets.Dict({}).tag(sync=True)
    initial_view_state = traitlets.Dict({}).tag(sync=True)

    def __init__(
        self,
        center: tuple[float, float] = (0.0, 0.0),
        zoom: float = 2.0,
        width: str = "100%",
        height: str = "600px",
        bearing: float = 0.0,
        pitch: float = 0.0,
        min_zoom: float = 0.0,
        max_zoom: float = 20.0,
        min_pitch: float = 0.0,
        max_pitch: float = 85.0,
        basemap: str | None = None,
        style: str | dict[str, Any] | None = None,
        view_type: str = "map",
        background_color: str = "#0d1117",
        tooltip: bool | str | dict[str, Any] = True,
        controls: dict[str, Any] | bool | None = None,
        **kwargs,
    ):
        """Initialize a standalone DeckGL map.

        Args:
            center: Map center as ``(longitude, latitude)``.
            zoom: Initial zoom level.
            width: Map width as CSS string.
            height: Map height as CSS string.
            bearing: Map bearing in degrees.
            pitch: Map pitch angle in degrees.
            min_zoom: Minimum zoom level.
            max_zoom: Maximum zoom level.
            min_pitch: Minimum pitch angle in degrees.
            max_pitch: Maximum pitch angle in degrees (default: 85).
            basemap: Optional initial basemap name (e.g. ``"CartoDB.DarkMatter"``,
                ``"OpenStreetMap"``) or XYZ tile URL template.
            style: Optional legacy basemap alias or XYZ tile URL.
            view_type: DeckGL view type (``"map"``, ``"globe"``, ``"orbit"``,
                ``"orthographic"``, or ``"first-person"``).
            background_color: CSS background color behind the deck.gl canvas.
            tooltip: Hover tooltip config: ``True`` (auto), ``False`` (disabled),
                a ``"{field}"`` template string, or a config dict.
            controls: Dict of controls to add (default:
                ``{"navigation": True, "attribution": True}``). Pass ``{}`` or
                ``False`` to disable default controls.
            **kwargs: Additional widget arguments (e.g. ``use_cdn``, ``cdn_url``).
        """
        super().__init__(
            center=list(center),
            zoom=zoom,
            width=width,
            height=height,
            bearing=bearing,
            pitch=pitch,
            min_zoom=min_zoom,
            max_zoom=max_zoom,
            min_pitch=min_pitch,
            max_pitch=max_pitch,
            view_type=view_type,
            background_color=background_color,
            hover_tooltip=tooltip,
            style=style if style is not None else "",
            **kwargs,
        )
        self._deck_layers = {}
        self._cog_layer_counter = 0
        self.initial_view_state = {
            "longitude": float(center[0]),
            "latitude": float(center[1]),
            "zoom": float(zoom),
            "pitch": float(pitch),
            "bearing": float(bearing),
            "minZoom": float(min_zoom),
            "maxZoom": float(max_zoom),
            "minPitch": float(min_pitch),
            "maxPitch": float(max_pitch),
        }

        # Add initial basemap if requested via basemap or compatible style
        initial_basemap = basemap or _resolve_style_basemap(style)
        if initial_basemap:
            self.add_basemap(initial_basemap)

        # Add default controls unless explicitly disabled
        if controls is None or controls is True:
            controls = {
                "navigation": True,
                "attribution": True,
            }

        if controls is not False:
            for control_name, config in controls.items():
                if config:
                    self.add_control(
                        control_name,
                        **(config if isinstance(config, dict) else {}),
                    )

    # -------------------------------------------------------------------------
    # Basemap Methods (Native DeckGL TileLayer + BitmapLayer)
    # -------------------------------------------------------------------------

    def add_basemap(
        self,
        basemap: str = "OpenStreetMap",
        attribution: str | None = None,
        opacity: float = 1.0,
        name: str | None = None,
        **kwargs,
    ) -> None:
        """Add a raster basemap rendered natively via DeckGL TileLayer.

        Args:
            basemap: Basemap provider name (e.g., ``"CartoDB.DarkMatter"``,
                ``"CartoDB.Positron"``, ``"OpenStreetMap"``,
                ``"Esri.WorldImagery"``) or an XYZ tile URL template.
            attribution: Custom attribution string.
            opacity: Basemap opacity between 0 and 1.
            name: Optional display name/ID for the basemap layer.
            **kwargs: Additional TileLayer options (``minZoom``, ``maxZoom``,
                ``tileSize``).
        """
        try:
            url, default_attribution = get_basemap_url(basemap)
        except (ValueError, KeyError, AttributeError) as exc:
            if "{z}" not in basemap and "://" not in basemap:
                raise ValueError(f"Unknown basemap {basemap!r}") from exc
            url = basemap
            default_attribution = ""

        label = name or basemap
        layer_id = f"basemap-{label}"

        self.call_js_method(
            "addBasemap",
            url,
            id=layer_id,
            name=label,
            attribution=attribution or default_attribution,
            opacity=opacity,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {"id": layer_id, "type": "basemap", "name": label, "url": url},
        }

    def remove_basemap(self, name: str) -> None:
        """Remove a basemap layer by name or ID.

        Args:
            name: Basemap name or ``basemap-<name>`` layer ID.
        """
        exact = self._layers.get(name)
        prefixed_id = f"basemap-{name}"
        prefixed = self._layers.get(prefixed_id)
        if isinstance(exact, dict) and exact.get("type") == "basemap":
            target_id: str | None = name
        elif isinstance(prefixed, dict) and prefixed.get("type") == "basemap":
            target_id = prefixed_id
        else:
            target_id = None
        if target_id is not None:
            layers = dict(self._layers)
            del layers[target_id]
            self._layers = layers
        self.call_js_method("removeBasemap", name)

    # -------------------------------------------------------------------------
    # DeckGL Scatterplot Layer
    # -------------------------------------------------------------------------

    def add_scatterplot_layer(
        self,
        data: Any,
        name: str | None = None,
        get_position: str | Callable = "coordinates",
        get_radius: float | str | Callable = 5,
        get_fill_color: list[int] | str | Callable | None = None,
        get_line_color: list[int] | str | Callable | None = None,
        radius_scale: float = 1,
        radius_min_pixels: float = 1,
        radius_max_pixels: float = 100,
        line_width_min_pixels: float = 1,
        stroked: bool = True,
        filled: bool = True,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add a scatterplot layer for point visualization.

        Args:
            data: Array of data objects or GeoJSON.
            name: Layer ID.
            get_position: Accessor for point position ``[lng, lat]``.
            get_radius: Accessor for point radius.
            get_fill_color: Accessor for fill color ``[r, g, b, a]``.
            get_line_color: Accessor for stroke color ``[r, g, b, a]``.
            radius_scale: Global radius multiplier.
            radius_min_pixels: Minimum radius in pixels.
            radius_max_pixels: Maximum radius in pixels.
            line_width_min_pixels: Minimum stroke width.
            stroked: Whether to draw stroke.
            filled: Whether to fill points.
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity.
            **kwargs: Additional layer props.
        """
        layer_id = name or self._next_id("scatterplot")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addScatterplotLayer",
            id=layer_id,
            data=processed_data,
            getPosition=get_position,
            getRadius=get_radius,
            getFillColor=get_fill_color or [51, 136, 255, 200],
            getLineColor=get_line_color or [255, 255, 255, 255],
            radiusScale=radius_scale,
            radiusMinPixels=radius_min_pixels,
            radiusMaxPixels=radius_max_pixels,
            lineWidthMinPixels=line_width_min_pixels,
            stroked=stroked,
            filled=filled,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "ScatterplotLayer", "id": layer_id},
        }

    # -------------------------------------------------------------------------
    # DeckGL Arc Layer
    # -------------------------------------------------------------------------

    def add_arc_layer(
        self,
        data: Any,
        name: str | None = None,
        get_source_position: str | Callable = "source",
        get_target_position: str | Callable = "target",
        get_source_color: list[int] | str | Callable | None = None,
        get_target_color: list[int] | str | Callable | None = None,
        get_width: float | str | Callable = 1,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add an arc layer for origin-destination visualization.

        Args:
            data: Array of data objects with source/target coordinates.
            name: Layer ID.
            get_source_position: Accessor for source position ``[lng, lat]``.
            get_target_position: Accessor for target position ``[lng, lat]``.
            get_source_color: Accessor for source color ``[r, g, b, a]``.
            get_target_color: Accessor for target color ``[r, g, b, a]``.
            get_width: Accessor for arc width.
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity.
            **kwargs: Additional layer props.
        """
        layer_id = name or self._next_id("arc")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addArcLayer",
            id=layer_id,
            data=processed_data,
            getSourcePosition=get_source_position,
            getTargetPosition=get_target_position,
            getSourceColor=get_source_color or [51, 136, 255, 255],
            getTargetColor=get_target_color or [255, 136, 51, 255],
            getWidth=get_width,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "ArcLayer", "id": layer_id},
        }

    # -------------------------------------------------------------------------
    # DeckGL Point Cloud Layer
    # -------------------------------------------------------------------------

    def add_point_cloud_layer(
        self,
        data: Any,
        name: str | None = None,
        get_position: str | Callable = "position",
        get_color: list[int] | str | Callable | None = None,
        get_normal: str | Callable | None = None,
        point_size: float = 2,
        size_units: str = "pixels",
        coordinate_system: str | None = None,
        coordinate_origin: list[float] | None = None,
        pickable: bool = True,
        opacity: float = 1.0,
        **kwargs,
    ) -> None:
        """Add a point cloud layer for 3D point visualization.

        Args:
            data: Array of point data with ``[x, y, z]`` coordinates.
            name: Layer ID. If None, auto-generated.
            get_position: Accessor for point position ``[x, y, z]``.
            get_color: Accessor for point color ``[r, g, b, a]``.
            get_normal: Accessor for point normal ``[nx, ny, nz]``.
            point_size: Point size in ``size_units``.
            size_units: Units for ``point_size`` (``'pixels'`` or ``'meters'``).
            coordinate_system: Coordinate system (``'CARTESIAN'``,
                ``'METER_OFFSETS'``, ``'LNGLAT'``, ``'LNGLAT_OFFSETS'``).
            coordinate_origin: Origin for offset coordinate systems
                ``[lng, lat, z]``.
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity (0-1).
            **kwargs: Additional PointCloudLayer props.

        Example:
            >>> m = DeckGLMap()
            >>> points = [
            ...     {"position": [-122.4, 37.8, 100], "color": [255, 0, 0]},
            ...     {"position": [-122.5, 37.7, 200], "color": [0, 255, 0]},
            ... ]
            >>> m.add_point_cloud_layer(
            ...     data=points,
            ...     point_size=5,
            ...     get_color="color",
            ... )
        """
        layer_id = name or self._next_id("pointcloud")
        processed_data = self._process_deck_data(data)

        layer_kwargs: dict[str, Any] = {
            "id": layer_id,
            "data": processed_data,
            "getPosition": get_position,
            "getColor": get_color or [255, 255, 255, 255],
            "pointSize": point_size,
            "sizeUnits": size_units,
            "pickable": pickable,
            "opacity": opacity,
        }

        if get_normal is not None:
            layer_kwargs["getNormal"] = get_normal
        if coordinate_system is not None:
            layer_kwargs["coordinateSystem"] = coordinate_system
        if coordinate_origin is not None:
            layer_kwargs["coordinateOrigin"] = coordinate_origin

        layer_kwargs.update(kwargs)
        self.call_js_method("addPointCloudLayer", **layer_kwargs)

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "PointCloudLayer", "id": layer_id},
        }

    # -------------------------------------------------------------------------
    # DeckGL Path Layer
    # -------------------------------------------------------------------------

    def add_path_layer(
        self,
        data: Any,
        name: str | None = None,
        get_path: str | Callable = "path",
        get_color: list[int] | str | Callable | None = None,
        get_width: float | str | Callable = 1,
        width_scale: float = 1,
        width_min_pixels: float = 1,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add a path layer for polyline visualization.

        Args:
            data: Array of data objects with path coordinates.
            name: Layer ID.
            get_path: Accessor for path coordinates ``[[lng, lat], ...]``.
            get_color: Accessor for path color ``[r, g, b, a]``.
            get_width: Accessor for path width.
            width_scale: Global width multiplier.
            width_min_pixels: Minimum width in pixels.
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity.
            **kwargs: Additional layer props.
        """
        layer_id = name or self._next_id("path")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addPathLayer",
            id=layer_id,
            data=processed_data,
            getPath=get_path,
            getColor=get_color or [51, 136, 255, 200],
            getWidth=get_width,
            widthScale=width_scale,
            widthMinPixels=width_min_pixels,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "PathLayer", "id": layer_id},
        }

    # -------------------------------------------------------------------------
    # DeckGL Polygon Layer
    # -------------------------------------------------------------------------

    def add_polygon_layer(
        self,
        data: Any,
        name: str | None = None,
        get_polygon: str | Callable = "polygon",
        get_fill_color: list[int] | str | Callable | None = None,
        get_line_color: list[int] | str | Callable | None = None,
        get_line_width: float | str | Callable = 1,
        get_elevation: float | str | Callable = 0,
        extruded: bool = False,
        wireframe: bool = False,
        filled: bool = True,
        stroked: bool = True,
        line_width_min_pixels: float = 1,
        pickable: bool = True,
        opacity: float = 0.5,
        **kwargs,
    ) -> None:
        """Add a polygon layer for filled polygon visualization.

        Args:
            data: Array of data objects with polygon coordinates.
            name: Layer ID.
            get_polygon: Accessor for polygon coordinates.
            get_fill_color: Accessor for fill color ``[r, g, b, a]``.
            get_line_color: Accessor for stroke color ``[r, g, b, a]``.
            get_line_width: Accessor for stroke width.
            get_elevation: Accessor for 3D extrusion height.
            extruded: Whether to render as 3D polygons.
            wireframe: Whether to render wireframe (extruded only).
            filled: Whether to fill polygons.
            stroked: Whether to draw stroke.
            line_width_min_pixels: Minimum stroke width.
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity.
            **kwargs: Additional layer props.
        """
        layer_id = name or self._next_id("polygon")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addPolygonLayer",
            id=layer_id,
            data=processed_data,
            getPolygon=get_polygon,
            getFillColor=get_fill_color or [51, 136, 255, 128],
            getLineColor=get_line_color or [0, 0, 255, 255],
            getLineWidth=get_line_width,
            getElevation=get_elevation,
            extruded=extruded,
            wireframe=wireframe,
            filled=filled,
            stroked=stroked,
            lineWidthMinPixels=line_width_min_pixels,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "PolygonLayer", "id": layer_id},
        }

    # -------------------------------------------------------------------------
    # DeckGL Hexagon Layer
    # -------------------------------------------------------------------------

    def add_hexagon_layer(
        self,
        data: Any,
        name: str | None = None,
        get_position: str | Callable = "coordinates",
        radius: float = 1000,
        elevation_scale: float = 4,
        extruded: bool = True,
        color_range: list[list[int]] | None = None,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add a hexagon layer for hexbin aggregation visualization.

        Args:
            data: Array of data objects with position coordinates.
            name: Layer ID.
            get_position: Accessor for point position ``[lng, lat]``.
            radius: Hexagon radius in meters.
            elevation_scale: Elevation multiplier for 3D.
            extruded: Whether to render as 3D hexagons.
            color_range: Color gradient for aggregation ``[[r, g, b], ...]``.
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity.
            **kwargs: Additional layer props.
        """
        layer_id = name or self._next_id("hexagon")
        processed_data = self._process_deck_data(data)

        default_color_range = [
            [1, 152, 189],
            [73, 227, 206],
            [216, 254, 181],
            [254, 237, 177],
            [254, 173, 84],
            [209, 55, 78],
        ]

        self.call_js_method(
            "addHexagonLayer",
            id=layer_id,
            data=processed_data,
            getPosition=get_position,
            radius=radius,
            elevationScale=elevation_scale,
            extruded=extruded,
            colorRange=color_range or default_color_range,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "HexagonLayer", "id": layer_id},
        }

    # -------------------------------------------------------------------------
    # DeckGL Heatmap Layer
    # -------------------------------------------------------------------------

    def add_heatmap_layer(
        self,
        data: Any,
        name: str | None = None,
        get_position: str | Callable = "coordinates",
        get_weight: float | str | Callable = 1,
        radius_pixels: float = 30,
        intensity: float = 1,
        threshold: float = 0.05,
        color_range: list[list[int]] | None = None,
        opacity: float = 1,
        **kwargs,
    ) -> None:
        """Add a heatmap layer for density visualization.

        Args:
            data: Array of data objects with position coordinates.
            name: Layer ID.
            get_position: Accessor for point position ``[lng, lat]``.
            get_weight: Accessor for point weight.
            radius_pixels: Influence radius in pixels.
            intensity: Intensity multiplier.
            threshold: Minimum density threshold.
            color_range: Color gradient ``[[r, g, b, a], ...]``.
            opacity: Layer opacity.
            **kwargs: Additional layer props.
        """
        layer_id = name or self._next_id("heatmap")
        processed_data = self._process_deck_data(data)

        default_color_range = [
            [255, 255, 178, 25],
            [254, 217, 118, 85],
            [254, 178, 76, 127],
            [253, 141, 60, 170],
            [240, 59, 32, 212],
            [189, 0, 38, 255],
        ]

        self.call_js_method(
            "addHeatmapLayer",
            id=layer_id,
            data=processed_data,
            getPosition=get_position,
            getWeight=get_weight,
            radiusPixels=radius_pixels,
            intensity=intensity,
            threshold=threshold,
            colorRange=color_range or default_color_range,
            opacity=opacity,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "HeatmapLayer", "id": layer_id},
        }

    # -------------------------------------------------------------------------
    # DeckGL Grid Layer
    # -------------------------------------------------------------------------

    def add_grid_layer(
        self,
        data: Any,
        name: str | None = None,
        get_position: str | Callable = "coordinates",
        cell_size: float = 200,
        elevation_scale: float = 4,
        extruded: bool = True,
        color_range: list[list[int]] | None = None,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add a grid layer for square grid aggregation visualization.

        Args:
            data: Array of data objects with position coordinates.
            name: Layer ID.
            get_position: Accessor for point position ``[lng, lat]``.
            cell_size: Grid cell size in meters.
            elevation_scale: Elevation multiplier for 3D.
            extruded: Whether to render as 3D cells.
            color_range: Color gradient ``[[r, g, b], ...]``.
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity.
            **kwargs: Additional layer props.
        """
        layer_id = name or self._next_id("grid")
        processed_data = self._process_deck_data(data)

        default_color_range = [
            [1, 152, 189],
            [73, 227, 206],
            [216, 254, 181],
            [254, 237, 177],
            [254, 173, 84],
            [209, 55, 78],
        ]

        self.call_js_method(
            "addGridLayer",
            id=layer_id,
            data=processed_data,
            getPosition=get_position,
            cellSize=cell_size,
            elevationScale=elevation_scale,
            extruded=extruded,
            colorRange=color_range or default_color_range,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "GridLayer", "id": layer_id},
        }

    # -------------------------------------------------------------------------
    # DeckGL Icon Layer
    # -------------------------------------------------------------------------

    def add_icon_layer(
        self,
        data: Any,
        name: str | None = None,
        get_position: str | Callable = "coordinates",
        get_icon: str | Callable = "icon",
        get_size: float | str | Callable = 20,
        get_color: list[int] | str | Callable | None = None,
        icon_atlas: str | None = None,
        icon_mapping: dict | None = None,
        pickable: bool = True,
        opacity: float = 1,
        **kwargs,
    ) -> None:
        """Add an icon layer for custom marker visualization.

        Args:
            data: Array of data objects with position coordinates.
            name: Layer ID.
            get_position: Accessor for icon position ``[lng, lat]``.
            get_icon: Accessor for icon name in ``icon_mapping``.
            get_size: Accessor for icon size.
            get_color: Accessor for icon tint color ``[r, g, b, a]``.
            icon_atlas: URL to icon atlas image. Defaults to a built-in pin atlas.
            icon_mapping: Dict mapping icon names to atlas coordinates.
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity.
            **kwargs: Additional layer props.
        """
        layer_id = name or self._next_id("icon")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addIconLayer",
            id=layer_id,
            data=processed_data,
            getPosition=get_position,
            getIcon=get_icon,
            getSize=get_size,
            getColor=get_color or [255, 255, 255, 255],
            iconAtlas=icon_atlas,
            iconMapping=icon_mapping,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "IconLayer", "id": layer_id},
        }

    # -------------------------------------------------------------------------
    # DeckGL Text Layer
    # -------------------------------------------------------------------------

    def add_text_layer(
        self,
        data: Any,
        name: str | None = None,
        get_position: str | Callable = "coordinates",
        get_text: str | Callable = "text",
        get_size: float | str | Callable = 12,
        get_color: list[int] | str | Callable | None = None,
        get_angle: float | str | Callable = 0,
        text_anchor: str = "middle",
        alignment_baseline: str = "center",
        pickable: bool = True,
        opacity: float = 1,
        **kwargs,
    ) -> None:
        """Add a text layer for label visualization.

        Args:
            data: Array of data objects with position and text.
            name: Layer ID.
            get_position: Accessor for text position ``[lng, lat]``.
            get_text: Accessor for text content.
            get_size: Accessor for text size.
            get_color: Accessor for text color ``[r, g, b, a]``.
            get_angle: Accessor for text rotation in degrees.
            text_anchor: Horizontal alignment (``'start'``, ``'middle'``, ``'end'``).
            alignment_baseline: Vertical alignment
                (``'top'``, ``'center'``, ``'bottom'``).
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity.
            **kwargs: Additional layer props.
        """
        layer_id = name or self._next_id("text")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addTextLayer",
            id=layer_id,
            data=processed_data,
            getPosition=get_position,
            getText=get_text,
            getSize=get_size,
            getColor=get_color or [255, 255, 255, 255],
            getAngle=get_angle,
            getTextAnchor=text_anchor,
            getAlignmentBaseline=alignment_baseline,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "TextLayer", "id": layer_id},
        }

    # -------------------------------------------------------------------------
    # DeckGL GeoJSON & Vector Layers
    # -------------------------------------------------------------------------

    def add_geojson_layer(
        self,
        data: Any,
        name: str | None = None,
        get_fill_color: list[int] | str | Callable | None = None,
        get_line_color: list[int] | str | Callable | None = None,
        get_line_width: float | str | Callable = 1,
        get_point_radius: float | str | Callable = 5,
        get_elevation: float | str | Callable = 0,
        extruded: bool = False,
        wireframe: bool = False,
        filled: bool = True,
        stroked: bool = True,
        line_width_min_pixels: float = 1,
        point_radius_min_pixels: float = 2,
        pickable: bool = True,
        opacity: float = 0.8,
        fit_bounds: bool = False,
        **kwargs,
    ) -> None:
        """Add a GeoJSON layer for rendering GeoJSON features.

        Args:
            data: GeoJSON object, GeoDataFrame, file path, or URL.
            name: Layer ID.
            get_fill_color: Accessor for fill color ``[r, g, b, a]``.
            get_line_color: Accessor for stroke color ``[r, g, b, a]``.
            get_line_width: Accessor for stroke width.
            get_point_radius: Accessor for point radius.
            get_elevation: Accessor for 3D extrusion height.
            extruded: Whether to render as 3D features.
            wireframe: Whether to render wireframe (extruded only).
            filled: Whether to fill features.
            stroked: Whether to draw stroke.
            line_width_min_pixels: Minimum stroke width.
            point_radius_min_pixels: Minimum point radius.
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity.
            fit_bounds: Whether to fit the viewport to the GeoJSON bounds.
            **kwargs: Additional layer props.
        """
        layer_id = name or self._next_id("geojson")
        is_local_non_geojson = False
        if isinstance(data, (str, Path)) and not str(data).startswith(
            ("http://", "https://")
        ):
            try:
                p = Path(data)
                is_local_non_geojson = p.exists() and p.suffix.lower() not in (
                    ".geojson",
                    ".json",
                )
            except OSError:
                is_local_non_geojson = False
        if is_local_non_geojson:
            processed_data = to_geojson(data)
        else:
            processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addGeoJsonLayer",
            id=layer_id,
            data=processed_data,
            getFillColor=get_fill_color or [51, 136, 255, 128],
            getLineColor=get_line_color or [0, 0, 0, 255],
            getLineWidth=get_line_width,
            getPointRadius=get_point_radius,
            getElevation=get_elevation,
            extruded=extruded,
            wireframe=wireframe,
            filled=filled,
            stroked=stroked,
            lineWidthMinPixels=line_width_min_pixels,
            pointRadiusMinPixels=point_radius_min_pixels,
            pickable=pickable,
            opacity=opacity,
            fitBounds=fit_bounds,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "GeoJsonLayer", "id": layer_id},
        }

    def add_vector(
        self,
        data: Any,
        name: str | None = None,
        fit_bounds: bool = True,
        **kwargs,
    ) -> None:
        """Add vector data (GeoJSON, GeoDataFrame, URL, or file path) as a GeoJsonLayer.

        Args:
            data: GeoJSON dict, GeoDataFrame, file path, or URL.
            name: Layer ID.
            fit_bounds: Whether to fit viewport to vector bounds.
            **kwargs: Additional props passed to :meth:`add_geojson_layer`.
        """
        layer_id = name or self._next_id("vector")
        is_local_geojson = False
        if isinstance(data, (str, Path)) and not str(data).startswith(
            ("http://", "https://")
        ):
            try:
                p = Path(data)
                is_local_geojson = p.exists() and p.suffix.lower() in (
                    ".geojson",
                    ".json",
                )
            except OSError:
                is_local_geojson = False
        if isinstance(data, str) and data.startswith(("http://", "https://")):
            geojson: Any = data
        elif is_local_geojson:
            geojson = self._process_deck_data(data)
        else:
            geojson = to_geojson(data)
        if isinstance(geojson, dict) and geojson.get("type") == "url":
            geojson = geojson["url"]

        self.add_geojson_layer(
            data=geojson,
            name=layer_id,
            fit_bounds=fit_bounds,
            **kwargs,
        )
        self._layers = {
            **self._layers,
            layer_id: {"id": layer_id, "type": "GeoJsonLayer"},
        }

    def add_geojson(
        self,
        data: Any,
        name: str | None = None,
        fit_bounds: bool = True,
        **kwargs,
    ) -> None:
        """Alias for :meth:`add_vector`."""
        self.add_vector(data, name=name, fit_bounds=fit_bounds, **kwargs)

    # -------------------------------------------------------------------------
    # DeckGL Contour Layer
    # -------------------------------------------------------------------------

    def add_contour_layer(
        self,
        data: Any,
        name: str | None = None,
        get_position: str | Callable = "coordinates",
        get_weight: float | str | Callable = 1,
        cell_size: float = 200,
        contours: list[dict] | None = None,
        pickable: bool = True,
        opacity: float = 1,
        **kwargs,
    ) -> None:
        """Add a contour layer for isoline visualization.

        Args:
            data: Array of data objects with position coordinates.
            name: Layer ID.
            get_position: Accessor for point position ``[lng, lat]``.
            get_weight: Accessor for point weight.
            cell_size: Grid cell size for aggregation.
            contours: Contour definitions ``[{threshold, color, strokeWidth}, ...]``.
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity.
            **kwargs: Additional layer props.
        """
        layer_id = name or self._next_id("contour")
        processed_data = self._process_deck_data(data)

        default_contours = [
            {"threshold": 1, "color": [255, 255, 255], "strokeWidth": 1},
            {"threshold": 5, "color": [51, 136, 255], "strokeWidth": 2},
            {"threshold": 10, "color": [0, 0, 255], "strokeWidth": 3},
        ]

        self.call_js_method(
            "addContourLayer",
            id=layer_id,
            data=processed_data,
            getPosition=get_position,
            getWeight=get_weight,
            cellSize=cell_size,
            contours=contours or default_contours,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "ContourLayer", "id": layer_id},
        }

    # -------------------------------------------------------------------------
    # DeckGL Screen Grid Layer
    # -------------------------------------------------------------------------

    def add_screen_grid_layer(
        self,
        data: Any,
        name: str | None = None,
        get_position: str | Callable = "coordinates",
        get_weight: float | str | Callable = 1,
        cell_size_pixels: float = 50,
        color_range: list[list[int]] | None = None,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add a screen grid layer for screen-space grid aggregation.

        Args:
            data: Array of data objects with position coordinates.
            name: Layer ID.
            get_position: Accessor for point position ``[lng, lat]``.
            get_weight: Accessor for point weight.
            cell_size_pixels: Grid cell size in pixels.
            color_range: Color gradient ``[[r, g, b, a], ...]``.
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity.
            **kwargs: Additional layer props.
        """
        layer_id = name or self._next_id("screengrid")
        processed_data = self._process_deck_data(data)

        default_color_range = [
            [255, 255, 178, 25],
            [254, 217, 118, 85],
            [254, 178, 76, 127],
            [253, 141, 60, 170],
            [240, 59, 32, 212],
            [189, 0, 38, 255],
        ]

        self.call_js_method(
            "addScreenGridLayer",
            id=layer_id,
            data=processed_data,
            getPosition=get_position,
            getWeight=get_weight,
            cellSizePixels=cell_size_pixels,
            colorRange=color_range or default_color_range,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "ScreenGridLayer", "id": layer_id},
        }

    # -------------------------------------------------------------------------
    # Generic DeckGL Layer
    # -------------------------------------------------------------------------

    def add_deckgl_layer(
        self,
        layer_type: str,
        data: Any,
        name: str | None = None,
        **kwargs,
    ) -> None:
        """Add any supported deck.gl layer type using a single generic method.

        Args:
            layer_type: DeckGL layer class name (e.g., ``'ScatterplotLayer'``,
                ``'ArcLayer'``, ``'HexagonLayer'``, ``'TripsLayer'``, etc.).
            data: Array of data objects, GeoJSON, or URL.
            name: Layer ID. If None, auto-generated from ``layer_type``.
            **kwargs: Layer-specific properties passed directly to deck.gl.

        Example:
            >>> m = DeckGLMap()
            >>> m.add_deckgl_layer(
            ...     "LineLayer",
            ...     data=lines_data,
            ...     getSourcePosition="source",
            ...     getTargetPosition="target",
            ...     getColor=[0, 128, 255],
            ... )
        """
        layer_type_clean = layer_type.replace("Layer", "")
        prefix = layer_type_clean.lower()
        layer_id = name or self._next_id(prefix)
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addDeckGLLayer",
            layerType=layer_type,
            id=layer_id,
            data=processed_data,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": layer_type, "id": layer_id},
        }

    # -------------------------------------------------------------------------
    # DeckGL Trips Layer
    # -------------------------------------------------------------------------

    def add_trips_layer(
        self,
        data: Any,
        name: str | None = None,
        get_path: str | Callable = "waypoints",
        get_timestamps: str | Callable = "timestamps",
        get_color: list[int] | str | Callable | None = None,
        width_min_pixels: float = 2,
        trail_length: float = 180,
        current_time: float = 0,
        pickable: bool = True,
        opacity: float = 0.8,
        animate: bool = True,
        animation_speed: float = 30,
        **kwargs,
    ) -> None:
        """Add a trips layer for animated path visualization.

        Args:
            data: Array of trip objects with waypoints and timestamps.
            name: Layer ID. If None, auto-generated.
            get_path: Accessor for waypoint coordinates ``[[lng, lat], ...]``.
            get_timestamps: Accessor for timestamps at each waypoint.
            get_color: Accessor for trip color ``[r, g, b]`` or ``[r, g, b, a]``.
            width_min_pixels: Minimum trail width in pixels.
            trail_length: Trail length in timestamp units.
            current_time: Initial animation time.
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity (0-1).
            animate: Whether to continuously animate the trips loop.
            animation_speed: Timestamp units per second when animating.
            **kwargs: Additional TripsLayer props.

        Example:
            >>> m = DeckGLMap()
            >>> trips = [
            ...     {
            ...         "waypoints": [[-122.4, 37.8], [-122.5, 37.7]],
            ...         "timestamps": [0, 100],
            ...     }
            ... ]
            >>> m.add_trips_layer(data=trips, trail_length=180, current_time=50)
        """
        layer_id = name or self._next_id("trips")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addTripsLayer",
            id=layer_id,
            data=processed_data,
            getPath=get_path,
            getTimestamps=get_timestamps,
            getColor=get_color or [253, 128, 93],
            widthMinPixels=width_min_pixels,
            trailLength=trail_length,
            currentTime=current_time,
            pickable=pickable,
            opacity=opacity,
            animate=animate,
            animationSpeed=animation_speed,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "TripsLayer", "id": layer_id},
        }

    def set_trips_time(self, layer_id: str, current_time: float) -> None:
        """Set the current timestamp of a TripsLayer."""
        self.call_js_method("setTripsTime", layer_id, current_time)

    def pause_trips(self, layer_id: str) -> None:
        """Pause an animated TripsLayer."""
        self.call_js_method("pauseTrips", layer_id)

    def play_trips(self, layer_id: str, speed: float | None = None) -> None:
        """Resume or start animation of a TripsLayer.

        Args:
            layer_id: Layer identifier.
            speed: Optional animation speed override (timestamp units per second).
                When omitted, resumes with the previously configured speed (or 30
                when starting a static TripsLayer for the first time).
        """
        kwargs: dict[str, Any] = {}
        if speed is not None:
            kwargs["speed"] = speed
        self.call_js_method("playTrips", layer_id, **kwargs)

    # -------------------------------------------------------------------------
    # DeckGL Line Layer
    # -------------------------------------------------------------------------

    def add_line_layer(
        self,
        data: Any,
        name: str | None = None,
        get_source_position: str | Callable = "sourcePosition",
        get_target_position: str | Callable = "targetPosition",
        get_color: list[int] | str | Callable | None = None,
        get_width: float | str | Callable = 1,
        width_min_pixels: float = 1,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add a line layer for straight line segment visualization.

        Args:
            data: Array of line objects with source/target positions.
            name: Layer ID. If None, auto-generated.
            get_source_position: Accessor for source position ``[lng, lat]``.
            get_target_position: Accessor for target position ``[lng, lat]``.
            get_color: Accessor for line color ``[r, g, b, a]``.
            get_width: Accessor for line width.
            width_min_pixels: Minimum line width in pixels.
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity (0-1).
            **kwargs: Additional LineLayer props.

        Example:
            >>> m = DeckGLMap()
            >>> lines = [
            ...     {
            ...         "sourcePosition": [-122.4, 37.8],
            ...         "targetPosition": [-122.5, 37.7],
            ...     },
            ... ]
            >>> m.add_line_layer(data=lines, get_color=[0, 128, 255], get_width=2)
        """
        layer_id = name or self._next_id("line")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addLineLayer",
            id=layer_id,
            data=processed_data,
            getSourcePosition=get_source_position,
            getTargetPosition=get_target_position,
            getColor=get_color or [51, 136, 255, 200],
            getWidth=get_width,
            widthMinPixels=width_min_pixels,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "LineLayer", "id": layer_id},
        }

    # -------------------------------------------------------------------------
    # DeckGL COG & STAC Layers
    # -------------------------------------------------------------------------

    def add_cog_layer(
        self,
        url: str,
        name: str | None = None,
        opacity: float = 1.0,
        visible: bool = True,
        debug: bool = False,
        debug_opacity: float = 0.25,
        max_error: float = 0.125,
        fit_bounds: bool = True,
        before_id: str | None = None,
        **kwargs,
    ) -> None:
        """Add a Cloud Optimized GeoTIFF (COG) layer via deck.gl-geotiff.

        Args:
            url: URL to the Cloud Optimized GeoTIFF file.
            name: Layer ID. If None, auto-generated.
            opacity: Layer opacity (0-1).
            visible: Whether layer is visible.
            debug: Show reprojection mesh for debugging.
            debug_opacity: Opacity of debug mesh (0-1).
            max_error: Maximum reprojection error in pixels.
            fit_bounds: Whether to fit viewport to COG bounds after loading.
            before_id: Deprecated. Standalone DeckGL renders layers in insertion
                order; passing ``before_id`` emits a ``DeprecationWarning``.
            **kwargs: Additional COGLayer props.

        Example:
            >>> m = DeckGLMap()
            >>> m.add_cog_layer(
            ...     "https://example.com/landcover.tif",
            ...     name="landcover",
            ...     opacity=0.8,
            ... )
        """
        if before_id is not None:
            warnings.warn(
                "`before_id` is ignored in standalone DeckGLMap; layers render in "
                "insertion order above basemaps.",
                DeprecationWarning,
                stacklevel=2,
            )
        counter = getattr(self, "_cog_layer_counter", 0)
        layer_id = name or f"cog-{counter}"
        self._cog_layer_counter = counter + 1

        self.call_js_method(
            "addCOGLayer",
            id=layer_id,
            geotiff=url,
            opacity=opacity,
            visible=visible,
            debug=debug,
            debugOpacity=debug_opacity,
            maxError=max_error,
            fitBounds=fit_bounds,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "COGLayer", "id": layer_id, "url": url},
        }

    def remove_cog_layer(self, layer_id: str) -> None:
        """Remove a COG layer.

        Args:
            layer_id: Layer identifier to remove.
        """
        self.remove_deck_layer(layer_id)

    def add_stac_layer(
        self,
        url: str | None = None,
        item: Any | None = None,
        assets: list[str] | None = None,
        colormap: str | None = None,
        rescale: list[float] | None = None,
        opacity: float = 1.0,
        layer_id: str | None = None,
        titiler_endpoint: str = "https://titiler.xyz",
        attribution: str = "",
        fit_bounds: bool = True,
        **kwargs,
    ) -> None:
        """Add a STAC item raster layer via TiTiler rendered in DeckGL TileLayer.

        Args:
            url: URL to a STAC item JSON.
            item: A pystac Item object.
            assets: List of asset names/bands to visualize.
            colormap: Colormap name (e.g., ``'viridis'``).
            rescale: Min/max values for rescaling as ``[min, max]``.
            opacity: Layer opacity (0-1).
            layer_id: Custom layer identifier.
            titiler_endpoint: TiTiler server endpoint URL.
            attribution: Attribution text for the layer.
            fit_bounds: Whether to fit map to STAC item bounds (applies when
                ``item`` with a ``bbox`` is provided; URL-only callers should
                call :meth:`fit_bounds` manually if desired).
            **kwargs: Additional TileLayer options.
        """
        if url is None and item is None:
            raise ValueError("Either 'url' or 'item' must be provided")
        if url is not None and item is not None:
            raise ValueError("Provide either 'url' or 'item', not both")

        if item is not None:
            if hasattr(item, "to_dict") and hasattr(item, "self_href"):
                stac_url = item.self_href
                if not stac_url and hasattr(item, "links"):
                    for link in item.links:
                        if link.rel == "self":
                            stac_url = link.href
                            break
                if not stac_url:
                    raise ValueError(
                        "STAC item must have a self_href or self link for "
                        "tile generation"
                    )
            else:
                raise ValueError(
                    "Item must be a pystac Item object with to_dict() and "
                    "self_href attributes"
                )
        else:
            stac_url = url

        tile_params: dict[str, Any] = {"url": stac_url}
        if assets:
            tile_params["assets"] = list(assets)
        if colormap:
            tile_params["colormap_name"] = colormap
        if rescale:
            if len(rescale) == 2:
                tile_params["rescale"] = f"{rescale[0]},{rescale[1]}"
            else:
                raise ValueError("rescale must be a list of two values [min, max]")

        query_string = urlencode(tile_params, doseq=True)
        endpoint = titiler_endpoint.rstrip("/")
        tile_url = (
            f"{endpoint}/stac/tiles/WebMercatorQuad/{{z}}/{{x}}/{{y}}"
            f"?{query_string}"
        )
        layer_name = layer_id or self._next_id("stac")

        self.add_tile_layer(
            tile_url,
            name=layer_name,
            opacity=opacity,
            attribution=attribution,
            **kwargs,
        )

        if fit_bounds and item is not None:
            bbox = getattr(item, "bbox", None)
            if bbox and len(bbox) == 4:
                self.fit_bounds(list(bbox))

    # -------------------------------------------------------------------------
    # Additional DeckGL Layer Types
    # -------------------------------------------------------------------------

    def add_bitmap_layer(
        self,
        image: str,
        bounds: list[float],
        name: str | None = None,
        opacity: float = 1.0,
        visible: bool = True,
        pickable: bool = False,
        desaturate: float = 0,
        transparent_color: list[int] | None = None,
        tint_color: list[int] | None = None,
        **kwargs,
    ) -> None:
        """Add a bitmap layer for raster image overlay.

        Args:
            image: URL or data URI of the image.
            bounds: Bounding box ``[west, south, east, north]``.
            name: Layer ID.
            opacity: Layer opacity (0-1).
            visible: Whether layer is visible.
            pickable: Whether layer responds to hover/click.
            desaturate: Desaturation amount (0-1).
            transparent_color: Color to make transparent ``[r, g, b, a]``.
            tint_color: Color to tint the image ``[r, g, b]``.
            **kwargs: Additional BitmapLayer props.
        """
        layer_id = name or self._next_id("bitmap")

        self.call_js_method(
            "addBitmapLayer",
            id=layer_id,
            image=image,
            bounds=bounds,
            opacity=opacity,
            visible=visible,
            pickable=pickable,
            desaturate=desaturate,
            transparentColor=transparent_color or [0, 0, 0, 0],
            tintColor=tint_color or [255, 255, 255],
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "BitmapLayer", "id": layer_id},
        }

    def add_column_layer(
        self,
        data: Any,
        name: str | None = None,
        get_position: str | Callable = "coordinates",
        get_fill_color: list[int] | str | Callable | None = None,
        get_line_color: list[int] | str | Callable | None = None,
        get_elevation: float | str | Callable = 1000,
        radius: float = 1000,
        disk_resolution: int = 20,
        elevation_scale: float = 1,
        coverage: float = 1,
        extruded: bool = True,
        filled: bool = True,
        stroked: bool = False,
        wireframe: bool = False,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add a column layer for 3D column/bar visualization.

        Args:
            data: Array of data objects with position coordinates.
            name: Layer ID.
            get_position: Accessor for column position ``[lng, lat]``.
            get_fill_color: Accessor for fill color ``[r, g, b, a]``.
            get_line_color: Accessor for stroke color ``[r, g, b, a]``.
            get_elevation: Accessor for column height.
            radius: Column radius in meters.
            disk_resolution: Number of sides for column polygon.
            elevation_scale: Elevation multiplier.
            coverage: Column coverage (0-1).
            extruded: Whether to extrude columns.
            filled: Whether to fill columns.
            stroked: Whether to stroke columns.
            wireframe: Whether to render as wireframe.
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity.
            **kwargs: Additional ColumnLayer props.
        """
        layer_id = name or self._next_id("column")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addColumnLayer",
            id=layer_id,
            data=processed_data,
            getPosition=get_position,
            getFillColor=get_fill_color or [255, 140, 0, 200],
            getLineColor=get_line_color or [0, 0, 0, 255],
            getElevation=get_elevation,
            radius=radius,
            diskResolution=disk_resolution,
            elevationScale=elevation_scale,
            coverage=coverage,
            extruded=extruded,
            filled=filled,
            stroked=stroked,
            wireframe=wireframe,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "ColumnLayer", "id": layer_id},
        }

    def add_grid_cell_layer(
        self,
        data: Any,
        name: str | None = None,
        get_position: str | Callable = "coordinates",
        get_color: list[int] | str | Callable | None = None,
        get_elevation: float | str | Callable = 1000,
        cell_size: float = 200,
        coverage: float = 1,
        elevation_scale: float = 1,
        extruded: bool = True,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add a grid cell layer for pre-aggregated grid visualization.

        Args:
            data: Array of data objects with position coordinates.
            name: Layer ID.
            get_position: Accessor for cell position ``[lng, lat]``.
            get_color: Accessor for cell color ``[r, g, b, a]``.
            get_elevation: Accessor for cell height.
            cell_size: Cell size in meters.
            coverage: Cell coverage (0-1).
            elevation_scale: Elevation multiplier.
            extruded: Whether to extrude cells.
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity.
            **kwargs: Additional GridCellLayer props.
        """
        layer_id = name or self._next_id("gridcell")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addGridCellLayer",
            id=layer_id,
            data=processed_data,
            getPosition=get_position,
            getColor=get_color or [255, 140, 0, 200],
            getElevation=get_elevation,
            cellSize=cell_size,
            coverage=coverage,
            elevationScale=elevation_scale,
            extruded=extruded,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "GridCellLayer", "id": layer_id},
        }

    def add_solid_polygon_layer(
        self,
        data: Any,
        name: str | None = None,
        get_polygon: str | Callable = "polygon",
        get_fill_color: list[int] | str | Callable | None = None,
        get_line_color: list[int] | str | Callable | None = None,
        get_elevation: float | str | Callable = 0,
        filled: bool = True,
        extruded: bool = False,
        wireframe: bool = False,
        elevation_scale: float = 1,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add a solid polygon layer for filled polygon visualization.

        Args:
            data: Array of data objects with polygon coordinates.
            name: Layer ID.
            get_polygon: Accessor for polygon coordinates.
            get_fill_color: Accessor for fill color ``[r, g, b, a]``.
            get_line_color: Accessor for stroke color ``[r, g, b, a]``.
            get_elevation: Accessor for 3D extrusion height.
            filled: Whether to fill polygons.
            extruded: Whether to render as 3D polygons.
            wireframe: Whether to render wireframe.
            elevation_scale: Elevation multiplier.
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity.
            **kwargs: Additional SolidPolygonLayer props.
        """
        layer_id = name or self._next_id("solidpolygon")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addSolidPolygonLayer",
            id=layer_id,
            data=processed_data,
            getPolygon=get_polygon,
            getFillColor=get_fill_color or [51, 136, 255, 128],
            getLineColor=get_line_color or [0, 0, 0, 255],
            getElevation=get_elevation,
            filled=filled,
            extruded=extruded,
            wireframe=wireframe,
            elevationScale=elevation_scale,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "SolidPolygonLayer", "id": layer_id},
        }

    def add_tile_layer(
        self,
        data: str | list[str],
        name: str | None = None,
        min_zoom: int = 0,
        max_zoom: int = 19,
        tile_size: int = 256,
        pickable: bool = False,
        visible: bool = True,
        opacity: float = 1.0,
        **kwargs,
    ) -> None:
        """Add a tile layer for raster tile visualization.

        Args:
            data: Tile URL template with ``{z}/{x}/{y}`` placeholders.
            name: Layer ID.
            min_zoom: Minimum zoom level.
            max_zoom: Maximum zoom level.
            tile_size: Tile size in pixels.
            pickable: Whether layer responds to hover/click.
            visible: Whether layer is visible.
            opacity: Layer opacity (0-1).
            **kwargs: Additional TileLayer props.
        """
        layer_id = name or self._next_id("tile")

        self.call_js_method(
            "addTileLayer",
            id=layer_id,
            data=data,
            minZoom=min_zoom,
            maxZoom=max_zoom,
            tileSize=tile_size,
            pickable=pickable,
            visible=visible,
            opacity=opacity,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "TileLayer", "id": layer_id},
        }

    def add_mvt_layer(
        self,
        data: str | list[str],
        name: str | None = None,
        min_zoom: int = 0,
        max_zoom: int = 14,
        binary: bool = True,
        get_fill_color: list[int] | str | Callable | None = None,
        get_line_color: list[int] | str | Callable | None = None,
        get_line_width: float | str | Callable = 1,
        get_point_radius: float | str | Callable = 5,
        line_width_min_pixels: float = 1,
        point_radius_min_pixels: float = 2,
        pickable: bool = True,
        visible: bool = True,
        opacity: float = 1.0,
        **kwargs,
    ) -> None:
        """Add a Mapbox Vector Tile (MVT) layer.

        Args:
            data: MVT tile URL template with ``{z}/{x}/{y}`` placeholders.
            name: Layer ID.
            min_zoom: Minimum zoom level.
            max_zoom: Maximum zoom level.
            binary: Whether to use binary format.
            get_fill_color: Accessor for fill color ``[r, g, b, a]``.
            get_line_color: Accessor for stroke color ``[r, g, b, a]``.
            get_line_width: Accessor for line width.
            get_point_radius: Accessor for point radius.
            line_width_min_pixels: Minimum line width in pixels.
            point_radius_min_pixels: Minimum point radius in pixels.
            pickable: Whether layer responds to hover/click.
            visible: Whether layer is visible.
            opacity: Layer opacity (0-1).
            **kwargs: Additional MVTLayer props.
        """
        layer_id = name or self._next_id("mvt")

        self.call_js_method(
            "addMVTLayer",
            id=layer_id,
            data=data,
            minZoom=min_zoom,
            maxZoom=max_zoom,
            binary=binary,
            getFillColor=get_fill_color or [51, 136, 255, 128],
            getLineColor=get_line_color or [0, 0, 0, 255],
            getLineWidth=get_line_width,
            getPointRadius=get_point_radius,
            lineWidthMinPixels=line_width_min_pixels,
            pointRadiusMinPixels=point_radius_min_pixels,
            pickable=pickable,
            visible=visible,
            opacity=opacity,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "MVTLayer", "id": layer_id},
        }

    def add_tile3d_layer(
        self,
        data: str,
        name: str | None = None,
        point_size: float = 1,
        pickable: bool = True,
        visible: bool = True,
        opacity: float = 1.0,
        load_options: dict | None = None,
        **kwargs,
    ) -> None:
        """Add a 3D Tiles layer for 3D building/terrain visualization.

        Args:
            data: URL to ``tileset.json``.
            name: Layer ID.
            point_size: Point size for point cloud tiles.
            pickable: Whether layer responds to hover/click.
            visible: Whether layer is visible.
            opacity: Layer opacity (0-1).
            load_options: Loader options for tile loading.
            **kwargs: Additional Tile3DLayer props.
        """
        layer_id = name or self._next_id("tile3d")

        self.call_js_method(
            "addTile3DLayer",
            id=layer_id,
            data=data,
            pointSize=point_size,
            pickable=pickable,
            visible=visible,
            opacity=opacity,
            loadOptions=load_options or {},
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "Tile3DLayer", "id": layer_id},
        }

    def add_terrain_layer(
        self,
        elevation_data: str | list[str],
        name: str | None = None,
        texture: str | None = None,
        mesh_max_error: float = 4.0,
        bounds: list[float] | None = None,
        elevation_decoder: dict | None = None,
        pickable: bool = False,
        visible: bool = True,
        opacity: float = 1.0,
        wireframe: bool = False,
        **kwargs,
    ) -> None:
        """Add a terrain layer for 3D terrain visualization.

        Args:
            elevation_data: URL to elevation tiles.
            name: Layer ID.
            texture: URL to texture tiles for terrain surface.
            mesh_max_error: Maximum mesh error in meters.
            bounds: Bounding box ``[west, south, east, north]``.
            elevation_decoder: Decoder for elevation data format.
            pickable: Whether layer responds to hover/click.
            visible: Whether layer is visible.
            opacity: Layer opacity (0-1).
            wireframe: Whether to render as wireframe.
            **kwargs: Additional TerrainLayer props.
        """
        layer_id = name or self._next_id("terrain")

        default_decoder = {
            "rScaler": 256,
            "gScaler": 1,
            "bScaler": 1 / 256,
            "offset": -32768,
        }

        self.call_js_method(
            "addTerrainLayer",
            id=layer_id,
            elevationData=elevation_data,
            texture=texture,
            meshMaxError=mesh_max_error,
            bounds=bounds,
            elevationDecoder=elevation_decoder or default_decoder,
            pickable=pickable,
            visible=visible,
            opacity=opacity,
            wireframe=wireframe,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "TerrainLayer", "id": layer_id},
        }

    def add_great_circle_layer(
        self,
        data: Any,
        name: str | None = None,
        get_source_position: str | Callable = "source",
        get_target_position: str | Callable = "target",
        get_source_color: list[int] | str | Callable | None = None,
        get_target_color: list[int] | str | Callable | None = None,
        get_width: float | str | Callable = 1,
        width_min_pixels: float = 1,
        width_max_pixels: float = 100,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add a great circle layer for geodesic arc visualization.

        Args:
            data: Array of data objects with source/target coordinates.
            name: Layer ID.
            get_source_position: Accessor for source position ``[lng, lat]``.
            get_target_position: Accessor for target position ``[lng, lat]``.
            get_source_color: Accessor for source color ``[r, g, b, a]``.
            get_target_color: Accessor for target color ``[r, g, b, a]``.
            get_width: Accessor for line width.
            width_min_pixels: Minimum line width in pixels.
            width_max_pixels: Maximum line width in pixels.
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity.
            **kwargs: Additional GreatCircleLayer props.
        """
        layer_id = name or self._next_id("greatcircle")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addGreatCircleLayer",
            id=layer_id,
            data=processed_data,
            getSourcePosition=get_source_position,
            getTargetPosition=get_target_position,
            getSourceColor=get_source_color or [51, 136, 255, 255],
            getTargetColor=get_target_color or [255, 136, 51, 255],
            getWidth=get_width,
            widthMinPixels=width_min_pixels,
            widthMaxPixels=width_max_pixels,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "GreatCircleLayer", "id": layer_id},
        }

    def add_h3_hexagon_layer(
        self,
        data: Any,
        name: str | None = None,
        get_hexagon: str | Callable = "hexagon",
        get_fill_color: list[int] | str | Callable | None = None,
        get_line_color: list[int] | str | Callable | None = None,
        get_elevation: float | str | Callable = 0,
        filled: bool = True,
        stroked: bool = True,
        extruded: bool = False,
        wireframe: bool = False,
        elevation_scale: float = 1,
        coverage: float = 1,
        high_precision: bool = False,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add an H3 hexagon layer for H3 spatial index visualization.

        Args:
            data: Array of data objects with H3 index.
            name: Layer ID.
            get_hexagon: Accessor for H3 index string.
            get_fill_color: Accessor for fill color ``[r, g, b, a]``.
            get_line_color: Accessor for stroke color ``[r, g, b, a]``.
            get_elevation: Accessor for 3D extrusion height.
            filled: Whether to fill hexagons.
            stroked: Whether to stroke hexagons.
            extruded: Whether to render as 3D hexagons.
            wireframe: Whether to render wireframe.
            elevation_scale: Elevation multiplier.
            coverage: Hexagon coverage (0-1).
            high_precision: Use high precision rendering.
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity.
            **kwargs: Additional H3HexagonLayer props.
        """
        layer_id = name or self._next_id("h3hexagon")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addH3HexagonLayer",
            id=layer_id,
            data=processed_data,
            getHexagon=get_hexagon,
            getFillColor=get_fill_color or [51, 136, 255, 128],
            getLineColor=get_line_color or [0, 0, 0, 255],
            getElevation=get_elevation,
            filled=filled,
            stroked=stroked,
            extruded=extruded,
            wireframe=wireframe,
            elevationScale=elevation_scale,
            coverage=coverage,
            highPrecision=high_precision,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "H3HexagonLayer", "id": layer_id},
        }

    def add_h3_cluster_layer(
        self,
        data: Any,
        name: str | None = None,
        get_hexagons: str | Callable = "hexagons",
        get_fill_color: list[int] | str | Callable | None = None,
        get_line_color: list[int] | str | Callable | None = None,
        get_line_width: float | str | Callable = 1,
        filled: bool = True,
        stroked: bool = True,
        extruded: bool = False,
        elevation_scale: float = 1,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add an H3 cluster layer for grouped H3 cell visualization.

        Args:
            data: Array of data objects with H3 index arrays.
            name: Layer ID.
            get_hexagons: Accessor for array of H3 index strings.
            get_fill_color: Accessor for fill color ``[r, g, b, a]``.
            get_line_color: Accessor for stroke color ``[r, g, b, a]``.
            get_line_width: Accessor for line width.
            filled: Whether to fill clusters.
            stroked: Whether to stroke clusters.
            extruded: Whether to render as 3D.
            elevation_scale: Elevation multiplier.
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity.
            **kwargs: Additional H3ClusterLayer props.
        """
        layer_id = name or self._next_id("h3cluster")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addH3ClusterLayer",
            id=layer_id,
            data=processed_data,
            getHexagons=get_hexagons,
            getFillColor=get_fill_color or [51, 136, 255, 128],
            getLineColor=get_line_color or [0, 0, 0, 255],
            getLineWidth=get_line_width,
            filled=filled,
            stroked=stroked,
            extruded=extruded,
            elevationScale=elevation_scale,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "H3ClusterLayer", "id": layer_id},
        }

    def add_s2_layer(
        self,
        data: Any,
        name: str | None = None,
        get_s2_token: str | Callable = "s2Token",
        get_fill_color: list[int] | str | Callable | None = None,
        get_line_color: list[int] | str | Callable | None = None,
        get_line_width: float | str | Callable = 1,
        get_elevation: float | str | Callable = 0,
        filled: bool = True,
        stroked: bool = True,
        extruded: bool = False,
        wireframe: bool = False,
        elevation_scale: float = 1,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add an S2 layer for S2 geometry cell visualization.

        Args:
            data: Array of data objects with S2 token.
            name: Layer ID.
            get_s2_token: Accessor for S2 token string.
            get_fill_color: Accessor for fill color ``[r, g, b, a]``.
            get_line_color: Accessor for stroke color ``[r, g, b, a]``.
            get_line_width: Accessor for line width.
            get_elevation: Accessor for 3D extrusion height.
            filled: Whether to fill cells.
            stroked: Whether to stroke cells.
            extruded: Whether to render as 3D.
            wireframe: Whether to render wireframe.
            elevation_scale: Elevation multiplier.
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity.
            **kwargs: Additional S2Layer props.
        """
        layer_id = name or self._next_id("s2")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addS2Layer",
            id=layer_id,
            data=processed_data,
            getS2Token=get_s2_token,
            getFillColor=get_fill_color or [51, 136, 255, 128],
            getLineColor=get_line_color or [0, 0, 0, 255],
            getLineWidth=get_line_width,
            getElevation=get_elevation,
            filled=filled,
            stroked=stroked,
            extruded=extruded,
            wireframe=wireframe,
            elevationScale=elevation_scale,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "S2Layer", "id": layer_id},
        }

    def add_quadkey_layer(
        self,
        data: Any,
        name: str | None = None,
        get_quadkey: str | Callable = "quadkey",
        get_fill_color: list[int] | str | Callable | None = None,
        get_line_color: list[int] | str | Callable | None = None,
        get_line_width: float | str | Callable = 1,
        get_elevation: float | str | Callable = 0,
        filled: bool = True,
        stroked: bool = True,
        extruded: bool = False,
        wireframe: bool = False,
        elevation_scale: float = 1,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add a Quadkey layer for Bing Maps tile index visualization.

        Args:
            data: Array of data objects with quadkey.
            name: Layer ID.
            get_quadkey: Accessor for quadkey string.
            get_fill_color: Accessor for fill color ``[r, g, b, a]``.
            get_line_color: Accessor for stroke color ``[r, g, b, a]``.
            get_line_width: Accessor for line width.
            get_elevation: Accessor for 3D extrusion height.
            filled: Whether to fill cells.
            stroked: Whether to stroke cells.
            extruded: Whether to render as 3D.
            wireframe: Whether to render wireframe.
            elevation_scale: Elevation multiplier.
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity.
            **kwargs: Additional QuadkeyLayer props.
        """
        layer_id = name or self._next_id("quadkey")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addQuadkeyLayer",
            id=layer_id,
            data=processed_data,
            getQuadkey=get_quadkey,
            getFillColor=get_fill_color or [51, 136, 255, 128],
            getLineColor=get_line_color or [0, 0, 0, 255],
            getLineWidth=get_line_width,
            getElevation=get_elevation,
            filled=filled,
            stroked=stroked,
            extruded=extruded,
            wireframe=wireframe,
            elevationScale=elevation_scale,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "QuadkeyLayer", "id": layer_id},
        }

    def add_geohash_layer(
        self,
        data: Any,
        name: str | None = None,
        get_geohash: str | Callable = "geohash",
        get_fill_color: list[int] | str | Callable | None = None,
        get_line_color: list[int] | str | Callable | None = None,
        get_line_width: float | str | Callable = 1,
        get_elevation: float | str | Callable = 0,
        filled: bool = True,
        stroked: bool = True,
        extruded: bool = False,
        wireframe: bool = False,
        elevation_scale: float = 1,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add a Geohash layer for geohash cell visualization.

        Args:
            data: Array of data objects with geohash.
            name: Layer ID.
            get_geohash: Accessor for geohash string.
            get_fill_color: Accessor for fill color ``[r, g, b, a]``.
            get_line_color: Accessor for stroke color ``[r, g, b, a]``.
            get_line_width: Accessor for line width.
            get_elevation: Accessor for 3D extrusion height.
            filled: Whether to fill cells.
            stroked: Whether to stroke cells.
            extruded: Whether to render as 3D.
            wireframe: Whether to render wireframe.
            elevation_scale: Elevation multiplier.
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity.
            **kwargs: Additional GeohashLayer props.
        """
        layer_id = name or self._next_id("geohash")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addGeohashLayer",
            id=layer_id,
            data=processed_data,
            getGeohash=get_geohash,
            getFillColor=get_fill_color or [51, 136, 255, 128],
            getLineColor=get_line_color or [0, 0, 0, 255],
            getLineWidth=get_line_width,
            getElevation=get_elevation,
            filled=filled,
            stroked=stroked,
            extruded=extruded,
            wireframe=wireframe,
            elevationScale=elevation_scale,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "GeohashLayer", "id": layer_id},
        }

    def add_wms_layer(
        self,
        data: str,
        name: str | None = None,
        service_type: str = "wms",
        layers: list[str] | None = None,
        srs: str | None = None,
        pickable: bool = False,
        visible: bool = True,
        opacity: float = 1.0,
        **kwargs,
    ) -> None:
        """Add a WMS layer for OGC Web Map Service visualization.

        Args:
            data: WMS base URL.
            name: Layer ID.
            service_type: Service type (``'wms'`` or ``'template'``).
            layers: WMS layer names to request.
            srs: Spatial reference system (e.g., ``'EPSG:4326'``).
            pickable: Whether layer responds to hover/click.
            visible: Whether layer is visible.
            opacity: Layer opacity (0-1).
            **kwargs: Additional WMSLayer props.
        """
        layer_id = name or self._next_id("wms")

        self.call_js_method(
            "addWMSLayer",
            id=layer_id,
            data=data,
            serviceType=service_type,
            layers=layers,
            srs=srs,
            pickable=pickable,
            visible=visible,
            opacity=opacity,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "WMSLayer", "id": layer_id},
        }

    def add_simple_mesh_layer(
        self,
        data: Any,
        mesh: str,
        name: str | None = None,
        texture: str | None = None,
        get_position: str | Callable = "coordinates",
        get_color: list[int] | str | Callable | None = None,
        get_orientation: str | Callable | None = None,
        get_scale: str | Callable | None = None,
        get_translation: str | Callable | None = None,
        size_scale: float = 1,
        wireframe: bool = False,
        pickable: bool = True,
        opacity: float = 1.0,
        **kwargs,
    ) -> None:
        """Add a simple mesh layer for 3D mesh visualization.

        Args:
            data: Array of data objects with position coordinates.
            mesh: URL to OBJ/glTF mesh file.
            name: Layer ID.
            texture: URL to texture image.
            get_position: Accessor for mesh position ``[lng, lat, z]``.
            get_color: Accessor for mesh color ``[r, g, b, a]``.
            get_orientation: Accessor for mesh orientation ``[pitch, yaw, roll]``.
            get_scale: Accessor for mesh scale ``[x, y, z]``.
            get_translation: Accessor for mesh translation ``[x, y, z]``.
            size_scale: Global size multiplier.
            wireframe: Whether to render as wireframe.
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity (0-1).
            **kwargs: Additional SimpleMeshLayer props.
        """
        layer_id = name or self._next_id("simplemesh")
        processed_data = self._process_deck_data(data)

        layer_kwargs: dict[str, Any] = {
            "id": layer_id,
            "data": processed_data,
            "mesh": mesh,
            "getPosition": get_position,
            "getColor": get_color or [255, 255, 255, 255],
            "sizeScale": size_scale,
            "wireframe": wireframe,
            "pickable": pickable,
            "opacity": opacity,
        }

        if texture:
            layer_kwargs["texture"] = texture
        if get_orientation:
            layer_kwargs["getOrientation"] = get_orientation
        if get_scale:
            layer_kwargs["getScale"] = get_scale
        if get_translation:
            layer_kwargs["getTranslation"] = get_translation

        layer_kwargs.update(kwargs)
        self.call_js_method("addSimpleMeshLayer", **layer_kwargs)

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "SimpleMeshLayer", "id": layer_id},
        }

    def add_scenegraph_layer(
        self,
        data: Any,
        scenegraph: str,
        name: str | None = None,
        get_position: str | Callable = "coordinates",
        get_color: list[int] | str | Callable | None = None,
        get_orientation: str | Callable | None = None,
        get_scale: str | Callable | None = None,
        get_translation: str | Callable | None = None,
        size_scale: float = 1,
        size_min_pixels: float = 0,
        size_max_pixels: float = 10000,
        pickable: bool = True,
        opacity: float = 1.0,
        **kwargs,
    ) -> None:
        """Add a scenegraph layer for glTF model visualization.

        Args:
            data: Array of data objects with position coordinates.
            scenegraph: URL to glTF/GLB model file.
            name: Layer ID.
            get_position: Accessor for model position ``[lng, lat, z]``.
            get_color: Accessor for model tint color ``[r, g, b, a]``.
            get_orientation: Accessor for model orientation ``[pitch, yaw, roll]``.
            get_scale: Accessor for model scale ``[x, y, z]``.
            get_translation: Accessor for model translation ``[x, y, z]``.
            size_scale: Global size multiplier.
            size_min_pixels: Minimum model size in pixels.
            size_max_pixels: Maximum model size in pixels.
            pickable: Whether layer responds to hover/click.
            opacity: Layer opacity (0-1).
            **kwargs: Additional ScenegraphLayer props.
        """
        layer_id = name or self._next_id("scenegraph")
        processed_data = self._process_deck_data(data)

        layer_kwargs: dict[str, Any] = {
            "id": layer_id,
            "data": processed_data,
            "scenegraph": scenegraph,
            "getPosition": get_position,
            "getColor": get_color or [255, 255, 255, 255],
            "sizeScale": size_scale,
            "sizeMinPixels": size_min_pixels,
            "sizeMaxPixels": size_max_pixels,
            "pickable": pickable,
            "opacity": opacity,
        }

        if get_orientation:
            layer_kwargs["getOrientation"] = get_orientation
        if get_scale:
            layer_kwargs["getScale"] = get_scale
        if get_translation:
            layer_kwargs["getTranslation"] = get_translation

        layer_kwargs.update(kwargs)
        self.call_js_method("addScenegraphLayer", **layer_kwargs)

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": "ScenegraphLayer", "id": layer_id},
        }

    # -------------------------------------------------------------------------
    # Layer Management
    # -------------------------------------------------------------------------

    def remove_deck_layer(self, layer_id: str) -> None:
        """Remove a deck.gl layer.

        Args:
            layer_id: Layer identifier to remove.
        """
        from .vector_tiles import unregister_local_vector_layer

        layer_meta = self._layers.get(layer_id)
        server_key = (
            str(layer_meta["server_key"])
            if isinstance(layer_meta, dict) and layer_meta.get("server_key")
            else layer_id
        )
        unregister_local_vector_layer(server_key)
        if server_key != layer_id:
            unregister_local_vector_layer(layer_id)
        if layer_id in self._deck_layers:
            layers = dict(self._deck_layers)
            del layers[layer_id]
            self._deck_layers = layers
        if layer_id in self._layers:
            layers = dict(self._layers)
            del layers[layer_id]
            self._layers = layers
        self.call_js_method("removeDeckLayer", layer_id)

    def remove_layer(self, layer_id: str) -> None:
        """Remove a data layer or basemap by ID."""
        self.remove_deck_layer(layer_id)

    def update_deck_layer(self, layer_id: str, **kwargs) -> None:
        """Update properties on an existing deck.gl layer.

        Args:
            layer_id: Layer identifier to update.
            **kwargs: Updated layer properties (camelCase deck.gl prop names).
        """
        self.call_js_method("updateDeckLayer", id=layer_id, **kwargs)

    def set_deck_layer_visibility(self, layer_id: str, visible: bool) -> None:
        """Set deck.gl layer visibility.

        Args:
            layer_id: Layer identifier.
            visible: Whether layer should be visible.
        """
        self.call_js_method("setDeckLayerVisibility", layer_id, visible)

    def set_visibility(self, layer_id: str, visible: bool) -> None:
        """Alias for :meth:`set_deck_layer_visibility`."""
        self.set_deck_layer_visibility(layer_id, visible)

    def set_deck_layer_opacity(self, layer_id: str, opacity: float) -> None:
        """Set deck.gl layer opacity.

        Args:
            layer_id: Layer identifier.
            opacity: Opacity value between 0 and 1.
        """
        self.call_js_method("setDeckLayerOpacity", layer_id, opacity)

    def set_opacity(self, layer_id: str, opacity: float) -> None:
        """Alias for :meth:`set_deck_layer_opacity`."""
        self.set_deck_layer_opacity(layer_id, opacity)

    def clear_layers(self) -> None:
        """Remove all deck.gl data layers (keeping basemaps)."""
        from .vector_tiles import unregister_local_vector_layer

        keys_to_unregister: set[str] = set()
        for lid in set(self._deck_layers) | {
            k for k, v in self._layers.items() if v.get("type") != "basemap"
        }:
            meta = self._layers.get(lid)
            if isinstance(meta, dict) and meta.get("server_key"):
                keys_to_unregister.add(str(meta["server_key"]))
            keys_to_unregister.add(lid)
        for key in keys_to_unregister:
            unregister_local_vector_layer(key)
        self._deck_layers = {}
        self._layers = {
            k: v for k, v in self._layers.items() if v.get("type") == "basemap"
        }
        self.call_js_method("clearLayers")

    # -------------------------------------------------------------------------
    # Markers
    # -------------------------------------------------------------------------

    def add_marker(
        self,
        lng: float,
        lat: float,
        popup: str | None = None,
        tooltip: str | None = None,
        color: str | list[int] = "#3388ff",
        radius: float = 8,
        name: str | None = None,
    ) -> str:
        """Add an interactive marker rendered in DeckGL.

        Args:
            lng: Longitude.
            lat: Latitude.
            popup: Optional text shown in a popup on click.
            tooltip: Optional hover tooltip text.
            color: Marker fill color as hex string or ``[r, g, b, a]``.
            radius: Marker radius in pixels.
            name: Optional marker ID.

        Returns:
            The marker ID.
        """
        marker_id = name or self._next_id("marker")
        self.call_js_method(
            "addMarker",
            lng,
            lat,
            id=marker_id,
            popup=popup,
            tooltip=tooltip,
            color=color,
            radius=radius,
        )
        return marker_id

    def remove_marker(self, marker_id: str) -> None:
        """Remove a marker by ID."""
        self.call_js_method("removeMarker", marker_id)

    def clear_markers(self) -> None:
        """Remove all markers."""
        self.call_js_method("clearMarkers")

    # -------------------------------------------------------------------------
    # Camera, Views, Lighting & Tooltip
    # -------------------------------------------------------------------------

    def set_pitch(self, pitch: float) -> None:
        """Set the map pitch angle in degrees."""
        self.pitch = float(pitch)
        self.call_js_method("setPitch", float(pitch))

    def set_bearing(self, bearing: float) -> None:
        """Set the map bearing (rotation) in degrees."""
        self.bearing = float(bearing)
        self.call_js_method("setBearing", float(bearing))

    def set_view_state(
        self,
        longitude: float | None = None,
        latitude: float | None = None,
        zoom: float | None = None,
        pitch: float | None = None,
        bearing: float | None = None,
        transition_duration: int = 0,
        **kwargs,
    ) -> None:
        """Set DeckGL view state properties directly.

        Args:
            longitude: Target longitude.
            latitude: Target latitude.
            zoom: Target zoom level.
            pitch: Target pitch in degrees.
            bearing: Target bearing in degrees.
            transition_duration: Optional animation duration in milliseconds.
            **kwargs: Additional viewState fields (e.g. ``target`` for OrbitView).
        """
        payload: dict[str, Any] = dict(kwargs)
        if longitude is not None:
            payload["longitude"] = float(longitude)
        if latitude is not None:
            payload["latitude"] = float(latitude)
        if zoom is not None:
            payload["zoom"] = float(zoom)
        if pitch is not None:
            payload["pitch"] = float(pitch)
        if bearing is not None:
            payload["bearing"] = float(bearing)
        if transition_duration > 0:
            payload["transitionDuration"] = transition_duration
        self.call_js_method("setViewState", **payload)

    def fly_to(
        self,
        lng: float,
        lat: float,
        zoom: float | None = None,
        duration: int = 2000,
        *,
        pitch: float | None = None,
        bearing: float | None = None,
    ) -> None:
        """Smoothly fly to a location using DeckGL FlyToInterpolator.

        Args:
            lng: Target longitude.
            lat: Target latitude.
            zoom: Optional zoom level.
            duration: Animation duration in milliseconds.
            pitch: Optional pitch angle in degrees (keyword-only).
            bearing: Optional bearing in degrees (keyword-only).
        """
        kwargs: dict[str, Any] = {"duration": duration}
        if zoom is not None:
            kwargs["zoom"] = zoom
        if pitch is not None:
            kwargs["pitch"] = pitch
        if bearing is not None:
            kwargs["bearing"] = bearing
        self.call_js_method("flyTo", lng, lat, **kwargs)

    def ease_to(
        self,
        center: tuple[float, float] | None = None,
        zoom: float | None = None,
        pitch: float | None = None,
        bearing: float | None = None,
        duration: int = 1000,
    ) -> None:
        """Smoothly interpolate view state using DeckGL LinearInterpolator."""
        kwargs: dict[str, Any] = {"duration": duration}
        if center is not None:
            kwargs["center"] = list(center)
        if zoom is not None:
            kwargs["zoom"] = zoom
        if pitch is not None:
            kwargs["pitch"] = pitch
        if bearing is not None:
            kwargs["bearing"] = bearing
        self.call_js_method("easeTo", **kwargs)

    def reset_view(self, duration: int = 600) -> None:
        """Reset camera to the initial view state."""
        self.call_js_method("resetView", duration=duration)

    def set_view(self, view_type: str = "map") -> None:
        """Switch the DeckGL view projection.

        Args:
            view_type: One of ``"map"``, ``"globe"``, ``"orbit"``,
                ``"orthographic"``, or ``"first-person"``.
        """
        self.view_type = view_type

    def set_lighting(
        self,
        ambient: dict[str, Any] | None = None,
        directional: list[dict[str, Any]] | None = None,
        enabled: bool = True,
    ) -> None:
        """Configure DeckGL LightingEffect for 3D layers.

        Args:
            ambient: Ambient light config ``{"color": [r,g,b], "intensity": float}``.
            directional: List of directional light configs
                ``[{"color": [r,g,b], "intensity": float, "direction": [x,y,z]}]``.
            enabled: Set ``False`` to disable lighting effects.
        """
        kwargs: dict[str, Any] = {"enabled": enabled}
        if ambient is not None:
            kwargs["ambient"] = ambient
        if directional is not None:
            kwargs["directional"] = directional
        self.call_js_method("setLighting", **kwargs)

    def set_background_color(self, color: str) -> None:
        """Set the canvas background color (CSS color string)."""
        self.background_color = color

    def set_tooltip(
        self,
        tooltip: bool | str | dict[str, Any] = True,
    ) -> None:
        """Configure hover tooltips for pickable DeckGL layers.

        Args:
            tooltip: ``True`` for automatic property table, ``False`` to
                disable, a ``"{field}"`` format string, or a dict with keys
                ``enabled``, ``html``, ``text``, ``fields``, ``style``.
        """
        self.hover_tooltip = tooltip

    # -------------------------------------------------------------------------
    # Controls & UI Overlays
    # -------------------------------------------------------------------------

    def add_control(
        self,
        control_type: str,
        position: str | None = None,
        **kwargs,
    ) -> None:
        """Add a UI control to the DeckGL map.

        Args:
            control_type: Control type (``"navigation"``, ``"fullscreen"``,
                ``"scale"``, ``"attribution"``, ``"layer-control"``).
            position: Corner placement (``"top-left"``, ``"top-right"``,
                ``"bottom-left"``, ``"bottom-right"``).
            **kwargs: Control-specific options.
        """
        self.call_js_method("addControl", control_type, position=position, **kwargs)
        self._controls = {
            **self._controls,
            control_type: {"type": control_type, "position": position, **kwargs},
        }

    def remove_control(self, control_id: str) -> None:
        """Remove a control by ID."""
        if control_id in self._controls:
            controls = dict(self._controls)
            del controls[control_id]
            self._controls = controls
        self.call_js_method("removeControl", control_id)

    def add_layer_control(
        self,
        layers: list[str] | None = None,
        position: str = "top-right",
        collapsed: bool = True,
    ) -> None:
        """Add an interactive collapsible layer control panel.

        Args:
            layers: Optional list of layer IDs to include. If None, shows all layers.
            position: Corner placement.
            collapsed: Whether the panel starts collapsed.
        """
        self.call_js_method(
            "addLayerControl",
            layers=layers,
            position=position,
            collapsed=collapsed,
        )
        self._controls = {
            **self._controls,
            "layer-control": {
                "type": "layer-control",
                "position": position,
                "collapsed": collapsed,
                "layers": layers,
            },
        }

    def remove_layer_control(self) -> None:
        """Remove the layer control panel."""
        self.remove_control("layer-control")

    def add_legend(
        self,
        title: str = "",
        labels: list[str] | None = None,
        colors: list[str] | None = None,
        legend_dict: dict[str, str] | None = None,
        position: str = "bottom-right",
        legend_id: str | None = None,
    ) -> str:
        """Add a categorical legend overlay.

        Args:
            title: Legend title.
            labels: List of category labels.
            colors: List of CSS color strings matching ``labels``.
            legend_dict: Optional ``{label: color}`` mapping.
            position: Corner placement.
            legend_id: Optional control ID.

        Returns:
            The legend control ID.
        """
        cid = legend_id or self._next_id("legend")
        items: list[dict[str, str]] = []
        if legend_dict:
            items = [{"label": str(k), "color": str(v)} for k, v in legend_dict.items()]
        elif labels and colors:
            items = [
                {"label": str(lbl), "color": str(col)}
                for lbl, col in zip(labels, colors)
            ]

        self.call_js_method(
            "addLegend",
            id=cid,
            title=title,
            items=items,
            position=position,
        )
        self._controls = {
            **self._controls,
            cid: {
                "type": "legend",
                "title": title,
                "items": items,
                "position": position,
            },
        }
        return cid

    def remove_legend(self, legend_id: str) -> None:
        """Remove a legend overlay by ID."""
        self.remove_control(legend_id)

    def add_colorbar(
        self,
        colors: list[str] | None = None,
        colormap: str = "viridis",
        vmin: float = 0.0,
        vmax: float = 1.0,
        label: str = "",
        position: str = "bottom-right",
        colorbar_id: str | None = None,
    ) -> str:
        """Add a continuous gradient colorbar overlay.

        Args:
            colors: Explicit list of CSS color stops. If None, derived from
                ``colormap``.
            colormap: Colormap name used when ``colors`` is None.
            vmin: Minimum value label.
            vmax: Maximum value label.
            label: Colorbar title/label.
            position: Corner placement.
            colorbar_id: Optional control ID.

        Returns:
            The colorbar control ID.
        """
        cid = colorbar_id or self._next_id("colorbar")
        resolved_colors = colors or get_choropleth_colors(colormap, 7)

        self.call_js_method(
            "addColorbar",
            id=cid,
            colors=resolved_colors,
            vmin=vmin,
            vmax=vmax,
            label=label,
            position=position,
        )
        self._controls = {
            **self._controls,
            cid: {
                "type": "colorbar",
                "colors": resolved_colors,
                "vmin": vmin,
                "vmax": vmax,
                "label": label,
                "position": position,
            },
        }
        return cid

    def remove_colorbar(self, colorbar_id: str) -> None:
        """Remove a colorbar overlay by ID."""
        self.remove_control(colorbar_id)

    # -------------------------------------------------------------------------
    # Data Processing Helpers
    # -------------------------------------------------------------------------

    def _process_deck_data(self, data: Any) -> Any:
        """Process data for deck.gl layers.

        Handles GeoDataFrame (reprojected to EPSG:4326), ``__geo_interface__``,
        local JSON/GeoJSON file paths, URLs, dicts, and lists.

        Args:
            data: Input data in various formats.

        Returns:
            Processed data suitable for deck.gl.
        """
        if hasattr(data, "to_crs") and hasattr(data, "to_json"):
            return gdf_to_geojson(data)
        if hasattr(data, "__geo_interface__"):
            return data.__geo_interface__

        if isinstance(data, (str, Path)):
            path = Path(data)
            try:
                path_exists = path.exists()
            except OSError:
                path_exists = False
            if path_exists and path.suffix.lower() in [".geojson", ".json"]:
                with open(path, encoding="utf-8") as f:
                    return json.load(f)
            return str(data)

        if isinstance(data, (dict, list)):
            return data

        return data

    # -------------------------------------------------------------------------
    # HTML Export
    # -------------------------------------------------------------------------

    def _generate_html_template(self) -> str:
        """Generate standalone HTML for the DeckGL map using the built bundle."""
        state = {
            "center": self.center,
            "zoom": self.zoom,
            "bearing": self.bearing,
            "pitch": self.pitch,
            "min_zoom": self.min_zoom,
            "max_zoom": self.max_zoom,
            "min_pitch": self.min_pitch,
            "max_pitch": self.max_pitch,
            "initial_view_state": self.initial_view_state,
            "view_type": self.view_type,
            "background_color": self.background_color,
            "hover_tooltip": self.hover_tooltip,
            "width": self.width,
            "height": self.height,
            "layers": _redact_sensitive_mapping(dict(self._layers)),
            "controls": _redact_sensitive_mapping(
                _redact_controls_for_export(self._controls)
            ),
            "deckLayers": _redact_sensitive_mapping(dict(self._deck_layers)),
            "js_calls": _redact_calls(
                _redact_calls_for_export(self._get_export_js_calls())
            ),
        }
        return self._generate_bundle_html(state)
