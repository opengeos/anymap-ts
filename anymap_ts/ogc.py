"""Enterprise & OGC API geospatial protocol helpers (OGC API Features/Tiles, WFS, ArcGIS, OSM Overpass, Overture Maps)."""

from __future__ import annotations

import json
import math
from typing import Any
from urllib.parse import quote, urlencode
from urllib.request import Request

from ._http_security import (
    open_validated_url,
    read_response_bounded,
    validate_http_url_scheme,
)
from .handles import LayerHandle
from .utils import _FETCH_URL_VALIDATOR


def _http_get_json(url: str, timeout: int = 30) -> dict[str, Any]:
    safe_url = validate_http_url_scheme(url)
    req = Request(
        safe_url, headers={"User-Agent": "anymap-ts", "Accept": "application/json"}
    )
    validator = _FETCH_URL_VALIDATOR.get()
    with open_validated_url(req, timeout=timeout, validator=validator) as resp:
        data: dict[str, Any] = json.loads(read_response_bounded(resp).decode("utf-8"))
        return data


def build_ogc_features_url(
    base_url: str,
    collection: str,
    bbox: list[float] | None = None,
    limit: int = 100,
    filter_cql: str | None = None,
) -> str:
    """Build an OGC API - Features items query URL."""
    base = base_url.rstrip("/")
    params: dict[str, Any] = {"f": "json", "limit": int(limit)}
    if bbox:
        params["bbox"] = ",".join(str(v) for v in bbox)
    if filter_cql:
        params["filter"] = filter_cql
    safe_col = quote(str(collection), safe="")
    return f"{base}/collections/{safe_col}/items?{urlencode(params)}"


def fetch_ogc_features(
    base_url: str,
    collection: str,
    bbox: list[float] | None = None,
    limit: int = 100,
    filter_cql: str | None = None,
) -> dict[str, Any]:
    """Fetch a GeoJSON FeatureCollection from an OGC API - Features server."""
    url = build_ogc_features_url(
        base_url, collection, bbox=bbox, limit=limit, filter_cql=filter_cql
    )
    return _http_get_json(url)


def ogc_tiles_url(
    base_url: str,
    collection: str,
    tile_matrix_set: str = "WebMercatorQuad",
    tile_format: str = "png",
) -> str:
    """Build an XYZ tile template URL for an OGC API - Tiles server."""
    base = base_url.rstrip("/")
    safe_col = quote(str(collection), safe="")
    safe_tms = quote(str(tile_matrix_set), safe="")
    safe_fmt = quote(str(tile_format), safe="")
    return (
        f"{base}/collections/{safe_col}/tiles/{safe_tms}/{{z}}/{{y}}/{{x}}?f={safe_fmt}"
    )


def build_wfs_url(
    url: str,
    type_name: str,
    bbox: list[float] | None = None,
    max_features: int = 500,
    version: str = "2.0.0",
) -> str:
    """Build a WFS GetFeature GeoJSON request URL."""
    params: dict[str, Any] = {
        "service": "WFS",
        "version": version,
        "request": "GetFeature",
        "typeNames" if version.startswith("2") else "typeName": type_name,
        "outputFormat": "application/json",
        "srsName": "EPSG:4326",
        "count" if version.startswith("2") else "maxFeatures": int(max_features),
    }
    if bbox:
        params["bbox"] = ",".join(str(v) for v in bbox) + ",EPSG:4326"
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}{urlencode(params)}"


def fetch_wfs_features(
    url: str,
    type_name: str,
    bbox: list[float] | None = None,
    max_features: int = 500,
    version: str = "2.0.0",
) -> dict[str, Any]:
    """Fetch GeoJSON features from an OGC WFS endpoint."""
    return _http_get_json(
        build_wfs_url(
            url, type_name, bbox=bbox, max_features=max_features, version=version
        )
    )


def arcgis_tile_url(service_url: str) -> str:
    """Return an XYZ tile URL template for an ArcGIS MapServer or ImageServer."""
    base = service_url.rstrip("/")
    return f"{base}/tile/{{z}}/{{y}}/{{x}}"


def build_arcgis_query_url(
    service_url: str,
    where: str = "1=1",
    bbox: list[float] | None = None,
    out_fields: str = "*",
    result_record_count: int = 1000,
) -> str:
    """Build an ArcGIS FeatureServer/MapServer GeoJSON query URL."""
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    parts = urlsplit(service_url)
    existing_params = parse_qsl(parts.query, keep_blank_values=True)
    params: list[tuple[str, str]] = list(existing_params)
    query_updates: dict[str, Any] = {
        "where": where,
        "outFields": out_fields,
        "f": "geojson",
        "outSR": "4326",
        "resultRecordCount": int(result_record_count),
    }
    if bbox:
        query_updates["geometry"] = ",".join(str(v) for v in bbox)
        query_updates["geometryType"] = "esriGeometryEnvelope"
        query_updates["inSR"] = "4326"
        query_updates["spatialRel"] = "esriSpatialRelIntersects"
    for k, v in query_updates.items():
        params.append((k, str(v)))
    new_path = f"{parts.path.rstrip('/')}/query"
    return urlunsplit((parts.scheme, parts.netloc, new_path, urlencode(params), ""))


