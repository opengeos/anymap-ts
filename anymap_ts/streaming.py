"""Real-time streaming geospatial layer helpers (push, async, WebSocket, and SSE)."""

from __future__ import annotations

import asyncio
import math
from collections import deque
from collections.abc import AsyncIterable, Iterable
from typing import Any


def normalize_stream_feature(item: Any) -> dict[str, Any] | None:
    """Convert a GeoJSON Feature or coordinate dict into a normalized GeoJSON Feature."""
    if not isinstance(item, dict):
        return None
    if item.get("type") == "Feature" and isinstance(item.get("geometry"), dict):
        geom = item["geometry"]
        if geom.get("type") == "Point":
            coords = geom.get("coordinates")
            if not isinstance(coords, (list, tuple)) or len(coords) < 2:
                return None
            try:
                fx, fy = float(coords[0]), float(coords[1])
            except (TypeError, ValueError):
                return None
            if not (math.isfinite(fx) and math.isfinite(fy)):
                return None
            geom = {**geom, "coordinates": [fx, fy, *coords[2:]]}
        feat: dict[str, Any] = {
            "type": "Feature",
            "geometry": geom,
            "properties": dict(item.get("properties") or {}),
        }
        if item.get("id") is not None:
            feat["id"] = item["id"]
        return feat
    lng = item.get("lng", item.get("lon", item.get("longitude")))
    lat = item.get("lat", item.get("latitude"))
    if lng is not None and lat is not None:
        try:
            fx, fy = float(lng), float(lat)
        except (TypeError, ValueError):
            return None
        if not (math.isfinite(fx) and math.isfinite(fy)):
            return None
        props = {
            k: v
            for k, v in item.items()
            if k not in ("lng", "lon", "longitude", "lat", "latitude")
        }
        feat = {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [fx, fy]},
            "properties": props,
        }
        if item.get("id") is not None:
            feat["id"] = item["id"]
        return feat
    return None


