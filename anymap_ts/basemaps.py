"""Basemap provider utilities."""

from __future__ import annotations

import xyzservices.providers as xyz


def get_basemap_url(name: str) -> tuple[str, str]:
    """Get tile URL and attribution for a named basemap.

    Args:
        name: Basemap provider name (e.g., "OpenStreetMap", "CartoDB.Positron")

    Returns:
        Tuple of (tile_url, attribution)

    Raises:
        ValueError: If basemap name is not found
    """
    # Handle shortcuts
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"Unknown basemap: {name!r}")
    if name in BASEMAP_SHORTCUTS:
        name = BASEMAP_SHORTCUTS[name]

    # Handle dot notation for nested providers
    parts = name.split(".")
    provider = xyz
    for part in parts:
        if not part or part.startswith("_"):
            raise ValueError(f"Unknown basemap: {name}")
        provider = getattr(provider, part, None)
        if provider is None:
            raise ValueError(f"Unknown basemap: {name}")

    build_url = getattr(provider, "build_url", None)
    if not callable(build_url):
        raise ValueError(
            f"Unknown basemap: {name!r} is a provider group, not a tile provider"
        )

    url = build_url()
    attribution = provider.get("attribution", "")

    return url, attribution


def get_basemap_names() -> list:
    """Get list of available basemap names.

    Returns:
        List of basemap provider names
    """
    return list(xyz.flatten().keys())


# Common basemap shortcuts
BASEMAP_SHORTCUTS: dict[str, str] = {
    "OpenStreetMap": "OpenStreetMap.Mapnik",
    "OSM": "OpenStreetMap.Mapnik",
    "CartoDB.Positron": "CartoDB.Positron",
    "CartoDB.DarkMatter": "CartoDB.DarkMatter",
    "Positron": "CartoDB.Positron",
    "DarkMatter": "CartoDB.DarkMatter",
    "Stamen.Terrain": "Stadia.StamenTerrain",
    "Stamen.Toner": "Stadia.StamenToner",
    "Stamen.Watercolor": "Stadia.StamenWatercolor",
    "Esri.WorldImagery": "Esri.WorldImagery",
    "Esri.WorldStreetMap": "Esri.WorldStreetMap",
    "Esri.WorldTopoMap": "Esri.WorldTopoMap",
    "Satellite": "Esri.WorldImagery",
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
