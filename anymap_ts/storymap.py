"""Scrollytelling StoryMap builder with standalone single-file HTML export."""

from __future__ import annotations

import html as html_lib
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .base import json_for_script


@dataclass
class StoryChapter:
    """A single narrative chapter paired with camera and layer state."""

    id: str
    title: str
    description: str = ""
    center: tuple[float, float] | list[float] = (-122.4194, 37.7749)
    zoom: float = 11.0
    bearing: float = 0.0
    pitch: float = 0.0
    layers: dict[str, bool] = field(default_factory=dict)
    layer_opacity: dict[str, float] = field(default_factory=dict)
    image: str | None = None
    alignment: str = "left"

    def to_dict(self) -> dict[str, Any]:
        """Serialize chapter configuration to a plain JSON-safe dictionary."""
        data = asdict(self)
        data["center"] = [float(self.center[0]), float(self.center[1])]
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> StoryChapter:
        """Reconstruct a StoryChapter from a dictionary."""
        raw_center = data.get("center", [-122.4194, 37.7749])
        center_pair = [float(raw_center[0]), float(raw_center[1])]
        return cls(
            id=str(data["id"]),
            title=str(data.get("title", "")),
            description=str(data.get("description", "")),
            center=center_pair,
            zoom=float(data.get("zoom", 11.0)),
            bearing=float(data.get("bearing", 0.0)),
            pitch=float(data.get("pitch", 0.0)),
            layers=dict(data.get("layers") or {}),
            layer_opacity=dict(data.get("layer_opacity") or {}),
            image=data.get("image"),
            alignment=str(data.get("alignment", "left")),
        )


_SAFE_DATA_IMAGE_RE = re.compile(
    r"^data:image/(?:png|jpeg|jpg|webp|gif);base64,[a-z0-9+/=\s]+$",
    re.IGNORECASE,
)


def _safe_image_url(url: str | None) -> str | None:
    if not url or not isinstance(url, str):
        return None
    stripped = url.strip()
    low = stripped.lower()
    if low.startswith(("https://", "http://")):
        return stripped
    if _SAFE_DATA_IMAGE_RE.fullmatch(stripped):
        return stripped
    return None


