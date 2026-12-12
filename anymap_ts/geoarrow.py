"""Zero-copy GeoArrow / columnar binary transport helpers for anymap-ts.

Packs point/tabular geospatial datasets (GeoDataFrame, PyArrow Table, Polars,
pandas, DuckDB relations, or coordinate lists) into compact little-endian
typed-array binary buffers transmitted via anywidget's binary comm frames
(``buffers=[...]``), avoiding JSON serialization overhead for large datasets.
"""

from __future__ import annotations

import array
import base64
import math
from typing import Any

from .adapters import (
    arrow_to_geojson,
    is_arrow_object,
    is_duckdb_relation,
    is_geodataframe,
    is_pandas_dataframe,
    is_polars_dataframe,
)


def _parse_rgba(
    color: list[int] | tuple[int, ...] | str | None,
) -> tuple[int, int, int, int]:
    """Normalize a hex string or RGB(A) sequence into an RGBA 4-tuple (0-255)."""
    if color is None:
        return (51, 136, 255, 210)
    if isinstance(color, str):
        c = color.strip().lstrip("#")
        if len(c) == 3:
            c = "".join(ch * 2 for ch in c)
        if len(c) == 6:
            return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), 220)
        if len(c) == 8:
            return (
                int(c[0:2], 16),
                int(c[2:4], 16),
                int(c[4:6], 16),
                int(c[6:8], 16),
            )
        return (51, 136, 255, 210)
    vals = [int(v) for v in color]
    if len(vals) == 3:
        return (vals[0], vals[1], vals[2], 220)
    if len(vals) >= 4:
        return (vals[0], vals[1], vals[2], vals[3])
    return (51, 136, 255, 210)


def _pack_records(
    records: list[dict[str, Any]],
    lng_column: str | None,
    lat_column: str | None,
    radius: float,
    radius_column: str | None,
    lngs: list[float],
    lats: list[float],
    radii: list[float],
) -> None:
    """Extract lng, lat, and radius columns from a list of record dicts."""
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
            fx, fy = float(x), float(y)
            if math.isfinite(fx) and math.isfinite(fy):
                lngs.append(fx)
                lats.append(fy)
                rv = row.get(radius_column) if radius_column else None
                radii.append(float(rv) if rv is not None else float(radius))


