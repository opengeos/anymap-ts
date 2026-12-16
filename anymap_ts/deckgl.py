"""Standalone DeckGL map widget implementation powered directly by deck.gl."""

from __future__ import annotations

import json
import re
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import traitlets

from .base import MapWidget, _redact_calls, _redact_sensitive_mapping
from .basemaps import get_basemap_max_zoom, get_basemap_url
from .handles import LayerHandle
from .mixins import DataPipelineMixin, GLDeckOverlayMixin
from .namespaces import DeckGLControlsNamespace, DeckGLNamespace
from .ogc import OGCMixin
from .options import RasterRenderOptions, resolve_alias
from .styling import normalize_colormap_colors
from .typing import ColormapName, ControlPosition
from .utils import gdf_to_geojson, get_choropleth_colors, to_geojson

# Path to bundled static assets
STATIC_DIR = Path(__file__).parent / "static"

_HEX_COLOR_RE = re.compile(r"^#?(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


def _hex_to_rgb(hex_color: str) -> list[int]:
    """Convert a ``#RGB``, ``#RRGGBB``, or ``#RRGGBBAA`` hex color to ``[r, g, b]``."""
    if not isinstance(hex_color, str):
        raise ValueError(
            f"Invalid hex color {hex_color!r}; expected a hex string like '#RGB' or '#RRGGBB'"
        )
    raw = hex_color.strip()
    if not _HEX_COLOR_RE.fullmatch(raw):
        raise ValueError(
            f"Invalid hex color {hex_color!r}; expected a hex string like '#RGB' or '#RRGGBB'"
        )
    s = raw.lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    return [int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)]


