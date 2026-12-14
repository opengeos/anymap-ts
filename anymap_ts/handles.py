"""Fluent LayerHandle objects for managing individual map layers."""

from __future__ import annotations

import inspect
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .base import MapWidget


class LayerHandle(str):
    """Fluent handle bound to a specific layer on a :class:`MapWidget`.

    Subclasses ``str`` so it works seamlessly anywhere a layer ID string is
    expected (including ``isinstance(..., str)``, JSON serialization, and
    dictionary lookups) while allowing fluent method chaining::

        handle = m.add_vector(gdf, name="cities")
        handle.set_opacity(0.7).add_tooltip(template="<b>{name}</b>").show()
    """

    _widget: MapWidget
    _layer_id: str
    _resource_type: str | None

    def __new__(
        cls,
        widget: MapWidget,
        layer_id: str,
        *,
        resource_type: str | None = None,
    ) -> LayerHandle:
        lid = str(layer_id)
        obj = super().__new__(cls, lid)
        obj._widget = widget
        obj._layer_id = lid
        obj._resource_type = resource_type
        return obj

    @property
    def id(self) -> str:
        """The underlying layer identifier as a plain string."""
        return self._layer_id

    @property
    def widget(self) -> MapWidget:
        """The parent map widget."""
        return self._widget

    def _find_kepler_layer(self, *, exact_only: bool = False) -> dict[str, Any] | None:
        """Locate a Kepler.gl visState layer matching this handle's ID (or label)."""
        kepler_cfg = getattr(self._widget, "config", None)
        if not isinstance(kepler_cfg, dict):
            return None
        inner = kepler_cfg.get("config", kepler_cfg)
        if not isinstance(inner, dict):
            return None
        vis = inner.get("visState")
        if not (isinstance(vis, dict) and isinstance(vis.get("layers"), list)):
            return None
        for lyr in vis["layers"]:
            if isinstance(lyr, dict) and lyr.get("id") == self._layer_id:
                return dict(lyr)
        if exact_only:
            return None
        for lyr in vis["layers"]:
            if (
                isinstance(lyr, dict)
                and isinstance(lyr.get("config"), dict)
                and lyr["config"].get("label") == self._layer_id
            ):
                return dict(lyr)
        return None

    @property
    def config(self) -> dict[str, Any] | None:
        """Current layer metadata stored on the widget, if available."""
        rt = self._resource_type
        if rt == "point_cloud":
            mapping = getattr(self._widget, "point_clouds", None)
            if isinstance(mapping, dict) and self._layer_id in mapping:
                val = mapping.get(self._layer_id)
                return dict(val) if isinstance(val, dict) else None
            return None
        if rt == "annotation":
            mapping = getattr(self._widget, "annotations", None)
            if isinstance(mapping, dict) and self._layer_id in mapping:
                val = mapping.get(self._layer_id)
                return dict(val) if isinstance(val, dict) else None
            return None
        if rt == "clip_box":
            clip_boxes = getattr(self._widget, "clip_boxes", None)
            if isinstance(clip_boxes, list):
                for box in clip_boxes:
                    if isinstance(box, dict) and box.get("id") == self._layer_id:
                        return dict(box)
            return None
        if rt == "dataset":
            mapping = getattr(self._widget, "datasets", None)
            if isinstance(mapping, dict) and self._layer_id in mapping:
                val = mapping.get(self._layer_id)
                return dict(val) if isinstance(val, dict) else None
            return None
        if rt == "kepler_layer":
            return self._find_kepler_layer(exact_only=True)

        for attr in (
            "_layers",
            "_deck_layers",
            "point_clouds",
            "annotations",
            "datasets",
        ):
            mapping = getattr(self._widget, attr, None)
            if isinstance(mapping, dict) and self._layer_id in mapping:
                val = mapping.get(self._layer_id)
                return dict(val) if isinstance(val, dict) else None
        clip_boxes = getattr(self._widget, "clip_boxes", None)
        if isinstance(clip_boxes, list):
            for box in clip_boxes:
                if isinstance(box, dict) and box.get("id") == self._layer_id:
                    return dict(box)
        return self._find_kepler_layer()

    @property
    def exists(self) -> bool:
        """Whether this layer is currently registered on the parent widget."""
        rt = self._resource_type
        if rt == "point_cloud":
            mapping = getattr(self._widget, "point_clouds", None)
            return isinstance(mapping, dict) and self._layer_id in mapping
        if rt == "annotation":
            mapping = getattr(self._widget, "annotations", None)
            return isinstance(mapping, dict) and self._layer_id in mapping
        if rt == "clip_box":
            clip_boxes = getattr(self._widget, "clip_boxes", None)
            return isinstance(clip_boxes, list) and any(
                isinstance(b, dict) and b.get("id") == self._layer_id
                for b in clip_boxes
            )
        if rt == "dataset":
            mapping = getattr(self._widget, "datasets", None)
            return isinstance(mapping, dict) and self._layer_id in mapping
        if rt == "kepler_layer":
            return self._find_kepler_layer(exact_only=True) is not None

        for attr in (
            "_layers",
            "_deck_layers",
            "point_clouds",
            "annotations",
            "datasets",
        ):
            mapping = getattr(self._widget, attr, None)
            if isinstance(mapping, dict) and self._layer_id in mapping:
                return True
        clip_boxes = getattr(self._widget, "clip_boxes", None)
        if isinstance(clip_boxes, list) and any(
            isinstance(b, dict) and b.get("id") == self._layer_id for b in clip_boxes
        ):
            return True
        return self._find_kepler_layer() is not None

    def set_visibility(self, visible: bool) -> LayerHandle:
        """Show or hide this layer."""
        if hasattr(self._widget, "set_visibility"):
            self._widget.set_visibility(self._layer_id, visible)
        else:
            self._widget.call_js_method("setVisibility", self._layer_id, visible)
        return self

    def show(self) -> LayerHandle:
        """Make this layer visible."""
        return self.set_visibility(True)

    def hide(self) -> LayerHandle:
        """Hide this layer."""
        return self.set_visibility(False)

    def set_opacity(self, opacity: float) -> LayerHandle:
        """Set layer opacity between 0.0 and 1.0."""
        if hasattr(self._widget, "set_opacity"):
            self._widget.set_opacity(self._layer_id, opacity)
        else:
            self._widget.call_js_method("setOpacity", self._layer_id, opacity)
        return self

    def set_filter(self, filter_expr: list[Any] | None) -> LayerHandle:
        """Apply or clear a filter expression on this layer."""
        if hasattr(self._widget, "set_filter"):
            self._widget.set_filter(self._layer_id, filter_expr)
        else:
            self._widget.call_js_method("setFilter", self._layer_id, filter_expr)
        return self

    def set_paint(self, name: str, value: Any) -> LayerHandle:
        """Update a paint property on this layer (GL backends)."""
        if hasattr(self._widget, "set_paint_property"):
            self._widget.set_paint_property(self._layer_id, name, value)
        else:
            self._widget.call_js_method("setPaintProperty", self._layer_id, name, value)
        return self

    def set_layout(self, name: str, value: Any) -> LayerHandle:
        """Update a layout property on this layer (GL backends)."""
        if hasattr(self._widget, "set_layout_property"):
            self._widget.set_layout_property(self._layer_id, name, value)
        else:
            self._widget.call_js_method(
                "setLayoutProperty", self._layer_id, name, value
            )
        return self

    def _get_layer_method(self, method_name: str) -> Any | None:
        """Return widget method if it exists and accepts a ``layer_id`` parameter."""
        fn = getattr(self._widget, method_name, None)
        if not callable(fn):
            return None
        try:
            params = inspect.signature(fn).parameters
        except (TypeError, ValueError):
            return None
        if "layer_id" in params:
            return fn
        return None

    def add_tooltip(
        self,
        template: str | None = None,
        properties: list[str] | None = None,
        **kwargs: Any,
    ) -> LayerHandle:
        """Attach a hover tooltip to this layer (GL backends)."""
        fn = self._get_layer_method("add_tooltip")
        if fn is None:
            raise NotImplementedError(
                f"{type(self._widget).__name__} does not support layer-bound tooltips"
            )
        fn(self._layer_id, template=template, properties=properties, **kwargs)
        return self

    def remove_tooltip(self) -> LayerHandle:
        """Remove hover tooltip from this layer (GL backends)."""
        fn = self._get_layer_method("remove_tooltip")
        if fn is None:
            raise NotImplementedError(
                f"{type(self._widget).__name__} does not support layer-bound tooltips"
            )
        fn(self._layer_id)
        return self

    def add_popup(
        self,
        properties: list[str] | None = None,
        template: str | None = None,
        **kwargs: Any,
    ) -> LayerHandle:
        """Attach a click popup to this layer (GL backends)."""
        fn = self._get_layer_method("add_popup")
        if fn is None:
            raise NotImplementedError(
                f"{type(self._widget).__name__} does not support layer-bound popups"
            )
        fn(self._layer_id, properties=properties, template=template, **kwargs)
        return self

    def remove_popup(self) -> LayerHandle:
        """Remove click popup from this layer (GL backends)."""
        fn = self._get_layer_method("remove_popup")
        if fn is None:
            raise NotImplementedError(
                f"{type(self._widget).__name__} does not support layer-bound popups"
            )
        fn(self._layer_id)
        return self

    def add_hover_effect(
        self,
        highlight_color: str | None = None,
        highlight_opacity: float | None = None,
        highlight_outline_width: float = 2,
        **kwargs: Any,
    ) -> LayerHandle:
        """Attach a hover highlight effect to this layer (GL backends)."""
        fn = self._get_layer_method("add_hover_effect")
        if fn is None:
            raise NotImplementedError(
                f"{type(self._widget).__name__} does not support layer-bound hover effects"
            )
        fn(
            self._layer_id,
            highlight_color=highlight_color,
            highlight_opacity=highlight_opacity,
            highlight_outline_width=highlight_outline_width,
            **kwargs,
        )
        return self

    def update_data(self, data: Any) -> LayerHandle:
        """Update this layer's GeoJSON source data in place."""
        if hasattr(self._widget, "update_geojson_source"):
            self._widget.update_geojson_source(self._layer_id, data)
        else:
            self._widget.call_js_method(
                "updateGeoJSONSource", sourceId=self._layer_id, data=data
            )
        return self

    def move_before(self, before_id: str | None = None) -> LayerHandle:
        """Reorder this layer before another layer (or to top if None)."""
        target = str(before_id) if before_id is not None else None
        if hasattr(self._widget, "move_layer"):
            self._widget.move_layer(self._layer_id, target)
        else:
            self._widget.call_js_method("moveLayer", self._layer_id, target)
        return self

    def zoom_to(self, padding: int = 50, duration: int = 1000) -> LayerHandle:
        """Fit the map viewport to this layer's bounds if known."""
        if hasattr(self._widget, "zoom_to_layer"):
            self._widget.zoom_to_layer(self._layer_id)
            return self
        cfg = self.config or {}
        bounds = cfg.get("bounds")
        if not bounds and hasattr(self._widget, "_resolve_layer_bounds"):
            bounds = self._widget._resolve_layer_bounds(self._layer_id)
        if bounds:
            self._widget.fit_bounds(bounds, padding=padding, duration=duration)
        else:
            self._widget.call_js_method(
                "zoomToLayer", self._layer_id, padding=padding, duration=duration
            )
        return self

    def remove(self) -> None:
        """Remove this layer from the map."""
        if hasattr(self._widget, "_clear_lazy_bounds"):
            self._widget._clear_lazy_bounds(self._layer_id)
        rt = self._resource_type
        if rt == "point_cloud" and hasattr(self._widget, "remove_point_cloud"):
            self._widget.remove_point_cloud(self._layer_id)
            return
        if rt == "annotation" and hasattr(self._widget, "remove_annotation"):
            self._widget.remove_annotation(self._layer_id)
            return
        if rt == "clip_box" and hasattr(self._widget, "_remove_clip_box"):
            self._widget._remove_clip_box(self._layer_id)
            return
        if rt == "dataset" and hasattr(self._widget, "remove_data"):
            self._widget.remove_data(self._layer_id)
            return
        if rt == "kepler_layer" and hasattr(self._widget, "_remove_kepler_layer"):
            self._widget._remove_kepler_layer(self._layer_id, exact_only=True)
            return
        if hasattr(self._widget, "remove_layer"):
            self._widget.remove_layer(self._layer_id)
        else:
            self._widget.call_js_method("removeLayer", self._layer_id)

    def __str__(self) -> str:
        return self._layer_id

    def __repr__(self) -> str:
        return f"{type(self).__name__}(layer_id={self._layer_id!r}, widget={type(self._widget).__name__})"

    def __eq__(self, other: object) -> bool:
        if isinstance(other, LayerHandle):
            return self._layer_id == other._layer_id and self._widget is other._widget
        if isinstance(other, str):
            return self._layer_id == other
        return NotImplemented

    def __ne__(self, other: object) -> bool:
        eq = self.__eq__(other)
        if eq is NotImplemented:
            return NotImplemented
        return not eq

    def __hash__(self) -> int:
        return hash(self._layer_id)

    def __copy__(self) -> LayerHandle:
        return type(self)(
            self._widget, self._layer_id, resource_type=self._resource_type
        )

    def __deepcopy__(self, memo: dict[int, Any]) -> LayerHandle:
        return type(self)(
            self._widget, self._layer_id, resource_type=self._resource_type
        )

    def __reduce__(self) -> tuple[type[str], tuple[str]]:
        return (str, (self._layer_id,))


