"""Scientific Python data adapters for anymap-ts.

Supports direct ingestion of:
- pandas and polars DataFrames (lat/lon, WKT, WKB, H3 columns)
- DuckDB relations (``duckdb.DuckDBPyRelation``)
- PyArrow Tables / RecordBatches / GeoArrow (``__arrow_c_stream__``)
- Local GeoParquet files (``.parquet`` / ``.geoparquet``)
- PySTAC ``Item`` / ``ItemCollection`` objects
- ``xarray.DataArray`` / ``rioxarray`` rasters (converted to PNG data URL + WGS84 bounds)
"""

from __future__ import annotations

import base64
import io
import json
import math
import numbers
from pathlib import Path
from typing import Any

_LNG_CANDIDATES = ("lng", "lon", "longitude", "long", "x")
_LAT_CANDIDATES = ("lat", "latitude", "y")
_WKT_CANDIDATES = ("wkt", "geometry_wkt", "geom_wkt", "geometry", "geom")
_WKB_CANDIDATES = ("wkb", "geometry_wkb", "geom_wkb", "geometry", "geom")


def _clean_prop_value(val: Any) -> Any:
    """Convert numpy/pandas/datetime scalars to JSON-safe Python values."""
    if val is None or isinstance(val, (bool, int, str)):
        return val
    if isinstance(val, float):
        return val if math.isfinite(val) else None
    if hasattr(val, "isoformat"):
        try:
            return val.isoformat()
        except Exception:
            return None
    if hasattr(val, "item") and callable(val.item):
        try:
            s = val.item()
            if isinstance(s, float) and not math.isfinite(s):
                return None
            return s
        except Exception:
            pass
    if isinstance(val, (bytes, bytearray, memoryview)):
        return base64.b64encode(bytes(val)).decode("ascii")
    if isinstance(val, (list, tuple)):
        return [_clean_prop_value(v) for v in val]
    if isinstance(val, dict):
        return {str(k): _clean_prop_value(v) for k, v in val.items()}
    try:
        if val != val:
            return None
    except Exception:
        pass
    return str(val)


def _find_col(columns: list[str], candidates: tuple[str, ...]) -> str | None:
    lower_map = {c.lower(): c for c in columns}
    for cand in candidates:
        if cand in lower_map:
            return lower_map[cand]
    return None


def _parse_wkt_or_wkb(value: Any) -> dict[str, Any] | None:
    """Parse a WKT string, WKB bytes, or JSON geometry string into GeoJSON."""
    if value is None:
        return None
    if isinstance(value, dict) and "type" in value and "coordinates" in value:
        return value

    if isinstance(value, str):
        trimmed = value.strip()
        if not trimmed:
            return None
        if trimmed.startswith("{"):
            try:
                parsed = json.loads(trimmed)
                if isinstance(parsed, dict) and "type" in parsed:
                    return parsed
            except json.JSONDecodeError:
                return None

    try:
        import shapely.errors
        import shapely.wkb
        import shapely.wkt
    except ImportError as exc:
        raise ImportError(
            "shapely is required to parse WKT/WKB geometries. "
            "Install with: pip install anymap-ts[vector]"
        ) from exc

    try:
        if isinstance(value, str):
            geom = shapely.wkt.loads(value.strip())
            return dict(geom.__geo_interface__)
        if isinstance(value, (bytes, bytearray, memoryview)):
            geom = shapely.wkb.loads(bytes(value))
            return dict(geom.__geo_interface__)
    except (shapely.errors.GEOSException, ValueError, TypeError):
        return None
    return None


