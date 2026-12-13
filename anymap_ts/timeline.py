"""Unified spatiotemporal animation engine and GIF/frame export helpers."""

from __future__ import annotations

import contextlib
import shutil
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .base import MapWidget

if TYPE_CHECKING:
    from .export import HeadlessRenderer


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
        if labels:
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
        self._has_applied_step = False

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
        self._has_applied_step = True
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

    def export_gif(
        self,
        output_path: str | Path,
        *,
        width: int = 960,
        height: int = 600,
        duration_ms: int | None = None,
        loop: int = 0,
        wait_ms: int = 1000,
        renderer: HeadlessRenderer | None = None,
        frame_renderer: (
            Callable[[MapWidget, int, Any, Path], Path | None] | None
        ) = None,
        use_cdn: bool | None = False,
        cdn_url: str | None = None,
        title: str | None = None,
    ) -> Path:
        """Capture every timeline step and stitch frames into an animated GIF."""
        return export_timeline_gif(
            self.widget,
            self,
            output_path,
            width=width,
            height=height,
            duration_ms=self.interval_ms if duration_ms is None else duration_ms,
            loop=loop,
            wait_ms=wait_ms,
            renderer=renderer,
            frame_renderer=frame_renderer,
            use_cdn=use_cdn,
            cdn_url=cdn_url,
            title=title,
        )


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


def _stitch_frames_to_gif(
    frame_paths: Sequence[str | Path],
    output_path: str | Path,
    *,
    duration_ms: int,
    loop: int = 0,
) -> Path:
    """Open image frames with context managers and save them as an animated GIF."""
    if not frame_paths:
        raise ValueError("frame_paths must contain at least one image path")
    from PIL import Image

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    safe_duration = max(20, int(duration_ms))
    safe_loop = max(0, int(loop))

    converted: list[Any] = []
    try:
        for fp in frame_paths:
            with Image.open(Path(fp)) as src:
                converted.append(
                    src.convert("RGB").convert("P", palette=Image.Palette.ADAPTIVE)
                )
        converted[0].save(
            out,
            save_all=True,
            append_images=converted[1:],
            duration=safe_duration,
            loop=safe_loop,
            optimize=True,
        )
    finally:
        for img in converted:
            img.close()
    return out


def export_animation(
    frame_paths: Sequence[str | Path],
    output_path: str | Path,
    fps: float = 4.0,
    loop: int = 0,
) -> Path:
    """Assemble PNG/JPEG frames into an animated GIF file."""
    duration_ms = max(20, int(round(1000.0 / max(fps, 0.1))))
    return _stitch_frames_to_gif(
        frame_paths,
        output_path,
        duration_ms=duration_ms,
        loop=loop,
    )