class VideoLayerHandle(LayerHandle):
    """Fluent handle for georeferenced video overlay layers."""

    def play(self) -> VideoLayerHandle:
        """Start playing this video layer."""
        if hasattr(self._widget, "play_video"):
            self._widget.play_video(self._layer_id)
        else:
            self._widget.call_js_method("playVideo", id=self._layer_id)
        return self

    def pause(self) -> VideoLayerHandle:
        """Pause this video layer."""
        if hasattr(self._widget, "pause_video"):
            self._widget.pause_video(self._layer_id)
        else:
            self._widget.call_js_method("pauseVideo", id=self._layer_id)
        return self

    def seek(self, time: float) -> VideoLayerHandle:
        """Seek to a timestamp (in seconds) in this video layer."""
        if hasattr(self._widget, "seek_video"):
            self._widget.seek_video(self._layer_id, time)
        else:
            self._widget.call_js_method("seekVideo", id=self._layer_id, time=time)
        return self


class AnimationHandle(LayerHandle):
    """Fluent handle for animated route markers."""

    def pause(self) -> AnimationHandle:
        """Pause this route animation."""
        if hasattr(self._widget, "pause_animation"):
            self._widget.pause_animation(self._layer_id)
        else:
            self._widget.call_js_method("pauseAnimation", self._layer_id)
        return self

    def resume(self) -> AnimationHandle:
        """Resume this paused route animation."""
        if hasattr(self._widget, "resume_animation"):
            self._widget.resume_animation(self._layer_id)
        else:
            self._widget.call_js_method("resumeAnimation", self._layer_id)
        return self

    def set_speed(self, speed: float) -> AnimationHandle:
        """Adjust playback speed multiplier for this route animation."""
        if hasattr(self._widget, "set_animation_speed"):
            self._widget.set_animation_speed(self._layer_id, speed)
        else:
            self._widget.call_js_method("setAnimationSpeed", self._layer_id, speed)
        return self

    def stop(self) -> None:
        """Stop and remove this route animation."""
        if hasattr(self._widget, "stop_animation"):
            self._widget.stop_animation(self._layer_id)
        else:
            self._widget.call_js_method("stopAnimation", self._layer_id)

    def remove(self) -> None:
        """Stop and remove this route animation."""
        self.stop()


