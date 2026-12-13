"""Zero-copy GeoArrow / columnar binary transport helpers for anymap-ts.

Packs Point, LineString/MultiLineString, and Polygon/MultiPolygon geospatial
datasets (GeoDataFrame, PyArrow/GeoArrow Table, Polars, pandas, DuckDB
relations, GeoJSON, or coordinate lists) into compact little-endian typed-array
binary buffers transmitted via anywidget's binary comm frames
(``buffers=[...]``), enabling GPU-accelerated Deck.gl rendering with zero JSON
geometry serialization overhead.
"""

from __future__ import annotations

import array
import base64
import json
import math
import warnings
from typing import Any

from .adapters import (
    arrow_to_geojson,
    is_arrow_object,
    is_duckdb_relation,
    is_geodataframe,
    is_pandas_dataframe,
    is_polars_dataframe,
)

# Built-in 5-stop RGB ramps for continuous numeric color_column mapping
_COLORMAPS: dict[str, list[tuple[int, int, int]]] = {
    "viridis": [
        (68, 1, 84),
        (59, 82, 139),
        (33, 145, 140),
        (94, 201, 98),
        (253, 231, 37),
    ],
    "plasma": [
        (13, 8, 135),
        (126, 3, 168),
        (204, 71, 120),
        (248, 149, 64),
        (240, 249, 33),
    ],
    "magma": [
        (0, 0, 4),
        (81, 18, 124),
        (183, 55, 121),
        (252, 137, 97),
        (252, 253, 191),
    ],
    "coolwarm": [
        (59, 76, 192),
        (141, 176, 254),
        (221, 221, 221),
        (244, 154, 123),
        (180, 4, 38),
    ],
    "blues": [
        (239, 243, 255),
        (189, 215, 231),
        (107, 174, 214),
        (49, 130, 189),
        (8, 81, 156),
    ],
    "greens": [
        (237, 248, 233),
        (186, 228, 179),
        (116, 196, 118),
        (49, 163, 84),
        (0, 109, 44),
    ],
    "reds": [
        (254, 229, 217),
        (252, 174, 145),
        (251, 106, 74),
        (222, 45, 38),
        (165, 15, 21),
    ],
}

_CATEGORICAL_PALETTE: list[tuple[int, int, int]] = [
    (31, 119, 180),
    (255, 127, 14),
    (44, 160, 44),
    (214, 39, 40),
    (148, 103, 189),
    (140, 86, 75),
    (227, 119, 194),
    (127, 127, 127),
    (188, 189, 34),
    (23, 190, 207),
]


def _clamp_u8(val: int) -> int:
    return max(0, min(255, int(val)))


def _parse_rgba(
    color: list[int] | tuple[int, ...] | str | None,
) -> tuple[int, int, int, int]:
    """Normalize a hex string or RGB(A) sequence into an RGBA 4-tuple (0-255)."""
    default = (51, 136, 255, 210)
    if color is None:
        return default
    if isinstance(color, str):
        c = color.strip().lstrip("#")
        if len(c) == 3:
            c = "".join(ch * 2 for ch in c)
        try:
            if len(c) == 6:
                return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), 220)
            if len(c) == 8:
                return (
                    int(c[0:2], 16),
                    int(c[2:4], 16),
                    int(c[4:6], 16),
                    int(c[6:8], 16),
                )
        except ValueError:
            return default
        return default
    try:
        vals = [_clamp_u8(int(v)) for v in color]
    except (TypeError, ValueError):
        return default
    if len(vals) == 3:
        return (vals[0], vals[1], vals[2], 220)
    if len(vals) >= 4:
        return (vals[0], vals[1], vals[2], vals[3])
    return default


def _sample_ramp(
    t: float, ramp: list[tuple[int, int, int]], alpha: int = 220
) -> tuple[int, int, int, int]:
    """Interpolate an RGB color at normalized t in [0, 1] along a ramp."""
    t_clamped = max(0.0, min(1.0, t))
    pos = t_clamped * (len(ramp) - 1)
    idx = min(int(pos), len(ramp) - 2)
    frac = pos - idx
    c0 = ramp[idx]
    c1 = ramp[idx + 1]
    return (
        int(round(c0[0] + (c1[0] - c0[0]) * frac)),
        int(round(c0[1] + (c1[1] - c0[1]) * frac)),
        int(round(c0[2] + (c1[2] - c0[2]) * frac)),
        alpha,
    )


def _finite_float(val: Any, default: float) -> float:
    """Convert ``val`` to a finite float, returning ``default`` for None/NaN/Inf/invalid."""
    if val is None or isinstance(val, bool):
        return float(default)
    try:
        fv = float(val)
        return fv if math.isfinite(fv) else float(default)
    except (TypeError, ValueError):
        return float(default)


def _resolve_feature_colors(
    values: list[Any] | None,
    count: int,
    default_rgba: tuple[int, int, int, int],
    colormap: str = "viridis",
) -> list[tuple[int, int, int, int]]:
    """Map an optional per-feature value sequence to RGBA 4-tuples."""
    if not values or count == 0:
        return [default_rgba] * count

    # Check if values are numeric
    numeric: list[float | None] = []
    finite_nums: list[float] = []
    for v in values[:count]:
        if v is None or isinstance(v, bool):
            numeric.append(None)
            continue
        try:
            fv = float(v)
            if math.isfinite(fv):
                numeric.append(fv)
                finite_nums.append(fv)
            else:
                numeric.append(None)
        except (TypeError, ValueError):
            numeric.append(None)

    alpha = default_rgba[3]
    if (
        finite_nums
        and len(finite_nums) >= len([v for v in values[:count] if v is not None]) * 0.5
    ):
        vmin = min(finite_nums)
        vmax = max(finite_nums)
        span = (vmax - vmin) if vmax > vmin else 1.0
        ramp = _COLORMAPS.get(colormap.lower(), _COLORMAPS["viridis"])
        out: list[tuple[int, int, int, int]] = []
        for num_val in numeric:
            if num_val is None:
                out.append(default_rgba)
            else:
                out.append(_sample_ramp((num_val - vmin) / span, ramp, alpha=alpha))
        return out

    # Categorical mapping (coerce unhashable values like list/dict safely)
    cat_map: dict[Any, tuple[int, int, int, int]] = {}
    out_cat: list[tuple[int, int, int, int]] = []
    for v in values[:count]:
        if v is None:
            out_cat.append(default_rgba)
            continue
        try:
            hash(v)
            key: Any = v
        except TypeError:
            key = json.dumps(v, sort_keys=True, default=str)
        if key not in cat_map:
            rgb = _CATEGORICAL_PALETTE[len(cat_map) % len(_CATEGORICAL_PALETTE)]
            cat_map[key] = (rgb[0], rgb[1], rgb[2], alpha)
        out_cat.append(cat_map[key])
    return out_cat


