"""Mapbox GL JS map widget implementation."""

from __future__ import annotations

import os
import warnings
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
from .basemaps import get_basemap_url
from .handles import LayerHandle, VideoLayerHandle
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
    DeckNamespace,
    DrawNamespace,
    LidarNamespace,
    MapboxControlsNamespace,
)
from .ogc import OGCMixin
from .options import ControlGridOptions, RasterRenderOptions, resolve_alias
from .styling import (
    normalize_colormap_colors,
    normalize_colormap_stops,
    resolve_vector_style,
)
from .typing import ClassificationMethod, ColormapName, ControlPosition, LayerType
from .utils import (
    fetch_geojson,
    get_bounds,
    get_default_paint,
    infer_layer_type,
    to_geojson,
)

# Path to bundled static assets
STATIC_DIR = Path(__file__).parent / "static"


def get_mapbox_token() -> str:
    """Get Mapbox access token from environment variable.

    Returns:
        Mapbox access token string, or empty string if not set.
    """
    return os.environ.get("MAPBOX_TOKEN", "")


class MapboxMap(
    DataPipelineMixin,
    GLControlsMixin,
    GLLayersMixin,
    GLDeckOverlayMixin,
    LidarMixin,
    AnimationMixin,
    OGCMixin,
    MapWidget,
):
    """Interactive map widget using Mapbox GL JS.

    This class provides a Python interface to Mapbox GL JS maps with
    full bidirectional communication through anywidget.

    Note:
        Requires a Mapbox access token. Set via MAPBOX_TOKEN environment
        variable or pass directly to the constructor.

    Example:
        >>> from anymap_ts import MapboxMap
        >>> m = MapboxMap(center=[-122.4, 37.8], zoom=10)
        >>> m.add_basemap("mapbox://styles/mapbox/streets-v12")
        >>> m
    """

    # ESM module for frontend
    _esm = STATIC_DIR / "mapbox.js"
    _css = STATIC_DIR / "mapbox.css"

    _serialized_traits = ("antialias", "double_click_zoom")
    _secret_traits = ("access_token",)
    _from_dict_disable_default_controls = True

    @classmethod
    def _cdn_asset_paths(cls) -> tuple[str | None, str | None, str | None]:
        """Use the code-split Mapbox CDN entry with flat-bundle fallback."""
        js_name, css_name, _ = super()._cdn_asset_paths()
        if js_name != "mapbox.js":
            return (js_name, css_name, None)
        return ("cdn/mapbox.js", css_name, "mapbox.js")

    # Mapbox-specific traits
    access_token = traitlets.Unicode("").tag(sync=True)
    bearing = traitlets.Float(0.0).tag(sync=True)
    pitch = traitlets.Float(0.0).tag(sync=True)
    antialias = traitlets.Bool(True).tag(sync=True)
    double_click_zoom = traitlets.Bool(True).tag(sync=True)

    # Layer tracking
    _layer_dict = traitlets.Dict({}).tag(sync=True)

    def __init__(
        self,
        center: tuple[float, float] = (0.0, 0.0),
        zoom: float = 2.0,
        width: str = "100%",
        height: str = "600px",
        style: str = "mapbox://styles/mapbox/streets-v12",
        bearing: float = 0.0,
        pitch: float = 0.0,
        max_pitch: float = 85.0,
        access_token: str | None = None,
        controls: dict[str, Any] | None = None,
        **kwargs,
    ):
        """Initialize a Mapbox map.

        Args:
            center: Map center as (longitude, latitude).
            zoom: Initial zoom level.
            width: Map width as CSS string.
            height: Map height as CSS string.
            style: Mapbox style URL (e.g., "mapbox://styles/mapbox/streets-v12").
            bearing: Map bearing in degrees.
            pitch: Map pitch in degrees.
            max_pitch: Maximum pitch angle in degrees (default: 85).
            access_token: Mapbox access token. If None, reads from MAPBOX_TOKEN env var.
            controls: Dict of controls to add (e.g., {"navigation": True}).
            **kwargs: Additional widget arguments.
        """
        # Get access token
        token = access_token or get_mapbox_token()
        if not token:
            print(
                "Warning: No Mapbox access token provided. "
                "Set MAPBOX_TOKEN environment variable or pass access_token parameter."
            )

        self._include_api_key_in_html: bool = False

        super().__init__(
            center=list(center),
            zoom=zoom,
            width=width,
            height=height,
            style=style,
            bearing=bearing,
            pitch=pitch,
            max_pitch=max_pitch,
            access_token=token,
            **kwargs,
        )

        # Initialize layer dictionary
        self._layer_dict = {"Background": []}

        # Storage for auto-discovered PMTiles layer styles
        self._pmtiles_styles: dict[str, list[dict[str, Any]]] = {}

        # Add default controls
        if controls is None:
            controls = {"navigation": True, "fullscreen": True}

        for control_name, config in controls.items():
            if config:
                self.add_control(
                    control_name, **(config if isinstance(config, dict) else {})
                )

    # -------------------------------------------------------------------------
    # Bound Accessor Namespaces
    # -------------------------------------------------------------------------

    @property
    def deck(self) -> DeckNamespace:
        """Bound accessor for deck.gl overlay layers (``m.deck.*``)."""
        ns: DeckNamespace | None = self.__dict__.get("_deck_ns")
        if ns is None:
            ns = DeckNamespace(self)
            self.__dict__["_deck_ns"] = ns
        return ns

    @property
    def controls(self) -> MapboxControlsNamespace:
        """Bound accessor for map controls, legends, and UI panels (``m.controls.*``)."""
        ns: MapboxControlsNamespace | None = self.__dict__.get("_controls_ns")
        if ns is None:
            ns = MapboxControlsNamespace(self)
            self.__dict__["_controls_ns"] = ns
        return ns

    @property
    def draw(self) -> DrawNamespace:
        """Bound accessor for drawing controls and drawn features (``m.draw.*``)."""
        ns: DrawNamespace | None = self.__dict__.get("_draw_ns")
        if ns is None:
            ns = DrawNamespace(self)
            self.__dict__["_draw_ns"] = ns
        return ns

    @property
    def lidar(self) -> LidarNamespace:
        """Bound accessor for LiDAR point cloud layers and controls (``m.lidar.*``)."""
        ns: LidarNamespace | None = self.__dict__.get("_lidar_ns")
        if ns is None:
            ns = LidarNamespace(self)
            self.__dict__["_lidar_ns"] = ns
        return ns

    @property
    def animation(self) -> AnimationNamespace:
        """Bound accessor for route animations (``m.animation.*``)."""
        ns: AnimationNamespace | None = self.__dict__.get("_animation_ns")
        if ns is None:
            ns = AnimationNamespace(self)
            self.__dict__["_animation_ns"] = ns
        return ns

    def set_access_token(self, token: str) -> None:
        """Set the Mapbox access token.

        Args:
            token: Mapbox access token.
        """
        self.access_token = token

    # -------------------------------------------------------------------------
    # Basemap Methods
    # -------------------------------------------------------------------------

    def add_basemap(
        self,
        basemap: str = "mapbox://styles/mapbox/streets-v12",
        attribution: str | None = None,
        **kwargs,
    ) -> LayerHandle | None:
        """Add a basemap layer.

        For Mapbox styles, use the style URL format:
        - "mapbox://styles/mapbox/streets-v12"
        - "mapbox://styles/mapbox/satellite-v9"
        - "mapbox://styles/mapbox/satellite-streets-v12"
        - "mapbox://styles/mapbox/light-v11"
        - "mapbox://styles/mapbox/dark-v11"
        - "mapbox://styles/mapbox/outdoors-v12"

        Or use XYZ tile URLs for custom basemaps.

        Args:
            basemap: Mapbox style URL or XYZ tile URL.
            attribution: Custom attribution text.
            **kwargs: Additional options.

        Returns:
            :class:`~anymap_ts.handles.LayerHandle` when an XYZ basemap layer is
            added, or ``None`` when switching the map style to a ``mapbox://`` URL.
        """
        # If it's a Mapbox style URL, set it as the map style
        if basemap.startswith("mapbox://"):
            self.style = basemap
            return None

        # Otherwise, treat as XYZ tile URL
        try:
            url, default_attribution = get_basemap_url(basemap)
        except (ValueError, KeyError):
            url = basemap
            default_attribution = ""

        layer_id = f"basemap-{basemap}"
        self.call_js_method(
            "addBasemap",
            url,
            attribution=attribution or default_attribution,
            name=basemap,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "basemap",
                "name": basemap,
                "url": url,
                "visible": True,
            },
        }
        # Track in layer dict
        basemaps = self._layer_dict.get("Basemaps", [])
        if basemap not in basemaps:
            self._layer_dict = {
                **self._layer_dict,
                "Basemaps": basemaps + [basemap],
            }
        return self.layer(layer_id)

    # -------------------------------------------------------------------------
    # Vector Data Methods
    # -------------------------------------------------------------------------

    def _apply_vector_interactivity(
        self,
        layer_id: str,
        tooltip: bool | list[str] | str | None,
        popup: bool | list[str] | str | None,
        hover: bool,
        *,
        layer_type: str | None = None,
    ) -> None:
        """Attach optional declarative tooltip, popup, and hover highlight to a layer."""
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
            if layer_type == "line":
                self.add_hover_effect(
                    layer_id,
                    highlight_color="#ffd166",
                    highlight_outline_width=4,
                )
            else:
                self.add_hover_effect(
                    layer_id,
                    highlight_color="#ffd166",
                    highlight_opacity=0.85,
                )

    @staticmethod
    def _ensure_feature_ids(geojson: dict[str, Any]) -> dict[str, Any]:
        """Return GeoJSON with missing feature IDs populated without overwriting supplied IDs."""
        gtype = geojson.get("type")
        if gtype == "Feature":
            if geojson.get("id") is None:
                return {**geojson, "id": 0}
            return geojson
        if gtype != "FeatureCollection":
            return geojson
        features = geojson.get("features")
        if not isinstance(features, list):
            return geojson
        if not any(isinstance(f, dict) and f.get("id") is None for f in features):
            return geojson
        used_ids = {
            f.get("id")
            for f in features
            if isinstance(f, dict) and f.get("id") is not None
        }
        next_id = 0
        updated: list[Any] = []
        for feat in features:
            if isinstance(feat, dict) and feat.get("id") is None:
                while next_id in used_ids:
                    next_id += 1
                updated.append({**feat, "id": next_id})
                used_ids.add(next_id)
                next_id += 1
            else:
                updated.append(feat)
        return {**geojson, "features": updated}

    def add_vector(
        self,
        data: Any,
        layer_type: LayerType | None = None,
        paint: dict | None = None,
        name: str | None = None,
        fit_bounds: bool = True,
        *,
        before_id: str | None = None,
        opacity: float | None = None,
        visible: bool = True,
        encoding: Any | None = None,
        color: str | None = None,
        colormap: ColormapName | str | None = None,
        classification: ClassificationMethod | None = None,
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
        Mapbox ``paint`` dict or declarative styling shorthands (``color``,
        ``encoding``, ``colormap``, ``classification``, ``k``, ``opacity``,
        ``tooltip``, ``popup``, ``hover``, ``legend``).

        Args:
            data: GeoJSON dict, GeoDataFrame, URL, local file path, or
                :class:`~anymap_ts.explore.Layer`.
            layer_type: Mapbox layer type ('circle', 'line', 'fill', 'symbol').
            paint: Mapbox paint properties.
            name: Layer name.
            fit_bounds: Whether to fit map to data bounds.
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
            **kwargs: Additional layer options.
        """
        from .explore import Encoding as ExploreEncoding
        from .explore import Layer as ExploreLayer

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
            default_enc = ExploreEncoding()
            if color is None and encoding.color is not None:
                color = encoding.color
            if colormap is None and (
                encoding.color is not None or encoding.cmap != default_enc.cmap
            ):
                colormap = encoding.cmap
            if opacity is None and encoding.opacity != default_enc.opacity:
                opacity = encoding.opacity
            if k is None and (
                encoding.color is not None or encoding.k != default_enc.k
            ):
                k = encoding.k
            if classification is None and encoding.scheme:
                normalized_scheme = (
                    "quantile" if encoding.scheme == "quantiles" else encoding.scheme
                )
                classification = normalized_scheme  # type: ignore[assignment]

        resolved_classification: ClassificationMethod = (
            classification if classification is not None else "quantile"
        )
        resolved_k: int = k if k is not None else 5

        if opacity is not None:
            self._validate_opacity(opacity)

        geojson = to_geojson(data)

        layer_id = name or self._next_id("vector")

        # Handle URL data - fetch GeoJSON to get bounds and infer layer type
        if geojson.get("type") == "url":
            url = geojson["url"]
            geojson = fetch_geojson(url)

        if hover:
            geojson = self._ensure_feature_ids(geojson)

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
                classification=resolved_classification,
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

        self._apply_vector_interactivity(
            layer_id, tooltip, popup, hover, layer_type=resolved_layer_type
        )

        if legend and legend_items:
            self.add_legend(
                title=legend_title or (color if isinstance(color, str) else layer_id),
                labels=[item["label"] for item in legend_items],
                colors=[item["color"] for item in legend_items],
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
        encoding: Any | None = None,
        color: str | None = None,
        colormap: ColormapName | str | None = None,
        classification: ClassificationMethod | None = None,
        k: int | None = None,
        legend: bool = False,
        legend_title: str | None = None,
        tooltip: bool | list[str] | str | None = None,
        popup: bool | list[str] | str | None = None,
        hover: bool = False,
        **kwargs,
    ) -> LayerHandle:
        """Add GeoJSON data to the map.

        Args:
            data: GeoJSON dict or URL to GeoJSON file.
            layer_type: Mapbox layer type.
            paint: Mapbox paint properties.
            name: Layer name.
            fit_bounds: Whether to fit map to data bounds.
            **kwargs: Additional layer options.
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
            encoding=encoding,
            color=color,
            colormap=colormap,
            classification=classification,
            k=k,
            legend=legend,
            legend_title=legend_title,
            tooltip=tooltip,
            popup=popup,
            hover=hover,
            **kwargs,
        )

    # -------------------------------------------------------------------------
    # Raster Data Methods
    # -------------------------------------------------------------------------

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
            url: Tile URL template with {x}, {y}, {z} placeholders.
            name: Layer name.
            attribution: Attribution text.
            min_zoom: Minimum zoom level.
            max_zoom: Maximum zoom level.
            opacity: Layer opacity in ``[0, 1]``.
            visible: Initial layer visibility.
            before_id: Optional existing layer ID to insert this layer before.
            **kwargs: Additional options.
        """
        self._validate_opacity(opacity)
        layer_id = name or self._next_id("tiles")

        js_kwargs: dict[str, Any] = dict(
            name=layer_id,
            attribution=attribution,
            minZoom=min_zoom,
            maxZoom=max_zoom,
            opacity=opacity,
            **kwargs,
        )
        if before_id is not None:
            js_kwargs["beforeId"] = str(before_id)

        self.call_js_method("addTileLayer", url, **js_kwargs)

        # Track layer
        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "raster",
                "source": f"{layer_id}-source",
                "opacity": float(opacity),
                "visible": bool(visible),
            },
        }
        self._add_to_layer_dict(layer_id, "Raster")
        if not visible:
            self.set_visibility(layer_id, False)
        return self.layer(layer_id)

    def add_raster(
        self,
        source: Any,
        name: str | None = None,
        attribution: str = "",
        indexes: list[int] | None = None,
        colormap: ColormapName | str | None = None,
        vmin: float | None = None,
        vmax: float | None = None,
        nodata: float | None = None,
        fit_bounds: bool = True,
        **kwargs,
    ) -> LayerHandle:
        """Add a raster layer from a local file or xarray DataArray."""
        if is_xarray_dataarray(source):
            return self.add_xarray(
                source,
                name=name,
                colormap=colormap or "viridis",
                vmin=vmin,
                vmax=vmax,
                nodata=nodata,
                indexes=indexes,
                fit_bounds=fit_bounds,
                **kwargs,
            )
        try:
            from localtileserver import TileClient
        except ImportError:
            raise ImportError(
                "localtileserver is required for local raster support. "
                "Install with: pip install anymap-ts[raster]"
            )

        client = TileClient(source)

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

        layer_name = name or Path(source).stem

        handle = self.add_tile_layer(
            tile_url,
            name=layer_name,
            attribution=attribution,
            **kwargs,
        )

        if fit_bounds:
            bounds = client.bounds()
            if bounds:
                norm_bounds = [bounds[0], bounds[1], bounds[2], bounds[3]]
                self._update_layer_meta(layer_name, bounds=norm_bounds)
                self.fit_bounds(norm_bounds)
        return handle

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
        visible: bool = True,
        before_id: str | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add a STAC (SpatioTemporal Asset Catalog) layer to the map."""
        if name is not None and layer_id is not None and name != layer_id:
            raise ValueError("Provide either 'name' or 'layer_id', not both")
        if url is None and item is None:
            raise ValueError("Either 'url' or 'item' must be provided")

        if url is not None and item is not None:
            raise ValueError("Provide either 'url' or 'item', not both")

        if item is not None:
            try:
                if hasattr(item, "to_dict") and hasattr(item, "self_href"):
                    stac_url = item.self_href
                    if not stac_url and hasattr(item, "links"):
                        for link in item.links:
                            if link.rel == "self":
                                stac_url = link.href
                                break
                    if not stac_url:
                        raise ValueError("STAC item must have a self_href or self link")
                else:
                    raise ValueError(
                        "Item must be a pystac Item object with to_dict() and self_href"
                    )
            except Exception as e:
                raise ValueError(f"Invalid STAC item: {e}")
        else:
            stac_url = url

        self._validate_opacity(opacity)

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
        tile_url = (
            f"{titiler_endpoint.rstrip('/')}"
            f"/stac/tiles/WebMercatorQuad/{{z}}/{{x}}/{{y}}?{query_string}"
        )

        layer_name = name or layer_id or self._next_id("stac")

        handle = self.add_tile_layer(
            url=tile_url,
            name=layer_name,
            attribution=attribution,
            opacity=opacity,
            visible=visible,
            before_id=before_id,
            **kwargs,
        )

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

        if fit_bounds and item is not None:
            try:
                bbox = item.bbox
                if bbox and len(bbox) == 4:
                    self._update_layer_meta(layer_name, bounds=list(bbox))
                    self.fit_bounds([[bbox[0], bbox[1]], [bbox[2], bbox[3]]])
            except Exception:
                pass
        return handle

    # -------------------------------------------------------------------------
    # COG Layer (deck.gl)
    # -------------------------------------------------------------------------

    def add_heatmap(
        self,
        data: Any,
        weight_property: str | None = None,
        radius: int = 20,
        intensity: float = 1.0,
        colormap: ColormapName | str | list[Any] | None = None,
        opacity: float = 0.8,
        name: str | None = None,
        fit_bounds: bool = True,
        *,
        visible: bool = True,
        before_id: str | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add a heatmap layer to the map."""
        self._validate_opacity(opacity)
        layer_id = name or self._next_id("heatmap")

        geojson = to_geojson(data)

        if geojson.get("type") == "url":
            url = geojson["url"]
            geojson = fetch_geojson(url)

        if colormap is None:
            stops: list[list[Any]] = [
                [0, "rgba(33,102,172,0)"],
                [0.2, "rgb(103,169,207)"],
                [0.4, "rgb(209,229,240)"],
                [0.6, "rgb(253,219,199)"],
                [0.8, "rgb(239,138,98)"],
                [1, "rgb(178,24,43)"],
            ]
        else:
            stops = normalize_colormap_stops(colormap)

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

        for stop, color in stops:
            paint["heatmap-color"].extend([stop, color])

        if weight_property:
            paint["heatmap-weight"] = ["get", weight_property]

        bounds = get_bounds(geojson) if fit_bounds else None

        js_kwargs: dict[str, Any] = dict(
            data=geojson,
            name=layer_id,
            layerType="heatmap",
            paint=paint,
            fitBounds=fit_bounds,
            bounds=bounds,
            **kwargs,
        )
        if before_id is not None:
            js_kwargs["beforeId"] = str(before_id)

        self.call_js_method("addGeoJSON", **js_kwargs)

        layer_meta: dict[str, Any] = {
            "id": layer_id,
            "type": "heatmap",
            "source": f"{layer_id}-source",
            "paint": paint,
            "opacity": float(opacity),
            "visible": bool(visible),
        }
        if bounds is not None:
            layer_meta["bounds"] = bounds
        self._layers = {
            **self._layers,
            layer_id: layer_meta,
        }
        self._add_to_layer_dict(layer_id, "Heatmap")
        if not visible:
            self.set_visibility(layer_id, False)
        return self.layer(layer_id)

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
        """Add a Cloud Optimized GeoTIFF (COG) layer using deck.gl-raster.

        This method renders COG files directly in the browser using GPU-accelerated
        deck.gl rendering with automatic reprojection support.

        Args:
            url: URL to the Cloud Optimized GeoTIFF file.
            name: Layer ID. If None, auto-generated.
            opacity: Layer opacity (0-1).
            visible: Whether layer is visible.
            debug: Show reprojection mesh for debugging.
            debug_opacity: Opacity of debug mesh (0-1).
            max_error: Maximum reprojection error in pixels. Lower values
                create denser mesh for better accuracy.
            fit_bounds: Whether to fit map to COG bounds after loading.
            before_id: ID of layer to insert before.
            **kwargs: Additional COGLayer props.

        Example:
            >>> from anymap_ts import MapboxMap
            >>> m = MapboxMap()
            >>> m.add_cog_layer(
            ...     "https://example.com/landcover.tif",
            ...     name="landcover",
            ...     opacity=0.8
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
        layer_id = name or self._next_id("cog")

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
            beforeId=eff_before_id,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "cog",
                "url": url,
                "opacity": float(eff_opacity),
                "visible": bool(eff_visible),
            },
        }
        self._add_to_layer_dict(layer_id, "Raster")
        return self.layer(layer_id)

    def remove_cog_layer(self, layer_id: str) -> None:
        """Remove a COG layer."""
        self._remove_layer_internal(str(layer_id), "removeCOGLayer")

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
        *,
        visible: bool = True,
        before_id: str | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add a Zarr dataset layer for visualizing multidimensional array data."""
        self._validate_opacity(opacity)
        layer_id = name or self._next_id("zarr")
        resolved_cmap = (
            normalize_colormap_colors(colormap, n=8)
            if colormap is not None
            else ["#000000", "#ffffff"]
        )

        js_kwargs: dict[str, Any] = dict(
            id=layer_id,
            source=url,
            variable=variable,
            colormap=resolved_cmap,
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
        if before_id is not None:
            js_kwargs["beforeId"] = str(before_id)

        self.call_js_method("addZarrLayer", **js_kwargs)

        layer_meta: dict[str, Any] = {
            "id": layer_id,
            "type": "zarr",
            "url": url,
            "variable": variable,
            "opacity": float(opacity),
            "visible": bool(visible),
        }
        if bounds is not None:
            layer_meta["bounds"] = list(bounds)
        self._layers = {
            **self._layers,
            layer_id: layer_meta,
        }
        self._add_to_layer_dict(layer_id, "Raster")
        if not visible:
            self.set_visibility(layer_id, False)
        return self.layer(layer_id)

    def remove_zarr_layer(self, layer_id: str) -> None:
        """Remove a Zarr layer."""
        self._remove_layer_internal(str(layer_id), "removeZarrLayer")

    def update_zarr_layer(
        self,
        layer_id: str,
        selector: dict[str, Any] | None = None,
        clim: tuple[float, float] | None = None,
        colormap: ColormapName | str | list[str] | None = None,
        opacity: float | None = None,
    ) -> None:
        """Update a Zarr layer's properties dynamically."""
        update_kwargs: dict[str, Any] = {"id": str(layer_id)}
        if selector is not None:
            update_kwargs["selector"] = selector
        if clim is not None:
            update_kwargs["clim"] = list(clim)
        if colormap is not None:
            update_kwargs["colormap"] = normalize_colormap_colors(colormap, n=8)
        if opacity is not None:
            self._validate_opacity(opacity)
            update_kwargs["opacity"] = opacity
            self._update_layer_meta(str(layer_id), opacity=float(opacity))
        self.call_js_method("updateZarrLayer", **update_kwargs)

    def add_pmtiles_layer(
        self,
        url: str,
        layer_id: str | None = None,
        style: dict[str, Any] | None = None,
        opacity: float = 1.0,
        visible: bool = True,
        fit_bounds: bool = False,
        source_type: str = "vector",
        prefix: str = "",
        popup: bool | list[str] | str | None = None,
        *,
        name: str | None = None,
        before_id: str | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add a PMTiles layer for efficient vector or raster tile serving.

        When no style is provided for vector PMTiles, the method automatically
        discovers all source layers from the PMTiles metadata and renders each
        one with a distinct color. Geometry types from the metadata determine
        the layer type: Polygon becomes fill, LineString becomes line, and
        Point becomes circle. For text labels and icons, use the symbol layer
        type with layout properties like text-field and icon-image.

        Args:
            url: URL to the PMTiles file.
            layer_id: Layer identifier. If None, auto-generated.
            style: Layer style configuration. If None and source_type is
                "vector", auto-discovers all source layers with distinct colors.
            opacity: Layer opacity (0-1).
            visible: Whether layer is initially visible.
            fit_bounds: Whether to fit map to layer bounds after loading.
            source_type: Source type - "vector" or "raster".
            prefix: Prefix for auto-discovered layer names in the layer
                control. Defaults to empty string (no prefix).
            popup: Configure popups on click. Accepts "all" or True (all
                properties), a list of property names, or an HTML template
                string with {property_name} placeholders. Defaults to None
                (no popup).
            **kwargs: Additional layer options.
        """
        if name is not None and layer_id is not None and name != layer_id:
            raise ValueError("Provide either 'name' or 'layer_id', not both")
        self._validate_opacity(opacity)
        resolved_id = name or layer_id or self._next_id("pmtiles")

        popup_config: dict[str, Any] | None = None
        if popup is True or popup == "all":
            popup_config = {"enabled": True}
        elif isinstance(popup, list):
            popup_config = {"enabled": True, "properties": popup}
        elif isinstance(popup, str):
            popup_config = {"enabled": True, "template": popup}

        js_kwargs: dict[str, Any] = dict(
            url=url,
            id=resolved_id,
            style=style or {},
            opacity=opacity,
            visible=visible,
            fitBounds=fit_bounds,
            sourceType=source_type,
            prefix=prefix,
            popup=popup_config,
            name=resolved_id,
            **kwargs,
        )
        if before_id is not None:
            js_kwargs["beforeId"] = str(before_id)

        self.call_js_method("addPMTilesLayer", **js_kwargs)

        # Listen for auto-discovered styles from JS
        if style is None and source_type == "vector":

            def _on_discovered(data: dict[str, Any]) -> None:
                discovered_id = data.get("layerId", resolved_id)
                self._pmtiles_styles[discovered_id] = data.get("subLayers", [])

            self.on_map_event("pmtiles_layers_discovered", _on_discovered)

        self._layers = {
            **self._layers,
            resolved_id: {
                "id": resolved_id,
                "type": "pmtiles",
                "url": url,
                "source_type": source_type,
                "opacity": float(opacity),
                "visible": bool(visible),
            },
        }
        category = "Vector" if source_type == "vector" else "Raster"
        self._add_to_layer_dict(resolved_id, category)
        return self.layer(resolved_id)

    @property
    def pmtiles_styles(self) -> dict[str, list[dict[str, Any]]]:
        """Get auto-discovered PMTiles layer styles.

        Returns a dict keyed by layer_id, where each value is a list of
        sub-layer dicts containing: id, sourceLayer, geometryType, color,
        type, and paint.

        Returns:
            Dict mapping layer IDs to lists of sub-layer style dicts.
        """
        return dict(self._pmtiles_styles)

    def remove_pmtiles_layer(self, layer_id: str) -> None:
        """Remove a PMTiles layer."""
        lid = str(layer_id)
        self._remove_layer_internal(lid, "removePMTilesLayer")
        self._pmtiles_styles.pop(lid, None)

    # -------------------------------------------------------------------------
    # Terrain Methods (Mapbox-specific)
    # -------------------------------------------------------------------------

    def add_terrain(
        self, exaggeration: float = 1.0, source: str = "mapbox-dem"
    ) -> None:
        """Add 3D terrain to the map.

        Args:
            exaggeration: Terrain exaggeration factor.
            source: Terrain source ID.
        """
        self.call_js_method("addTerrain", source=source, exaggeration=exaggeration)

    def remove_terrain(self) -> None:
        """Remove 3D terrain from the map."""
        self.call_js_method("removeTerrain")

    def add_3d_terrain(
        self, exaggeration: float = 1.0, source: str = "mapbox-dem", **kwargs
    ) -> None:
        """Alias for add_terrain for MapLibre compatibility."""
        self.add_terrain(exaggeration=exaggeration, source=source)

    # -------------------------------------------------------------------------
    # Layer Management
    # -------------------------------------------------------------------------

    def add_layer(
        self,
        layer_id: str,
        layer_type: LayerType | str,
        source: str | dict,
        paint: dict | None = None,
        layout: dict | None = None,
        before_id: str | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add a generic layer to the map.

        Args:
            layer_id: Unique layer identifier.
            layer_type: Mapbox layer type.
            source: Source ID or source configuration dict.
            paint: Paint properties.
            layout: Layout properties.
            before_id: ID of layer to insert before.
            **kwargs: Additional layer options.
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
        lt = layer_config.get("type", "")
        self._add_to_layer_dict(layer_id, "Raster" if lt == "raster" else "Vector")
        return self.layer(layer_id)

    # -------------------------------------------------------------------------
    # Controls
    # -------------------------------------------------------------------------

    def update_colorbar(self, colorbar_id: str | None = None, **kwargs) -> None:
        """Update an existing colorbar's properties."""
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
        key_map = {"bar_thickness": "barThickness", "bar_length": "barLength"}
        for key, value in kwargs.items():
            js_key = key_map.get(key, key)
            js_kwargs[js_key] = value

        self.call_js_method("updateColorbar", **js_kwargs)

        config = dict(self._controls[colorbar_id])
        for key, value in kwargs.items():
            config[key] = value
        self._controls = {**self._controls, colorbar_id: config}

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
        *,
        options: ControlGridOptions | None = None,
        **kwargs,
    ) -> None:
        """Add a ControlGrid with all default tools or a custom subset."""
        opts = options or ControlGridOptions()
        eff_default_controls = (
            opts.default_controls if default_controls is None else default_controls
        )
        eff_exclude = opts.exclude if exclude is None else exclude
        eff_rows = opts.rows if rows is None else rows
        eff_columns = opts.columns if columns is None else columns
        eff_collapsed = opts.collapsed if collapsed is None else collapsed
        eff_collapsible = opts.collapsible if collapsible is None else collapsible
        eff_title = opts.title if title is None else title
        eff_show_rc = (
            opts.show_row_column_controls
            if show_row_column_controls is None
            else show_row_column_controls
        )
        eff_gap = opts.gap if gap is None else gap
        eff_basemap_style_url = (
            opts.basemap_style_url if basemap_style_url is None else basemap_style_url
        )
        eff_exclude_layers = (
            opts.exclude_layers if exclude_layers is None else exclude_layers
        )

        js_kwargs: dict[str, Any] = {
            "position": position,
            "collapsed": eff_collapsed,
            "collapsible": eff_collapsible,
            "showRowColumnControls": eff_show_rc,
            "gap": eff_gap,
            **kwargs,
        }
        if eff_default_controls is not None:
            js_kwargs["defaultControls"] = eff_default_controls
        if eff_exclude is not None:
            js_kwargs["exclude"] = eff_exclude
        if eff_rows is not None:
            js_kwargs["rows"] = eff_rows
        if eff_columns is not None:
            js_kwargs["columns"] = eff_columns
        if eff_title:
            js_kwargs["title"] = eff_title
        if eff_basemap_style_url is not None:
            js_kwargs["basemapStyleUrl"] = eff_basemap_style_url
        if eff_exclude_layers is not None:
            js_kwargs["excludeLayers"] = eff_exclude_layers

        self.call_js_method("addControlGrid", **js_kwargs)
        self._controls = {
            **self._controls,
            "control-grid": {
                "position": position,
                "collapsed": eff_collapsed,
                "collapsible": eff_collapsible,
            },
        }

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
        """Add a floating legend control to the map."""
        if name is not None and legend_id is not None and name != legend_id:
            raise ValueError("Provide either 'name' or 'legend_id', not both")
        if len(labels) != len(colors):
            raise ValueError("Number of labels must match number of colors")

        self._validate_position(position)

        for i, color in enumerate(colors):
            if not isinstance(color, str) or not color.startswith("#"):
                raise ValueError(
                    f"Color at index {i} must be a hex color string (e.g., '#ff0000')"
                )

        resolved_id = name or legend_id or self._next_id("legend")

        legend_items = [
            {"label": label, "color": color} for label, color in zip(labels, colors)
        ]

        self.call_js_method(
            "addLegend",
            id=resolved_id,
            title=title,
            items=legend_items,
            position=position,
            opacity=opacity,
            **kwargs,
        )

        self._controls = {
            **self._controls,
            resolved_id: {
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
        """Update an existing legend's properties."""
        if legend_id not in self._controls:
            raise ValueError(f"Legend '{legend_id}' not found")

        update_params: dict[str, Any] = {"id": legend_id}
        config = dict(self._controls[legend_id])

        if title is not None:
            update_params["title"] = title
            config["title"] = title

        if labels is not None and colors is not None:
            if len(labels) != len(colors):
                raise ValueError("Number of labels must match number of colors")

            legend_items = [
                {"label": label, "color": color} for label, color in zip(labels, colors)
            ]
            update_params["items"] = legend_items
            config["labels"] = labels
            config["colors"] = colors

        elif labels is not None or colors is not None:
            raise ValueError("Both labels and colors must be provided together")

        if opacity is not None:
            update_params["opacity"] = opacity
            config["opacity"] = opacity

        update_params.update(kwargs)
        self.call_js_method("updateLegend", **update_params)
        # Reassign so traitlets syncs the change.
        self._controls = {**self._controls, legend_id: config}

    def add_flatgeobuf(
        self,
        url: str,
        name: str | None = None,
        layer_type: LayerType | None = None,
        paint: dict | None = None,
        fit_bounds: bool = True,
        *,
        opacity: float | None = None,
        visible: bool = True,
        before_id: str | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add a FlatGeobuf layer from a URL."""
        if opacity is not None:
            self._validate_opacity(opacity)
        layer_id = name or self._next_id("flatgeobuf")

        js_kwargs: dict[str, Any] = dict(
            url=url,
            name=layer_id,
            layerType=layer_type,
            paint=paint,
            fitBounds=fit_bounds,
            visible=bool(visible),
            **kwargs,
        )
        if opacity is not None:
            js_kwargs["opacity"] = float(opacity)
        if before_id is not None:
            js_kwargs["beforeId"] = str(before_id)

        self.call_js_method("addFlatGeobuf", **js_kwargs)

        layer_meta: dict[str, Any] = {
            "id": layer_id,
            "type": "flatgeobuf",
            "url": url,
            "visible": bool(visible),
        }
        if opacity is not None:
            layer_meta["opacity"] = float(opacity)
        self._layers = {
            **self._layers,
            layer_id: layer_meta,
        }
        self._add_to_layer_dict(layer_id, "Vector")
        return self.layer(layer_id)

    def remove_flatgeobuf(self, name: str) -> None:
        """Remove a FlatGeobuf layer from the map."""
        lid = str(name)
        if lid in self._layers:
            layers = dict(self._layers)
            del layers[lid]
            self._layers = layers
        self._remove_from_layer_dict(lid)
        self.call_js_method("removeFlatGeobuf", name=lid)

    def add_draw_control(
        self,
        position: ControlPosition = "top-right",
        draw_modes: list[str] | None = None,
        edit_modes: list[str] | None = None,
        collapsed: bool = False,
        **kwargs,
    ) -> None:
        """Add a drawing control."""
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
            },
        }

    def get_draw_data(self) -> dict:
        """Get the current drawn features as GeoJSON (deprecated).

        Deprecated:
            Use ``m.draw_data`` for non-blocking cached state or
            ``await m.get_draw_data_async()`` for a fresh frontend RPC.
        """
        warnings.warn(
            "get_draw_data() uses blocking time.sleep() and is deprecated; "
            "use m.draw_data for cached state or `await m.get_draw_data_async()` "
            "for a fresh frontend RPC.",
            DeprecationWarning,
            stacklevel=2,
        )
        self._call_js_method_ephemeral("getDrawData")
        import time

        time.sleep(0.1)
        return self._draw_data or {"type": "FeatureCollection", "features": []}

    @property
    def draw_data(self) -> dict:
        """Property to access current draw data."""
        return self._draw_data or {"type": "FeatureCollection", "features": []}

    def load_draw_data(self, geojson: dict) -> None:
        """Load GeoJSON features into the drawing layer."""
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
        """Save drawn features to a file."""
        try:
            import geopandas as gpd
        except ImportError:
            raise ImportError(
                "geopandas is required to save draw data. "
                "Install with: pip install anymap-ts[vector]"
            )

        data = self.draw_data
        if not data.get("features"):
            print("No features to save")
            return

        gdf = gpd.GeoDataFrame.from_features(data["features"])
        filepath = Path(filepath)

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
        """Add a clustered point layer."""
        layer_id = name or self._next_id("cluster")

        if cluster_colors is None:
            cluster_colors = ["#51bbd6", "#f1f075", "#f28cb1"]
        if cluster_steps is None:
            cluster_steps = [100, 750]

        if len(cluster_steps) != len(cluster_colors) - 1:
            raise ValueError(
                f"cluster_steps must have {len(cluster_colors) - 1} values "
                f"(one less than cluster_colors), got {len(cluster_steps)}"
            )

        geojson = to_geojson(data)

        if geojson.get("type") == "url":
            url = geojson["url"]
            geojson = fetch_geojson(url)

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

        layer_meta: dict[str, Any] = {
            "id": layer_id,
            "type": "cluster",
            "source": f"{layer_id}-source",
        }
        if bounds is not None:
            layer_meta["bounds"] = bounds
        self._layers = {
            **self._layers,
            layer_id: layer_meta,
        }
        self._add_to_layer_dict(layer_id, "Vector")
        return self.layer(layer_id)

    def remove_cluster_layer(self, layer_id: str) -> None:
        """Remove a cluster layer."""
        self._remove_layer_internal(str(layer_id), "removeClusterLayer")

    def add_choropleth(
        self,
        data: Any,
        column: str,
        cmap: ColormapName | str | None = None,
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
        visible: bool = True,
        before_id: str | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add a choropleth (thematic) map layer."""
        from .utils import (
            build_step_expression,
            compute_breaks,
            get_choropleth_colors,
        )

        layer_name = resolve_alias(name, layer_id, "name", "layer_id") or self._next_id(
            "choropleth"
        )
        effective_cmap = (
            resolve_alias(colormap, cmap, "colormap", "cmap", default="viridis")
            or "viridis"
        )
        effective_opacity = opacity if opacity is not None else fill_opacity
        self._validate_opacity(effective_opacity)

        geojson = to_geojson(data)

        if geojson.get("type") == "url":
            url = geojson["url"]
            geojson = fetch_geojson(url)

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

        effective_k = (
            len(breaks) - 1 if classification == "manual" and breaks is not None else k
        )
        computed_breaks = compute_breaks(values, classification, effective_k, breaks)

        colors = get_choropleth_colors(effective_cmap, len(computed_breaks) - 1)

        step_expr = build_step_expression(column, computed_breaks, colors)

        bounds = get_bounds(geojson) if fit_bounds else None

        js_kwargs: dict[str, Any] = dict(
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
        if before_id is not None:
            js_kwargs["beforeId"] = str(before_id)

        self.call_js_method("addChoropleth", **js_kwargs)

        layer_meta: dict[str, Any] = {
            "id": layer_name,
            "type": "choropleth",
            "source": f"{layer_name}-source",
            "column": column,
            "opacity": float(effective_opacity),
            "visible": bool(visible),
        }
        if bounds is not None:
            layer_meta["bounds"] = bounds
        self._layers = {
            **self._layers,
            layer_name: layer_meta,
        }
        self._add_to_layer_dict(layer_name, "Vector")

        if not visible:
            self.set_visibility(layer_name, False)

        if legend:
            title = legend_title or column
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
        before_id: str | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add 3D building extrusions from vector tiles."""
        if name is not None and layer_id is not None and name != layer_id:
            raise ValueError("Provide either 'name' or 'layer_id', not both")
        layer_name = name or layer_id or "3d-buildings"

        js_kwargs: dict[str, Any] = dict(
            source=source,
            minZoom=min_zoom,
            fillExtrusionColor=fill_extrusion_color,
            fillExtrusionOpacity=fill_extrusion_opacity,
            heightProperty=height_property,
            baseProperty=base_property,
            layerId=layer_name,
            **kwargs,
        )
        if before_id is not None:
            js_kwargs["beforeId"] = str(before_id)

        self.call_js_method("add3DBuildings", **js_kwargs)

        self._layers = {
            **self._layers,
            layer_name: {
                "id": layer_name,
                "type": "fill-extrusion",
                "opacity": float(fill_extrusion_opacity),
            },
        }
        self._add_to_layer_dict(layer_name, "Vector")
        return self.layer(layer_name)

    def set_fog(
        self,
        color: str | None = None,
        high_color: str | None = None,
        low_color: str | None = None,
        horizon_blend: float | None = None,
        range: list[float] | None = None,
        **kwargs,
    ) -> None:
        """Set fog atmospheric effect (Mapbox uses map.setFog() API)."""
        self.call_js_method(
            "setFog",
            color=color,
            highColor=high_color,
            lowColor=low_color,
            horizonBlend=horizon_blend,
            range=range,
            **kwargs,
        )

    def remove_fog(self) -> None:
        """Remove fog atmospheric effects from the map."""
        self.call_js_method("removeFog")

    def add_image_layer(
        self,
        url: str,
        coordinates: list[list[float]] | None = None,
        name: str | None = None,
        opacity: float = 1.0,
        *,
        bounds: list[float] | tuple[float, float, float, float] | None = None,
        visible: bool = True,
        before_id: str | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add a georeferenced image overlay."""
        self._validate_opacity(opacity)
        if coordinates is not None and bounds is not None:
            raise ValueError("Provide either 'coordinates' or 'bounds', not both")
        if coordinates is None:
            if bounds is None:
                raise ValueError("Either 'coordinates' or 'bounds' must be provided")
            norm = _normalize_bounds(bounds)
            w, s, e, n = float(norm[0]), float(norm[1]), float(norm[2]), float(norm[3])
            resolved_coords = [[w, n], [e, n], [e, s], [w, s]]
            resolved_bounds: list[float] = [w, s, e, n]
        else:
            if len(coordinates) != 4:
                raise ValueError(
                    "coordinates must have exactly 4 corner points "
                    "[top-left, top-right, bottom-right, bottom-left]"
                )
            resolved_coords = coordinates
            lngs = [pt[0] for pt in coordinates]
            lats = [pt[1] for pt in coordinates]
            resolved_bounds = [
                float(min(lngs)),
                float(min(lats)),
                float(max(lngs)),
                float(max(lats)),
            ]

        layer_id = name or self._next_id("image")

        js_kwargs: dict[str, Any] = dict(
            id=layer_id,
            url=url,
            coordinates=resolved_coords,
            opacity=opacity,
            **kwargs,
        )
        if before_id is not None:
            js_kwargs["beforeId"] = str(before_id)

        self.call_js_method("addImageLayer", **js_kwargs)

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "image",
                "url": url,
                "coordinates": resolved_coords,
                "bounds": resolved_bounds,
                "opacity": float(opacity),
                "visible": bool(visible),
            },
        }
        self._add_to_layer_dict(layer_id, "Raster")
        if not visible:
            self.set_visibility(layer_id, False)
        return self.layer(layer_id)

    def add_video_layer(
        self,
        urls: list[str],
        coordinates: list[list[float]],
        name: str | None = None,
        opacity: float = 1.0,
        **kwargs,
    ) -> VideoLayerHandle:
        """Add a georeferenced video overlay on the map."""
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

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "video",
                "source": f"{layer_id}-source",
                "opacity": float(opacity),
            },
        }
        self._add_to_layer_dict(layer_id, "Raster")
        return VideoLayerHandle(self, layer_id)

    def remove_video_layer(self, name: str) -> None:
        """Remove a video layer from the map."""
        lid = str(name)
        if lid in self._layers:
            layers = dict(self._layers)
            del layers[lid]
            self._layers = layers
        self._remove_from_layer_dict(lid)
        self.call_js_method("removeVideoLayer", id=lid)

    def play_video(self, name: str) -> None:
        """Start playing a video layer."""
        self.call_js_method("playVideo", id=str(name))

    def pause_video(self, name: str) -> None:
        """Pause a video layer."""
        self.call_js_method("pauseVideo", id=str(name))

    def seek_video(self, name: str, time: float) -> None:
        """Seek to a specific time in a video layer."""
        self.call_js_method("seekVideo", id=str(name), time=time)

    def add_image(self, name: str, url: str) -> None:
        """Load a custom icon image for use in symbol layers."""
        self.call_js_method("addMapImage", name=name, url=url)

    # -------------------------------------------------------------------------
    # Markers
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
        *,
        marker_id: str | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add a single marker to the map."""
        if name is not None and marker_id is not None:
            raise ValueError("Pass either 'name' or 'marker_id', not both")
        resolved_id = name or marker_id or self._next_id("marker")
        allow_html_flag = kwargs.pop("allowHtml", allow_html)

        self.call_js_method(
            "addMarker",
            lng,
            lat,
            id=resolved_id,
            popup=popup,
            tooltip=tooltip,
            color=color,
            draggable=draggable,
            scale=scale,
            popupMaxWidth=popup_max_width,
            tooltipMaxWidth=tooltip_max_width,
            allowHtml=bool(allow_html_flag),
            **kwargs,
        )

        self._layers = {
            **self._layers,
            resolved_id: {
                "id": resolved_id,
                "type": "marker",
                "lngLat": [lng, lat],
            },
        }
        self._add_to_layer_dict(resolved_id, "Markers")
        return self.layer(resolved_id)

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
        allow_html: bool = False,
        **kwargs,
    ) -> LayerHandle:
        """Add multiple markers from data."""
        layer_id = name or self._next_id("markers")
        markers = []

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
        elif isinstance(data, list):
            lng_keys = ["lng", "lon", "longitude", "x"]
            lat_keys = ["lat", "latitude", "y"]

            for item in data:
                if not isinstance(item, dict):
                    continue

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

        allow_html_flag = kwargs.pop("allowHtml", allow_html)
        self.call_js_method(
            "addMarkers",
            id=layer_id,
            markers=markers,
            color=color,
            scale=scale,
            popupMaxWidth=popup_max_width,
            tooltipMaxWidth=tooltip_max_width,
            draggable=draggable,
            allowHtml=bool(allow_html_flag),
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
        """Remove a marker from the map."""
        self._remove_layer_internal(str(marker_id), "removeMarker")

    # -------------------------------------------------------------------------
    # HTML Export
    # -------------------------------------------------------------------------

    def _to_html_for_capture(
        self,
        title: str = "Mapbox Map",
        use_cdn: bool | None = None,
        cdn_url: str | None = None,
    ) -> str | None:
        """Internal HTML export including ``access_token`` for short-lived Playwright capture."""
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
        title: str = "Mapbox Map",
        use_cdn: bool | None = None,
        cdn_url: str | None = None,
        *,
        include_api_key: bool = False,
    ) -> str | None:
        """Export the map to standalone HTML with ``access_token`` redacted by default.

        Pass ``include_api_key=True`` if you explicitly want the Mapbox access
        token embedded in the exported HTML file so basemap tiles render
        offline without supplying a token externally.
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

    def add_layer_control(
        self,
        layers: list[str] | None = None,
        position: ControlPosition = "top-right",
        collapsed: bool = True,
    ) -> None:
        """Add an interactive layer control panel.

        Unlike the fixed snapshot used by MapLibre's plugin, passing
        ``layers=None`` tracks all user-added layers dynamically, including
        layers added after calling ``add_layer_control()``.

        Args:
            layers: Optional list of layer IDs to include (None = all user layers).
            position: Control position.
            collapsed: Whether control starts collapsed.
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
                "layers": layers,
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

    def _generate_html_template(self) -> str:
        """Generate standalone HTML for the map using the built Mapbox bundle."""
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
            "max_pitch": self.max_pitch,
            "max_zoom": self.max_zoom,
            "width": self.width,
            "height": self.height,
            "layers": _redact_sensitive_mapping(dict(self._layers)),
            "sources": _redact_sensitive_mapping(dict(self._sources)),
            "controls": _redact_sensitive_mapping(dict(self._controls)),
            "draw_data": self._draw_data,
            "plugins": _redact_sensitive_mapping(dict(self._plugins)),
            "js_calls": _redact_calls(self._get_export_js_calls()),
            "access_token": self.access_token if self._include_api_key_in_html else "",
        }
        return self._generate_bundle_html(state)
