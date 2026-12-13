"""Synchronized multi-map linking and grid layouts across anymap-ts backends."""

from __future__ import annotations

import html as html_lib
import re
from pathlib import Path
from typing import Any

from .base import MapWidget

_SAFE_CSS_LENGTH_RE = re.compile(
    r"^(?:0|\d+(?:\.\d+)?(?:px|%|em|rem|vh|vw|vmin|vmax|ch|ex|cm|mm|in|pt|pc))$",
    re.IGNORECASE,
)


def _safe_css_length(value: object, fallback: str) -> str:
    """Validate a CSS length string strictly, returning ``fallback`` on invalid input."""
    cleaned = str(value or "").strip()
    if _SAFE_CSS_LENGTH_RE.fullmatch(cleaned):
        return cleaned
    return fallback


class MapLink:
    """Handle representing synchronized camera bindings between multiple maps.

    Call :meth:`unlink` (or use as a context manager) to detach all observers.
    """

    def __init__(
        self,
        maps: list[MapWidget],
        sync_center: bool = True,
        sync_zoom: bool = True,
        sync_bearing: bool = False,
        sync_pitch: bool = False,
    ) -> None:
        self._maps = list(maps)
        self._sync_center = sync_center
        self._sync_zoom = sync_zoom
        self._sync_bearing = sync_bearing
        self._sync_pitch = sync_pitch
        self._syncing = False
        self._unsubscribers: list[tuple[MapWidget, Any, str]] = []
        self._active = True
        self._bind()

    @property
    def active(self) -> bool:
        """Whether the link is currently active."""
        return self._active

    @property
    def maps(self) -> list[MapWidget]:
        """List of linked map widgets."""
        return list(self._maps)

    def _propagate(
        self,
        source: MapWidget,
        trait: str,
        value: Any,
    ) -> None:
        if self._syncing or not self._active:
            return
        self._syncing = True
        try:
            for target in self._maps:
                if target is source:
                    continue
                if trait in ("center", "current_center"):
                    if isinstance(value, (list, tuple)) and len(value) >= 2:
                        coords = [float(value[0]), float(value[1])]
                        cur = target.center
                        center_changed = (
                            not isinstance(cur, (list, tuple))
                            or len(cur) < 2
                            or abs(float(cur[0]) - coords[0]) > 1e-6
                            or abs(float(cur[1]) - coords[1]) > 1e-6
                        )
                        if center_changed:
                            with target.hold_sync():
                                target.center = coords
                                if self._sync_zoom and hasattr(source, "zoom"):
                                    src_z = (
                                        source.current_zoom
                                        if getattr(source, "current_center", None)
                                        else source.zoom
                                    )
                                    if isinstance(src_z, (int, float)):
                                        target.zoom = float(src_z)
                elif trait in ("zoom", "current_zoom"):
                    if isinstance(value, (int, float)):
                        z = float(value)
                        if abs(float(target.zoom) - z) > 1e-6:
                            target.zoom = z
                elif trait == "bearing" and hasattr(target, "bearing"):
                    if isinstance(value, (int, float)):
                        b = float(value)
                        if abs(float(getattr(target, "bearing", 0.0)) - b) > 1e-6:
                            setattr(target, "bearing", b)
                elif trait == "pitch" and hasattr(target, "pitch"):
                    if isinstance(value, (int, float)):
                        p = float(value)
                        if abs(float(getattr(target, "pitch", 0.0)) - p) > 1e-6:
                            setattr(target, "pitch", p)
        finally:
            self._syncing = False

    def _bind(self) -> None:
        for m in self._maps:
            if self._sync_center:
                for tname in ("center", "current_center"):
                    if m.has_trait(tname):
                        cb = self._make_cb(m, tname)
                        m.observe(cb, names=[tname])
                        self._unsubscribers.append((m, cb, tname))
            if self._sync_zoom:
                for tname in ("zoom", "current_zoom"):
                    if m.has_trait(tname):
                        cb = self._make_cb(m, tname)
                        m.observe(cb, names=[tname])
                        self._unsubscribers.append((m, cb, tname))
            if self._sync_bearing and m.has_trait("bearing"):
                cb = self._make_cb(m, "bearing")
                m.observe(cb, names=["bearing"])
                self._unsubscribers.append((m, cb, "bearing"))
            if self._sync_pitch and m.has_trait("pitch"):
                cb = self._make_cb(m, "pitch")
                m.observe(cb, names=["pitch"])
                self._unsubscribers.append((m, cb, "pitch"))

    def _make_cb(self, source: MapWidget, tname: str) -> Any:
        def _handler(change: dict[str, Any]) -> None:
            self._propagate(source, tname, change.get("new"))

        return _handler

    def unlink(self) -> None:
        """Detach all camera synchronization observers."""
        if not self._active:
            return
        self._active = False
        for widget, cb, tname in self._unsubscribers:
            try:
                widget.unobserve(cb, names=[tname])
            except Exception:
                pass
        self._unsubscribers.clear()

    def __enter__(self) -> MapLink:
        return self

    def __exit__(self, *args: object) -> None:
        self.unlink()