def _to_json_scalar(val: Any) -> Any:
    """Normalize NumPy scalars, dates, and other objects to JSON-safe Python scalars."""
    if val is None or isinstance(val, (str, bool, int)):
        return val
    if type(val).__name__ in ("NaTType", "NAType"):
        return None
    if isinstance(val, float):
        return val if math.isfinite(val) else None
    if hasattr(val, "isoformat") and callable(val.isoformat):
        try:
            return str(val.isoformat())
        except Exception:
            pass
    if hasattr(val, "item") and callable(val.item):
        try:
            return _to_json_scalar(val.item())
        except Exception:
            pass
    if isinstance(val, (list, tuple)):
        return [_to_json_scalar(v) for v in val]
    if isinstance(val, dict):
        return {str(k): _to_json_scalar(v) for k, v in val.items()}
    return str(val)


def _extract_columnar_properties(
    props_list: list[dict[str, Any]],
    tooltip_properties: list[str] | bool | None,
) -> dict[str, list[Any]] | None:
    """Build a compact JSON-safe columnar property dictionary for binary picking/tooltips."""
    if not tooltip_properties or not props_list:
        return None
    if tooltip_properties is True:
        keys: list[str] = []
        seen: set[str] = set()
        for row in props_list[:20]:
            for k in row:
                if k not in seen and len(keys) < 12:
                    seen.add(k)
                    keys.append(k)
    else:
        keys = list(tooltip_properties)
    if not keys:
        return None
    cols: dict[str, list[Any]] = {k: [] for k in keys}
    for row in props_list:
        for k in keys:
            cols[k].append(_to_json_scalar(row.get(k)))
    return cols


def _normalize_to_features(data: Any) -> list[dict[str, Any]]:
    """Convert any supported geospatial input into a list of GeoJSON Feature dicts."""
    if is_duckdb_relation(data):
        data = data.df()
    if isinstance(data, dict):
        if data.get("type") == "FeatureCollection":
            return list(data.get("features") or [])
        if data.get("type") == "Feature":
            return [data]
    if isinstance(data, list):
        if not data:
            return []
        if all(
            isinstance(item, dict) and item.get("type") == "Feature" for item in data
        ):
            return list(data)
    from .utils import to_geojson

    fc = to_geojson(data)
    if fc.get("type") == "FeatureCollection":
        return list(fc.get("features") or [])
    if fc.get("type") == "Feature":
        return [fc]
    return []


def _pack_records(
    records: list[dict[str, Any]],
    lng_column: str | None,
    lat_column: str | None,
    radius: float,
    radius_column: str | None,
    lngs: list[float],
    lats: list[float],
    radii: list[float],
    color_column: str | None = None,
    color_values: list[Any] | None = None,
    props_out: list[dict[str, Any]] | None = None,
) -> None:
    """Extract lng, lat, radius, and optional color/properties from record dicts."""
    if not records:
        return
    cols = list(records[0].keys())
    if lng_column is not None and lng_column not in cols:
        if not any(lng_column in r for r in records):
            raise ValueError(
                f"Longitude column {lng_column!r} not found in records: {cols}"
            )
    if lat_column is not None and lat_column not in cols:
        if not any(lat_column in r for r in records):
            raise ValueError(
                f"Latitude column {lat_column!r} not found in records: {cols}"
            )
    lc = lng_column or next(
        (c for c in cols if c.lower() in ("lng", "lon", "longitude", "x")),
        None,
    )
    tc = lat_column or next(
        (c for c in cols if c.lower() in ("lat", "latitude", "y")), None
    )
    if not lc or not tc:
        raise ValueError("Could not infer longitude/latitude columns.")
    for row in records:
        x, y = row.get(lc), row.get(tc)
        if x is not None and y is not None:
            try:
                fx, fy = float(x), float(y)
            except (TypeError, ValueError):
                continue
            if math.isfinite(fx) and math.isfinite(fy):
                lngs.append(fx)
                lats.append(fy)
                rv = row.get(radius_column) if radius_column else None
                radii.append(_finite_float(rv, radius))
                if color_values is not None and color_column is not None:
                    color_values.append(row.get(color_column))
                if props_out is not None:
                    props_out.append(row)


def _try_import_numpy() -> Any | None:
    """Import numpy if available, returning None otherwise."""
    try:
        import numpy as np

        return np
    except ImportError:
        return None


def _infer_lng_lat_columns(
    cols: list[str],
    lng_column: str | None,
    lat_column: str | None,
) -> tuple[str | None, str | None]:
    """Infer and validate longitude and latitude column names from a column list."""
    col_set = set(cols)
    if lng_column is not None and lng_column not in col_set:
        raise ValueError(
            f"Longitude column {lng_column!r} not found in columns: {cols}"
        )
    if lat_column is not None and lat_column not in col_set:
        raise ValueError(f"Latitude column {lat_column!r} not found in columns: {cols}")
    lc = lng_column or next(
        (c for c in cols if c.lower() in ("lng", "lon", "longitude", "x")),
        None,
    )
    tc = lat_column or next(
        (c for c in cols if c.lower() in ("lat", "latitude", "y")),
        None,
    )
    return lc, tc


def _pack_numeric_colors_numpy(
    np: Any,
    vals: Any,
    default_rgba: tuple[int, int, int, int],
    colormap: str,
) -> bytes:
    """Vectorized continuous colormap interpolation into packed uint8 RGBA bytes."""
    n = len(vals)
    if n == 0:
        return b""
    fvals = np.asarray(vals, dtype=np.float64)
    finite_mask = np.isfinite(fvals)
    if not bool(np.any(finite_mask)):
        out = np.empty((n, 4), dtype=np.uint8)
        out[:] = default_rgba
        return bytes(out.tobytes())

    ramp = np.asarray(
        _COLORMAPS.get(colormap.lower(), _COLORMAPS["viridis"]),
        dtype=np.float64,
    )
    vmin = float(np.min(fvals[finite_mask]))
    vmax = float(np.max(fvals[finite_mask]))
    span = vmax - vmin
    safe_vals = np.where(finite_mask, fvals, vmin)
    if not math.isfinite(span):
        half_vmin = 0.5 * vmin
        half_span = 0.5 * vmax - half_vmin
        t = (
            np.clip((0.5 * safe_vals - half_vmin) / half_span, 0.0, 1.0)
            if half_span > 0.0
            else np.zeros(n, dtype=np.float64)
        )
    else:
        denom = span if span > 0.0 else 1.0
        t = np.clip((safe_vals - vmin) / denom, 0.0, 1.0)
    pos = t * (len(ramp) - 1)
    idx = np.minimum(np.floor(pos).astype(np.intp), len(ramp) - 2)
    frac = (pos - idx)[:, None]
    c0 = ramp[idx]
    c1 = ramp[idx + 1]
    rgb = np.rint(c0 + (c1 - c0) * frac).astype(np.uint8)
    out = np.empty((n, 4), dtype=np.uint8)
    out[:, :3] = rgb
    out[:, 3] = default_rgba[3]
    if not bool(np.all(finite_mask)):
        out[~finite_mask] = default_rgba
    return bytes(out.tobytes())


