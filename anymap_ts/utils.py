"""Utility functions for anymap-ts."""

from __future__ import annotations

import contextvars
import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.error import URLError

from ._http_security import (
    _ValidatingRedirectHandler as _ValidatingRedirectHandler,
)
from ._http_security import (
    open_validated_url,
    read_response_bounded,
    validate_http_url_scheme,
)

# Optional per-context URL validator (used by the MCP server to enforce SSRF
# policy on both initial URLs and HTTP 30x redirects during server-side fetches).
_FETCH_URL_VALIDATOR: contextvars.ContextVar[Callable[[str], str] | None] = (
    contextvars.ContextVar("_FETCH_URL_VALIDATOR", default=None)
)


# Check for optional dependencies
try:
    import geopandas as gpd

    HAS_GEOPANDAS = True
except ImportError:
    HAS_GEOPANDAS = False

try:
    import shapely.geometry

    HAS_SHAPELY = True
except ImportError:
    HAS_SHAPELY = False


def gdf_to_geojson(gdf: Any) -> dict:
    """Convert a GeoDataFrame to a GeoJSON dict in EPSG:4326.

    Web maps expect longitude/latitude coordinates, so a GeoDataFrame in any
    other CRS is reprojected first. One with no CRS is assumed to already be
    in longitude/latitude. Values that JSON cannot represent, such as pandas
    timestamps, are converted to strings so the result can always be sent to
    the browser.

    Args:
        gdf: A GeoDataFrame.

    Returns:
        A GeoJSON FeatureCollection dict.
    """
    result: dict[str, Any] = json.loads(to_wgs84(gdf).to_json(default=str))
    return result


def to_wgs84(gdf: Any) -> Any:
    """Return a GeoDataFrame in EPSG:4326, reprojecting it if needed.

    Args:
        gdf: A GeoDataFrame.

    Returns:
        The same GeoDataFrame if it has no CRS or is already in EPSG:4326,
        otherwise a reprojected copy.
    """
    crs = getattr(gdf, "crs", None)
    if crs is None or crs.to_epsg() == 4326:
        return gdf
    return gdf.to_crs(epsg=4326)


def to_geojson(data: Any) -> dict:
    """Convert various data formats to GeoJSON.

    Args:
        data: GeoJSON dict, GeoDataFrame, file path, or URL

    Returns:
        GeoJSON dict

    Raises:
        ValueError: If data cannot be converted
        ImportError: If geopandas is required but not installed
    """
    # Already a dict (GeoJSON)
    if isinstance(data, dict):
        return data

    # GeoDataFrame
    if HAS_GEOPANDAS and isinstance(data, gpd.GeoDataFrame):
        return gdf_to_geojson(data)

    # Scientific Python data adapters (DuckDB, PyArrow/GeoArrow, Polars, pandas, PySTAC)
    from .adapters import (
        arrow_to_geojson,
        dataframe_to_geojson,
        duckdb_to_geojson,
        geoparquet_to_geojson,
        is_arrow_object,
        is_duckdb_relation,
        is_pandas_dataframe,
        is_polars_dataframe,
        is_pystac_object,
        stac_to_geojson,
    )

    if is_duckdb_relation(data):
        return duckdb_to_geojson(data)
    if is_polars_dataframe(data) or is_pandas_dataframe(data):
        return dataframe_to_geojson(data)
    if is_arrow_object(data):
        return arrow_to_geojson(data)
    if is_pystac_object(data):
        return stac_to_geojson(data)

    # File path or URL
    if isinstance(data, (str, Path)):
        path_str = str(data)

        # If it's a URL, return as-is (will be handled by JS)
        if path_str.startswith(("http://", "https://")):
            return {"type": "url", "url": path_str}

        # Local GeoParquet / Parquet file
        if path_str.lower().endswith((".parquet", ".geoparquet")):
            return geoparquet_to_geojson(path_str)

        # Read file with geopandas
        if not HAS_GEOPANDAS:
            raise ImportError(
                "geopandas is required to read vector files. "
                "Install with: pip install anymap-ts[vector]"
            )

        gdf = gpd.read_file(path_str)
        return gdf_to_geojson(gdf)

    # Has __geo_interface__ (shapely geometry, etc.)
    if hasattr(data, "__geo_interface__"):
        geo = data.__geo_interface__
        if geo.get("type") in (
            "Point",
            "LineString",
            "Polygon",
            "MultiPoint",
            "MultiLineString",
            "MultiPolygon",
            "GeometryCollection",
        ):
            return {"type": "Feature", "geometry": geo, "properties": {}}
        return dict(geo)

    raise ValueError(f"Cannot convert {type(data)} to GeoJSON")


