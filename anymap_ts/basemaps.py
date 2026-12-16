"""Basemap provider utilities."""

from __future__ import annotations

import os
import warnings
from urllib.parse import urlparse

import xyzservices.providers as xyz

# Built-in key-free providers not bundled in xyzservices
CUSTOM_BASEMAPS: dict[str, tuple[str, str]] = {
    "Esri.WorldDarkGrayBase": (
        "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}",
        "Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ",
    ),
    "Esri.WorldDarkGrayReference": (
        "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}",
        "Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ",
    ),
}

# Key-free fallbacks when CARTO raster basemaps are requested without CARTO_API_KEY
_CARTO_RASTER_FALLBACKS: dict[str, str] = {
    "CartoDB.DarkMatter": "Esri.WorldDarkGrayBase",
    "CartoDB.DarkMatterNoLabels": "Esri.WorldDarkGrayBase",
    "CartoDB.DarkMatterOnlyLabels": "Esri.WorldDarkGrayReference",
    "CartoDB.Positron": "Esri.WorldGrayCanvas",
    "CartoDB.PositronNoLabels": "Esri.WorldGrayCanvas",
    "CartoDB.Voyager": "Esri.WorldStreetMap",
    "CartoDB.VoyagerLabelsUnder": "Esri.WorldStreetMap",
    "CartoDB.VoyagerNoLabels": "Esri.WorldStreetMap",
}