def records_to_geojson(
    records: list[dict[str, Any]],
    lng_column: str | None = None,
    lat_column: str | None = None,
    geometry_column: str | None = None,
) -> dict[str, Any]:
    """Convert a list of row dicts into a GeoJSON FeatureCollection."""
    if not records:
        return {"type": "FeatureCollection", "features": []}

    cols = list(records[0].keys())
    geom_col = geometry_column
    if geom_col is None:
        geom_candidates = tuple(dict.fromkeys((*_WKT_CANDIDATES, *_WKB_CANDIDATES)))
        for cand in geom_candidates:
            match = _find_col(cols, (cand,))
            if match is not None:
                sample = next(
                    (row.get(match) for row in records if row.get(match) is not None),
                    None,
                )
                if isinstance(sample, (str, bytes, bytearray, memoryview, dict)):
                    if _parse_wkt_or_wkb(sample) is not None:
                        geom_col = match
                        break

    lng_col = lng_column or _find_col(cols, _LNG_CANDIDATES)
    lat_col = lat_column or _find_col(cols, _LAT_CANDIDATES)

    features: list[dict[str, Any]] = []
    for row in records:
        geom: dict[str, Any] | None = None
        skip_cols: set[str] = set()
        if geom_col and geom_col in row:
            geom = _parse_wkt_or_wkb(row[geom_col])
            skip_cols.add(geom_col)
        elif lng_col and lat_col and lng_col in row and lat_col in row:
            lng_v = row[lng_col]
            lat_v = row[lat_col]
            if lng_v is not None and lat_v is not None:
                try:
                    flng = float(lng_v)
                    flat = float(lat_v)
                    if math.isfinite(flng) and math.isfinite(flat):
                        geom = {"type": "Point", "coordinates": [flng, flat]}
                except (TypeError, ValueError):
                    geom = None
        if geom is None:
            continue
        props = {
            str(k): _clean_prop_value(v) for k, v in row.items() if k not in skip_cols
        }
        features.append({"type": "Feature", "geometry": geom, "properties": props})

    if not features and not geom_col and not (lng_col and lat_col):
        raise ValueError(
            "Could not detect geometry or longitude/latitude columns in tabular data."
        )
    return {"type": "FeatureCollection", "features": features}


def is_polars_dataframe(obj: Any) -> bool:
    """Check whether ``obj`` is a Polars DataFrame without requiring polars."""
    mod = getattr(type(obj), "__module__", "")
    return mod.startswith("polars") and hasattr(obj, "to_dicts")


def is_geodataframe(obj: Any) -> bool:
    """Check whether ``obj`` is a GeoPandas GeoDataFrame."""
    mod = getattr(type(obj), "__module__", "")
    return mod.startswith("geopandas") and hasattr(obj, "geometry")


def is_pandas_dataframe(obj: Any) -> bool:
    """Check whether ``obj`` is a plain pandas DataFrame (not GeoDataFrame)."""
    mod = getattr(type(obj), "__module__", "")
    return (
        mod.startswith("pandas")
        and not is_geodataframe(obj)
        and hasattr(obj, "to_dict")
        and hasattr(obj, "columns")
    )


def is_duckdb_relation(obj: Any) -> bool:
    """Check whether ``obj`` is a DuckDB relation without requiring duckdb."""
    mod = getattr(type(obj), "__module__", "")
    return mod.startswith("duckdb") and hasattr(obj, "df")


def is_arrow_object(obj: Any) -> bool:
    """Check whether ``obj`` is a PyArrow Table/RecordBatch or GeoArrow stream."""
    mod = getattr(type(obj), "__module__", "")
    if mod.startswith("pyarrow"):
        return True
    # pandas/polars/geopandas/duckdb implement __arrow_c_stream__ in newer
    # versions; route them through their dedicated adapters so pyarrow is not required.
    if (
        is_pandas_dataframe(obj)
        or is_polars_dataframe(obj)
        or is_duckdb_relation(obj)
        or is_geodataframe(obj)
    ):
        return False
    return hasattr(obj, "__arrow_c_stream__") or hasattr(obj, "__arrow_c_array__")


def is_pystac_object(obj: Any) -> bool:
    """Check whether ``obj`` is a pystac Item or ItemCollection."""
    mod = getattr(type(obj), "__module__", "")
    return mod.startswith("pystac") and hasattr(obj, "to_dict")


def is_xarray_dataarray(obj: Any) -> bool:
    """Check whether ``obj`` is an xarray DataArray."""
    mod = getattr(type(obj), "__module__", "")
    return mod.startswith("xarray") and hasattr(obj, "values") and hasattr(obj, "dims")


