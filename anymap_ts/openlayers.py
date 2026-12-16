"""OpenLayers map widget implementation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import traitlets

from .base import (
    MapWidget,
    _normalize_bounds,
    _redact_calls,
    _redact_sensitive_mapping,
)
from .basemaps import get_basemap_max_zoom, get_basemap_url
from .handles import LayerHandle
from .mixins import RasterOverlayMixin
from .namespaces import OpenLayersControlsNamespace, OpenLayersDrawNamespace
from .ogc import OGCMixin
from .options import resolve_alias
from .styling import normalize_colormap_colors
from .typing import ClassificationMethod, ColormapName, ControlPosition
from .utils import (
    compute_breaks,
    get_bounds,
    get_choropleth_colors,
    load_feature_collection,
    to_geojson,
)

STATIC_DIR = Path(__file__).parent / "static"


class OpenLayersMap(OGCMixin, RasterOverlayMixin, MapWidget):
    """Interactive map widget using OpenLayers.

    OpenLayers excels at WMS/WMTS support, projection handling,
    vector tiles, heatmaps, clustering, and advanced GIS operations.

    Example:
        >>> from anymap_ts import OpenLayersMap
        >>> m = OpenLayersMap(center=[-122.4, 37.8], zoom=10)
        >>> m.add_basemap("OpenStreetMap")
        >>> m
    """

    _esm = STATIC_DIR / "openlayers.js"
    _css = STATIC_DIR / "openlayers.css"

    _serialized_traits = ("projection", "rotation")
    _from_dict_disable_default_controls = True

    @classmethod
    def _cdn_asset_paths(cls) -> tuple[str | None, str | None, str | None]:
        """Use the code-split OpenLayers CDN entry with flat-bundle fallback."""
        js_name, css_name, _ = super()._cdn_asset_paths()
        if js_name != "openlayers.js":
            return (js_name, css_name, None)
        return ("cdn/openlayers.js", css_name, "openlayers.js")

    # OpenLayers-specific traits
    projection = traitlets.Unicode("EPSG:3857").tag(sync=True)
    rotation = traitlets.Float(0.0).tag(sync=True)

    # Layer tracking
    _layer_dict = traitlets.Dict({}).tag(sync=True)

    def __init__(
        self,
        center: tuple[float, float] = (0.0, 0.0),
        zoom: float = 2.0,
        width: str = "100%",
        height: str = "600px",
        projection: str = "EPSG:3857",
        rotation: float = 0.0,
        controls: dict[str, Any] | None = None,
        **kwargs,
    ):
        """Initialize an OpenLayers map.

        Args:
            center: Map center as (longitude, latitude).
            zoom: Initial zoom level.
            width: Map width as CSS string.
            height: Map height as CSS string.
            projection: Map projection (default EPSG:3857).
            rotation: Map rotation in radians.
            controls: Dict of controls to add. Pass False to disable defaults.
            **kwargs: Additional widget arguments.
        """
        super().__init__(
            center=list(center),
            zoom=zoom,
            width=width,
            height=height,
            projection=projection,
            rotation=rotation,
            **kwargs,
        )

        self._layer_dict = {"Background": []}

        if controls is None:
            controls = {
                "zoom": True,
                "attribution": True,
                "scale": {"units": "metric"},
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
    def controls(self) -> OpenLayersControlsNamespace:
        """Bound accessor for OpenLayers controls (``m.controls.*``)."""
        ns = self.__dict__.get("_controls_ns")
        if ns is None:
            ns = OpenLayersControlsNamespace(self)
            self.__dict__["_controls_ns"] = ns
        return ns  # type: ignore[no-any-return]

    @property
    def draw(self) -> OpenLayersDrawNamespace:
        """Bound accessor for OpenLayers drawing tools (``m.draw.*``)."""
        ns = self.__dict__.get("_draw_ns")
        if ns is None:
            ns = OpenLayersDrawNamespace(self)
            self.__dict__["_draw_ns"] = ns
        return ns  # type: ignore[no-any-return]

    # -------------------------------------------------------------------------
    # Basemap Methods
    # -------------------------------------------------------------------------

    def add_basemap(
        self,
        basemap: str = "OpenStreetMap",
        attribution: str | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add a basemap layer.

        Args:
            basemap: Name of basemap provider or a tile URL.
            attribution: Custom attribution text.
            **kwargs: Additional options.
        """
        try:
            url, default_attribution = get_basemap_url(basemap)
            native_max_zoom = get_basemap_max_zoom(basemap)
        except (ValueError, KeyError):
            url = basemap
            default_attribution = ""
            native_max_zoom = None

        if (
            native_max_zoom is not None
            and "maxZoom" not in kwargs
            and "max_zoom" not in kwargs
        ):
            kwargs["maxZoom"] = native_max_zoom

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
        basemaps = self._layer_dict.get("Basemaps", [])
        if basemap not in basemaps:
            self._layer_dict = {
                **self._layer_dict,
                "Basemaps": basemaps + [basemap],
            }
        return self.layer(layer_id)

    # -------------------------------------------------------------------------
    # Tile Layer Methods
    # -------------------------------------------------------------------------

    def add_tile_layer(
        self,
        url: str,
        name: str | None = None,
        attribution: str = "",
        min_zoom: int = 0,
        max_zoom: int = 22,
        opacity: float = 1.0,
        *,
        visible: bool = True,
        **kwargs,
    ) -> LayerHandle:
        """Add an XYZ tile layer.

        Args:
            url: Tile URL template with {x}, {y}, {z} placeholders.
            name: Layer name.
            attribution: Attribution text.
            min_zoom: Minimum zoom level.
            max_zoom: Maximum zoom level.
            opacity: Layer opacity.
            **kwargs: Additional options.
        """
        self._validate_opacity(opacity)
        layer_id = name or self._next_id("tiles")

        self.call_js_method(
            "addTileLayer",
            url,
            name=layer_id,
            attribution=attribution,
            minZoom=min_zoom,
            maxZoom=max_zoom,
            opacity=opacity,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "tile",
                "opacity": float(opacity),
                "visible": bool(visible),
            },
        }
        if not visible:
            self.set_visibility(layer_id, False)
        return self.layer(layer_id)

    # -------------------------------------------------------------------------
    # Vector Data Methods
    # -------------------------------------------------------------------------

    def add_vector(
        self,
        data: Any,
        name: str | None = None,
        style: dict | None = None,
        fit_bounds: bool = True,
        popup: str | None = None,
        popup_properties: list[str] | None = None,
        *,
        color: str | None = None,
        opacity: float | None = None,
        visible: bool = True,
        **kwargs,
    ) -> LayerHandle:
        """Add vector data to the map.

        Args:
            data: GeoJSON dict, GeoDataFrame, URL, or file path.
            name: Layer name.
            style: Style configuration dict with keys like fillColor, strokeColor,
                strokeWidth, radius, lineDash, text, textColor, font.
            fit_bounds: Whether to fit map to data bounds.
            popup: HTML template for popups, with {property} placeholders.
            popup_properties: List of property names to show in popup table.
            **kwargs: Additional layer options.
        """
        from .explore import Encoding as ExploreEncoding
        from .explore import Layer as ExploreLayer

        if isinstance(data, ExploreLayer):
            spec_layer = data
            data = spec_layer.data
            if name is None and spec_layer.name is not None:
                name = spec_layer.name
            if (
                opacity is None
                and spec_layer.encoding is not None
                and spec_layer.encoding.opacity != ExploreEncoding().opacity
            ):
                opacity = spec_layer.encoding.opacity

        if opacity is not None:
            self._validate_opacity(opacity)

        geojson = to_geojson(data)

        if geojson.get("type") == "url":
            handle = self.add_geojson_from_url(
                geojson["url"],
                name=name,
                style=style,
                fit_bounds=fit_bounds,
                color=color,
                opacity=opacity,
                visible=visible,
                **kwargs,
            )
            return handle

        layer_id = name or self._next_id("vector")

        if style is None:
            resolved_style = dict(self._get_default_style(geojson))
        else:
            resolved_style = dict(style)

        if color is not None:
            resolved_style["fillColor"] = color
            resolved_style["strokeColor"] = color

        bounds = get_bounds(geojson) if fit_bounds else None

        self.call_js_method(
            "addGeoJSON",
            data=geojson,
            name=layer_id,
            style=resolved_style,
            fitBounds=fit_bounds,
            popup=popup,
            popupProperties=popup_properties,
            **kwargs,
        )

        meta: dict[str, Any] = {
            "id": layer_id,
            "type": "vector",
            "style": resolved_style,
            "visible": bool(visible),
        }
        if bounds is not None:
            meta["bounds"] = bounds
        else:
            self._register_lazy_bounds(layer_id, geojson)
        if opacity is not None:
            meta["opacity"] = float(opacity)
        self._layers = {
            **self._layers,
            layer_id: meta,
        }
        if opacity is not None:
            self.set_opacity(layer_id, opacity)
        if not visible:
            self.set_visibility(layer_id, False)
        return self.layer(layer_id)

    def add_geojson(
        self,
        data: str | dict,
        name: str | None = None,
        style: dict | None = None,
        fit_bounds: bool = True,
        popup: str | None = None,
        popup_properties: list[str] | None = None,
        *,
        color: str | None = None,
        opacity: float | None = None,
        visible: bool = True,
        **kwargs,
    ) -> LayerHandle:
        """Add GeoJSON data to the map.

        Args:
            data: GeoJSON dict, URL to GeoJSON, or file path.
            name: Layer name.
            style: Style configuration dict.
            fit_bounds: Whether to fit map to data bounds.
            popup: HTML template for popups.
            popup_properties: List of property names to show in popup.
            **kwargs: Additional layer options.
        """
        return self.add_vector(
            data,
            name=name,
            style=style,
            fit_bounds=fit_bounds,
            popup=popup,
            popup_properties=popup_properties,
            color=color,
            opacity=opacity,
            visible=visible,
            **kwargs,
        )

    def add_geojson_from_url(
        self,
        url: str,
        name: str | None = None,
        style: dict | None = None,
        fit_bounds: bool = True,
        *,
        color: str | None = None,
        opacity: float | None = None,
        visible: bool = True,
        **kwargs,
    ) -> LayerHandle:
        """Add GeoJSON from a URL (loaded directly by the browser).

        Args:
            url: URL to GeoJSON file.
            name: Layer name.
            style: Style configuration dict.
            fit_bounds: Whether to fit map to data bounds.
            color: Optional fill and stroke color override.
            opacity: Optional layer opacity in ``[0, 1]``.
            visible: Initial layer visibility.
            **kwargs: Additional options.
        """
        if opacity is not None:
            self._validate_opacity(opacity)
        layer_id = name or self._next_id("geojson-url")

        if style is None:
            resolved_style: dict[str, Any] = {
                "fillColor": "rgba(51, 136, 255, 0.5)",
                "strokeColor": "#3388ff",
                "strokeWidth": 2,
                "radius": 6,
            }
        else:
            resolved_style = dict(style)

        if color is not None:
            resolved_style["fillColor"] = color
            resolved_style["strokeColor"] = color

        self.call_js_method(
            "addGeoJSONFromURL",
            url=url,
            name=layer_id,
            style=resolved_style,
            fitBounds=fit_bounds,
            **kwargs,
        )

        meta: dict[str, Any] = {
            "id": layer_id,
            "type": "vector-url",
            "style": resolved_style,
            "visible": bool(visible),
        }
        if opacity is not None:
            meta["opacity"] = float(opacity)
        self._layers = {
            **self._layers,
            layer_id: meta,
        }
        if opacity is not None:
            self.set_opacity(layer_id, opacity)
        if not visible:
            self.set_visibility(layer_id, False)
        return self.layer(layer_id)

    def _get_default_style(self, geojson: dict) -> dict:
        """Get default style based on geometry type."""
        geom_type = self._infer_geom_type(geojson)

        if geom_type in ["Point", "MultiPoint"]:
            return {
                "fillColor": "rgba(51, 136, 255, 0.8)",
                "strokeColor": "#ffffff",
                "strokeWidth": 2,
                "radius": 6,
            }
        elif geom_type in ["LineString", "MultiLineString"]:
            return {
                "strokeColor": "#3388ff",
                "strokeWidth": 3,
            }
        else:
            return {
                "fillColor": "rgba(51, 136, 255, 0.5)",
                "strokeColor": "#3388ff",
                "strokeWidth": 2,
            }

    def _infer_geom_type(self, geojson: dict) -> str:
        """Infer geometry type from GeoJSON."""
        if geojson.get("type") == "FeatureCollection":
            features = geojson.get("features", [])
            if features:
                return str(features[0].get("geometry", {}).get("type", "Point"))
        elif geojson.get("type") == "Feature":
            return str(geojson.get("geometry", {}).get("type", "Point"))
        return "Point"

    # -------------------------------------------------------------------------
    # Heatmap
    # -------------------------------------------------------------------------

    def add_heatmap(
        self,
        data: Any,
        name: str | None = None,
        weight: str | None = None,
        blur: int = 15,
        radius: int = 8,
        opacity: float = 0.8,
        gradient: list[str] | None = None,
        fit_bounds: bool = True,
        *,
        colormap: ColormapName | str | list[str] | None = None,
        cmap: ColormapName | str | list[str] | None = None,
        visible: bool = True,
        **kwargs,
    ) -> LayerHandle:
        """Add a heatmap layer (native OpenLayers heatmap).

        Args:
            data: GeoJSON (Point features), GeoDataFrame, or file path.
            name: Layer name.
            weight: Feature property to use as weight.
            blur: Blur size in pixels.
            radius: Radius size in pixels.
            opacity: Layer opacity.
            gradient: Color gradient as list of CSS color strings.
            fit_bounds: Whether to fit map to data bounds.
            **kwargs: Additional options.
        """
        if colormap is not None and cmap is not None and colormap != cmap:
            raise ValueError(
                f"Conflicting colormap aliases: colormap={colormap!r}, cmap={cmap!r}"
            )
        palette = colormap if colormap is not None else cmap
        if palette is not None and gradient is not None:
            raise ValueError("Provide either 'gradient' or 'colormap'/'cmap', not both")
        if palette is not None:
            gradient = normalize_colormap_colors(palette, n=6)
        self._validate_opacity(opacity)

        geojson = load_feature_collection(data)
        layer_id = name or self._next_id("heatmap")
        bounds = get_bounds(geojson) if fit_bounds else None

        self.call_js_method(
            "addHeatmap",
            data=geojson,
            name=layer_id,
            weight=weight,
            blur=blur,
            radius=radius,
            opacity=opacity,
            gradient=gradient,
            fitBounds=fit_bounds,
            **kwargs,
        )

        meta: dict[str, Any] = {
            "id": layer_id,
            "type": "heatmap",
            "opacity": float(opacity),
            "visible": bool(visible),
        }
        if bounds is not None:
            meta["bounds"] = bounds
        else:
            self._register_lazy_bounds(layer_id, geojson)
        self._layers = {
            **self._layers,
            layer_id: meta,
        }
        if not visible:
            self.set_visibility(layer_id, False)
        return self.layer(layer_id)

    # -------------------------------------------------------------------------
    # Clustering
    # -------------------------------------------------------------------------

    def add_cluster_layer(
        self,
        data: Any,
        name: str | None = None,
        distance: int = 40,
        min_distance: int = 20,
        cluster_color: str = "rgba(51, 136, 255, 0.7)",
        point_color: str = "rgba(51, 136, 255, 0.9)",
        text_color: str = "#fff",
        fit_bounds: bool = True,
        **kwargs,
    ) -> LayerHandle:
        """Add a clustered point layer.

        Args:
            data: GeoJSON (Point features), GeoDataFrame, or file path.
            name: Layer name.
            distance: Distance in pixels within which features are clustered.
            min_distance: Minimum distance between clusters.
            cluster_color: Color of cluster circles.
            point_color: Color of individual point circles.
            text_color: Color of cluster count text.
            fit_bounds: Whether to fit map to data bounds.
            **kwargs: Additional options.
        """
        geojson = load_feature_collection(data)
        layer_id = name or self._next_id("cluster")
        bounds = get_bounds(geojson) if fit_bounds else None

        self.call_js_method(
            "addClusterLayer",
            data=geojson,
            name=layer_id,
            distance=distance,
            minDistance=min_distance,
            clusterColor=cluster_color,
            pointColor=point_color,
            textColor=text_color,
            fitBounds=fit_bounds,
            **kwargs,
        )

        meta: dict[str, Any] = {"id": layer_id, "type": "cluster", "visible": True}
        if bounds is not None:
            meta["bounds"] = bounds
        else:
            self._register_lazy_bounds(layer_id, geojson)
        self._layers = {
            **self._layers,
            layer_id: meta,
        }
        return self.layer(layer_id)

    def remove_cluster_layer(self, name: str) -> None:
        """Remove a cluster layer.

        Args:
            name: Layer name to remove.
        """
        self.remove_layer(name)

    # -------------------------------------------------------------------------
    # Choropleth
    # -------------------------------------------------------------------------

    def add_choropleth(
        self,
        data: Any,
        column: str,
        cmap: ColormapName | str | None = None,
        k: int = 5,
        classification: ClassificationMethod = "quantile",
        name: str | None = None,
        stroke_color: str = "#333",
        stroke_width: float = 1,
        opacity: float = 0.7,
        fit_bounds: bool = True,
        legend: bool = True,
        manual_breaks: list[float] | None = None,
        *,
        colormap: ColormapName | str | None = None,
        layer_id: str | None = None,
        visible: bool = True,
        **kwargs,
    ) -> LayerHandle:
        """Add a choropleth (thematic) map layer.

        Args:
            data: GeoJSON or GeoDataFrame with polygon features.
            column: Property/column name to color by.
            cmap: Colormap name (e.g., 'YlOrRd', 'Blues', 'viridis').
            k: Number of classes.
            classification: Classification method ('quantile', 'equal_interval',
                'natural_breaks', 'manual').
            name: Layer name.
            stroke_color: Outline color.
            stroke_width: Outline width.
            opacity: Layer opacity.
            fit_bounds: Whether to fit map to data bounds.
            legend: Whether to show a legend.
            manual_breaks: Custom break values for 'manual' classification.
            colormap: Preferred alias for ``cmap``.
            **kwargs: Additional options.
        """
        resolved_id = resolve_alias(
            name, layer_id, "name", "layer_id"
        ) or self._next_id("choropleth")
        effective_cmap = (
            resolve_alias(colormap, cmap, "colormap", "cmap", default="YlOrRd")
            or "YlOrRd"
        )
        self._validate_opacity(opacity)
        geojson = load_feature_collection(data)

        features = geojson.get("features", [])
        values = []
        for f in features:
            val = f.get("properties", {}).get(column)
            if val is not None:
                try:
                    values.append(float(val))
                except (TypeError, ValueError):
                    pass

        if not values:
            raise ValueError(f"No numeric values found for column '{column}'")

        colors = get_choropleth_colors(effective_cmap, k)
        breaks = compute_breaks(values, classification, k, manual_breaks)
        bounds = get_bounds(geojson) if fit_bounds else None

        self.call_js_method(
            "addChoropleth",
            data=geojson,
            name=resolved_id,
            column=column,
            breaks=breaks,
            colors=colors,
            strokeColor=stroke_color,
            strokeWidth=stroke_width,
            opacity=opacity,
            fitBounds=fit_bounds,
            legend=legend,
            **kwargs,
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
            self._register_lazy_bounds(resolved_id, geojson)
        self._layers = {
            **self._layers,
            resolved_id: meta,
        }
        if not visible:
            self.set_visibility(resolved_id, False)
        return self.layer(resolved_id)

    # -------------------------------------------------------------------------
    # WMS/WMTS Methods
    # -------------------------------------------------------------------------

    def add_wms_layer(
        self,
        url: str,
        layers: str,
        name: str | None = None,
        format: str = "image/png",
        transparent: bool = True,
        server_type: str | None = None,
        attribution: str = "",
        *,
        opacity: float = 1.0,
        visible: bool = True,
        **kwargs,
    ) -> LayerHandle:
        """Add a WMS tile layer.

        Args:
            url: WMS service URL.
            layers: Comma-separated layer names.
            name: Layer name for the map.
            format: Image format (default: image/png).
            transparent: Whether to request transparent images.
            server_type: Server type ('mapserver', 'geoserver', 'qgis').
            attribution: Attribution text.
            **kwargs: Additional WMS parameters.
        """
        self._validate_opacity(opacity)
        layer_id = name or self._next_id("wms")

        self.call_js_method(
            "addWMSLayer",
            url=url,
            layers=layers,
            name=layer_id,
            format=format,
            transparent=transparent,
            serverType=server_type,
            attribution=attribution,
            opacity=opacity,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "wms",
                "opacity": float(opacity),
                "visible": bool(visible),
            },
        }
        if not visible:
            self.set_visibility(layer_id, False)
        return self.layer(layer_id)

    def add_image_wms_layer(
        self,
        url: str,
        layers: str,
        name: str | None = None,
        format: str = "image/png",
        transparent: bool = True,
        server_type: str | None = None,
        attribution: str = "",
        *,
        opacity: float = 1.0,
        visible: bool = True,
        **kwargs,
    ) -> LayerHandle:
        """Add a single-image WMS layer (not tiled).

        Args:
            url: WMS service URL.
            layers: Comma-separated layer names.
            name: Layer name for the map.
            format: Image format (default: image/png).
            transparent: Whether to request transparent images.
            server_type: Server type ('mapserver', 'geoserver', 'qgis').
            attribution: Attribution text.
            **kwargs: Additional WMS parameters.
        """
        self._validate_opacity(opacity)
        layer_id = name or self._next_id("imagewms")

        self.call_js_method(
            "addImageWMSLayer",
            url=url,
            layers=layers,
            name=layer_id,
            format=format,
            transparent=transparent,
            serverType=server_type,
            attribution=attribution,
            opacity=opacity,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "imagewms",
                "opacity": float(opacity),
                "visible": bool(visible),
            },
        }
        if not visible:
            self.set_visibility(layer_id, False)
        return self.layer(layer_id)

    def add_wmts_layer(
        self,
        url: str,
        layer: str,
        name: str | None = None,
        matrix_set: str = "EPSG:3857",
        format: str = "image/png",
        style: str = "default",
        attribution: str = "",
        opacity: float = 1.0,
        *,
        visible: bool = True,
        **kwargs,
    ) -> LayerHandle:
        """Add a WMTS tile layer.

        WMTS (Web Map Tile Service) provides pre-rendered tiles
        and is faster than WMS for large-scale maps.

        Args:
            url: WMTS service URL.
            layer: Layer identifier.
            name: Display name for the layer.
            matrix_set: Tile matrix set (projection), e.g., 'EPSG:3857'.
            format: Tile format (default: image/png).
            style: Style identifier (default: 'default').
            attribution: Attribution text.
            opacity: Layer opacity.
            **kwargs: Additional options.
        """
        self._validate_opacity(opacity)
        layer_id = name or self._next_id("wmts")

        self.call_js_method(
            "addWMTSLayer",
            url=url,
            layer=layer,
            name=layer_id,
            matrixSet=matrix_set,
            format=format,
            style=style,
            attribution=attribution,
            opacity=opacity,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "wmts",
                "opacity": float(opacity),
                "visible": bool(visible),
            },
        }
        if not visible:
            self.set_visibility(layer_id, False)
        return self.layer(layer_id)

    # -------------------------------------------------------------------------
    # Vector Tiles
    # -------------------------------------------------------------------------

    def add_vector_tile_layer(
        self,
        url: str,
        name: str | None = None,
        style: dict | None = None,
        attribution: str = "",
        min_zoom: int = 0,
        max_zoom: int = 22,
        *,
        opacity: float = 1.0,
        visible: bool = True,
        **kwargs,
    ) -> LayerHandle:
        """Add a vector tile layer (MVT/PBF format).

        Args:
            url: Vector tile URL template with {x}, {y}, {z} placeholders.
            name: Layer name.
            style: Style configuration dict.
            attribution: Attribution text.
            min_zoom: Minimum zoom level.
            max_zoom: Maximum zoom level.
            **kwargs: Additional options.
        """
        self._validate_opacity(opacity)
        layer_id = name or self._next_id("vectortile")

        self.call_js_method(
            "addVectorTileLayer",
            url=url,
            name=layer_id,
            style=style or {},
            attribution=attribution,
            minZoom=min_zoom,
            maxZoom=max_zoom,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "vectortile",
                "opacity": float(opacity),
                "visible": bool(visible),
            },
        }
        if opacity != 1.0:
            self.set_opacity(layer_id, opacity)
        if not visible:
            self.set_visibility(layer_id, False)
        return self.layer(layer_id)

    # -------------------------------------------------------------------------
    # Image Overlay
    # -------------------------------------------------------------------------

    def add_image_layer(
        self,
        url: str,
        bounds: list[float] | tuple[float, float, float, float] | None = None,
        name: str | None = None,
        opacity: float = 1.0,
        *,
        coordinates: list[list[float]] | None = None,
        visible: bool = True,
        **kwargs,
    ) -> LayerHandle:
        """Add a georeferenced image overlay.

        Args:
            url: URL to the image.
            bounds: Image extent as [west, south, east, north] in EPSG:4326.
            name: Layer name.
            opacity: Layer opacity.
            **kwargs: Additional options.
        """
        self._validate_opacity(opacity)
        if bounds is not None and coordinates is not None:
            raise ValueError("Provide either 'bounds' or 'coordinates', not both")
        if bounds is None:
            if coordinates is None or len(coordinates) != 4:
                raise ValueError(
                    "Either 'bounds' or 4-corner 'coordinates' must be provided"
                )
            lngs = [pt[0] for pt in coordinates]
            lats = [pt[1] for pt in coordinates]
            resolved_bounds = [
                float(min(lngs)),
                float(min(lats)),
                float(max(lngs)),
                float(max(lats)),
            ]
        else:
            norm = _normalize_bounds(bounds)
            resolved_bounds = [
                float(norm[0]),
                float(norm[1]),
                float(norm[2]),
                float(norm[3]),
            ]

        layer_id = name or self._next_id("image")

        self.call_js_method(
            "addImageLayer",
            url=url,
            name=layer_id,
            bounds=resolved_bounds,
            opacity=opacity,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "image",
                "bounds": resolved_bounds,
                "opacity": float(opacity),
                "visible": bool(visible),
            },
        }
        if not visible:
            self.set_visibility(layer_id, False)
        return self.layer(layer_id)

    # -------------------------------------------------------------------------
    # Layer Management
    # -------------------------------------------------------------------------

    def remove_layer(self, layer_id: str) -> None:
        """Remove a layer from the map.

        Args:
            layer_id: Layer identifier to remove.
        """
        lid = str(layer_id)
        layer_type: str | None = None
        if lid in self._layers:
            meta = self._layers[lid]
            if isinstance(meta, dict):
                layer_type = meta.get("type")
            layers = dict(self._layers)
            del layers[lid]
            self._layers = layers
        if layer_type == "marker":
            self.call_js_method("removeMarker", lid)
        else:
            self.call_js_method("removeLayer", lid)

    def set_visibility(self, layer_id: str, visible: bool) -> None:
        """Set layer visibility.

        Args:
            layer_id: Layer identifier.
            visible: Whether layer should be visible.
        """
        lid = str(layer_id)
        self._update_layer_meta(lid, visible=bool(visible))
        self.call_js_method("setVisibility", lid, visible)

    def set_opacity(self, layer_id: str, opacity: float) -> None:
        """Set layer opacity.

        Args:
            layer_id: Layer identifier.
            opacity: Opacity value between 0 and 1.
        """
        lid = str(layer_id)
        clamped = self._clamp_opacity(opacity)
        self._update_layer_meta(lid, opacity=clamped)
        self.call_js_method("setOpacity", lid, clamped)

    def set_layer_style(self, layer_id: str, style: dict) -> None:
        """Update the style of a vector layer.

        Args:
            layer_id: Layer identifier.
            style: New style configuration dict.
        """
        lid = str(layer_id)
        self._update_layer_meta(lid, style=dict(style))
        self.call_js_method("setLayerStyle", lid, style=style)

    def set_layer_z_index(self, layer_id: str, z_index: int) -> None:
        """Set the z-index (draw order) of a layer.

        Args:
            layer_id: Layer identifier.
            z_index: Z-index value (higher = drawn on top).
        """
        lid = str(layer_id)
        self._update_layer_meta(lid, z_index=int(z_index))
        self.call_js_method("setLayerZIndex", lid, z_index)

    # -------------------------------------------------------------------------
    # Controls
    # -------------------------------------------------------------------------

    def add_control(
        self,
        control_type: str,
        position: ControlPosition | str = "top-right",
        **kwargs,
    ) -> None:
        """Add a map control.

        Supported control types:
            - 'zoom': Zoom in/out buttons
            - 'scale': Scale bar
            - 'fullscreen': Fullscreen toggle
            - 'attribution': Attribution display
            - 'rotate': Rotation reset button
            - 'mousePosition': Coordinate display at cursor
            - 'overviewMap': Mini overview map
            - 'zoomSlider': Zoom slider
            - 'zoomToExtent': Zoom to full extent button

        Args:
            control_type: Type of control.
            position: Control position.
            **kwargs: Control-specific options.
        """
        self.call_js_method("addControl", control_type, position=position, **kwargs)
        self._controls = {
            **self._controls,
            control_type: {"type": control_type, "position": position, **kwargs},
        }

    def remove_control(self, control_type: str) -> None:
        """Remove a map control.

        Args:
            control_type: Type of control to remove.
        """
        self.call_js_method("removeControl", control_type)
        if control_type in self._controls:
            controls = dict(self._controls)
            del controls[control_type]
            self._controls = controls

    def add_layer_control(
        self,
        collapsed: bool = True,
        position: str = "top-right",
        layers: list[str] | None = None,
    ) -> None:
        """Add an interactive layer control panel.

        Args:
            collapsed: Whether the panel starts collapsed.
            position: Corner position ('top-left', 'top-right', 'bottom-left', 'bottom-right').
            layers: Optional list of layer IDs to display.
        """
        self.call_js_method(
            "addLayerControl",
            collapsed=collapsed,
            position=position,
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

    # -------------------------------------------------------------------------
    # Navigation
    # -------------------------------------------------------------------------

    def set_center(self, lng: float, lat: float) -> None:
        """Set the map center.

        Args:
            lng: Longitude.
            lat: Latitude.
        """
        self.center = [lng, lat]
        self.call_js_method("setCenter", lng, lat)

    def set_zoom(self, zoom: float) -> None:
        """Set the map zoom level.

        Args:
            zoom: Zoom level.
        """
        self.zoom = zoom
        self.call_js_method("setZoom", zoom)

    def fly_to(
        self,
        lng: float,
        lat: float,
        zoom: float | None = None,
        duration: int = 2000,
    ) -> None:
        """Animate to a new location.

        Args:
            lng: Target longitude.
            lat: Target latitude.
            zoom: Target zoom level (optional). When omitted, the current
                zoom is kept.
            duration: Animation duration in milliseconds.
        """
        kwargs: dict[str, Any] = {"duration": duration}
        if zoom is not None:
            kwargs["zoom"] = zoom
        self.call_js_method("flyTo", lng, lat, **kwargs)

    def fit_bounds(
        self,
        bounds: list[Any],
        padding: int = 50,
        duration: int = 1000,
    ) -> None:
        """Fit the map to bounds.

        Args:
            bounds: Bounds as [minLng, minLat, maxLng, maxLat].
            padding: Padding in pixels.
            duration: Animation duration in milliseconds.
        """
        norm_bounds = _normalize_bounds(bounds)
        self.call_js_method(
            "fitBounds", norm_bounds, padding=padding, duration=duration
        )

    def fit_extent(
        self,
        extent: list[float],
        padding: int = 50,
        duration: int = 1000,
    ) -> None:
        """Fit the map to an extent (in map projection).

        Args:
            extent: Extent as [minX, minY, maxX, maxY] in map projection.
            padding: Padding in pixels.
            duration: Animation duration in milliseconds.
        """
        self.call_js_method("fitExtent", extent, padding=padding, duration=duration)

    def set_rotation(self, rotation: float) -> None:
        """Set the map rotation.

        Args:
            rotation: Rotation in radians.
        """
        self.rotation = rotation
        self.call_js_method("setRotation", rotation)

    # -------------------------------------------------------------------------
    # Markers
    # -------------------------------------------------------------------------

    def add_marker(
        self,
        lng: float,
        lat: float,
        popup: str | None = None,
        color: str = "#3388ff",
        name: str | None = None,
        radius: int = 8,
        draggable: bool = False,
        allow_html: bool = False,
        *,
        marker_id: str | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add a marker to the map.

        Args:
            lng: Marker longitude.
            lat: Marker latitude.
            popup: Popup text (escaped by default; set ``allow_html=True`` for sanitized HTML).
            color: Marker color.
            name: Marker identifier.
            radius: Marker radius in pixels.
            draggable: Whether the marker can be dragged.
            allow_html: Allow sanitized rich HTML in popup (default ``False``).
            **kwargs: Additional options.
        """
        if name is not None and marker_id is not None and name != marker_id:
            raise ValueError("Provide either 'name' or 'marker_id', not both")
        resolved_id = name or marker_id or self._next_id("marker")
        if allow_html:
            kwargs["allowHtml"] = True
        self.call_js_method(
            "addMarker",
            lng,
            lat,
            popup=popup,
            color=color,
            id=resolved_id,
            radius=radius,
            draggable=draggable,
            **kwargs,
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

    def remove_marker(self, name: str) -> None:
        """Remove a marker from the map.

        Args:
            name: Marker identifier to remove.
        """
        mid = str(name)
        if mid in self._layers:
            layers = dict(self._layers)
            del layers[mid]
            self._layers = layers
        self.call_js_method("removeMarker", mid)

    # -------------------------------------------------------------------------
    # Popups / Overlays
    # -------------------------------------------------------------------------

    def show_popup(
        self,
        lng: float,
        lat: float,
        content: str,
        allow_html: bool = False,
    ) -> None:
        """Show a popup at a location.

        Args:
            lng: Longitude.
            lat: Latitude.
            content: Popup text (escaped by default; pass ``allow_html=True``
                to allow sanitized HTML).
            allow_html: Allow sanitized rich HTML in popup content.
        """
        kw: dict[str, Any] = {"lng": lng, "lat": lat, "content": content}
        if allow_html:
            kw["allowHtml"] = True
        self.call_js_method("showPopup", **kw)

    def remove_popup(self) -> None:
        """Remove/close the current popup."""
        self.call_js_method("removePopup")

    # -------------------------------------------------------------------------
    # Draw Interaction
    # -------------------------------------------------------------------------

    def add_draw_control(
        self,
        draw_type: str = "Polygon",
        **kwargs,
    ) -> None:
        """Add a drawing interaction to the map.

        Allows users to draw features on the map. Drawn features are
        synced back as GeoJSON in the `_draw_data` trait.

        Args:
            draw_type: Geometry type to draw. One of 'Point', 'LineString',
                'Polygon', 'Circle'.
            **kwargs: Additional options.
        """
        self.call_js_method("addDrawControl", type=draw_type, **kwargs)
        self._controls = {
            **self._controls,
            "draw": {"type": draw_type, **kwargs},
        }

    def remove_draw_control(self) -> None:
        """Remove the drawing interaction."""
        self.call_js_method("removeDrawControl")
        if "draw" in self._controls:
            ctrls = dict(self._controls)
            del ctrls["draw"]
            self._controls = ctrls

    def clear_draw_data(self) -> None:
        """Clear all drawn features."""
        self._draw_data = {"type": "FeatureCollection", "features": []}
        self._call_js_method_ephemeral("clearDrawData")

    @property
    def draw_data(self) -> dict:
        """Get the current drawn features as GeoJSON.

        Returns:
            GeoJSON FeatureCollection of drawn features.
        """
        return self._draw_data

    # -------------------------------------------------------------------------
    # Measure
    # -------------------------------------------------------------------------

    def add_measure_control(
        self,
        measure_type: str = "LineString",
        **kwargs,
    ) -> None:
        """Add a measurement tool.

        Args:
            measure_type: Type of measurement.
                'LineString' for distance, 'Polygon' for area.
            **kwargs: Additional options.
        """
        self.call_js_method("addMeasureControl", type=measure_type, **kwargs)
        self._controls = {
            **self._controls,
            "measure": {"type": measure_type, **kwargs},
        }

    def remove_measure_control(self) -> None:
        """Remove the measurement tool."""
        self.call_js_method("removeMeasureControl")
        if "measure" in self._controls:
            ctrls = dict(self._controls)
            del ctrls["measure"]
            self._controls = ctrls

    # -------------------------------------------------------------------------
    # Select Interaction
    # -------------------------------------------------------------------------

    def add_select_interaction(self, multi: bool = False) -> None:
        """Add a click-to-select interaction.

        Selected feature properties are stored in `_queried_features`.

        Args:
            multi: Whether to allow selecting multiple features.
        """
        self.call_js_method("addSelectInteraction", multi=multi)

    def remove_select_interaction(self) -> None:
        """Remove the select interaction."""
        self.call_js_method("removeSelectInteraction")

    # -------------------------------------------------------------------------
    # Graticule
    # -------------------------------------------------------------------------

    def add_graticule(
        self,
        stroke_color: str = "rgba(0, 0, 0, 0.2)",
        stroke_width: float = 1,
        show_labels: bool = True,
    ) -> None:
        """Add a coordinate grid (graticule) overlay.

        Args:
            stroke_color: Grid line color.
            stroke_width: Grid line width.
            show_labels: Whether to show coordinate labels.
        """
        self.call_js_method(
            "addGraticule",
            strokeColor=stroke_color,
            strokeWidth=stroke_width,
            showLabels=show_labels,
        )

    def remove_graticule(self) -> None:
        """Remove the graticule overlay."""
        self.call_js_method("removeGraticule")

    # -------------------------------------------------------------------------
    # HTML Export
    # -------------------------------------------------------------------------

    def _generate_html_template(self) -> str:
        """Generate standalone HTML for the map using the built OpenLayers bundle."""
        state = {
            "center": self.center,
            "zoom": self.zoom,
            "projection": self.projection,
            "rotation": self.rotation,
            "width": self.width,
            "height": self.height,
            "layers": _redact_sensitive_mapping(dict(self._layers)),
            "sources": _redact_sensitive_mapping(dict(self._sources)),
            "controls": _redact_sensitive_mapping(dict(self._controls)),
            "draw_data": self._draw_data,
            "js_calls": _redact_calls(self._get_export_js_calls()),
        }
        return self._generate_bundle_html(state)