def _resolve_colors_to_bytes_numpy(
    np: Any,
    color_values: Any,
    n: int,
    default_rgba: tuple[int, int, int, int],
    colormap: str,
) -> bytes:
    """Pack per-point RGBA colors using vectorized NumPy when possible."""
    if n == 0:
        return b""
    if color_values is None:
        out = np.empty((n, 4), dtype=np.uint8)
        out[:] = default_rgba
        return bytes(out.tobytes())

    if isinstance(color_values, np.ndarray):
        if np.issubdtype(color_values.dtype, np.number) and not np.issubdtype(
            color_values.dtype, np.bool_
        ):
            fvals = np.asarray(color_values, dtype=np.float64)
            finite_count = int(np.count_nonzero(np.isfinite(fvals)))
            if finite_count > 0 and finite_count >= n * 0.5:
                return _pack_numeric_colors_numpy(np, fvals, default_rgba, colormap)
        val_list = color_values.tolist()
    else:
        val_list = list(color_values)

    rgba_list = _resolve_feature_colors(val_list, n, default_rgba, colormap=colormap)
    return bytes(np.asarray(rgba_list, dtype=np.uint8).tobytes())


def _extract_radii_numpy(
    np: Any,
    raw_rad: Any,
    mask: Any,
    n: int,
    default_radius: float,
) -> Any:
    """Extract masked float32 radii array with finite fallback to default_radius."""
    if n == 0:
        return np.empty(0, dtype="<f4")
    if raw_rad is None:
        return np.full(n, float(default_radius), dtype="<f4")
    if (
        isinstance(raw_rad, np.ndarray)
        and np.issubdtype(raw_rad.dtype, np.number)
        and not np.issubdtype(raw_rad.dtype, np.bool_)
    ):
        masked = np.asarray(raw_rad[mask], dtype=np.float64)
        return np.where(np.isfinite(masked), masked, float(default_radius)).astype(
            "<f4", copy=False
        )
    # Object / nullable / bool column fallback (works for both boolean masks and index arrays)
    arr = (
        raw_rad
        if isinstance(raw_rad, np.ndarray)
        else np.asarray(raw_rad, dtype=object)
    )
    masked_list = arr[mask].tolist()
    return np.fromiter(
        (_finite_float(v, default_radius) for v in masked_list),
        dtype="<f4",
        count=n,
    )


def _build_point_result_numpy(
    np: Any,
    lngs_np: Any,
    lats_np: Any,
    radii_np: Any,
    color_vals_np: Any,
    default_rgba: tuple[int, int, int, int],
    radius: float,
    colormap: str,
    col_props: dict[str, list[Any]] | None,
) -> tuple[dict[str, Any], list[bytes]]:
    """Assemble metadata and little-endian binary buffers from NumPy point arrays."""
    n = int(len(lngs_np))
    if n > 0:
        pos_bytes = (
            np.column_stack((lngs_np, lats_np)).astype("<f8", copy=False).tobytes()
        )
        bounds: list[float] | None = [
            float(np.min(lngs_np)),
            float(np.min(lats_np)),
            float(np.max(lngs_np)),
            float(np.max(lats_np)),
        ]
    else:
        pos_bytes = b""
        bounds = None

    color_bytes = _resolve_colors_to_bytes_numpy(
        np, color_vals_np, n, default_rgba, colormap
    )
    rad_bytes = np.asarray(radii_np, dtype="<f4").tobytes()

    meta: dict[str, Any] = {
        "length": n,
        "geometryType": "Point",
        "bounds": bounds,
        "bufferLayout": {
            "positions": {"index": 0, "dtype": "float64", "size": 2},
            "colors": {"index": 1, "dtype": "uint8", "size": 4},
            "radii": {"index": 2, "dtype": "float32", "size": 1},
        },
        "defaultColor": list(default_rgba),
        "defaultRadius": float(radius),
    }
    if col_props is not None:
        meta["properties"] = col_props
    return meta, [pos_bytes, color_bytes, rad_bytes]


def _select_tooltip_keys(
    all_cols: list[str],
    tooltip_properties: list[str] | bool | None,
    exclude: set[str] | None = None,
) -> list[str]:
    """Resolve tooltip column names for columnar tables/DataFrames."""
    if not tooltip_properties:
        return []
    excl = exclude or set()
    if tooltip_properties is True:
        return [c for c in all_cols if c not in excl][:12]
    col_set = set(all_cols)
    return [c for c in tooltip_properties if c in col_set and c not in excl]


def _pack_columnar_series_numpy(
    np: Any,
    series: Any,
) -> Any:
    """Convert a pandas/polars/pyarrow column to a NumPy array without row dicts."""
    if hasattr(series, "to_numpy"):
        try:
            # pandas ExtensionArray / numeric Series with na_value support
            if hasattr(series, "dtype") and str(getattr(series, "dtype", "")) not in (
                "object",
                "string",
                "category",
                "bool",
                "boolean",
            ):
                return series.to_numpy(dtype=np.float64, na_value=np.nan)
        except (TypeError, ValueError):
            pass
        try:
            return series.to_numpy(zero_copy_only=False)
        except TypeError:
            return series.to_numpy()
    return np.asarray(series)


def _to_float64_array(np: Any, raw: Any) -> Any:
    """Coerce a column array to float64, turning None/NA into NaN."""
    arr = _pack_columnar_series_numpy(np, raw)
    if np.issubdtype(arr.dtype, np.floating):
        return arr.astype(np.float64, copy=False)
    if np.issubdtype(arr.dtype, np.integer):
        return arr.astype(np.float64, copy=False)
    # Object / nullable / string array: convert None or non-numeric entries to NaN
    out = np.empty(len(arr), dtype=np.float64)
    for i, v in enumerate(arr):
        if v is None:
            out[i] = math.nan
        else:
            try:
                out[i] = float(v)
            except (TypeError, ValueError):
                out[i] = math.nan
    return out


