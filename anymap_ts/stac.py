"""STAC API search client and 4D Zarr dimension scrubber helpers."""

from __future__ import annotations

import json
import math
import urllib.request
from typing import Any

from ._http_security import (
    open_validated_url,
    read_response_bounded,
    validate_http_url_scheme,
)
from .utils import _FETCH_URL_VALIDATOR


def search_stac_catalog(
    catalog_url: str,
    bbox: list[float] | tuple[float, float, float, float] | None = None,
    collections: list[str] | None = None,
    datetime: str | None = None,
    query: dict[str, Any] | None = None,
    limit: int = 20,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Query a STAC API ``/search`` endpoint and return a normalized FeatureCollection.

    Args:
        catalog_url: Base STAC API URL (e.g. ``https://earth-search.aws.element84.com/v1``)
            or direct ``.../search`` endpoint URL.
        bbox: Optional ``[west, south, east, north]`` bounding box filter.
        collections: Optional list of STAC collection IDs.
        datetime: Optional RFC 3339 datetime or interval string (e.g. ``"2024-01-01/2024-12-31"``).
        query: Optional STAC query filter dictionary.
        limit: Maximum number of items to return (default 20).
        timeout: HTTP timeout in seconds.

    Returns:
        GeoJSON FeatureCollection of matched STAC items with ``stac_id``,
        ``collection``, ``datetime``, and ``assets`` metadata on each feature.
    """
    base = catalog_url.strip().rstrip("/")
    search_url = base if base.endswith("/search") else f"{base}/search"
    search_url = validate_http_url_scheme(search_url)

    body: dict[str, Any] = {"limit": max(1, int(limit))}
    if bbox is not None:
        if len(bbox) != 4:
            raise ValueError("bbox must contain 4 numbers: [west, south, east, north]")
        coords = [float(v) for v in bbox]
        if not all(math.isfinite(c) for c in coords):
            raise ValueError("bbox coordinates must be finite numbers")
        body["bbox"] = coords
    if collections:
        body["collections"] = list(collections)
    if datetime:
        body["datetime"] = str(datetime)
    if query:
        body["query"] = dict(query)

    req = urllib.request.Request(
        search_url,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/geo+json, application/json",
        },
        method="POST",
    )
    validator = _FETCH_URL_VALIDATOR.get()
    with open_validated_url(req, timeout=timeout, validator=validator) as resp:
        raw = json.loads(read_response_bounded(resp).decode("utf-8"))

    return normalize_stac_response(raw)


def normalize_stac_response(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize a STAC ItemCollection response into a lightweight GeoJSON FeatureCollection."""
    features: list[dict[str, Any]] = []
    for item in payload.get("features") or []:
        geom = item.get("geometry")
        if not isinstance(geom, dict):
            continue
        props = dict(item.get("properties") or {})
        assets = item.get("assets") or {}
        asset_hrefs = {
            k: v.get("href")
            for k, v in assets.items()
            if isinstance(v, dict) and isinstance(v.get("href"), str)
        }
        features.append(
            {
                "type": "Feature",
                "id": item.get("id"),
                "geometry": geom,
                "properties": {
                    **props,
                    "stac_id": item.get("id"),
                    "collection": item.get("collection"),
                    "asset_keys": sorted(asset_hrefs.keys()),
                    "assets": asset_hrefs,
                },
            }
        )
    return {"type": "FeatureCollection", "features": features}


def build_zarr_scrubber_config(
    layer_id: str,
    dimensions: dict[str, list[Any]],
    initial: dict[str, Any] | None = None,
    title: str = "Zarr Dimensions",
    position: str = "bottom-left",
) -> dict[str, Any]:
    """Validate and build configuration for the interactive 4D Zarr dimension scrubber."""
    if not dimensions:
        raise ValueError("dimensions must contain at least one named dimension axis")
    normalized_dims: list[dict[str, Any]] = []
    init_map = dict(initial or {})
    for name, values in dimensions.items():
        vals = list(values)
        if not vals:
            raise ValueError(f"Dimension {name!r} must have at least one value")
        current = init_map.get(name, vals[0])
        try:
            idx = vals.index(current)
        except ValueError:
            idx = 0
        normalized_dims.append(
            {
                "name": str(name),
                "values": vals,
                "index": idx,
            }
        )
    return {
        "layerId": layer_id,
        "dimensions": normalized_dims,
        "title": title,
        "position": position,
    }


__all__ = [
    "build_zarr_scrubber_config",
    "normalize_stac_response",
    "search_stac_catalog",
]