def _is_carto_raster_url(url: str) -> bool:
    """Return True if ``url`` points to a CARTO raster tile endpoint."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return host.endswith("basemaps.cartocdn.com") and "/gl/" not in parsed.path


def _append_carto_api_key(url: str, api_key: str) -> str:
    """Append ``key=<api_key>`` to a CARTO raster tile URL if not already present."""
    if "key=" in url:
        return url
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}key={api_key}"


def get_basemap_url(name: str, *, api_key: str | None = None) -> tuple[str, str]:
    """Get tile URL and attribution for a named basemap.

    Args:
        name: Basemap provider name (e.g., "OpenStreetMap", "Esri.WorldTopoMap",
            "Esri.WorldDarkGrayBase", "CartoDB.Positron").
        api_key: Optional provider API key (for CARTO raster basemaps, also
            reads ``CARTO_API_KEY`` from the environment).

    Returns:
        Tuple of (tile_url, attribution)

    Raises:
        ValueError: If basemap name is not found
    """
    # Handle shortcuts
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"Unknown basemap: {name!r}")
    resolved_name = BASEMAP_SHORTCUTS.get(name, name)

    if resolved_name in CUSTOM_BASEMAPS:
        return CUSTOM_BASEMAPS[resolved_name]

    # Handle dot notation for nested providers
    parts = resolved_name.split(".")
    provider = xyz
    for part in parts:
        if not part or part.startswith("_"):
            raise ValueError(f"Unknown basemap: {resolved_name}")
        provider = getattr(provider, part, None)
        if provider is None:
            raise ValueError(f"Unknown basemap: {resolved_name}")

    build_url = getattr(provider, "build_url", None)
    if not callable(build_url):
        raise ValueError(
            f"Unknown basemap: {resolved_name!r} is a provider group, not a tile provider"
        )

    carto_key = (
        api_key if api_key is not None else os.environ.get("CARTO_API_KEY", "")
    ).strip()

    # Check CARTO raster basemaps before invoking xyzservices.build_url(),
    # since newer xyzservices releases emit their own warning inside build_url().
    if resolved_name in _CARTO_RASTER_FALLBACKS or resolved_name.startswith("CartoDB."):
        if not carto_key:
            fallback_name = _CARTO_RASTER_FALLBACKS.get(
                resolved_name,
                (
                    "Esri.WorldDarkGrayBase"
                    if "dark" in resolved_name.lower()
                    else "Esri.WorldGrayCanvas"
                ),
            )
            warnings.warn(
                f"CARTO raster basemap {resolved_name!r} now requires a CARTO API key "
                f"(https://carto.com/basemaps/apikey). Set the CARTO_API_KEY environment "
                f"variable to use CARTO raster tiles; falling back to {fallback_name!r}.",
                UserWarning,
                stacklevel=2,
            )
            return get_basemap_url(fallback_name)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            url = build_url()
    else:
        url = build_url()
    attribution = provider.get("attribution", "")

    if _is_carto_raster_url(url):
        if carto_key:
            url = _append_carto_api_key(url, carto_key)
        else:
            fallback_name = _CARTO_RASTER_FALLBACKS.get(
                resolved_name,
                (
                    "Esri.WorldDarkGrayBase"
                    if "dark" in resolved_name.lower()
                    else "Esri.WorldGrayCanvas"
                ),
            )
            warnings.warn(
                f"CARTO raster basemap {resolved_name!r} now requires a CARTO API key "
                f"(https://carto.com/basemaps/apikey). Set the CARTO_API_KEY environment "
                f"variable to use CARTO raster tiles; falling back to {fallback_name!r}.",
                UserWarning,
                stacklevel=2,
            )
            return get_basemap_url(fallback_name)

    return url, attribution


def get_basemap_names() -> list:
    """Get list of available basemap names.

    Returns:
        List of basemap provider names
    """
    names = list(xyz.flatten().keys())
    for custom in CUSTOM_BASEMAPS:
        if custom not in names:
            names.append(custom)
    return names


# Common basemap shortcuts
BASEMAP_SHORTCUTS: dict[str, str] = {
    "OpenStreetMap": "OpenStreetMap.Mapnik",
    "OSM": "OpenStreetMap.Mapnik",
    "CartoDB.Positron": "CartoDB.Positron",
    "CartoDB.DarkMatter": "CartoDB.DarkMatter",
    "Positron": "CartoDB.Positron",
    "DarkMatter": "CartoDB.DarkMatter",
    "DarkGray": "Esri.WorldDarkGrayBase",
    "LightGray": "Esri.WorldGrayCanvas",
    "Stamen.Terrain": "Stadia.StamenTerrain",
    "Stamen.Toner": "Stadia.StamenToner",
    "Stamen.Watercolor": "Stadia.StamenWatercolor",
    "Esri.WorldImagery": "Esri.WorldImagery",
    "Esri.WorldStreetMap": "Esri.WorldStreetMap",
    "Esri.WorldTopoMap": "Esri.WorldTopoMap",
    "Esri.WorldGrayCanvas": "Esri.WorldGrayCanvas",
    "Esri.WorldDarkGrayBase": "Esri.WorldDarkGrayBase",
    "Esri.WorldDarkGrayReference": "Esri.WorldDarkGrayReference",
    "Satellite": "Esri.WorldImagery",
    "Topo": "Esri.WorldTopoMap",
    "Streets": "Esri.WorldStreetMap",
}


# Default styles for MapLibre
MAPLIBRE_STYLES: dict[str, str] = {
    "demo": "https://demotiles.maplibre.org/style.json",
    "positron": "https://basemaps.cartocdn.com/gl/positron-gl-style/style.json",
    "dark-matter": "https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json",
    "voyager": "https://basemaps.cartocdn.com/gl/voyager-gl-style/style.json",
}


def get_maplibre_style(name: str) -> str:
    """Get MapLibre style URL by name.

    Args:
        name: Style name (e.g., "positron", "dark-matter")

    Returns:
        Style URL

    Raises:
        ValueError: If style name is not found
    """
    name_lower = name.lower().replace("_", "-")
    if name_lower in MAPLIBRE_STYLES:
        return MAPLIBRE_STYLES[name_lower]
    # Assume it's already a URL
    if name.startswith(("http://", "https://")):
        return name
    raise ValueError(f"Unknown MapLibre style: {name}")