def _pack_geoarrow_points_geodataframe_numpy(
    np: Any,
    data: Any,
    default_rgba: tuple[int, int, int, int],
    radius: float,
    radius_column: str | None,
    color_column: str | None,
    colormap: str,
    tooltip_properties: list[str] | bool | None,
) -> tuple[dict[str, Any], list[bytes]]:
    """Fast columnar NumPy extraction for GeoDataFrame point geometries."""
    import shapely

    from .utils import to_wgs84

    gdf = to_wgs84(data)
    n_rows = len(gdf)
    if n_rows == 0:
        return _build_point_result_numpy(
            np,
            np.empty(0, dtype=np.float64),
            np.empty(0, dtype=np.float64),
            np.empty(0, dtype="<f4"),
            None,
            default_rgba,
            radius,
            colormap,
            None,
        )

    geoms = gdf.geometry.to_numpy()
    valid_geom = ~shapely.is_missing(geoms) & ~shapely.is_empty(geoms)
    valid_indices = np.flatnonzero(valid_geom)

    if len(valid_indices) == 0:
        return _build_point_result_numpy(
            np,
            np.empty(0, dtype=np.float64),
            np.empty(0, dtype=np.float64),
            np.empty(0, dtype="<f4"),
            None,
            default_rgba,
            radius,
            colormap,
            None,
        )

    valid_geoms = geoms[valid_indices]
    type_ids = shapely.get_type_id(valid_geoms)
    if bool(np.all(type_ids == 0)):
        pts = valid_geoms
    else:
        pts = np.where(type_ids == 0, valid_geoms, shapely.centroid(valid_geoms))

    xs = shapely.get_x(pts)
    ys = shapely.get_y(pts)
    finite_mask = np.isfinite(xs) & np.isfinite(ys)
    keep_idx = valid_indices[finite_mask]
    lngs_np = np.asarray(xs[finite_mask], dtype=np.float64)
    lats_np = np.asarray(ys[finite_mask], dtype=np.float64)
    n = len(keep_idx)

    cols = list(gdf.columns)
    raw_rad = (
        _pack_columnar_series_numpy(np, gdf[radius_column])
        if radius_column is not None and radius_column in cols
        else None
    )
    radii_np = _extract_radii_numpy(np, raw_rad, keep_idx, n, radius)

    color_vals_np = None
    if color_column is not None and color_column in cols:
        raw_col = _pack_columnar_series_numpy(np, gdf[color_column])
        color_vals_np = raw_col[keep_idx]

    col_props: dict[str, list[Any]] | None = None
    if tooltip_properties and n > 0:
        prop_keys = _select_tooltip_keys(
            cols, tooltip_properties, exclude={gdf.geometry.name}
        )
        if prop_keys:
            col_props = {
                k: [_to_json_scalar(v) for v in gdf[k].iloc[keep_idx].tolist()]
                for k in prop_keys
            }

    return _build_point_result_numpy(
        np,
        lngs_np,
        lats_np,
        radii_np,
        color_vals_np,
        default_rgba,
        radius,
        colormap,
        col_props,
    )


def _pack_geoarrow_points_dataframe_numpy(
    np: Any,
    data: Any,
    lng_column: str | None,
    lat_column: str | None,
    default_rgba: tuple[int, int, int, int],
    radius: float,
    radius_column: str | None,
    color_column: str | None,
    colormap: str,
    tooltip_properties: list[str] | bool | None,
) -> tuple[dict[str, Any], list[bytes]]:
    """Fast columnar NumPy extraction for pandas or polars DataFrames."""
    cols = list(data.columns)
    n_rows = data.height if is_polars_dataframe(data) else len(data)
    if n_rows == 0:
        return _build_point_result_numpy(
            np,
            np.empty(0, dtype=np.float64),
            np.empty(0, dtype=np.float64),
            np.empty(0, dtype="<f4"),
            None,
            default_rgba,
            radius,
            colormap,
            None,
        )

    lc, tc = _infer_lng_lat_columns(cols, lng_column, lat_column)
    if not lc or not tc:
        raise ValueError("Could not infer longitude/latitude columns.")

    lng_arr = _to_float64_array(np, data[lc])
    lat_arr = _to_float64_array(np, data[tc])
    mask = np.isfinite(lng_arr) & np.isfinite(lat_arr)
    lngs_np = lng_arr[mask]
    lats_np = lat_arr[mask]
    n = int(len(lngs_np))

    raw_rad = (
        _pack_columnar_series_numpy(np, data[radius_column])
        if radius_column is not None and radius_column in cols
        else None
    )
    radii_np = _extract_radii_numpy(np, raw_rad, mask, n, radius)

    color_vals_np = None
    if color_column is not None and color_column in cols:
        raw_col = _pack_columnar_series_numpy(np, data[color_column])
        color_vals_np = raw_col[mask]

    col_props: dict[str, list[Any]] | None = None
    if tooltip_properties and n > 0:
        prop_keys = _select_tooltip_keys(cols, tooltip_properties)
        if prop_keys:
            if is_polars_dataframe(data):
                mask_list = mask.tolist()
                col_props = {
                    k: [
                        _to_json_scalar(v)
                        for v, keep in zip(data[k].to_list(), mask_list)
                        if keep
                    ]
                    for k in prop_keys
                }
            else:
                col_props = {
                    k: [_to_json_scalar(v) for v in data[k].iloc[mask].tolist()]
                    for k in prop_keys
                }

    return _build_point_result_numpy(
        np,
        lngs_np,
        lats_np,
        radii_np,
        color_vals_np,
        default_rgba,
        radius,
        colormap,
        col_props,
    )


def _pack_geoarrow_points_arrow_numpy(
    np: Any,
    data: Any,
    cols: list[str],
    lc: str,
    tc: str,
    default_rgba: tuple[int, int, int, int],
    radius: float,
    radius_column: str | None,
    color_column: str | None,
    colormap: str,
    tooltip_properties: list[str] | bool | None,
) -> tuple[dict[str, Any], list[bytes]]:
    """Fast columnar NumPy extraction for PyArrow Table / RecordBatch."""
    if data.num_rows == 0:
        return _build_point_result_numpy(
            np,
            np.empty(0, dtype=np.float64),
            np.empty(0, dtype=np.float64),
            np.empty(0, dtype="<f4"),
            None,
            default_rgba,
            radius,
            colormap,
            None,
        )

    lng_arr = _to_float64_array(np, data.column(lc))
    lat_arr = _to_float64_array(np, data.column(tc))
    mask = np.isfinite(lng_arr) & np.isfinite(lat_arr)
    lngs_np = lng_arr[mask]
    lats_np = lat_arr[mask]
    n = int(len(lngs_np))

    raw_rad = (
        _pack_columnar_series_numpy(np, data.column(radius_column))
        if radius_column is not None and radius_column in cols
        else None
    )
    radii_np = _extract_radii_numpy(np, raw_rad, mask, n, radius)

    color_vals_np = None
    if color_column is not None and color_column in cols:
        raw_col = _pack_columnar_series_numpy(np, data.column(color_column))
        color_vals_np = raw_col[mask]

    col_props: dict[str, list[Any]] | None = None
    if tooltip_properties and n > 0:
        if isinstance(tooltip_properties, list):
            prop_keys = [c for c in tooltip_properties if c in cols]
        else:
            prop_keys = [
                c
                for c in cols
                if c.lower() not in ("geometry", "geom", "wkb_geometry", "wkt")
            ][:12]
        if prop_keys:
            mask_list = mask.tolist()
            col_props = {
                k: [
                    _to_json_scalar(v)
                    for v, keep in zip(data.column(k).to_pylist(), mask_list)
                    if keep
                ]
                for k in prop_keys
            }

    return _build_point_result_numpy(
        np,
        lngs_np,
        lats_np,
        radii_np,
        color_vals_np,
        default_rgba,
        radius,
        colormap,
        col_props,
    )


