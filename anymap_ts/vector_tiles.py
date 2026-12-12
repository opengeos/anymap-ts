"""Lightweight localhost spatial vector tile / bbox server for oversized local datasets.

Indexes local GeoJSON / GeoDataFrame layers by bounding box and serves
per-tile GeoJSON slices at ``/tiles/{layer_id}/{z}/{x}/{y}.geojson`` and
viewport bbox slices at ``/bbox/{layer_id}?bbox=west,south,east,north`` over
loopback HTTP (``127.0.0.1``) with strict Host header validation.
"""

from __future__ import annotations

import http.server
import json
import math
import socket
import socketserver
import threading
from typing import Any
from urllib.parse import parse_qs, urlsplit

_ALLOWED_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1", "[::1]"})


def _tile_to_bbox(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    """Convert Web Mercator tile ``(z, x, y)`` to ``(west, south, east, north)`` WGS84."""
    n = 2.0**z
    west = x / n * 360.0 - 180.0
    east = (x + 1) / n * 360.0 - 180.0
    north = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * y / n))))
    south = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * (y + 1) / n))))
    return (west, south, east, north)


def _coords_bbox(coords: Any) -> tuple[float, float, float, float] | None:
    """Compute ``(min_x, min_y, max_x, max_y)`` over nested GeoJSON coordinate arrays."""
    min_x = float("inf")
    min_y = float("inf")
    max_x = float("-inf")
    max_y = float("-inf")

    def _walk(node: Any) -> None:
        nonlocal min_x, min_y, max_x, max_y
        if isinstance(node, (list, tuple)) and node:
            if isinstance(node[0], (int, float)) and len(node) >= 2:
                fx, fy = float(node[0]), float(node[1])
                if fx < min_x:
                    min_x = fx
                if fy < min_y:
                    min_y = fy
                if fx > max_x:
                    max_x = fx
                if fy > max_y:
                    max_y = fy
            else:
                for child in node:
                    _walk(child)

    _walk(coords)
    if min_x == float("inf"):
        return None
    return (min_x, min_y, max_x, max_y)


class _SpatialLayerIndex:
    """In-memory bounding-box index for fast tile and viewport slicing."""

    def __init__(
        self, features: list[dict[str, Any]], max_features_per_tile: int = 5000
    ):
        self.max_features_per_tile = max(1, int(max_features_per_tile))
        self.items: list[tuple[tuple[float, float, float, float], dict[str, Any]]] = []
        min_x = float("inf")
        min_y = float("inf")
        max_x = float("-inf")
        max_y = float("-inf")
        for feat in features:
            geom = feat.get("geometry") or {}
            bbox = _coords_bbox(geom.get("coordinates"))
            if bbox is None:
                continue
            self.items.append((bbox, feat))
            min_x = min(min_x, bbox[0])
            min_y = min(min_y, bbox[1])
            max_x = max(max_x, bbox[2])
            max_y = max(max_y, bbox[3])
        self.bounds: list[float] | None = (
            [min_x, min_y, max_x, max_y] if self.items else None
        )

    def query_bbox(
        self,
        west: float,
        south: float,
        east: float,
        north: float,
        limit: int | None = None,
    ) -> dict[str, Any]:
        cap = self.max_features_per_tile if limit is None else max(1, int(limit))
        matched: list[dict[str, Any]] = []
        for (fx0, fy0, fx1, fy1), feat in self.items:
            if fx1 >= west and fx0 <= east and fy1 >= south and fy0 <= north:
                matched.append(feat)
                if len(matched) >= cap:
                    break
        return {"type": "FeatureCollection", "features": matched}


_registry_lock = threading.Lock()
_layers_registry: dict[str, _SpatialLayerIndex] = {}
_tile_server: socketserver.TCPServer | None = None
_tile_server_url: str | None = None