def fetch_geojson(url: str) -> dict:
    """Fetch GeoJSON data from a URL.

    Args:
        url: URL to fetch GeoJSON from

    Returns:
        GeoJSON dict

    Raises:
        ValueError: If the URL cannot be fetched or parsed
    """
    safe_url = validate_http_url_scheme(url)
    validator = _FETCH_URL_VALIDATOR.get()
    try:
        with open_validated_url(safe_url, timeout=30, validator=validator) as response:
            charset = response.headers.get_content_charset() or "utf-8"
            raw = read_response_bounded(response)
            data = raw.decode(charset)
            parsed: dict[str, Any] = json.loads(data)
            return parsed
    except URLError as e:
        raise ValueError(f"Failed to fetch GeoJSON from URL: {e}") from e
    except UnicodeDecodeError as e:
        raise ValueError(f"Failed to decode response as UTF-8: {e}") from e
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON at URL: {e}") from e


_GEOJSON_GEOMETRY_TYPES = frozenset(
    {
        "Point",
        "MultiPoint",
        "LineString",
        "MultiLineString",
        "Polygon",
        "MultiPolygon",
        "GeometryCollection",
    }
)


def _safe_is_file(candidate: str | Path) -> bool:
    """Return True if ``candidate`` is an existing local file, guarding against OSError."""
    try:
        return Path(candidate).is_file()
    except OSError:
        return False


def load_feature_collection(data: Any) -> dict[str, Any]:
    """Load and normalize geospatial data into a GeoJSON FeatureCollection dict.

    Supports HTTP(S) GeoJSON URLs, inline JSON strings, local GeoJSON/JSON or
    vector files, GeoDataFrames, scientific Python data adapters, GeoJSON
    FeatureCollection/Feature/Geometry dicts, and ``__geo_interface__`` objects.

    Args:
        data: Geospatial input data.

    Returns:
        Normalized GeoJSON FeatureCollection dict.

    Raises:
        ValueError: If the data cannot be loaded or normalized to a FeatureCollection.
    """
    raw: Any
    if isinstance(data, str) and data.lower().startswith(("http://", "https://")):
        raw = fetch_geojson(data)
    elif isinstance(data, str) and data.strip().startswith("{"):
        try:
            raw = json.loads(data)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid GeoJSON string: {exc}") from exc
    elif isinstance(data, (str, Path)) and _safe_is_file(data):
        p = Path(data)
        if p.suffix.lower() in {".json", ".geojson"}:
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid GeoJSON file: {exc}") from exc
            if isinstance(raw, dict) and "crs" in raw and HAS_GEOPANDAS:
                raw = to_geojson(data)
        else:
            raw = to_geojson(data)
    else:
        raw = to_geojson(data)

    if isinstance(raw, dict):
        geo_type = raw.get("type")
        if geo_type == "FeatureCollection":
            return raw
        if geo_type == "Feature":
            return {"type": "FeatureCollection", "features": [raw]}
        if geo_type in _GEOJSON_GEOMETRY_TYPES:
            return {
                "type": "FeatureCollection",
                "features": [{"type": "Feature", "geometry": raw, "properties": {}}],
            }

    raise ValueError(
        "Expected a GeoJSON FeatureCollection, Feature, Geometry, or GeoDataFrame"
    )


def get_bounds(data: Any) -> list[float] | None:
    """Calculate bounds from GeoJSON or GeoDataFrame.

    Args:
        data: GeoJSON dict or GeoDataFrame

    Returns:
        [west, south, east, north] bounds or None
    """
    if HAS_GEOPANDAS and isinstance(data, gpd.GeoDataFrame):
        if len(data) == 0:
            return None
        bounds = to_wgs84(data).total_bounds
        vals = [float(bounds[0]), float(bounds[1]), float(bounds[2]), float(bounds[3])]
        if not all(math.isfinite(v) for v in vals):
            return None
        return vals

    if isinstance(data, dict):
        if HAS_SHAPELY:
            return _get_geojson_bounds_shapely(data)
        return _get_geojson_bounds_simple(data)

    return None


def _get_geojson_bounds_shapely(geojson: dict) -> list[float] | None:
    """Get bounds using shapely."""
    try:
        features = geojson.get("features", [geojson])
        if not features:
            return None

        geometries = []
        for f in features:
            geom = f.get("geometry") if "geometry" in f else f
            if geom:
                geometries.append(shapely.geometry.shape(geom))

        if not geometries:
            return None

        collection = shapely.geometry.GeometryCollection(geometries)
        bounds = collection.bounds
        if len(bounds) != 4 or not all(math.isfinite(float(v)) for v in bounds):
            return None
        return [float(v) for v in bounds]  # (minx, miny, maxx, maxy)
    except Exception:
        return None