class StreamLayerHandle:
    """Handle for pushing live features and trails into a streaming map layer.

    Maintains a bounded ring buffer (``max_features``) and optional per-entity
    coordinate trails (``trail_length``) when ``id_field`` is specified. Also
    exposes core fluent layer operations (``show``, ``hide``, ``set_opacity``,
    ``set_visibility``, ``exists``, ``config``) and string equality with its
    ``layer_id``.
    """

    def __init__(
        self,
        widget: Any,
        layer_id: str,
        max_features: int = 1000,
        trail_length: int = 0,
        id_field: str | None = None,
    ) -> None:
        self._widget = widget
        self.layer_id = str(layer_id)
        self.max_features = max(1, int(max_features))
        self.trail_length = max(0, int(trail_length))
        self.id_field = id_field
        self._features: deque[dict[str, Any]] = deque(maxlen=self.max_features)
        self._by_id: dict[str, dict[str, Any]] = {}
        self._trails: dict[str, deque[list[float]]] = {}

    @property
    def id(self) -> str:
        """The underlying layer identifier."""
        return self.layer_id

    @property
    def exists(self) -> bool:
        """Whether this stream layer is currently registered on the parent widget."""
        layers = getattr(self._widget, "_layers", {})
        return isinstance(layers, dict) and self.layer_id in layers

    @property
    def config(self) -> dict[str, Any] | None:
        """Current layer metadata stored on the widget, if available."""
        layers = getattr(self._widget, "_layers", {})
        if isinstance(layers, dict) and self.layer_id in layers:
            val = layers.get(self.layer_id)
            return dict(val) if isinstance(val, dict) else None
        return None

    def set_visibility(self, visible: bool) -> StreamLayerHandle:
        """Show or hide this stream layer."""
        if hasattr(self._widget, "set_visibility"):
            self._widget.set_visibility(self.layer_id, visible)
        else:
            self._widget.call_js_method("setVisibility", self.layer_id, visible)
        return self

    def show(self) -> StreamLayerHandle:
        """Make this stream layer visible."""
        return self.set_visibility(True)

    def hide(self) -> StreamLayerHandle:
        """Hide this stream layer."""
        return self.set_visibility(False)

    def set_opacity(self, opacity: float) -> StreamLayerHandle:
        """Set stream layer opacity between 0.0 and 1.0."""
        if hasattr(self._widget, "set_opacity"):
            self._widget.set_opacity(self.layer_id, opacity)
        else:
            self._widget.call_js_method("setOpacity", self.layer_id, opacity)
        return self

    def __str__(self) -> str:
        return self.layer_id

    def __eq__(self, other: object) -> bool:
        if isinstance(other, StreamLayerHandle):
            return self.layer_id == other.layer_id and self._widget is other._widget
        if isinstance(other, str):
            return self.layer_id == other
        return NotImplemented

    def __hash__(self) -> int:
        return hash(self.layer_id)

    @property
    def count(self) -> int:
        """Return the current number of buffered features."""
        return len(self._by_id) if self.id_field else len(self._features)

    def push(self, features: Any) -> int:
        """Push one or more features into the stream layer and sync to the frontend.

        Args:
            features: A single GeoJSON Feature/dict, a FeatureCollection, or an
                iterable of Features/dicts.

        Returns:
            Number of valid features accepted in this push.
        """
        raw_items: Iterable[Any]
        if isinstance(features, dict):
            if features.get("type") == "FeatureCollection":
                raw_items = features.get("features") or []
            else:
                raw_items = [features]
        else:
            raw_items = features

        normalized: list[dict[str, Any]] = []
        for item in raw_items:
            feat = normalize_stream_feature(item)
            if feat is None:
                continue
            if self.id_field:
                entity_key = feat["properties"].get(self.id_field, feat.get("id"))
                if entity_key is None:
                    continue
                normalized.append(feat)
                key_str = str(entity_key)
                self._by_id.pop(key_str, None)
                self._by_id[key_str] = feat
                if len(self._by_id) > self.max_features:
                    oldest_key = next(iter(self._by_id))
                    self._by_id.pop(oldest_key, None)
                    self._trails.pop(oldest_key, None)
                geom = feat.get("geometry") or {}
                if self.trail_length > 1 and geom.get("type") == "Point":
                    coords = geom.get("coordinates")
                    if isinstance(coords, (list, tuple)) and len(coords) >= 2:
                        try:
                            fx, fy = float(coords[0]), float(coords[1])
                        except (TypeError, ValueError):
                            fx = fy = float("nan")
                        if math.isfinite(fx) and math.isfinite(fy):
                            trail = self._trails.setdefault(
                                key_str, deque(maxlen=self.trail_length)
                            )
                            trail.append([fx, fy])
            else:
                normalized.append(feat)
                self._features.append(feat)

        if normalized:
            call_fn = getattr(
                self._widget, "_call_js_method_ephemeral", self._widget.call_js_method
            )
            call_fn(
                "pushStreamFeatures",
                id=self.layer_id,
                features=normalized,
            )
        return len(normalized)

    def clear(self) -> None:
        """Clear all buffered features and trails on both Python and frontend."""
        self._features.clear()
        self._by_id.clear()
        self._trails.clear()
        self._widget.call_js_method("clearStreamLayer", id=self.layer_id)

    def remove(self) -> None:
        """Remove this streaming layer from the map."""
        self._features.clear()
        self._by_id.clear()
        self._trails.clear()
        remove_fn = getattr(self._widget, "remove_stream_layer", None)
        if callable(remove_fn):
            remove_fn(self.layer_id)
        else:
            self._widget.call_js_method("removeStreamLayer", id=self.layer_id)

    def to_feature_collection(self) -> dict[str, Any]:
        """Return a GeoJSON FeatureCollection snapshot of buffered features."""
        feats = list(self._by_id.values()) if self.id_field else list(self._features)
        return {"type": "FeatureCollection", "features": feats}

    def trails_feature_collection(self) -> dict[str, Any]:
        """Return a GeoJSON FeatureCollection of tracked entity trail LineStrings."""
        trail_features: list[dict[str, Any]] = []
        for key, pts in self._trails.items():
            if len(pts) >= 2:
                trail_features.append(
                    {
                        "type": "Feature",
                        "geometry": {"type": "LineString", "coordinates": list(pts)},
                        "properties": {self.id_field or "id": key},
                    }
                )
        return {"type": "FeatureCollection", "features": trail_features}

    async def stream_async(
        self,
        source: AsyncIterable[Any],
        interval: float = 0.0,
        max_batches: int | None = None,
    ) -> int:
        """Consume an async iterable of feature batches and push them live.

        Args:
            source: Async iterable yielding feature dicts, lists, or FeatureCollections.
            interval: Optional minimum sleep interval in seconds between batches.
            max_batches: Optional maximum number of batches to consume.

        Returns:
            Total number of features pushed.
        """
        total = 0
        batches = 0
        async for batch in source:
            total += self.push(batch)
            batches += 1
            if max_batches is not None and batches >= max_batches:
                break
            if interval > 0:
                await asyncio.sleep(interval)
        return total


__all__ = ["StreamLayerHandle", "normalize_stream_feature"]