def pack_geoarrow_points(
    data: Any,
    lng_column: str | None = None,
    lat_column: str | None = None,
    color: list[int] | tuple[int, ...] | str | None = None,
    radius: float = 5.0,
    radius_column: str | None = None,
    color_column: str | None = None,
    colormap: str = "viridis",
    tooltip_properties: list[str] | bool | None = None,
) -> tuple[dict[str, Any], list[bytes]]:
    """Pack point geometries into compact binary typed-array buffers.

    Returns:
        Tuple of ``(metadata, buffers)`` where ``buffers`` contains:
        - ``buffers[0]``: Float64 little-endian interleaved ``[lng0, lat0, ...]``
        - ``buffers[1]``: Uint8 RGBA colors ``[r, g, b, a, ...]``
        - ``buffers[2]``: Float32 per-point radii ``[r0, r1, ...]``
    """
    default_rgba = _parse_rgba(color)

    if is_duckdb_relation(data):
        data = data.df()

    np = _try_import_numpy()

    if is_geodataframe(data):
        if np is not None:
            try:
                import shapely  # noqa: F401

                if hasattr(shapely, "get_x") and hasattr(shapely, "get_type_id"):
                    return _pack_geoarrow_points_geodataframe_numpy(
                        np,
                        data,
                        default_rgba=default_rgba,
                        radius=radius,
                        radius_column=radius_column,
                        color_column=color_column,
                        colormap=colormap,
                        tooltip_properties=tooltip_properties,
                    )
            except ImportError:
                pass
    elif is_polars_dataframe(data) or is_pandas_dataframe(data):
        if np is not None:
            return _pack_geoarrow_points_dataframe_numpy(
                np,
                data,
                lng_column=lng_column,
                lat_column=lat_column,
                default_rgba=default_rgba,
                radius=radius,
                radius_column=radius_column,
                color_column=color_column,
                colormap=colormap,
                tooltip_properties=tooltip_properties,
            )
    elif is_arrow_object(data):
        import pyarrow as pa

        if not isinstance(data, (pa.Table, pa.RecordBatch)):
            if hasattr(data, "__arrow_c_stream__"):
                data = pa.RecordBatchReader.from_stream(data).read_all()
        cols = list(data.column_names)
        lc, tc = _infer_lng_lat_columns(cols, lng_column, lat_column)
        if lc and tc and np is not None:
            return _pack_geoarrow_points_arrow_numpy(
                np,
                data,
                cols=cols,
                lc=lc,
                tc=tc,
                default_rgba=default_rgba,
                radius=radius,
                radius_column=radius_column,
                color_column=color_column,
                colormap=colormap,
                tooltip_properties=tooltip_properties,
            )

    lngs: list[float] = []
    lats: list[float] = []
    radii: list[float] = []
    color_vals: list[Any] = []
    props_out: list[dict[str, Any]] = []
    collect_props = bool(tooltip_properties)

    if is_geodataframe(data):
        from .utils import to_wgs84

        gdf = to_wgs84(data)
        has_rad = radius_column is not None and radius_column in gdf.columns
        has_col = color_column is not None and color_column in gdf.columns
        rad_col_list = gdf[radius_column].tolist() if has_rad else None
        col_val_list = gdf[color_column].tolist() if has_col else None
        prop_records: list[dict[str, Any]] | None = None
        if collect_props:
            non_geom_cols = [c for c in gdf.columns if c != gdf.geometry.name]
            if isinstance(tooltip_properties, list):
                requested = set(tooltip_properties)
                non_geom_cols = [c for c in non_geom_cols if c in requested]
            else:
                non_geom_cols = non_geom_cols[:12]
            prop_records = (
                gdf[non_geom_cols].to_dict(orient="records")
                if non_geom_cols
                else [{} for _ in range(len(gdf))]
            )
        for idx, geom in enumerate(gdf.geometry):
            if geom is None or geom.is_empty:
                continue
            pt = geom if geom.geom_type == "Point" else geom.centroid
            fx, fy = float(pt.x), float(pt.y)
            if math.isfinite(fx) and math.isfinite(fy):
                lngs.append(fx)
                lats.append(fy)
                rv = rad_col_list[idx] if rad_col_list is not None else None
                radii.append(_finite_float(rv, radius))
                if col_val_list is not None:
                    color_vals.append(col_val_list[idx])
                if prop_records is not None:
                    props_out.append(prop_records[idx])
    elif is_polars_dataframe(data) or is_pandas_dataframe(data):
        records = (
            data.to_dicts()
            if is_polars_dataframe(data)
            else data.to_dict(orient="records")
        )
        _pack_records(
            records,
            lng_column,
            lat_column,
            radius,
            radius_column,
            lngs,
            lats,
            radii,
            color_column=color_column,
            color_values=color_vals if color_column else None,
            props_out=props_out if collect_props else None,
        )
    elif is_arrow_object(data):
        import pyarrow as pa

        if not isinstance(data, (pa.Table, pa.RecordBatch)):
            if hasattr(data, "__arrow_c_stream__"):
                data = pa.RecordBatchReader.from_stream(data).read_all()
        cols = list(data.column_names)
        lc, tc = _infer_lng_lat_columns(cols, lng_column, lat_column)
        if lc and tc:
            raw_lngs = data.column(lc).to_pylist()
            raw_lats = data.column(tc).to_pylist()
            raw_rad = (
                data.column(radius_column).to_pylist()
                if radius_column and radius_column in cols
                else None
            )
            raw_col = (
                data.column(color_column).to_pylist()
                if color_column and color_column in cols
                else None
            )
            all_rows: list[dict[str, Any]] | None = None
            if collect_props:
                if isinstance(tooltip_properties, list):
                    keep_cols = [c for c in tooltip_properties if c in cols]
                else:
                    keep_cols = [
                        c
                        for c in cols
                        if c.lower() not in ("geometry", "geom", "wkb_geometry", "wkt")
                    ][:12]
                all_rows = (
                    data.select(keep_cols).to_pylist()
                    if keep_cols
                    else [{} for _ in range(len(raw_lngs))]
                )
            for idx, (x, y) in enumerate(zip(raw_lngs, raw_lats)):
                if x is not None and y is not None:
                    fx, fy = float(x), float(y)
                    if math.isfinite(fx) and math.isfinite(fy):
                        lngs.append(fx)
                        lats.append(fy)
                        radii.append(
                            _finite_float(
                                raw_rad[idx] if raw_rad is not None else None, radius
                            )
                        )
                        if raw_col is not None:
                            color_vals.append(raw_col[idx])
                        if all_rows is not None:
                            props_out.append(all_rows[idx])
        elif data.num_rows > 0:
            fc = arrow_to_geojson(data)
            for feat in fc.get("features", []):
                geom = feat.get("geometry") or {}
                if geom.get("type") == "Point":
                    coords = geom.get("coordinates") or []
                    if len(coords) >= 2:
                        try:
                            fx, fy = float(coords[0]), float(coords[1])
                        except (TypeError, ValueError):
                            continue
                        if not (math.isfinite(fx) and math.isfinite(fy)):
                            continue
                        lngs.append(fx)
                        lats.append(fy)
                        props = feat.get("properties") or {}
                        rv = props.get(radius_column) if radius_column else None
                        radii.append(_finite_float(rv, radius))
                        if color_column:
                            color_vals.append(props.get(color_column))
                        if collect_props:
                            props_out.append(props)
    elif hasattr(data, "to_dict"):
        records = data.to_dict(orient="records")
        _pack_records(
            records,
            lng_column,
            lat_column,
            radius,
            radius_column,
            lngs,
            lats,
            radii,
            color_column=color_column,
            color_values=color_vals if color_column else None,
            props_out=props_out if collect_props else None,
        )
    elif (
        isinstance(data, dict) and data.get("type") in ("FeatureCollection", "Feature")
    ) or (
        isinstance(data, list)
        and data
        and isinstance(data[0], dict)
        and data[0].get("type") == "Feature"
    ):
        feats = (
            data
            if isinstance(data, list)
            else (
                data.get("features", [])
                if data.get("type") == "FeatureCollection"
                else [data]
            )
        )
        for feat in feats:
            geom = feat.get("geometry") or {}
            gtype = geom.get("type")
            feat_pts: list[list[float]] = []
            if gtype == "Point":
                c = geom.get("coordinates") or []
                if len(c) >= 2:
                    feat_pts.append(c)
            elif gtype == "MultiPoint":
                feat_pts = [c for c in (geom.get("coordinates") or []) if len(c) >= 2]
            props = feat.get("properties") or {}
            rv = props.get(radius_column) if radius_column else None
            for coords in feat_pts:
                try:
                    fx, fy = float(coords[0]), float(coords[1])
                except (TypeError, ValueError):
                    continue
                if not (math.isfinite(fx) and math.isfinite(fy)):
                    continue
                lngs.append(fx)
                lats.append(fy)
                radii.append(_finite_float(rv, radius))
                if color_column:
                    color_vals.append(props.get(color_column))
                if collect_props:
                    props_out.append(props)
    elif isinstance(data, list):
        dict_items = [item for item in data if isinstance(item, dict)]
        if dict_items:
            if lng_column is not None and not any(
                lng_column in item for item in dict_items
            ):
                raise ValueError(
                    f"Longitude column {lng_column!r} not found in records: "
                    f"{list(dict_items[0].keys())}"
                )
            if lat_column is not None and not any(
                lat_column in item for item in dict_items
            ):
                raise ValueError(
                    f"Latitude column {lat_column!r} not found in records: "
                    f"{list(dict_items[0].keys())}"
                )
        for item in data:
            if isinstance(item, dict):
                if lng_column is not None:
                    x = item.get(lng_column)
                else:
                    x = item.get("lng")
                    if x is None:
                        x = item.get("lon", item.get("longitude"))
                if lat_column is not None:
                    y = item.get(lat_column)
                else:
                    y = item.get("lat")
                    if y is None:
                        y = item.get("latitude")
                if x is not None and y is not None:
                    try:
                        fx, fy = float(x), float(y)
                    except (TypeError, ValueError):
                        continue
                    if not (math.isfinite(fx) and math.isfinite(fy)):
                        continue
                    lngs.append(fx)
                    lats.append(fy)
                    rv = item.get(radius_column) if radius_column else None
                    radii.append(_finite_float(rv, radius))
                    if color_column:
                        color_vals.append(item.get(color_column))
                    if collect_props:
                        props_out.append(item)
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                try:
                    fx, fy = float(item[0]), float(item[1])
                except (TypeError, ValueError):
                    continue
                if not (math.isfinite(fx) and math.isfinite(fy)):
                    continue
                lngs.append(fx)
                lats.append(fy)
                radii.append(_finite_float(radius, 5.0))
                if color_column:
                    color_vals.append(None)
                if collect_props:
                    props_out.append({})

    n = len(lngs)
    pos_arr = array.array("d")
    for x, y in zip(lngs, lats):
        pos_arr.append(x)
        pos_arr.append(y)

    rgba_list = _resolve_feature_colors(
        color_vals if color_column else None, n, default_rgba, colormap=colormap
    )
    color_arr = bytearray(n * 4)
    for i, (r, g, b, a) in enumerate(rgba_list):
        base = i * 4
        color_arr[base] = r
        color_arr[base + 1] = g
        color_arr[base + 2] = b
        color_arr[base + 3] = a

    rad_arr = array.array("f", radii)
    bounds = [min(lngs), min(lats), max(lngs), max(lats)] if n > 0 else None

    buffers = [pos_arr.tobytes(), bytes(color_arr), rad_arr.tobytes()]
    meta: dict[str, Any] = {
        "length": n,
        "geometryType": "Point",
        "bounds": bounds,
        "bufferLayout": {
            "positions": {"index": 0, "dtype": "float64", "size": 2},
            "colors": {"index": 1, "dtype": "uint8", "size": 4},
            "radii": {"index": 2, "dtype": "float32", "size": 1},
        },
        "defaultColor": list(default_rgba),
        "defaultRadius": float(radius),
    }
    col_props = _extract_columnar_properties(props_out, tooltip_properties)
    if col_props is not None:
        meta["properties"] = col_props
    return meta, buffers


