"""Basemap provider utilities."""

from __future__ import annotations

import os
import warnings
from urllib.parse import parse_qs, quote, urlparse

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
    "Esri.WorldLightGrayReference": (
        "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}",
        "Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ",
    ),
}

# Native maximum tile zoom for built-in custom providers
CUSTOM_BASEMAP_MAX_ZOOMS: dict[str, int] = {
    "Esri.WorldDarkGrayBase": 16,
    "Esri.WorldDarkGrayReference": 16,
    "Esri.WorldLightGrayReference": 16,
}

# Key-free fallbacks when CARTO raster basemaps are requested without CARTO_API_KEY
_CARTO_RASTER_FALLBACKS: dict[str, str] = {
    "CartoDB.DarkMatter": "Esri.WorldDarkGrayBase",
    "CartoDB.DarkMatterNoLabels": "Esri.WorldDarkGrayBase",
    "CartoDB.DarkMatterOnlyLabels": "Esri.WorldDarkGrayReference",
    "CartoDB.Positron": "Esri.WorldGrayCanvas",
    "CartoDB.PositronNoLabels": "Esri.WorldGrayCanvas",
    "CartoDB.PositronOnlyLabels": "Esri.WorldLightGrayReference",
    "CartoDB.Voyager": "Esri.WorldStreetMap",
    "CartoDB.VoyagerLabelsUnder": "Esri.WorldStreetMap",
    "CartoDB.VoyagerNoLabels": "Esri.WorldStreetMap",
    "CartoDB.VoyagerOnlyLabels": "Esri.WorldLightGrayReference",
}


def _carto_fallback_name(resolved_name: str) -> str:
    """Choose the matching key-free Esri fallback for a CARTO raster basemap."""
    if resolved_name in _CARTO_RASTER_FALLBACKS:
        return _CARTO_RASTER_FALLBACKS[resolved_name]
    lower = resolved_name.lower()
    if "onlylabels" in lower:
        return (
            "Esri.WorldDarkGrayReference"
            if "dark" in lower
            else "Esri.WorldLightGrayReference"
        )
    if "dark" in lower:
        return "Esri.WorldDarkGrayBase"
    return "Esri.WorldGrayCanvas"


def _warn_and_resolve_carto_fallback(resolved_name: str) -> tuple[str, str]:
    """Warn once and return the key-free Esri fallback URL and attribution."""
    fallback_name = _carto_fallback_name(resolved_name)
    warnings.warn(
        f"CARTO raster basemap {resolved_name!r} now requires a CARTO API key "
        f"(https://carto.com/basemaps/apikey). Set the CARTO_API_KEY environment "
        f"variable to use CARTO raster tiles; falling back to {fallback_name!r}.",
        UserWarning,
        stacklevel=3,
    )
    return get_basemap_url(fallback_name)


def _lookup_xyz_provider(resolved_name: str):
    """Look up a tile provider in ``xyzservices.providers`` by dotted name."""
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
    return provider


def _is_carto_raster_url(url: str) -> bool:
    """Return True if ``url`` points to a CARTO raster tile endpoint."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return host.endswith("basemaps.cartocdn.com") and "/gl/" not in parsed.path


def _append_carto_api_key(url: str, api_key: str) -> str:
    """Append ``key=<api_key>`` to a CARTO raster tile URL if not already present."""
    query_params = parse_qs(urlparse(url).query, keep_blank_values=True)
    if any(k.lower() == "key" for k in query_params):
        return url
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}key={quote(api_key, safe='')}"


def get_basemap_max_zoom(name: str, *, api_key: str | None = None) -> int | None:
    """Return the native maximum tile zoom level for a named basemap, if known.

    Args:
        name: Basemap provider name or shortcut.
        api_key: Optional CARTO API key (also reads ``CARTO_API_KEY``).

    Returns:
        Native maximum zoom level, or ``None`` if not specified or unknown.
    """
    if not isinstance(name, str) or not name.strip():
        return None
    resolved_name = BASEMAP_SHORTCUTS.get(name, name)
    if resolved_name in CUSTOM_BASEMAP_MAX_ZOOMS:
        return CUSTOM_BASEMAP_MAX_ZOOMS[resolved_name]
    if resolved_name in _CARTO_RASTER_FALLBACKS or resolved_name.startswith("CartoDB."):
        carto_key = (
            api_key if api_key is not None else os.environ.get("CARTO_API_KEY", "")
        ).strip()
        if not carto_key:
            try:
                _lookup_xyz_provider(resolved_name)
            except ValueError:
                return None
            return get_basemap_max_zoom(_carto_fallback_name(resolved_name))
    try:
        provider = _lookup_xyz_provider(resolved_name)
    except ValueError:
        return None
    max_zoom = provider.get("max_zoom")
    return int(max_zoom) if isinstance(max_zoom, (int, float)) else None


def get_basemap_url(name: str, *, api_key: str | None = None) -> tuple[str, str]:
    """Get tile URL and attribution for a named basemap.

    Args:
        name: Basemap provider name (e.g., "OpenStreetMap", "Esri.WorldTopoMap",
            "Esri.WorldDarkGrayBase", "CartoDB.Positron").
        api_key: Optional provider API key (for CARTO raster basemaps, also
            reads ``CARTO_API_KEY`` from the environment).

    Security note:
        When ``CARTO_API_KEY`` (or ``api_key``) is supplied, the key is appended
        to the returned tile URL and passed to frontend widget calls, which are
        stored in synced ipywidgets state during live sessions. HTML and dict
        exports redact ``key=`` query parameters automatically, but clear
        notebook widget state/outputs before committing ``.ipynb`` files.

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

    provider = _lookup_xyz_provider(resolved_name)

    carto_key = (
        api_key if api_key is not None else os.environ.get("CARTO_API_KEY", "")
    ).strip()

    # Check CARTO raster basemaps before invoking xyzservices.build_url(),
    # since newer xyzservices releases emit their own warning inside build_url().
    if resolved_name in _CARTO_RASTER_FALLBACKS or resolved_name.startswith("CartoDB."):
        if not carto_key:
            return _warn_and_resolve_carto_fallback(resolved_name)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            url = provider.build_url()
    else:
        url = provider.build_url()
    attribution = provider.get("attribution", "")

    if _is_carto_raster_url(url):
        if carto_key:
            url = _append_carto_api_key(url, carto_key)
        else:
            return _warn_and_resolve_carto_fallback(resolved_name)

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
    "Esri.WorldLightGrayReference": "Esri.WorldLightGrayReference",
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
