"""Web app framework helpers for Marimo, Panel, Streamlit, Shiny, Gradio, Solara, and JupyterLite."""

from __future__ import annotations

import html as html_lib
from typing import TYPE_CHECKING, Any

from .cdn import set_cdn

if TYPE_CHECKING:
    from .base import MapWidget


def to_iframe_html(
    widget: MapWidget,
    width: str = "100%",
    height: str = "600px",
    title: str = "anymap-ts Map",
    use_cdn: bool | None = None,
    cdn_url: str | None = None,
    sandbox: str | None = "allow-scripts allow-same-origin",
) -> str:
    """Wrap a widget's standalone HTML inside a responsive ``<iframe>``.

    Sets ``sandbox="allow-scripts allow-same-origin"`` by default because ES
    module ``blob:`` imports inside ``srcdoc`` require both tokens in modern
    browsers. Note that combining ``allow-scripts`` with ``allow-same-origin``
    allows the embedded map document to access its host origin and should be
    treated as a same-origin trust boundary (only embed trusted map data).
    Pass ``sandbox=None`` to omit the attribute, or a custom policy string to
    override it.
    """
    doc = widget.to_html(title=title, use_cdn=use_cdn, cdn_url=cdn_url) or ""
    srcdoc = html_lib.escape(doc, quote=True)
    safe_w = html_lib.escape(str(width), quote=True)
    safe_h = html_lib.escape(str(height), quote=True)
    safe_title = html_lib.escape(title, quote=True)
    sandbox_attr = (
        f' sandbox="{html_lib.escape(sandbox, quote=True)}"' if sandbox else ""
    )
    return (
        f'<iframe srcdoc="{srcdoc}" title="{safe_title}"{sandbox_attr} '
        f'style="width:{safe_w};height:{safe_h};border:0;display:block;" '
        f"allowfullscreen></iframe>"
    )


def to_streamlit(
    widget: MapWidget,
    height: int = 600,
    width: int | None = None,
    scrolling: bool = False,
    use_cdn: bool | None = True,
    cdn_url: str | None = None,
) -> Any:
    """Render an anymap-ts map inside a Streamlit application."""
    try:
        import streamlit.components.v1 as components
    except ImportError as exc:
        raise ImportError("streamlit is required: pip install streamlit") from exc

    doc = widget.to_html(use_cdn=use_cdn, cdn_url=cdn_url) or ""
    return components.html(doc, height=height, width=width, scrolling=scrolling)


def to_gradio(
    widget: MapWidget,
    height: str = "600px",
    width: str = "100%",
    use_cdn: bool | None = True,
    cdn_url: str | None = None,
) -> Any:
    """Return a ``gradio.HTML`` component rendering the map (or raw iframe HTML if gradio is absent)."""
    iframe = to_iframe_html(
        widget, width=width, height=height, use_cdn=use_cdn, cdn_url=cdn_url
    )
    try:
        import gradio as gr

        return gr.HTML(value=iframe)
    except ImportError:
        return iframe


def to_marimo(widget: MapWidget) -> Any:
    """Wrap an anymap-ts widget with ``marimo.ui.anywidget`` for reactive Marimo notebooks."""
    try:
        import marimo as mo
    except ImportError as exc:
        raise ImportError("marimo is required: pip install marimo") from exc
    return mo.ui.anywidget(widget)


def to_panel(widget: MapWidget, sizing_mode: str = "stretch_width") -> Any:
    """Wrap an anymap-ts widget as a Panel ``IPyWidget`` pane."""
    try:
        import panel as pn
    except ImportError as exc:
        raise ImportError("panel is required: pip install panel") from exc
    return pn.pane.IPyWidget(widget, sizing_mode=sizing_mode)


def to_shiny(
    widget: MapWidget,
    height: str = "600px",
    width: str = "100%",
    use_cdn: bool | None = True,
    cdn_url: str | None = None,
) -> Any:
    """Render an anymap-ts map as a Shiny UI HTML element (for ``@render.ui``).

    For native bidirectional anywidget rendering in Shiny for Python, use
    ``shinywidgets.output_widget`` with the ``@shinywidgets.render_widget``
    decorator directly in your server function.
    """
    iframe = to_iframe_html(
        widget, width=width, height=height, use_cdn=use_cdn, cdn_url=cdn_url
    )
    try:
        from shiny import ui

        return ui.HTML(iframe)
    except ImportError:
        return iframe


def configure_jupyterlite(cdn_url: str | None = None) -> None:
    """Configure anymap-ts for JupyterLite / Pyodide browser kernels.

    Enables external CDN module loading so Pyodide avoids reading large local
    JS bundles from the virtual filesystem.
    """
    set_cdn(True, base_url=cdn_url)


__all__ = [
    "configure_jupyterlite",
    "to_gradio",
    "to_iframe_html",
    "to_marimo",
    "to_panel",
    "to_shiny",
    "to_streamlit",
]