def pack_geoarrow_lines(
    data: Any,
    color: list[int] | tuple[int, ...] | str | None = None,
    width: float = 2.0,
    width_column: str | None = None,
    color_column: str | None = None,
    colormap: str = "viridis",
    tooltip_properties: list[str] | bool | None = None,
) -> tuple[dict[str, Any], list[bytes]]:
    """Pack LineString / MultiLineString geometries into binary Deck.gl PathLayer buffers.

    Returns:
        Tuple of ``(metadata, buffers)`` where ``buffers`` contains:
        - ``buffers[0]``: Float64 flat vertex positions ``[lng0, lat0, ...]``
        - ``buffers[1]``: Uint32 ``startIndices`` (length ``n_paths + 1``)
        - ``buffers[2]``: Uint8 per-vertex RGBA colors
        - ``buffers[3]``: Float32 per-vertex widths
    """
    features = _normalize_to_features(data)
    default_rgba = _parse_rgba(color)

    path_coords: list[list[tuple[float, float]]] = []
    path_widths: list[float] = []
    path_color_vals: list[Any] = []
    path_props: list[dict[str, Any]] = []
    collect_props = bool(tooltip_properties)

    min_x = float("inf")
    min_y = float("inf")
    max_x = float("-inf")
    max_y = float("-inf")

    for feat in features:
        geom = feat.get("geometry") or {}
        gtype = geom.get("type")
        props = feat.get("properties") or {}
        raw_lines: list[Any] = []
        if gtype == "LineString":
            raw_lines = [geom.get("coordinates") or []]
        elif gtype == "MultiLineString":
            raw_lines = list(geom.get("coordinates") or [])
        else:
            continue

        wv = props.get(width_column) if width_column else None
        resolved_w = _finite_float(wv, width)

        for line in raw_lines:
            pts: list[tuple[float, float]] = []
            for coord in line:
                if len(coord) >= 2:
                    fx, fy = float(coord[0]), float(coord[1])
                    if math.isfinite(fx) and math.isfinite(fy):
                        pts.append((fx, fy))
            if len(pts) >= 2:
                for fx, fy in pts:
                    if fx < min_x:
                        min_x = fx
                    if fy < min_y:
                        min_y = fy
                    if fx > max_x:
                        max_x = fx
                    if fy > max_y:
                        max_y = fy
                path_coords.append(pts)
                path_widths.append(resolved_w)
                if color_column:
                    path_color_vals.append(props.get(color_column))
                if collect_props:
                    path_props.append(props)

    n_paths = len(path_coords)
    rgba_per_path = _resolve_feature_colors(
        path_color_vals if color_column else None,
        n_paths,
        default_rgba,
        colormap=colormap,
    )

    pos_arr = array.array("d")
    start_indices = array.array("I")
    color_arr = bytearray()
    width_arr = array.array("f")

    vertex_offset = 0
    for idx, pts in enumerate(path_coords):
        start_indices.append(vertex_offset)
        r, g, b, a = rgba_per_path[idx]
        w_val = path_widths[idx]
        for fx, fy in pts:
            pos_arr.append(fx)
            pos_arr.append(fy)
            color_arr.extend((r, g, b, a))
            width_arr.append(w_val)
        vertex_offset += len(pts)
    start_indices.append(vertex_offset)

    bounds = [min_x, min_y, max_x, max_y] if vertex_offset > 0 else None
    buffers = [
        pos_arr.tobytes(),
        start_indices.tobytes(),
        bytes(color_arr),
        width_arr.tobytes(),
    ]
    meta: dict[str, Any] = {
        "length": n_paths,
        "vertexCount": vertex_offset,
        "geometryType": "LineString",
        "bounds": bounds,
        "bufferLayout": {
            "positions": {"index": 0, "dtype": "float64", "size": 2},
            "startIndices": {"index": 1, "dtype": "uint32", "size": 1},
            "colors": {"index": 2, "dtype": "uint8", "size": 4},
            "widths": {"index": 3, "dtype": "float32", "size": 1},
        },
        "defaultColor": list(default_rgba),
        "defaultWidth": float(width),
    }
    col_props = _extract_columnar_properties(path_props, tooltip_properties)
    if col_props is not None:
        meta["properties"] = col_props
    return meta, buffers


