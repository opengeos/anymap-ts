"""GeoLibre map widget implementation."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import traitlets

from ._http_security import validate_http_url_scheme
from .base import (
    MapWidget,
    _normalize_bounds,
    _redact_calls,
    _redact_sensitive_mapping,
    _redact_sensitive_value,
    _redact_url_secrets,
)
from .basemaps import get_basemap_url
from .handles import LayerHandle
from .options import _UNSET, RasterRenderOptions, _UnsetType
from .typing import ColormapName
from .utils import fetch_geojson, get_bounds, to_geojson

# Path to bundled static assets
STATIC_DIR = Path(__file__).parent / "static"

DEFAULT_GEOLIBRE_APP_URL = "https://web.geolibre.app/"

_VALID_RENDERERS = ("maplibre", "cesium", "mapbox", "arcgis")
_VALID_LAYOUTS = ("", "viewer", "compact", "full")
_VALID_THEMES = ("", "light", "dark")


class GeoLibreMap(MapWidget):
    """Interactive map widget backed by GeoLibre.

    Embeds the GeoLibre web application (``https://web.geolibre.app/`` by
    default, or a self-hosted / local GeoLibre server URL) in an iframe and
    bridges Python method calls and user events over GeoLibre's ``?embed=1``
    ``postMessage`` protocol.

    Example:
        >>> from anymap_ts import GeoLibreMap
        >>> m = GeoLibreMap(center=[-122.4, 37.8], zoom=10, layout="viewer")
        >>> m.add_geojson({"type": "FeatureCollection", "features": []}, name="demo")
        >>> m
    """

    # ESM module for frontend (lightweight iframe bridge, no CSS bundle needed)
    _esm = STATIC_DIR / "geolibre.js"

    # GeoLibre-specific synced traits
    app_url = traitlets.Unicode(DEFAULT_GEOLIBRE_APP_URL).tag(sync=True)
    bearing = traitlets.Float(0.0).tag(sync=True)
    pitch = traitlets.Float(0.0).tag(sync=True)
    layout = traitlets.Unicode("").tag(sync=True)
    maponly = traitlets.Bool(False).tag(sync=True)
    theme = traitlets.Unicode("").tag(sync=True)
    renderer = traitlets.Unicode("maplibre").tag(sync=True)
    project_url = traitlets.Unicode("").tag(sync=True)
    project_data = traitlets.Dict({}).tag(sync=True)
    initial_data = traitlets.List(traitlets.Unicode(), []).tag(sync=True)
    crs = traitlets.Unicode("").tag(sync=True)
    plugins = traitlets.List(traitlets.Unicode(), []).tag(sync=True)
    extra_params = traitlets.Dict({}).tag(sync=True)
    _initial_view = traitlets.Dict({}).tag(sync=True)
    _view_sync_seq = traitlets.Int(0).tag(sync=True)
    _command_results = traitlets.Dict({}).tag(sync=True)

    def __init__(
        self,
        center: tuple[float, float] | None = None,
        zoom: float | None = None,
        width: str = "100%",
        height: str = "600px",
        bearing: float | None = None,
        pitch: float | None = None,
        app_url: str = DEFAULT_GEOLIBRE_APP_URL,
        layout: str = "",
        maponly: bool = False,
        theme: str = "",
        renderer: str = "maplibre",
        project: str | Path | dict[str, Any] | None = None,
        data: str | Sequence[str] | None = None,
        crs: str = "",
        plugins: Sequence[str] | None = None,
        extra_params: dict[str, str | int | float | bool] | None = None,
        **kwargs: Any,
    ) -> None:
        """Initialize a GeoLibre map widget.

        Args:
            center: Optional map center as ``(longitude, latitude)``. When
                omitted with ``project`` or ``data``, GeoLibre's automatic
                framing is preserved; otherwise defaults to ``(0.0, 0.0)``.
                When combined with startup ``project`` or ``data`` URLs, the
                explicit view is applied via a best-effort heuristic after the
                first layer attaches (or a 1.5 s fallback) because GeoLibre
                does not emit a dedicated startup-complete event; call
                :meth:`set_view` afterwards if a slow remote project overrides
                it.
            zoom: Optional initial zoom level. Defaults to ``2.0`` when no
                startup ``project`` or ``data`` is provided.
            width: Widget width as a CSS string.
            height: Widget height as a CSS string.
            bearing: Optional initial camera bearing in degrees.
            pitch: Optional initial camera pitch in degrees.
            app_url: URL of the GeoLibre web application (defaults to
                ``https://web.geolibre.app/``). Can point to a self-hosted
                deployment or a local GeoLibre server.
            layout: Optional GeoLibre layout (``""`` / ``"full"``, ``"viewer"``,
                or ``"compact"``).
            maponly: If ``True``, hide all GeoLibre chrome (toolbar, panels,
                status bar) and show only the map canvas.
            theme: Initial color theme (``""`` for auto, ``"light"``, or
                ``"dark"``).
            renderer: Initial GeoLibre rendering engine: ``"maplibre"``,
                ``"cesium"``, ``"mapbox"``, or ``"arcgis"``.
            project: Optional ``.geolibre.json`` project URL, local file path,
                or parsed project dict to load on startup.
            data: Optional public remote dataset URL (or sequence of URLs) to
                load via GeoLibre's ``?data=`` parameter (GeoJSON, GeoParquet,
                PMTiles, COG, COPC LiDAR, 3D Tiles, etc.).
            crs: Optional initial CRS code or preset (for example
                ``"EPSG:32632"`` or ``"earth-arctic"``).
            plugins: Optional sequence of GeoLibre built-in plugin short names
                to activate on startup (for example ``["swipe", "graticule"]``).
            extra_params: Optional dict of additional GeoLibre URL query
                parameters (for example ``{"toolbar": "none", "panels": "collapsed"}``).
            **kwargs: Additional ``MapWidget`` arguments (including ``use_cdn``
                and ``cdn_url``).
        """
        if renderer not in _VALID_RENDERERS:
            raise ValueError(
                f"Invalid renderer {renderer!r}. Expected one of {_VALID_RENDERERS}."
            )
        if layout not in _VALID_LAYOUTS:
            raise ValueError(
                f"Invalid layout {layout!r}. Expected one of {_VALID_LAYOUTS}."
            )
        if theme not in _VALID_THEMES:
            raise ValueError(
                f"Invalid theme {theme!r}. Expected one of {_VALID_THEMES}."
            )
        app_url = validate_http_url_scheme(app_url)

        project_url = ""
        project_data: dict[str, Any] = {}
        if project is not None:
            project_url, project_data = self._resolve_project_input(project)

        initial_data: list[str] = []
        if data is not None:
            if isinstance(data, str):
                initial_data = [data]
            else:
                initial_data = [str(item) for item in data]

        explicit_view: dict[str, Any] = {}
        if center is not None:
            explicit_view["center"] = list(center)
        if zoom is not None:
            explicit_view["zoom"] = float(zoom)
        if bearing is not None:
            explicit_view["bearing"] = float(bearing)
        if pitch is not None:
            explicit_view["pitch"] = float(pitch)

        self._layer_counter = 0

        super().__init__(
            center=list(center) if center is not None else [0.0, 0.0],
            zoom=float(zoom) if zoom is not None else 2.0,
            width=width,
            height=height,
            bearing=float(bearing) if bearing is not None else 0.0,
            pitch=float(pitch) if pitch is not None else 0.0,
            app_url=app_url,
            layout=layout,
            maponly=maponly,
            theme=theme,
            renderer=renderer,
            project_url=project_url,
            project_data=project_data,
            initial_data=initial_data,
            crs=crs,
            plugins=list(plugins) if plugins else [],
            extra_params=dict(extra_params) if extra_params else {},
            _initial_view=explicit_view,
            **kwargs,
        )

    @staticmethod
    def _resolve_project_input(
        project: str | Path | dict[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        """Resolve a project URL, local file path, or dict into ``(url, dict)``."""
        if isinstance(project, dict):
            if not project:
                raise ValueError("GeoLibre project dict must not be empty")
            return ("", project)
        if isinstance(project, Path):
            with open(project, encoding="utf-8") as f:
                loaded = json.load(f)
            if not isinstance(loaded, dict) or not loaded:
                raise ValueError(
                    f"GeoLibre project file must contain a non-empty JSON object: {project}"
                )
            return ("", loaded)
        if isinstance(project, str):
            stripped = project.strip()
            if stripped.startswith(("http://", "https://")):
                return (stripped, {})
            path = Path(stripped)
            if path.is_file():
                with open(path, encoding="utf-8") as f:
                    loaded = json.load(f)
                if not isinstance(loaded, dict) or not loaded:
                    raise ValueError(
                        f"GeoLibre project file must contain a non-empty JSON object: {project}"
                    )
                return ("", loaded)
            raise FileNotFoundError(
                f"GeoLibre project path does not exist and is not an http(s) URL: {project!r}"
            )
        raise TypeError(
            "project must be a dict, a local .geolibre.json path, or an http(s) URL"
        )

    def _next_layer_name(self, prefix: str) -> str:
        """Generate a unique layer name that never collides with active layers."""
        while True:
            candidate = f"{prefix}-{self._layer_counter}"
            self._layer_counter += 1
            if candidate not in self._layers:
                return candidate

    # -------------------------------------------------------------------------
    # View / Camera Methods
    # -------------------------------------------------------------------------

    def set_view(
        self,
        center: tuple[float, float] | None = None,
        zoom: float | None = None,
        bearing: float | None = None,
        pitch: float | None = None,
    ) -> None:
        """Set the map camera view directly.

        Args:
            center: Optional ``(longitude, latitude)`` pair.
            zoom: Optional zoom level.
            bearing: Optional bearing in degrees.
            pitch: Optional pitch in degrees.
        """
        params: dict[str, Any] = {}
        if center is not None:
            params["center"] = list(center)
        if zoom is not None:
            params["zoom"] = float(zoom)
        if bearing is not None:
            params["bearing"] = float(bearing)
        if pitch is not None:
            params["pitch"] = float(pitch)
        if not params:
            return

        with self.hold_sync():
            if center is not None or zoom is not None:
                self._view_sync_seq += 1
            if center is not None:
                self.center = list(center)
            if zoom is not None:
                self.zoom = float(zoom)
            if bearing is not None:
                self.bearing = float(bearing)
            if pitch is not None:
                self.pitch = float(pitch)
        self.call_js_method("setView", **params)

    def fly_to(  # type: ignore[override]
        self,
        lng: float,
        lat: float,
        zoom: float | None = None,
        bearing: float | None = None,
        pitch: float | None = None,
        duration: int | None = None,
    ) -> None:
        """Animate the camera to a new target location.

        Args:
            lng: Target longitude.
            lat: Target latitude.
            zoom: Optional target zoom level.
            bearing: Optional target bearing in degrees.
            pitch: Optional target pitch in degrees.
            duration: Optional animation duration in milliseconds.
        """
        kwargs: dict[str, Any] = {}
        if zoom is not None:
            kwargs["zoom"] = zoom
        if bearing is not None:
            kwargs["bearing"] = bearing
        if pitch is not None:
            kwargs["pitch"] = pitch
        if duration is not None:
            kwargs["duration"] = duration
        self.call_js_method("flyTo", lng, lat, **kwargs)

    def fit_bounds(
        self,
        bounds: Sequence[Any],
        padding: int = 50,
        duration: int = 1000,
    ) -> None:
        """Fit the camera to ``[west, south, east, north]`` or ``[[w, s], [e, n]]`` bounds.

        Args:
            bounds: Bounding box as ``[west, south, east, north]`` or
                ``[[west, south], [east, north]]``.
            padding: Accepted for :class:`MapWidget` API compatibility.
                GeoLibre's ``fitBounds`` command uses its own default padding
                and ignores this parameter.
            duration: Accepted for :class:`MapWidget` API compatibility.
                GeoLibre's ``fitBounds`` command uses its own default animation
                duration and ignores this parameter.
        """
        norm_bounds = _normalize_bounds(list(bounds))
        if len(norm_bounds) != 4:
            raise ValueError(
                "bounds must contain 4 numbers: [west, south, east, north]"
            )
        del padding, duration
        self.call_js_method("fitBounds", norm_bounds)

    def zoom_to_layer(self, layer_id: str) -> None:
        """Zoom the map to the extent of a layer by name or ID."""
        self.call_js_method("zoomToLayer", str(layer_id))

    # -------------------------------------------------------------------------
    # Data & Layer Methods
    # -------------------------------------------------------------------------

    def add_geojson(
        self,
        data: Any,
        name: str | None = None,
        style: dict[str, Any] | None = None,
        fit_bounds: bool = True,
        *,
        visible: bool = True,
    ) -> LayerHandle:
        """Add a GeoJSON layer (dict, file path, HTTP(S) URL, GeoDataFrame, etc.).

        Args:
            data: GeoJSON dict, file path, HTTP(S) URL, GeoDataFrame, or
                ``__geo_interface__`` object.
            name: Layer name.
            style: Optional GeoLibre layer style patch dict.
            fit_bounds: Whether to fit the map to the layer's bounds.
            visible: Initial layer visibility.

        Returns:
            :class:`~anymap_ts.handles.LayerHandle` for the added layer.
        """
        geojson = to_geojson(data)
        if (
            isinstance(geojson, dict)
            and geojson.get("type") == "url"
            and isinstance(geojson.get("url"), str)
        ):
            geojson = fetch_geojson(geojson["url"])

        layer_name = name or self._next_layer_name("geojson")
        bounds = get_bounds(geojson) if fit_bounds else None

        kwargs: dict[str, Any] = {
            "name": layer_name,
            "data": geojson,
            "fitBounds": fit_bounds,
        }
        if style is not None:
            kwargs["style"] = style
        if bounds is not None:
            kwargs["bounds"] = bounds
        self.call_js_method("addGeoJSON", **kwargs)
        meta: dict[str, Any] = {
            "id": layer_name,
            "type": "geojson",
            "visible": bool(visible),
        }
        if bounds is not None:
            meta["bounds"] = bounds
        self._layers = {
            **self._layers,
            layer_name: meta,
        }
        if not visible:
            self.set_visibility(layer_name, False)
        return LayerHandle(self, layer_name)

    def add_vector(
        self,
        data: Any,
        name: str | None = None,
        style: dict[str, Any] | None = None,
        fit_bounds: bool = True,
        *,
        visible: bool = True,
    ) -> LayerHandle:
        """Add vector data (alias for :meth:`add_geojson`)."""
        return self.add_geojson(
            data,
            name=name,
            style=style,
            fit_bounds=fit_bounds,
            visible=visible,
        )

    def add_tile_layer(
        self,
        url: str,
        name: str | None = None,
        attribution: str = "",
        opacity: float = 1.0,
        min_zoom: int | None = None,
        max_zoom: int | None = None,
        tile_size: int | None = None,
        *,
        visible: bool = True,
    ) -> LayerHandle:
        """Add an XYZ raster tile layer.

        Args:
            url: Tile URL template (for example ``https://tile.openstreetmap.org/{z}/{x}/{y}.png``).
            name: Layer name.
            attribution: Optional attribution string.
            opacity: Layer opacity between 0 and 1.
            min_zoom: Optional minimum zoom level.
            max_zoom: Optional maximum zoom level.
            tile_size: Optional tile size in pixels.
            visible: Initial layer visibility.

        Returns:
            :class:`~anymap_ts.handles.LayerHandle` for the added tile layer.
        """
        self._validate_opacity(opacity)
        layer_name = name or self._next_layer_name("tiles")
        kwargs: dict[str, Any] = {
            "name": layer_name,
            "url": url,
            "opacity": opacity,
        }
        if attribution:
            kwargs["attribution"] = attribution
        if min_zoom is not None:
            kwargs["minZoom"] = min_zoom
        if max_zoom is not None:
            kwargs["maxZoom"] = max_zoom
        if tile_size is not None:
            kwargs["tileSize"] = tile_size
        self.call_js_method("addTileLayer", **kwargs)
        self._layers = {
            **self._layers,
            layer_name: {
                "id": layer_name,
                "type": "raster",
                "opacity": float(opacity),
                "visible": bool(visible),
            },
        }
        if not visible:
            self.set_visibility(layer_name, False)
        return LayerHandle(self, layer_name)

    def add_basemap(
        self,
        basemap: str = "OpenStreetMap",
        name: str | None = None,
        attribution: str | None = None,
        opacity: float = 1.0,
    ) -> LayerHandle | None:
        """Set a basemap style URL or add an XYZ basemap layer.

        If ``basemap`` is an HTTP(S) or root-relative style JSON URL without
        ``{z}``, GeoLibre's active basemap style is updated via ``setBasemap``
        and ``None`` is returned. Otherwise ``basemap`` is resolved via
        :func:`anymap_ts.basemaps.get_basemap_url` or used directly if it is
        an XYZ URL template containing ``{z}``.

        Args:
            basemap: Basemap provider name (for example ``"OpenStreetMap"`` or
                ``"CartoDB.DarkMatter"``), a MapLibre style JSON URL, or an XYZ
                tile URL template.
            name: Optional layer name when adding an XYZ tile basemap.
            attribution: Optional attribution text.
            opacity: Layer opacity between 0 and 1 (for XYZ tile basemaps).

        Returns:
            :class:`~anymap_ts.handles.LayerHandle` when an XYZ tile layer is
            added, or ``None`` when switching the active basemap style URL.
        """
        stripped = basemap.strip()
        if stripped.startswith(("http://", "https://", "/")) and "{z}" not in stripped:
            self.call_js_method("addBasemap", url=stripped)
            return None

        try:
            url, default_attribution = get_basemap_url(stripped)
        except (ValueError, KeyError):
            if "{z}" not in stripped:
                raise ValueError(
                    f"Unknown basemap {stripped!r}. Use a provider name such as "
                    "'OpenStreetMap', a MapLibre style URL, or an XYZ URL template "
                    "containing '{z}'."
                ) from None
            url, default_attribution = stripped, ""

        return self.add_tile_layer(
            url=url,
            name=name or stripped,
            attribution=attribution if attribution is not None else default_attribution,
            opacity=opacity,
        )

    def add_cog_layer(
        self,
        url: str,
        name: str | None = None,
        colormap: ColormapName | str | None = None,
        rescale: tuple[float, float] | None = None,
        nodata: float | None = None,
        opacity: float | None = None,
        fit_bounds: bool | None = None,
        *,
        visible: bool | None = None,
        options: RasterRenderOptions | None = None,
    ) -> LayerHandle:
        """Add a Cloud-Optimized GeoTIFF (COG) layer.

        Args:
            url: Public HTTP(S) URL to the COG file.
            name: Layer name.
            colormap: Optional colormap name (for example ``"viridis"``).
            rescale: Optional ``(min, max)`` rescale range.
            nodata: Optional nodata value.
            opacity: Layer opacity between 0 and 1.
            fit_bounds: Whether to zoom to the COG extent on load.
            visible: Initial layer visibility.
            options: Optional :class:`~anymap_ts.options.RasterRenderOptions`
                instance providing defaults for ``opacity``, ``visible``, and
                ``fit_bounds``.

        Returns:
            :class:`~anymap_ts.handles.LayerHandle` for the added COG layer.
        """
        opts = options or RasterRenderOptions()
        eff_opacity = opts.opacity if opacity is None else opacity
        eff_fit_bounds = opts.fit_bounds if fit_bounds is None else fit_bounds
        eff_visible = opts.visible if visible is None else visible
        self._validate_opacity(eff_opacity)

        layer_name = name or self._next_layer_name("cog")
        js_options: dict[str, Any] = {
            "opacity": float(eff_opacity),
            "zoomTo": bool(eff_fit_bounds),
        }
        if colormap is not None:
            js_options["colormap"] = colormap
        if rescale is not None:
            js_options["rescaleMin"] = rescale[0]
            js_options["rescaleMax"] = rescale[1]
        if nodata is not None:
            js_options["nodata"] = nodata

        self.call_js_method("addCOGLayer", name=layer_name, url=url, options=js_options)
        self._layers = {
            **self._layers,
            layer_name: {
                "id": layer_name,
                "type": "cog",
                "opacity": float(eff_opacity),
                "visible": bool(eff_visible),
            },
        }
        if not eff_visible:
            self.set_visibility(layer_name, False)
        return LayerHandle(self, layer_name)

    def remove_layer(self, layer_id: str) -> None:
        """Remove a layer by name or ID."""
        lid = str(layer_id)
        if lid in self._layers:
            layers = dict(self._layers)
            del layers[lid]
            self._layers = layers
        self.call_js_method("removeLayer", lid)

    def set_visibility(self, layer_id: str, visible: bool) -> None:
        """Show or hide a layer by name or ID."""
        lid = str(layer_id)
        self._update_layer_meta(lid, visible=bool(visible))
        self.call_js_method("setVisibility", lid, bool(visible))

    def set_opacity(self, layer_id: str, opacity: float) -> None:
        """Set a layer's opacity (0 to 1) by name or ID."""
        lid = str(layer_id)
        self._validate_opacity(opacity)
        self._update_layer_meta(lid, opacity=float(opacity))
        self.call_js_method("setOpacity", lid, float(opacity))

    def set_layer_style(self, layer_id: str, style: dict[str, Any]) -> None:
        """Apply a GeoLibre style patch dict to a layer."""
        lid = str(layer_id)
        self._update_layer_meta(lid, style=dict(style))
        self.call_js_method("setLayerStyle", lid, style)

    def set_filter(
        self,
        layer_id: str,
        expression: list[Any] | str | None | _UnsetType = _UNSET,
        *,
        filter: list[Any] | str | None | _UnsetType = _UNSET,
    ) -> None:
        """Apply or clear (``None``) a MapLibre filter expression on a layer."""
        if expression is _UNSET and filter is _UNSET:
            raise TypeError(
                "set_filter() missing required argument: 'expression' (or 'filter')"
            )
        if expression is not _UNSET and filter is not _UNSET:
            raise ValueError("Pass either 'filter' or 'expression', not both")
        resolved = filter if filter is not _UNSET else expression
        lid = str(layer_id)
        self._update_layer_meta(lid, filter=resolved)
        self.call_js_method("setFilter", lid, resolved)

    def set_labels(self, layer_id: str, labels: dict[str, Any]) -> None:
        """Update label styling for a vector layer."""
        self.call_js_method("setLabels", str(layer_id), labels)

    # -------------------------------------------------------------------------
    # GeoLibre-Specific Methods
    # -------------------------------------------------------------------------

    def load_project(self, project: str | Path | dict[str, Any]) -> None:
        """Load a ``.geolibre.json`` project from a URL, local file, or dict.

        Does not overwrite the constructor's startup ``project_url`` /
        ``project_data`` traits so replayed ``to_html()`` exports reproduce
        earlier calls in order before applying this load.
        """
        url, data = self._resolve_project_input(project)
        if data:
            self.call_js_method("loadProject", project=data)
        else:
            self.call_js_method("loadProject", url=url)

    def set_renderer(self, renderer: str) -> None:
        """Switch GeoLibre's active rendering engine.

        Args:
            renderer: One of ``"maplibre"``, ``"cesium"``, ``"mapbox"``,
                or ``"arcgis"``.
        """
        if renderer not in _VALID_RENDERERS:
            raise ValueError(
                f"Invalid renderer {renderer!r}. Expected one of {_VALID_RENDERERS}."
            )
        self.renderer = renderer
        self.call_js_method("setRenderer", renderer)

    def set_control_visible(
        self,
        control: str,
        visible: bool = True,
        options: dict[str, Any] | None = None,
    ) -> None:
        """Show or hide a GeoLibre UI panel or map control."""
        kwargs: dict[str, Any] = {}
        if options is not None:
            kwargs["options"] = options
        self.call_js_method("setControlVisible", control, visible, **kwargs)

    def call_command(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        call_key: str | None = None,
        timeout: float | None = None,
    ) -> None:
        """Invoke any GeoLibre scripting API command over the postMessage bridge.

        Runs detached from the serial UI call queue so long-running operations
        such as ``runAlgorithm`` or ``runWhiteboxTool`` do not block subsequent
        map calls. Results are stored in
        ``self._command_results[call_key or method]`` (retaining up to the 32
        most recent keys) and emitted as ``command_result`` events.

        Args:
            method: GeoLibre scripting API method name (for example
                ``"listLayers"``, ``"getDrawnFeatures"``, ``"runAlgorithm"``,
                or ``"runWhiteboxTool"``).
            params: Optional parameters dict for the command.
            call_key: Optional key under which to store the command result.
            timeout: Optional timeout in seconds (defaults to 30 seconds; pass
                a larger value such as ``300`` for long-running processing tools
                or ``0`` to disable the timeout).
        """
        kwargs: dict[str, Any] = {
            "command": method,
            "params": params or {},
            "callKey": call_key or method,
        }
        if timeout is not None:
            kwargs["timeoutMs"] = int(timeout * 1000)
        self.call_js_method("callCommand", **kwargs)

    # -------------------------------------------------------------------------
    # Project Serialization
    # -------------------------------------------------------------------------

    def to_dict(self, include_calls: bool = True) -> dict[str, Any]:
        """Serialize the GeoLibreMap widget including startup project/data state."""
        spec = super().to_dict(include_calls=include_calls)
        spec["geolibre_options"] = {
            "app_url": _redact_url_secrets(str(self.app_url)),
            "layout": str(self.layout),
            "maponly": bool(self.maponly),
            "theme": str(self.theme),
            "renderer": str(self.renderer),
            "project_url": _redact_url_secrets(str(self.project_url)),
            "project_data": _redact_sensitive_mapping(dict(self.project_data)),
            "initial_data": _redact_sensitive_value(list(self.initial_data)),
            "crs": str(self.crs),
            "plugins": list(self.plugins),
            "extra_params": _redact_sensitive_mapping(dict(self.extra_params)),
            "_initial_view": dict(self._initial_view),
        }
        return spec

    @classmethod
    def from_dict(
        cls,
        spec: dict[str, Any],
        *,
        allow_plugins: bool = False,
    ) -> GeoLibreMap:
        """Reconstruct a ``GeoLibreMap`` from a serialized project spec."""
        widget = super().from_dict(spec, allow_plugins=allow_plugins)
        assert isinstance(widget, GeoLibreMap)
        opts = spec.get("geolibre_options")
        if isinstance(opts, dict):
            if opts.get("app_url"):
                widget.app_url = validate_http_url_scheme(str(opts["app_url"]))
            if "layout" in opts:
                widget.layout = str(opts["layout"])
            if "maponly" in opts:
                widget.maponly = bool(opts["maponly"])
            if "theme" in opts:
                widget.theme = str(opts["theme"])
            if "renderer" in opts:
                widget.renderer = str(opts["renderer"])
            if "project_url" in opts:
                widget.project_url = str(opts["project_url"])
            if isinstance(opts.get("project_data"), dict):
                widget.project_data = dict(opts["project_data"])
            if isinstance(opts.get("initial_data"), list):
                widget.initial_data = list(opts["initial_data"])
            if "crs" in opts:
                widget.crs = str(opts["crs"])
            if isinstance(opts.get("plugins"), list):
                widget.plugins = list(opts["plugins"])
            if isinstance(opts.get("extra_params"), dict):
                widget.extra_params = dict(opts["extra_params"])
            if isinstance(opts.get("_initial_view"), dict):
                widget._initial_view = dict(opts["_initial_view"])
        return widget

    # -------------------------------------------------------------------------
    # HTML Export
    # -------------------------------------------------------------------------

    def _generate_html_template(self) -> str:
        """Generate standalone HTML for the map using the built GeoLibre bundle."""
        state = {
            "center": self.center,
            "zoom": self.zoom,
            "bearing": self.bearing,
            "pitch": self.pitch,
            "width": self.width,
            "height": self.height,
            "app_url": _redact_url_secrets(self.app_url),
            "layout": self.layout,
            "maponly": self.maponly,
            "theme": self.theme,
            "renderer": self.renderer,
            "project_url": _redact_url_secrets(self.project_url),
            "project_data": _redact_sensitive_mapping(dict(self.project_data)),
            "initial_data": _redact_sensitive_value(list(self.initial_data)),
            "crs": self.crs,
            "plugins": self.plugins,
            "extra_params": _redact_sensitive_mapping(dict(self.extra_params)),
            "_initial_view": self._initial_view,
            "_view_sync_seq": self._view_sync_seq,
            "layers": _redact_sensitive_mapping(dict(self._layers)),
            "controls": _redact_sensitive_mapping(dict(self._controls)),
            "js_calls": _redact_calls(self._get_export_js_calls()),
        }
        return self._generate_bundle_html(state)
