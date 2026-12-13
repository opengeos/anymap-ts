"""Publication-grade cartographic PrintLayout composer with native SVG & HTML export."""

from __future__ import annotations

import html as html_lib
import math
from pathlib import Path
from typing import Any

from .export import _safe_css_color


def compute_scale_bar(
    lat: float,
    zoom: float,
    max_width_px: int = 140,
    units: str = "metric",
) -> dict[str, Any]:
    """Compute a crisp cartographic scale bar from latitude and Web Mercator zoom.

    Returns:
        Dictionary with ``width_px``, ``distance``, ``unit``, ``label``, and
        ``meters_per_pixel``.
    """
    cos_lat = max(0.05, math.cos(math.radians(max(-85.0, min(85.0, float(lat))))))
    meters_per_px = 156543.03392 * cos_lat / (2.0 ** float(zoom))
    max_meters = meters_per_px * max(40, int(max_width_px))

    if units.lower() == "imperial":
        max_feet = max_meters * 3.28084
        if max_feet >= 5280.0:
            raw_val = max_feet / 5280.0
            unit = "mi"
            factor_m = 1609.344
        else:
            raw_val = max_feet
            unit = "ft"
            factor_m = 0.3048
    else:
        if max_meters >= 1000.0:
            raw_val = max_meters / 1000.0
            unit = "km"
            factor_m = 1000.0
        else:
            raw_val = max_meters
            unit = "m"
            factor_m = 1.0

    # Round down to a nice 1 / 2 / 5 * 10^k cartographic step
    exponent = math.floor(math.log10(max(1e-6, raw_val)))
    base = 10.0**exponent
    nice = base
    for mult in (5.0, 2.0, 1.0):
        if mult * base <= raw_val:
            nice = mult * base
            break

    width_px = max(24, round((nice * factor_m) / meters_per_px))
    nice_str = (
        f"{int(nice)}" if nice >= 1 and abs(nice - round(nice)) < 1e-6 else f"{nice:g}"
    )
    return {
        "width_px": width_px,
        "distance": nice,
        "unit": unit,
        "label": f"{nice_str} {unit}",
        "meters_per_pixel": round(meters_per_px, 4),
    }


def _format_coord(val: float, is_lat: bool) -> str:
    hemi = ("N" if val >= 0 else "S") if is_lat else ("E" if val >= 0 else "W")
    return f"{abs(val):.2f}°{hemi}"


def build_graticule_svg(
    bounds: list[float] | tuple[float, float, float, float],
    x: float,
    y: float,
    width: float,
    height: float,
    ticks: int = 4,
) -> str:
    """Build crisp SVG coordinate graticule lines and degree labels around a map frame."""
    west, south, east, north = (float(b) for b in bounds)
    n_ticks = max(2, int(ticks))
    parts: list[str] = [
        '<g class="anymap-graticule" font-family="sans-serif" font-size="10" fill="#475569">'
    ]

    for i in range(n_ticks + 1):
        t = i / n_ticks
        gx = x + t * width
        lon = west + t * (east - west)
        parts.append(
            f'<line x1="{gx:.1f}" y1="{y:.1f}" x2="{gx:.1f}" y2="{y + height:.1f}" '
            f'stroke="#94a3b8" stroke-width="0.6" stroke-dasharray="3 3" opacity="0.55" />'
        )
        parts.append(
            f'<text x="{gx:.1f}" y="{y + height + 14:.1f}" text-anchor="middle">{html_lib.escape(_format_coord(lon, False))}</text>'
        )

        gy = y + (1.0 - t) * height
        lat = south + t * (north - south)
        parts.append(
            f'<line x1="{x:.1f}" y1="{gy:.1f}" x2="{x + width:.1f}" y2="{gy:.1f}" '
            f'stroke="#94a3b8" stroke-width="0.6" stroke-dasharray="3 3" opacity="0.55" />'
        )
        parts.append(
            f'<text x="{x - 6:.1f}" y="{gy + 3:.1f}" text-anchor="end">{html_lib.escape(_format_coord(lat, True))}</text>'
        )

    parts.append("</g>")
    return "\n".join(parts)