class GeoPhotoControlHandle:
    """Fluent handle for controlling a GeoPhoto street-level imagery viewer."""

    def __init__(self, widget: Any) -> None:
        self._widget = widget

    @property
    def widget(self) -> Any:
        """The parent map widget."""
        return self._widget

    @property
    def exists(self) -> bool:
        """Whether the GeoPhoto control is currently registered on the map."""
        controls = getattr(self._widget, "_controls", {})
        return isinstance(controls, dict) and "geophoto-control" in controls

    def _ensure_active(self) -> None:
        if not self.exists:
            raise RuntimeError(
                "GeoPhoto control is not registered on this map. "
                "Call add_geophoto_control() or controls.add_geophoto() first."
            )

    def load_zip(self, url: str) -> GeoPhotoControlHandle:
        """Load GeoPhoto data from a remote ZIP archive URL."""
        self._ensure_active()
        self._widget.load_geophoto_zip(url)
        return self

    def load_urls(
        self,
        trajectory_geojson_url: str,
        trajectory_json_url: str | None = None,
        objects_url: str | None = None,
        image_base_path: str | None = None,
    ) -> GeoPhotoControlHandle:
        """Load GeoPhoto data from individual dataset URLs."""
        self._ensure_active()
        self._widget.load_geophoto_urls(
            trajectory_geojson_url=trajectory_geojson_url,
            trajectory_json_url=trajectory_json_url,
            objects_url=objects_url,
            image_base_path=image_base_path,
        )
        return self

    def select_camera(self, index: int) -> GeoPhotoControlHandle:
        """Select a specific camera by zero-based index."""
        self._ensure_active()
        self._widget.geophoto_select_camera(index)
        return self

    def next_camera(self) -> GeoPhotoControlHandle:
        """Advance to the next camera."""
        self._ensure_active()
        self._widget.geophoto_next_camera()
        return self

    def prev_camera(self) -> GeoPhotoControlHandle:
        """Step back to the previous camera."""
        self._ensure_active()
        self._widget.geophoto_prev_camera()
        return self

    def play(self) -> GeoPhotoControlHandle:
        """Start auto-playing through cameras."""
        self._ensure_active()
        self._widget.geophoto_play()
        return self

    def stop(self) -> GeoPhotoControlHandle:
        """Stop auto-playing."""
        self._ensure_active()
        self._widget.geophoto_stop()
        return self

    def clear(self) -> GeoPhotoControlHandle:
        """Clear loaded GeoPhoto trajectory and imagery data."""
        self._ensure_active()
        self._widget.geophoto_clear_data()
        return self

    def remove(self) -> None:
        """Remove the GeoPhoto control from the map."""
        self._widget.remove_geophoto_control()

    def __repr__(self) -> str:
        return (
            f"GeoPhotoControlHandle(widget={type(self._widget).__name__}, "
            f"exists={self.exists})"
        )


__all__ = [
    "AnimationHandle",
    "GeoPhotoControlHandle",
    "LayerHandle",
    "VideoLayerHandle",
]