def pack_geoarrow_points(
    data: Any,
    lng_column: str | None = None,
    lat_column: str | None = None,
    color: list[int] | tuple[int, ...] | str | None = None,
    radius: float = 5.0,
    radius_column: str | None = None,
) -> tuple[dict[str, Any], list[bytes]]:
    """Pack point geometries into compact binary typed-array buffers.

    Returns:
        Tuple of ``(metadata, buffers)`` where ``buffers`` contains:
        - ``buffers[0]``: Float64 little-endian interleaved ``[lng0, lat0, ...]``
        - ``buffers[1]``: Uint8 RGBA colors ``[r, g, b, a, ...]``
        - ``buffers[2]``: Float32 per-point radii ``[r0, r1, ...]``
        Metadata includes ``length``, ``bounds``, ``geometryType``, and
        ``bufferLayout``.
    """
    lngs: list[float] = []
    lats: list[float] = []
    radii: list[float] = []

    if is_duckdb_relation(data):
        data = data.df()

    if is_geodataframe(data):
        from .utils import to_wgs84

        gdf = to_wgs84(data)
        has_rad = radius_column is not None and radius_column in gdf.columns
        for idx, geom in enumerate(gdf.geometry):
            if geom is None or geom.is_empty:
                continue
            pt = geom if geom.geom_type == "Point" else geom.centroid
            fx, fy = float(pt.x), float(pt.y)
            if math.isfinite(fx) and math.isfinite(fy):
                lngs.append(fx)
                lats.append(fy)
                if has_rad:
                    radii.append(float(gdf[radius_column].iloc[idx]))
                else:
                    radii.append(float(radius))
    elif is_polars_dataframe(data) or is_pandas_dataframe(data):
        records = (
            data.to_dicts()
            if is_polars_dataframe(data)
            else data.to_dict(orient="records")
        )
        _pack_records(
            records, lng_column, lat_column, radius, radius_column, lngs, lats, radii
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
            for idx, (x, y) in enumerate(zip(raw_lngs, raw_lats)):
                if x is not None and y is not None:
                    fx, fy = float(x), float(y)
                    if math.isfinite(fx) and math.isfinite(fy):
                        lngs.append(fx)
                        lats.append(fy)
                        radii.append(
                            float(raw_rad[idx])
                            if raw_rad is not None and raw_rad[idx] is not None
                            else float(radius)
                        )
        elif data.num_rows > 0:
            # Fallback to geometry column extraction (WKT/WKB) for GeoArrow tables
            fc = arrow_to_geojson(data)
            for feat in fc.get("features", []):
                geom = feat.get("geometry") or {}
                if geom.get("type") == "Point":
                    coords = geom.get("coordinates") or []
                    if len(coords) >= 2:
                        lngs.append(float(coords[0]))
                        lats.append(float(coords[1]))
                        props = feat.get("properties") or {}
                        rv = props.get(radius_column) if radius_column else None
                        radii.append(float(rv) if rv is not None else float(radius))
    elif hasattr(data, "to_dict"):
        records = data.to_dict(orient="records")
        _pack_records(
            records, lng_column, lat_column, radius, radius_column, lngs, lats, radii
        )
    elif isinstance(data, dict) and data.get("type") == "FeatureCollection":
        for feat in data.get("features", []):
            geom = feat.get("geometry") or {}
            if geom.get("type") == "Point":
                coords = geom.get("coordinates") or []
                if len(coords) >= 2:
                    lngs.append(float(coords[0]))
                    lats.append(float(coords[1]))
                    props = feat.get("properties") or {}
                    rv = props.get(radius_column) if radius_column else None
                    radii.append(float(rv) if rv is not None else float(radius))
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
                    lngs.append(float(x))
                    lats.append(float(y))
                    rv = item.get(radius_column) if radius_column else None
                    radii.append(float(rv) if rv is not None else float(radius))
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                lngs.append(float(item[0]))
                lats.append(float(item[1]))
                radii.append(float(radius))

    n = len(lngs)
    pos_arr = array.array("d")
    for x, y in zip(lngs, lats):
        pos_arr.append(x)
        pos_arr.append(y)

    r, g, b, a = _parse_rgba(color)
    color_bytes = bytes([r, g, b, a]) * n
    rad_arr = array.array("f", radii)

    bounds = [min(lngs), min(lats), max(lngs), max(lats)] if n > 0 else None

    buffers = [pos_arr.tobytes(), color_bytes, rad_arr.tobytes()]
    meta: dict[str, Any] = {
        "length": n,
        "geometryType": "Point",
        "bounds": bounds,
        "bufferLayout": {
            "positions": {"index": 0, "dtype": "float64", "size": 2},
            "colors": {"index": 1, "dtype": "uint8", "size": 4},
            "radii": {"index": 2, "dtype": "float32", "size": 1},
        },
        "defaultColor": [r, g, b, a],
        "defaultRadius": float(radius),
    }
    return meta, buffers


def table_to_arrow_ipc(data: Any) -> bytes:
    """Serialize a PyArrow Table, pandas DataFrame, or GeoDataFrame to Arrow IPC bytes."""
    import pyarrow as pa
    import pyarrow.ipc as ipc

    if isinstance(data, pa.Table):
        tbl = data
    elif isinstance(data, pa.RecordBatch):
        tbl = pa.Table.from_batches([data])
    elif hasattr(data, "__arrow_c_stream__"):
        tbl = pa.RecordBatchReader.from_stream(data).read_all()
    elif hasattr(data, "to_wkb") or hasattr(data, "geometry"):
        df = data.copy()
        df["geometry"] = df.geometry.to_wkb()
        tbl = pa.Table.from_pandas(df, preserve_index=False)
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
