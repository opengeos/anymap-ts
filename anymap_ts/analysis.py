"""Geospatial analysis utilities: buffer, clip, spatial join, elevation profile, viewshed, raster inspect."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from .utils import to_geojson


def _haversine_m(lng1: float, lat1: float, lng2: float, lat2: float) -> float:
    r = 6371008.8
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lng2 - lng1)
    a = (
        math.sin(dphi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2) ** 2
    )
    a = max(0.0, min(1.0, a))
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


_GEOJSON_GEOMETRY_TYPES: frozenset[str] = frozenset(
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


def _extract_features(fc: dict[str, Any]) -> list[dict[str, Any]]:
    """Return a list of GeoJSON Feature dicts from a FeatureCollection, Feature, or Geometry."""
    gtype = fc.get("type")
    if gtype == "Feature":
        return [fc]
    if gtype in _GEOJSON_GEOMETRY_TYPES:
        return [{"type": "Feature", "geometry": fc, "properties": {}}]
    return list(fc.get("features") or [])


def buffer_features(data: Any, distance_meters: float) -> dict[str, Any]:
    """Buffer GeoJSON/GeoDataFrame features by ``distance_meters`` in metric projection."""
    import geopandas as gpd

    fc = to_geojson(data)
    features = _extract_features(fc)
    if not features:
        return {"type": "FeatureCollection", "features": []}

    gdf = gpd.GeoDataFrame.from_features(features, crs="EPSG:4326")
    if gdf.geometry.isna().all() or gdf.geometry.is_empty.all():
        return {"type": "FeatureCollection", "features": []}
    try:
        metric_crs: Any = gdf.estimate_utm_crs()
    except RuntimeError:
        minx, miny, maxx, maxy = gdf.total_bounds
        lon0 = max(-180.0, min(180.0, (float(minx) + float(maxx)) / 2.0))
        lat0 = max(-90.0, min(90.0, (float(miny) + float(maxy)) / 2.0))
        metric_crs = (
            f"+proj=aeqd +lat_0={lat0} +lon_0={lon0} +datum=WGS84 +units=m +no_defs"
        )
    buffered = gdf.to_crs(metric_crs)
    buffered["geometry"] = buffered.geometry.buffer(distance_meters)
    out = buffered.to_crs("EPSG:4326")
    from .utils import gdf_to_geojson

    return gdf_to_geojson(out)


def clip_features(data: Any, mask: Any) -> dict[str, Any]:
    """Clip vector features to a polygon mask."""
    import geopandas as gpd

    from .utils import gdf_to_geojson

    fc = to_geojson(data)
    mask_fc = to_geojson(mask)
    features = _extract_features(fc)
    mask_features = _extract_features(mask_fc)
    if not features or not mask_features:
        return {"type": "FeatureCollection", "features": []}
    gdf = gpd.GeoDataFrame.from_features(features, crs="EPSG:4326")
    mask_gdf = gpd.GeoDataFrame.from_features(mask_features, crs="EPSG:4326")
    clipped = gpd.clip(gdf, mask_gdf)
    return gdf_to_geojson(clipped)


def spatial_join(
    left: Any,
    right: Any,
    predicate: str = "intersects",
    how: str = "inner",
) -> dict[str, Any]:
    """Perform a spatial join between two vector datasets and return GeoJSON."""
    import geopandas as gpd

    from .utils import gdf_to_geojson

    left_fc = to_geojson(left)
    right_fc = to_geojson(right)
    left_features = _extract_features(left_fc)
    right_features = _extract_features(right_fc)
    if not left_features and not right_features:
        return {"type": "FeatureCollection", "features": []}
    if how == "inner" and (not left_features or not right_features):
        return {"type": "FeatureCollection", "features": []}
    left_gdf = (
        gpd.GeoDataFrame.from_features(left_features, crs="EPSG:4326")
        if left_features
        else gpd.GeoDataFrame(geometry=[], crs="EPSG:4326")
    )
    right_gdf = (
        gpd.GeoDataFrame.from_features(right_features, crs="EPSG:4326")
        if right_features
        else gpd.GeoDataFrame(geometry=[], crs="EPSG:4326")
    )
    joined = gpd.sjoin(left_gdf, right_gdf, how=how, predicate=predicate)
    drop_cols = [c for c in ("index_right", "index_left") if c in joined.columns]
    if drop_cols:
        joined = joined.drop(columns=drop_cols)
    return gdf_to_geojson(joined)


def compute_elevation_profile(
    line_coords: list[list[float]] | list[tuple[float, float]],
    elevation_fn: Callable[[float, float], float],
    num_samples: int = 50,
) -> dict[str, Any]:
    """Sample elevations along a polyline and compute cumulative distances & gain/loss."""
    if len(line_coords) < 2:
        raise ValueError("line_coords must contain at least 2 [lng, lat] points")
    if num_samples < 2:
        raise ValueError("num_samples must be at least 2")

    # Compute segment lengths
    seg_lengths = [
        _haversine_m(
            line_coords[i][0],
            line_coords[i][1],
            line_coords[i + 1][0],
            line_coords[i + 1][1],
        )
        for i in range(len(line_coords) - 1)
    ]
    total_len = sum(seg_lengths)

    sampled_coords: list[list[float]] = []
    distances: list[float] = []
    elevations: list[float] = []

    for s in range(num_samples):
        target_d = total_len * s / (num_samples - 1) if total_len > 0 else 0.0
        accum = 0.0
        lng, lat = float(line_coords[-1][0]), float(line_coords[-1][1])
        for i, slen in enumerate(seg_lengths):
            if slen == 0:
                if i < len(seg_lengths) - 1:
                    continue
                lng, lat = float(line_coords[i][0]), float(line_coords[i][1])
                break
            if accum + slen >= target_d or i == len(seg_lengths) - 1:
                t = (target_d - accum) / slen
                t = max(0.0, min(1.0, t))
                lng = line_coords[i][0] + t * (
                    line_coords[i + 1][0] - line_coords[i][0]
                )
                lat = line_coords[i][1] + t * (
                    line_coords[i + 1][1] - line_coords[i][1]
                )
                break
            accum += slen
        sampled_coords.append([lng, lat])
        distances.append(target_d)
        elevations.append(float(elevation_fn(lng, lat)))

    gain = sum(
        max(0.0, elevations[i] - elevations[i - 1]) for i in range(1, len(elevations))
    )
    loss = sum(
        max(0.0, elevations[i - 1] - elevations[i]) for i in range(1, len(elevations))
    )
    return {
        "coordinates": sampled_coords,
        "distances_m": distances,
        "elevations": elevations,
        "total_distance_m": total_len,
        "min_elevation": min(elevations),
        "max_elevation": max(elevations),
        "total_gain": gain,
        "total_loss": loss,
    }


def viewshed_analysis(
    observer_lng: float,
    observer_lat: float,
    observer_height: float,
    elevation_fn: Callable[[float, float], float],
    radius_m: float = 2000.0,
    num_rays: int = 36,
    samples_per_ray: int = 20,
) -> dict[str, Any]:
    """Compute a radial line-of-sight viewshed point grid as GeoJSON."""
    if not math.isfinite(float(radius_m)) or float(radius_m) <= 0.0:
        raise ValueError(f"radius_m must be a positive finite number, got {radius_m!r}")
    if num_rays < 1 or samples_per_ray < 1:
        raise ValueError("num_rays and samples_per_ray must be positive integers")
    obs_elev = float(elevation_fn(observer_lng, observer_lat)) + observer_height
    cos_lat = max(0.1, math.cos(math.radians(observer_lat)))
    features: list[dict[str, Any]] = []

    for r_idx in range(num_rays):
        az = 2.0 * math.pi * r_idx / num_rays
        dx_dir = math.sin(az)
        dy_dir = math.cos(az)
        max_slope = -1e18
        for s in range(1, samples_per_ray + 1):
            dist = radius_m * s / samples_per_ray
            dlat = (dy_dir * dist) / 111320.0
            dlng = (dx_dir * dist) / (111320.0 * cos_lat)
            lng = observer_lng + dlng
            lat = observer_lat + dlat
            elev = float(elevation_fn(lng, lat))
            slope = (elev - obs_elev) / dist
            visible = slope >= max_slope
            if visible:
                max_slope = slope
            features.append(
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [lng, lat]},
                    "properties": {
                        "visible": visible,
                        "distance_m": round(dist, 1),
                        "elevation": elev,
                    },
                }
            )
    return {"type": "FeatureCollection", "features": features}


def inspect_raster_point(source: Any, lng: float, lat: float) -> dict[str, Any]:
    """Sample pixel/band values at ``(lng, lat)`` from an xarray DataArray or raster file."""
    from .adapters import is_xarray_dataarray

    if is_xarray_dataarray(source):
        x_name = next(
            (c for c in ("x", "lon", "longitude") if c in source.coords), None
        )
        y_name = next((c for c in ("y", "lat", "latitude") if c in source.coords), None)
        if not x_name or not y_name:
            raise ValueError(
                "xarray DataArray lacks recognizable x/y or lon/lat coordinates"
            )
        sample_x, sample_y = float(lng), float(lat)
        rio_acc = getattr(source, "rio", None)
        crs = getattr(rio_acc, "crs", None) if rio_acc is not None else None
        if crs is not None and str(crs).upper() not in ("EPSG:4326", "WGS84"):
            if not getattr(crs, "is_geographic", False):
                try:
                    from pyproj import Transformer

                    transformer = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
                    tx, ty = transformer.transform(sample_x, sample_y)
                    sample_x, sample_y = float(tx), float(ty)
                except ImportError:
                    from rasterio.warp import transform

                    xs, ys = transform("EPSG:4326", crs, [sample_x], [sample_y])
                    sample_x, sample_y = float(xs[0]), float(ys[0])
        sampled = source.sel({x_name: sample_x, y_name: sample_y}, method="nearest")
        vals = sampled.values.tolist()
        return {
            "lng": lng,
            "lat": lat,
            "values": vals if isinstance(vals, list) else [vals],
        }

    try:
        import rasterio

        with rasterio.open(str(source)) as ds:
            sample_x, sample_y = lng, lat
            if ds.crs is not None and not ds.crs.is_geographic:
                from rasterio.warp import transform

                xs, ys = transform("EPSG:4326", ds.crs, [lng], [lat])
                sample_x, sample_y = float(xs[0]), float(ys[0])
            vals = list(next(ds.sample([(sample_x, sample_y)])))
            return {
                "lng": lng,
                "lat": lat,
                "values": [float(v) for v in vals],
                "crs": str(ds.crs),
            }
    except ImportError as exc:
        raise ImportError(
            "rasterio (or an xarray.DataArray) is required for inspect_raster_point()"
        ) from exc


__all__ = [
    "buffer_features",
    "clip_features",
    "compute_elevation_profile",
    "inspect_raster_point",
    "spatial_join",
    "viewshed_analysis",
]
