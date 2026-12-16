"""Ergonomic one-line ``explore()`` API and declarative ``MapSpec`` grammar."""

from __future__ import annotations

import copy
import html
import inspect
import logging
import re
import warnings
from dataclasses import asdict, dataclass, field
from typing import Any

from .adapters import is_xarray_dataarray
from .utils import get_bounds, to_geojson

logger = logging.getLogger(__name__)

_LNG_KEYS = ("lng", "lon", "longitude", "x")
_LAT_KEYS = ("lat", "latitude", "y")


def _coerce_to_geojson(data: Any) -> dict[str, Any]:
    """Convert supported geospatial inputs, including lists of coordinate dicts, to GeoJSON."""
    if isinstance(data, list):
        if len(data) == 0:
            return {"type": "FeatureCollection", "features": []}
        if all(
            isinstance(item, dict) and item.get("type") == "Feature" for item in data
        ):
            return {"type": "FeatureCollection", "features": copy.deepcopy(data)}
        if all(isinstance(item, dict) for item in data):
            first = data[0]
            lng_key = next((k for k in _LNG_KEYS if k in first), None)
            lat_key = next((k for k in _LAT_KEYS if k in first), None)
            if lng_key is not None and lat_key is not None:
                features: list[dict[str, Any]] = []
                for idx, row in enumerate(data):
                    if lng_key not in row or lat_key not in row:
                        raise ValueError(
                            f"Record at index {idx} is missing coordinate keys "
                            f"({lng_key!r}, {lat_key!r})."
                        )
                    lng = float(row[lng_key])
                    lat = float(row[lat_key])
                    props = {
                        k: v for k, v in row.items() if k not in (lng_key, lat_key)
                    }
                    features.append(
                        {
                            "type": "Feature",
                            "geometry": {"type": "Point", "coordinates": [lng, lat]},
                            "properties": copy.deepcopy(props),
                        }
                    )
                return {"type": "FeatureCollection", "features": features}
    return to_geojson(data)


def _serialize_layer_data(data: Any) -> Any:
    """Return a JSON-safe copy of layer data for ``Layer.to_dict()``."""
    if data is None or isinstance(data, (str, int, float, bool)):
        return data
    if isinstance(data, (dict, list)):
        return copy.deepcopy(data)
    if is_xarray_dataarray(data):
        raise TypeError(
            "In-memory xarray DataArray cannot be serialized to JSON; "
            "pass a file path or URL instead."
        )
    try:
        return copy.deepcopy(_coerce_to_geojson(data))
    except Exception as exc:
        raise TypeError(
            f"Layer.data of type {type(data).__name__!r} cannot be serialized to JSON: {exc}"
        ) from exc


@dataclass
class Encoding:
    """Declarative visual encoding channels for a ``Layer``."""

    color: str | None = None
    size: str | float | None = None
    elevation: str | float | None = None
    cmap: str = "viridis"
    scheme: str = "quantiles"
    k: int = 5
    opacity: float = 0.85
    extruded: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Serialize encoding to a plain dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Encoding:
        """Reconstruct an Encoding from a dictionary."""
        return cls(
            color=data.get("color"),
            size=data.get("size"),
            elevation=data.get("elevation"),
            cmap=str(data.get("cmap", "viridis")),
            scheme=str(data.get("scheme", "quantiles")),
            k=int(data.get("k", 5)),
            opacity=float(data.get("opacity", 0.85)),
            extruded=bool(data.get("extruded", False)),
        )