def export_timeline_gif(
    widget: MapWidget,
    controller: TimelineController,
    output_path: str | Path,
    *,
    width: int = 960,
    height: int = 600,
    duration_ms: int = 500,
    loop: int = 0,
    wait_ms: int = 1000,
    renderer: HeadlessRenderer | None = None,
    frame_renderer: Callable[[MapWidget, int, Any, Path], Path | None] | None = None,
    use_cdn: bool | None = False,
    cdn_url: str | None = None,
    title: str | None = None,
) -> Path:
    """Step through every step of ``controller`` and export an animated GIF.

    Reuses a single :class:`~anymap_ts.export.HeadlessRenderer` Chromium session
    across all frames unless ``renderer`` or a custom ``frame_renderer`` callback
    is supplied.

    Args:
        widget: Map widget to capture on each step.
        controller: :class:`TimelineController` defining the temporal steps.
        output_path: Destination ``.gif`` file path.
        width: Capture viewport width in pixels.
        height: Capture viewport height in pixels.
        duration_ms: Delay per frame in milliseconds (minimum 20 ms).
        loop: GIF loop count (``0`` loops forever).
        wait_ms: Settle delay in milliseconds per frame for Chromium rendering.
        renderer: Optional pre-opened :class:`HeadlessRenderer` pool to reuse.
        frame_renderer: Optional custom callback
            ``(widget, index, step_value, frame_path) -> Path | None`` for custom
            or test frame capture without launching Chromium.
        use_cdn: Optional CDN mode override for HTML capture.
        cdn_url: Optional custom CDN base URL for HTML capture.
        title: Optional HTML document title override for captured frames.

    Returns:
        Output :class:`pathlib.Path` to the written GIF file.
    """
    from .export import (
        HeadlessRenderer,
        _render_html_for_capture,
        _validate_viewport_dimensions,
    )

    if widget is not controller.widget:
        raise ValueError(
            "widget does not belong to the supplied TimelineController; "
            "pass controller.widget or call controller.export_gif()."
        )
    if not controller.steps:
        raise ValueError("TimelineController must contain at least one step")
    w, h = _validate_viewport_dimensions(width, height)
    original_index = controller.current_index
    was_applied = bool(getattr(controller, "_has_applied_step", False))
    had_js_calls = hasattr(widget, "_js_calls")
    original_js_calls = list(widget._js_calls) if had_js_calls else None
    had_layers = hasattr(widget, "_layers")
    original_layers = dict(widget._layers) if had_layers else None

    prev_filter_found = False
    prev_filter_value: Any = None
    if (
        controller.mode == "filter"
        and controller.target_layer
        and original_js_calls is not None
    ):
        for call in original_js_calls:
            if not isinstance(call, dict) or call.get("method") != "setFilter":
                continue
            kw = call.get("kwargs") or {}
            args = call.get("args") or []
            lid = kw.get("layerId") or (args[0] if args else None)
            if lid == controller.target_layer:
                prev_filter_found = True
                prev_filter_value = (
                    kw.get("filter")
                    if "filter" in kw
                    else (args[1] if len(args) > 1 else None)
                )

    captured_paths: list[Path] = []

    with tempfile.TemporaryDirectory(prefix="anymap_timeline_gif_") as tmpdir:
        tmp_root = Path(tmpdir)
        try:
            if frame_renderer is not None:
                for idx, step in enumerate(controller.steps):
                    controller.set_step(idx)
                    frame_path = tmp_root / f"frame_{idx:05d}.png"
                    returned = frame_renderer(widget, idx, step, frame_path)
                    final_path = Path(returned) if returned is not None else frame_path
                    if not final_path.exists():
                        raise FileNotFoundError(
                            f"frame_renderer did not create expected frame at {final_path}"
                        )
                    if final_path.resolve() != frame_path.resolve():
                        suffix = final_path.suffix or ".png"
                        snapshot_path = tmp_root / f"snapshot_{idx:05d}{suffix}"
                        shutil.copy2(final_path, snapshot_path)
                        captured_paths.append(snapshot_path)
                    else:
                        captured_paths.append(frame_path)
            else:
                with contextlib.ExitStack() as stack:
                    active_renderer = (
                        renderer
                        if renderer is not None
                        else stack.enter_context(HeadlessRenderer())
                    )
                    for idx, _step in enumerate(controller.steps):
                        controller.set_step(idx)
                        frame_title = title or controller.labels[idx]
                        raw_html = _render_html_for_capture(
                            widget,
                            title=frame_title,
                            use_cdn=use_cdn,
                            cdn_url=cdn_url,
                        )
                        frame_path = tmp_root / f"frame_{idx:05d}.png"
                        active_renderer.render_image(
                            raw_html,
                            frame_path,
                            width=w,
                            height=h,
                            wait_ms=wait_ms,
                        )
                        captured_paths.append(frame_path)

            return _stitch_frames_to_gif(
                captured_paths,
                output_path,
                duration_ms=duration_ms,
                loop=loop,
            )
        finally:
            controller._current_index = original_index
            controller._has_applied_step = was_applied
            if had_js_calls and original_js_calls is not None:
                widget._js_calls = original_js_calls
            if had_layers and original_layers is not None:
                widget._layers = original_layers
            # If the widget is attached to a live frontend comm, send a non-recorded
            # compensating filter/step update so the displayed map matches restored Python state.
            if (
                getattr(widget, "comm", None) is not None
                and hasattr(widget, "send")
                and hasattr(widget, "_build_js_call")
            ):
                if controller.mode == "filter" and controller.target_layer:
                    restore_call = widget._build_js_call(
                        "setFilter",
                        (),
                        {
                            "layerId": controller.target_layer,
                            "filter": prev_filter_value if prev_filter_found else None,
                        },
                    )
                    widget.send({"type": "js_call", "call": restore_call})
                if was_applied:
                    step_call = widget._build_js_call(
                        "setTimeControlStep",
                        (),
                        {
                            "index": original_index,
                            "value": controller.steps[original_index],
                            "label": controller.labels[original_index],
                        },
                    )
                    widget.send({"type": "js_call", "call": step_call})


__all__ = [
    "TimelineController",
    "add_time_control",
    "export_animation",
    "export_timeline_gif",
]
