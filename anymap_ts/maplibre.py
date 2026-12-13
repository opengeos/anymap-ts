"""MapLibre GL JS map widget implementation."""

from __future__ import annotations

import json
import os
import warnings
from datetime import datetime, timezone
from importlib import import_module
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import traitlets

from .adapters import is_xarray_dataarray
from .base import (
    MapWidget,
    _normalize_bounds,
    _redact_calls,
    _redact_sensitive_mapping,
    _redact_url_secrets,
)
from .basemaps import get_basemap_url, get_maplibre_style
from .handles import GeoPhotoControlHandle, LayerHandle, VideoLayerHandle
from .mixins import (
    AnimationMixin,
    DataPipelineMixin,
    GLControlsMixin,
    GLDeckOverlayMixin,
    GLLayersMixin,
    LidarMixin,
)
from .namespaces import (
    AnimationNamespace,
    ControlsNamespace,
    DeckNamespace,
    DrawNamespace,
    LidarNamespace,
)
from .ogc import OGCMixin
from .options import ControlGridOptions, RasterRenderOptions
from .styling import (
    normalize_colormap_colors,
    normalize_colormap_stops,
    resolve_vector_style,
)
from .typing import (
    ClassificationMethod,
    ColormapName,
    ControlPosition,
    LayerType,
    ProjectionType,
)
from .utils import (
    fetch_geojson,
    get_bounds,
    get_default_paint,
    infer_layer_type,
    to_geojson,
)


def _resolve_id_alias(
    name: str | None,
    alias: str | None,
    alias_label: str = "layer_id",
) -> str | None:
    """Resolve canonical ``name`` and legacy alias (e.g. ``layer_id``)."""
    if name is not None and alias is not None and name != alias:
        raise ValueError(f"Provide either 'name' or '{alias_label}', not both")
    return name or alias


# Path to bundled static assets
STATIC_DIR = Path(__file__).parent / "static"


def _get_ee_initialized_state() -> Any:
    """Return the Earth Engine Python API state if it is initialized."""
    try:
        ee = import_module("ee")
    except Exception:
        return None

    data = getattr(ee, "data", None)
    is_initialized = getattr(data, "is_initialized", None)
    if callable(is_initialized):
        try:
            if not is_initialized():
                return None
        except Exception:
            return None

    get_state = getattr(data, "_get_state", None)
    if not callable(get_state):
        return None
    try:
        return get_state()
    except Exception:
        return None


def _get_ee_token_expires_in(credentials: Any) -> int | None:
    """Return seconds until a Google auth credential expires, if known."""
    expiry = getattr(credentials, "expiry", None)
    if expiry is None:
        return None
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    seconds = int((expiry - datetime.now(timezone.utc)).total_seconds())
    return max(seconds, 1)