@dataclass
class Layer:
    """Declarative map layer specification."""

    data: Any
    name: str | None = None
    kind: str = "auto"
    encoding: Encoding = field(default_factory=Encoding)
    tooltip: bool | list[str] = True
    popup: bool | list[str] = True
    paint: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize layer spec to a JSON-safe dictionary copy."""
        return {
            "name": self.name,
            "kind": self.kind,
            "data": _serialize_layer_data(self.data),
            "encoding": self.encoding.to_dict(),
            "tooltip": (
                list(self.tooltip) if isinstance(self.tooltip, list) else self.tooltip
            ),
            "popup": list(self.popup) if isinstance(self.popup, list) else self.popup,
            "paint": copy.deepcopy(self.paint) if self.paint else None,
        }

    @classmethod
    def from_dict(cls, spec: dict[str, Any]) -> Layer:
        """Reconstruct a Layer from a dictionary."""
        enc_raw = spec.get("encoding")
        enc = Encoding.from_dict(enc_raw) if isinstance(enc_raw, dict) else Encoding()
        return cls(
            data=copy.deepcopy(spec.get("data")),
            name=spec.get("name"),
            kind=str(spec.get("kind", "auto")),
            encoding=enc,
            tooltip=spec.get("tooltip", True),
            popup=spec.get("popup", True),
            paint=(
                copy.deepcopy(spec["paint"])
                if isinstance(spec.get("paint"), dict)
                else None
            ),
        )


EXPLORE_SUPPORTED_BACKENDS: tuple[str, ...] = (
    "auto",
    "arcgis",
    "azuremaps",
    "cesium",
    "d3geo",
    "deckgl",
    "echarts",
    "globegl",
    "googlemaps",
    "leaflet",
    "mapbox",
    "maplibre",
    "openlayers",
    "rustgis",
)


def _select_backend_class(backend: str, feature_count: int = 0) -> type[Any]:
    from . import (
        ArcGISMap,
        AzureMapsMap,
        CesiumMap,
        D3GeoMap,
        DeckGLMap,
        EChartsMap,
        GeoLibreMap,
        GlobeGLMap,
        GoogleMapsMap,
        LeafletMap,
        MapboxMap,
        MapLibreMap,
        OpenLayersMap,
        RustGISMap,
    )

    name = backend.strip().lower()
    if name == "auto":
        return DeckGLMap if feature_count >= 50_000 else MapLibreMap
    mapping: dict[str, type[Any]] = {
        "maplibre": MapLibreMap,
        "deckgl": DeckGLMap,
        "leaflet": LeafletMap,
        "openlayers": OpenLayersMap,
        "mapbox": MapboxMap,
        "cesium": CesiumMap,
        "geolibre": GeoLibreMap,
        "googlemaps": GoogleMapsMap,
        "rustgis": RustGISMap,
        "arcgis": ArcGISMap,
        "d3geo": D3GeoMap,
        "globegl": GlobeGLMap,
        "azuremaps": AzureMapsMap,
        "echarts": EChartsMap,
    }
    if name not in mapping:
        raise ValueError(
            f"Unsupported backend {backend!r}. Choose from {sorted(mapping)} or 'auto'."
        )
    return mapping[name]


def _estimate_feature_count(data: Any) -> int:
    if isinstance(data, dict) and data.get("type") == "FeatureCollection":
        return len(data.get("features") or [])
    if hasattr(data, "__len__") and not isinstance(data, (str, bytes, dict)):
        try:
            return len(data)
        except Exception:
            return 0
    return 0


def _resolve_property_columns(fc: dict[str, Any], spec: bool | list[str]) -> list[str]:
    if not spec:
        return []
    feats = fc.get("features") or []
    if not feats:
        return []
    sample_props = feats[0].get("properties") or {}
    if isinstance(spec, list):
        return [str(c) for c in spec if c in sample_props]
    return [str(k) for k in list(sample_props.keys())[:6]]


def _build_tooltip_template(
    fc: dict[str, Any], tooltip: bool | list[str]
) -> str | None:
    cols = [
        c for c in _resolve_property_columns(fc, tooltip) if re.fullmatch(r"\w+", c)
    ]
    if not cols:
        return None
    return "<br>".join(
        f"<strong>{html.escape(col)}:</strong> {{{col}}}" for col in cols
    )


def _accepts_param(fn: Any, param: str) -> bool:
    sig = inspect.signature(fn)
    if param in sig.parameters:
        return True
    return any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())


def _has_explicit_param(fn: Any, param: str) -> bool:
    return param in inspect.signature(fn).parameters


@dataclass
class MapSpec:
    """Declarative, JSON-serializable map specification."""

    layers: list[Layer] = field(default_factory=list)
    basemap: str | None = "Esri.WorldTopoMap"
    backend: str = "auto"
    center: list[float] | tuple[float, float] | None = None
    zoom: float | None = None
    pitch: float = 0.0
    bearing: float = 0.0
    width: str = "100%"
    height: str = "600px"
    legend: bool = True

    def to_dict(self) -> dict[str, Any]:
        """Serialize the MapSpec to a JSON-safe plain dictionary."""
        return {
            "basemap": self.basemap,
            "backend": self.backend,
            "center": list(self.center) if self.center is not None else None,
            "zoom": self.zoom,
            "pitch": self.pitch,
            "bearing": self.bearing,
            "width": self.width,
            "height": self.height,
            "legend": self.legend,
            "layers": [layer.to_dict() for layer in self.layers],
        }

    @classmethod
    def from_dict(cls, spec: dict[str, Any]) -> MapSpec:
        """Reconstruct a MapSpec from a dictionary."""
        return cls(
            layers=[Layer.from_dict(item) for item in (spec.get("layers") or [])],
            basemap=spec.get("basemap", "Esri.WorldTopoMap"),
            backend=str(spec.get("backend", "auto")),
            center=list(spec["center"]) if spec.get("center") is not None else None,
            zoom=spec.get("zoom"),
            pitch=float(spec.get("pitch", 0.0)),
            bearing=float(spec.get("bearing", 0.0)),
            width=str(spec.get("width", "100%")),
            height=str(spec.get("height", "600px")),
            legend=bool(spec.get("legend", True)),
        )

    def build(self) -> Any:
        """Materialize this declarative MapSpec into a live ``MapWidget``."""
        total_count = sum(_estimate_feature_count(layer.data) for layer in self.layers)
        map_cls = _select_backend_class(self.backend, feature_count=total_count)

        init_kwargs: dict[str, Any] = {
            "width": self.width,
            "height": self.height,
        }
        if self.center is not None:
            init_kwargs["center"] = list(self.center)
        if self.zoom is not None:
            init_kwargs["zoom"] = float(self.zoom)
        if self.pitch and hasattr(map_cls, "pitch"):
            init_kwargs["pitch"] = float(self.pitch)
        if self.bearing and hasattr(map_cls, "bearing"):
            init_kwargs["bearing"] = float(self.bearing)

        widget = map_cls(**init_kwargs)
        if self.basemap and hasattr(widget, "add_basemap"):
            widget.add_basemap(self.basemap)

        all_bounds: list[list[float]] = []
        for idx, layer in enumerate(self.layers):
            layer_name = layer.name or f"layer-{idx + 1}"
            enc = layer.encoding
            data = layer.data

            if is_xarray_dataarray(data) or layer.kind == "raster":
                if hasattr(widget, "add_xarray"):
                    added_id = widget.add_xarray(
                        data,
                        name=layer_name,
                        colormap=enc.cmap,
                        opacity=enc.opacity,
                        fit_bounds=False,
                    )
                    layer_meta = getattr(widget, "_layers", {}).get(
                        added_id or layer_name
                    )
                    if (
                        isinstance(layer_meta, dict)
                        and isinstance(layer_meta.get("bounds"), list)
                        and len(layer_meta["bounds"]) == 4
                    ):
                        all_bounds.append([float(b) for b in layer_meta["bounds"]])
                else:
                    warnings.warn(
                        f"Backend {type(widget).__name__} does not support raster layers "
                        f"via add_xarray(); skipping layer {layer_name!r}.",
                        UserWarning,
                        stacklevel=2,
                    )
                continue

            if layer.kind == "geoarrow" and hasattr(widget, "add_geoarrow"):
                self._add_via_geoarrow(widget, data, layer_name, enc, layer.tooltip)
                try:
                    bounds = get_bounds(data)
                except (TypeError, ValueError) as exc:
                    logger.debug(
                        "Failed to compute bounds for geoarrow layer %r: %s",
                        layer_name,
                        exc,
                    )
                    bounds = None
                if bounds:
                    all_bounds.append(list(bounds))
                continue

            fc = _coerce_to_geojson(data)
            bounds = get_bounds(fc)
            if bounds:
                all_bounds.append(list(bounds))

            has_polys = _has_polygon_features(fc)
            needs_3d = bool(enc.extruded or enc.elevation is not None)
            needs_data_encoding = bool(enc.color or enc.size is not None or needs_3d)

            used_geoarrow = False
            if (
                enc.color
                and not needs_3d
                and hasattr(widget, "add_choropleth")
                and layer.kind in ("auto", "choropleth")
                and has_polys
            ):
                self._add_via_choropleth(widget, fc, layer_name, enc, layer)
            elif needs_data_encoding and hasattr(widget, "add_geoarrow"):
                self._add_via_geoarrow(widget, fc, layer_name, enc, layer.tooltip)
                used_geoarrow = True
            elif hasattr(widget, "add_geojson"):
                if needs_data_encoding:
                    warnings.warn(
                        f"Backend {type(widget).__name__} cannot apply thematic encoding "
                        f"(color={enc.color!r}, size={enc.size!r}, elevation={enc.elevation!r}, "
                        f"extruded={enc.extruded!r}) on layer {layer_name!r}; "
                        f"rendering with default GeoJSON styling.",
                        UserWarning,
                        stacklevel=2,
                    )
                self._add_via_geojson(widget, fc, layer_name, layer)
            else:
                warnings.warn(
                    f"Backend {type(widget).__name__} has no compatible vector layer method "
                    f"for layer {layer_name!r}.",
                    UserWarning,
                    stacklevel=2,
                )

            if not used_geoarrow:
                tooltip_cols = _resolve_property_columns(fc, layer.tooltip)
                if tooltip_cols and hasattr(widget, "add_tooltip"):
                    try:
                        if _has_explicit_param(widget.add_tooltip, "properties"):
                            widget.add_tooltip(layer_name, properties=tooltip_cols)
                        else:
                            tmpl = _build_tooltip_template(fc, layer.tooltip)
                            if tmpl:
                                widget.add_tooltip(layer_name, template=tmpl)
                    except Exception as exc:
                        warnings.warn(
                            f"Failed to attach tooltip to layer {layer_name!r}: {exc}",
                            UserWarning,
                            stacklevel=2,
                        )

                popup_cols = _resolve_property_columns(fc, layer.popup)
                if (
                    popup_cols
                    and hasattr(widget, "add_popup")
                    and _has_explicit_param(widget.add_popup, "layer_id")
                ):
                    try:
                        widget.add_popup(layer_name, properties=popup_cols)
                    except Exception as exc:
                        warnings.warn(
                            f"Failed to attach popup to layer {layer_name!r}: {exc}",
                            UserWarning,
                            stacklevel=2,
                        )

        if all_bounds and self.center is None and hasattr(widget, "fit_bounds"):
            merged = [
                min(b[0] for b in all_bounds),
                min(b[1] for b in all_bounds),
                max(b[2] for b in all_bounds),
                max(b[3] for b in all_bounds),
            ]
            widget.fit_bounds(merged)

        return widget

    def _add_via_choropleth(
        self,
        widget: Any,
        fc: dict[str, Any],
        layer_name: str,
        enc: Encoding,
        layer: Layer,
    ) -> None:
        fn = widget.add_choropleth
        scheme = enc.scheme.lower()
        if scheme == "quantiles":
            scheme = "quantile"

        kwargs: dict[str, Any] = {}
        if _has_explicit_param(fn, "value_column"):
            kwargs["value_column"] = enc.color
        else:
            kwargs["column"] = enc.color

        if _has_explicit_param(fn, "cmap"):
            kwargs["cmap"] = enc.cmap
        if _has_explicit_param(fn, "classification"):
            kwargs["classification"] = scheme
        if _has_explicit_param(fn, "k"):
            kwargs["k"] = enc.k
        elif _has_explicit_param(fn, "n_classes"):
            kwargs["n_classes"] = enc.k
        if _has_explicit_param(fn, "layer_id"):
            kwargs["layer_id"] = layer_name
        elif _has_explicit_param(fn, "name"):
            kwargs["name"] = layer_name
        if _has_explicit_param(fn, "fill_opacity"):
            kwargs["fill_opacity"] = enc.opacity
        elif _has_explicit_param(fn, "opacity"):
            kwargs["opacity"] = enc.opacity
        if _has_explicit_param(fn, "fit_bounds"):
            kwargs["fit_bounds"] = False
        if _has_explicit_param(fn, "legend"):
            kwargs["legend"] = self.legend
        if _has_explicit_param(fn, "popup_properties"):
            popup_cols = _resolve_property_columns(fc, layer.popup)
            if popup_cols:
                kwargs["popup_properties"] = popup_cols

        fn(fc, **kwargs)

    def _add_via_geoarrow(
        self,
        widget: Any,
        data: Any,
        layer_name: str,
        enc: Encoding,
        tooltip: bool | list[str],
    ) -> None:
        kwargs: dict[str, Any] = {
            "name": layer_name,
            "opacity": enc.opacity,
            "fit_bounds": False,
        }
        if enc.color:
            kwargs["color_column"] = enc.color
            kwargs["colormap"] = enc.cmap
        if isinstance(enc.size, str):
            kwargs["radius_column"] = enc.size
        elif isinstance(enc.size, (int, float)):
            kwargs["radius"] = float(enc.size)
        if isinstance(enc.elevation, str):
            kwargs["elevation_column"] = enc.elevation
            kwargs["extruded"] = True if enc.extruded or enc.elevation else False
        elif isinstance(enc.elevation, (int, float)):
            kwargs["elevation"] = float(enc.elevation)
            kwargs["extruded"] = bool(enc.extruded)
        elif enc.extruded:
            kwargs["extruded"] = True
        if tooltip is not False:
            kwargs["tooltip_properties"] = tooltip
        widget.add_geoarrow(data, **kwargs)

    def _add_via_geojson(
        self,
        widget: Any,
        fc: dict[str, Any],
        layer_name: str,
        layer: Layer,
    ) -> None:
        fn = widget.add_geojson
        add_kwargs: dict[str, Any] = {"name": layer_name}
        if _has_explicit_param(fn, "fit_bounds"):
            add_kwargs["fit_bounds"] = False
        if _has_explicit_param(fn, "fly_to"):
            add_kwargs["fly_to"] = False
        is_google = getattr(widget, "_backend_name", lambda: "")() == "googlemaps"
        if layer.paint and _has_explicit_param(fn, "paint"):
            add_kwargs["paint"] = dict(layer.paint)
        if (
            is_google
            and layer.encoding is not None
            and layer.encoding.opacity is not None
            and _has_explicit_param(fn, "style")
        ):
            op = float(layer.encoding.opacity)
            add_kwargs["style"] = {
                "fillOpacity": op,
                "strokeOpacity": op,
                "opacity": op,
            }
        if _has_explicit_param(fn, "popup_properties"):
            if is_google and (layer.popup is False or layer.popup == []):
                add_kwargs["popup_properties"] = False
            else:
                popup_cols = _resolve_property_columns(fc, layer.popup)
                if popup_cols:
                    add_kwargs["popup_properties"] = popup_cols
        fn(fc, **add_kwargs)


def _has_polygon_features(fc: dict[str, Any]) -> bool:
    for feat in fc.get("features") or []:
        gtype = str((feat.get("geometry") or {}).get("type") or "")
        if "Polygon" in gtype:
            return True
    return False


def explore(
    data: Any,
    column: str | None = None,
    cmap: str = "viridis",
    scheme: str = "quantiles",
    k: int = 5,
    tooltip: bool | list[str] = True,
    popup: bool | list[str] = True,
    basemap: str | None = "Esri.WorldTopoMap",
    backend: str = "auto",
    name: str = "data",
    opacity: float = 0.85,
    legend: bool = True,
    height: str = "600px",
    width: str = "100%",
    center: list[float] | tuple[float, float] | None = None,
    zoom: float | None = None,
    paint: dict[str, Any] | None = None,
) -> Any:
    """One-line interactive map explorer for any geospatial or scientific Python dataset.

    Accepts ``GeoDataFrame``, ``pandas.DataFrame``, ``polars.DataFrame``,
    ``pyarrow.Table``, ``duckdb`` relations, ``xarray.DataArray``, GeoJSON dicts,
    lists of coordinate dicts (with ``lng``/``lon`` and ``lat`` keys),
    and local/remote file paths.

    Args:
        data: Input dataset to explore.
        column: Optional column name for thematic color encoding / choropleth.
        cmap: Colormap name (default ``"viridis"``).
        scheme: Classification scheme for choropleths (``quantiles``, ``equal_interval``, etc.).
        k: Number of classes when classifying numeric values.
        tooltip: Show hover tooltips (``True`` for auto columns, list of column names, or ``False``).
        popup: Enable click popups (``True``, list of column names, or ``False``).
        basemap: Basemap name (default ``"Esri.WorldTopoMap"``; pass ``None`` for blank canvas).
        backend: ``"auto"``, ``"maplibre"``, ``"deckgl"``, ``"leaflet"``, ``"openlayers"``,
            ``"mapbox"``, or ``"cesium"``.
        name: Layer name.
        opacity: Layer opacity (0-1).
        legend: Show thematic legend when ``column`` is specified.
        height: Map widget CSS height.
        width: Map widget CSS width.
        center: Optional explicit ``[lng, lat]`` center.
        zoom: Optional explicit initial zoom level.
        paint: Optional custom GL paint dictionary.

    Returns:
        Interactive ``MapWidget`` instance ready to display in Jupyter or export via ``.to_html()``.
    """
    spec = MapSpec(
        layers=[
            Layer(
                data=data,
                name=name,
                encoding=Encoding(
                    color=column,
                    cmap=cmap,
                    scheme=scheme,
                    k=k,
                    opacity=opacity,
                ),
                tooltip=tooltip,
                popup=popup,
                paint=paint,
            )
        ],
        basemap=basemap,
        backend=backend,
        center=center,
        zoom=zoom,
        width=width,
        height=height,
        legend=legend,
    )
    return spec.build()


__all__ = ["EXPLORE_SUPPORTED_BACKENDS", "Encoding", "Layer", "MapSpec", "explore"]
