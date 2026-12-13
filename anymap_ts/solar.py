"""Solar position calculation and 3D geospatial measurement helpers."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any


def solar_position(
    lat: float,
    lng: float,
    dt: datetime | None = None,
) -> dict[str, float]:
    """Compute solar altitude and azimuth (degrees) for a WGS84 location and UTC datetime.

    Uses the Spencer / NOAA low-precision astronomical approximation (accurate
    to within ~0.5 degrees, suitable for 3D map lighting and shadow studies).

    Args:
        lat: Latitude in decimal degrees (-90 to 90).
        lng: Longitude in decimal degrees (-180 to 180).
        dt: Datetime (defaults to current UTC time; naive datetimes are treated as UTC).

    Returns:
        Dictionary with ``azimuth`` (0=N, 90=E, 180=S, 270=W), ``altitude``
        (degrees above horizon, negative at night), and ``zenith`` (90 - altitude).
    """
    when = dt if dt is not None else datetime.now(timezone.utc)
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    else:
        when = when.astimezone(timezone.utc)

    day_of_year = when.timetuple().tm_yday
    utc_hours = when.hour + when.minute / 60.0 + when.second / 3600.0

    # Fractional year in radians
    gamma = (2.0 * math.pi / 365.0) * (day_of_year - 1.0 + (utc_hours - 12.0) / 24.0)

    # Equation of time (minutes)
    eqtime = 229.18 * (
        0.000075
        + 0.001868 * math.cos(gamma)
        - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2.0 * gamma)
        - 0.040849 * math.sin(2.0 * gamma)
    )

    # Solar declination angle (radians)
    decl = (
        0.006918
        - 0.399912 * math.cos(gamma)
        + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2.0 * gamma)
        + 0.000907 * math.sin(2.0 * gamma)
        - 0.002697 * math.cos(3.0 * gamma)
        + 0.00148 * math.sin(3.0 * gamma)
    )

    # True solar time (minutes) and hour angle (radians)
    tst = (utc_hours * 60.0 + eqtime + 4.0 * float(lng)) % 1440.0
    ha_deg = tst / 4.0 - 180.0
    ha = math.radians(ha_deg)
    lat_rad = math.radians(float(lat))

    cos_zenith = math.sin(lat_rad) * math.sin(decl) + math.cos(lat_rad) * math.cos(
        decl
    ) * math.cos(ha)
    cos_zenith = max(-1.0, min(1.0, cos_zenith))
    zenith_rad = math.acos(cos_zenith)
    zenith_deg = math.degrees(zenith_rad)
    altitude_deg = 90.0 - zenith_deg

    denom = math.cos(lat_rad) * math.sin(zenith_rad)
    if abs(denom) < 1e-9:
        azimuth_deg = 180.0
    else:
        cos_az = (math.sin(decl) - math.sin(lat_rad) * cos_zenith) / denom
        cos_az = max(-1.0, min(1.0, cos_az))
        az_deg = math.degrees(math.acos(cos_az))
        azimuth_deg = (360.0 - az_deg) if ha > 0 else az_deg

    return {
        "azimuth": round(azimuth_deg % 360.0, 3),
        "altitude": round(altitude_deg, 3),
        "zenith": round(zenith_deg, 3),
    }


def measure_3d_distance(
    p1: tuple[float, float, float],
    p2: tuple[float, float, float],
) -> dict[str, float]:
    """Compute horizontal, vertical, 3D slant distance (meters), and slope between two WGS84+alt points.

    Args:
        p1: ``(lng, lat, altitude_m)`` start point.
        p2: ``(lng, lat, altitude_m)`` end point.
    """
    lng1, lat1, z1 = float(p1[0]), float(p1[1]), float(p1[2])
    lng2, lat2, z2 = float(p2[0]), float(p2[1]), float(p2[2])

    r_earth = 6_371_008.8
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lng2 - lng1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2.0) ** 2
    )
    horizontal = 2.0 * r_earth * math.asin(min(1.0, math.sqrt(a)))
    vertical = z2 - z1
    distance_3d = math.hypot(horizontal, vertical)
    slope_deg = (
        math.degrees(math.atan2(abs(vertical), horizontal))
        if horizontal > 0
        else (0.0 if vertical == 0 else 90.0)
    )
    return {
        "horizontal_m": round(horizontal, 3),
        "vertical_m": round(vertical, 3),
        "distance_3d_m": round(distance_3d, 3),
        "slope_degrees": round(slope_deg, 3),
    }


def estimate_cut_fill_volume(
    elevations: Any,
    reference_elevation: float,
    cell_size: float = 1.0,
) -> dict[str, float]:
    """Estimate cut, fill, and net earthwork volumes (m^3) relative to a reference plane."""
    import numpy as np

    arr = np.asarray(elevations, dtype=np.float64)
    valid = arr[np.isfinite(arr)]
    cell_area = float(cell_size) ** 2
    diff = valid - float(reference_elevation)
    cut = float(np.sum(diff[diff > 0.0]) * cell_area)
    fill = float(np.sum(-diff[diff < 0.0]) * cell_area)
    return {
        "cut_m3": round(cut, 3),
        "fill_m3": round(fill, 3),
        "net_m3": round(cut - fill, 3),
        "area_m2": round(float(valid.size) * cell_area, 3),
    }


def compute_viewshed(
    elevations: Any,
    bounds: list[float] | tuple[float, float, float, float],
    observer_lng: float,
    observer_lat: float,
    observer_height: float = 2.0,
    target_height: float = 0.0,
    max_distance_m: float | None = None,
    earth_curvature: bool = True,
    include_geojson: bool = True,
) -> dict[str, Any]:
    """Compute a 3D line-of-sight viewshed over a 2D elevation grid (DEM).

    Uses vectorized ring-by-ring exact line-of-sight horizon elevation angle
    comparisons from the observer to every in-range DEM cell.

    Args:
        elevations: 2D array-like of elevation values in meters (row 0 = north,
            col 0 = west).
        bounds: Geographic ``[west, south, east, north]`` bounding box of the grid.
        observer_lng: Observer longitude in decimal degrees.
        observer_lat: Observer latitude in decimal degrees.
        observer_height: Height of observer above terrain in meters (default 2.0).
        target_height: Height of target above terrain in meters (default 0.0).
        max_distance_m: Optional maximum viewing radius in meters.
        earth_curvature: Account for standard Earth curvature + atmospheric refraction
            drop (default True).
        include_geojson: Whether to build the per-pixel GeoJSON FeatureCollection
            (default True). Set to False for large DEMs when only ``visible_mask``
            is needed.

    Returns:
        Dictionary with ``visible_mask`` (2D bool list), ``visible_count``,
        ``total_count``, ``visible_fraction``, ``observer`` metadata, and
        ``geojson`` (FeatureCollection of visible cells, or ``None`` when
        ``include_geojson=False``).
    """
    import numpy as np

    dem = np.asarray(elevations, dtype=np.float64)
    if dem.ndim != 2 or dem.shape[0] < 2 or dem.shape[1] < 2:
        raise ValueError(
            f"elevations must be a 2D array with shape >= (2, 2), got {dem.shape}"
        )
    if len(bounds) != 4:
        raise ValueError("bounds must be [west, south, east, north]")

    west, south, east, north = (float(b) for b in bounds)
    if east <= west or north <= south:
        raise ValueError(f"Invalid bounds: {bounds}")

    obs_lng = float(observer_lng)
    obs_lat = float(observer_lat)
    if not (west <= obs_lng <= east and south <= obs_lat <= north):
        raise ValueError(
            f"Observer ({obs_lng}, {obs_lat}) lies outside DEM bounds {bounds}"
        )

    rows, cols = dem.shape
    dx_deg = (east - west) / cols
    dy_deg = (north - south) / rows
    mid_lat = 0.5 * (south + north)
    m_per_deg_lat = 111_320.0
    m_per_deg_lng = 111_320.0 * max(0.01, math.cos(math.radians(mid_lat)))

    obs_col = int(max(0, min(cols - 1, math.floor((obs_lng - west) / dx_deg))))
    obs_row = int(max(0, min(rows - 1, math.floor((north - obs_lat) / dy_deg))))
    obs_ground = dem[obs_row, obs_col]
    if not math.isfinite(obs_ground):
        raise ValueError(
            f"Observer cell ({obs_row}, {obs_col}) has non-finite DEM elevation: {obs_ground}"
        )
    obs_z = float(obs_ground) + float(observer_height)
    tgt_h = float(target_height)

    # Effective Earth radius with standard atmospheric refraction (k ≈ 0.13)
    eff_earth_r = 6_371_008.8 / (1.0 - 0.13)

    # Precompute cell-center geographic coordinates, distances, and elevation slopes
    col_lngs = west + (np.arange(cols, dtype=np.float64) + 0.5) * dx_deg
    row_lats = north - (np.arange(rows, dtype=np.float64) + 0.5) * dy_deg
    dx_m_grid = (col_lngs[None, :] - obs_lng) * m_per_deg_lng
    dy_m_grid = (row_lats[:, None] - obs_lat) * m_per_deg_lat
    dist_grid = np.hypot(dx_m_grid, dy_m_grid)

    finite_grid = np.isfinite(dem)
    in_range_grid = (
        (dist_grid <= float(max_distance_m))
        if max_distance_m is not None
        else np.ones((rows, cols), dtype=bool)
    )
    curv_grid = (
        (dist_grid * dist_grid) / (2.0 * eff_earth_r)
        if earth_curvature
        else np.zeros((rows, cols), dtype=np.float64)
    )
    safe_dist = np.where(dist_grid > 1e-6, dist_grid, 1.0)
    target_slope_grid = np.where(
        finite_grid & (dist_grid > 1e-6),
        (dem + tgt_h - curv_grid - obs_z) / safe_dist,
        -np.inf,
    )

    visible = np.zeros((rows, cols), dtype=bool)
    visible[obs_row, obs_col] = True
    # Any finite, in-range cell essentially co-located with the observer is visible
    visible |= finite_grid & in_range_grid & (dist_grid <= 1e-6)

    # Chebyshev ring distance from observer; ring 1 has no intervening cells
    rr_idx, cc_idx = np.ogrid[:rows, :cols]
    cheb_grid = np.maximum(np.abs(rr_idx - obs_row), np.abs(cc_idx - obs_col))
    visible |= (cheb_grid == 1) & finite_grid & in_range_grid

    # Vectorized exact line-of-sight evaluation grouped by Chebyshev ring (steps >= 2)
    cand_mask = (cheb_grid >= 2) & finite_grid & in_range_grid & (dist_grid > 1e-6)
    cand_r, cand_c = np.nonzero(cand_mask)
    if len(cand_r) > 0:
        cand_steps = cheb_grid[cand_r, cand_c]
        order = np.argsort(cand_steps, kind="mergesort")
        cand_r = cand_r[order]
        cand_c = cand_c[order]
        cand_steps = cand_steps[order]
        unique_steps, starts, counts = np.unique(
            cand_steps, return_index=True, return_counts=True
        )
        inv_2r = (1.0 / (2.0 * eff_earth_r)) if earth_curvature else 0.0
        max_batch_elems = 2_000_000

        for s, start, count in zip(
            unique_steps.tolist(), starts.tolist(), counts.tolist()
        ):
            fracs = np.arange(1, s, dtype=np.float64)[None, :] / s
            chunk_rows = max(1, max_batch_elems // max(1, s - 1))
            for offset in range(0, count, chunk_rows):
                end = min(count, offset + chunk_rows)
                rr_s = cand_r[start + offset : start + end]
                cc_s = cand_c[start + offset : start + end]
                dr = (rr_s - obs_row).astype(np.float64)[:, None]
                dc = (cc_s - obs_col).astype(np.float64)[:, None]
                sr = np.rint(obs_row + dr * fracs).astype(np.intp)
                sc = np.rint(obs_col + dc * fracs).astype(np.intp)
                samples = dem[sr, sc]
                fin = np.isfinite(samples)
                s_dist = dist_grid[rr_s, cc_s][:, None] * fracs
                if earth_curvature:
                    s_slopes = (samples - (s_dist * s_dist) * inv_2r - obs_z) / s_dist
                else:
                    s_slopes = (samples - obs_z) / s_dist
                s_slopes = np.where(fin, s_slopes, -np.inf)
                max_intervening = np.max(s_slopes, axis=1)
                t_slopes = target_slope_grid[rr_s, cc_s]
                vis_s = ~(max_intervening > t_slopes)
                if bool(np.any(vis_s)):
                    visible[rr_s[vis_s], cc_s[vis_s]] = True

    geojson_out: dict[str, Any] | None = None
    if include_geojson:
        vis_rows, vis_cols = np.nonzero(visible)
        y1_arr = north - vis_rows * dy_deg
        y0_arr = y1_arr - dy_deg
        x0_arr = west + vis_cols * dx_deg
        x1_arr = x0_arr + dx_deg
        elev_vals = dem[vis_rows, vis_cols]
        features: list[dict[str, Any]] = [
            {
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]],
                },
                "properties": {
                    "visible": True,
                    "elevation": elev if math.isfinite(elev) else None,
                },
            }
            for x0, x1, y0, y1, elev in zip(
                x0_arr.tolist(),
                x1_arr.tolist(),
                y0_arr.tolist(),
                y1_arr.tolist(),
                elev_vals.tolist(),
            )
        ]
        geojson_out = {"type": "FeatureCollection", "features": features}

    vis_count = int(np.sum(visible))
    total_count = int(rows * cols)
    return {
        "visible_mask": visible.tolist(),
        "visible_count": vis_count,
        "total_count": total_count,
        "visible_fraction": round(vis_count / max(1, total_count), 4),
        "observer": {
            "lng": float(observer_lng),
            "lat": float(observer_lat),
            "row": obs_row,
            "col": obs_col,
            "elevation_m": round(obs_z, 3),
        },
        "geojson": geojson_out,
    }


__all__ = [
    "compute_viewshed",
    "estimate_cut_fill_volume",
    "measure_3d_distance",
    "solar_position",
]
