"""Lightweight localhost spatial vector tile / bbox server for oversized local datasets.

Indexes local GeoJSON / GeoDataFrame layers by bounding box and serves
per-tile GeoJSON slices at ``/{token}/tiles/{layer_id}/{z}/{x}/{y}.geojson`` and
viewport bbox slices at ``/{token}/bbox/{layer_id}?bbox=west,south,east,north`` over
loopback-only HTTP (``127.0.0.1`` / ``::1``) with per-session random URL token,
strict Host validation, and loopback-only Origin checks.
"""

from __future__ import annotations

import hmac
import http.server
import json
import math
import secrets
import socket
import socketserver
import threading
import warnings
import weakref
from collections import OrderedDict
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlsplit

from ._http_security import (
    LOOPBACK_HOSTS,
    is_loopback_host,
    validate_loopback_host_header,
    validate_loopback_origin,
)

_ALLOWED_HOSTS: frozenset[str] = LOOPBACK_HOSTS
_MAX_ZOOM = 30
_DEFAULT_TILE_CACHE_SIZE = 256
_DEFAULT_TILE_CACHE_MAX_BYTES = 32 * 1024 * 1024
_MAX_REGISTERED_LAYERS = 128


def _is_loopback_host(host: str) -> bool:
    return is_loopback_host(host)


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
                if math.isfinite(fx) and math.isfinite(fy):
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


def _geometry_bbox(geom: dict[str, Any]) -> tuple[float, float, float, float] | None:
    """Compute bounding box for any GeoJSON geometry including GeometryCollection."""
    if geom.get("type") == "GeometryCollection":
        boxes = [
            b
            for child in (geom.get("geometries") or [])
            if isinstance(child, dict)
            for b in (_geometry_bbox(child),)
            if b is not None
        ]
        if not boxes:
            return None
        return (
            min(b[0] for b in boxes),
            min(b[1] for b in boxes),
            max(b[2] for b in boxes),
            max(b[3] for b in boxes),
        )
    return _coords_bbox(geom.get("coordinates"))