def _get_geojson_bounds_simple(geojson: dict) -> list[float] | None:
    """Get bounds without shapely (simple coordinate extraction)."""
    try:
        coords: list[Any] = []
        _extract_coordinates(geojson, coords)

        if not coords:
            return None

        lngs = [c[0] for c in coords]
        lats = [c[1] for c in coords]

        return [min(lngs), min(lats), max(lngs), max(lats)]
    except Exception:
        return None


def _extract_coordinates(obj: Any, coords: list) -> None:
    """Recursively extract coordinates from GeoJSON."""
    if isinstance(obj, dict):
        if "coordinates" in obj:
            _flatten_coords(obj["coordinates"], coords)
        else:
            for value in obj.values():
                _extract_coordinates(value, coords)
    elif isinstance(obj, list):
        for item in obj:
            _extract_coordinates(item, coords)


def _flatten_coords(coord_array: Any, coords: list) -> None:
    """Flatten nested coordinate arrays."""
    if not coord_array:
        return
    if isinstance(coord_array[0], (int, float)):
        coords.append(coord_array[:2])
    else:
        for item in coord_array:
            _flatten_coords(item, coords)


def infer_layer_type(geojson: dict) -> str:
    """Infer MapLibre layer type from GeoJSON geometry.

    Args:
        geojson: GeoJSON dict

    Returns:
        Layer type ('circle', 'line', 'fill')
    """
    geometry_type = None

    if geojson.get("type") == "FeatureCollection":
        features = geojson.get("features") or []
        for feat in features:
            if isinstance(feat, dict):
                geom = feat.get("geometry")
                if isinstance(geom, dict) and geom.get("type"):
                    geometry_type = geom.get("type")
                    break
    elif geojson.get("type") == "Feature":
        geom = geojson.get("geometry")
        geometry_type = geom.get("type") if isinstance(geom, dict) else None
    else:
        geometry_type = geojson.get("type")

    type_map = {
        "Point": "circle",
        "MultiPoint": "circle",
        "LineString": "line",
        "MultiLineString": "line",
        "Polygon": "fill",
        "MultiPolygon": "fill",
        "GeometryCollection": "fill",
    }

    return type_map.get(str(geometry_type), "circle")


def get_default_paint(layer_type: str) -> dict[str, Any]:
    """Get default paint properties for a layer type.

    Args:
        layer_type: MapLibre layer type

    Returns:
        Paint properties dict
    """
    defaults: dict[str, dict[str, Any]] = {
        "circle": {
            "circle-radius": 5,
            "circle-color": "#3388ff",
            "circle-opacity": 0.8,
            "circle-stroke-width": 1,
            "circle-stroke-color": "#ffffff",
        },
        "line": {
            "line-color": "#3388ff",
            "line-width": 2,
            "line-opacity": 0.8,
        },
        "fill": {
            "fill-color": "#3388ff",
            "fill-opacity": 0.5,
            "fill-outline-color": "#0000ff",
        },
        "fill-extrusion": {
            "fill-extrusion-color": "#3388ff",
            "fill-extrusion-opacity": 0.6,
            "fill-extrusion-height": 100,
        },
        "raster": {
            "raster-opacity": 1,
        },
        "heatmap": {
            "heatmap-opacity": 0.8,
        },
    }
    return dict(defaults.get(layer_type, {}))


# -------------------------------------------------------------------------
# Choropleth Utilities
# -------------------------------------------------------------------------

# Check for matplotlib
try:
    import matplotlib.pyplot as plt

    HAS_MATPLOTLIB = True
except ImportError:
    HAS_MATPLOTLIB = False
    plt = None  # type: ignore

# Fallback colormaps when matplotlib is not available
_FALLBACK_COLORMAPS = {
    "viridis": ["#440154", "#31688e", "#26838f", "#6cce5a", "#fde725"],
    "Blues": ["#f7fbff", "#9ecae1", "#4292c6", "#2171b5", "#08306b"],
    "Reds": ["#fff5f0", "#fc9272", "#ef3b2c", "#cb181d", "#67000d"],
    "YlOrRd": ["#ffffcc", "#feb24c", "#fc4e2a", "#bd0026", "#800026"],
}