def build_inset_locator_svg(
    bounds: list[float] | tuple[float, float, float, float],
    x: float,
    y: float,
    width: float = 130.0,
    height: float = 72.0,
) -> str:
    """Render a vector world-locator inset map highlighting the viewport bounds."""
    west, south, east, north = (float(b) for b in bounds)
    px0 = x + ((max(-180.0, min(180.0, west)) + 180.0) / 360.0) * width
    px1 = x + ((max(-180.0, min(180.0, east)) + 180.0) / 360.0) * width
    py0 = y + ((90.0 - max(-90.0, min(90.0, north))) / 180.0) * height
    py1 = y + ((90.0 - max(-90.0, min(90.0, south))) / 180.0) * height
    rw = max(5.0, px1 - px0)
    rh = max(5.0, py1 - py0)
    cx = (px0 + px1) / 2.0
    cy = (py0 + py1) / 2.0

    return f"""<g class="anymap-inset-map">
  <rect x="{x:.1f}" y="{y:.1f}" width="{width:.1f}" height="{height:.1f}" rx="4" fill="#e2e8f0" stroke="#334155" stroke-width="1" />
  <line x1="{x:.1f}" y1="{y + height / 2:.1f}" x2="{x + width:.1f}" y2="{y + height / 2:.1f}" stroke="#94a3b8" stroke-width="0.5" />
  <line x1="{x + width / 2:.1f}" y1="{y:.1f}" x2="{x + width / 2:.1f}" y2="{y + height:.1f}" stroke="#94a3b8" stroke-width="0.5" />
  <rect x="{cx - rw / 2:.1f}" y="{cy - rh / 2:.1f}" width="{rw:.1f}" height="{rh:.1f}" fill="rgba(239,68,68,0.28)" stroke="#dc2626" stroke-width="1.6" />
  <text x="{x + 5:.1f}" y="{y + height - 5:.1f}" font-family="sans-serif" font-size="8" fill="#334155">Locator Inset</text>
</g>"""


