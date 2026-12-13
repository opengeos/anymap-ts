"""Unified spatiotemporal animation engine and GIF/frame export helpers."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from .base import MapWidget


class TimelineController:
    """Unified controller driving temporal playback across map backends.

    Supports vector property filtering, Zarr time slices, Cesium simulation
    clock updates, DeckGL TripsLayer time, and custom Python step callbacks.
    """

    def __init__(
        self,
        widget: MapWidget,
        steps: list[Any],
        labels: list[str] | None = None,
        target_layer: str | None = None,
        time_property: str | None = None,
        mode: str = "filter",
        interval_ms: int = 500,
        loop: bool = True,
        on_step: Callable[[int, Any], None] | None = None,
    ) -> None:
        if not steps:
            raise ValueError("TimelineController requires at least one time step.")
        self.widget = widget
        self.steps = list(steps)
        if labels is not None:
            if len(labels) != len(self.steps):
                raise ValueError(
                    f"labels length ({len(labels)}) must match steps length ({len(self.steps)})."
                )
            self.labels = list(labels)
        else:
            self.labels = [str(s) for s in self.steps]
        self.target_layer = target_layer
        self.time_property = time_property
        self.mode = mode
        self.interval_ms = int(interval_ms)
        self.loop = loop
        self._on_step = on_step
        self._current_index = 0

    @property
    def current_index(self) -> int:
        return self._current_index

    @property
    def current_step(self) -> Any:
        return self.steps[self._current_index]

    def set_step(self, index: int) -> Any:
        """Jump to a specific time step index and update the map widget."""
        idx = (
            int(index) % len(self.steps)
            if self.loop
            else max(0, min(len(self.steps) - 1, int(index)))
        )
        self._current_index = idx
        val = self.steps[idx]

        if self.mode == "filter" and self.target_layer and self.time_property:
            if hasattr(self.widget, "set_filter"):
                self.widget.set_filter(
                    self.target_layer, ["<=", ["get", self.time_property], val]
                )
        elif self.mode == "trips" and hasattr(self.widget, "set_trips_time"):
            if self.target_layer:
                self.widget.set_trips_time(self.target_layer, float(val))
            else:
                self.widget.call_js_method("setTripsTime", currentTime=float(val))
        elif self.mode == "cesium_clock" and hasattr(self.widget, "set_clock"):
            self.widget.set_clock(current_time=str(val), should_animate=False)
        elif (
            self.mode == "zarr"
            and self.target_layer
            and hasattr(self.widget, "update_zarr_layer")
        ):
            self.widget.update_zarr_layer(
                self.target_layer, selector={self.time_property or "time": val}
            )

        self.widget.call_js_method(
            "setTimeControlStep",
            index=idx,
            value=val,
            label=self.labels[idx],
        )
        if self._on_step is not None:
            self._on_step(idx, val)
        return val

    def next_step(self) -> Any:
        """Advance to the next step."""
        return self.set_step(self._current_index + 1)

    def prev_step(self) -> Any:
        """Step backward by one frame."""
        return self.set_step(self._current_index - 1)


def add_time_control(
    widget: MapWidget,
    steps: list[Any],
    labels: list[str] | None = None,
    target_layer: str | None = None,
    time_property: str | None = None,
    mode: str = "filter",
    interval_ms: int = 500,
    loop: bool = True,
    position: str = "bottom-left",
    on_step: Callable[[int, Any], None] | None = None,
) -> TimelineController:
    """Attach a unified spatiotemporal playback bar to any map widget."""
    ctrl = TimelineController(
        widget=widget,
        steps=steps,
        labels=labels,
        target_layer=target_layer,
        time_property=time_property,
        mode=mode,
        interval_ms=interval_ms,
        loop=loop,
        on_step=on_step,
    )
    widget.call_js_method(
        "addUnifiedTimeControl",
        steps=ctrl.steps,
        labels=ctrl.labels,
        targetLayer=target_layer,
        timeProperty=time_property,
        mode=mode,
        intervalMs=ctrl.interval_ms,
        loop=loop,
        position=position,
    )
    # Retire any previously registered time_control_change callback on this widget
    prev_cb = getattr(widget, "_timeline_event_cb", None)
    if prev_cb is not None and hasattr(widget, "_event_handlers"):
        handlers = widget._event_handlers.get("time_control_change")
        if isinstance(handlers, list) and prev_cb in handlers:
            handlers.remove(prev_cb)

    def _on_time_event(data: Any) -> None:
        if isinstance(data, dict):
            ctrl.set_step(int(data.get("index", 0)))

    widget._timeline_event_cb = _on_time_event  # type: ignore[attr-defined]
    widget.on_map_event("time_control_change", _on_time_event)
    # Apply the initial step immediately so filter/opacity/callback state matches the bar
    ctrl.set_step(0)
    return ctrl


def export_animation(
    frame_paths: list[str | Path],
    output_path: str | Path,
    fps: float = 4.0,
    loop: int = 0,
) -> Path:
    """Assemble PNG/JPEG frames into an animated GIF file."""
    if not frame_paths:
        raise ValueError("frame_paths must contain at least one image path")
    from PIL import Image

    out = Path(output_path)
    frames = []
    try:
        for p in frame_paths:
            with Image.open(Path(p)) as im:
                frames.append(im.convert("RGBA"))
        duration_ms = max(20, int(round(1000.0 / max(fps, 0.1))))
        frames[0].save(
            out,
            save_all=True,
            append_images=frames[1:],
            duration=duration_ms,
            loop=loop,
            optimize=True,
        )
    finally:
        for img in frames:
            img.close()
    return out


__all__ = ["TimelineController", "add_time_control", "export_animation"]
