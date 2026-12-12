# Storytelling, Publication Print Composer & AI / MCP Control

## Scrollytelling `StoryMap`

Turn any `anymap-ts` widget into a scrollytelling web map with sticky viewport transitions driven by `IntersectionObserver`:

```python
from anymap_ts import MapLibreMap, StoryMap

m = MapLibreMap(center=[-122.44, 37.78], zoom=12)
story = (
    StoryMap(m, title="Bay Area Story", theme="dark")
    .add_chapter(id="intro", title="Golden Gate", center=[-122.4783, 37.8199], zoom=13.5, pitch=50)
    .add_chapter(id="city", title="Downtown", center=[-122.399, 37.792], zoom=14.2, alignment="right")
)
story.to_html("storymap.html")
```

## Publication `PrintLayout` Composer

Compose multi-map or single-map publication figures with coordinate graticule ticks, an inset world locator map, north arrow, dynamic latitude/zoom scale bar (metric or imperial), and legend. `to_svg()` projects and clips each map's GeoJSON vector overlays directly into native SVG elements, `to_html()` embeds live interactive map iframes, and `to_pdf()` renders print-ready PDFs via Playwright or WeasyPrint:

```python
from anymap_ts import PrintLayout

layout = PrintLayout(
    m,
    title="Figure 1: Urban Density",
    legend_items=[{"label": "High Density", "color": "#ef4444"}],
    graticule=True,
    inset_map=True,
)
layout.to_svg("figure1.svg")
layout.to_html("figure1.html")
# layout.to_pdf("figure1.pdf")
```

## Typed AI & MCP Control Surface

Expose maps safely to LLM agents and Model Context Protocol (MCP) clients using schema-validated actions and sanitized state inspection:

```python
from anymap_ts import MapMcpServer, apply_action, describe_state

state = describe_state(m)
apply_action(m, {"type": "fly_to", "lng": -122.4, "lat": 37.8, "zoom": 12})

server = MapMcpServer({"primary": m})
# Run over stdio: server.serve_stdio()
```