def _rgb_to_hex(rgb: tuple) -> str:
    """Convert RGB tuple (0-1 range) to hex color string.

    Args:
        rgb: Tuple of (r, g, b) or (r, g, b, a) values in 0-1 range.

    Returns:
        Hex color string like '#ff0000'.
    """
    r, g, b = rgb[:3]
    return f"#{int(r * 255):02x}{int(g * 255):02x}{int(b * 255):02x}"


def get_choropleth_colors(cmap: str, k: int) -> list[str]:
    """Get colors for a choropleth map using matplotlib colormaps.

    Uses matplotlib colormaps when available, falling back to a small
    set of built-in colormaps if matplotlib is not installed.

    Args:
        cmap: Colormap name. Any matplotlib colormap is supported when
            matplotlib is installed. Common options include:
            - Sequential: 'viridis', 'plasma', 'inferno', 'magma', 'cividis',
              'Blues', 'Greens', 'Reds', 'Oranges', 'Purples', 'Greys'
            - Diverging: 'RdBu', 'RdYlGn', 'RdYlBu', 'Spectral', 'coolwarm',
              'bwr', 'seismic'
            - Qualitative: 'Set1', 'Set2', 'Set3', 'Paired', 'tab10', 'tab20'
            - Perceptually uniform: 'viridis', 'plasma', 'inferno', 'magma'
        k: Number of classes/colors to generate.

    Returns:
        List of k hex color strings.

    Raises:
        ValueError: If colormap is not found.

    Example:
        >>> colors = get_choropleth_colors('viridis', 5)
        >>> colors
        ['#440154', '#3b528b', '#21918c', '#5ec962', '#fde725']
    """
    if k <= 0:
        raise ValueError(f"k must be a positive integer, got {k}")

    if HAS_MATPLOTLIB:
        try:
            # Get the colormap from matplotlib
            colormap = plt.get_cmap(cmap)

            # Sample k colors evenly from the colormap
            colors = []
            for i in range(k):
                # Sample at evenly spaced points
                position = i / (k - 1) if k > 1 else 0.5
                rgba = colormap(position)
                colors.append(_rgb_to_hex(rgba))

            return colors

        except ValueError:
            raise ValueError(
                f"Unknown colormap '{cmap}'. See matplotlib colormap documentation "
                "for available options: https://matplotlib.org/stable/gallery/color/colormap_reference.html"
            )
    else:
        # Fallback to built-in colormaps
        if cmap not in _FALLBACK_COLORMAPS:
            available = ", ".join(sorted(_FALLBACK_COLORMAPS.keys()))
            raise ValueError(
                f"Colormap '{cmap}' not available. Without matplotlib, only these "
                f"colormaps are available: {available}. "
                "Install matplotlib for full colormap support: pip install matplotlib"
            )

        full_colors = _FALLBACK_COLORMAPS[cmap]

        if k <= len(full_colors):
            # Sample evenly from the colormap
            step = len(full_colors) / k
            indices = [int(i * step) for i in range(k)]
            return [full_colors[i] for i in indices]
        else:
            # Interpolate if we need more colors than available
            # For simplicity, just repeat the last colors
            colors = full_colors[:]
            while len(colors) < k:
                colors.append(colors[-1])
            return colors[:k]