def pack_geoarrow_polygons(
    data: Any,
    color: list[int] | tuple[int, ...] | str | None = None,
    elevation: float = 0.0,
    elevation_column: str | None = None,
    extruded: bool | None = None,
    color_column: str | None = None,
    colormap: str = "viridis",
    tooltip_properties: list[str] | bool | None = None,
) -> tuple[dict[str, Any], list[bytes]]:
    """Pack Polygon / MultiPolygon geometries into binary Deck.gl SolidPolygonLayer buffers.

    Returns:
        Tuple of ``(metadata, buffers)`` where ``buffers`` contains:
        - ``buffers[0]``: Float64 flat exterior ring vertex positions ``[lng0, lat0, ...]``
        - ``buffers[1]``: Uint32 ``startIndices`` (length ``n_polygons + 1``)
        - ``buffers[2]``: Uint8 per-vertex RGBA fill colors
        - ``buffers[3]``: Float32 per-vertex elevations
    """
    features = _normalize_to_features(data)
    default_rgba = _parse_rgba(color)

    poly_rings: list[list[tuple[float, float]]] = []
    poly_elevs: list[float] = []
    poly_color_vals: list[Any] = []
    poly_props: list[dict[str, Any]] = []
    collect_props = bool(tooltip_properties)

    min_x = float("inf")
    min_y = float("inf")
    max_x = float("-inf")
    max_y = float("-inf")

    warned_holes = False
    for feat in features:
        geom = feat.get("geometry") or {}
        gtype = geom.get("type")
        props = feat.get("properties") or {}
        raw_polys: list[Any] = []
        if gtype == "Polygon":
            raw_polys = [geom.get("coordinates") or []]
        elif gtype == "MultiPolygon":
            raw_polys = list(geom.get("coordinates") or [])
        else:
            continue

        ev = props.get(elevation_column) if elevation_column else None
        resolved_e = _finite_float(ev, elevation)

        for poly in raw_polys:
            if not poly:
                continue
            if len(poly) > 1 and not warned_holes:
                warnings.warn(
                    "pack_geoarrow_polygons currently packs exterior rings only; "
                    "interior polygon holes are omitted in binary SolidPolygonLayer buffers.",
                    UserWarning,
                    stacklevel=2,
                )
                warned_holes = True
            exterior = poly[0]
            pts: list[tuple[float, float]] = []
            for coord in exterior:
                if len(coord) >= 2:
                    fx, fy = float(coord[0]), float(coord[1])
                    if math.isfinite(fx) and math.isfinite(fy):
                        pts.append((fx, fy))
            if len(pts) >= 3:
                for fx, fy in pts:
                    if fx < min_x:
                        min_x = fx
                    if fy < min_y:
                        min_y = fy
                    if fx > max_x:
                        max_x = fx
                    if fy > max_y:
                        max_y = fy
                if pts[0] != pts[-1]:
                    pts.append(pts[0])
                poly_rings.append(pts)
                poly_elevs.append(resolved_e)
                if color_column:
                    poly_color_vals.append(props.get(color_column))
                if collect_props:
                    poly_props.append(props)

    n_polys = len(poly_rings)
    rgba_per_poly = _resolve_feature_colors(
        poly_color_vals if color_column else None,
        n_polys,
        default_rgba,
        colormap=colormap,
    )

    pos_arr = array.array("d")
    start_indices = array.array("I")
    color_arr = bytearray()
    elev_arr = array.array("f")

    vertex_offset = 0
    for idx, pts in enumerate(poly_rings):
        start_indices.append(vertex_offset)
        r, g, b, a = rgba_per_poly[idx]
        e_val = poly_elevs[idx]
        for fx, fy in pts:
            pos_arr.append(fx)
            pos_arr.append(fy)
            color_arr.extend((r, g, b, a))
            elev_arr.append(e_val)
        vertex_offset += len(pts)
    start_indices.append(vertex_offset)

    is_extruded = (
        extruded
        if extruded is not None
        else (elevation_column is not None or float(elevation) > 0.0)
    )
    bounds = [min_x, min_y, max_x, max_y] if vertex_offset > 0 else None
    buffers = [
        pos_arr.tobytes(),
        start_indices.tobytes(),
        bytes(color_arr),
        elev_arr.tobytes(),
    ]
    meta: dict[str, Any] = {
        "length": n_polys,
        "vertexCount": vertex_offset,
        "geometryType": "Polygon",
        "bounds": bounds,
        "extruded": bool(is_extruded),
        "bufferLayout": {
            "positions": {"index": 0, "dtype": "float64", "size": 2},
            "startIndices": {"index": 1, "dtype": "uint32", "size": 1},
            "colors": {"index": 2, "dtype": "uint8", "size": 4},
            "elevations": {"index": 3, "dtype": "float32", "size": 1},
        },
        "defaultColor": list(default_rgba),
        "defaultElevation": float(elevation),
    }
    col_props = _extract_columnar_properties(poly_props, tooltip_properties)
    if col_props is not None:
        meta["properties"] = col_props
    return meta, buffers


