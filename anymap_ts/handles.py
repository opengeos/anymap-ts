"""Fluent LayerHandle objects for managing individual map layers."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .base import MapWidget


class LayerHandle:
    """Fluent handle bound to a specific layer on a :class:`MapWidget`.

    Allows chaining operations on a layer without repeatedly passing string IDs::

        handle = m.layer("cities")
        handle.set_opacity(0.7).set_visibility(True)

    Implements ``__str__`` and ``__eq__`` against strings so it can also be
    passed anywhere a layer ID string is expected.
    """

    def __init__(self, widget: MapWidget, layer_id: str) -> None:
        self._widget = widget
        self._layer_id = layer_id

    @property
    def id(self) -> str:
        """The underlying layer identifier."""
        return self._layer_id

    @property
    def widget(self) -> MapWidget:
        """The parent map widget."""
        return self._widget

    @property
    def config(self) -> dict[str, Any] | None:
        """Current layer metadata stored on the widget, if available."""
        layers = getattr(self._widget, "_layers", {})
        if isinstance(layers, dict) and self._layer_id in layers:
            val = layers.get(self._layer_id)
            return dict(val) if isinstance(val, dict) else None
        deck_layers = getattr(self._widget, "_deck_layers", {})
        if isinstance(deck_layers, dict) and self._layer_id in deck_layers:
            val = deck_layers.get(self._layer_id)
            return dict(val) if isinstance(val, dict) else None
        return None

    @property
    def exists(self) -> bool:
        """Whether this layer is currently registered on the parent widget."""
        layers = getattr(self._widget, "_layers", {})
        if isinstance(layers, dict) and self._layer_id in layers:
            return True
        deck_layers = getattr(self._widget, "_deck_layers", {})
        if isinstance(deck_layers, dict) and self._layer_id in deck_layers:
            return True
        return False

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

    def move_before(self, before_id: str | None = None) -> LayerHandle:
        """Reorder this layer before another layer (or to top if None)."""
        if hasattr(self._widget, "move_layer"):
            self._widget.move_layer(self._layer_id, before_id)
        else:
            self._widget.call_js_method("moveLayer", self._layer_id, before_id)
        return self

    def zoom_to(self, padding: int = 50, duration: int = 1000) -> LayerHandle:
        """Fit the map viewport to this layer's bounds if known."""
        if hasattr(self._widget, "zoom_to_layer"):
            self._widget.zoom_to_layer(self._layer_id)
            return self
        cfg = self.config or {}
        bounds = cfg.get("bounds")
        if bounds:
            self._widget.fit_bounds(bounds, padding=padding, duration=duration)
        else:
            self._widget.call_js_method(
                "zoomToLayer", self._layer_id, padding=padding, duration=duration
            )
        return self

    def remove(self) -> None:
        """Remove this layer from the map."""
        if hasattr(self._widget, "remove_layer"):
            self._widget.remove_layer(self._layer_id)
        else:
            self._widget.call_js_method("removeLayer", self._layer_id)

    def __str__(self) -> str:
        return self._layer_id

    def __repr__(self) -> str:
        return f"LayerHandle(layer_id={self._layer_id!r}, widget={type(self._widget).__name__})"

    def __eq__(self, other: object) -> bool:
        if isinstance(other, LayerHandle):
            return self._layer_id == other._layer_id and self._widget is other._widget
        if isinstance(other, str):
            return self._layer_id == other
        return NotImplemented

    def __hash__(self) -> int:
        return hash(self._layer_id)