def _sanitize_json_value(val: Any) -> Any:
    """Recursively replace non-finite floats with None and tuples with lists for strict JSON."""
    if isinstance(val, float):
        return val if math.isfinite(val) else None
    if isinstance(val, dict):
        return {k: _sanitize_json_value(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_sanitize_json_value(v) for v in val]
    if isinstance(val, tuple):
        return [_sanitize_json_value(v) for v in val]
    return val


class _SpatialLayerIndex:
    """In-memory uniform spatial grid + bounding-box index for fast tile and viewport slicing."""

    _GRID_DEG: float = 1.0

    def __init__(
        self,
        features: list[dict[str, Any]],
        max_features_per_tile: int = 5000,
        tile_cache_size: int = _DEFAULT_TILE_CACHE_SIZE,
        clip_to_tile: bool = True,
        simplify: bool = True,
        max_tile_cache_bytes: int = _DEFAULT_TILE_CACHE_MAX_BYTES,
    ):
        self.max_features_per_tile = max(1, int(max_features_per_tile))
        self.tile_cache_size = max(0, int(tile_cache_size))
        self.max_tile_cache_bytes = max(0, int(max_tile_cache_bytes))
        self.clip_to_tile = bool(clip_to_tile)
        self.simplify = bool(simplify)
        self.items: list[tuple[tuple[float, float, float, float], dict[str, Any]]] = []
        self._grid: dict[tuple[int, int], list[int]] = {}
        self._cache_lock = threading.Lock()
        self._tile_cache: OrderedDict[tuple[int, int, int], bytes] = OrderedDict()
        self._tile_cache_bytes: int = 0
        self.tile_cache_hits: int = 0
        self.tile_cache_misses: int = 0

        min_x = float("inf")
        min_y = float("inf")
        max_x = float("-inf")
        max_y = float("-inf")
        for feat in features:
            geom = feat.get("geometry")
            if not isinstance(geom, dict):
                continue
            bbox = _geometry_bbox(geom)
            if bbox is None:
                continue
            # Sanitize once at index time so GET requests do not re-walk every feature
            safe_feat = _sanitize_json_value(feat)
            idx = len(self.items)
            self.items.append((bbox, safe_feat))
            min_x = min(min_x, bbox[0])
            min_y = min(min_y, bbox[1])
            max_x = max(max_x, bbox[2])
            max_y = max(max_y, bbox[3])
            gx0 = math.floor(bbox[0] / self._GRID_DEG)
            gx1 = math.floor(bbox[2] / self._GRID_DEG)
            gy0 = math.floor(bbox[1] / self._GRID_DEG)
            gy1 = math.floor(bbox[3] / self._GRID_DEG)
            # Cap cell fanout for huge global geometries
            if (gx1 - gx0 + 1) * (gy1 - gy0 + 1) <= 256:
                for gx in range(gx0, gx1 + 1):
                    for gy in range(gy0, gy1 + 1):
                        self._grid.setdefault((gx, gy), []).append(idx)
            else:
                self._grid.setdefault((999999, 999999), []).append(idx)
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
        cap = (
            self.max_features_per_tile
            if limit is None
            else min(self.max_features_per_tile, max(1, int(limit)))
        )
        matched: list[dict[str, Any]] = []
        matched_ids: set[int] = set()
        spans = [(west, 180.0), (-180.0, east)] if west > east else [(west, east)]
        gy0 = math.floor(south / self._GRID_DEG)
        gy1 = math.floor(north / self._GRID_DEG)
        for span_w, span_e in spans:
            if len(matched) >= cap:
                break
            gx0 = math.floor(span_w / self._GRID_DEG)
            gx1 = math.floor(span_e / self._GRID_DEG)
            if (gx1 - gx0 + 1) * (gy1 - gy0 + 1) <= 512:
                seen: set[int] = set()
                candidates: list[int] = []
                for gx in range(gx0, gx1 + 1):
                    for gy in range(gy0, gy1 + 1):
                        for idx in self._grid.get((gx, gy), ()):
                            if idx not in seen:
                                seen.add(idx)
                                candidates.append(idx)
                for idx in self._grid.get((999999, 999999), ()):
                    if idx not in seen:
                        seen.add(idx)
                        candidates.append(idx)
                for idx in candidates:
                    if idx in matched_ids:
                        continue
                    (fx0, fy0, fx1, fy1), feat = self.items[idx]
                    if (
                        fx1 >= span_w
                        and fx0 <= span_e
                        and fy1 >= south
                        and fy0 <= north
                    ):
                        matched_ids.add(idx)
                        matched.append(feat)
                        if len(matched) >= cap:
                            break
            else:
                for idx, ((fx0, fy0, fx1, fy1), feat) in enumerate(self.items):
                    if idx in matched_ids:
                        continue
                    if (
                        fx1 >= span_w
                        and fx0 <= span_e
                        and fy1 >= south
                        and fy0 <= north
                    ):
                        matched_ids.add(idx)
                        matched.append(feat)
                        if len(matched) >= cap:
                            break
        return {"type": "FeatureCollection", "features": matched}

    def query_tile(
        self,
        z: int,
        x: int,
        y: int,
        *,
        clip_to_tile: bool | None = None,
        simplify: bool | None = None,
    ) -> dict[str, Any]:
        """Query features for Web Mercator tile ``(z, x, y)`` with optional clipping/simplification."""
        west, south, east, north = _tile_to_bbox(z, x, y)
        fc = self.query_bbox(west, south, east, north)
        do_clip = self.clip_to_tile if clip_to_tile is None else bool(clip_to_tile)
        do_simplify = self.simplify if simplify is None else bool(simplify)
        feats = fc.get("features") or []
        if not feats or (not do_clip and not do_simplify):
            return fc

        try:
            from shapely.geometry import (
                GeometryCollection,
                MultiLineString,
                MultiPolygon,
            )
            from shapely.geometry import box as shapely_box
            from shapely.geometry import mapping as shapely_mapping
            from shapely.geometry import shape as shapely_shape
        except ImportError:
            return fc

        dx = east - west
        dy = north - south
        buf_x = dx * 0.05
        buf_y = dy * 0.05
        clip_box = shapely_box(west - buf_x, south - buf_y, east + buf_x, north + buf_y)
        # Zoom-dependent simplification tolerance (~1 tile pixel on a 512 px tile, disabled at very high zooms)
        tol = (dx / 512.0) if (do_simplify and z < 16) else 0.0

        processed: list[dict[str, Any]] = []
        for feat in feats:
            geom = feat.get("geometry")
            if not isinstance(geom, dict):
                processed.append(feat)
                continue
            gtype = geom.get("type")
            if gtype in ("Point", "MultiPoint"):
                processed.append(feat)
                continue
            try:
                shp = shapely_shape(geom)
                if do_clip:
                    if not shp.is_valid:
                        shp = shp.buffer(0)
                    shp = shp.intersection(clip_box)
                    if shp.is_empty:
                        continue
                    if isinstance(shp, GeometryCollection):
                        if gtype in ("Polygon", "MultiPolygon"):
                            parts = [
                                g
                                for g in shp.geoms
                                if g.geom_type in ("Polygon", "MultiPolygon")
                                and not g.is_empty
                            ]
                            if not parts:
                                continue
                            flat_polys = []
                            for part in parts:
                                if part.geom_type == "Polygon":
                                    flat_polys.append(part)
                                else:
                                    flat_polys.extend(part.geoms)
                            shp = (
                                flat_polys[0]
                                if len(flat_polys) == 1
                                else MultiPolygon(flat_polys)
                            )
                        elif gtype in ("LineString", "MultiLineString"):
                            parts = [
                                g
                                for g in shp.geoms
                                if g.geom_type in ("LineString", "MultiLineString")
                                and not g.is_empty
                            ]
                            if not parts:
                                continue
                            flat_lines = []
                            for part in parts:
                                if part.geom_type == "LineString":
                                    flat_lines.append(part)
                                else:
                                    flat_lines.extend(part.geoms)
                            shp = (
                                flat_lines[0]
                                if len(flat_lines) == 1
                                else MultiLineString(flat_lines)
                            )
                if tol > 0.0:
                    shp = shp.simplify(tol, preserve_topology=True)
                    if shp.is_empty:
                        continue
                new_geom = _sanitize_json_value(shapely_mapping(shp))
                processed.append({**feat, "geometry": new_geom})
            except Exception:
                processed.append(feat)
        return {"type": "FeatureCollection", "features": processed}

    def get_tile_bytes(self, z: int, x: int, y: int) -> bytes:
        """Return UTF-8 GeoJSON bytes for tile ``(z, x, y)``, using a bounded LRU cache."""
        key = (z, x, y)
        if self.tile_cache_size > 0:
            with self._cache_lock:
                cached = self._tile_cache.get(key)
                if cached is not None:
                    self._tile_cache.move_to_end(key)
                    self.tile_cache_hits += 1
                    return cached

        payload = self.query_tile(z, x, y)
        raw = json.dumps(
            payload, separators=(",", ":"), allow_nan=False, default=str
        ).encode("utf-8")

        if self.tile_cache_size > 0 and self.max_tile_cache_bytes > 0:
            raw_len = len(raw)
            with self._cache_lock:
                self.tile_cache_misses += 1
                if raw_len <= self.max_tile_cache_bytes:
                    prev = self._tile_cache.get(key)
                    if prev is not None:
                        self._tile_cache_bytes -= len(prev)
                    self._tile_cache[key] = raw
                    self._tile_cache_bytes += raw_len
                    self._tile_cache.move_to_end(key)
                    while (
                        len(self._tile_cache) > self.tile_cache_size
                        or self._tile_cache_bytes > self.max_tile_cache_bytes
                    ):
                        _, evicted = self._tile_cache.popitem(last=False)
                        self._tile_cache_bytes -= len(evicted)
        else:
            with self._cache_lock:
                self.tile_cache_misses += 1
        return raw


_registry_lock = threading.RLock()
_layers_registry: OrderedDict[str, _SpatialLayerIndex] = OrderedDict()
_tile_server: socketserver.TCPServer | None = None
_tile_server_url: str | None = None
_tile_server_token: str | None = None


class _VectorTileHandler(http.server.BaseHTTPRequestHandler):
    """Serve indexed GeoJSON tiles and bbox queries over loopback HTTP."""

    def _allowed_origin(self) -> str | None:
        origin = (self.headers.get("Origin") or "").strip()
        if not origin:
            return None
        if validate_loopback_origin(origin):
            return origin
        return ""

    def _check_host_and_origin(self) -> tuple[bool, str | None]:
        if not validate_loopback_host_header(self.headers.get("Host")):
            self.send_error(403, "Forbidden Host header")
            return False, None
        origin = self._allowed_origin()
        if origin == "":
            self.send_error(403, "Forbidden Origin header")
            return False, None
        return True, origin

    def _send_json_bytes(
        self, raw: bytes, origin: str | None = None, status: int = 200
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/geo+json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Cache-Control", "public, max-age=60")
        self.end_headers()
        self.wfile.write(raw)

    def _send_json(
        self, payload: dict[str, Any], origin: str | None = None, status: int = 200
    ) -> None:
        raw = json.dumps(
            payload, separators=(",", ":"), allow_nan=False, default=str
        ).encode("utf-8")
        self._send_json_bytes(raw, origin=origin, status=status)

    def do_OPTIONS(self) -> None:  # noqa: N802
        ok, origin = self._check_host_and_origin()
        if not ok:
            return
        self.send_response(204)
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        ok, origin = self._check_host_and_origin()
        if not ok:
            return
        parsed = urlsplit(self.path)
        parts = [p for p in parsed.path.split("/") if p]

        with _registry_lock:
            expected_token = _tile_server_token
        if (
            not expected_token
            or not parts
            or not hmac.compare_digest(
                parts[0].encode("utf-8"), expected_token.encode("utf-8")
            )
        ):
            self.send_error(403, "Invalid or missing session token")
            return
        parts = parts[1:]

        # /{token}/tiles/{layer_id}/{z}/{x}/{y}.geojson
        if len(parts) == 5 and parts[0] == "tiles":
            layer_id = unquote(parts[1])
            try:
                z = int(parts[2])
                x = int(parts[3])
                y = int(parts[4].split(".", 1)[0])
            except ValueError:
                self.send_error(400, "Invalid tile coordinates")
                return
            if (
                z < 0
                or z > _MAX_ZOOM
                or x < 0
                or y < 0
                or x >= (1 << z)
                or y >= (1 << z)
            ):
                self.send_error(400, "Tile coordinates out of range")
                return
            with _registry_lock:
                index = _layers_registry.get(layer_id)
                if index is not None:
                    _layers_registry.move_to_end(layer_id)
            if index is None:
                self.send_error(404, "Layer not found")
                return
            self._send_json_bytes(index.get_tile_bytes(z, x, y), origin=origin)
            return

        # /bbox/{layer_id}?bbox=w,s,e,n&limit=5000
        if len(parts) == 2 and parts[0] == "bbox":
            layer_id = unquote(parts[1])
            with _registry_lock:
                index = _layers_registry.get(layer_id)
            if index is None:
                self.send_error(404, "Layer not found")
                return
            qs = parse_qs(parsed.query)
            bbox_raw = (qs.get("bbox") or [""])[0]
            limit_raw = (qs.get("limit") or [""])[0]
            limit = (
                int(limit_raw)
                if limit_raw and limit_raw.isascii() and limit_raw.isdigit()
                else None
            )
            if bbox_raw:
                try:
                    w, s, e, n = (float(v) for v in bbox_raw.split(","))
                    if not all(math.isfinite(v) for v in (w, s, e, n)):
                        raise ValueError("non-finite bbox")
                except ValueError:
                    self.send_error(400, "Invalid bbox parameter")
                    return
                self._send_json(
                    index.query_bbox(w, s, e, n, limit=limit), origin=origin
                )
            else:
                self._send_json(
                    index.query_bbox(-180.0, -90.0, 180.0, 90.0, limit=limit),
                    origin=origin,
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


def _ensure_server_locked(host: str = "127.0.0.1", port: int = 0) -> tuple[str, str]:
    """Start the loopback server if not running (caller MUST hold ``_registry_lock``)."""
    global _tile_server, _tile_server_url, _tile_server_token
    if not _is_loopback_host(host):
        raise ValueError(
            f"Vector tile server only binds to loopback hosts ({sorted(_ALLOWED_HOSTS)}), got {host!r}"
        )
    if (
        _tile_server is not None
        and _tile_server_url is not None
        and _tile_server_token is not None
    ):
        return _tile_server_url, _tile_server_token
    bind_host = host.strip("[]")
    srv_cls = (
        _ThreadingVectorTileServerV6 if ":" in bind_host else _ThreadingVectorTileServer
    )
    server = srv_cls((bind_host, port), _VectorTileHandler)
    bound_port = server.server_address[1]
    token = secrets.token_urlsafe(16)
    thread = threading.Thread(
        target=server.serve_forever,
        name="anymap-ts-vector-tile-server",
        daemon=True,
    )
    thread.start()
    _tile_server = server
    host_url = f"[{bind_host}]" if ":" in bind_host else bind_host
    _tile_server_url = f"http://{host_url}:{bound_port}"
    _tile_server_token = token
    return _tile_server_url, _tile_server_token


def start_vector_tile_server(host: str = "127.0.0.1", port: int = 0) -> str:
    """Start (or return URL of) the loopback local vector tile server.

    Note:
        If the server is already running, its existing URL is returned and
        ``host``/``port`` are ignored until ``stop_vector_tile_server()`` is called.
    """
    with _registry_lock:
        base_url, _ = _ensure_server_locked(host=host, port=port)
        return base_url


def unregister_local_vector_layer(layer_id: str) -> None:
    """Remove a previously registered local vector layer from the in-memory index."""
    with _registry_lock:
        _layers_registry.pop(layer_id, None)


def _unregister_if_same(layer_id: str, expected_index: _SpatialLayerIndex) -> None:
    """Unregister ``layer_id`` only if the registry still holds ``expected_index``."""
    with _registry_lock:
        if _layers_registry.get(layer_id) is expected_index:
            _layers_registry.pop(layer_id, None)


def bind_layer_to_widget(widget: Any, key: str) -> weakref.finalize | None:
    """Tie a registered vector tile layer's lifetime to ``widget`` via ``weakref.finalize``.

    When ``widget`` is garbage-collected, the bound registration for ``key`` is
    removed automatically without affecting any newer layer registered under the
    same key.
    """
    with _registry_lock:
        expected_index = _layers_registry.get(key)
    try:
        if expected_index is not None:
            return weakref.finalize(widget, _unregister_if_same, key, expected_index)
        return weakref.finalize(widget, unregister_local_vector_layer, key)
    except TypeError:
        return None


def stop_vector_tile_server() -> None:
    """Stop the local vector tile server and clear registered layers."""
    global _tile_server, _tile_server_url, _tile_server_token
    with _registry_lock:
        if _tile_server is not None:
            _tile_server.shutdown()
            _tile_server.server_close()
            _tile_server = None
            _tile_server_url = None
            _tile_server_token = None
        _layers_registry.clear()


def register_local_vector_layer(
    layer_id: str,
    data: Any,
    max_features_per_tile: int = 5000,
    host: str = "127.0.0.1",
    port: int = 0,
    *,
    tile_cache_size: int = _DEFAULT_TILE_CACHE_SIZE,
    max_tile_cache_bytes: int = _DEFAULT_TILE_CACHE_MAX_BYTES,
    clip_to_tile: bool = True,
    simplify: bool = True,
    max_registered_layers: int = _MAX_REGISTERED_LAYERS,
) -> dict[str, Any]:
    """Index a local dataset and return its tokenized tile URL template, bbox URL, and bounds.

    At most ``max_registered_layers`` layers are retained in the in-memory registry;
    registering beyond that cap evicts the least-recently-used layer and emits a
    ``RuntimeWarning``.
    """
    from .geoarrow import _normalize_to_features

    features = _normalize_to_features(data)
    index = _SpatialLayerIndex(
        features,
        max_features_per_tile=max_features_per_tile,
        tile_cache_size=tile_cache_size,
        clip_to_tile=clip_to_tile,
        simplify=simplify,
        max_tile_cache_bytes=max_tile_cache_bytes,
    )
    cap = max(1, int(max_registered_layers))
    evicted_ids: list[str] = []
    with _registry_lock:
        base_url, token = _ensure_server_locked(host=host, port=port)
        _layers_registry[layer_id] = index
        _layers_registry.move_to_end(layer_id)
        while len(_layers_registry) > cap:
            evicted_id, _ = _layers_registry.popitem(last=False)
            evicted_ids.append(evicted_id)
    if evicted_ids:
        warnings.warn(
            f"Local vector tile registry exceeded max_registered_layers={cap}; "
            f"evicted least-recently-used layer(s): {', '.join(evicted_ids)}",
            RuntimeWarning,
            stacklevel=2,
        )
    encoded_id = quote(layer_id, safe="")
    return {
        "layer_id": layer_id,
        "feature_count": len(index.items),
        "bounds": index.bounds,
        "tile_url": f"{base_url}/{token}/tiles/{encoded_id}/{{z}}/{{x}}/{{y}}.geojson",
        "bbox_url": f"{base_url}/{token}/bbox/{encoded_id}",
    }


AUTO_VECTOR_TILE_THRESHOLD_BYTES: int = 50 * 1024 * 1024


def should_auto_vector_tile(data: Any, threshold_mb: float = 50.0) -> bool:
    """Return True if ``data`` exceeds ``threshold_mb`` and should use local vector tiling."""
    import os
    from pathlib import Path

    threshold_bytes = max(1, int(float(threshold_mb) * 1024 * 1024))

    if isinstance(data, (str, Path)):
        raw = str(data)
        if not raw.startswith(("http://", "https://")) and os.path.isfile(raw):
            try:
                return os.path.getsize(raw) >= threshold_bytes
            except OSError:
                return False
        return False

    if isinstance(data, dict) and data.get("type") == "FeatureCollection":
        feats = data.get("features") or []
        n = len(feats)
        if n == 0:
            return False
        sample_n = min(n, 200)
        sample_bytes = len(json.dumps(feats[:sample_n], default=str).encode("utf-8"))
        estimated = int((sample_bytes / sample_n) * n)
        return estimated >= threshold_bytes

    if hasattr(data, "memory_usage") and callable(data.memory_usage):
        try:
            mem = data.memory_usage(deep=True)
            total = int(mem.sum()) if hasattr(mem, "sum") else int(mem)
            return total >= threshold_bytes
        except Exception:
            return False

    return False


__all__ = [
    "AUTO_VECTOR_TILE_THRESHOLD_BYTES",
    "bind_layer_to_widget",
    "register_local_vector_layer",
    "should_auto_vector_tile",
    "start_vector_tile_server",
    "stop_vector_tile_server",
    "unregister_local_vector_layer",
]