def dataframe_to_geojson(
    df: Any,
    lng_column: str | None = None,
    lat_column: str | None = None,
    geometry_column: str | None = None,
) -> dict[str, Any]:
    """Convert a pandas or polars DataFrame to a GeoJSON FeatureCollection."""
    if is_polars_dataframe(df):
        records = df.to_dicts()
    elif hasattr(df, "to_dict"):
        records = df.to_dict(orient="records")
    else:
        raise ValueError(f"Unsupported DataFrame type: {type(df)}")
    return records_to_geojson(
        records,
        lng_column=lng_column,
        lat_column=lat_column,
        geometry_column=geometry_column,
    )


def arrow_to_geojson(
    table: Any,
    lng_column: str | None = None,
    lat_column: str | None = None,
    geometry_column: str | None = None,
) -> dict[str, Any]:
    """Convert a PyArrow Table/RecordBatch or Arrow C-stream object to GeoJSON."""
    import pyarrow as pa

    if not isinstance(table, (pa.Table, pa.RecordBatch)):
        if hasattr(table, "__arrow_c_stream__"):
            reader = pa.RecordBatchReader.from_stream(table)
            table = reader.read_all()
        elif hasattr(table, "__arrow_c_array__"):
            arr = pa.array(table)
            table = pa.Table.from_arrays([arr], names=["geometry"])
        else:
            raise ValueError(f"Cannot convert {type(table)} via Arrow adapter")
    records = table.to_pylist()
    return records_to_geojson(
        records,
        lng_column=lng_column,
        lat_column=lat_column,
        geometry_column=geometry_column,
    )


def duckdb_to_geojson(
    rel: Any,
    lng_column: str | None = None,
    lat_column: str | None = None,
    geometry_column: str | None = None,
) -> dict[str, Any]:
    """Convert a DuckDB relation to a GeoJSON FeatureCollection."""
    df = rel.df()
    return dataframe_to_geojson(
        df,
        lng_column=lng_column,
        lat_column=lat_column,
        geometry_column=geometry_column,
    )


def _quote_sql_ident(name: str) -> str:
    """Safely double-quote a SQL column identifier for DuckDB."""
    return '"' + str(name).replace('"', '""') + '"'


def geoparquet_to_geojson(
    path: str | Path,
    sql: str | None = None,
    where: str | None = None,
    limit: int | None = None,
    columns: list[str] | None = None,
    geometry_column: str | None = None,
) -> dict[str, Any]:
    """Read a local Parquet/GeoParquet file into GeoJSON with optional SQL filtering.

    Warning:
        ``sql`` and ``where`` are executed directly inside a local DuckDB
        connection. Pass only trusted SQL clauses, never untrusted user input.
    """
    path_str = str(path)

    # Prefer DuckDB when SQL filtering or limit is requested
    if sql or where or limit is not None:
        try:
            import duckdb
        except ImportError as exc:
            if sql or where:
                raise ImportError(
                    "duckdb is required for SQL/WHERE filtering on local Parquet files. "
                    "Install with: pip install duckdb"
                ) from exc
        else:
            con = duckdb.connect()
            try:
                try:
                    con.execute("INSTALL spatial; LOAD spatial;")
                except Exception:
                    pass
                params: list[Any] = []
                if sql:
                    query = sql.strip().rstrip(";")
                    if limit is not None:
                        query = f"SELECT * FROM ({query}) AS _q LIMIT {int(limit)}"
                else:
                    col_expr = (
                        ", ".join(_quote_sql_ident(c) for c in columns)
                        if columns
                        else "*"
                    )
                    query = f"SELECT {col_expr} FROM read_parquet(?)"
                    params.append(path_str)
                    if where:
                        query += f" WHERE {where}"
                    if limit is not None:
                        query += f" LIMIT {int(limit)}"
                df = (
                    con.execute(query, params).df()
                    if params
                    else con.execute(query).df()
                )
            finally:
                con.close()
            return dataframe_to_geojson(df, geometry_column=geometry_column)

    # Try GeoPandas for native GeoParquet CRS reprojection
    try:
        import geopandas as gpd

        from .utils import gdf_to_geojson

        gdf = gpd.read_parquet(path_str, columns=columns)
        if limit is not None:
            gdf = gdf.iloc[: int(limit)]
        return gdf_to_geojson(gdf)
    except OSError:
        raise
    except (ImportError, ValueError):
        # Fall back to plain PyArrow for tabular Parquet files without GeoParquet metadata
        pass

    # Fallback to PyArrow
    try:
        import pyarrow.parquet as pq

        tbl = pq.read_table(path_str, columns=columns)
        if limit is not None:
            tbl = tbl.slice(0, int(limit))
        return arrow_to_geojson(tbl, geometry_column=geometry_column)
    except ImportError as exc:
        raise ImportError(
            "Reading local GeoParquet requires geopandas, pyarrow, or duckdb."
        ) from exc