def fetch_arcgis_features(
    service_url: str,
    where: str = "1=1",
    bbox: list[float] | None = None,
    out_fields: str = "*",
    result_record_count: int = 1000,
) -> dict[str, Any]:
    """Fetch GeoJSON features from an ArcGIS REST FeatureServer layer."""
    return _http_get_json(
        build_arcgis_query_url(
            service_url,
            where=where,
            bbox=bbox,
            out_fields=out_fields,
            result_record_count=result_record_count,
        )
    )


def _escape_overpass_str(val: str) -> str:
    """Escape backslashes and double quotes for Overpass QL string literals."""
    return str(val).replace("\\", "\\\\").replace('"', '\\"')


def build_overpass_query(
    tags: dict[str, str | bool],
    bbox: list[float],
    timeout: int = 25,
) -> str:
    """Build an Overpass QL query for ``bbox = [west, south, east, north]``."""
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        raise ValueError("bbox must contain 4 numbers: [west, south, east, north]")
    coords: list[float] = []
    for coord in bbox:
        if isinstance(coord, bool):
            raise ValueError(f"Invalid bbox coordinate: {coord!r}")
        fval = float(coord)
        if not math.isfinite(fval):
            raise ValueError(f"bbox coordinates must be finite numbers, got {coord!r}")
        coords.append(fval)
    west, south, east, north = coords
    tag_clauses = ""
    for k, v in tags.items():
        safe_k = _escape_overpass_str(k)
        if v is True:
            tag_clauses += f'["{safe_k}"]'
        else:
            safe_v = _escape_overpass_str(str(v))
            tag_clauses += f'["{safe_k}"="{safe_v}"]'
    return (
        f"[out:json][timeout:{int(timeout)}];"
        f"(node{tag_clauses}({south},{west},{north},{east});"
        f"way{tag_clauses}({south},{west},{north},{east}););"
        f"out center;"
    )


def overpass_json_to_geojson(payload: dict[str, Any]) -> dict[str, Any]:
    """Convert an Overpass API JSON response into a GeoJSON FeatureCollection."""
    features: list[dict[str, Any]] = []
    for elem in payload.get("elements", []):
        tags = elem.get("tags") or {}
        if elem.get("type") == "node" and "lon" in elem and "lat" in elem:
            geom = {"type": "Point", "coordinates": [elem["lon"], elem["lat"]]}
        elif "center" in elem:
            geom = {
                "type": "Point",
                "coordinates": [elem["center"]["lon"], elem["center"]["lat"]],
            }
        else:
            continue
        features.append(
            {
                "type": "Feature",
                "id": elem.get("id"),
                "geometry": geom,
                "properties": {
                    "osm_type": elem.get("type"),
                    "osm_id": elem.get("id"),
                    **tags,
                },
            }
        )
    return {"type": "FeatureCollection", "features": features}


def fetch_osm_overpass(
    tags: dict[str, str | bool],
    bbox: list[float],
    endpoint: str = "https://overpass-api.de/api/interpreter",
    timeout: int = 25,
) -> dict[str, Any]:
    """Query OpenStreetMap Overpass API and return a GeoJSON FeatureCollection."""
    from urllib.parse import parse_qsl, urlsplit, urlunsplit

    ql = build_overpass_query(tags, bbox, timeout=timeout)
    parts = urlsplit(endpoint)
    params = parse_qsl(parts.query, keep_blank_values=True)
    params.append(("data", ql))
    url = urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(params), parts.fragment)
    )
    return overpass_json_to_geojson(_http_get_json(url, timeout=timeout + 5))


def overture_maps_pmtiles_url(
    theme: str = "buildings",
    release: str = "2026-01-21.0",
) -> str:
    """Return the public Overture Maps PMTiles URL for a theme."""
    return f"https://tiles.overturemaps.org/{release}/{theme}.pmtiles"