def link_maps(
    *maps: MapWidget,
    sync_center: bool = True,
    sync_zoom: bool = True,
    sync_bearing: bool = False,
    sync_pitch: bool = False,
) -> MapLink:
    """Synchronize camera state across two or more maps (even different backends).

    Args:
        *maps: Two or more :class:`~anymap_ts.base.MapWidget` instances.
        sync_center: Synchronize map center coordinates.
        sync_zoom: Synchronize zoom level.
        sync_bearing: Synchronize camera bearing (for backends with ``bearing``).
        sync_pitch: Synchronize camera pitch (for backends with ``pitch``).

    Returns:
        :class:`MapLink` handle supporting ``.unlink()``.
    """
    if len(maps) < 2:
        raise ValueError("link_maps() requires at least 2 map widgets.")
    return MapLink(
        list(maps),
        sync_center=sync_center,
        sync_zoom=sync_zoom,
        sync_bearing=sync_bearing,
        sync_pitch=sync_pitch,
    )


class GridMap:
    """Responsive MxN grid container for multiple (optionally linked) map widgets.

    Supports both interactive Jupyter display (via ``ipywidgets.GridBox``) and
    standalone HTML export via :meth:`to_html`.
    """

    def __init__(
        self,
        maps: list[MapWidget],
        columns: int = 2,
        sync: bool = True,
        sync_bearing: bool = False,
        sync_pitch: bool = False,
        cell_height: str = "400px",
        gap: str = "8px",
        titles: list[str] | None = None,
    ) -> None:
        if not maps:
            raise ValueError("GridMap requires at least one map widget.")
        self.maps = list(maps)
        self.columns = max(1, int(columns))
        self.cell_height = cell_height
        self.gap = gap
        self.titles = titles or []
        self._link: MapLink | None = None
        if sync and len(self.maps) >= 2:
            self._link = link_maps(
                *self.maps,
                sync_center=True,
                sync_zoom=True,
                sync_bearing=sync_bearing,
                sync_pitch=sync_pitch,
            )

    @property
    def link(self) -> MapLink | None:
        """Active :class:`MapLink` handle, or ``None`` if unsynced."""
        return self._link

    def unlink(self) -> None:
        """Stop camera synchronization between grid cells."""
        if self._link is not None:
            self._link.unlink()

    def to_widget(self) -> Any:
        """Build an ``ipywidgets.GridBox`` for live Jupyter display."""
        import ipywidgets as widgets

        for m in self.maps:
            m.height = self.cell_height
            m.width = "100%"
        template = " ".join(["1fr"] * self.columns)
        return widgets.GridBox(
            children=self.maps,
            layout=widgets.Layout(
                width="100%",
                grid_template_columns=template,
                grid_gap=self.gap,
            ),
        )

    def _ipython_display_(self) -> None:
        from IPython.display import display

        display(self.to_widget())

    def to_html(
        self,
        filepath: str | Path | None = None,
        title: str = "Linked Multi-Map View",
        use_cdn: bool | None = None,
        cdn_url: str | None = None,
    ) -> str | None:
        """Export the full grid layout to a standalone HTML file using sandboxed iframes."""
        escaped_title = html_lib.escape(title)
        cells: list[str] = []
        for idx, m in enumerate(self.maps):
            sub_html = (
                m.to_html(title=f"Map {idx + 1}", use_cdn=use_cdn, cdn_url=cdn_url)
                or ""
            )
            srcdoc = html_lib.escape(sub_html, quote=True)
            header = ""
            if idx < len(self.titles) and self.titles[idx]:
                header = (
                    f'<div class="grid-title">{html_lib.escape(self.titles[idx])}</div>'
                )
            sandbox_tokens = (
                "allow-scripts allow-same-origin"
                if m._backend_name() == "keplergl"
                else "allow-scripts"
            )
            cells.append(
                f'<div class="grid-cell">{header}'
                f'<iframe srcdoc="{srcdoc}" sandbox="{sandbox_tokens}" title="Map {idx + 1}"></iframe></div>'
            )

        doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{escaped_title}</title>
  <style>
    * {{ margin: 0; padding: 0; box-sizing: border-box; }}
    html, body {{ width: 100%; height: 100%; background: #0f172a; font-family: system-ui, sans-serif; }}
    .grid-wrap {{
      display: grid;
      grid-template-columns: repeat({self.columns}, minmax(0, 1fr));
      gap: {_safe_css_length(self.gap, "8px")};
      padding: {_safe_css_length(self.gap, "8px")};
      width: 100%;
      min-height: 100%;
    }}
    .grid-cell {{
      display: flex;
      flex-direction: column;
      height: {_safe_css_length(self.cell_height, "400px")};
      background: #1e293b;
      border-radius: 8px;
      overflow: hidden;
      border: 1px solid rgba(255,255,255,0.1);
    }}
    .grid-title {{
      padding: 6px 10px;
      font-size: 13px;
      font-weight: 600;
      color: #f8fafc;
      background: rgba(15, 23, 42, 0.9);
    }}
    .grid-cell iframe {{
      flex: 1;
      width: 100%;
      border: 0;
    }}
  </style>
</head>
<body>
  <div class="grid-wrap">
    {"".join(cells)}
  </div>
</body>
</html>"""

        if filepath is not None:
            Path(filepath).write_text(doc, encoding="utf-8")
            return None
        return doc


__all__ = ["GridMap", "MapLink", "link_maps"]
