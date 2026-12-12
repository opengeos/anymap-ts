# Web App Framework Integration

`anymap-ts` widgets are built on `anywidget` and run across JupyterLab, VS Code, Google Colab, Solara, Marimo, Panel, Shiny for Python, Streamlit, Gradio, and JupyterLite (Pyodide).

## Reducing WebSocket Payload Size

For hosted web apps (Panel, Solara, JupyterHub, JupyterLite), enable CDN mode so initial widget sync stays under ~1 KB:

```python
import anymap_ts

# Option 1: Load built JS/CSS bundles from jsDelivr CDN (works in remote & hosted apps)
anymap_ts.set_cdn(True)

# Option 2: Serve local bundles over localhost HTTP (offline-friendly, local notebooks only)
from anymap_ts.static_server import enable_local_static_server
enable_local_static_server()
```

!!! note "Localhost static server scope"
    `enable_local_static_server()` binds to `127.0.0.1` on the kernel machine, so it works only when your browser runs on the same machine as Python (for example local JupyterLab or VS Code Desktop). For remote JupyterHub, Binder, Colab, or hosted dashboards, use `anymap_ts.set_cdn(True)` instead.

!!! note "Iframe sandbox isolation"
    `to_iframe_html()` (used by `to_gradio()` and `to_shiny()`) sets `sandbox="allow-scripts"` by default so the embedded map runs in an isolated opaque origin without access to the parent page's DOM, storage, or cookies. Pass `sandbox="allow-scripts allow-same-origin"` only if same-origin access is explicitly required.

## Marimo

```python
import marimo as mo
from anymap_ts import Map
from anymap_ts.webapps import to_marimo

m = Map(center=[-122.4, 37.8], zoom=10)
m.add_basemap("OpenStreetMap")
widget = to_marimo(m)
widget
```

## Panel

```python
import panel as pn
import anymap_ts
from anymap_ts.webapps import to_panel

pn.extension("ipywidgets")
anymap_ts.set_cdn(True)

m = anymap_ts.Map(center=[-122.4, 37.8], zoom=10)
to_panel(m).servable()
```

## Streamlit

```python
import streamlit as st
from anymap_ts import Map
from anymap_ts.webapps import to_streamlit

m = Map(center=[-122.4, 37.8], zoom=10)
m.add_basemap("CartoDB.Positron")
to_streamlit(m, height=600)
```

## Gradio

```python
import gradio as gr
from anymap_ts import Map
from anymap_ts.webapps import to_gradio

m = Map(center=[-122.4, 37.8], zoom=10)
with gr.Blocks() as demo:
    to_gradio(m, height="600px")
demo.launch()
```

## Shiny for Python

For static HTML/iframe rendering inside Shiny UI layouts or `@render.ui`:

```python
from shiny import App, ui
from anymap_ts import Map
from anymap_ts.webapps import to_shiny

m = Map(center=[-122.4, 37.8], zoom=10)
app_ui = ui.page_fluid(to_shiny(m, height="600px"))
app = App(app_ui, server=None)
```

For live bidirectional widget sync in Shiny for Python, use `shinywidgets` directly:

```python
from shiny import App, ui
from shinywidgets import output_widget, render_widget
from anymap_ts import Map

app_ui = ui.page_fluid(output_widget("map"))

def server(input, output, session):
    @render_widget
    def map():
        m = Map(center=[-122.4, 37.8], zoom=10)
        m.add_basemap("OpenStreetMap")
        return m

app = App(app_ui, server)
```

## JupyterLite / Pyodide

```python
from anymap_ts.webapps import configure_jupyterlite
from anymap_ts import Map

configure_jupyterlite()
m = Map(center=[-122.4, 37.8], zoom=10)
m
```