def _redact_geoagent_config(config: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of a GeoAgent control config without credentials.

    Provider API keys and Earth Engine access tokens are passed to the live
    widget so the control can call the providers, but they must not be written
    into a standalone HTML file that may be shared or published. Users of an
    exported page can still enter their own keys in the control.

    Args:
        config: The ``addGeoAgentControl`` keyword arguments.

    Returns:
        A shallow copy without ``apiKeys`` and without
        ``earthEngine.accessToken``.
    """
    redacted = {k: v for k, v in config.items() if k != "apiKeys"}
    earth_engine = redacted.get("earthEngine")
    if isinstance(earth_engine, dict):
        redacted["earthEngine"] = {
            k: v
            for k, v in earth_engine.items()
            if k not in ("accessToken", "tokenType", "tokenExpiresIn")
        }
    return redacted


def _redact_geoagent_secrets_in_calls(
    calls: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Strip GeoAgent credentials from queued JS calls for HTML export.

    Args:
        calls: The widget's ``_js_calls`` list.

    Returns:
        A list in which every ``addGeoAgentControl`` call has its credentials
        removed. Other calls are returned unchanged.
    """
    result = []
    for call in calls:
        if call.get("method") == "addGeoAgentControl" and isinstance(
            call.get("kwargs"), dict
        ):
            call = {**call, "kwargs": _redact_geoagent_config(call["kwargs"])}
        result.append(call)
    return result


def _redact_geoagent_secrets_in_controls(
    controls: dict[str, Any],
) -> dict[str, Any]:
    """Strip GeoAgent credentials from the controls state for HTML export.

    Args:
        controls: The widget's ``_controls`` dict.

    Returns:
        A shallow copy with the ``geoagent-control`` entry redacted.
    """
    config = controls.get("geoagent-control")
    if not isinstance(config, dict):
        return controls
    return {**controls, "geoagent-control": _redact_geoagent_config(config)}


def _get_ee_access_token_config() -> dict[str, Any]:
    """Build GeoAgent Earth Engine token config from initialized Python ee."""
    state = _get_ee_initialized_state()
    credentials = getattr(state, "credentials", None)
    if credentials is None:
        return {}

    token = getattr(credentials, "token", None)
    valid = getattr(credentials, "valid", False)
    expired = getattr(credentials, "expired", False)
    if not token or not valid or expired:
        try:
            request_cls = getattr(
                import_module("google.auth.transport.requests"), "Request"
            )
            credentials.refresh(request_cls())
            token = getattr(credentials, "token", None)
        except Exception:
            return {}

    if not token:
        return {}

    config: dict[str, Any] = {
        "accessToken": token,
        "tokenType": "Bearer",
    }
    expires_in = _get_ee_token_expires_in(credentials)
    if expires_in is not None:
        config["tokenExpiresIn"] = expires_in
    project_id = getattr(state, "cloud_api_user_project", None)
    if project_id and project_id != "earthengine-legacy":
        config["projectId"] = project_id
    return config


def _first_env_value(*names: str) -> str:
    """Return the first non-empty environment variable value."""
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return ""


def _get_geoagent_api_keys_from_env() -> dict[str, str]:
    """Build GeoAgent provider API key config from environment variables."""
    openai_api_key = _first_env_value("OPENAI_API_KEY")
    keys = {
        "anthropic": _first_env_value("ANTHROPIC_API_KEY"),
        "google": _first_env_value(
            "GEMINI_API_KEY",
            "GOOGLE_API_KEY",
            "GOOGLE_GENERATIVE_AI_API_KEY",
        ),
        "bedrock": _first_env_value(
            "AWS_BEARER_TOKEN_BEDROCK",
            "BEDROCK_API_KEY",
            "AWS_BEDROCK_API_KEY",
        ),
    }
    if openai_api_key:
        keys["openai-responses"] = openai_api_key
        keys["openai-chat"] = openai_api_key
    return {provider: key for provider, key in keys.items() if key}


class MapLibreMap(
    DataPipelineMixin,
    GLControlsMixin,
    GLLayersMixin,
    GLDeckOverlayMixin,
    LidarMixin,
    AnimationMixin,
    OGCMixin,
    MapWidget,
):
    """Interactive map widget using MapLibre GL JS.

    This class provides a Python interface to MapLibre GL JS maps with
    full bidirectional communication through anywidget.

    Example:
        >>> from anymap_ts import Map
        >>> m = Map(center=[-122.4, 37.8], zoom=10)
        >>> m.add_basemap("OpenStreetMap")
        >>> m
    """

    # ESM module for frontend
    _esm = STATIC_DIR / "maplibre.js"
    _css = STATIC_DIR / "maplibre.css"
    _supports_gpu_band_math: bool = True

    _serialized_traits = ("projection", "antialias", "double_click_zoom")
    _from_dict_disable_default_controls = True

    @classmethod
    def _cdn_asset_paths(cls) -> tuple[str | None, str | None, str | None]:
        """Use the code-split MapLibre CDN entry with flat-bundle fallback."""
        js_name, css_name, _ = super()._cdn_asset_paths()
        if js_name != "maplibre.js":
            return (js_name, css_name, None)
        return ("cdn/maplibre.js", css_name, "maplibre.js")

    # MapLibre-specific traits
    bearing = traitlets.Float(0.0).tag(sync=True)
    pitch = traitlets.Float(0.0).tag(sync=True)
    projection = traitlets.Unicode("mercator").tag(sync=True)
    antialias = traitlets.Bool(True).tag(sync=True)
    double_click_zoom = traitlets.Bool(True).tag(sync=True)

    # Layer tracking
    _layer_dict = traitlets.Dict({}).tag(sync=True)

    # Latest state emitted by maplibre-gl-geoagent
    _geoagent_state = traitlets.Dict({}).tag(sync=True)

    def __init__(
        self,
        center: tuple[float, float] = (0.0, 0.0),
        zoom: float = 2.0,
        width: str = "100%",
        height: str = "700px",
        style: (
            str | dict
        ) = "https://basemaps.cartocdn.com/gl/positron-gl-style/style.json",
        bearing: float = 0.0,
        pitch: float = 0.0,
        max_pitch: float = 85.0,
        max_zoom: float = 25.5,
        projection: ProjectionType = "mercator",
        controls: dict[str, Any] | None = None,
        **kwargs,
    ):
        """Initialize a MapLibre map.

        Args:
            center: Map center as (longitude, latitude).
            zoom: Initial zoom level.
            width: Map width as CSS string.
            height: Map height as CSS string. Default is "700px".
            style: MapLibre style URL or style object. Default is "https://basemaps.cartocdn.com/gl/positron-gl-style/style.json".
            bearing: Map bearing in degrees.
            pitch: Map pitch in degrees.
            max_pitch: Maximum pitch angle in degrees (default: 85).
            max_zoom: Maximum zoom level (default: 25.5).
            projection: Map projection. Supported values: 'mercator', 'globe'.
                Default is 'mercator'.
            controls: Dict of controls to add. If None, defaults to
                {"layer-control": True, "control-grid": True}.
                Use {"layer-control": {"collapsed": True}} for custom options.
            **kwargs: Additional widget arguments.
        """
        # Handle style shortcuts
        if isinstance(style, str) and not style.startswith("http"):
            try:
                style = get_maplibre_style(style)
            except ValueError:
                pass  # Use as-is

        super().__init__(
            center=list(center),
            zoom=zoom,
            width=width,
            height=height,
            style=style,
            bearing=bearing,
            pitch=pitch,
            max_pitch=max_pitch,
            max_zoom=max_zoom,
            projection=projection,
            **kwargs,
        )

        # Initialize layer dictionary
        self._layer_dict = {"Background": []}

        # Storage for auto-discovered PMTiles layer styles
        self._pmtiles_styles: dict[str, list[dict[str, Any]]] = {}

        # Add default controls
        if controls is None:
            controls = {
                "layer-control": True,
                "control-grid": True,
            }

        for control_name, config in controls.items():
            if config:
                if control_name == "layer-control":
                    self.add_layer_control(
                        **(config if isinstance(config, dict) else {})
                    )
                elif control_name == "control-grid":
                    self.add_control_grid(
                        **(config if isinstance(config, dict) else {})
                    )
                elif control_name in ("geoagent", "geoagent-control"):
                    self.add_geoagent_control(
                        **(config if isinstance(config, dict) else {})
                    )
                else:
                    self.add_control(
                        control_name, **(config if isinstance(config, dict) else {})
                    )

    # -------------------------------------------------------------------------
    # Bound Subsystem Accessor Namespaces
    # -------------------------------------------------------------------------

    @property
    def deck(self) -> DeckNamespace:
        """Bound accessor for deck.gl overlay layers (``m.deck.add_scatterplot(...)``)."""
        ns: DeckNamespace | None = getattr(self, "_deck_ns", None)
        if ns is None:
            ns = DeckNamespace(self)
            self._deck_ns = ns
        return ns

    @property
    def controls(self) -> ControlsNamespace:
        """Bound accessor for map controls, toolbars, legends, and UI panels."""
        ns: ControlsNamespace | None = getattr(self, "_controls_ns", None)
        if ns is None:
            ns = ControlsNamespace(self)
            self._controls_ns = ns
        return ns

    @property
    def draw(self) -> DrawNamespace:
        """Bound accessor for interactive drawing tools and drawn feature data."""
        ns: DrawNamespace | None = getattr(self, "_draw_ns", None)
        if ns is None:
            ns = DrawNamespace(self)
            self._draw_ns = ns
        return ns

    @property
    def lidar(self) -> LidarNamespace:
        """Bound accessor for LiDAR point cloud layers and controls."""
        ns: LidarNamespace | None = getattr(self, "_lidar_ns", None)
        if ns is None:
            ns = LidarNamespace(self)
            self._lidar_ns = ns
        return ns

    @property
    def animation(self) -> AnimationNamespace:
        """Bound accessor for route animations."""
        ns: AnimationNamespace | None = getattr(self, "_animation_ns", None)
        if ns is None:
            ns = AnimationNamespace(self)
            self._animation_ns = ns
        return ns

    @property
    def geophoto(self) -> GeoPhotoControlHandle:
        """Bound handle for the GeoPhoto street-level imagery control."""
        handle: GeoPhotoControlHandle | None = getattr(self, "_geophoto_handle", None)
        if handle is None:
            handle = GeoPhotoControlHandle(self)
            self._geophoto_handle = handle
        return handle

    # -------------------------------------------------------------------------
    # Basemap Methods
    # -------------------------------------------------------------------------

    def get_first_symbol_id(self) -> str | None:
        """Get the ID of the first symbol layer in the map style.

        Parses the style (fetching it from the URL if necessary) and
        returns the ``id`` of the first layer whose ``type`` is
        ``"symbol"``, or ``None`` if no symbol layer exists.

        Returns:
            The layer ID string, or None.
        """
        import urllib.error
        import urllib.request

        style = self.style
        if isinstance(style, str):
            if style.startswith(("http://", "https://")):
                req = urllib.request.Request(style, headers={"User-Agent": "anymap-ts"})
                try:
                    with urllib.request.urlopen(req) as resp:
                        style = json.loads(resp.read())
                except (urllib.error.URLError, json.JSONDecodeError):
                    return None
            else:
                return None

        if isinstance(style, dict):
            for layer in style.get("layers", []):
                if layer.get("type") == "symbol":
                    layer_id = layer.get("id")
                    return str(layer_id) if layer_id is not None else None
        return None

    def add_basemap(
        self,
        basemap: str = "OpenStreetMap",
        attribution: str | None = None,
        before_id: str | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add a basemap layer.

        Args:
            basemap: Name of a basemap provider (e.g., "OpenStreetMap",
                "CartoDB.Positron") or a tile URL template containing
                ``{x}``, ``{y}``, and ``{z}`` placeholders (e.g.,
                ``"https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}"``).
            attribution: Custom attribution text.
            before_id: ID of an existing layer to insert the basemap before.
                If None, the basemap is added on top of existing layers.
            **kwargs: Additional options.
        """
        # Detect raw tile URLs
        if "/{x}" in basemap or "={x}" in basemap or "{x}" in basemap:
            url = basemap
            default_attribution = attribution or ""
            name = kwargs.pop("name", None) or "custom-basemap"
        else:
            url, default_attribution = get_basemap_url(basemap)
            name = kwargs.pop("name", None) or basemap

        js_kwargs: dict[str, Any] = dict(
            attribution=attribution or default_attribution,
            name=name,
            **kwargs,
        )
        if before_id is not None:
            js_kwargs["beforeId"] = before_id

        self.call_js_method("addBasemap", url, **js_kwargs)

        # Track in layer dict
        basemaps = self._layer_dict.get("Basemaps", [])
        if name not in basemaps:
            self._layer_dict = {
                **self._layer_dict,
                "Basemaps": basemaps + [name],
            }
        return self.layer(name)

    # -------------------------------------------------------------------------
    # Vector Data Methods
    # -------------------------------------------------------------------------

    def _apply_vector_interactivity(
        self,
        layer_id: str,
        tooltip: bool | list[str] | str | None,
        popup: bool | list[str] | str | None,
        hover: bool,
    ) -> None:
        """Apply tooltip, popup, and hover interactions consistently to a vector layer.

        For ``tooltip`` and ``popup``:
        - ``True`` enables all feature properties.
        - ``list[str]`` displays the specified property names.
        - ``str`` containing ``"{"`` is treated as an HTML/format ``template``
          (e.g. ``"{name}: {value}"``); otherwise it is treated as a single
          property name (equivalent to ``[value]``).
        """
        if tooltip:
            if isinstance(tooltip, str):
                if "{" in tooltip:
                    self.add_tooltip(layer_id, template=tooltip)
                else:
                    self.add_tooltip(layer_id, properties=[tooltip])
            elif isinstance(tooltip, list):
                self.add_tooltip(layer_id, properties=tooltip)
            else:
                self.add_tooltip(layer_id)

        if popup:
            if isinstance(popup, str):
                if "{" in popup:
                    self.add_popup(layer_id, template=popup)
                else:
                    self.add_popup(layer_id, properties=[popup])
            elif isinstance(popup, list):
                self.add_popup(layer_id, properties=popup)
            else:
                self.add_popup(layer_id)

        if hover:
            self.add_hover_effect(layer_id)

    def add_vector(
        self,
        data: Any,
        layer_type: LayerType | None = None,
        paint: dict | None = None,
        name: str | None = None,
        fit_bounds: bool = True,
        auto_vector_tile: bool = False,
        vector_tile_threshold_mb: float = 50.0,
        *,
        before_id: str | None = None,
        opacity: float | None = None,
        visible: bool = True,
        encoding: Any | None = None,
        color: str | None = None,
        colormap: ColormapName | str | None = None,
        classification: ClassificationMethod = "quantile",
        k: int | None = None,
        legend: bool = False,
        legend_title: str | None = None,
        tooltip: bool | list[str] | str | None = None,
        popup: bool | list[str] | str | None = None,
        hover: bool = False,
        **kwargs,
    ) -> LayerHandle:
        """Add vector data to the map.

        Supports GeoJSON, GeoDataFrame, file paths, or a declarative
        :class:`~anymap_ts.explore.Layer` specification. Accepts either a raw
        MapLibre ``paint`` dict or declarative styling shorthands (``color``,
        ``encoding``, ``colormap``, ``classification``, ``k``, ``opacity``,
        ``tooltip``, ``popup``, ``hover``, ``legend``).

        When ``auto_vector_tile=True`` and a local dataset exceeds
        ``vector_tile_threshold_mb`` (default 50 MB), the layer is automatically
        indexed and served via :meth:`add_local_vector_tiles`.

        Args:
            data: GeoJSON dict, GeoDataFrame, URL, local file path, or
                :class:`~anymap_ts.explore.Layer`.
            layer_type: MapLibre layer type (``'circle'``, ``'line'``, ``'fill'``,
                ``'fill-extrusion'``, ``'symbol'``, ``'heatmap'``). Inferred from
                geometry when omitted.
            paint: Explicit MapLibre GL paint dict (overrides declarative defaults).
            name: Layer identifier. Auto-generated when omitted.
            fit_bounds: Whether to fit the viewport to the data bounds.
            auto_vector_tile: Serve large local files as dynamic vector tiles.
            vector_tile_threshold_mb: File-size threshold (MB) for auto tiling.
            before_id: Optional existing layer ID to insert this layer before.
            opacity: Layer opacity in ``[0, 1]``.
            visible: Initial layer visibility.
            encoding: Optional :class:`~anymap_ts.explore.Encoding` specification.
            color: Property name (graduated/categorical) or flat CSS color string.
            colormap: Colormap/palette name for data-driven ``color`` styling.
            classification: Break method for numeric columns (default ``'quantile'``).
            k: Number of classes for numeric classification (default 5).
            legend: Whether to automatically add a legend for data-driven styling.
            legend_title: Optional title for the auto-generated legend.
            tooltip: ``True`` (all properties), list of property names, single
                property name string, or format template containing ``'{'``.
            popup: Same accepted formats as ``tooltip``.
            hover: Whether to attach a hover highlight effect.
            **kwargs: Additional options forwarded to ``addGeoJSON`` or
                ``add_local_vector_tiles``.
        """
        from .explore import Encoding as ExploreEncoding
        from .explore import Layer as ExploreLayer
        from .vector_tiles import should_auto_vector_tile

        if isinstance(data, ExploreLayer):
            spec_layer = data
            data = spec_layer.data
            if name is None and spec_layer.name is not None:
                name = spec_layer.name
            if paint is None and spec_layer.paint is not None:
                paint = dict(spec_layer.paint)
            if encoding is None:
                encoding = spec_layer.encoding
            if tooltip is None and spec_layer.tooltip is not False:
                tooltip = spec_layer.tooltip
            if popup is None and spec_layer.popup is not False:
                popup = spec_layer.popup

        if isinstance(encoding, ExploreEncoding):
            if color is None and encoding.color is not None:
                color = encoding.color
            if colormap is None and encoding.cmap:
                colormap = encoding.cmap
            if opacity is None:
                opacity = encoding.opacity
            if k is None and encoding.k:
                k = encoding.k

        resolved_k: int = k if k is not None else 5

        if opacity is not None:
            self._validate_opacity(opacity)

        if auto_vector_tile and should_auto_vector_tile(
            data, threshold_mb=vector_tile_threshold_mb
        ):
            if color is not None or legend:
                raise ValueError(
                    "Declarative 'color' and 'legend' styling are not supported with "
                    "auto_vector_tile=True; pass auto_vector_tile=False or provide "
                    "an explicit 'paint' dict."
                )
            tile_kwargs = dict(kwargs)
            if before_id is not None and "before_id" not in tile_kwargs:
                tile_kwargs["before_id"] = before_id
            handle = self.add_local_vector_tiles(
                data,
                name=name,
                layer_type=layer_type,
                paint=paint,
                fit_bounds=fit_bounds,
                **tile_kwargs,
            )
            tile_id = str(handle)
            if opacity is not None:
                self.set_opacity(tile_id, opacity)
            if not visible:
                self.set_visibility(tile_id, False)
            self._apply_vector_interactivity(tile_id, tooltip, popup, hover)
            return handle

        geojson = to_geojson(data)

        layer_id = name or self._next_id("vector")

        # Handle URL data - fetch GeoJSON to get bounds and infer layer type
        if geojson.get("type") == "url":
            url = geojson["url"]
            geojson = fetch_geojson(url)

        # Infer layer type if not specified
        resolved_layer_type: str = (
            layer_type if layer_type is not None else infer_layer_type(geojson)
        )

        # Resolve declarative styling or fall back to default paint
        legend_items: list[dict[str, str]] = []
        if color is not None or opacity is not None:
            paint, legend_items = resolve_vector_style(
                geojson,
                resolved_layer_type,
                paint=paint,
                color=color,
                colormap=colormap,
                classification=classification,
                k=resolved_k,
                opacity=opacity,
            )
        elif paint is None:
            paint = get_default_paint(resolved_layer_type)

        # Get bounds (use geojson dict, not original data which may be a URL)
        bounds = get_bounds(geojson) if fit_bounds else None

        js_kwargs: dict[str, Any] = dict(
            data=geojson,
            name=layer_id,
            layerType=resolved_layer_type,
            paint=paint,
            fitBounds=fit_bounds,
            bounds=bounds,
            **kwargs,
        )
        if before_id is not None:
            js_kwargs["beforeId"] = str(before_id)

        self.call_js_method("addGeoJSON", **js_kwargs)

        # Track layer
        layer_meta: dict[str, Any] = {
            "id": layer_id,
            "type": resolved_layer_type,
            "source": f"{layer_id}-source",
            "paint": paint,
        }
        if bounds is not None:
            layer_meta["bounds"] = bounds
        if opacity is not None:
            layer_meta["opacity"] = float(opacity)
        if not visible:
            layer_meta["visible"] = False
        self._layers = {
            **self._layers,
            layer_id: layer_meta,
        }
        self._add_to_layer_dict(layer_id, "Vector")

        if not visible:
            self.set_visibility(layer_id, False)

        self._apply_vector_interactivity(layer_id, tooltip, popup, hover)

        if legend and legend_items:
            self.add_legend(
                title=legend_title or (color or layer_id),
                labels=[item["label"] for item in legend_items],
                colors=[item["color"] for item in legend_items],
                position="bottom-right",
            )

        return self.layer(layer_id)

    def add_geojson(
        self,
        data: str | dict,
        layer_type: LayerType | None = None,
        paint: dict | None = None,
        name: str | None = None,
        fit_bounds: bool = True,
        *,
        before_id: str | None = None,
        opacity: float | None = None,
        visible: bool = True,
        color: str | None = None,
        colormap: ColormapName | str | None = None,
        tooltip: bool | list[str] | str | None = None,
        popup: bool | list[str] | str | None = None,
        hover: bool = False,
        **kwargs,
    ) -> LayerHandle:
        """Add GeoJSON data to the map.

        Delegates to :meth:`add_vector` with full declarative styling support.

        Args:
            data: GeoJSON dict, file path, or URL.
            layer_type: MapLibre layer type. Inferred from geometry when omitted.
            paint: Explicit MapLibre GL paint dict.
            name: Layer identifier.
            fit_bounds: Whether to fit the map to the data bounds.
            before_id: Optional existing layer ID to insert this layer before.
            opacity: Layer opacity in ``[0, 1]``.
            visible: Initial layer visibility.
            color: Property name (graduated/categorical) or flat CSS color string.
            colormap: Colormap/palette name for data-driven ``color`` styling.
            tooltip: Tooltip spec (bool, property list, property name, or template).
            popup: Popup spec (bool, property list, property name, or template).
            hover: Whether to attach a hover highlight effect.
            **kwargs: Additional options forwarded to :meth:`add_vector`.
        """
        return self.add_vector(
            data,
            layer_type=layer_type,
            paint=paint,
            name=name,
            fit_bounds=fit_bounds,
            before_id=before_id,
            opacity=opacity,
            visible=visible,
            color=color,
            colormap=colormap,
            tooltip=tooltip,
            popup=popup,
            hover=hover,
            **kwargs,
        )

    # -------------------------------------------------------------------------
    # Marker Methods
    # -------------------------------------------------------------------------

    def add_marker(
        self,
        lng: float,
        lat: float,
        popup: str | None = None,
        tooltip: str | None = None,
        color: str = "#3388ff",
        draggable: bool = False,
        scale: float = 1.0,
        popup_max_width: str = "240px",
        tooltip_max_width: str = "240px",
        name: str | None = None,
        allow_html: bool = False,
        **kwargs,
    ) -> LayerHandle:
        """Add a single marker to the map.

        Args:
            lng: Longitude of the marker.
            lat: Latitude of the marker.
            popup: Optional popup text (escaped by default; set ``allow_html=True`` for sanitized HTML).
            tooltip: Optional tooltip text (escaped by default).
            color: Marker color as hex string.
            draggable: Whether the marker can be dragged.
            scale: Marker size multiplier (default 1.0, range 0.1 to 3.0).
            popup_max_width: Maximum width of popup (CSS value, default "240px").
            tooltip_max_width: Maximum width of tooltip (CSS value, default "240px").
            name: Marker identifier. If None, auto-generated.
            allow_html: Allow sanitized rich HTML in popup/tooltip (default ``False``).
            **kwargs: Additional marker options.

        Returns:
            The marker identifier.

        Example:
            >>> from anymap_ts import Map
            >>> m = Map(center=[-122.4, 37.8], zoom=10)
            >>> m.add_marker(-122.4, 37.8, popup="San Francisco", tooltip="Hover me!")
            >>> m.add_marker(-122.5, 37.7, scale=1.5, color="#ff0000")
        """
        marker_id = name or self._next_id("marker")
        if allow_html:
            kwargs["allowHtml"] = True

        self.call_js_method(
            "addMarker",
            lng,
            lat,
            id=marker_id,
            popup=popup,
            tooltip=tooltip,
            color=color,
            draggable=draggable,
            scale=scale,
            popupMaxWidth=popup_max_width,
            tooltipMaxWidth=tooltip_max_width,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            marker_id: {
                "id": marker_id,
                "type": "marker",
                "lngLat": [lng, lat],
            },
        }
        self._add_to_layer_dict(marker_id, "Markers")
        return self.layer(marker_id)

    def add_markers(
        self,
        data: Any,
        lng_column: str | None = None,
        lat_column: str | None = None,
        popup_column: str | None = None,
        tooltip_column: str | None = None,
        color: str = "#3388ff",
        scale: float = 1.0,
        popup_max_width: str = "240px",
        tooltip_max_width: str = "240px",
        draggable: bool = False,
        name: str | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add multiple markers from data.

        Args:
            data: Data source - can be:
                - List of dicts with 'lng'/'lon'/'longitude' and 'lat'/'latitude' keys
                - GeoDataFrame with Point geometries
                - GeoJSON FeatureCollection with Point features
            lng_column: Column name for longitude (auto-detected if None).
            lat_column: Column name for latitude (auto-detected if None).
            popup_column: Column name for popup content (shown on click).
            tooltip_column: Column name for tooltip content (shown on hover).
            color: Marker color as hex string.
            scale: Marker size multiplier (default 1.0, range 0.1 to 3.0).
            popup_max_width: Maximum width of popup (CSS value, default "240px").
            tooltip_max_width: Maximum width of tooltip (CSS value, default "240px").
            draggable: Whether markers can be dragged.
            name: Layer identifier. If None, auto-generated.
            **kwargs: Additional marker options.

        Returns:
            The layer identifier.

        Example:
            >>> from anymap_ts import Map
            >>> m = Map()
            >>> cities = [
            ...     {"name": "SF", "info": "San Francisco", "lng": -122.4, "lat": 37.8},
            ...     {"name": "NYC", "info": "New York City", "lng": -74.0, "lat": 40.7},
            ... ]
            >>> m.add_markers(cities, popup_column="name", tooltip_column="info", scale=1.5)
        """
        layer_id = name or self._next_id("markers")
        markers = []

        # Handle GeoDataFrame
        if hasattr(data, "geometry"):
            for _, row in data.iterrows():
                geom = row.geometry
                if geom is not None and not geom.is_empty and geom.geom_type == "Point":
                    marker: dict[str, Any] = {"lngLat": [geom.x, geom.y]}
                    if popup_column and popup_column in row:
                        marker["popup"] = str(row[popup_column])
                    if tooltip_column and tooltip_column in row:
                        marker["tooltip"] = str(row[tooltip_column])
                    markers.append(marker)
        # Handle GeoJSON
        elif isinstance(data, dict) and data.get("type") == "FeatureCollection":
            for feature in data.get("features") or []:
                if not isinstance(feature, dict):
                    continue
                geom = feature.get("geometry") or {}
                if isinstance(geom, dict) and geom.get("type") == "Point":
                    coords = geom.get("coordinates") or []
                    if len(coords) < 2:
                        continue
                    marker = {"lngLat": coords[:2]}
                    props = feature.get("properties") or {}
                    if popup_column and popup_column in props:
                        marker["popup"] = str(props[popup_column])
                    if tooltip_column and tooltip_column in props:
                        marker["tooltip"] = str(props[tooltip_column])
                    markers.append(marker)
        # Handle list of dicts
        elif isinstance(data, list):
            lng_keys = ["lng", "lon", "longitude", "x"]
            lat_keys = ["lat", "latitude", "y"]

            for item in data:
                if not isinstance(item, dict):
                    continue

                # Find lng/lat values
                lng_val = None
                lat_val = None

                if lng_column and lng_column in item:
                    lng_val = item[lng_column]
                else:
                    for key in lng_keys:
                        if key in item:
                            lng_val = item[key]
                            break

                if lat_column and lat_column in item:
                    lat_val = item[lat_column]
                else:
                    for key in lat_keys:
                        if key in item:
                            lat_val = item[key]
                            break

                if lng_val is not None and lat_val is not None:
                    marker = {"lngLat": [float(lng_val), float(lat_val)]}
                    if popup_column and popup_column in item:
                        marker["popup"] = str(item[popup_column])
                    if tooltip_column and tooltip_column in item:
                        marker["tooltip"] = str(item[tooltip_column])
                    markers.append(marker)

        if not markers:
            raise ValueError("No valid point data found in input")

        self.call_js_method(
            "addMarkers",
            id=layer_id,
            markers=markers,
            color=color,
            scale=scale,
            popupMaxWidth=popup_max_width,
            tooltipMaxWidth=tooltip_max_width,
            draggable=draggable,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "markers",
                "count": len(markers),
            },
        }
        self._add_to_layer_dict(layer_id, "Markers")
        return self.layer(layer_id)

    def remove_marker(self, marker_id: str) -> None:
        """Remove a marker from the map.

        Args:
            marker_id: Marker identifier to remove.
        """
        self._remove_layer_internal(str(marker_id), "removeMarker")

    # -------------------------------------------------------------------------
    # Heatmap Methods
    # -------------------------------------------------------------------------

    def add_heatmap(
        self,
        data: Any,
        weight_property: str | None = None,
        radius: int = 20,
        intensity: float = 1.0,
        colormap: ColormapName | str | list | None = None,
        opacity: float = 0.8,
        name: str | None = None,
        fit_bounds: bool = True,
        *,
        before_id: str | None = None,
        visible: bool = True,
        **kwargs,
    ) -> LayerHandle:
        """Add a heatmap layer to the map.

        Creates a heatmap visualization from point data using MapLibre's
        native heatmap layer type.

        Args:
            data: Point data - can be GeoJSON, GeoDataFrame, or file path.
            weight_property: Property name to use for point weights.
                If None, all points have equal weight.
            radius: Radius of influence for each point in pixels.
            intensity: Intensity multiplier for the heatmap.
            colormap: Color gradient as list of [stop, color] pairs.
                Example: [[0, "blue"], [0.5, "yellow"], [1, "red"]]
                Default: blue-yellow-red gradient.
            opacity: Layer opacity (0-1).
            name: Layer identifier. If None, auto-generated.
            fit_bounds: Whether to fit map to data bounds.
            **kwargs: Additional heatmap layer options.

        Example:
            >>> from anymap_ts import Map
            >>> m = Map()
            >>> m.add_heatmap(
            ...     "earthquakes.geojson",
            ...     weight_property="magnitude",
            ...     radius=30,
            ...     colormap=[[0, "blue"], [0.5, "lime"], [1, "red"]]
            ... )
        """
        self._validate_opacity(opacity)
        layer_id = name or self._next_id("heatmap")

        # Convert data to GeoJSON
        geojson = to_geojson(data)

        # Handle URL data - fetch GeoJSON
        if geojson.get("type") == "url":
            url = geojson["url"]
            geojson = fetch_geojson(url)

        # Normalize colormap (palette name or explicit [stop, color] pairs)
        stops = normalize_colormap_stops(colormap)

        # Build heatmap paint properties
        paint: dict[str, Any] = {
            "heatmap-radius": radius,
            "heatmap-intensity": intensity,
            "heatmap-opacity": opacity,
            "heatmap-color": [
                "interpolate",
                ["linear"],
                ["heatmap-density"],
            ],
        }

        # Add colormap stops
        for stop, color in stops:
            paint["heatmap-color"].extend([stop, color])

        # Add weight if specified
        if weight_property:
            paint["heatmap-weight"] = ["get", weight_property]

        # Get bounds
        bounds = get_bounds(geojson) if fit_bounds else None

        hm_kwargs: dict[str, Any] = dict(
            data=geojson,
            name=layer_id,
            layerType="heatmap",
            paint=paint,
            fitBounds=fit_bounds,
            bounds=bounds,
            **kwargs,
        )
        if before_id is not None:
            hm_kwargs["beforeId"] = str(before_id)
        self.call_js_method("addGeoJSON", **hm_kwargs)

        heatmap_meta: dict[str, Any] = {
            "id": layer_id,
            "type": "heatmap",
            "source": f"{layer_id}-source",
            "paint": paint,
            "opacity": float(opacity),
        }
        if bounds is not None:
            heatmap_meta["bounds"] = bounds
        if not visible:
            heatmap_meta["visible"] = False
        self._layers = {
            **self._layers,
            layer_id: heatmap_meta,
        }
        self._add_to_layer_dict(layer_id, "Heatmap")
        if not visible:
            self.set_visibility(layer_id, False)
        return self.layer(layer_id)

    # -------------------------------------------------------------------------
    # Raster Data Methods
    # -------------------------------------------------------------------------

    def add_raster(
        self,
        source: Any,
        name: str | None = None,
        attribution: str | None = None,
        indexes: list[int] | None = None,
        colormap: ColormapName | str | None = None,
        vmin: float | None = None,
        vmax: float | None = None,
        nodata: float | None = None,
        fit_bounds: bool | None = None,
        backend: str = "auto",
        opacity: float | None = None,
        stretch: str | None = None,
        gamma: float | None = None,
        reversed: bool | None = None,
        rescale: list[float] | list[list[float]] | None = None,
        before_id: str | None = None,
        cog_tiler_url: str | None = None,
        *,
        options: RasterRenderOptions | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add a raster layer from a local file, COG bytes, or URL.

        Uses ``localtileserver`` when available on desktop, and falls back to
        client-side WebAssembly tiling via ``cog-tiler-wasm`` when
        ``localtileserver`` is unavailable (for example in Pyodide/JupyterLite),
        when ``backend="wasm"`` is specified, or when raw GeoTIFF/COG bytes are
        provided.

        Args:
            source: Path to local raster file, remote COG URL, or raw GeoTIFF/COG bytes.
            name: Layer name.
            attribution: Attribution text.
            indexes: 1-based band indexes to use.
            colormap: Colormap name (single-band).
            vmin: Minimum value for rescaling.
            vmax: Maximum value for rescaling.
            nodata: NoData value override.
            fit_bounds: Whether to fit map to raster bounds.
            backend: Rendering backend: ``'auto'`` (default), ``'localtileserver'``,
                or ``'wasm'`` / ``'cog-tiler-wasm'``.
            opacity: Layer opacity (0-1).
            stretch: Optional transfer curve for WASM backend (``'linear'``,
                ``'sqrt'``, or ``'log'``).
            gamma: Optional gamma correction for WASM backend.
            reversed: Whether to reverse the colormap (WASM backend).
            rescale: Optional rescale range ``[min, max]`` or per-band
                ``[[min, max], ...]`` (WASM backend).
            before_id: Optional layer ID to insert before.
            cog_tiler_url: Optional override URL for loading ``cog-tiler-wasm``.
            **kwargs: Additional options.
        """
        if options is not None:
            if indexes is None:
                indexes = options.indexes
            if colormap is None:
                colormap = options.colormap
            if vmin is None:
                vmin = options.vmin
            if vmax is None:
                vmax = options.vmax
            if nodata is None:
                nodata = options.nodata
            if rescale is None:
                rescale = options.rescale
            if stretch is None:
                stretch = options.stretch
            if gamma is None:
                gamma = options.gamma
            if before_id is None:
                before_id = options.before_id
            if cog_tiler_url is None:
                cog_tiler_url = options.cog_tiler_url

        resolved_attribution = (
            attribution
            if attribution is not None
            else (options.attribution if options is not None else "")
        )
        resolved_fit_bounds = (
            fit_bounds
            if fit_bounds is not None
            else (options.fit_bounds if options is not None else True)
        )
        resolved_opacity = (
            opacity
            if opacity is not None
            else (options.opacity if options is not None else 1.0)
        )
        resolved_reversed = (
            reversed
            if reversed is not None
            else (options.reversed if options is not None else False)
        )

        if is_xarray_dataarray(source):
            return self.add_xarray(
                source,
                name=name,
                colormap=colormap or "viridis",
                vmin=vmin,
                vmax=vmax,
                nodata=nodata,
                indexes=indexes,
                opacity=resolved_opacity,
                fit_bounds=resolved_fit_bounds,
                **kwargs,
            )

        normalized_backend = str(backend).strip().lower()
        is_bytes = isinstance(source, (bytes, bytearray, memoryview))

        if normalized_backend == "deckgl":
            is_local_file = isinstance(source, Path) or (
                isinstance(source, str)
                and not source.startswith(("http://", "https://", "data:", "blob:"))
                and Path(source).exists()
            )
            if is_bytes or is_local_file:
                raise ValueError(
                    "backend='deckgl' requires a remote COG URL, not raw bytes or a "
                    "local file path; use backend='wasm' or backend='auto'."
                )
            unsupported_deckgl = [
                opt_name
                for opt_name, opt_val in (
                    ("indexes", indexes),
                    ("colormap", colormap),
                    ("vmin", vmin),
                    ("vmax", vmax),
                    ("rescale", rescale),
                    ("nodata", nodata),
                    ("stretch", stretch),
                    ("gamma", gamma),
                    ("reversed", True if resolved_reversed else None),
                    ("cog_tiler_url", cog_tiler_url),
                )
                if opt_val is not None
            ]
            if unsupported_deckgl:
                raise ValueError(
                    "backend='deckgl' does not support server/WASM raster styling "
                    f"options ({', '.join(unsupported_deckgl)}); use backend='wasm' "
                    "or backend='localtileserver'."
                )
            return self.add_cog_layer(
                url=source,
                name=name,
                opacity=resolved_opacity,
                visible=options.visible if options is not None else True,
                debug=options.debug if options is not None else False,
                debug_opacity=options.debug_opacity if options is not None else 0.25,
                max_error=options.max_error if options is not None else 0.125,
                fit_bounds=resolved_fit_bounds,
                before_id=before_id,
                backend="deckgl",
                **kwargs,
            )

        if is_bytes or normalized_backend in ("wasm", "cog-tiler-wasm"):
            return self.add_cog_wasm_layer(
                source=source,
                name=name,
                bidx=indexes,
                colormap=colormap,
                vmin=vmin,
                vmax=vmax,
                rescale=rescale,
                nodata=nodata,
                stretch=stretch,
                gamma=gamma,
                reversed=resolved_reversed,
                opacity=resolved_opacity,
                fit_bounds=resolved_fit_bounds,
                before_id=before_id,
                attribution=resolved_attribution,
                cog_tiler_url=cog_tiler_url,
                **kwargs,
            )

        if normalized_backend not in ("auto", "localtileserver"):
            raise ValueError(
                f"Invalid raster backend {backend!r}. "
                "Expected 'auto', 'localtileserver', 'deckgl', 'wasm', or 'cog-tiler-wasm'."
            )

        try:
            from localtileserver import TileClient
        except ImportError:
            if normalized_backend == "localtileserver":
                raise ImportError(
                    "localtileserver is required for local raster support. "
                    "Install with: pip install anymap-ts[raster]"
                )
            return self.add_cog_wasm_layer(
                source=source,
                name=name,
                bidx=indexes,
                colormap=colormap,
                vmin=vmin,
                vmax=vmax,
                rescale=rescale,
                nodata=nodata,
                stretch=stretch,
                gamma=gamma,
                reversed=resolved_reversed,
                opacity=resolved_opacity,
                fit_bounds=resolved_fit_bounds,
                before_id=before_id,
                attribution=resolved_attribution,
                cog_tiler_url=cog_tiler_url,
                **kwargs,
            )

        client = TileClient(str(source))

        # Build parameters dict and pass all at once
        tile_params: dict[str, Any] = {}
        if indexes:
            tile_params["indexes"] = indexes
        if colormap:
            tile_params["colormap"] = colormap
        if vmin is not None or vmax is not None:
            tile_params["vmin"] = vmin if vmin is not None else client.min
            tile_params["vmax"] = vmax if vmax is not None else client.max
        if nodata is not None:
            tile_params["nodata"] = nodata

        tile_url = client.get_tile_url(**tile_params)

        layer_name = name or Path(str(source)).stem

        if resolved_opacity != 1.0 and "opacity" not in kwargs:
            kwargs["opacity"] = resolved_opacity
        if before_id is not None and "before_id" not in kwargs:
            kwargs["before_id"] = before_id

        handle = self.add_tile_layer(
            tile_url,
            name=layer_name,
            attribution=resolved_attribution,
            **kwargs,
        )

        # Fit bounds if requested
        if resolved_fit_bounds:
            bounds = client.bounds()
            if bounds:
                norm_bounds = [bounds[0], bounds[1], bounds[2], bounds[3]]
                self._update_layer_meta(layer_name, bounds=norm_bounds)
                self.fit_bounds(norm_bounds)
        return handle

    def add_tile_layer(
        self,
        url: str,
        name: str | None = None,
        attribution: str = "",
        min_zoom: int = 0,
        max_zoom: int = 22,
        *,
        opacity: float = 1.0,
        visible: bool = True,
        before_id: str | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add an XYZ tile layer.

        Args:
            url: Tile URL template with {x}, {y}, {z} placeholders
            name: Layer name
            attribution: Attribution text
            min_zoom: Minimum zoom level
            max_zoom: Maximum zoom level
            opacity: Layer opacity (0-1)
            visible: Initial layer visibility
            before_id: Optional layer ID to insert before
            **kwargs: Additional options
        """
        self._validate_opacity(opacity)
        layer_id = name or self._next_id("tiles")

        tile_kwargs: dict[str, Any] = dict(
            name=layer_id,
            attribution=attribution,
            minZoom=min_zoom,
            maxZoom=max_zoom,
            **kwargs,
        )
        if opacity != 1.0:
            tile_kwargs["opacity"] = opacity
        if before_id is not None:
            tile_kwargs["beforeId"] = str(before_id)

        self.call_js_method("addTileLayer", url, **tile_kwargs)

        # Track layer
        tile_meta: dict[str, Any] = {
            "id": layer_id,
            "type": "raster",
            "source": f"{layer_id}-source",
            "opacity": float(opacity),
        }
        if not visible:
            tile_meta["visible"] = False
        self._layers = {
            **self._layers,
            layer_id: tile_meta,
        }
        self._add_to_layer_dict(layer_id, "Raster")
        if not visible:
            self.set_visibility(layer_id, False)
        return self.layer(layer_id)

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
        attribution: str = "STAC",
        fit_bounds: bool = True,
        *,
        name: str | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add a STAC (SpatioTemporal Asset Catalog) layer to the map.

        Uses TiTiler to render STAC items as XYZ tiles on the map.
        Supports both STAC item URLs and pystac Item objects.

        Args:
            url: URL to a STAC item JSON
            item: A pystac Item object
            assets: List of asset names/bands to visualize
            colormap: Colormap name (e.g., 'viridis', 'plasma', 'inferno')
            rescale: Min/max values for rescaling as [min, max]
            opacity: Layer opacity (0-1)
            layer_id: Custom layer identifier
            titiler_endpoint: TiTiler server endpoint URL
            attribution: Attribution text for the layer
            fit_bounds: Whether to fit map to STAC item bounds
            **kwargs: Additional tile layer options

        Example:
            >>> from anymap_ts import Map
            >>> m = Map()
            >>> # From URL
            >>> m.add_stac_layer(
            ...     url="https://planetarycomputer.microsoft.com/api/stac/v1/collections/sentinel-2-l2a/items/S2A_MSIL2A_20220101T181901_N0301_R027_T10TEM_20220101T201906",
            ...     assets=["red", "green", "blue"],
            ...     rescale=[0, 3000]
            ... )
            >>> # From pystac Item
            >>> import pystac
            >>> item = pystac.Item.from_file("path/to/item.json")
            >>> m.add_stac_layer(item=item, assets=["nir", "red"], colormap="ndvi")
        """
        if url is None and item is None:
            raise ValueError("Either 'url' or 'item' must be provided")

        if url is not None and item is not None:
            raise ValueError("Provide either 'url' or 'item', not both")

        # Handle pystac Item object
        if item is not None:
            try:
                # Check if it's a pystac Item
                if hasattr(item, "to_dict") and hasattr(item, "self_href"):
                    stac_url = item.self_href
                    if not stac_url:
                        # Try to get URL from item properties if no self_href
                        if hasattr(item, "links"):
                            for link in item.links:
                                if link.rel == "self":
                                    stac_url = link.href
                                    break
                        if not stac_url:
                            raise ValueError(
                                "STAC item must have a self_href or self link for tile generation"
                            )
                else:
                    raise ValueError(
                        "Item must be a pystac Item object with to_dict() and self_href attributes"
                    )
            except Exception as e:
                raise ValueError(f"Invalid STAC item: {e}")
        else:
            stac_url = url

        self._validate_opacity(opacity)

        # Build TiTiler tile URL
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

        # Construct tile URL template
        query_string = urlencode(tile_params, doseq=True)
        tile_url = (
            f"{titiler_endpoint.rstrip('/')}"
            f"/stac/tiles/WebMercatorQuad/{{z}}/{{x}}/{{y}}?{query_string}"
        )

        resolved_stac_id = _resolve_id_alias(name, layer_id)
        layer_name = resolved_stac_id or self._next_id("stac")

        # Add as tile layer. The URL is positional because DeckGLMap overrides
        # add_tile_layer with ``data`` as its first parameter.
        self.add_tile_layer(
            tile_url,
            name=layer_name,
            attribution=attribution,
            opacity=opacity,
            **kwargs,
        )

        # Update layer info to mark as STAC (reassign dict so traitlets syncs)
        if layer_name in self._layers:
            updated_entry = {
                **self._layers[layer_name],
                "stac_url": stac_url,
                "stac_assets": assets,
                "colormap": colormap,
                "rescale": rescale,
                "opacity": opacity,
            }
            self._layers = {**self._layers, layer_name: updated_entry}

        # Try to fit bounds if requested and we have an item object
        if fit_bounds and item is not None:
            try:
                bbox = item.bbox
                if bbox and len(bbox) == 4:
                    norm_bbox = [bbox[0], bbox[1], bbox[2], bbox[3]]
                    self._update_layer_meta(layer_name, bounds=norm_bbox)
                    self.fit_bounds(norm_bbox)
            except Exception:
                pass  # Skip bounds fitting if bbox is not available
        return self.layer(layer_name)

    # -------------------------------------------------------------------------
    # COG Layer (deck.gl)
    # -------------------------------------------------------------------------

    def add_cog_layer(
        self,
        url: str | Path | bytes | bytearray | memoryview,
        name: str | None = None,
        opacity: float | None = None,
        visible: bool | None = None,
        debug: bool | None = None,
        debug_opacity: float | None = None,
        max_error: float | None = None,
        fit_bounds: bool | None = None,
        before_id: str | None = None,
        backend: str = "deckgl",
        bidx: list[int] | None = None,
        colormap: ColormapName | str | None = None,
        vmin: float | None = None,
        vmax: float | None = None,
        rescale: list[float] | list[list[float]] | None = None,
        nodata: float | None = None,
        stretch: str | None = None,
        gamma: float | None = None,
        reversed: bool | None = None,
        cog_tiler_url: str | None = None,
        *,
        options: RasterRenderOptions | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add a Cloud Optimized GeoTIFF (COG) layer.

        Supports two client-side rendering backends:

        - ``backend="deckgl"`` (default for URLs): GPU-accelerated rendering via
          ``@developmentseed/deck.gl-geotiff``.
        - ``backend="wasm"`` (or ``"cog-tiler-wasm"``, also selected automatically
          when passing raw bytes or a local file path): CPU/WASM dynamic XYZ
          tiling via ``cog-tiler-wasm`` with colormaps, band selection, stretch,
          gamma, and 3D globe support.

        Args:
            url: URL, local path, or raw COG bytes.
            name: Layer ID. If None, auto-generated.
            opacity: Layer opacity (0-1).
            visible: Whether layer is visible.
            debug: Show reprojection mesh for debugging (deckgl backend).
            debug_opacity: Opacity of debug mesh (0-1, deckgl backend).
            max_error: Maximum reprojection error in pixels (deckgl backend).
            fit_bounds: Whether to fit map to COG bounds after loading.
            before_id: ID of layer to insert before.
            backend: ``'deckgl'`` (default) or ``'wasm'`` / ``'cog-tiler-wasm'``.
            bidx: 1-based band indices for WASM backend.
            colormap: Colormap name for single-band WASM rendering.
            vmin: Minimum value for rescaling (WASM backend).
            vmax: Maximum value for rescaling (WASM backend).
            rescale: Rescale range ``[min, max]`` or per-band ``[[min, max], ...]``.
            nodata: Override NoData value (WASM backend).
            stretch: Transfer curve ``'linear'``, ``'sqrt'``, or ``'log'``.
            gamma: Power-law gamma correction (WASM backend).
            reversed: Reverse colormap direction (WASM backend).
            cog_tiler_url: Optional override URL for loading ``cog-tiler-wasm``.
            **kwargs: Additional backend-specific props.
        """
        if options is not None:
            if before_id is None:
                before_id = options.before_id
            if bidx is None:
                bidx = options.indexes
            if colormap is None:
                colormap = options.colormap
            if vmin is None:
                vmin = options.vmin
            if vmax is None:
                vmax = options.vmax
            if rescale is None:
                rescale = options.rescale
            if nodata is None:
                nodata = options.nodata
            if stretch is None:
                stretch = options.stretch
            if gamma is None:
                gamma = options.gamma
            if cog_tiler_url is None:
                cog_tiler_url = options.cog_tiler_url

        opacity = (
            opacity
            if opacity is not None
            else (options.opacity if options is not None else 1.0)
        )
        visible = (
            visible
            if visible is not None
            else (options.visible if options is not None else True)
        )
        debug = (
            debug
            if debug is not None
            else (options.debug if options is not None else False)
        )
        debug_opacity = (
            debug_opacity
            if debug_opacity is not None
            else (options.debug_opacity if options is not None else 0.25)
        )
        max_error = (
            max_error
            if max_error is not None
            else (options.max_error if options is not None else 0.125)
        )
        fit_bounds = (
            fit_bounds
            if fit_bounds is not None
            else (options.fit_bounds if options is not None else True)
        )
        reversed = (
            reversed
            if reversed is not None
            else (options.reversed if options is not None else False)
        )

        if is_xarray_dataarray(url):
            return self.add_xarray(
                url,
                name=name,
                colormap=colormap or "viridis",
                vmin=vmin,
                vmax=vmax,
                nodata=nodata,
                indexes=bidx,
                opacity=opacity,
                fit_bounds=fit_bounds,
                **kwargs,
            )

        normalized_backend = str(backend).strip().lower()
        is_bytes = isinstance(url, (bytes, bytearray, memoryview))
        is_local_file = isinstance(url, Path) or (
            isinstance(url, str)
            and not url.startswith(("http://", "https://", "data:", "blob:"))
            and Path(url).exists()
        )

        if (
            is_bytes
            or is_local_file
            or normalized_backend in ("wasm", "cog-tiler-wasm")
        ):
            return self.add_cog_wasm_layer(
                source=url,
                name=name,
                bidx=bidx,
                colormap=colormap,
                vmin=vmin,
                vmax=vmax,
                rescale=rescale,
                nodata=nodata,
                stretch=stretch,
                gamma=gamma,
                reversed=reversed,
                opacity=opacity,
                visible=visible,
                fit_bounds=fit_bounds,
                before_id=before_id,
                cog_tiler_url=cog_tiler_url,
                **kwargs,
            )

        layer_id = name or self._next_id("cog")

        self.call_js_method(
            "addCOGLayer",
            id=layer_id,
            geotiff=str(url),
            opacity=opacity,
            visible=visible,
            debug=debug,
            debugOpacity=debug_opacity,
            maxError=max_error,
            fitBounds=fit_bounds,
            beforeId=before_id,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "cog",
                "url": str(url),
            },
        }
        self._add_to_layer_dict(layer_id, "Raster")
        return self.layer(layer_id)

    def add_cog_wasm_layer(
        self,
        source: str | Path | bytes | bytearray | memoryview,
        name: str | None = None,
        bidx: list[int] | None = None,
        colormap: ColormapName | str | None = None,
        vmin: float | None = None,
        vmax: float | None = None,
        rescale: list[float] | list[list[float]] | None = None,
        nodata: float | None = None,
        stretch: str | None = None,
        gamma: float | None = None,
        reversed: bool | None = None,
        opacity: float | None = None,
        visible: bool | None = None,
        fit_bounds: bool | None = None,
        before_id: str | None = None,
        tile_size: int = 256,
        attribution: str | None = None,
        cog_tiler_url: str | None = None,
        *,
        options: RasterRenderOptions | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add a client-side WASM-tiled COG layer using ``cog-tiler-wasm``.

        Works completely serverless in desktop Jupyter, JupyterLite/Pyodide,
        and standalone HTML exports. Accepts a remote CORS-enabled COG URL,
        a local GeoTIFF/COG file path, or raw in-memory GeoTIFF/COG bytes
        (such as ``terrio.Raster.to_bytes(driver="COG", compress="DEFLATE")``).

        Args:
            source: Remote COG URL, local file path, or raw GeoTIFF/COG bytes.
            name: Layer ID. If None, derived from filename or auto-generated.
            bidx: 1-based band indices (1 band for colormap, 3 bands for RGB).
            colormap: Single-band colormap name (e.g., ``'viridis'``, ``'turbo'``,
                ``'magma'``, ``'plasma'``, ``'inferno'``, ``'cividis'``,
                ``'terrain'``, ``'blues'``, ``'greens'``, ``'reds'``,
                ``'rdylgn'``, ``'spectral'``, ``'gray'``).
            vmin: Low end of the rescale range.
            vmax: High end of the rescale range.
            rescale: ``[min, max]`` or per-band ``[[min, max], ...]``.
            nodata: Override NoData value for transparency.
            stretch: Transfer curve: ``'linear'``, ``'sqrt'``, or ``'log'``.
            gamma: Power-law gamma correction (1.0 = off).
            reversed: Sample the single-band colormap back-to-front.
            opacity: Layer opacity in ``[0, 1]``.
            visible: Initial layer visibility.
            fit_bounds: Whether to fit map view to the COG bounds on load.
            before_id: Optional MapLibre layer ID to insert before.
            tile_size: Tile size in pixels (default 256).
            attribution: Attribution text for the raster source.
            cog_tiler_url: Optional custom ESM URL for ``cog-tiler-wasm``.
            **kwargs: Additional options forwarded to JS.
        """
        import base64

        if options is not None:
            if bidx is None:
                bidx = options.indexes
            if colormap is None:
                colormap = options.colormap
            if vmin is None:
                vmin = options.vmin
            if vmax is None:
                vmax = options.vmax
            if rescale is None:
                rescale = options.rescale
            if nodata is None:
                nodata = options.nodata
            if stretch is None:
                stretch = options.stretch
            if gamma is None:
                gamma = options.gamma
            if before_id is None:
                before_id = options.before_id
            if cog_tiler_url is None:
                cog_tiler_url = options.cog_tiler_url

        reversed = (
            reversed
            if reversed is not None
            else (options.reversed if options is not None else False)
        )
        opacity = (
            opacity
            if opacity is not None
            else (options.opacity if options is not None else 1.0)
        )
        visible = (
            visible
            if visible is not None
            else (options.visible if options is not None else True)
        )
        fit_bounds = (
            fit_bounds
            if fit_bounds is not None
            else (options.fit_bounds if options is not None else True)
        )
        attribution = (
            attribution
            if attribution is not None
            else (options.attribution if options is not None else "")
        )

        is_base64 = False
        source_payload: str
        default_name: str | None = None

        if isinstance(source, (bytes, bytearray, memoryview)):
            raw_bytes = bytes(source)
            source_payload = base64.b64encode(raw_bytes).decode("ascii")
            is_base64 = True
        elif isinstance(source, Path) or (
            isinstance(source, str)
            and not source.startswith(("http://", "https://", "data:", "blob:"))
            and Path(source).exists()
        ):
            source_path = Path(source)
            default_name = source_path.stem
            source_payload = base64.b64encode(source_path.read_bytes()).decode("ascii")
            is_base64 = True
        else:
            source_payload = str(source)

        layer_id = name or default_name or self._next_id("cog-wasm")

        call_kwargs: dict[str, Any] = {
            "id": layer_id,
            "source": source_payload,
            "isBase64": is_base64,
            "opacity": opacity,
            "visible": visible,
            "fitBounds": fit_bounds,
            "tileSize": tile_size,
            "attribution": attribution,
            "reversed": reversed,
            **kwargs,
        }
        if bidx is not None:
            call_kwargs["bidx"] = list(bidx)
        if colormap is not None:
            call_kwargs["colormap"] = colormap
        if vmin is not None:
            call_kwargs["vmin"] = float(vmin)
        if vmax is not None:
            call_kwargs["vmax"] = float(vmax)
        if rescale is not None:
            call_kwargs["rescale"] = rescale
        if nodata is not None:
            call_kwargs["nodata"] = float(nodata)
        if stretch is not None:
            call_kwargs["stretch"] = stretch
        if gamma is not None:
            call_kwargs["gamma"] = float(gamma)
        if before_id is not None:
            call_kwargs["beforeId"] = before_id
        if cog_tiler_url is not None:
            call_kwargs["cogTilerUrl"] = cog_tiler_url

        self.call_js_method("addCogWasmLayer", **call_kwargs)

        layer_meta: dict[str, Any] = {
            "id": layer_id,
            "type": "raster",
            "backend": "cog-tiler-wasm",
        }
        if not is_base64:
            layer_meta["url"] = source_payload

        self._layers = {
            **self._layers,
            layer_id: layer_meta,
        }
        self._add_to_layer_dict(layer_id, "Raster")
        return self.layer(layer_id)

    def update_cog_wasm_layer(
        self,
        layer_id: str,
        bidx: list[int] | None = None,
        colormap: ColormapName | str | None = None,
        vmin: float | None = None,
        vmax: float | None = None,
        rescale: list[float] | list[list[float]] | None = None,
        nodata: float | None = None,
        stretch: str | None = None,
        gamma: float | None = None,
        reversed: bool | None = None,
        opacity: float | None = None,
    ) -> None:
        """Update render parameters on an existing WASM COG layer in place.

        Re-renders tiles client-side without re-uploading COG bytes.

        Args:
            layer_id: ID of the WASM COG layer to update.
            bidx: Updated 1-based band indices.
            colormap: Updated colormap name.
            vmin: Updated minimum rescale value.
            vmax: Updated maximum rescale value.
            rescale: Updated rescale range ``[min, max]`` or per-band list.
            nodata: Updated NoData value.
            stretch: Updated transfer curve (``'linear'``, ``'sqrt'``, ``'log'``).
            gamma: Updated gamma correction value.
            reversed: Whether to reverse the colormap.
            opacity: Updated layer opacity in ``[0, 1]``.
        """
        call_kwargs: dict[str, Any] = {"id": layer_id}
        if bidx is not None:
            call_kwargs["bidx"] = list(bidx)
        if colormap is not None:
            call_kwargs["colormap"] = colormap
        if vmin is not None:
            call_kwargs["vmin"] = float(vmin)
        if vmax is not None:
            call_kwargs["vmax"] = float(vmax)
        if rescale is not None:
            call_kwargs["rescale"] = rescale
        if nodata is not None:
            call_kwargs["nodata"] = float(nodata)
        if stretch is not None:
            call_kwargs["stretch"] = stretch
        if gamma is not None:
            call_kwargs["gamma"] = float(gamma)
        if reversed is not None:
            call_kwargs["reversed"] = reversed
        if opacity is not None:
            call_kwargs["opacity"] = float(opacity)

        self.call_js_method("updateCogWasmLayer", **call_kwargs)

    def remove_cog_wasm_layer(self, layer_id: str) -> None:
        """Remove a client-side WASM COG layer.

        Args:
            layer_id: ID of the WASM COG layer to remove.
        """
        lid = str(layer_id)
        if lid in self._layers:
            layers = dict(self._layers)
            del layers[lid]
            self._layers = layers
        self._remove_from_layer_dict(lid)
        self.call_js_method("removeCogWasmLayer", lid)

    def query_cog_wasm_point(
        self,
        layer_id: str,
        lng: float,
        lat: float,
        bidx: list[int] | None = None,
    ) -> None:
        """Query band value(s) at a WGS84 coordinate on a WASM COG layer.

        The result is delivered asynchronously via the ``'cog_wasm_point'``
        map event (listen with ``m.on_map_event('cog_wasm_point', handler)``).

        Args:
            layer_id: ID of the WASM COG layer to query.
            lng: Longitude in WGS84 degrees.
            lat: Latitude in WGS84 degrees.
            bidx: Optional 1-based band indices to sample.
        """
        call_kwargs: dict[str, Any] = {
            "id": layer_id,
            "lng": float(lng),
            "lat": float(lat),
        }
        if bidx is not None:
            call_kwargs["bidx"] = list(bidx)
        self.call_js_method("queryCogWasmPoint", **call_kwargs)

    async def get_visible_features_async(
        self,
        layers: list[str] | None = None,
        timeout: float = 15.0,
    ) -> dict[str, Any]:
        """Asynchronously retrieve all rendered features visible in the viewport."""
        result = await self._call_js_rpc_async(
            "rpcGetVisibleFeatures",
            layers=layers,
            timeout=timeout,
        )
        if isinstance(result, dict) and result.get("type") == "FeatureCollection":
            return result
        if isinstance(result, list):
            return {"type": "FeatureCollection", "features": result}
        raise RuntimeError(
            f"Unexpected RPC response from rpcGetVisibleFeatures: {result!r}"
        )

    async def to_geojson_async(
        self,
        layer_id: str,
        timeout: float = 15.0,
    ) -> dict[str, Any]:
        """Asynchronously retrieve a layer/source's GeoJSON FeatureCollection via RPC."""
        result = await self._call_js_rpc_async(
            "rpcGetLayerData",
            sourceId=str(layer_id),
            timeout=timeout,
        )
        if isinstance(result, dict) and result.get("type") == "FeatureCollection":
            return result
        raise RuntimeError(
            f"Unexpected RPC response from rpcGetLayerData for {layer_id!r}: {result!r}"
        )

    async def to_geopandas_async(
        self,
        layer_id: str,
        timeout: float = 15.0,
    ) -> Any:
        """Asynchronously retrieve a layer/source's features as a GeoDataFrame."""
        geojson = await self.to_geojson_async(layer_id, timeout=timeout)
        try:
            import geopandas as gpd

            return gpd.GeoDataFrame.from_features(geojson.get("features", []))
        except ImportError as exc:
            raise ImportError("geopandas is required for to_geopandas_async()") from exc

    async def query_cog_wasm_point_async(
        self,
        layer_id: str,
        lng: float,
        lat: float,
        bidx: list[int] | None = None,
        timeout: float = 15.0,
    ) -> dict[str, Any] | None:
        """Asynchronously sample band value(s) at ``(lng, lat)`` on a WASM COG layer."""
        rpc_kwargs: dict[str, Any] = {
            "id": str(layer_id),
            "lng": float(lng),
            "lat": float(lat),
        }
        if bidx is not None:
            rpc_kwargs["bidx"] = list(bidx)
        result = await self._call_js_rpc_async(
            "rpcQueryCogWasmPoint", timeout=timeout, **rpc_kwargs
        )
        return result if isinstance(result, dict) else None

    def remove_cog_layer(self, layer_id: str) -> None:
        """Remove a COG layer.

        Args:
            layer_id: Layer identifier to remove.
        """
        self._remove_layer_internal(layer_id, "removeCOGLayer")

    # -------------------------------------------------------------------------
    # Zarr Layer (@carbonplan/zarr-layer)
    # -------------------------------------------------------------------------

    def add_zarr_layer(
        self,
        url: str,
        variable: str,
        name: str | None = None,
        colormap: ColormapName | str | list[str] | None = None,
        clim: tuple[float, float] | None = None,
        opacity: float = 1.0,
        selector: dict[str, Any] | None = None,
        minzoom: int = 0,
        maxzoom: int = 22,
        fill_value: float | None = None,
        spatial_dimensions: dict[str, str] | None = None,
        zarr_version: int | None = None,
        bounds: list[float] | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add a Zarr dataset layer for visualizing multidimensional array data.

        This method renders Zarr pyramid datasets directly in the browser using
        GPU-accelerated WebGL rendering via @carbonplan/zarr-layer.

        Args:
            url: URL to the Zarr store (pyramid format recommended).
            variable: Variable name in the Zarr dataset to visualize.
            name: Layer ID. If None, auto-generated.
            colormap: List of hex color strings for visualization.
                Example: ['#0000ff', '#ffff00', '#ff0000'] (blue-yellow-red).
                Default: ['#000000', '#ffffff'] (black to white).
            clim: Color range as (min, max) tuple.
                Default: (0, 100).
            opacity: Layer opacity (0-1).
            selector: Dimension selector for multi-dimensional data.
                Example: {"month": 4} to select 4th month.
            minzoom: Minimum zoom level for rendering.
            maxzoom: Maximum zoom level for rendering.
            fill_value: No-data value (auto-detected from metadata if not set).
            spatial_dimensions: Custom spatial dimension names.
                Example: {"lat": "y", "lon": "x"} for non-standard names.
            zarr_version: Zarr format version (2 or 3). Auto-detected if not set.
            bounds: Explicit spatial bounds [xMin, yMin, xMax, yMax].
                Units depend on CRS: degrees for EPSG:4326, meters for EPSG:3857.
            **kwargs: Additional ZarrLayer props.

        Example:
            >>> from anymap_ts import Map
            >>> m = Map()
            >>> m.add_zarr_layer(
            ...     "https://example.com/climate.zarr",
            ...     variable="temperature",
            ...     clim=(270, 310),
            ...     colormap=['#0000ff', '#ffff00', '#ff0000'],
            ...     selector={"month": 7}
            ... )
        """
        layer_id = name or self._next_id("zarr")
        resolved_colormap = normalize_colormap_colors(colormap)

        self.call_js_method(
            "addZarrLayer",
            id=layer_id,
            source=url,
            variable=variable,
            colormap=resolved_colormap,
            clim=list(clim) if clim else [0, 100],
            opacity=opacity,
            selector=selector or {},
            minzoom=minzoom,
            maxzoom=maxzoom,
            fillValue=fill_value,
            spatialDimensions=spatial_dimensions,
            zarrVersion=zarr_version,
            bounds=bounds,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "zarr",
                "url": url,
                "variable": variable,
            },
        }
        self._add_to_layer_dict(layer_id, "Raster")
        return self.layer(layer_id)

    def remove_zarr_layer(self, layer_id: str) -> None:
        """Remove a Zarr layer.

        Args:
            layer_id: Layer identifier to remove.
        """
        self._remove_layer_internal(str(layer_id), "removeZarrLayer")

    def update_zarr_layer(
        self,
        layer_id: str,
        selector: dict[str, Any] | None = None,
        clim: tuple[float, float] | None = None,
        colormap: list[str] | None = None,
        opacity: float | None = None,
    ) -> None:
        """Update a Zarr layer's properties dynamically.

        Args:
            layer_id: Layer identifier.
            selector: New dimension selector.
            clim: New color range.
            colormap: New colormap.
            opacity: New opacity value (0-1).
        """
        update_kwargs: dict[str, Any] = {"id": layer_id}
        if selector is not None:
            update_kwargs["selector"] = selector
        if clim is not None:
            update_kwargs["clim"] = list(clim)
        if colormap is not None:
            update_kwargs["colormap"] = colormap
        if opacity is not None:
            update_kwargs["opacity"] = opacity
        self.call_js_method("updateZarrLayer", **update_kwargs)

    # -------------------------------------------------------------------------
    # PMTiles Layer
    # -------------------------------------------------------------------------

    def add_pmtiles_layer(
        self,
        url: str,
        layer_id: str | None = None,
        style: dict[str, Any] | None = None,
        opacity: float = 1.0,
        visible: bool = True,
        fit_bounds: bool = False,
        source_type: str = "vector",
        prefix: str = "PMTiles",
        popup: bool | list[str] | str | None = None,
        *,
        name: str | None = None,
        before_id: str | None = None,
        filter: list | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add a PMTiles layer for efficient vector or raster tile serving.

        PMTiles is a single-file archive format for pyramids of map tiles.
        It enables efficient web-native map serving without requiring a
        separate tile server infrastructure.

        When no style is provided for vector PMTiles, the method automatically
        discovers all source layers from the PMTiles metadata and renders each
        one with a distinct color. Geometry types from the metadata determine
        the layer type: Polygon becomes fill, LineString becomes line, and
        Point becomes circle. For text labels and icons, use the symbol layer
        type with layout properties like text-field and icon-image. This is
        similar to what https://pmtiles.io/ provides for visualizing PMTiles
        files.

        Args:
            url: URL to the PMTiles file (e.g., "https://example.com/data.pmtiles").
            layer_id: Layer identifier. If None, auto-generated.
            style: Layer style configuration for vector tiles. If None and
                source_type is "vector", auto-discovers all source layers and
                assigns distinct colors. For explicit styling, can include:
                - type: Layer type ('fill', 'line', 'circle', 'symbol')
                - source-layer: Source layer name from vector tiles
                - paint properties (e.g., 'fill-color', 'line-width')
                - filter: MapLibre filter expression
                Example: {"type": "line", "source-layer": "roads",
                    "line-color": "#ff0000",
                    "filter": ["==", ["get", "type"], "highway"]}
            opacity: Layer opacity (0-1).
            visible: Whether layer is initially visible.
            fit_bounds: Whether to fit map to layer bounds after loading.
            source_type: Source type - "vector" or "raster".
            prefix: Prefix for auto-discovered layer names in the layer
                control. Defaults to "PMTiles".
            popup: Configure popups on click for the layer(s). Accepts:
                - "all" or True: show all feature properties in a table.
                - List of property names: show only those properties.
                - str: HTML template with {property_name} placeholders.
                - None: no popup (default).
            filter: A MapLibre filter expression to apply to the layer.
                Uses MapLibre expression syntax, e.g.,
                ["==", ["get", "category"], "walking"]. Can also be provided
                inside the style dict. Defaults to None.
            **kwargs: Additional layer options.

        Example:
            >>> from anymap_ts import Map
            >>> m = Map()
            >>> # Auto-discover with popups showing all properties
            >>> m.add_pmtiles_layer(
            ...     url="https://example.com/data.pmtiles",
            ...     fit_bounds=True,
            ...     popup="all",
            ... )
            >>> # Popup with specific properties
            >>> m.add_pmtiles_layer(
            ...     url="https://example.com/buildings.pmtiles",
            ...     style={"type": "fill", "source-layer": "building",
            ...         "fill-color": "#ff6b6b"},
            ...     popup=["name", "height"],
            ... )
            >>> # Popup with HTML template
            >>> m.add_pmtiles_layer(
            ...     url="https://example.com/buildings.pmtiles",
            ...     style={"type": "fill", "source-layer": "building",
            ...         "fill-color": "#ff6b6b"},
            ...     popup="<h3>{name}</h3><p>Height: {height}m</p>",
            ... )
            >>> # Filter by a property value
            >>> m.add_pmtiles_layer(
            ...     url="https://example.com/activities.pmtiles",
            ...     style={"type": "line", "source-layer": "tracks",
            ...         "line-color": ["get", "color"]},
            ...     filter=["==", ["get", "category"], "walking"],
            ... )
        """
        resolved_pm_id = _resolve_id_alias(name, layer_id)
        layer_id = resolved_pm_id or self._next_id("pmtiles")

        # Normalize popup config to pass to JS
        popup_config: dict[str, Any] | None = None
        if popup is True or popup == "all":
            popup_config = {"enabled": True}
        elif isinstance(popup, list):
            popup_config = {"enabled": True, "properties": popup}
        elif isinstance(popup, str):
            popup_config = {"enabled": True, "template": popup}

        # Allow filter in both the style dict and the filter parameter;
        # the explicit parameter takes precedence.
        effective_style = dict(style) if style else {}
        if filter is not None:
            if not effective_style:
                raise ValueError(
                    "The 'filter' parameter requires a non-empty 'style' dict "
                    "(including required fields such as 'source-layer')."
                )
            effective_style["filter"] = filter

        pm_kwargs: dict[str, Any] = dict(
            url=url,
            id=layer_id,
            style=effective_style,
            opacity=opacity,
            visible=visible,
            fitBounds=fit_bounds,
            sourceType=source_type,
            prefix=prefix,
            popup=popup_config,
            name=layer_id,
            **kwargs,
        )
        if before_id is not None and "beforeId" not in pm_kwargs:
            pm_kwargs["beforeId"] = str(before_id)
        self.call_js_method("addPMTilesLayer", **pm_kwargs)

        # Listen for auto-discovered styles from JS
        if style is None and source_type == "vector":

            def _on_discovered(data: dict[str, Any]) -> None:
                discovered_id = data.get("layerId", layer_id)
                self._pmtiles_styles[discovered_id] = data.get("subLayers", [])

            self.on_map_event("pmtiles_layers_discovered", _on_discovered)

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "pmtiles",
                "url": url,
                "source_type": source_type,
            },
        }
        category = "Vector" if source_type == "vector" else "Raster"
        self._add_to_layer_dict(layer_id, category)
        return self.layer(layer_id)

    @property
    def pmtiles_styles(self) -> dict[str, list[dict[str, Any]]]:
        """Get auto-discovered PMTiles layer styles.

        Returns a dict keyed by layer_id, where each value is a list of
        sub-layer dicts containing: id, sourceLayer, geometryType, color,
        type, and paint.

        Returns:
            Dict mapping layer IDs to lists of sub-layer style dicts.

        Example:
            >>> m.add_pmtiles_layer(url="https://example.com/data.pmtiles")
            >>> # After the layer loads, styles are available:
            >>> m.pmtiles_styles
            {'pmtiles-0': [
                {'id': 'building', 'sourceLayer': 'building',
                 'geometryType': 'Polygon', 'color': '#e6194b',
                 'type': 'fill',
                 'paint': {'fill-color': '#e6194b', 'fill-opacity': 0.6}},
                ...
            ]}
        """
        return dict(self._pmtiles_styles)

    def remove_pmtiles_layer(self, layer_id: str) -> None:
        """Remove a PMTiles layer.

        Args:
            layer_id: Layer identifier to remove.
        """
        lid = str(layer_id)
        self._remove_layer_internal(lid, "removePMTilesLayer")
        self._pmtiles_styles.pop(lid, None)

    # -------------------------------------------------------------------------
    # maplibre-gl-components UI Controls
    # -------------------------------------------------------------------------

    def add_control_grid(
        self,
        position: ControlPosition = "top-right",
        default_controls: list[str] | None = None,
        exclude: list[str] | None = None,
        rows: int | None = None,
        columns: int | None = None,
        collapsed: bool | None = None,
        collapsible: bool | None = None,
        title: str | None = None,
        show_row_column_controls: bool | None = None,
        gap: int | None = None,
        basemap_style_url: str | None = None,
        exclude_layers: list[str] | None = None,
        bookmark_options: dict[str, Any] | None = None,
        *,
        options: ControlGridOptions | None = None,
        **kwargs,
    ) -> None:
        """Add a ControlGrid with all default tools or a custom subset.

        The ControlGrid provides a collapsible toolbar with up to 26 built-in
        controls (search, basemap, terrain, measure, draw, etc.) in a
        configurable grid layout.

        Args:
            position: Control position ('top-left', 'top-right', 'bottom-left',
                'bottom-right').
            default_controls: Explicit list of control names to include. If None,
                all 26 default controls are used (minus any in ``exclude``).
                Valid names: 'globe', 'fullscreen', 'north', 'terrain', 'search',
                'viewState', 'inspect', 'vectorDataset', 'basemap', 'measure',
                'geoEditor', 'bookmark', 'print', 'minimap', 'swipe',
                'streetView', 'addVector', 'cogLayer', 'zarrLayer',
                'pmtilesLayer', 'stacLayer', 'stacSearch', 'planetaryComputer',
                'gaussianSplat', 'lidar', 'usgsLidar'.
            exclude: Controls to remove from the default set. Ignored when
                ``default_controls`` is provided.
            rows: Number of grid rows (auto-calculated if None).
            columns: Number of grid columns (auto-calculated if None).
            collapsed: Whether the grid starts collapsed. Default True.
            collapsible: Whether the grid can be collapsed. Default True.
            title: Optional header title for the grid.
            show_row_column_controls: Show row/column input fields. Default True.
            gap: Gap between grid cells in pixels. Default 2.
            basemap_style_url: Basemap style URL for SwipeControl layer grouping.
                If None, the current map style is used automatically.
            exclude_layers: Layer ID patterns to exclude from SwipeControl
                (e.g., 'measure-*', 'gl-draw-*'). If None, sensible defaults
                are applied.
            bookmark_options: Options for the bookmark control, such as
                preloaded bookmarks. Keys use camelCase to match the JS API.
                Example: ``{"bookmarks": [{"id": "nyc", "name": "New York",
                "lng": -74.006, "lat": 40.7128, "zoom": 12, "pitch": 0,
                "bearing": 0, "createdAt": 0}]}``.
            **kwargs: Additional ControlGrid options.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> m = MapLibreMap()
            >>> m.add_control_grid()  # All 26 controls
            >>> # Or with customization:
            >>> m.add_control_grid(
            ...     exclude=["minimap", "streetView"],
            ...     collapsed=True,
            ... )
        """
        if options is not None:
            if default_controls is None:
                default_controls = options.default_controls
            if exclude is None:
                exclude = options.exclude
            if rows is None:
                rows = options.rows
            if columns is None:
                columns = options.columns
            if basemap_style_url is None:
                basemap_style_url = options.basemap_style_url
            if exclude_layers is None:
                exclude_layers = options.exclude_layers
            if bookmark_options is None:
                bookmark_options = options.bookmark_options

        collapsed = (
            collapsed
            if collapsed is not None
            else (options.collapsed if options is not None else True)
        )
        collapsible = (
            collapsible
            if collapsible is not None
            else (options.collapsible if options is not None else True)
        )
        title = (
            title
            if title is not None
            else (options.title if options is not None else "")
        )
        show_row_column_controls = (
            show_row_column_controls
            if show_row_column_controls is not None
            else (options.show_row_column_controls if options is not None else True)
        )
        gap = gap if gap is not None else (options.gap if options is not None else 2)

        js_kwargs: dict[str, Any] = {
            "position": position,
            "collapsed": collapsed,
            "collapsible": collapsible,
            "showRowColumnControls": show_row_column_controls,
            "gap": gap,
            **kwargs,
        }
        if default_controls is not None:
            js_kwargs["defaultControls"] = default_controls
        if exclude is not None:
            js_kwargs["exclude"] = exclude
        if rows is not None:
            js_kwargs["rows"] = rows
        if columns is not None:
            js_kwargs["columns"] = columns
        if title:
            js_kwargs["title"] = title
        if basemap_style_url is not None:
            js_kwargs["basemapStyleUrl"] = basemap_style_url
        if exclude_layers is not None:
            js_kwargs["excludeLayers"] = exclude_layers
        if bookmark_options is not None:
            js_kwargs["bookmarkOptions"] = bookmark_options

        self.call_js_method("addControlGrid", **js_kwargs)
        # Save full config for HTML export
        control_config: dict[str, Any] = {
            "position": position,
            "collapsed": collapsed,
            "collapsible": collapsible,
        }
        if default_controls is not None:
            control_config["defaultControls"] = default_controls
        if exclude is not None:
            control_config["exclude"] = exclude
        if rows is not None:
            control_config["rows"] = rows
        if columns is not None:
            control_config["columns"] = columns
        if title:
            control_config["title"] = title
        if basemap_style_url is not None:
            control_config["basemapStyleUrl"] = basemap_style_url
        if exclude_layers is not None:
            control_config["excludeLayers"] = exclude_layers
        if bookmark_options is not None:
            control_config["bookmarkOptions"] = bookmark_options
        self._controls = {
            **self._controls,
            "control-grid": control_config,
        }

    # -------------------------------------------------------------------------
    # Colorbar
    # -------------------------------------------------------------------------

    def update_colorbar(self, colorbar_id: str | None = None, **kwargs) -> None:
        """Update an existing colorbar's properties.

        Args:
            colorbar_id: Colorbar identifier to update. If None, updates
                the first colorbar found.
            **kwargs: Properties to update (colormap, vmin, vmax, label,
                units, orientation, bar_thickness, bar_length, ticks, opacity).
        """
        if colorbar_id is None:
            cbar_keys = [
                k
                for k, v in self._controls.items()
                if (isinstance(v, dict) and v.get("type") == "colorbar")
                or k.startswith("colorbar")
            ]
            if not cbar_keys:
                raise ValueError("No colorbar found to update")
            colorbar_id = cbar_keys[0]

        if colorbar_id not in self._controls:
            raise ValueError(f"Colorbar '{colorbar_id}' not found")

        js_kwargs: dict[str, Any] = {"colorbarId": colorbar_id}
        key_map = {
            "bar_thickness": "barThickness",
            "bar_length": "barLength",
        }
        for key, value in kwargs.items():
            js_key = key_map.get(key, key)
            js_kwargs[js_key] = value

        self.call_js_method("updateColorbar", **js_kwargs)

        config = dict(self._controls[colorbar_id])
        for key, value in kwargs.items():
            config[key] = value
        # Reassign so traitlets syncs the change.
        self._controls = {**self._controls, colorbar_id: config}

    # -------------------------------------------------------------------------
    # GeoPhoto Control (Street-level imagery viewer)
    # -------------------------------------------------------------------------

    def add_geophoto_control(
        self,
        position: ControlPosition = "top-right",
        collapsed: bool = True,
        title: str = "GeoPhoto",
        panel_width: int = 360,
        max_height: int = 500,
        show_path: bool = True,
        show_path_direction_arrows: bool = False,
        path_direction_arrow_spacing: int = 48,
        path_direction_arrow_size: int = 11,
        path_direction_arrow_color: str | None = None,
        preload_url: str | None = None,
        fit_bounds_on_load: bool = True,
        fit_bounds_padding: int = 50,
        show_objects: bool = True,
        path_color: str = "#4a90d9",
        point_color: str = "#4a90d9",
        selected_point_color: str = "#f97316",
        **kwargs,
    ) -> GeoPhotoControlHandle:
        """Add a GeoPhoto control for visualizing geo-tagged photos and trajectories.

        The GeoPhoto control provides a UI panel for loading and viewing
        street-level imagery with camera trajectories, supporting local
        folders, ZIP files, and remote URLs.

        Args:
            position: Control position ('top-left', 'top-right',
                'bottom-left', 'bottom-right').
            collapsed: Whether the panel starts collapsed.
            title: Title displayed in the panel header.
            panel_width: Width of the panel in pixels.
            max_height: Maximum height of the panel in pixels.
            show_path: Show line connecting camera positions.
            show_path_direction_arrows: Show directional arrows along the path.
            path_direction_arrow_spacing: Spacing between arrows in pixels.
            path_direction_arrow_size: Arrow icon size in pixels.
            path_direction_arrow_color: Arrow color (defaults to path_color).
            preload_url: ZIP dataset URL to auto-load when the control is added.
            fit_bounds_on_load: Auto-fit map to data bounds when loaded.
            fit_bounds_padding: Padding in pixels for fitBounds.
            show_objects: Show detected objects layer.
            path_color: Path line color.
            point_color: Camera point fill color.
            selected_point_color: Selected camera point color.
            **kwargs: Additional GeoPhotoControl options.
        """
        self._validate_position(position)

        js_kwargs = dict(
            position=position,
            collapsed=collapsed,
            title=title,
            panelWidth=panel_width,
            maxHeight=max_height,
            showPath=show_path,
            showPathDirectionArrows=show_path_direction_arrows,
            pathDirectionArrowSpacing=path_direction_arrow_spacing,
            pathDirectionArrowSize=path_direction_arrow_size,
            fitBoundsOnLoad=fit_bounds_on_load,
            fitBoundsPadding=fit_bounds_padding,
            showObjects=show_objects,
            pathColor=path_color,
            pointColor=point_color,
            selectedPointColor=selected_point_color,
        )
        if path_direction_arrow_color is not None:
            js_kwargs["pathDirectionArrowColor"] = path_direction_arrow_color
        if preload_url is not None:
            js_kwargs["preloadUrl"] = preload_url

        self.call_js_method("addGeoPhotoControl", **js_kwargs, **kwargs)
        self._controls = {
            **self._controls,
            "geophoto-control": {
                "type": "geophoto-control",
                "position": position,
                "collapsed": collapsed,
            },
        }
        return self.geophoto

    def remove_geophoto_control(self) -> None:
        """Remove the GeoPhoto control from the map."""
        self.call_js_method("removeGeoPhotoControl")
        if "geophoto-control" in self._controls:
            controls = dict(self._controls)
            del controls["geophoto-control"]
            self._controls = controls

    def load_geophoto_zip(self, url: str) -> None:
        """Load GeoPhoto data from a ZIP file URL.

        The ZIP file should contain trajectory.geojson (required),
        trajectory.json (optional), objects.geojson (optional),
        and image files.

        Args:
            url: URL to a ZIP file containing GeoPhoto data.
                The server must allow CORS requests.
        """
        self.call_js_method("loadGeoPhotoZip", url=url)

    def load_geophoto_urls(
        self,
        trajectory_geojson_url: str,
        trajectory_json_url: str | None = None,
        objects_url: str | None = None,
        image_base_path: str | None = None,
    ) -> None:
        """Load GeoPhoto data from individual URLs.

        Args:
            trajectory_geojson_url: URL to trajectory.geojson file (required).
            trajectory_json_url: URL to trajectory.json metadata file.
            objects_url: URL to objects.geojson file with detected objects.
            image_base_path: Base URL path for resolving image filenames.
        """
        js_kwargs: dict[str, str] = {"trajectoryGeojsonUrl": trajectory_geojson_url}
        if trajectory_json_url is not None:
            js_kwargs["trajectoryJsonUrl"] = trajectory_json_url
        if objects_url is not None:
            js_kwargs["objectsUrl"] = objects_url
        if image_base_path is not None:
            js_kwargs["imageBasePath"] = image_base_path
        self.call_js_method("loadGeoPhotoUrls", **js_kwargs)

    def geophoto_select_camera(self, index: int) -> None:
        """Select a specific camera by index in the GeoPhoto viewer.

        Args:
            index: Zero-based camera index.
        """
        self.call_js_method("geoPhotoSelectCamera", index=index)

    def geophoto_next_camera(self) -> None:
        """Navigate to the next camera in the GeoPhoto viewer."""
        self.call_js_method("geoPhotoNextCamera")

    def geophoto_prev_camera(self) -> None:
        """Navigate to the previous camera in the GeoPhoto viewer."""
        self.call_js_method("geoPhotoPrevCamera")

    def geophoto_play(self) -> None:
        """Start auto-playing through cameras in the GeoPhoto viewer."""
        self.call_js_method("geoPhotoPlay")

    def geophoto_stop(self) -> None:
        """Stop auto-playing in the GeoPhoto viewer."""
        self.call_js_method("geoPhotoStop")

    def geophoto_clear_data(self) -> None:
        """Clear all loaded data in the GeoPhoto viewer."""
        self.call_js_method("geoPhotoClearData")

    # -------------------------------------------------------------------------
    # FlatGeobuf Layer
    # -------------------------------------------------------------------------

    def add_flatgeobuf(
        self,
        url: str,
        name: str | None = None,
        layer_type: LayerType | None = None,
        paint: dict | None = None,
        fit_bounds: bool = True,
        **kwargs,
    ) -> LayerHandle:
        """Add a FlatGeobuf layer from a URL.

        Streams and renders cloud-native FlatGeobuf vector data directly
        in the browser without downloading the entire file.

        Args:
            url: URL to the FlatGeobuf file.
            name: Layer name. If None, auto-generated.
            layer_type: MapLibre layer type ('circle', 'line', 'fill').
                If None, inferred from geometry type.
            paint: MapLibre paint properties. If None, defaults are used.
            fit_bounds: Whether to fit map to data bounds.
            **kwargs: Additional layer options.

        Example:
            >>> m = Map()
            >>> m.add_flatgeobuf(
            ...     "https://flatgeobuf.org/test/data/UScounties.fgb",
            ...     name="counties",
            ...     paint={"fill-color": "#088", "fill-opacity": 0.5},
            ... )
        """
        layer_id = name or self._next_id("flatgeobuf")

        self.call_js_method(
            "addFlatGeobuf",
            url=url,
            name=layer_id,
            layerType=layer_type,
            paint=paint,
            fitBounds=fit_bounds,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "flatgeobuf",
                "url": url,
            },
        }
        self._add_to_layer_dict(layer_id, "Vector")
        return self.layer(layer_id)

    def remove_flatgeobuf(self, name: str) -> None:
        """Remove a FlatGeobuf layer from the map.

        Args:
            name: The layer identifier to remove.
        """
        lid = str(name)
        if lid in self._layers:
            layers = dict(self._layers)
            del layers[lid]
            self._layers = layers
        self._remove_from_layer_dict(lid)
        self.call_js_method("removeFlatGeobuf", name=lid)

    # -------------------------------------------------------------------------
    # Layer Management
    # -------------------------------------------------------------------------

    def add_layer(
        self,
        layer_id: str,
        layer_type: LayerType,
        source: str | dict,
        paint: dict | None = None,
        layout: dict | None = None,
        before_id: str | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add a generic layer to the map.

        Args:
            layer_id: Unique layer identifier
            layer_type: MapLibre layer type
            source: Source ID or source configuration dict
            paint: Paint properties
            layout: Layout properties
            before_id: ID of layer to insert before
            **kwargs: Additional layer options
        """
        layer_config = {
            "id": layer_id,
            "type": layer_type,
            "paint": paint or {},
            "layout": layout or {},
            **kwargs,
        }

        if isinstance(source, str):
            layer_config["source"] = source
        else:
            source_id = f"{layer_id}-source"
            self._sources = {**self._sources, source_id: source}
            self.call_js_method("addSource", source_id, **source)
            layer_config["source"] = source_id

        self._layers = {**self._layers, layer_id: layer_config}
        self.call_js_method("addLayer", beforeId=before_id, **layer_config)
        # Determine category based on layer type
        resolved_type = layer_config.get("type", "")
        if resolved_type == "raster":
            self._add_to_layer_dict(layer_id, "Raster")
        else:
            self._add_to_layer_dict(layer_id, "Vector")
        return self.layer(layer_id)

    # -------------------------------------------------------------------------
    # Terrain and Image Overlay Methods
    # -------------------------------------------------------------------------

    def add_3d_terrain(
        self,
        source: str = "terrarium",
        exaggeration: float = 1.0,
        **kwargs,
    ) -> None:
        """Enable 3D terrain visualization.

        MapLibre GL JS supports 3D terrain rendering using elevation data
        from various terrain tile sources.

        Args:
            source: Terrain source - 'terrarium' (AWS terrain tiles) or
                'mapbox' (requires Mapbox token) or custom terrain URL.
            exaggeration: Vertical exaggeration factor. Default 1.0.
            **kwargs: Additional terrain options.

        Example:
            >>> from anymap_ts import Map
            >>> m = Map(center=[-122.4, 37.8], zoom=12, pitch=60)
            >>> m.add_3d_terrain(exaggeration=1.5)
        """
        # Define terrain sources
        terrain_sources = {
            "terrarium": {
                "url": "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png",
                "encoding": "terrarium",
            },
            "mapbox": {
                "url": "mapbox://mapbox.mapbox-terrain-dem-v1",
                "encoding": "mapbox",
            },
        }

        if source in terrain_sources:
            terrain_config = terrain_sources[source]
        else:
            # Assume it's a custom URL
            terrain_config = {"url": source, "encoding": "terrarium"}

        self.call_js_method(
            "addTerrain",
            source=terrain_config,
            exaggeration=exaggeration,
            **kwargs,
        )

    def add_image_layer(
        self,
        url: str,
        coordinates: list[list[float]] | None = None,
        name: str | None = None,
        opacity: float = 1.0,
        *,
        bounds: list[float] | tuple[float, float, float, float] | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add a georeferenced image overlay.

        Overlays an image on the map at specified geographic coordinates.

        Args:
            url: URL to the image file.
            coordinates: Four corner coordinates as [[lng, lat], ...] in order:
                top-left, top-right, bottom-right, bottom-left.
            name: Layer identifier. If None, auto-generated.
            opacity: Layer opacity (0-1).
            **kwargs: Additional layer options.

        Example:
            >>> from anymap_ts import Map
            >>> m = Map()
            >>> m.add_image_layer(
            ...     url="https://example.com/overlay.png",
            ...     coordinates=[
            ...         [-80.425, 46.437],  # top-left
            ...         [-71.516, 46.437],  # top-right
            ...         [-71.516, 37.936],  # bottom-right
            ...         [-80.425, 37.936],  # bottom-left
            ...     ]
            ... )
        """
        self._validate_opacity(opacity)
        layer_id = name or self._next_id("image")

        if coordinates is not None and bounds is not None:
            raise ValueError("Provide either 'coordinates' or 'bounds', not both")
        if coordinates is None:
            if bounds is None:
                raise ValueError("Either 'coordinates' or 'bounds' must be provided")
            norm = _normalize_bounds(bounds)
            if len(norm) != 4:
                raise ValueError("bounds must be [west, south, east, north]")
            west, south, east, north = (float(v) for v in norm)
            coordinates = [
                [west, north],
                [east, north],
                [east, south],
                [west, south],
            ]

        if len(coordinates) != 4:
            raise ValueError(
                "coordinates must have exactly 4 corner points "
                "[top-left, top-right, bottom-right, bottom-left]"
            )

        self.call_js_method(
            "addImageLayer",
            id=layer_id,
            url=url,
            coordinates=coordinates,
            opacity=opacity,
            **kwargs,
        )

        lngs = [pt[0] for pt in coordinates]
        lats = [pt[1] for pt in coordinates]
        img_bounds = [min(lngs), min(lats), max(lngs), max(lats)]
        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "image",
                "url": url,
                "coordinates": coordinates,
                "bounds": img_bounds,
            },
        }
        self._add_to_layer_dict(layer_id, "Raster")
        return self.layer(layer_id)

    # -------------------------------------------------------------------------
    # Controls
    # -------------------------------------------------------------------------

    def add_geoagent_control(
        self,
        position: ControlPosition = "top-right",
        collapsed: bool = True,
        title: str = "GeoAgent",
        panel_width: int = 390,
        panel_min_width: int = 320,
        panel_max_width: int = 720,
        default_provider: str = "openai-responses",
        default_model: str | dict[str, str] | None = None,
        storage_prefix: str = "geoagent.maplibre",
        allow_code_execution_default: bool = True,
        allow_destructive_tools_default: bool = True,
        show_permission_toggles: bool = False,
        api_keys: dict[str, str] | None = None,
        use_env_api_keys: bool = True,
        earth_engine: dict[str, Any] | None = None,
        basemaps: dict[str, Any] | None = None,
        class_name: str = "",
        **kwargs,
    ) -> None:
        """Add the maplibre-gl-geoagent AI assistant control.

        The control runs provider SDKs in the browser and lets users enter API
        keys in the panel. Model preferences and user-entered keys are stored
        in browser ``sessionStorage`` using ``storage_prefix``.

        Args:
            position: Control position ('top-left', 'top-right', 'bottom-left',
                or 'bottom-right').
            collapsed: Whether the panel starts collapsed.
            title: Panel title and control button label.
            panel_width: Initial floating panel width in pixels.
            panel_min_width: Minimum resizable panel width in pixels.
            panel_max_width: Maximum resizable panel width in pixels.
            default_provider: Initial provider. Supported values include
                'openai-responses', 'openai-chat', 'anthropic', 'google',
                and 'bedrock'.
            default_model: Default model for all providers, or a provider to
                model mapping.
            storage_prefix: Prefix for browser sessionStorage keys.
            allow_code_execution_default: Whether the MapLibre JavaScript tool
                starts enabled.
            allow_destructive_tools_default: Whether layer removal tools start
                enabled.
            show_permission_toggles: Whether to show permission toggles.
            api_keys: Optional provider API keys to prefill in the browser
                control. Keys use provider IDs such as ``openai-responses``,
                ``openai-chat``, ``anthropic``, ``google``, and ``bedrock``.
            use_env_api_keys: Whether to prefill provider API keys from
                environment variables. Recognized variables include
                ``OPENAI_API_KEY``, ``ANTHROPIC_API_KEY``, ``GEMINI_API_KEY``,
                ``GOOGLE_API_KEY``, ``GOOGLE_GENERATIVE_AI_API_KEY``,
                ``AWS_BEARER_TOKEN_BEDROCK``, ``BEDROCK_API_KEY``, and
                ``AWS_BEDROCK_API_KEY``. These values are passed to the
                browser runtime, but they and any Earth Engine access token
                are left out of ``to_html()`` exports.
            earth_engine: Optional Google Earth Engine tool configuration.
                If the Earth Engine Python API has already been initialized
                with ``ee.Initialize()``, a short-lived access token is passed
                to the browser control. Explicit ``accessToken`` values in this
                dictionary take precedence. Missing ``oauthClientId`` and
                ``projectId`` values are filled from ``GEE_OAUTH_CLIENT_ID`` and
                ``GEE_PROJECT_ID`` environment variables when available.
            basemaps: Optional basemap style registry exposed to the agent.
            class_name: Extra CSS class for the control container.
            **kwargs: Additional maplibre-gl-geoagent options, using camelCase.

        Example:
            >>> m = MapLibreMap()
            >>> m.add_geoagent_control(
            ...     position="top-left",
            ...     collapsed=False,
            ...     default_provider="openai-responses",
            ... )
        """
        self._validate_position(position)
        js_kwargs: dict[str, Any] = {
            "position": position,
            "collapsed": collapsed,
            "title": title,
            "panelWidth": panel_width,
            "panelMinWidth": panel_min_width,
            "panelMaxWidth": panel_max_width,
            "defaultProvider": default_provider,
            "storagePrefix": storage_prefix,
            "allowCodeExecutionDefault": allow_code_execution_default,
            "allowDestructiveToolsDefault": allow_destructive_tools_default,
            "showPermissionToggles": show_permission_toggles,
            **kwargs,
        }
        if default_model is not None:
            js_kwargs["defaultModel"] = default_model
        provider_api_keys: dict[str, str] = {}
        if use_env_api_keys:
            provider_api_keys.update(_get_geoagent_api_keys_from_env())
        explicit_api_keys = api_keys if api_keys is not None else kwargs.get("apiKeys")
        if isinstance(explicit_api_keys, dict):
            provider_api_keys.update(
                {
                    provider: key.strip()
                    for provider, key in explicit_api_keys.items()
                    if isinstance(provider, str)
                    if isinstance(key, str) and key.strip()
                }
            )
        if provider_api_keys:
            js_kwargs["apiKeys"] = provider_api_keys
        gee_oauth_client_id = os.environ.get("GEE_OAUTH_CLIENT_ID", "").strip()
        gee_project_id = os.environ.get("GEE_PROJECT_ID", "").strip()
        if earth_engine is not None or gee_oauth_client_id or gee_project_id:
            earth_engine_config = dict(earth_engine or {})
            if "accessToken" not in earth_engine_config:
                earth_engine_config = {
                    **_get_ee_access_token_config(),
                    **earth_engine_config,
                }
            if gee_oauth_client_id and "oauthClientId" not in earth_engine_config:
                earth_engine_config["oauthClientId"] = gee_oauth_client_id
            if gee_project_id and "projectId" not in earth_engine_config:
                earth_engine_config["projectId"] = gee_project_id
            js_kwargs["earthEngine"] = earth_engine_config
        if basemaps is not None:
            js_kwargs["basemaps"] = basemaps
        if class_name:
            js_kwargs["className"] = class_name

        self.call_js_method("addGeoAgentControl", **js_kwargs)
        # Store only the redacted config in the synced _controls trait so
        # provider API keys and Earth Engine tokens are never persisted into
        # saved notebook widget state; live delivery goes over custom messages.
        self._controls = {
            **self._controls,
            "geoagent-control": _redact_geoagent_config(js_kwargs),
        }

    def remove_geoagent_control(self) -> None:
        """Remove the GeoAgent control."""
        self.call_js_method("removeGeoAgentControl")
        if "geoagent-control" in self._controls:
            controls = dict(self._controls)
            del controls["geoagent-control"]
            self._controls = controls
        self._geoagent_state = {}

    def set_geoagent_state(self, **state: Any) -> None:
        """Update the GeoAgent control state from Python.

        Common state keys include ``collapsed``, ``panelWidth``,
        ``providerId``, ``modelId``, ``bedrockRegion``,
        ``allowCodeExecution``, and ``allowDestructiveTools``.
        """
        self.call_js_method("setGeoAgentState", **state)

    @property
    def geoagent_state(self) -> dict[str, Any]:
        """Latest GeoAgent state emitted by the browser control."""
        return dict(self._geoagent_state)

    def add_legend(
        self,
        title: str,
        labels: list[str],
        colors: list[str],
        position: ControlPosition = "bottom-right",
        opacity: float = 1.0,
        legend_id: str | None = None,
        *,
        name: str | None = None,
        **kwargs,
    ) -> None:
        """Add a floating legend control to the map.

        Creates a custom legend control with colored boxes and labels that
        floats over the map in the specified position.

        Args:
            title: Legend title text
            labels: List of label strings for each legend item
            colors: List of hex color strings (e.g., ['#ff0000', '#00ff00', '#0000ff'])
            position: Legend position ('top-left', 'top-right', 'bottom-left', 'bottom-right')
            opacity: Legend background opacity (0-1)
            legend_id: Custom legend identifier (auto-generated if None)
            **kwargs: Additional legend styling options

        Example:
            >>> from anymap_ts import Map
            >>> m = Map()
            >>> m.add_legend(
            ...     title="Land Cover",
            ...     labels=["Forest", "Water", "Urban"],
            ...     colors=["#228B22", "#0000FF", "#808080"],
            ...     position="top-left"
            ... )
        """
        if len(labels) != len(colors):
            raise ValueError("Number of labels must match number of colors")

        # Validate position
        self._validate_position(position)

        # Validate colors (basic hex color check)
        for i, color in enumerate(colors):
            if not isinstance(color, str) or not color.startswith("#"):
                raise ValueError(
                    f"Color at index {i} must be a hex color string (e.g., '#ff0000')"
                )

        resolved_legend_id = _resolve_id_alias(name, legend_id, alias_label="legend_id")
        legend_id = resolved_legend_id or self._next_id("legend")

        # Prepare legend data
        legend_items = []
        for label, color in zip(labels, colors):
            legend_items.append(
                {
                    "label": label,
                    "color": color,
                }
            )

        # Call JavaScript method to add legend
        self.call_js_method(
            "addLegend",
            id=legend_id,
            title=title,
            items=legend_items,
            position=position,
            opacity=opacity,
            **kwargs,
        )

        # Track legend control
        self._controls = {
            **self._controls,
            legend_id: {
                "type": "legend",
                "title": title,
                "labels": labels,
                "colors": colors,
                "position": position,
                "opacity": opacity,
            },
        }

    def update_legend(
        self,
        legend_id: str,
        title: str | None = None,
        labels: list[str] | None = None,
        colors: list[str] | None = None,
        opacity: float | None = None,
        **kwargs,
    ) -> None:
        """Update an existing legend's properties.

        Args:
            legend_id: Legend identifier to update
            title: New title (if provided)
            labels: New labels list (if provided)
            colors: New colors list (if provided)
            opacity: New opacity (if provided)
            **kwargs: Additional properties to update
        """
        if legend_id not in self._controls:
            raise ValueError(f"Legend '{legend_id}' not found")

        config = dict(self._controls[legend_id])

        if title is not None:
            config["title"] = title

        if labels is not None and colors is not None:
            if len(labels) != len(colors):
                raise ValueError("Number of labels must match number of colors")
            config["labels"] = labels
            config["colors"] = colors
        elif labels is not None or colors is not None:
            raise ValueError("Both labels and colors must be provided together")

        if opacity is not None:
            config["opacity"] = opacity

        config.update(kwargs)

        # The MapLibre frontend has no updateLegend handler; addLegend replaces
        # a legend with the same id, so re-send the merged configuration.
        js_kwargs = {
            k: v for k, v in config.items() if k not in ("type", "labels", "colors")
        }
        js_kwargs["items"] = [
            {"label": label, "color": color}
            for label, color in zip(
                config.get("labels") or [], config.get("colors") or []
            )
        ]
        self.call_js_method("addLegend", id=legend_id, **js_kwargs)

        # Reassign so traitlets syncs the change.
        self._controls = {**self._controls, legend_id: config}

    # -------------------------------------------------------------------------
    # Drawing
    # -------------------------------------------------------------------------

    def add_draw_control(
        self,
        position: ControlPosition = "top-right",
        draw_modes: list[str] | None = None,
        edit_modes: list[str] | None = None,
        collapsed: bool = False,
        **kwargs,
    ) -> None:
        """Add a drawing control using maplibre-gl-geo-editor.

        Args:
            position: Control position
            draw_modes: Drawing modes to enable (e.g., ['polygon', 'line', 'marker'])
            edit_modes: Edit modes to enable (e.g., ['select', 'drag', 'delete'])
            collapsed: Whether control starts collapsed
            **kwargs: Additional geo-editor options
        """
        if draw_modes is None:
            draw_modes = ["polygon", "line", "rectangle", "circle", "marker"]
        if edit_modes is None:
            edit_modes = [
                "select",
                "drag",
                "change",
                "rotate",
                "cut",
                "delete",
                "scale",
                "copy",
                "split",
                "union",
                "difference",
                "simplify",
                "lasso",
            ]

        self.call_js_method(
            "addDrawControl",
            position=position,
            drawModes=draw_modes,
            editModes=edit_modes,
            collapsed=collapsed,
            **kwargs,
        )
        self._controls = {
            **self._controls,
            "draw-control": {
                "position": position,
                "drawModes": draw_modes,
                "editModes": edit_modes,
                "collapsed": collapsed,
            },
        }

    def _fetch_draw_data_blocking(self) -> dict:
        """Internal blocking helper to request draw data from the frontend."""
        self._call_js_method_ephemeral("getDrawData")
        # Small delay to allow JS to update the trait
        import time

        time.sleep(0.1)
        return self._draw_data or {"type": "FeatureCollection", "features": []}

    def get_draw_data(self) -> dict:
        """Get the current drawn features as GeoJSON.

        .. deprecated::
            Use the cached :attr:`draw_data` property or ``await m.get_draw_data_async()``
            instead; ``get_draw_data()`` blocks the kernel thread with ``time.sleep()``.

        Returns:
            GeoJSON FeatureCollection of drawn features
        """
        warnings.warn(
            "get_draw_data() uses blocking time.sleep() and is deprecated; "
            "use m.draw_data for cached state or `await m.get_draw_data_async()` "
            "for a fresh frontend RPC.",
            DeprecationWarning,
            stacklevel=2,
        )
        return self._fetch_draw_data_blocking()

    @property
    def draw_data(self) -> dict:
        """Property to access current draw data."""
        return self._draw_data or {"type": "FeatureCollection", "features": []}

    def load_draw_data(self, geojson: dict) -> None:
        """Load GeoJSON features into the drawing layer.

        Args:
            geojson: GeoJSON FeatureCollection to load
        """
        self._draw_data = geojson
        self._call_js_method_ephemeral("loadDrawData", geojson)

    def clear_draw_data(self) -> None:
        """Clear all drawn features."""
        self._draw_data = {"type": "FeatureCollection", "features": []}
        self._call_js_method_ephemeral("clearDrawData")

    def save_draw_data(
        self,
        filepath: str | Path,
        driver: str | None = None,
    ) -> None:
        """Save drawn features to a file.

        Args:
            filepath: Path to save file
            driver: Output driver (auto-detected from extension if not provided)

        Raises:
            ImportError: If geopandas is not installed
        """
        try:
            import geopandas as gpd
        except ImportError:
            raise ImportError(
                "geopandas is required to save draw data. "
                "Install with: pip install anymap-ts[vector]"
            )

        data = self._fetch_draw_data_blocking()
        if not data.get("features"):
            print("No features to save")
            return

        gdf = gpd.GeoDataFrame.from_features(data["features"])
        filepath = Path(filepath)

        # Infer driver from extension
        if driver is None:
            ext = filepath.suffix.lower()
            driver_map = {
                ".geojson": "GeoJSON",
                ".json": "GeoJSON",
                ".shp": "ESRI Shapefile",
                ".gpkg": "GPKG",
            }
            driver = driver_map.get(ext, "GeoJSON")

        gdf.to_file(filepath, driver=driver)

    # -------------------------------------------------------------------------
    # GeoJSON Clustering
    # -------------------------------------------------------------------------

    def add_cluster_layer(
        self,
        data: Any,
        cluster_radius: int = 50,
        cluster_max_zoom: int = 14,
        cluster_colors: list[str] | None = None,
        cluster_steps: list[int] | None = None,
        cluster_min_radius: int = 15,
        cluster_max_radius: int = 30,
        unclustered_color: str = "#11b4da",
        unclustered_radius: int = 8,
        show_cluster_count: bool = True,
        name: str | None = None,
        zoom_on_click: bool = True,
        fit_bounds: bool = True,
        **kwargs,
    ) -> LayerHandle:
        """Add a clustered point layer with automatic grouping.

        Creates a point layer that automatically clusters nearby points at
        lower zoom levels. Clicking on clusters zooms in to expand them.

        Args:
            data: Point data - GeoJSON, GeoDataFrame, file path, or URL.
            cluster_radius: Radius of each cluster when grouping points (pixels).
            cluster_max_zoom: Max zoom level to cluster points (above this, all
                points are shown individually).
            cluster_colors: List of colors for cluster circles by size.
                Default: ["#51bbd6", "#f1f075", "#f28cb1"].
            cluster_steps: Point count thresholds for color changes.
                Default: [100, 750]. Must have len(cluster_colors) - 1 values.
            cluster_min_radius: Minimum cluster circle radius in pixels.
            cluster_max_radius: Maximum cluster circle radius in pixels.
            unclustered_color: Color for individual (unclustered) points.
            unclustered_radius: Radius for individual points in pixels.
            show_cluster_count: Whether to show point count in clusters.
            name: Layer identifier. If None, auto-generated.
            zoom_on_click: Whether clicking clusters zooms in to expand them.
            fit_bounds: Whether to fit map to data bounds.
            **kwargs: Additional options.

        Returns:
            The layer identifier.

        Example:
            >>> from anymap_ts import Map
            >>> m = Map()
            >>> m.add_cluster_layer(
            ...     "earthquakes.geojson",
            ...     cluster_radius=80,
            ...     cluster_colors=["#00ff00", "#ffff00", "#ff0000"],
            ...     cluster_steps=[50, 500],
            ... )
        """
        layer_id = name or self._next_id("cluster")

        # Default colors and steps
        if cluster_colors is None:
            cluster_colors = ["#51bbd6", "#f1f075", "#f28cb1"]
        if cluster_steps is None:
            cluster_steps = [100, 750]

        # Validate steps vs colors
        if len(cluster_steps) != len(cluster_colors) - 1:
            raise ValueError(
                f"cluster_steps must have {len(cluster_colors) - 1} values "
                f"(one less than cluster_colors), got {len(cluster_steps)}"
            )

        # Convert data to GeoJSON
        geojson = to_geojson(data)

        # Handle URL data - fetch GeoJSON
        if geojson.get("type") == "url":
            url = geojson["url"]
            geojson = fetch_geojson(url)

        # Get bounds
        bounds = get_bounds(geojson) if fit_bounds else None

        self.call_js_method(
            "addClusterLayer",
            data=geojson,
            name=layer_id,
            clusterRadius=cluster_radius,
            clusterMaxZoom=cluster_max_zoom,
            clusterColors=cluster_colors,
            clusterSteps=cluster_steps,
            clusterMinRadius=cluster_min_radius,
            clusterMaxRadius=cluster_max_radius,
            unclusteredColor=unclustered_color,
            unclusteredRadius=unclustered_radius,
            showClusterCount=show_cluster_count,
            zoomOnClick=zoom_on_click,
            fitBounds=fit_bounds,
            bounds=bounds,
            **kwargs,
        )

        cluster_meta: dict[str, Any] = {
            "id": layer_id,
            "type": "cluster",
            "source": f"{layer_id}-source",
        }
        if bounds is not None:
            cluster_meta["bounds"] = bounds
        self._layers = {
            **self._layers,
            layer_id: cluster_meta,
        }
        self._add_to_layer_dict(layer_id, "Vector")
        return self.layer(layer_id)

    def remove_cluster_layer(self, layer_id: str) -> None:
        """Remove a cluster layer and all its sublayers.

        Args:
            layer_id: Layer identifier to remove.
        """
        self._remove_layer_internal(str(layer_id), "removeClusterLayer")

    # -------------------------------------------------------------------------
    # Choropleth Maps
    # -------------------------------------------------------------------------

    def add_choropleth(
        self,
        data: Any,
        column: str,
        cmap: ColormapName | str = "viridis",
        classification: ClassificationMethod = "quantile",
        k: int = 5,
        breaks: list[float] | None = None,
        fill_opacity: float = 0.7,
        line_color: str = "#000000",
        line_width: float = 1,
        legend: bool = True,
        legend_title: str | None = None,
        hover: bool = True,
        layer_id: str | None = None,
        fit_bounds: bool = True,
        *,
        name: str | None = None,
        colormap: ColormapName | str | None = None,
        opacity: float | None = None,
        before_id: str | None = None,
        visible: bool = True,
        **kwargs,
    ) -> LayerHandle:
        """Add a choropleth (thematic) map layer with automatic classification.

        Choropleth maps use color gradients to visualize data values across
        geographic areas. This method automatically classifies data and applies
        appropriate colors.

        Args:
            data: Polygon data - GeoJSON, GeoDataFrame, file path, or URL.
            column: Property name to visualize (must be numeric).
            cmap: Colormap name. Any matplotlib colormap is supported when
                matplotlib is installed. Common options include:
                - Sequential: 'viridis', 'plasma', 'inferno', 'magma', 'cividis',
                  'Blues', 'Greens', 'Reds', 'Oranges', 'Purples', 'Greys'
                - Diverging: 'RdBu', 'RdYlGn', 'RdYlBu', 'Spectral', 'coolwarm'
                - Qualitative: 'Set1', 'Set2', 'Set3', 'Paired', 'tab10', 'tab20'
                See: https://matplotlib.org/stable/gallery/color/colormap_reference.html
            classification: Classification method:
                - 'quantile': Equal number of features per class
                - 'equal_interval': Equal value ranges
                - 'natural_breaks': Jenks natural breaks (requires jenkspy)
                - 'manual': Use custom breaks
            k: Number of classes (ignored if classification='manual').
            breaks: Custom break values for 'manual' classification.
                Must have k+1 values defining class boundaries.
            fill_opacity: Polygon fill opacity (0-1).
            line_color: Polygon outline color.
            line_width: Polygon outline width.
            legend: Whether to add a legend.
            legend_title: Legend title. Defaults to column name.
            hover: Whether to enable hover highlight effect.
            layer_id: Layer identifier. If None, auto-generated.
            fit_bounds: Whether to fit map to data bounds.
            **kwargs: Additional layer options.

        Example:
            >>> from anymap_ts import Map
            >>> m = Map()
            >>> m.add_choropleth(
            ...     "us_states.geojson",
            ...     column="population",
            ...     cmap="YlOrRd",
            ...     classification="quantile",
            ...     k=5,
            ...     legend_title="Population"
            ... )
        """
        from .utils import (
            build_step_expression,
            compute_breaks,
            get_choropleth_colors,
        )

        resolved_choro_id = _resolve_id_alias(name, layer_id)
        layer_name = resolved_choro_id or self._next_id("choropleth")
        effective_cmap = colormap if colormap is not None else cmap
        effective_opacity = opacity if opacity is not None else fill_opacity
        self._validate_opacity(effective_opacity)

        # Convert data to GeoJSON
        geojson = to_geojson(data)

        # Handle URL data - fetch GeoJSON
        if geojson.get("type") == "url":
            url = geojson["url"]
            geojson = fetch_geojson(url)

        # Extract values for classification
        features = geojson.get("features") or []
        values = []
        for feature in features:
            if not isinstance(feature, dict):
                continue
            props = feature.get("properties") or {}
            val = props.get(column)
            if val is not None:
                try:
                    values.append(float(val))
                except (TypeError, ValueError):
                    pass

        if not values:
            raise ValueError(f"No valid numeric values found for column '{column}'")

        # Compute breaks
        effective_k = (
            len(breaks) - 1 if classification == "manual" and breaks is not None else k
        )
        computed_breaks = compute_breaks(values, classification, effective_k, breaks)

        # Get colors matching the actual break classes
        colors = get_choropleth_colors(effective_cmap, len(computed_breaks) - 1)

        # Build step expression for MapLibre
        step_expr = build_step_expression(column, computed_breaks, colors)

        # Get bounds
        bounds = get_bounds(geojson) if fit_bounds else None

        choro_kwargs: dict[str, Any] = dict(
            data=geojson,
            name=layer_name,
            column=column,
            stepExpression=step_expr,
            fillOpacity=effective_opacity,
            lineColor=line_color,
            lineWidth=line_width,
            hover=hover,
            fitBounds=fit_bounds,
            bounds=bounds,
            **kwargs,
        )
        if before_id is not None and "beforeId" not in choro_kwargs:
            choro_kwargs["beforeId"] = str(before_id)
        self.call_js_method("addChoropleth", **choro_kwargs)

        choro_meta: dict[str, Any] = {
            "id": layer_name,
            "type": "choropleth",
            "source": f"{layer_name}-source",
            "column": column,
            "opacity": float(effective_opacity),
        }
        if bounds is not None:
            choro_meta["bounds"] = bounds
        if not visible:
            choro_meta["visible"] = False
        self._layers = {
            **self._layers,
            layer_name: choro_meta,
        }
        self._add_to_layer_dict(layer_name, "Vector")
        if not visible:
            self.set_visibility(layer_name, False)

        # Add legend
        if legend:
            title = legend_title or column
            # Create labels from breaks
            labels = []
            for i in range(len(computed_breaks) - 1):
                low = computed_breaks[i]
                high = computed_breaks[i + 1]
                labels.append(f"{low:.1f} - {high:.1f}")

            self.add_legend(
                title=title,
                labels=labels,
                colors=colors,
                position="bottom-right",
            )
        return self.layer(layer_name)

    # -------------------------------------------------------------------------
    # 3D Buildings
    # -------------------------------------------------------------------------

    def add_3d_buildings(
        self,
        source: str = "openmaptiles",
        min_zoom: float = 14,
        fill_extrusion_color: str = "#aaa",
        fill_extrusion_opacity: float = 0.6,
        height_property: str = "render_height",
        base_property: str = "render_min_height",
        layer_id: str | None = None,
        *,
        name: str | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add 3D building extrusions from vector tiles.

        Creates 3D building visualizations using fill-extrusion layers.
        Works best with vector tile styles that include building data.

        Note:
            This feature requires a map style with vector tile building data.
            Recommended styles:
            - MapTiler styles (requires API key)
            - OpenFreeMap: "https://tiles.openfreemap.org/styles/liberty"
            - Protomaps styles

            CartoDB raster styles (Positron, DarkMatter) do NOT have building
            data. For those, the method will attempt to add OpenFreeMap tiles
            as a source, but results may vary.

        Args:
            source: Building source identifier. Usually auto-detected from
                the map style.
            min_zoom: Minimum zoom level to show buildings (default: 14).
            fill_extrusion_color: Building color as hex string.
            fill_extrusion_opacity: Building opacity (0-1).
            height_property: Property name for building height in the
                vector tiles (default: 'render_height').
            base_property: Property name for building base height
                (default: 'render_min_height').
            layer_id: Layer identifier. If None, uses '3d-buildings'.
            **kwargs: Additional layer options.

        Example:
            >>> from anymap_ts import Map
            >>> # Use a vector style with building data
            >>> m = Map(
            ...     center=[-74.0060, 40.7128],
            ...     zoom=15,
            ...     pitch=60,
            ...     style="https://tiles.openfreemap.org/styles/liberty"
            ... )
            >>> m.add_3d_buildings(
            ...     fill_extrusion_color="#4682B4",
            ...     fill_extrusion_opacity=0.8
            ... )
        """
        resolved_bldg_id = _resolve_id_alias(name, layer_id)
        layer_name = resolved_bldg_id or "3d-buildings"

        self.call_js_method(
            "add3DBuildings",
            source=source,
            minZoom=min_zoom,
            fillExtrusionColor=fill_extrusion_color,
            fillExtrusionOpacity=fill_extrusion_opacity,
            heightProperty=height_property,
            baseProperty=base_property,
            layerId=layer_name,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_name: {
                "id": layer_name,
                "type": "fill-extrusion",
            },
        }
        self._add_to_layer_dict(layer_name, "Vector")
        return self.layer(layer_name)

    # -------------------------------------------------------------------------
    # Sky & Fog
    # -------------------------------------------------------------------------

    def set_sky(
        self,
        sky_color: str = "#88C6FC",
        horizon_color: str = "#F0E4D4",
        fog_color: str = "#FFFFFF",
        sky_horizon_blend: float = 0.5,
        horizon_fog_blend: float = 0.5,
        fog_ground_blend: float = 0.5,
        atmosphere_blend: float = 0.8,
        **kwargs,
    ) -> None:
        """Set sky and fog atmospheric effects for 3D terrain visualization.

        MapLibre v5 unifies sky and fog into a single `map.setSky()` API.
        Best used with 3D terrain enabled.

        Args:
            sky_color: Color of the sky. Default is "#88C6FC".
            horizon_color: Color at the horizon. Default is "#F0E4D4".
            fog_color: Color of the fog. Default is "#FFFFFF".
            sky_horizon_blend: Blend between sky and horizon (0-1).
                Default is 0.5.
            horizon_fog_blend: Blend between horizon and fog (0-1).
                Default is 0.5.
            fog_ground_blend: Blend between fog and ground (0-1).
                Default is 0.5.
            atmosphere_blend: Intensity of the atmosphere effect (0-1).
                Default is 0.8.
            **kwargs: Additional sky options.

        Example:
            >>> from anymap_ts import Map
            >>> m = Map(center=[-122.4, 37.8], zoom=12, pitch=60)
            >>> m.add_3d_terrain(exaggeration=1.5)
            >>> m.set_sky()
        """
        self.call_js_method(
            "setSky",
            skyColor=sky_color,
            horizonColor=horizon_color,
            fogColor=fog_color,
            skyHorizonBlend=sky_horizon_blend,
            horizonFogBlend=horizon_fog_blend,
            fogGroundBlend=fog_ground_blend,
            atmosphereBlend=atmosphere_blend,
            **kwargs,
        )

    def remove_sky(self) -> None:
        """Remove sky and fog atmospheric effects from the map.

        Example:
            >>> m.remove_sky()
        """
        self.call_js_method("removeSky")

    # -------------------------------------------------------------------------
    # Video Layer
    # -------------------------------------------------------------------------

    def add_video_layer(
        self,
        urls: list[str],
        coordinates: list[list[float]],
        name: str | None = None,
        opacity: float = 1.0,
        **kwargs,
    ) -> VideoLayerHandle:
        """Add a georeferenced video overlay on the map.

        Args:
            urls: List of video URLs (provide multiple formats for browser
                compatibility, e.g., [".mp4", ".webm"]).
            coordinates: Four corner coordinates as [[lng, lat], ...] in order:
                top-left, top-right, bottom-right, bottom-left.
            name: Layer identifier. If None, auto-generated.
            opacity: Layer opacity (0-1). Default is 1.0.
            **kwargs: Additional layer options.

        Example:
            >>> m.add_video_layer(
            ...     urls=["https://example.com/video.mp4"],
            ...     coordinates=[
            ...         [-122.51596391658498, 37.56238816766053],
            ...         [-122.51467645489949, 37.56410183312965],
            ...         [-122.51309394645498, 37.563391708549425],
            ...         [-122.51423120498498, 37.56161849366671],
            ...     ],
            ... )
        """
        self._validate_opacity(opacity)
        layer_id = name or self._next_id("video")

        if len(coordinates) != 4:
            raise ValueError(
                "coordinates must have exactly 4 corner points "
                "[top-left, top-right, bottom-right, bottom-left]"
            )

        self.call_js_method(
            "addVideoLayer",
            id=layer_id,
            urls=urls,
            coordinates=coordinates,
            opacity=opacity,
            **kwargs,
        )

        lngs = [pt[0] for pt in coordinates]
        lats = [pt[1] for pt in coordinates]
        vid_bounds = [min(lngs), min(lats), max(lngs), max(lats)]
        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "video",
                "source": f"{layer_id}-source",
                "bounds": vid_bounds,
            },
        }
        self._add_to_layer_dict(layer_id, "Raster")
        return VideoLayerHandle(self, layer_id)

    def remove_video_layer(self, name: str) -> None:
        """Remove a video layer from the map.

        Args:
            name: The layer identifier to remove.
        """
        lid = str(name)
        if lid in self._layers:
            layers = dict(self._layers)
            del layers[lid]
            self._layers = layers
        self._remove_from_layer_dict(lid)
        self.call_js_method("removeVideoLayer", id=lid)

    def play_video(self, name: str) -> None:
        """Start playing a video layer.

        Args:
            name: The video layer identifier.
        """
        self.call_js_method("playVideo", id=str(name))

    def pause_video(self, name: str) -> None:
        """Pause a video layer.

        Args:
            name: The video layer identifier.
        """
        self.call_js_method("pauseVideo", id=str(name))

    def seek_video(self, name: str, time: float) -> None:
        """Seek to a specific time in a video layer.

        Args:
            name: The video layer identifier.
            time: Time in seconds to seek to.
        """
        self.call_js_method("seekVideo", id=str(name), time=time)

    # -------------------------------------------------------------------------
    # Custom Images & Sprites
    # -------------------------------------------------------------------------

    def add_image(self, name: str, url: str) -> None:
        """Load a custom icon image for use in symbol layers.

        Args:
            name: Name to reference this image in symbol layers.
            url: URL to the image file (PNG, JPEG, etc.).

        Example:
            >>> m = MapLibreMap()
            >>> m.add_image("custom-marker", "https://example.com/marker.png")
        """
        self.call_js_method("addMapImage", name=name, url=url)

    # -------------------------------------------------------------------------
    # Private Plugins
    # -------------------------------------------------------------------------

    def add_plugin(
        self,
        name: str,
        js_url: str | None = None,
        js_code: str | None = None,
        css_url: str | None = None,
        css_code: str | None = None,
        module: bool = False,
        init_function: str | None = None,
        config: dict[str, Any] | None = None,
    ) -> None:
        """Load a private plugin dynamically into the map widget.

        Plugins can be loaded from a URL or from inline JavaScript code. The
        init function receives ``(map, config)`` and should return an object
        with callable methods and an optional ``destroy()`` for cleanup.

        Args:
            name: Unique name for the plugin.
            js_url: URL to the plugin JavaScript file. Mutually exclusive with
                ``js_code``.
            js_code: Inline JavaScript module code. The code is treated as an
                ESM module and can use ``import`` statements. Mutually exclusive
                with ``js_url``.
            css_url: Optional URL to the plugin CSS file.
            css_code: Optional inline CSS code.
            module: If True and using ``js_url``, load as ESM module via
                dynamic ``import()``. Ignored when using ``js_code`` (always
                treated as ESM).
            init_function: Name of the function to call after loading. For
                classic scripts (``js_url`` without ``module``), a dot-separated
                global path (e.g., ``"MyPlugin.init"``). For ESM modules
                (``js_url`` with ``module=True`` or ``js_code``), the export
                name (e.g., ``"default"`` or ``"init"``).
            config: Optional configuration dict passed to the init function.

        Example:
            >>> # Load plugin from URL (classic script)
            >>> m.add_plugin(
            ...     name="my-plugin",
            ...     js_url="https://example.com/maplibre-my-plugin.js",
            ...     css_url="https://example.com/maplibre-my-plugin.css",
            ...     init_function="MyPlugin.init",
            ...     config={"option1": "value1"},
            ... )
            >>> # Load plugin from URL (ESM module)
            >>> m.add_plugin(
            ...     name="my-esm-plugin",
            ...     js_url="https://esm.sh/my-maplibre-plugin@1.0.0",
            ...     module=True,
            ...     init_function="default",
            ... )
            >>> # Load plugin from inline code
            >>> m.add_plugin(
            ...     name="my-inline-plugin",
            ...     js_code=\"\"\"
            ...     import { MyControl } from 'https://esm.sh/my-pkg@1.0.0';
            ...     export function init(map, config) {
            ...         const ctrl = new MyControl(config);
            ...         map.addControl(ctrl, config.position || 'top-right');
            ...         return { destroy() { map.removeControl(ctrl); } };
            ...     }
            ...     \"\"\",
            ...     init_function="init",
            ...     config={"position": "top-left"},
            ... )
        """
        if not name:
            raise ValueError("Plugin name is required")
        if not js_url and not js_code:
            raise ValueError("Either js_url or js_code is required")
        if js_url and js_code:
            raise ValueError("Provide either js_url or js_code, not both")
        if name in self._plugins:
            raise ValueError(
                f"Plugin '{name}' is already loaded. Call remove_plugin() first."
            )

        descriptor: dict[str, Any] = {
            "name": name,
            "js_url": js_url,
            "js_code": js_code,
            "css_url": css_url,
            "css_code": css_code,
            "module": module,
            "init_function": init_function,
            "config": config or {},
        }

        plugins = dict(self._plugins)
        plugins[name] = descriptor
        self._plugins = plugins

        self.call_js_method(
            "loadPlugin",
            name=name,
            js_url=js_url,
            js_code=js_code,
            css_url=css_url,
            css_code=css_code,
            module=module,
            init_function=init_function,
            config=config or {},
        )

    def remove_plugin(self, name: str) -> None:
        """Remove a previously loaded plugin.

        Calls the plugin's ``destroy()`` method if available, removes injected
        script/CSS elements, and cleans up the plugin instance.

        Args:
            name: Name of the plugin to remove.
        """
        self.call_js_method("removePlugin", name)

        plugins = dict(self._plugins)
        plugins.pop(name, None)
        self._plugins = plugins

    def call_plugin_method(
        self, plugin_name: str, method_name: str, *args, **kwargs
    ) -> None:
        """Call a method on a loaded plugin instance.

        Args:
            plugin_name: Name of the plugin.
            method_name: Name of the method to call on the plugin instance.
            *args: Positional arguments passed to the method.
            **kwargs: Keyword arguments passed to the method.

        Example:
            >>> m.call_plugin_method("my-plugin", "updateData", {"key": "value"})
        """
        self.call_js_method(
            "callPluginMethod", plugin_name, method_name, *args, **kwargs
        )

    # -------------------------------------------------------------------------
    # HTML Export
    # -------------------------------------------------------------------------

    def add_gaussian_splat(
        self,
        url: str,
        lng: float,
        lat: float,
        altitude: float = 0.0,
        scale: float = 1.0,
        point_size: float = 12.0,
        opacity: float = 0.95,
        max_splats: int = 500_000,
        name: str | None = None,
        *,
        format: str = "auto",
    ) -> LayerHandle:
        """Add a 3D Gaussian Splatting (``.splat`` / ``.ply`` / ``.spz``) layer at ``(lng, lat, altitude)``."""
        layer_id = name or self._next_id("splat")
        self.call_js_method(
            "addGaussianSplat",
            id=layer_id,
            url=url,
            lng=lng,
            lat=lat,
            altitude=altitude,
            scale=scale,
            pointSize=point_size,
            opacity=opacity,
            maxSplats=max_splats,
            format=format,
        )
        self._layers = {
            **self._layers,
            layer_id: {"id": layer_id, "type": "gaussian-splat", "url": url},
        }
        return self.layer(layer_id)

    def remove_gaussian_splat(self, name: str) -> None:
        """Remove a 3D Gaussian Splat layer by ID."""
        lid = str(name)
        self.call_js_method("removeGaussianSplat", lid)
        if lid in self._layers:
            layers = dict(self._layers)
            del layers[lid]
            self._layers = layers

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
        color: str = "#22c55e",
        opacity: float = 0.45,
        fit_bounds: bool = True,
    ) -> dict[str, Any]:
        """Compute and render a 3D line-of-sight viewshed over a DEM elevation grid."""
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
            layer_type="fill",
            paint={"fill-color": color, "fill-opacity": float(opacity)},
            name=layer_id,
            fit_bounds=fit_bounds,
            auto_vector_tile=False,
        )
        return result

    def _generate_html_template(self) -> str:
        """Generate standalone HTML for the map using the built MapLibre bundle."""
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
            "bearing": self.bearing,
            "pitch": self.pitch,
            "antialias": self.antialias,
            "double_click_zoom": self.double_click_zoom,
            "projection": self.projection,
            "max_pitch": self.max_pitch,
            "max_zoom": self.max_zoom,
            "width": self.width,
            "height": self.height,
            "layers": _redact_sensitive_mapping(dict(self._layers)),
            "sources": _redact_sensitive_mapping(dict(self._sources)),
            "controls": _redact_sensitive_mapping(
                _redact_geoagent_secrets_in_controls(self._controls)
            ),
            "draw_data": self._draw_data,
            "plugins": _redact_sensitive_mapping(dict(self._plugins)),
            "js_calls": _redact_calls(
                _redact_geoagent_secrets_in_calls(self._get_export_js_calls())
            ),
        }
        return self._generate_bundle_html(state)