class StoryMap:
    """Interactive scrollytelling map experience wrapping any ``MapWidget``.

    Exports as a self-contained single-file HTML page using ``IntersectionObserver``
    to drive camera ``flyTo`` transitions and layer visibility/opacity updates as
    readers scroll through narrative chapters.
    """

    def __init__(
        self,
        map_widget: Any,
        chapters: list[StoryChapter] | None = None,
        title: str = "StoryMap",
        subtitle: str = "",
        theme: str = "dark",
    ) -> None:
        self.map = map_widget
        self.chapters: list[StoryChapter] = list(chapters or [])
        self.title = title
        self.subtitle = subtitle
        self.theme = "light" if theme.lower() == "light" else "dark"

    def add_chapter(
        self,
        chapter: StoryChapter | None = None,
        *,
        id: str | None = None,
        title: str = "",
        description: str = "",
        center: tuple[float, float] | list[float] | None = None,
        zoom: float = 11.0,
        bearing: float = 0.0,
        pitch: float = 0.0,
        layers: dict[str, bool] | None = None,
        layer_opacity: dict[str, float] | None = None,
        image: str | None = None,
        alignment: str = "left",
    ) -> StoryMap:
        """Append a chapter to the StoryMap (fluent builder)."""
        if chapter is not None:
            self.chapters.append(chapter)
            return self
        chap_id = id or f"chapter-{len(self.chapters) + 1}"
        use_center = (
            list(center)
            if center is not None
            else list(getattr(self.map, "center", [-122.4194, 37.7749]))
        )
        self.chapters.append(
            StoryChapter(
                id=chap_id,
                title=title or f"Chapter {len(self.chapters) + 1}",
                description=description,
                center=use_center,
                zoom=zoom,
                bearing=bearing,
                pitch=pitch,
                layers=dict(layers or {}),
                layer_opacity=dict(layer_opacity or {}),
                image=image,
                alignment=alignment,
            )
        )
        return self

    def to_dict(self) -> dict[str, Any]:
        """Serialize StoryMap metadata and chapters to a dictionary."""
        return {
            "title": self.title,
            "subtitle": self.subtitle,
            "theme": self.theme,
            "chapters": [c.to_dict() for c in self.chapters],
        }

    @classmethod
    def from_dict(cls, map_widget: Any, spec: dict[str, Any]) -> StoryMap:
        """Reconstruct a StoryMap from a dictionary specification."""
        chapters = [StoryChapter.from_dict(c) for c in (spec.get("chapters") or [])]
        return cls(
            map_widget=map_widget,
            chapters=chapters,
            title=str(spec.get("title", "StoryMap")),
            subtitle=str(spec.get("subtitle", "")),
            theme=str(spec.get("theme", "dark")),
        )

    def to_html(self, filepath: str | Path | None = None) -> str:
        """Render a self-contained scrollytelling HTML page and optionally write it to disk."""
        map_html = self.map.to_html(title=self.title) or ""
        # Inject a tiny postMessage listener into the embedded map HTML so chapter
        # navigation drives live camera flyTo + layer visibility/opacity inside the iframe.
        bridge_script = """<script>
window.addEventListener('message', function(ev) {
  var msg = ev && ev.data;
  if (!msg || msg.source !== 'anymap-storymap') return;
  try {
    var ch = msg.chapter || {};
    var renderers = window.__anymapRenderers || [];
    var renderer = renderers[renderers.length - 1];
    if (renderer && typeof renderer.invokeMethod === 'function') {
      if (Array.isArray(ch.center) && ch.center.length >= 2) {
        renderer.invokeMethod('flyTo', [ch.center[0], ch.center[1]], {
          zoom: ch.zoom,
          bearing: ch.bearing || 0,
          pitch: ch.pitch || 0,
          duration: 900
        });
      }
      if (ch.layers && typeof ch.layers === 'object') {
        Object.keys(ch.layers).forEach(function(lid) {
          renderer.invokeMethod('setVisibility', [lid, Boolean(ch.layers[lid])], {});
        });
      }
      if (ch.layer_opacity && typeof ch.layer_opacity === 'object') {
        Object.keys(ch.layer_opacity).forEach(function(lid) {
          renderer.invokeMethod('setOpacity', [lid, Number(ch.layer_opacity[lid])], {});
        });
      }
      return;
    }
    var maps = window.__anymapInstances || [];
    var m = maps[maps.length - 1] || window.map;
    if (m && typeof m.flyTo === 'function' && Array.isArray(ch.center)) {
      m.flyTo({ center: ch.center, zoom: ch.zoom, bearing: ch.bearing || 0, pitch: ch.pitch || 0, duration: 900 });
    }
  } catch (e) {}
});
</script>"""
        if "</body>" in map_html:
            head, tail = map_html.rsplit("</body>", 1)
            map_html = head + bridge_script + "\n</body>" + tail
        else:
            map_html = map_html + bridge_script

        is_dark = self.theme == "dark"
        bg = "#0f172a" if is_dark else "#f8fafc"
        card_bg = "rgba(15,23,42,0.88)" if is_dark else "rgba(255,255,255,0.92)"
        fg = "#f1f5f9" if is_dark else "#0f172a"
        muted = "#94a3b8" if is_dark else "#475569"
        border = "rgba(148,163,184,0.28)" if is_dark else "rgba(15,23,42,0.14)"

        escaped_title = html_lib.escape(self.title)
        escaped_subtitle = html_lib.escape(self.subtitle)
        chapters_payload = [
            {
                "id": c.id,
                "center": [float(c.center[0]), float(c.center[1])],
                "zoom": float(c.zoom),
                "bearing": float(c.bearing),
                "pitch": float(c.pitch),
                "layers": dict(c.layers),
                "layer_opacity": dict(c.layer_opacity),
            }
            for c in self.chapters
        ]
        chapters_json = json_for_script(chapters_payload, indent=None)

        chapter_cards: list[str] = []
        nav_dots: list[str] = []
        for idx, ch in enumerate(self.chapters):
            safe_id = html_lib.escape(ch.id)
            safe_ctitle = html_lib.escape(ch.title)
            safe_desc = html_lib.escape(ch.description)
            img_url = _safe_image_url(ch.image)
            img_html = (
                f'<img class="story-img" src="{html_lib.escape(img_url)}" alt="{safe_ctitle}" />'
                if img_url
                else ""
            )
            align_cls = "align-right" if ch.alignment == "right" else "align-left"
            active_cls = " active" if idx == 0 else ""
            chapter_cards.append(
                f"""<section class="story-chapter {align_cls}{active_cls}" data-chapter-index="{idx}" id="chapter-{safe_id}">
  <div class="story-card">
    <div class="story-step">Chapter {idx + 1} / {len(self.chapters)}</div>
    <h2>{safe_ctitle}</h2>
    {img_html}
    <p>{safe_desc}</p>
    <div class="story-meta">Center: {ch.center[0]:.4f}, {ch.center[1]:.4f} · Zoom {ch.zoom:.1f}</div>
  </div>
</section>"""
            )
            nav_dots.append(
                f'<button type="button" class="story-dot{active_cls}" data-jump="{idx}" title="{safe_ctitle}">{idx + 1}</button>'
            )

        srcdoc_escaped = html_lib.escape(map_html, quote=True)
        html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{escaped_title}</title>
  <style>
    * {{ box-sizing: border-box; }}
    html, body {{ margin: 0; padding: 0; background: {bg}; color: {fg}; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }}
    .story-map-sticky {{ position: fixed; inset: 0; z-index: 1; }}
    .story-map-sticky iframe {{ width: 100%; height: 100%; border: 0; display: block; }}
    .story-overlay {{ position: relative; z-index: 2; pointer-events: none; }}
    .story-hero {{ max-width: 520px; margin: 24px; padding: 20px 24px; background: {card_bg}; border: 1px solid {border}; border-radius: 14px; backdrop-filter: blur(8px); pointer-events: auto; }}
    .story-hero h1 {{ margin: 0 0 6px; font-size: 24px; }}
    .story-hero p {{ margin: 0; color: {muted}; font-size: 14px; }}
    .story-chapter {{ min-height: 75vh; display: flex; align-items: center; padding: 24px; }}
    .story-chapter.align-right {{ justify-content: flex-end; }}
    .story-card {{ max-width: 420px; padding: 20px 22px; background: {card_bg}; border: 1px solid {border}; border-radius: 14px; box-shadow: 0 12px 32px rgba(0,0,0,0.28); backdrop-filter: blur(8px); opacity: 0.65; transition: opacity 0.25s ease, transform 0.25s ease; pointer-events: auto; }}
    .story-chapter.active .story-card {{ opacity: 1; border-color: #38bdf8; transform: translateY(-2px); }}
    .story-step {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.08em; color: #38bdf8; margin-bottom: 6px; font-weight: 600; }}
    .story-card h2 {{ margin: 0 0 10px; font-size: 19px; }}
    .story-card p {{ margin: 0 0 12px; font-size: 14px; line-height: 1.55; color: {fg}; }}
    .story-img {{ width: 100%; border-radius: 8px; margin-bottom: 10px; display: block; }}
    .story-meta {{ font-size: 11px; color: {muted}; }}
    .story-nav {{ position: fixed; right: 16px; bottom: 16px; z-index: 5; display: flex; gap: 6px; background: {card_bg}; border: 1px solid {border}; padding: 6px 8px; border-radius: 999px; }}
    .story-dot {{ width: 26px; height: 26px; border-radius: 999px; border: 0; background: rgba(148,163,184,0.22); color: {fg}; cursor: pointer; font-size: 11px; font-weight: 600; }}
    .story-dot.active {{ background: #2563eb; color: #ffffff; }}
  </style>
</head>
<body>
  <div class="story-map-sticky">
    <iframe id="story-map-frame" title="{escaped_title}" srcdoc="{srcdoc_escaped}"></iframe>
  </div>
  <main class="story-overlay">
    <header class="story-hero">
      <h1>{escaped_title}</h1>
      <p>{escaped_subtitle}</p>
    </header>
    {''.join(chapter_cards)}
  </main>
  <nav class="story-nav" aria-label="Story chapters">
    {''.join(nav_dots)}
  </nav>
  <script>
    (function() {{
      var chapters = {chapters_json};
      var frame = document.getElementById('story-map-frame');
      var sections = Array.from(document.querySelectorAll('.story-chapter'));
      var dots = Array.from(document.querySelectorAll('.story-dot'));
      var activeIdx = -1;

      function activate(idx) {{
        if (idx < 0 || idx >= chapters.length || idx === activeIdx) return;
        activeIdx = idx;
        sections.forEach(function(el, i) {{ el.classList.toggle('active', i === idx); }});
        dots.forEach(function(el, i) {{ el.classList.toggle('active', i === idx); }});
        if (frame && frame.contentWindow) {{
          frame.contentWindow.postMessage({{ source: 'anymap-storymap', index: idx, chapter: chapters[idx] }}, '*');
        }}
      }}

      dots.forEach(function(btn) {{
        btn.addEventListener('click', function() {{
          var idx = Number(btn.getAttribute('data-jump'));
          if (sections[idx]) sections[idx].scrollIntoView({{ behavior: 'smooth', block: 'center' }});
          activate(idx);
        }});
      }});

      if ('IntersectionObserver' in window) {{
        var obs = new IntersectionObserver(function(entries) {{
          entries.forEach(function(entry) {{
            if (entry.isIntersecting) {{
              var idx = Number(entry.target.getAttribute('data-chapter-index'));
              activate(idx);
            }}
          }});
        }}, {{ threshold: 0.45 }});
        sections.forEach(function(sec) {{ obs.observe(sec); }});
      }}
      window.addEventListener('load', function() {{ activate(0); }});
    }})();
  </script>
</body>
</html>"""

        if filepath is not None:
            Path(filepath).write_text(html_doc, encoding="utf-8")
        return html_doc

    def _repr_html_(self) -> str:
        """Render the StoryMap inside Jupyter via an embedded iframe."""
        escaped = html_lib.escape(self.to_html(), quote=True)
        return (
            f'<iframe srcdoc="{escaped}" '
            f'style="width:100%;height:640px;border:1px solid #cbd5e1;border-radius:10px;"></iframe>'
        )


__all__ = ["StoryChapter", "StoryMap"]