class _VectorTileHandler(http.server.BaseHTTPRequestHandler):
    """Serve indexed GeoJSON tiles and bbox queries over loopback HTTP."""

    def _check_host(self) -> bool:
        host_header = (self.headers.get("Host") or "").strip().lower()
        if host_header:
            if host_header.startswith("["):
                hostname = host_header.split("]", 1)[0] + "]"
            else:
                hostname = host_header.split(":", 1)[0]
            if hostname not in _ALLOWED_HOSTS:
                self.send_error(403, "Forbidden Host header")
                return False
        return True

    def _send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/geo+json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "public, max-age=60")
        self.end_headers()
        self.wfile.write(raw)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        if not self._check_host():
            return
        parsed = urlsplit(self.path)
        parts = [p for p in parsed.path.split("/") if p]

        # /tiles/{layer_id}/{z}/{x}/{y}.geojson
        if len(parts) == 5 and parts[0] == "tiles":
            layer_id = parts[1]
            try:
                z = int(parts[2])
                x = int(parts[3])
                y = int(parts[4].split(".", 1)[0])
            except ValueError:
                self.send_error(400, "Invalid tile coordinates")
                return
            with _registry_lock:
                index = _layers_registry.get(layer_id)
            if index is None:
                self.send_error(404, "Layer not found")
                return
            west, south, east, north = _tile_to_bbox(z, x, y)
            self._send_json(index.query_bbox(west, south, east, north))
            return

        # /bbox/{layer_id}?bbox=w,s,e,n&limit=5000
        if len(parts) == 2 and parts[0] == "bbox":
            layer_id = parts[1]
            with _registry_lock:
                index = _layers_registry.get(layer_id)
            if index is None:
                self.send_error(404, "Layer not found")
                return
            qs = parse_qs(parsed.query)
            bbox_raw = (qs.get("bbox") or [""])[0]
            limit_raw = (qs.get("limit") or [""])[0]
            limit = int(limit_raw) if limit_raw and limit_raw.isdigit() else None
            if bbox_raw:
                try:
                    w, s, e, n = (float(v) for v in bbox_raw.split(","))
                except ValueError:
                    self.send_error(400, "Invalid bbox parameter")
                    return
                self._send_json(index.query_bbox(w, s, e, n, limit=limit))
            else:
                self._send_json(
                    index.query_bbox(-180.0, -90.0, 180.0, 90.0, limit=limit)
                )
            return

        self.send_error(404, "Not found")

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


class _ThreadingVectorTileServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class _ThreadingVectorTileServerV6(_ThreadingVectorTileServer):
    address_family = socket.AF_INET6


def start_vector_tile_server(host: str = "127.0.0.1", port: int = 0) -> str:
    """Start (or return URL of) the loopback local vector tile server."""
    global _tile_server, _tile_server_url
    with _registry_lock:
        if _tile_server is not None and _tile_server_url is not None:
            return _tile_server_url
        srv_cls = (
            _ThreadingVectorTileServerV6 if ":" in host else _ThreadingVectorTileServer
        )
        server = srv_cls((host, port), _VectorTileHandler)
        bound_port = server.server_address[1]
        thread = threading.Thread(
            target=server.serve_forever,
            name="anymap-ts-vector-tile-server",
            daemon=True,
        )
        thread.start()
        _tile_server = server
        host_url = f"[{host}]" if ":" in host and not host.startswith("[") else host
        _tile_server_url = f"http://{host_url}:{bound_port}"
        return _tile_server_url


def stop_vector_tile_server() -> None:
    """Stop the local vector tile server and clear registered layers."""
    global _tile_server, _tile_server_url
    with _registry_lock:
        if _tile_server is not None:
            _tile_server.shutdown()
            _tile_server.server_close()
            _tile_server = None
            _tile_server_url = None
        _layers_registry.clear()


def register_local_vector_layer(
    layer_id: str,
    data: Any,
    max_features_per_tile: int = 5000,
    host: str = "127.0.0.1",
    port: int = 0,
) -> dict[str, Any]:
    """Index a local dataset and return its tile URL template, bbox URL, and bounds."""
    from .geoarrow import _normalize_to_features

    features = _normalize_to_features(data)
    index = _SpatialLayerIndex(features, max_features_per_tile=max_features_per_tile)
    base_url = start_vector_tile_server(host=host, port=port)
    with _registry_lock:
        _layers_registry[layer_id] = index
    return {
        "layer_id": layer_id,
        "feature_count": len(index.items),
        "bounds": index.bounds,
        "tile_url": f"{base_url}/tiles/{layer_id}/{{z}}/{{x}}/{{y}}.geojson",
        "bbox_url": f"{base_url}/bbox/{layer_id}",
    }


__all__ = [
    "register_local_vector_layer",
    "start_vector_tile_server",
    "stop_vector_tile_server",
]
