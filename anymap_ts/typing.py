"""Shared type aliases, Literals, and TypedDicts for anymap-ts (PEP 561)."""

from __future__ import annotations

from typing import Any, Literal, TypedDict

ControlPosition = Literal[
    "top-left",
    "top-right",
    "bottom-left",
    "bottom-right",
]

LeafletControlPosition = Literal[
    "topleft",
    "topright",
    "bottomleft",
    "bottomright",
]

ProjectionType = Literal["mercator", "globe"]

ClassificationMethod = Literal[
    "quantile",
    "equal_interval",
    "natural_breaks",
    "fisher_jenks",
    "headtail_breaks",
    "std_mean",
    "box_plot",
    "manual",
]

BackendName = Literal[
    "maplibre",
    "mapbox",
    "leaflet",
    "openlayers",
    "deckgl",
    "cesium",
    "keplergl",
    "potree",
    "geolibre",
    "googlemaps",
    "rustgis",
    "arcgis",
    "d3geo",
    "globegl",
    "azuremaps",
    "echarts",
]

LayerType = Literal[
    "circle",
    "line",
    "fill",
    "fill-extrusion",
    "symbol",
    "raster",
    "heatmap",
    "hillshade",
    "color-relief",
    "background",
]

ColormapName = Literal[
    "viridis",
    "plasma",
    "inferno",
    "magma",
    "cividis",
    "Blues",
    "Greens",
    "Reds",
    "Oranges",
    "Purples",
    "Greys",
    "YlOrRd",
    "YlGnBu",
    "RdBu",
    "RdYlGn",
    "RdYlBu",
    "Spectral",
    "coolwarm",
    "terrain",
    "Set1",
    "Set2",
    "Set3",
    "tab10",
    "tab20",
]


class ViewState(TypedDict, total=False):
    """Serialized map camera view state."""

    center: list[float]
    zoom: float
    bearing: float
    pitch: float
    bounds: list[float]


class LegendItem(TypedDict):
    """A single legend swatch entry."""

    label: str
    color: str


class SerializedMapSpec(TypedDict, total=False):
    """Serialized declarative versioned map project specification (from ``to_dict()``)."""

    schema_version: str
    backend: str
    center: list[float]
    zoom: float
    width: str
    height: str
    style: str | dict[str, Any]
    bearing: float
    pitch: float
    layers: dict[str, Any]
    sources: dict[str, Any]
    controls: dict[str, Any]
    traits: dict[str, Any]
    js_calls: list[dict[str, Any]]
    metadata: dict[str, Any]


__all__ = [
    "BackendName",
    "ClassificationMethod",
    "ColormapName",
    "ControlPosition",
    "LayerType",
    "LeafletControlPosition",
    "LegendItem",
    "ProjectionType",
    "SerializedMapSpec",
    "ViewState",
]
