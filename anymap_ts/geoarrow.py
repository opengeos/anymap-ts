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
    if isinstance(val, float):
        return val if math.isfinite(val) else None
    if hasattr(val, "item") and callable(val.item):
        try:
            return _to_json_scalar(val.item())
        except Exception:
            pass
    if hasattr(val, "isoformat") and callable(val.isoformat):
        try:
            return str(val.isoformat())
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
    lngs: list[float] = []
    lats: list[float] = []
    radii: list[float] = []
    color_vals: list[Any] = []
    props_out: list[dict[str, Any]] = []
    collect_props = bool(tooltip_properties)

    if is_duckdb_relation(data):
        data = data.df()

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
        lc = lng_column or next(
            (c for c in cols if c.lower() in ("lng", "lon", "longitude", "x")), None
        )
        tc = lat_column or next(
            (c for c in cols if c.lower() in ("lat", "latitude", "y")), None
        )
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
        for item in data:
            if isinstance(item, dict):
                x = item.get(lng_column or "lng")
                if x is None:
                    x = item.get("lon", item.get("longitude"))
                y = item.get(lat_column or "lat")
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

    default_rgba = _parse_rgba(color)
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