# Backward-compatible mapping from style aliases or Carto style URLs to XYZ basemaps
_STYLE_TO_BASEMAP: dict[str, str] = {
    "dark-matter": "CartoDB.DarkMatter",
    "dark_matter": "CartoDB.DarkMatter",
    "darkmatter": "CartoDB.DarkMatter",
    "dark-gray": "Esri.WorldDarkGrayBase",
    "dark_gray": "Esri.WorldDarkGrayBase",
    "positron": "CartoDB.Positron",
    "light-gray": "Esri.WorldGrayCanvas",
    "light_gray": "Esri.WorldGrayCanvas",
    "voyager": "CartoDB.Voyager",
    "osm": "OpenStreetMap",
    "openstreetmap": "OpenStreetMap",
    "satellite": "Esri.WorldImagery",
    "topo": "Esri.WorldTopoMap",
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


class DeckGLMap(DataPipelineMixin, GLDeckOverlayMixin, OGCMixin, MapWidget):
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

    _serialized_traits = (
        "view_type",
        "background_color",
        "hover_tooltip",
        "min_zoom",
        "max_zoom",
        "min_pitch",
        "max_pitch",
    )
    _from_dict_disable_default_controls = True
    _default_text_color: tuple[int, int, int, int] = (255, 255, 255, 255)

    @classmethod
    def _cdn_asset_paths(cls) -> tuple[str | None, str | None, str | None]:
        """Use the code-split DeckGL CDN entry with flat-bundle fallback."""
        js_name, css_name, _ = super()._cdn_asset_paths()
        if js_name != "deckgl.js":
            return (js_name, css_name, None)
        return ("cdn/deckgl.js", css_name, "deckgl.js")

    def _register_deck_layer(
        self, layer_id: str, layer_type: str, deck_type: str | None = None
    ) -> None:
        """Register a Deck.gl layer in ``_deck_layers``."""
        self._deck_layers = {
            **self._deck_layers,
            layer_id: {"type": deck_type or layer_type, "id": layer_id},
        }

    def _remove_layer_internal(self, layer_id: str, js_method: str) -> None:
        """Remove a Deck.gl layer from ``_deck_layers`` and ``_layers``."""
        self._clear_lazy_bounds(layer_id)
        if layer_id in self._deck_layers:
            layers = dict(self._deck_layers)
            del layers[layer_id]
            self._deck_layers = layers
        if layer_id in self._layers:
            layers = dict(self._layers)
            del layers[layer_id]
            self._layers = layers
        self.call_js_method(js_method, layer_id)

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
    # Bound Accessor Namespaces
    # -------------------------------------------------------------------------

    @property
    def deck(self) -> DeckGLNamespace:
        """Bound accessor for deck.gl layers (``m.deck.*``)."""
        ns = self.__dict__.get("_deck_ns")
        if ns is None:
            ns = DeckGLNamespace(self)
            self.__dict__["_deck_ns"] = ns
        return ns  # type: ignore[no-any-return]

    @property
    def controls(self) -> DeckGLControlsNamespace:
        """Bound accessor for controls, legends, and colorbars (``m.controls.*``)."""
        ns = self.__dict__.get("_controls_ns")
        if ns is None:
            ns = DeckGLControlsNamespace(self)
            self.__dict__["_controls_ns"] = ns
        return ns  # type: ignore[no-any-return]

    def _update_deck_layer_meta(self, layer_id: str, **updates: Any) -> None:
        """Sync updated fields into ``self._deck_layers`` and ``self._layers`` if changed."""
        lid = str(layer_id)
        existing = self._deck_layers.get(lid)
        if isinstance(existing, dict) and not all(
            k in existing and existing[k] == v for k, v in updates.items()
        ):
            self._deck_layers = {**self._deck_layers, lid: {**existing, **updates}}
        self._update_layer_meta(lid, **updates)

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
    ) -> LayerHandle:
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
        self._validate_opacity(opacity)
        try:
            url, default_attribution = get_basemap_url(basemap)
            native_max_zoom = get_basemap_max_zoom(basemap)
        except (ValueError, KeyError, AttributeError) as exc:
            if "{z}" not in basemap and "://" not in basemap:
                raise ValueError(f"Unknown basemap {basemap!r}") from exc
            url = basemap
            default_attribution = ""
            native_max_zoom = None

        if (
            native_max_zoom is not None
            and "maxZoom" not in kwargs
            and "max_zoom" not in kwargs
        ):
            kwargs["maxZoom"] = native_max_zoom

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
            layer_id: {
                "id": layer_id,
                "type": "basemap",
                "name": label,
                "url": url,
                "opacity": float(opacity),
                "visible": bool(kwargs.get("visible", True)),
            },
        }
        return self.layer(layer_id)

    def remove_basemap(self, name: str) -> None:
        """Remove a basemap layer by name or ID.

        Args:
            name: Basemap name or ``basemap-<name>`` layer ID.
        """
        nm = str(name)
        exact = self._layers.get(nm)
        prefixed_id = f"basemap-{nm}"
        prefixed = self._layers.get(prefixed_id)
        if isinstance(exact, dict) and exact.get("type") == "basemap":
            target_id: str | None = nm
        elif isinstance(prefixed, dict) and prefixed.get("type") == "basemap":
            target_id = prefixed_id
        else:
            target_id = None
        if target_id is not None:
            layers = dict(self._layers)
            del layers[target_id]
            self._layers = layers
        self.call_js_method("removeBasemap", nm)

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
        *,
        colormap: ColormapName | str | list[str] | None = None,
        **kwargs,
    ) -> LayerHandle:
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
        if colormap is not None and color_range is not None:
            raise ValueError("Provide either 'colormap' or 'color_range', not both")
        if colormap is not None:
            color_range = [
                _hex_to_rgb(c) for c in normalize_colormap_colors(colormap, n=6)
            ]
        layer_id = name or self._next_id("heatmap")
        return self.add_deck_heatmap_layer(
            data=data,
            name=layer_id,
            get_position=get_position,
            get_weight=get_weight,
            radius_pixels=radius_pixels,
            intensity=intensity,
            threshold=threshold,
            color_range=color_range,
            opacity=opacity,
            **kwargs,
        )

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
    ) -> LayerHandle:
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

        layer_meta: dict[str, Any] = {
            "type": "GeoJsonLayer",
            "id": layer_id,
            "opacity": float(opacity),
            "visible": bool(kwargs.get("visible", True)),
        }
        if isinstance(processed_data, dict):
            self._register_lazy_bounds(layer_id, processed_data)
        else:
            self._clear_lazy_bounds(layer_id)
        self._deck_layers = {
            **self._deck_layers,
            layer_id: layer_meta,
        }
        return self.layer(layer_id)

    def add_vector(
        self,
        data: Any,
        name: str | None = None,
        fit_bounds: bool = True,
        *,
        visible: bool = True,
        opacity: float | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add vector data (GeoJSON, GeoDataFrame, URL, or file path) as a GeoJsonLayer.

        Args:
            data: GeoJSON dict, GeoDataFrame, file path, or URL.
            name: Layer ID.
            fit_bounds: Whether to fit viewport to vector bounds.
            **kwargs: Additional props passed to :meth:`add_geojson_layer`.
        """
        from .explore import Encoding as ExploreEncoding
        from .explore import Layer as ExploreLayer

        call_kwargs = dict(kwargs)
        if isinstance(data, ExploreLayer):
            spec_layer = data
            data = spec_layer.data
            if name is None and spec_layer.name is not None:
                name = spec_layer.name
            enc = spec_layer.encoding
            if enc is not None:
                default_enc = ExploreEncoding()
                if opacity is None and enc.opacity != default_enc.opacity:
                    opacity = enc.opacity
                if enc.extruded and "extruded" not in call_kwargs:
                    call_kwargs["extruded"] = True
                if enc.elevation is not None and "get_elevation" not in call_kwargs:
                    call_kwargs["get_elevation"] = enc.elevation
                if enc.size is not None and "get_point_radius" not in call_kwargs:
                    call_kwargs["get_point_radius"] = enc.size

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

        if opacity is not None:
            self._validate_opacity(opacity)
            call_kwargs["opacity"] = opacity
        if not visible:
            call_kwargs["visible"] = False

        handle = self.add_geojson_layer(
            data=geojson,
            name=layer_id,
            fit_bounds=fit_bounds,
            **call_kwargs,
        )
        vec_meta: dict[str, Any] = {
            "id": layer_id,
            "type": "GeoJsonLayer",
            "visible": bool(visible),
        }
        if opacity is not None:
            vec_meta["opacity"] = float(opacity)
        deck_meta = self._deck_layers.get(layer_id)
        if isinstance(deck_meta, dict) and "bounds" in deck_meta:
            vec_meta["bounds"] = deck_meta["bounds"]
        self._layers = {
            **self._layers,
            layer_id: vec_meta,
        }
        return handle

    def add_geojson(
        self,
        data: Any,
        name: str | None = None,
        fit_bounds: bool = True,
        *,
        visible: bool = True,
        opacity: float | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Alias for :meth:`add_vector`."""
        return self.add_vector(
            data,
            name=name,
            fit_bounds=fit_bounds,
            visible=visible,
            opacity=opacity,
            **kwargs,
        )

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
    ) -> LayerHandle:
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
        return self.layer(layer_id)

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
    # DeckGL COG & STAC Layers
    # -------------------------------------------------------------------------

    def add_cog_layer(
        self,
        url: str,
        name: str | None = None,
        opacity: float | None = None,
        visible: bool | None = None,
        debug: bool | None = None,
        debug_opacity: float | None = None,
        max_error: float | None = None,
        fit_bounds: bool | None = None,
        before_id: str | None = None,
        *,
        options: RasterRenderOptions | None = None,
        **kwargs,
    ) -> LayerHandle:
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
        opts = options or RasterRenderOptions()
        eff_opacity = opts.opacity if opacity is None else opacity
        eff_visible = opts.visible if visible is None else visible
        eff_debug = opts.debug if debug is None else debug
        eff_debug_opacity = (
            opts.debug_opacity if debug_opacity is None else debug_opacity
        )
        eff_max_error = opts.max_error if max_error is None else max_error
        eff_fit_bounds = opts.fit_bounds if fit_bounds is None else fit_bounds
        eff_before_id = opts.before_id if before_id is None else before_id
        self._validate_opacity(eff_opacity)
        if eff_before_id is not None:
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
            opacity=eff_opacity,
            visible=eff_visible,
            debug=eff_debug,
            debugOpacity=eff_debug_opacity,
            maxError=eff_max_error,
            fitBounds=eff_fit_bounds,
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {
                "type": "COGLayer",
                "id": layer_id,
                "url": url,
                "opacity": float(eff_opacity),
                "visible": bool(eff_visible),
            },
        }
        return self.layer(layer_id)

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
        colormap: ColormapName | str | None = None,
        rescale: list[float] | None = None,
        opacity: float = 1.0,
        layer_id: str | None = None,
        titiler_endpoint: str = "https://titiler.xyz",
        attribution: str = "",
        fit_bounds: bool = True,
        *,
        name: str | None = None,
        **kwargs,
    ) -> LayerHandle:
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
        if name is not None and layer_id is not None and name != layer_id:
            raise ValueError("Provide either 'name' or 'layer_id', not both")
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
            f"{endpoint}/stac/tiles/WebMercatorQuad/{{z}}/{{x}}/{{y}}?{query_string}"
        )
        layer_name = name or layer_id or self._next_id("stac")

        handle = self.add_tile_layer(
            tile_url,
            name=layer_name,
            opacity=opacity,
            attribution=attribution,
            **kwargs,
        )

        if fit_bounds and item is not None:
            bbox = getattr(item, "bbox", None)
            if bbox and len(bbox) == 4:
                self._update_deck_layer_meta(layer_name, bounds=list(bbox))
                self.fit_bounds(list(bbox))
        return handle

    # -------------------------------------------------------------------------
    # Additional DeckGL Layer Types
    # -------------------------------------------------------------------------

    def add_tile_layer(
        self,
        data: str | list[str] | None = None,
        name: str | None = None,
        min_zoom: int = 0,
        max_zoom: int = 19,
        tile_size: int = 256,
        pickable: bool = False,
        visible: bool = True,
        opacity: float = 1.0,
        *,
        url: str | list[str] | None = None,
        **kwargs,
    ) -> LayerHandle:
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
            url: Canonical cross-backend alias for ``data``.
            **kwargs: Additional TileLayer props.
        """
        if data is not None and url is not None and data != url:
            raise ValueError(
                "Conflicting tile URL arguments: pass either 'data' or 'url'."
            )
        resolved_data = data if data is not None else url
        if resolved_data is None:
            raise ValueError("Either 'data' or 'url' must be provided")
        layer_id = name or self._next_id("tile")

        self.call_js_method(
            "addTileLayer",
            id=layer_id,
            data=resolved_data,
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
        return self.layer(layer_id)

    def add_mvt_layer(
        self,
        data: str | list[str] | None = None,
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
        *,
        url: str | list[str] | None = None,
        **kwargs,
    ) -> LayerHandle:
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
        if data is not None and url is not None and data != url:
            raise ValueError(
                "Conflicting MVT URL arguments: pass either 'data' or 'url'."
            )
        resolved_data = data if data is not None else url
        if resolved_data is None:
            raise ValueError("Either 'data' or 'url' must be provided")
        layer_id = name or self._next_id("mvt")

        self.call_js_method(
            "addMVTLayer",
            id=layer_id,
            data=resolved_data,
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
            layer_id: {
                "type": "MVTLayer",
                "id": layer_id,
                "opacity": float(opacity),
                "visible": bool(visible),
            },
        }
        return self.layer(layer_id)

    def add_tile3d_layer(
        self,
        data: str | None = None,
        name: str | None = None,
        point_size: float = 1,
        pickable: bool = True,
        visible: bool = True,
        opacity: float = 1.0,
        load_options: dict | None = None,
        *,
        url: str | None = None,
        **kwargs,
    ) -> LayerHandle:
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
        if data is not None and url is not None and data != url:
            raise ValueError(
                "Conflicting 3D Tiles URL arguments: pass either 'data' or 'url'."
            )
        resolved_data = data if data is not None else url
        if resolved_data is None:
            raise ValueError("Either 'data' or 'url' must be provided")
        layer_id = name or self._next_id("tile3d")

        self.call_js_method(
            "addTile3DLayer",
            id=layer_id,
            data=resolved_data,
            pointSize=point_size,
            pickable=pickable,
            visible=visible,
            opacity=opacity,
            loadOptions=load_options or {},
            **kwargs,
        )

        self._deck_layers = {
            **self._deck_layers,
            layer_id: {
                "type": "Tile3DLayer",
                "id": layer_id,
                "opacity": float(opacity),
                "visible": bool(visible),
            },
        }
        return self.layer(layer_id)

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
    ) -> LayerHandle:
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

        meta: dict[str, Any] = {
            "type": "TerrainLayer",
            "id": layer_id,
            "opacity": float(opacity),
            "visible": bool(visible),
        }
        if bounds is not None:
            meta["bounds"] = list(bounds)
        self._deck_layers = {
            **self._deck_layers,
            layer_id: meta,
        }
        return self.layer(layer_id)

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
    ) -> LayerHandle:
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
            layer_id: {
                "type": "GreatCircleLayer",
                "id": layer_id,
                "opacity": float(opacity),
                "visible": bool(kwargs.get("visible", True)),
            },
        }
        return self.layer(layer_id)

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
    ) -> LayerHandle:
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
            layer_id: {
                "type": "H3HexagonLayer",
                "id": layer_id,
                "opacity": float(opacity),
                "visible": bool(kwargs.get("visible", True)),
            },
        }
        return self.layer(layer_id)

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
    ) -> LayerHandle:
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
            layer_id: {
                "type": "H3ClusterLayer",
                "id": layer_id,
                "opacity": float(opacity),
                "visible": bool(kwargs.get("visible", True)),
            },
        }
        return self.layer(layer_id)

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
    ) -> LayerHandle:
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
            layer_id: {
                "type": "S2Layer",
                "id": layer_id,
                "opacity": float(opacity),
                "visible": bool(kwargs.get("visible", True)),
            },
        }
        return self.layer(layer_id)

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
    ) -> LayerHandle:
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
            layer_id: {
                "type": "QuadkeyLayer",
                "id": layer_id,
                "opacity": float(opacity),
                "visible": bool(kwargs.get("visible", True)),
            },
        }
        return self.layer(layer_id)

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
    ) -> LayerHandle:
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
            layer_id: {
                "type": "GeohashLayer",
                "id": layer_id,
                "opacity": float(opacity),
                "visible": bool(kwargs.get("visible", True)),
            },
        }
        return self.layer(layer_id)

    def add_wms_layer(
        self,
        data: str | None = None,
        name: str | None = None,
        service_type: str = "wms",
        layers: list[str] | None = None,
        srs: str | None = None,
        pickable: bool = False,
        visible: bool = True,
        opacity: float = 1.0,
        *,
        url: str | None = None,
        **kwargs,
    ) -> LayerHandle:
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
        if data is not None and url is not None and data != url:
            raise ValueError(
                "Conflicting WMS URL arguments: pass either 'data' or 'url'."
            )
        resolved_data = data if data is not None else url
        if resolved_data is None:
            raise ValueError("Either 'data' or 'url' must be provided")
        layer_id = name or self._next_id("wms")

        self.call_js_method(
            "addWMSLayer",
            id=layer_id,
            data=resolved_data,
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
            layer_id: {
                "type": "WMSLayer",
                "id": layer_id,
                "opacity": float(opacity),
                "visible": bool(visible),
            },
        }
        return self.layer(layer_id)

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
    ) -> LayerHandle:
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
            layer_id: {
                "type": "SimpleMeshLayer",
                "id": layer_id,
                "opacity": float(opacity),
                "visible": bool(kwargs.get("visible", True)),
            },
        }
        return self.layer(layer_id)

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
    ) -> LayerHandle:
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
            layer_id: {
                "type": "ScenegraphLayer",
                "id": layer_id,
                "opacity": float(opacity),
                "visible": bool(kwargs.get("visible", True)),
            },
        }
        return self.layer(layer_id)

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
        """Remove a data layer, basemap, or marker by ID."""
        lid = str(layer_id)
        meta = self._layers.get(lid)
        layer_type = meta.get("type") if isinstance(meta, dict) else None
        if layer_type == "basemap":
            self.remove_basemap(lid)
            return
        if layer_type == "marker":
            self.remove_marker(lid)
            return
        self.remove_deck_layer(lid)

    def remove_arc_layer(self, layer_id: str) -> None:
        """Remove an arc layer by ID."""
        self.remove_deck_layer(str(layer_id))

    def remove_point_cloud_layer(self, layer_id: str) -> None:
        """Remove a point cloud layer by ID."""
        self.remove_deck_layer(str(layer_id))

    def update_deck_layer(self, layer_id: str, **kwargs) -> None:
        """Update properties on an existing deck.gl layer.

        Args:
            layer_id: Layer identifier to update.
            **kwargs: Updated layer properties (camelCase deck.gl prop names).
        """
        lid = str(layer_id)
        if lid in self._deck_layers:
            meta_updates: dict[str, Any] = {}
            if "visible" in kwargs:
                meta_updates["visible"] = bool(kwargs["visible"])
            if "opacity" in kwargs:
                meta_updates["opacity"] = float(kwargs["opacity"])
            if "data" in kwargs:
                updated_data = kwargs["data"]
                if isinstance(updated_data, dict):
                    self._register_lazy_bounds(lid, updated_data)
                else:
                    self._clear_lazy_bounds(lid)
                existing = self._deck_layers.get(lid)
                if isinstance(existing, dict) and "bounds" in existing:
                    cleaned = {k: v for k, v in existing.items() if k != "bounds"}
                    self._deck_layers = {**self._deck_layers, lid: cleaned}
                existing_layer = self._layers.get(lid)
                if isinstance(existing_layer, dict) and "bounds" in existing_layer:
                    cleaned_layer = {
                        k: v for k, v in existing_layer.items() if k != "bounds"
                    }
                    self._layers = {**self._layers, lid: cleaned_layer}
            if meta_updates:
                self._update_deck_layer_meta(lid, **meta_updates)
        self.call_js_method("updateDeckLayer", id=lid, **kwargs)

    def set_deck_layer_visibility(self, layer_id: str, visible: bool) -> None:
        """Set deck.gl layer visibility.

        Args:
            layer_id: Layer identifier.
            visible: Whether layer should be visible.
        """
        lid = str(layer_id)
        self._update_deck_layer_meta(lid, visible=bool(visible))
        self.call_js_method("setDeckLayerVisibility", lid, visible)

    def set_visibility(self, layer_id: str, visible: bool) -> None:
        """Alias for :meth:`set_deck_layer_visibility`."""
        self.set_deck_layer_visibility(layer_id, visible)

    def set_deck_layer_opacity(self, layer_id: str, opacity: float) -> None:
        """Set deck.gl layer opacity.

        Args:
            layer_id: Layer identifier.
            opacity: Opacity value between 0 and 1.
        """
        lid = str(layer_id)
        clamped = self._clamp_opacity(opacity)
        self._update_deck_layer_meta(lid, opacity=clamped)
        self.call_js_method("setDeckLayerOpacity", lid, clamped)

    def set_opacity(self, layer_id: str, opacity: float) -> None:
        """Alias for :meth:`set_deck_layer_opacity`."""
        self.set_deck_layer_opacity(layer_id, opacity)

    def clear_layers(self) -> None:
        """Remove all deck.gl data layers (keeping basemaps and markers)."""
        from .vector_tiles import unregister_local_vector_layer

        keys_to_unregister: set[str] = set()
        for lid in set(self._deck_layers) | {
            k
            for k, v in self._layers.items()
            if v.get("type") not in ("basemap", "marker")
        }:
            meta = self._layers.get(lid)
            if isinstance(meta, dict) and meta.get("server_key"):
                keys_to_unregister.add(str(meta["server_key"]))
            keys_to_unregister.add(lid)
        for key in keys_to_unregister:
            unregister_local_vector_layer(key)
        self._deck_layers = {}
        self._layers = {
            k: v
            for k, v in self._layers.items()
            if v.get("type") in ("basemap", "marker")
        }
        self._prune_lazy_bounds()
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
        *,
        marker_id: str | None = None,
    ) -> LayerHandle:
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
        if name is not None and marker_id is not None and name != marker_id:
            raise ValueError("Provide either 'name' or 'marker_id', not both")
        resolved_id = name or marker_id or self._next_id("marker")
        self.call_js_method(
            "addMarker",
            lng,
            lat,
            id=resolved_id,
            popup=popup,
            tooltip=tooltip,
            color=color,
            radius=radius,
        )
        self._layers = {
            **self._layers,
            resolved_id: {
                "id": resolved_id,
                "type": "marker",
                "lngLat": [float(lng), float(lat)],
            },
        }
        return self.layer(resolved_id)

    def remove_marker(self, marker_id: str) -> None:
        """Remove a marker by ID."""
        mid = str(marker_id)
        if mid in self._layers:
            layers = dict(self._layers)
            del layers[mid]
            self._layers = layers
        self.call_js_method("removeMarker", mid)

    def clear_markers(self) -> None:
        """Remove all markers."""
        if any(
            isinstance(v, dict) and v.get("type") == "marker"
            for v in self._layers.values()
        ):
            self._layers = {
                k: v
                for k, v in self._layers.items()
                if not (isinstance(v, dict) and v.get("type") == "marker")
            }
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
        position: ControlPosition | None = None,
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
        position: ControlPosition = "top-right",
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
        position: ControlPosition = "bottom-right",
        legend_id: str | None = None,
        *,
        name: str | None = None,
        items: list[dict[str, str]] | None = None,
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
        if name is not None and legend_id is not None and name != legend_id:
            raise ValueError("Provide either 'name' or 'legend_id', not both")
        cid = name or legend_id or self._next_id("legend")
        resolved_items: list[dict[str, str]] = []
        if items is not None:
            resolved_items = list(items)
        elif legend_dict:
            resolved_items = [
                {"label": str(k), "color": str(v)} for k, v in legend_dict.items()
            ]
        elif labels and colors:
            resolved_items = [
                {"label": str(lbl), "color": str(col)}
                for lbl, col in zip(labels, colors)
            ]

        self.call_js_method(
            "addLegend",
            id=cid,
            title=title,
            items=resolved_items,
            position=position,
        )
        self._controls = {
            **self._controls,
            cid: {
                "type": "legend",
                "title": title,
                "items": resolved_items,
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
        colormap: ColormapName | str | None = None,
        vmin: float = 0.0,
        vmax: float = 1.0,
        label: str = "",
        position: ControlPosition = "bottom-right",
        colorbar_id: str | None = None,
        *,
        name: str | None = None,
        cmap: ColormapName | str | None = None,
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
        cid = resolve_alias(name, colorbar_id, "name", "colorbar_id") or self._next_id(
            "colorbar"
        )
        effective_cmap = (
            resolve_alias(colormap, cmap, "colormap", "cmap", default="viridis")
            or "viridis"
        )
        resolved_colors = colors or get_choropleth_colors(effective_cmap, 7)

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
