"""Ergonomic one-line ``explore()`` API and declarative ``MapSpec`` grammar."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from .adapters import is_xarray_dataarray
from .utils import get_bounds, to_geojson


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
        """Serialize layer spec (preserving JSON-safe data)."""
        return {
            "name": self.name,
            "kind": self.kind,
            "data": self.data,
            "encoding": self.encoding.to_dict(),
            "tooltip": self.tooltip,
            "popup": self.popup,
            "paint": dict(self.paint) if self.paint else None,
        }

    @classmethod
    def from_dict(cls, spec: dict[str, Any]) -> Layer:
        """Reconstruct a Layer from a dictionary."""
        enc_raw = spec.get("encoding")
        enc = Encoding.from_dict(enc_raw) if isinstance(enc_raw, dict) else Encoding()
        return cls(
            data=spec.get("data"),
            name=spec.get("name"),
            kind=str(spec.get("kind", "auto")),
            encoding=enc,
            tooltip=spec.get("tooltip", True),
            popup=spec.get("popup", True),
            paint=dict(spec["paint"]) if isinstance(spec.get("paint"), dict) else None,
        )


def _select_backend_class(backend: str, feature_count: int = 0) -> type[Any]:
    from . import (
        CesiumMap,
        DeckGLMap,
        LeafletMap,
        MapboxMap,
        MapLibreMap,
        OpenLayersMap,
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


def _build_tooltip_template(
    fc: dict[str, Any], tooltip: bool | list[str]
) -> str | None:
    if not tooltip:
        return None
    feats = fc.get("features") or []
    if not feats:
        return None
    sample_props = feats[0].get("properties") or {}
    cols = (
        [c for c in tooltip if c in sample_props]
        if isinstance(tooltip, list)
        else list(sample_props.keys())[:6]
    )
    if not cols:
        return None
    return "<br>".join(f"<strong>{col}:</strong> {{{col}}}" for col in cols)


@dataclass
class MapSpec:
    """Declarative, JSON-serializable map specification."""

    layers: list[Layer] = field(default_factory=list)
    basemap: str | None = "CartoDB.Positron"
    backend: str = "auto"
    center: list[float] | tuple[float, float] | None = None
    zoom: float | None = None
    pitch: float = 0.0
    bearing: float = 0.0
    width: str = "100%"
    height: str = "600px"
    legend: bool = True

    def to_dict(self) -> dict[str, Any]:
        """Serialize the MapSpec to a plain dictionary."""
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
            basemap=spec.get("basemap", "CartoDB.Positron"),
            backend=str(spec.get("backend", "auto")),
            center=spec.get("center"),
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
                    widget.add_xarray(
                        data,
                        name=layer_name,
                        colormap=enc.cmap,
                        opacity=enc.opacity,
                        fit_bounds=False,
                    )
                continue

            if layer.kind == "geoarrow" and hasattr(widget, "add_geoarrow"):
                widget.add_geoarrow(
                    data,
                    name=layer_name,
                    opacity=enc.opacity,
                    fit_bounds=False,
                )
                continue

            fc = to_geojson(data)
            bounds = get_bounds(fc)
            if bounds:
                all_bounds.append(list(bounds))

            if (
                enc.color
                and hasattr(widget, "add_choropleth")
                and layer.kind in ("auto", "choropleth")
                and _has_polygon_features(fc)
            ):
                scheme = enc.scheme.lower()
                if scheme == "quantiles":
                    scheme = "quantile"
                widget.add_choropleth(
                    fc,
                    column=enc.color,
                    cmap=enc.cmap,
                    classification=scheme,
                    k=enc.k,
                    layer_id=layer_name,
                    fill_opacity=enc.opacity,
                    fit_bounds=False,
                    legend=self.legend,
                )
            elif hasattr(widget, "add_geojson"):
                add_kwargs: dict[str, Any] = {"name": layer_name, "fit_bounds": False}
                if layer.paint:
                    add_kwargs["paint"] = layer.paint
                try:
                    widget.add_geojson(fc, **add_kwargs)
                except TypeError:
                    widget.add_geojson(fc, name=layer_name)

            tmpl = _build_tooltip_template(fc, layer.tooltip)
            if tmpl and hasattr(widget, "add_tooltip"):
                try:
                    widget.add_tooltip(layer_name, template=tmpl)
                except Exception:
                    pass

        if all_bounds and self.center is None and hasattr(widget, "fit_bounds"):
            merged = [
                min(b[0] for b in all_bounds),
                min(b[1] for b in all_bounds),
                max(b[2] for b in all_bounds),
                max(b[3] for b in all_bounds),
            ]
            widget.fit_bounds(merged)

        return widget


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
    basemap: str | None = "CartoDB.Positron",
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
    and local/remote file paths.

    Args:
        data: Input dataset to explore.
        column: Optional column name for thematic color encoding / choropleth.
        cmap: Colormap name (default ``"viridis"``).
        scheme: Classification scheme for choropleths (``quantiles``, ``equal_interval``, etc.).
        k: Number of classes when classifying numeric values.
        tooltip: Show hover tooltips (``True`` for auto columns, list of column names, or ``False``).
        popup: Enable click popups.
        basemap: Basemap name (default ``"CartoDB.Positron"``; pass ``None`` for blank canvas).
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


__all__ = ["Encoding", "Layer", "MapSpec", "explore"]