def _classify_geom_type(gtype: str) -> str | None:
    if not gtype:
        return None
    if "Polygon" in gtype:
        return "Polygon"
    if "LineString" in gtype:
        return "LineString"
    if "Point" in gtype:
        return "Point"
    return None


def _pick_family_with_warning(
    families: list[str], *, point_projects_centroids: bool = False
) -> str:
    if not families:
        return "Point"
    first = families[0]
    distinct = set(families)
    if len(distinct) > 1:
        action = (
            "projecting non-Point geometries to centroids"
            if first == "Point" and point_projects_centroids
            else "skipping other families"
        )
        warnings.warn(
            f"Mixed geometry families detected ({sorted(distinct)}); "
            f"packing {first!r} geometries and {action}.",
            UserWarning,
            stacklevel=3,
        )
    return first


def _infer_geometry_family(data: Any) -> str:
    """Detect whether dataset contains Point, LineString, or Polygon geometries."""
    if is_geodataframe(data):
        found: list[str] = []
        for geom in data.geometry:
            if geom is not None and not geom.is_empty:
                fam = _classify_geom_type(str(geom.geom_type))
                if fam is not None:
                    found.append(fam)
        return _pick_family_with_warning(found, point_projects_centroids=True)
    if isinstance(data, dict):
        feats = (
            data.get("features") or []
            if data.get("type") == "FeatureCollection"
            else ([data] if data.get("type") == "Feature" else [])
        )
        found = []
        for feat in feats:
            fam = _classify_geom_type(
                str((feat.get("geometry") or {}).get("type") or "")
            )
            if fam is not None:
                found.append(fam)
        if found:
            return _pick_family_with_warning(found)
    if (
        isinstance(data, list)
        and data
        and isinstance(data[0], dict)
        and data[0].get("type") == "Feature"
    ):
        found = []
        for feat in data:
            fam = _classify_geom_type(
                str((feat.get("geometry") or {}).get("type") or "")
            )
            if fam is not None:
                found.append(fam)
        if found:
            return _pick_family_with_warning(found)
    # Inspect a bounded sample (up to 64 rows) for Arrow / DuckDB tables so leading null
    # geometries do not misclassify LineString/Polygon tables as Points.
    if is_arrow_object(data):
        try:
            sample = data.slice(0, 64) if hasattr(data, "slice") else None
            if sample is not None:
                cols = [c.lower() for c in getattr(sample, "column_names", [])]
                if any(c in ("geometry", "geom", "wkb_geometry", "wkt") for c in cols):
                    feats = _normalize_to_features(sample)
                    found = []
                    for feat in feats:
                        fam = _classify_geom_type(
                            str((feat.get("geometry") or {}).get("type") or "")
                        )
                        if fam is not None:
                            found.append(fam)
                    if found:
                        return _pick_family_with_warning(found)
        except Exception:
            pass
    elif is_duckdb_relation(data):
        try:
            cols = [c.lower() for c in getattr(data, "columns", [])]
            if any(c in ("geometry", "geom", "wkb_geometry", "wkt") for c in cols):
                sample_df = data.limit(64).df()
                feats = _normalize_to_features(sample_df)
                found = []
                for feat in feats:
                    fam = _classify_geom_type(
                        str((feat.get("geometry") or {}).get("type") or "")
                    )
                    if fam is not None:
                        found.append(fam)
                if found:
                    return _pick_family_with_warning(found)
        except Exception:
            pass
    return "Point"


def pack_geoarrow(
    data: Any,
    geometry_type: str = "auto",
    lng_column: str | None = None,
    lat_column: str | None = None,
    color: list[int] | tuple[int, ...] | str | None = None,
    color_column: str | None = None,
    colormap: str = "viridis",
    radius: float = 5.0,
    radius_column: str | None = None,
    width: float = 2.0,
    width_column: str | None = None,
    elevation: float = 0.0,
    elevation_column: str | None = None,
    extruded: bool | None = None,
    tooltip_properties: list[str] | bool | None = None,
) -> tuple[dict[str, Any], list[bytes]]:
    """Auto-detect geometry type and pack Points, LineStrings, or Polygons to binary buffers."""
    family = (
        _infer_geometry_family(data)
        if geometry_type == "auto"
        else geometry_type.strip()
    )
    fam_lower = family.lower()
    if fam_lower in ("polygon", "multipolygon", "polygons"):
        return pack_geoarrow_polygons(
            data,
            color=color,
            elevation=elevation,
            elevation_column=elevation_column,
            extruded=extruded,
            color_column=color_column,
            colormap=colormap,
            tooltip_properties=tooltip_properties,
        )
    if fam_lower in ("linestring", "multilinestring", "line", "lines", "path"):
        return pack_geoarrow_lines(
            data,
            color=color,
            width=width,
            width_column=width_column,
            color_column=color_column,
            colormap=colormap,
            tooltip_properties=tooltip_properties,
        )
    if fam_lower in ("point", "multipoint", "points"):
        return pack_geoarrow_points(
            data,
            lng_column=lng_column,
            lat_column=lat_column,
            color=color,
            radius=radius,
            radius_column=radius_column,
            color_column=color_column,
            colormap=colormap,
            tooltip_properties=tooltip_properties,
        )
    raise ValueError(
        f"Unsupported geometry_type {geometry_type!r}; "
        "expected 'auto', 'Point', 'LineString', or 'Polygon'."
    )


def table_to_arrow_ipc(data: Any) -> bytes:
    """Serialize a PyArrow Table, pandas DataFrame, or GeoDataFrame to Arrow IPC bytes."""
    import pyarrow as pa
    import pyarrow.ipc as ipc

    try:
        geom = getattr(data, "geometry", None)
    except AttributeError:
        geom = None

    if isinstance(data, pa.Table):
        tbl = data
    elif isinstance(data, pa.RecordBatch):
        tbl = pa.Table.from_batches([data])
    elif geom is not None and callable(getattr(geom, "to_wkb", None)):
        import pandas as pd

        df = pd.DataFrame(data.copy())
        geom_col = getattr(geom, "name", "geometry") or "geometry"
        df[geom_col] = geom.to_wkb()
        tbl = pa.Table.from_pandas(df, preserve_index=False)
    elif hasattr(data, "__arrow_c_stream__"):
        tbl = pa.RecordBatchReader.from_stream(data).read_all()
    elif hasattr(data, "to_arrow"):
        tbl = data.to_arrow()
    else:
        tbl = pa.Table.from_pandas(data, preserve_index=False)

    sink = pa.BufferOutputStream()
    with ipc.new_stream(sink, tbl.schema) as writer:
        writer.write_table(tbl)
    return bytes(sink.getvalue().to_pybytes())


def encode_buffers_base64(buffers: list[bytes]) -> list[str]:
    """Encode binary buffers as base64 strings for standalone HTML export fallback."""
    return [base64.b64encode(b).decode("ascii") for b in buffers]
