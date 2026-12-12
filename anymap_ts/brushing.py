"""Universal reactive brushing and cross-filtering links across maps and widgets."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any


class BrushLink:
    """Bidirectional brushing link synchronizing hover, selection, and viewport traits.

    Works across any combination of ``MapWidget`` subclasses (MapLibre, DeckGL,
    Leaflet, OpenLayers, Mapbox, Cesium, KeplerGL) and external ``traitlets`` /
    ``anywidget`` chart widgets exposing ``hovered_feature`` or ``selected_features``.
    """

    def __init__(
        self,
        widgets: Sequence[Any],
        sync_hover: bool = True,
        sync_selection: bool = True,
        sync_viewport: bool = False,
        on_selection_change: Callable[[list[dict[str, Any]], Any], None] | None = None,
        on_hover_change: Callable[[dict[str, Any], Any], None] | None = None,
    ) -> None:
        if len(widgets) < 2 and on_selection_change is None and on_hover_change is None:
            raise ValueError("link_brushing requires at least 2 widgets or a callback")
        self._widgets = list(widgets)
        self._sync_hover = sync_hover
        self._sync_selection = sync_selection
        self._sync_viewport = sync_viewport
        self._on_selection_change = on_selection_change
        self._on_hover_change = on_hover_change
        self._syncing = False
        self._observers: list[tuple[Any, Callable[..., Any], str]] = []
        self._bind()

    def _bind(self) -> None:
        traits_to_sync: list[str] = []
        if self._sync_hover:
            traits_to_sync.append("hovered_feature")
        if self._sync_selection:
            traits_to_sync.append("selected_features")
        if self._sync_viewport:
            traits_to_sync.append("viewport_bounds")

        for widget in self._widgets:
            for trait_name in traits_to_sync:
                if not hasattr(widget, "observe") or not hasattr(widget, trait_name):
                    continue

                def _make_handler(
                    src: Any, tname: str
                ) -> Callable[[dict[str, Any]], None]:
                    def _handler(change: dict[str, Any]) -> None:
                        if self._syncing:
                            return
                        new_val = change.get("new")
                        self._syncing = True
                        try:
                            for peer in self._widgets:
                                if peer is src or not hasattr(peer, tname):
                                    continue
                                if tname == "hovered_feature":
                                    setattr(peer, tname, dict(new_val or {}))
                                elif tname == "selected_features":
                                    sel_list = list(new_val or [])
                                    set_sel = getattr(
                                        peer, "set_selected_features", None
                                    )
                                    if callable(set_sel):
                                        set_sel(sel_list)
                                    else:
                                        setattr(peer, tname, sel_list)
                                elif tname == "viewport_bounds":
                                    bounds_list = list(new_val or [])
                                    old_peer = getattr(peer, tname, None)
                                    is_near_equal_bbox = (
                                        isinstance(old_peer, list)
                                        and len(old_peer) == 4
                                        and len(bounds_list) == 4
                                        and all(
                                            abs(float(a) - float(b)) < 1e-5
                                            for a, b in zip(old_peer, bounds_list)
                                        )
                                    )
                                    if is_near_equal_bbox:
                                        continue
                                    setattr(peer, tname, bounds_list)
                                    if len(bounds_list) == 4 and callable(
                                        getattr(peer, "fit_bounds", None)
                                    ):
                                        peer.fit_bounds(bounds_list, duration=0)
                                elif isinstance(new_val, list):
                                    setattr(peer, tname, list(new_val))
                                elif isinstance(new_val, dict):
                                    setattr(peer, tname, dict(new_val))
                                elif new_val is not None:
                                    setattr(peer, tname, new_val)
                            if (
                                tname == "selected_features"
                                and self._on_selection_change
                            ):
                                self._on_selection_change(list(new_val or []), src)
                            elif tname == "hovered_feature" and self._on_hover_change:
                                self._on_hover_change(dict(new_val or {}), src)
                        finally:
                            self._syncing = False

                    return _handler

                handler = _make_handler(widget, trait_name)
                widget.observe(handler, names=[trait_name])
                self._observers.append((widget, handler, trait_name))

    def unlink(self) -> None:
        """Detach all brushing trait observers cleanly."""
        for widget, handler, trait_name in self._observers:
            try:
                widget.unobserve(handler, names=[trait_name])
            except Exception:
                pass
        self._observers.clear()

    @property
    def active(self) -> bool:
        """Return whether brushing observers are currently attached."""
        return len(self._observers) > 0


def link_brushing(
    widgets: Sequence[Any],
    sync_hover: bool = True,
    sync_selection: bool = True,
    sync_viewport: bool = False,
    on_selection_change: Callable[[list[dict[str, Any]], Any], None] | None = None,
    on_hover_change: Callable[[dict[str, Any], Any], None] | None = None,
) -> BrushLink:
    """Link ``hovered_feature``, ``selected_features``, and optional ``viewport_bounds`` across widgets."""
    return BrushLink(
        widgets=widgets,
        sync_hover=sync_hover,
        sync_selection=sync_selection,
        sync_viewport=sync_viewport,
        on_selection_change=on_selection_change,
        on_hover_change=on_hover_change,
    )


__all__ = ["BrushLink", "link_brushing"]