def compute_breaks(
    values: list[float],
    classification: str,
    k: int,
    manual_breaks: list[float] | None = None,
) -> list[float]:
    """Compute classification breaks for choropleth maps.

    Args:
        values: List of numeric values to classify.
        classification: Classification method ('quantile', 'equal_interval',
            'natural_breaks', 'manual').
        k: Number of classes.
        manual_breaks: Custom break values for 'manual' classification.

    Returns:
        List of break values (k+1 values defining class boundaries).

    Raises:
        ValueError: If classification method is invalid or breaks are incorrect.
    """
    if k <= 0:
        raise ValueError(f"k must be a positive integer, got {k}")

    if classification == "manual":
        if manual_breaks is None:
            raise ValueError("manual_breaks required for 'manual' classification")
        if len(manual_breaks) != k + 1:
            raise ValueError(f"manual_breaks must have {k + 1} values for {k} classes")
        return manual_breaks

    finite_values: list[float] = []
    for v in values:
        if v is None or isinstance(v, bool):
            continue
        try:
            fv = float(v)
            if math.isfinite(fv):
                finite_values.append(fv)
        except (TypeError, ValueError):
            continue
    if not finite_values:
        raise ValueError("values must contain at least one finite numeric value")

    sorted_values = sorted(finite_values)
    min_val = sorted_values[0]
    max_val = sorted_values[-1]

    if classification == "quantile":
        # Equal number of features per class
        breaks = [min_val]
        for i in range(1, k):
            idx = int(len(sorted_values) * i / k)
            breaks.append(sorted_values[idx])
        breaks.append(max_val)
        return breaks

    elif classification == "equal_interval":
        # Equal value ranges
        interval = (max_val - min_val) / k
        breaks = [min_val + i * interval for i in range(k + 1)]
        return breaks

    elif classification in ("natural_breaks", "fisher_jenks"):
        # Try mapclassify first, then jenkspy, then quantile fallback for fisher_jenks
        try:
            import mapclassify

            cls = mapclassify.FisherJenks(finite_values, k=k)
            return [min_val] + [float(b) for b in cls.bins]
        except ImportError:
            pass
        try:
            import jenkspy

            jenks_breaks: list[float] = list(
                jenkspy.jenks_breaks(finite_values, n_classes=k)
            )
            return jenks_breaks
        except ImportError:
            if classification == "fisher_jenks":
                # Pure-Python quantile fallback when neither mapclassify nor jenkspy is installed
                breaks = [min_val]
                for i in range(1, k):
                    idx = int(len(sorted_values) * i / k)
                    breaks.append(sorted_values[idx])
                breaks.append(max_val)
                return breaks
            raise ImportError(
                "jenkspy or mapclassify is required for natural_breaks classification. "
                "Install with: pip install jenkspy"
            )

    elif classification == "headtail_breaks":
        breaks = [min_val]
        subset = sorted_values[:]
        while len(breaks) < k and len(subset) > 1:
            mean_val = sum(subset) / len(subset)
            breaks.append(mean_val)
            tail = [v for v in subset if v > mean_val]
            if not tail or len(tail) == len(subset):
                break
            subset = tail
        while len(breaks) < k:
            breaks.append(max_val)
        breaks.append(max_val)
        return breaks[: k + 1]

    elif classification == "std_mean":
        mean_val = sum(sorted_values) / len(sorted_values)
        var = sum((v - mean_val) ** 2 for v in sorted_values) / max(
            1, len(sorted_values)
        )
        std = var**0.5
        if std == 0:
            return [min_val + (max_val - min_val) * i / k for i in range(k + 1)]
        half = k / 2.0
        breaks = [min_val]
        for i in range(1, k):
            edge = mean_val + (i - half) * std
            breaks.append(max(min_val, min(max_val, edge)))
        breaks.append(max_val)
        return sorted(breaks)

    elif classification == "box_plot":
        n = len(sorted_values)
        q1 = sorted_values[int(n * 0.25)]
        med = sorted_values[int(n * 0.5)]
        q3 = sorted_values[int(n * 0.75)]
        iqr = q3 - q1
        low_hinge = max(min_val, q1 - 1.5 * iqr)
        high_hinge = min(max_val, q3 + 1.5 * iqr)
        candidates = [min_val, low_hinge, q1, med, q3, high_hinge, max_val]
        if len(candidates) >= k + 1:
            step = (len(candidates) - 1) / k
            return [candidates[round(i * step)] for i in range(k + 1)]
        interval = (max_val - min_val) / k
        return [min_val + i * interval for i in range(k + 1)]

    else:
        raise ValueError(
            f"Unknown classification method '{classification}'. "
            "Options: 'quantile', 'equal_interval', 'natural_breaks', "
            "'fisher_jenks', 'headtail_breaks', 'std_mean', 'box_plot', 'manual'"
        )


def build_step_expression(column: str, breaks: list[float], colors: list[str]) -> list:
    """Build a MapLibre step expression for choropleth styling.

    Args:
        column: Property name to style by.
        breaks: Break values (k+1 values for k classes).
        colors: List of k colors for each class.

    Returns:
        MapLibre step expression as a list.
    """
    # MapLibre step expression format:
    # ["step", ["get", "property"], color0, break1, color1, break2, color2, ...]
    stops: list[list[Any]] = []

    # Add breaks and colors (skip the first break which is the minimum)
    for i in range(1, len(breaks) - 1):
        stops.append([breaks[i], colors[i]])

    # Handle the last class
    if len(colors) > len(breaks) - 1:
        stops.append([breaks[-1], colors[-1]])

    # Step stops must be strictly ascending, but quantile breaks repeat when
    # many features share a value. A step expression picks the last stop that
    # is <= the input, so for a repeated stop keep the color of the last one.
    deduped: list[list[Any]] = []
    for stop in stops:
        if deduped and stop[0] <= deduped[-1][0]:
            deduped[-1][1] = stop[1]
        else:
            deduped.append(stop)

    expr: list[Any] = ["step", ["get", column], colors[0]]
    for value, color in deduped:
        expr.extend([value, color])
    return expr
