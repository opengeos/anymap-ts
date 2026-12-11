"""GeoLibre map widget implementation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import traitlets

from .base import MapWidget
from .basemaps import get_basemap_url
from .utils import get_bounds, to_geojson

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
    _command_results = traitlets.Dict({}).tag(sync=True)

    def __init__(
        self,
        center: Tuple[float, float] = (0.0, 0.0),
        zoom: float = 2.0,
        width: str = "100%",
        height: str = "600px",
        bearing: float = 0.0,
        pitch: float = 0.0,
        app_url: str = DEFAULT_GEOLIBRE_APP_URL,
        layout: str = "",
        maponly: bool = False,
        theme: str = "",
        renderer: str = "maplibre",
        project: Optional[Union[str, Path, Dict[str, Any]]] = None,
        data: Optional[Union[str, Sequence[str]]] = None,
        crs: str = "",
        plugins: Optional[Sequence[str]] = None,
        extra_params: Optional[Dict[str, Union[str, int, float, bool]]] = None,
        **kwargs,
    ):
        """Initialize a GeoLibre map widget.

        Args:
            center: Map center as ``(longitude, latitude)``.
            zoom: Initial zoom level.
            width: Widget width as a CSS string.
            height: Widget height as a CSS string.
            bearing: Initial camera bearing in degrees.
            pitch: Initial camera pitch in degrees.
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

        project_url = ""
        project_data: Dict[str, Any] = {}
        if project is not None:
            project_url, project_data = self._resolve_project_input(project)

        initial_data: List[str] = []
        if data is not None:
            if isinstance(data, str):
                initial_data = [data]
            else:
                initial_data = [str(item) for item in data]

        super().__init__(
            center=list(center),
            zoom=zoom,
            width=width,
            height=height,
            bearing=bearing,
            pitch=pitch,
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
            **kwargs,
        )

    @staticmethod
    def _resolve_project_input(
        project: Union[str, Path, Dict[str, Any]],
    ) -> Tuple[str, Dict[str, Any]]:
        """Resolve a project URL, local file path, or dict into ``(url, dict)``."""
        if isinstance(project, dict):
            return ("", project)
        if isinstance(project, Path):
            with open(project, encoding="utf-8") as f:
                return ("", json.load(f))
        if isinstance(project, str):
            stripped = project.strip()
            if stripped.startswith(("http://", "https://")):
                return (stripped, {})
            path = Path(stripped)
            if path.is_file():
                with open(path, encoding="utf-8") as f:
                    return ("", json.load(f))
            raise FileNotFoundError(
                f"GeoLibre project path does not exist and is not an http(s) URL: {project!r}"
            )
        raise TypeError(
            "project must be a dict, a local .geolibre.json path, or an http(s) URL"
        )

    # -------------------------------------------------------------------------
    # View / Camera Methods
    # -------------------------------------------------------------------------

    def set_view(
        self,
        center: Optional[Tuple[float, float]] = None,
        zoom: Optional[float] = None,
        bearing: Optional[float] = None,
        pitch: Optional[float] = None,
    ) -> None:
        """Set the map camera view directly.

        Args:
            center: Optional ``(longitude, latitude)`` pair.
            zoom: Optional zoom level.
            bearing: Optional bearing in degrees.
            pitch: Optional pitch in degrees.
        """
        params: Dict[str, Any] = {}
        if center is not None:
            self.center = list(center)
            params["center"] = list(center)
        if zoom is not None:
            self.zoom = zoom
            params["zoom"] = zoom
        if bearing is not None:
            self.bearing = bearing
            params["bearing"] = bearing
        if pitch is not None:
            self.pitch = pitch
            params["pitch"] = pitch
        if params:
            self.call_js_method("setView", **params)

    def fly_to(
        self,
        lng: float,
        lat: float,
        zoom: Optional[float] = None,
        bearing: Optional[float] = None,
        pitch: Optional[float] = None,
        duration: Optional[int] = None,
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
        kwargs: Dict[str, Any] = {}
        if zoom is not None:
            kwargs["zoom"] = zoom
        if bearing is not None:
            kwargs["bearing"] = bearing
        if pitch is not None:
            kwargs["pitch"] = pitch
        if duration is not None:
            kwargs["duration"] = duration
        self.call_js_method("flyTo", lng, lat, **kwargs)

    def fit_bounds(self, bounds: Sequence[float]) -> None:
        """Fit the camera to ``[west, south, east, north]`` bounds.

        Args:
            bounds: Bounding box as ``[west, south, east, north]``.
        """
        if len(bounds) != 4:
            raise ValueError(
                "bounds must contain 4 numbers: [west, south, east, north]"
            )
        self.call_js_method("fitBounds", list(bounds))

    def zoom_to_layer(self, layer_id: str) -> None:
        """Zoom the map to the extent of a layer by name or ID."""
        self.call_js_method("zoomToLayer", layer_id)

    # -------------------------------------------------------------------------
    # Data & Layer Methods
    # -------------------------------------------------------------------------

    def add_geojson(
        self,
        data: Any,
        name: Optional[str] = None,
        style: Optional[Dict[str, Any]] = None,
        fit_bounds: bool = True,
    ) -> None:
        """Add a GeoJSON layer (dict, file path, GeoDataFrame, etc.).

        Args:
            data: GeoJSON dict, file path, GeoDataFrame, or ``__geo_interface__`` object.
            name: Layer name.
            style: Optional GeoLibre layer style patch dict.
            fit_bounds: Whether to fit the map to the layer's bounds.
        """
        geojson = to_geojson(data)
        layer_name = name or f"geojson-{len(self._layers)}"
        bounds = get_bounds(geojson) if fit_bounds else None

        self._layers = {
            **self._layers,
            layer_name: {"id": layer_name, "type": "geojson", "visible": True},
        }
        kwargs: Dict[str, Any] = {
            "name": layer_name,
            "data": geojson,
            "fitBounds": fit_bounds,
        }
        if style is not None:
            kwargs["style"] = style
        if bounds is not None:
            kwargs["bounds"] = bounds
        self.call_js_method("addGeoJSON", **kwargs)

    def add_vector(
        self,
        data: Any,
        name: Optional[str] = None,
        style: Optional[Dict[str, Any]] = None,
        fit_bounds: bool = True,
    ) -> None:
        """Add vector data (alias for :meth:`add_geojson`)."""
        self.add_geojson(data, name=name, style=style, fit_bounds=fit_bounds)

    def add_tile_layer(
        self,
        url: str,
        name: Optional[str] = None,
        attribution: str = "",
        opacity: float = 1.0,
        min_zoom: Optional[int] = None,
        max_zoom: Optional[int] = None,
        tile_size: Optional[int] = None,
    ) -> None:
        """Add an XYZ raster tile layer.

        Args:
            url: Tile URL template (for example ``https://tile.openstreetmap.org/{z}/{x}/{y}.png``).
            name: Layer name.
            attribution: Optional attribution string.
            opacity: Layer opacity between 0 and 1.
            min_zoom: Optional minimum zoom level.
            max_zoom: Optional maximum zoom level.
            tile_size: Optional tile size in pixels.
        """
        layer_name = name or f"tiles-{len(self._layers)}"
        self._layers = {
            **self._layers,
            layer_name: {"id": layer_name, "type": "raster", "visible": True},
        }
        kwargs: Dict[str, Any] = {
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

    def add_basemap(
        self,
        basemap: str = "OpenStreetMap",
        name: Optional[str] = None,
        attribution: Optional[str] = None,
        opacity: float = 1.0,
    ) -> None:
        """Set a basemap style URL or add an XYZ basemap layer.

        If ``basemap`` looks like a style JSON URL (ending in ``.json`` or
        containing ``style``), GeoLibre's active basemap style is updated via
        ``setBasemap``. Otherwise it resolves ``basemap`` via
        :func:`anymap_ts.basemaps.get_basemap_url` and adds it as a tile layer.

        Args:
            basemap: Basemap provider name (for example ``"OpenStreetMap"`` or
                ``"CartoDB.DarkMatter"``), a MapLibre style JSON URL, or an XYZ
                tile URL template.
            name: Optional layer name when adding an XYZ tile basemap.
            attribution: Optional attribution text.
            opacity: Layer opacity between 0 and 1 (for XYZ tile basemaps).
        """
        stripped = basemap.strip()
        if stripped.startswith(("http://", "https://", "/")) and "{z}" not in stripped:
            self.call_js_method("addBasemap", url=stripped)
            return

        try:
            url, default_attribution = get_basemap_url(stripped)
        except (ValueError, KeyError):
            url = stripped
            default_attribution = ""

        self.add_tile_layer(
            url=url,
            name=name or stripped,
            attribution=attribution if attribution is not None else default_attribution,
            opacity=opacity,
        )

    def add_cog_layer(
        self,
        url: str,
        name: Optional[str] = None,
        colormap: Optional[str] = None,
        rescale: Optional[Tuple[float, float]] = None,
        nodata: Optional[float] = None,
        opacity: float = 1.0,
        fit_bounds: bool = True,
    ) -> None:
        """Add a Cloud-Optimized GeoTIFF (COG) layer.

        Args:
            url: Public HTTP(S) URL to the COG file.
            name: Layer name.
            colormap: Optional colormap name (for example ``"viridis"``).
            rescale: Optional ``(min, max)`` rescale range.
            nodata: Optional nodata value.
            opacity: Layer opacity between 0 and 1.
            fit_bounds: Whether to zoom to the COG extent on load.
        """
        layer_name = name or f"cog-{len(self._layers)}"
        options: Dict[str, Any] = {"opacity": opacity, "zoomTo": fit_bounds}
        if colormap is not None:
            options["colormap"] = colormap
        if rescale is not None:
            options["rescaleMin"] = rescale[0]
            options["rescaleMax"] = rescale[1]
        if nodata is not None:
            options["nodata"] = nodata

        self._layers = {
            **self._layers,
            layer_name: {"id": layer_name, "type": "cog", "visible": True},
        }
        self.call_js_method("addCOGLayer", name=layer_name, url=url, options=options)

    def remove_layer(self, layer_id: str) -> None:
        """Remove a layer by name or ID."""
        if layer_id in self._layers:
            layers = dict(self._layers)
            del layers[layer_id]
            self._layers = layers
        self.call_js_method("removeLayer", layer_id)

    def set_visibility(self, layer_id: str, visible: bool) -> None:
        """Show or hide a layer by name or ID."""
        self.call_js_method("setVisibility", layer_id, visible)

    def set_opacity(self, layer_id: str, opacity: float) -> None:
        """Set a layer's opacity (0 to 1) by name or ID."""
        self.call_js_method("setOpacity", layer_id, opacity)

    def set_layer_style(self, layer_id: str, style: Dict[str, Any]) -> None:
        """Apply a GeoLibre style patch dict to a layer."""
        self.call_js_method("setLayerStyle", layer_id, style)

    def set_filter(
        self,
        layer_id: str,
        expression: Optional[Union[List[Any], str]],
    ) -> None:
        """Apply or clear (``None``) a MapLibre filter expression on a layer."""
        self.call_js_method("setFilter", layer_id, expression)

    def set_labels(self, layer_id: str, labels: Dict[str, Any]) -> None:
        """Update label styling for a vector layer."""
        self.call_js_method("setLabels", layer_id, labels)

    # -------------------------------------------------------------------------
    # GeoLibre-Specific Methods
    # -------------------------------------------------------------------------

    def load_project(self, project: Union[str, Path, Dict[str, Any]]) -> None:
        """Load a ``.geolibre.json`` project from a URL, local file, or dict."""
        url, data = self._resolve_project_input(project)
        if data:
            self.project_data = data
            self.call_js_method("loadProject", project=data)
        else:
            self.project_url = url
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
        options: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Show or hide a GeoLibre UI panel or map control."""
        kwargs: Dict[str, Any] = {}
        if options is not None:
            kwargs["options"] = options
        self.call_js_method("setControlVisible", control, visible, **kwargs)

    def call_command(
        self,
        method: str,
        params: Optional[Dict[str, Any]] = None,
        call_key: Optional[str] = None,
    ) -> None:
        """Invoke any GeoLibre scripting API command over the postMessage bridge.

        Results are stored in ``self._command_results[call_key or method]`` and
        emitted as ``command_result`` events.

        Args:
            method: GeoLibre scripting API method name (for example
                ``"listLayers"``, ``"getDrawnFeatures"``, ``"runAlgorithm"``,
                or ``"runWhiteboxTool"``).
            params: Optional parameters dict for the command.
            call_key: Optional key under which to store the command result.
        """
        self.call_js_method(
            "callCommand",
            command=method,
            params=params or {},
            callKey=call_key or method,
        )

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
            "app_url": self.app_url,
            "layout": self.layout,
            "maponly": self.maponly,
            "theme": self.theme,
            "renderer": self.renderer,
            "project_url": self.project_url,
            "project_data": self.project_data,
            "initial_data": self.initial_data,
            "crs": self.crs,
            "plugins": self.plugins,
            "extra_params": self.extra_params,
            "layers": self._layers,
            "js_calls": self._js_calls,
        }
        return self._generate_bundle_html(state)