class OGCMixin:
    """Mixin adding OGC API, WFS, ArcGIS REST, Overpass, and Overture Maps loaders."""

    def add_ogc_features(
        self,
        base_url: str,
        collection: str,
        name: str | None = None,
        bbox: list[float] | None = None,
        limit: int = 100,
        filter_cql: str | None = None,
        **kwargs: Any,
    ) -> LayerHandle:
        """Fetch and add an OGC API - Features collection."""
        layer_id: str = name or self._next_id(f"ogc-{collection}")  # type: ignore[attr-defined]
        fc = fetch_ogc_features(
            base_url, collection, bbox=bbox, limit=limit, filter_cql=filter_cql
        )
        self.add_geojson(fc, name=layer_id, **kwargs)  # type: ignore[attr-defined]
        return LayerHandle(self, layer_id)  # type: ignore[arg-type]

    def add_ogc_tiles(
        self,
        base_url: str,
        collection: str,
        name: str | None = None,
        tile_matrix_set: str = "WebMercatorQuad",
        tile_format: str = "png",
        **kwargs: Any,
    ) -> LayerHandle:
        """Add an OGC API - Tiles XYZ tile layer."""
        layer_id: str = name or self._next_id(f"ogc-tiles-{collection}")  # type: ignore[attr-defined]
        url = ogc_tiles_url(base_url, collection, tile_matrix_set, tile_format)
        self.add_tile_layer(url, name=layer_id, **kwargs)  # type: ignore[attr-defined]
        return LayerHandle(self, layer_id)  # type: ignore[arg-type]

    def add_wfs_layer(
        self,
        url: str,
        type_name: str,
        name: str | None = None,
        bbox: list[float] | None = None,
        max_features: int = 500,
        version: str = "2.0.0",
        **kwargs: Any,
    ) -> LayerHandle:
        """Fetch and add an OGC WFS vector layer."""
        layer_id: str = name or self._next_id("wfs")  # type: ignore[attr-defined]
        fc = fetch_wfs_features(
            url, type_name, bbox=bbox, max_features=max_features, version=version
        )
        self.add_geojson(fc, name=layer_id, **kwargs)  # type: ignore[attr-defined]
        return LayerHandle(self, layer_id)  # type: ignore[arg-type]

    def add_arcgis_layer(
        self,
        service_url: str,
        name: str | None = None,
        where: str = "1=1",
        bbox: list[float] | None = None,
        mode: str = "auto",
        **kwargs: Any,
    ) -> LayerHandle:
        """Add an ArcGIS REST FeatureServer, MapServer, or ImageServer layer."""
        layer_id: str = name or self._next_id("arcgis")  # type: ignore[attr-defined]
        lower = service_url.lower()
        use_tiles = mode == "tiles" or (
            mode == "auto"
            and ("/mapserver" in lower or "/imageserver" in lower)
            and not lower.rstrip("/").split("/")[-1].isdigit()
        )
        if use_tiles:
            url = arcgis_tile_url(service_url)
            self.add_tile_layer(url, name=layer_id, **kwargs)  # type: ignore[attr-defined]
        else:
            fc = fetch_arcgis_features(service_url, where=where, bbox=bbox)
            self.add_geojson(fc, name=layer_id, **kwargs)  # type: ignore[attr-defined]
        return LayerHandle(self, layer_id)  # type: ignore[arg-type]

    def add_osm_overpass(
        self,
        tags: dict[str, str | bool],
        bbox: list[float],
        name: str | None = None,
        **kwargs: Any,
    ) -> LayerHandle:
        """Query OpenStreetMap via Overpass API and add matching features."""
        layer_id: str = name or self._next_id("osm")  # type: ignore[attr-defined]
        fc = fetch_osm_overpass(tags, bbox)
        self.add_geojson(fc, name=layer_id, **kwargs)  # type: ignore[attr-defined]
        return LayerHandle(self, layer_id)  # type: ignore[arg-type]

    def add_overture_layer(
        self,
        theme: str = "buildings",
        release: str = "2026-01-21.0",
        name: str | None = None,
        **kwargs: Any,
    ) -> LayerHandle:
        """Add an Overture Maps PMTiles vector layer (on GL backends)."""
        layer_id: str = name or self._next_id(f"overture-{theme}")  # type: ignore[attr-defined]
        url = overture_maps_pmtiles_url(theme=theme, release=release)
        if hasattr(self, "add_pmtiles_layer"):
            self.add_pmtiles_layer(url, layer_id=layer_id, **kwargs)  # type: ignore[attr-defined]
        else:
            self.call_js_method("addPMTilesLayer", url=url, id=layer_id, **kwargs)  # type: ignore[attr-defined]
        return LayerHandle(self, layer_id)  # type: ignore[arg-type]


__all__ = [
    "OGCMixin",
    "arcgis_tile_url",
    "build_arcgis_query_url",
    "build_ogc_features_url",
    "build_overpass_query",
    "build_wfs_url",
    "fetch_arcgis_features",
    "fetch_ogc_features",
    "fetch_osm_overpass",
    "fetch_wfs_features",
    "ogc_tiles_url",
    "overpass_json_to_geojson",
    "overture_maps_pmtiles_url",
]