def _extract_map_geojson_layers(
    map_obj: Any,
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Extract inline GeoJSON FeatureCollections and paint dicts from a MapWidget."""
    results: list[tuple[dict[str, Any], dict[str, Any]]] = []
    calls = (
        map_obj._get_compacted_js_calls()
        if hasattr(map_obj, "_get_compacted_js_calls")
        else getattr(map_obj, "_js_calls", [])
    )
    for call in calls or []:
        if not isinstance(call, dict):
            continue
        method = call.get("method", "")
        kw = call.get("kwargs") or {}
        if method in ("addGeoJSON", "addVector", "addSource"):
            data = kw.get("data")
            if isinstance(data, dict) and data.get("type") in (
                "FeatureCollection",
                "Feature",
            ):
                fc: dict[str, Any] = (
                    data
                    if data.get("type") == "FeatureCollection"
                    else {"type": "FeatureCollection", "features": [data]}
                )
                raw_paint = kw.get("paint")
                paint: dict[str, Any] = raw_paint if isinstance(raw_paint, dict) else {}
                results.append((fc, paint))
    return results


def _project_point_to_svg(
    lng: float,
    lat: float,
    bounds: list[float],
    x: float,
    y: float,
    width: float,
    height: float,
) -> tuple[float, float]:
    west, south, east, north = bounds
    span_x = max(1e-9, east - west)
    span_y = max(1e-9, north - south)
    px = x + ((lng - west) / span_x) * width
    py = y + ((north - lat) / span_y) * height
    return px, py


def _render_geojson_to_svg(
    layers: list[tuple[dict[str, Any], dict[str, Any]]],
    bounds: list[float],
    x: float,
    y: float,
    width: float,
    height: float,
    clip_id: str,
) -> str:
    """Project GeoJSON vector features into clipped SVG elements inside a cell."""
    if not layers:
        return ""
    elems: list[str] = [
        f'  <defs><clipPath id="{clip_id}"><rect x="{x:.1f}" y="{y:.1f}" width="{width:.1f}" height="{height:.1f}" /></clipPath></defs>',
        f'  <g class="anymap-svg-vectors" clip-path="url(#{clip_id})">',
    ]
    for fc, paint in layers:
        raw_fill = paint.get("fill-color") or paint.get("circle-color")
        fill_color = html_lib.escape(
            raw_fill if isinstance(raw_fill, str) else "#2563eb"
        )
        raw_stroke = paint.get("line-color") or paint.get("fill-outline-color")
        stroke_color = html_lib.escape(
            raw_stroke if isinstance(raw_stroke, str) else "#1e293b"
        )
        opacity = 0.75
        for key in ("fill-opacity", "circle-opacity", "line-opacity"):
            val = paint.get(key)
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                opacity = float(val)
                break
        for feat in fc.get("features") or []:
            geom = feat.get("geometry") or {}
            gtype = geom.get("type")
            coords = geom.get("coordinates")
            if not coords:
                continue
            if gtype == "Point":
                px, py = _project_point_to_svg(
                    float(coords[0]), float(coords[1]), bounds, x, y, width, height
                )
                elems.append(
                    f'    <circle cx="{px:.1f}" cy="{py:.1f}" r="4" fill="{fill_color}" fill-opacity="{opacity:.2f}" stroke="#ffffff" stroke-width="1" />'
                )
            elif gtype == "MultiPoint":
                for pt in coords:
                    px, py = _project_point_to_svg(
                        float(pt[0]), float(pt[1]), bounds, x, y, width, height
                    )
                    elems.append(
                        f'    <circle cx="{px:.1f}" cy="{py:.1f}" r="4" fill="{fill_color}" fill-opacity="{opacity:.2f}" stroke="#ffffff" stroke-width="1" />'
                    )
            elif gtype in ("LineString", "MultiLineString"):
                lines = [coords] if gtype == "LineString" else coords
                for line in lines:
                    pts = " ".join(
                        f"{px:.1f},{py:.1f}"
                        for pt in line
                        for px, py in [
                            _project_point_to_svg(
                                float(pt[0]), float(pt[1]), bounds, x, y, width, height
                            )
                        ]
                    )
                    if pts:
                        elems.append(
                            f'    <polyline points="{pts}" fill="none" stroke="{stroke_color}" stroke-width="1.8" stroke-opacity="{opacity:.2f}" />'
                        )
            elif gtype in ("Polygon", "MultiPolygon"):
                polys = [coords] if gtype == "Polygon" else coords
                for poly in polys:
                    if not poly:
                        continue
                    ring = poly[0]
                    pts = " ".join(
                        f"{px:.1f},{py:.1f}"
                        for pt in ring
                        for px, py in [
                            _project_point_to_svg(
                                float(pt[0]), float(pt[1]), bounds, x, y, width, height
                            )
                        ]
                    )
                    if pts:
                        elems.append(
                            f'    <polygon points="{pts}" fill="{fill_color}" fill-opacity="{opacity:.2f}" stroke="{stroke_color}" stroke-width="1" />'
                        )
    elems.append("  </g>")
    return "\n".join(elems)


def _resolved_bounds_for_map(
    map_obj: Any, explicit_bounds: list[float] | None = None
) -> list[float]:
    if explicit_bounds and len(explicit_bounds) == 4:
        return [float(x) for x in explicit_bounds]
    live = getattr(map_obj, "current_bounds", None)
    if live and len(live) == 4:
        return [float(x) for x in live]
    center = getattr(map_obj, "current_center", None) or getattr(
        map_obj, "center", [0.0, 0.0]
    )
    has_live = bool(getattr(map_obj, "current_center", None))
    raw_zoom = (
        getattr(map_obj, "current_zoom", None)
        if has_live and getattr(map_obj, "current_zoom", None) is not None
        else getattr(map_obj, "zoom", None)
    )
    zoom = 4.0 if raw_zoom is None else float(raw_zoom)
    lng, lat = float(center[0]), float(center[1])
    span = max(0.02, 360.0 / (2.0**zoom))
    return [
        max(-180.0, lng - span),
        max(-85.0, lat - span * 0.6),
        min(180.0, lng + span),
        min(85.0, lat + span * 0.6),
    ]


class PrintLayout:
    """Publication-ready cartographic layout composer supporting HTML and vector SVG export."""

    def __init__(
        self,
        maps: Any,
        title: str = "Map Layout",
        subtitle: str = "",
        author: str = "",
        attribution: str = "Created with anymap-ts",
        legend_items: list[dict[str, str]] | None = None,
        north_arrow: bool = True,
        scale_bar: bool = True,
        scale_units: str = "metric",
        graticule: bool = True,
        inset_map: bool = True,
        columns: int = 1,
        width: int = 1000,
        height: int = 700,
        bounds: list[float] | tuple[float, float, float, float] | None = None,
    ) -> None:
        self.maps = list(maps) if isinstance(maps, (list, tuple)) else [maps]
        if not self.maps:
            raise ValueError("PrintLayout requires at least one map widget")
        self.title = title
        self.subtitle = subtitle
        self.author = author
        self.attribution = attribution
        self.legend_items = list(legend_items or [])
        self.north_arrow = north_arrow
        self.scale_bar = scale_bar
        self.scale_units = scale_units
        self.graticule = graticule
        self.inset_map = inset_map
        self.columns = max(1, int(columns))
        self.width = max(400, int(width))
        self.height = max(300, int(height))
        self._explicit_bounds = list(bounds) if bounds is not None else None

    def _resolved_bounds(self) -> list[float]:
        if self._explicit_bounds and len(self._explicit_bounds) == 4:
            return [float(b) for b in self._explicit_bounds]
        primary = self.maps[0]
        cur = getattr(primary, "current_bounds", None)
        if isinstance(cur, (list, tuple)) and len(cur) == 4:
            return [float(b) for b in cur]
        center = getattr(primary, "current_center", None) or getattr(
            primary, "center", [-122.4, 37.8]
        )
        has_live = bool(getattr(primary, "current_center", None))
        raw_zoom = (
            getattr(primary, "current_zoom", None)
            if has_live and getattr(primary, "current_zoom", None) is not None
            else getattr(primary, "zoom", None)
        )
        zoom = 10.0 if raw_zoom is None else float(raw_zoom)
        span = 360.0 / (2.0 ** max(1.0, zoom))
        lng, lat = float(center[0]), float(center[1])
        return [
            max(-180.0, lng - span),
            max(-85.0, lat - span * 0.6),
            min(180.0, lng + span),
            min(85.0, lat + span * 0.6),
        ]

    def _scale_info(self) -> dict[str, Any]:
        primary = self.maps[0]
        center = getattr(primary, "current_center", None) or getattr(
            primary, "center", [0.0, 0.0]
        )
        has_live = bool(getattr(primary, "current_center", None))
        raw_zoom = (
            getattr(primary, "current_zoom", None)
            if has_live and getattr(primary, "current_zoom", None) is not None
            else getattr(primary, "zoom", None)
        )
        zoom = 10.0 if raw_zoom is None else float(raw_zoom)
        return compute_scale_bar(
            lat=float(center[1]), zoom=zoom, units=self.scale_units
        )

    def to_svg(self, filepath: str | Path | None = None) -> str:
        """Render a crisp native vector SVG cartographic layout."""
        w, h = self.width, self.height
        pad_left, pad_top, pad_right, pad_bottom = 72, 74, 36, 72
        map_w = w - pad_left - pad_right
        map_h = h - pad_top - pad_bottom
        bounds = self._resolved_bounds()
        scale = self._scale_info()

        parts: list[str] = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
            f'  <rect x="0" y="0" width="{w}" height="{h}" fill="#ffffff" />',
            f'  <rect x="12" y="12" width="{w - 24}" height="{h - 24}" fill="none" stroke="#1e293b" stroke-width="1.5" />',
            f'  <text x="{pad_left}" y="42" font-family="sans-serif" font-size="22" font-weight="700" fill="#0f172a">{html_lib.escape(self.title)}</text>',
        ]
        if self.subtitle:
            parts.append(
                f'  <text x="{pad_left}" y="60" font-family="sans-serif" font-size="12" fill="#475569">{html_lib.escape(self.subtitle)}</text>'
            )

        # Multi-map frame slots
        n_maps = len(self.maps)
        cols = min(self.columns, n_maps)
        rows = math.ceil(n_maps / cols)
        gap = 12
        cell_w = (map_w - gap * (cols - 1)) / cols
        cell_h = (map_h - gap * (rows - 1)) / rows

        for idx, m in enumerate(self.maps):
            r = idx // cols
            c = idx % cols
            cx = pad_left + c * (cell_w + gap)
            cy = pad_top + r * (cell_h + gap)
            parts.append(
                f'  <rect class="anymap-svg-frame" x="{cx:.1f}" y="{cy:.1f}" width="{cell_w:.1f}" height="{cell_h:.1f}" fill="#f1f5f9" stroke="#334155" stroke-width="1" />'
            )
            cell_bounds = _resolved_bounds_for_map(
                m, self._explicit_bounds if idx == 0 else None
            )
            vec_layers = _extract_map_geojson_layers(m)
            if vec_layers:
                parts.append(
                    _render_geojson_to_svg(
                        vec_layers,
                        cell_bounds,
                        cx,
                        cy,
                        cell_w,
                        cell_h,
                        clip_id=f"anymap-cell-clip-{idx}",
                    )
                )

        if self.graticule:
            parts.append(
                build_graticule_svg(bounds, pad_left, pad_top, map_w, map_h, ticks=4)
            )

        if self.north_arrow:
            nx = pad_left + map_w - 26
            ny = pad_top + 28
            parts.append(
                f"""  <g class="anymap-north-arrow" transform="translate({nx:.1f},{ny:.1f})">
    <circle cx="0" cy="0" r="16" fill="rgba(255,255,255,0.9)" stroke="#334155" stroke-width="1" />
    <polygon points="0,-11 5,7 0,3 -5,7" fill="#0f172a" />
    <text x="0" y="-13" text-anchor="middle" font-family="sans-serif" font-size="9" font-weight="700" fill="#0f172a">N</text>
  </g>"""
            )

        if self.scale_bar:
            sx = pad_left + 16
            sy = pad_top + map_h - 24
            sw = scale["width_px"]
            parts.append(
                f"""  <g class="anymap-scale-bar" transform="translate({sx:.1f},{sy:.1f})">
    <rect x="-6" y="-14" width="{sw + 12}" height="28" rx="4" fill="rgba(255,255,255,0.9)" stroke="#cbd5e1" />
    <rect x="0" y="0" width="{sw / 2:.1f}" height="6" fill="#0f172a" />
    <rect x="{sw / 2:.1f}" y="0" width="{sw / 2:.1f}" height="6" fill="#ffffff" stroke="#0f172a" stroke-width="1" />
    <text x="0" y="-3" font-family="sans-serif" font-size="9" fill="#0f172a">0</text>
    <text x="{sw}" y="-3" text-anchor="end" font-family="sans-serif" font-size="9" font-weight="600" fill="#0f172a">{html_lib.escape(scale['label'])}</text>
  </g>"""
            )

        if self.inset_map:
            parts.append(
                build_inset_locator_svg(
                    bounds,
                    x=pad_left + map_w - 144,
                    y=pad_top + map_h - 86,
                )
            )

        if self.legend_items:
            lx = pad_left + 16
            ly = pad_top + 16
            lh = 22 + len(self.legend_items) * 18
            parts.append(
                f'  <g class="anymap-svg-legend"><rect x="{lx}" y="{ly}" width="160" height="{lh}" rx="5" fill="rgba(255,255,255,0.92)" stroke="#cbd5e1" />'
            )
            parts.append(
                f'  <text x="{lx + 8}" y="{ly + 15}" font-family="sans-serif" font-size="10" font-weight="700" fill="#0f172a">Legend</text>'
            )
            for idx, item in enumerate(self.legend_items):
                iy = ly + 24 + idx * 18
                color = _safe_css_color(item.get("color", "#3388ff"))
                label = html_lib.escape(str(item.get("label", "")))
                parts.append(
                    f'  <rect x="{lx + 8}" y="{iy}" width="12" height="10" fill="{color}" stroke="#475569" stroke-width="0.5" />'
                )
                parts.append(
                    f'  <text x="{lx + 26}" y="{iy + 9}" font-family="sans-serif" font-size="10" fill="#1e293b">{label}</text>'
                )
            parts.append("  </g>")

        footer_text = " · ".join(
            part for part in (self.author, self.attribution) if part
        )
        parts.append(
            f'  <text x="{w - pad_right}" y="{h - 22}" text-anchor="end" font-family="sans-serif" font-size="10" fill="#64748b">{html_lib.escape(footer_text)}</text>'
        )
        parts.append("</svg>")
        svg = "\n".join(parts)
        if filepath is not None:
            Path(filepath).write_text(svg, encoding="utf-8")
        return svg

    def to_html(self, filepath: str | Path | None = None) -> str:
        """Render a print-ready HTML layout embedding live map iframes plus cartographic elements."""
        bounds = self._resolved_bounds()
        scale = self._scale_info()
        map_frames: list[str] = []
        for idx, m in enumerate(self.maps):
            raw_html = m.to_html(title=f"{self.title} ({idx + 1})") or ""
            srcdoc = html_lib.escape(raw_html, quote=True)
            map_frames.append(
                f'<div class="print-cell"><iframe title="Map {idx + 1}" srcdoc="{srcdoc}"></iframe></div>'
            )

        inset_svg = (
            f'<svg class="print-inset" viewBox="0 0 130 72" width="130" height="72">'
            f"{build_inset_locator_svg(bounds, 0, 0, 130, 72)}</svg>"
            if self.inset_map
            else ""
        )
        legend_html = ""
        if self.legend_items:
            rows = "".join(
                f'<div class="print-leg-row"><span class="print-swatch" style="background:{_safe_css_color(i.get("color", "#3388ff"))}"></span>'
                f'<span>{html_lib.escape(str(i.get("label", "")))}</span></div>'
                for i in self.legend_items
            )
            legend_html = (
                f'<div class="print-legend"><strong>Legend</strong>{rows}</div>'
            )

        west, south, east, north = bounds
        grat_bar = (
            f'<div class="print-graticule-meta">Extent: {_format_coord(west, False)} to {_format_coord(east, False)}, '
            f"{_format_coord(south, True)} to {_format_coord(north, True)}</div>"
            if self.graticule
            else ""
        )

        scale_html = (
            f'<div class="print-scale"><div class="print-scale-bar" style="width:{scale["width_px"]}px"></div>'
            f'<span>0 to {html_lib.escape(scale["label"])}</span></div>'
            if self.scale_bar
            else ""
        )

        north_html = '<div class="print-north">N ▲</div>' if self.north_arrow else ""

        html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>{html_lib.escape(self.title)}</title>
  <style>
    @page {{ size: landscape; margin: 12mm; }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; padding: 20px; background: #e2e8f0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: #0f172a; }}
    .print-sheet {{ max-width: {self.width}px; margin: 0 auto; background: #ffffff; border: 2px solid #1e293b; padding: 18px; box-shadow: 0 12px 32px rgba(15,23,42,0.14); }}
    .print-header {{ display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 10px; }}
    .print-header h1 {{ margin: 0; font-size: 22px; }}
    .print-header p {{ margin: 4px 0 0; font-size: 13px; color: #475569; }}
    .print-stage {{ position: relative; display: grid; grid-template-columns: repeat({self.columns}, 1fr); gap: 10px; border: 1px solid #334155; }}
    .print-cell {{ height: {max(320, self.height - 160)}px; }}
    .print-cell iframe {{ width: 100%; height: 100%; border: 0; display: block; }}
    .print-north {{ position: absolute; top: 12px; right: 12px; background: rgba(255,255,255,0.92); border: 1px solid #334155; border-radius: 999px; padding: 5px 10px; font-weight: 700; font-size: 12px; }}
    .print-scale {{ position: absolute; bottom: 12px; left: 12px; background: rgba(255,255,255,0.92); border: 1px solid #cbd5e1; border-radius: 6px; padding: 6px 8px; font-size: 11px; }}
    .print-scale-bar {{ height: 6px; background: linear-gradient(90deg, #0f172a 50%, #ffffff 50%); border: 1px solid #0f172a; margin-bottom: 3px; }}
    .print-inset {{ position: absolute; bottom: 12px; right: 12px; box-shadow: 0 4px 12px rgba(0,0,0,0.2); }}
    .print-legend {{ position: absolute; top: 12px; left: 12px; background: rgba(255,255,255,0.92); border: 1px solid #cbd5e1; border-radius: 6px; padding: 8px 10px; font-size: 11px; }}
    .print-leg-row {{ display: flex; align-items: center; gap: 6px; margin-top: 4px; }}
    .print-swatch {{ width: 12px; height: 10px; display: inline-block; border: 1px solid #475569; }}
    .print-footer {{ display: flex; justify-content: space-between; margin-top: 10px; font-size: 11px; color: #475569; }}
  </style>
</head>
<body>
  <div class="print-sheet">
    <div class="print-header">
      <div>
        <h1>{html_lib.escape(self.title)}</h1>
        <p>{html_lib.escape(self.subtitle)}</p>
      </div>
      <div class="print-author">{html_lib.escape(self.author)}</div>
    </div>
    <div class="print-stage">
      {''.join(map_frames)}
      {north_html}
      {scale_html}
      {inset_svg}
      {legend_html}
    </div>
    <div class="print-footer">
      {grat_bar}
      <div>{html_lib.escape(self.attribution)}</div>
    </div>
  </div>
</body>
</html>"""

        if filepath is not None:
            Path(filepath).write_text(html_doc, encoding="utf-8")
        return html_doc

    def to_pdf(
        self,
        filepath: str | Path,
        *,
        wait_ms: int = 1500,
        vector_only: bool = False,
    ) -> Path:
        """Export the cartographic layout to PDF using Playwright or WeasyPrint.

        Args:
            filepath: Output ``.pdf`` file path.
            wait_ms: Wait time in ms for live map tiles when using Playwright.
            vector_only: Render the vector SVG composition via WeasyPrint without
                launching a browser.

        Returns:
            Resolved output ``Path``.
        """
        import tempfile

        out = Path(filepath).resolve()
        out.parent.mkdir(parents=True, exist_ok=True)

        playwright_err: Exception | None = None
        if not vector_only:
            try:
                from playwright.sync_api import sync_playwright

                html_doc = self.to_html()
                with tempfile.NamedTemporaryFile(
                    mode="w", suffix=".html", encoding="utf-8", delete=False
                ) as tmp:
                    tmp.write(html_doc)
                    tmp_path = Path(tmp.name)
                try:
                    with sync_playwright() as p:
                        browser = p.chromium.launch()
                        try:
                            page = browser.new_page(
                                viewport={"width": self.width, "height": self.height}
                            )
                            page.goto(tmp_path.as_uri(), wait_until="load")
                            if wait_ms > 0:
                                page.wait_for_timeout(wait_ms)
                            page.pdf(
                                path=str(out),
                                width=f"{self.width}px",
                                height=f"{self.height}px",
                                print_background=True,
                            )
                        finally:
                            browser.close()
                finally:
                    tmp_path.unlink(missing_ok=True)
                return out
            except Exception as exc:
                playwright_err = exc

        try:
            import weasyprint  # type: ignore[import-untyped]

            svg_doc = self.to_svg()
            html_wrap = (
                "<!DOCTYPE html><html><body style='margin:0;padding:0'>"
                f"{svg_doc}</body></html>"
            )
            weasyprint.HTML(string=html_wrap).write_pdf(str(out))
            return out
        except ImportError as exc:
            detail = f" (Playwright error: {playwright_err})" if playwright_err else ""
            raise ImportError(
                "PDF export requires either 'playwright' (pip install playwright && "
                "playwright install chromium) or 'weasyprint' (pip install weasyprint)."
                + detail
            ) from (playwright_err or exc)


__all__ = [
    "PrintLayout",
    "build_graticule_svg",
    "build_inset_locator_svg",
    "compute_scale_bar",
]
