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


__all__ = [
    "estimate_cut_fill_volume",
    "measure_3d_distance",
    "solar_position",
]