def stac_to_geojson(stac_obj: Any) -> dict[str, Any]:
    """Convert a pystac Item or ItemCollection to GeoJSON."""
    d = stac_obj.to_dict()
    if d.get("type") in ("Feature", "FeatureCollection"):
        return dict(d)
    if "features" in d:
        return {"type": "FeatureCollection", "features": list(d["features"])}
    return {
        "type": "Feature",
        "geometry": d.get("geometry"),
        "properties": d.get("properties", {}),
    }


def xarray_to_image_overlay(
    da: Any,
    colormap: str = "viridis",
    vmin: float | None = None,
    vmax: float | None = None,
    nodata: float | None = None,
    indexes: list[int] | int | None = None,
) -> tuple[str, list[float]]:
    """Render an in-memory 2D/3D ``xarray.DataArray`` to a base64 PNG data URL.

    Returns:
        Tuple of ``(data_url, [west, south, east, north])`` in WGS84.
    """
    import numpy as np

    # Extract bounds in WGS84
    bounds: list[float] | None = None
    if hasattr(da, "rio"):
        try:
            rio_da = da
            crs = rio_da.rio.crs
            if crs is not None and str(crs).upper() not in ("EPSG:4326", "WGS84"):
                rio_da = rio_da.rio.reproject("EPSG:4326")
            b = rio_da.rio.bounds()
            bounds = [float(b[0]), float(b[1]), float(b[2]), float(b[3])]
            da = rio_da
        except Exception:
            bounds = None

    if bounds is None:
        x_coord = None
        y_coord = None
        for name in ("x", "lon", "longitude"):
            if name in da.coords:
                x_coord = np.asarray(da.coords[name].values, dtype=float)
                break
        for name in ("y", "lat", "latitude"):
            if name in da.coords:
                y_coord = np.asarray(da.coords[name].values, dtype=float)
                break
        if x_coord is None or y_coord is None:
            raise ValueError(
                "xarray.DataArray must have rioxarray CRS/bounds or x/y (lon/lat) coordinates."
            )
        bounds = [
            float(np.nanmin(x_coord)),
            float(np.nanmin(y_coord)),
            float(np.nanmax(x_coord)),
            float(np.nanmax(y_coord)),
        ]

    arr = np.asarray(da.values, dtype=float)
    if arr.ndim == 3 and indexes is not None:
        n_bands = arr.shape[0]
        if isinstance(indexes, numbers.Integral) and not isinstance(indexes, bool):
            idx_single = int(indexes)
            if idx_single < 1 or idx_single > n_bands:
                raise ValueError(
                    f"Band index {idx_single} out of range for 1-based bands 1..{n_bands}"
                )
            arr = arr[idx_single - 1]
        elif isinstance(indexes, (list, tuple, np.ndarray)):
            idx_seq = indexes.tolist() if isinstance(indexes, np.ndarray) else indexes
            if not isinstance(idx_seq, (list, tuple)) or not idx_seq:
                raise ValueError("indexes must not be empty")
            sel: list[int] = []
            for i in idx_seq:
                if isinstance(i, bool) or not isinstance(i, numbers.Integral):
                    raise ValueError("Band indexes must be 1-based integers")
                idx_int = int(i)
                if idx_int < 1 or idx_int > n_bands:
                    raise ValueError(
                        f"Band index {idx_int} out of range for 1-based bands 1..{n_bands}"
                    )
                sel.append(idx_int - 1)
            if len(sel) == 1:
                arr = arr[sel[0]]
            else:
                arr = arr[sel]
        else:
            raise ValueError(f"Unsupported indexes type: {type(indexes).__name__}")
    rgba: Any
    if arr.ndim == 3:
        # Take first band or convert (C, H, W) RGB to (H, W, C)
        if arr.shape[0] in (3, 4):
            rgb = np.transpose(arr, (1, 2, 0))
            if np.nanmax(rgb) <= 1.0:
                rgb = rgb * 255.0
            rgba = np.zeros((rgb.shape[0], rgb.shape[1], 4), dtype=np.uint8)
            rgba[:, :, :3] = np.clip(np.nan_to_num(rgb[:, :, :3]), 0, 255).astype(
                np.uint8
            )
            if rgb.shape[2] == 4:
                rgba[:, :, 3] = np.clip(np.nan_to_num(rgb[:, :, 3]), 0, 255).astype(
                    np.uint8
                )
            else:
                valid = ~np.isnan(rgb[:, :, 0])
                rgba[:, :, 3] = (valid * 255).astype(np.uint8)
        else:
            arr = arr[0]
            rgba = _colorize_2d_array(arr, colormap, vmin, vmax, nodata)
    elif arr.ndim == 2:
        rgba = _colorize_2d_array(arr, colormap, vmin, vmax, nodata)
    else:
        raise ValueError(f"Expected 2D or 3D xarray.DataArray, got ndim={arr.ndim}")

    # Flip vertically if y coordinate increases bottom-to-top
    for name in ("y", "lat", "latitude"):
        if name in da.coords:
            yvals = np.asarray(da.coords[name].values, dtype=float)
            if yvals.size >= 2 and yvals[0] < yvals[-1]:
                rgba = np.flipud(rgba)
            break

    # Flip horizontally if x coordinate decreases left-to-right
    for name in ("x", "lon", "longitude"):
        if name in da.coords:
            xvals = np.asarray(da.coords[name].values, dtype=float)
            if xvals.size >= 2 and xvals[0] > xvals[-1]:
                rgba = np.fliplr(rgba)
            break

    buf = io.BytesIO()
    try:
        from PIL import Image

        Image.fromarray(rgba, mode="RGBA").save(buf, format="PNG")
    except ImportError:
        import matplotlib.image as mpimg

        mpimg.imsave(buf, rgba, format="png")

    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}", bounds


def _colorize_2d_array(
    arr: Any,
    colormap: str,
    vmin: float | None,
    vmax: float | None,
    nodata: float | None,
) -> Any:
    """Colorize a 2D numpy array to an RGBA uint8 array."""
    import numpy as np

    mask = ~np.isfinite(arr)
    if nodata is not None:
        mask = mask | (arr == nodata)

    valid_vals = arr[~mask]
    lo = (
        float(vmin)
        if vmin is not None
        else (float(np.min(valid_vals)) if valid_vals.size else 0.0)
    )
    hi = (
        float(vmax)
        if vmax is not None
        else (float(np.max(valid_vals)) if valid_vals.size else 1.0)
    )
    span = hi - lo if hi > lo else 1.0
    norm = np.clip((np.where(mask, lo, arr) - lo) / span, 0.0, 1.0)

    try:
        import matplotlib.pyplot as plt

        cmap = plt.get_cmap(colormap)
        rgba_f = cmap(norm)
        rgba = (rgba_f * 255).astype(np.uint8)
    except Exception:
        gray = (norm * 255).astype(np.uint8)
        rgba = np.stack([gray, gray, gray, np.full_like(gray, 255)], axis=-1)

    rgba[mask, 3] = 0
    return rgba
