# Web App Framework Integration

`anymap-ts` widgets are built on `anywidget` and run cleanly across JupyterLab, VS Code, Colab, Solara, Marimo, Panel, Shiny for Python, Streamlit, Gradio, and JupyterLite (Pyodide).

## Reducing WebSocket Payload Size

For hosted web apps (Panel, Solara, JupyterHub, JupyterLite), enable CDN mode or the local static asset server so initial widget sync stays under ~1 KB:

```python
import anymap_ts

# Option 1: Load built JS/CSS bundles from jsDelivr CDN
anymap_ts.set_cdn(True)

# Option 2: Serve local bundles over localhost HTTP (offline-friendly)
from anymap_ts.static_server import enable_local_static_server
enable_local_static_server()
```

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

```python
from shiny import App, ui
from anymap_ts import Map
from anymap_ts.webapps import to_shiny

m = Map(center=[-122.4, 37.8], zoom=10)
app_ui = ui.page_fluid(to_shiny(m, height="600px"))
```

## JupyterLite / Pyodide

```python
from anymap_ts.webapps import configure_jupyterlite
from anymap_ts import Map

configure_jupyterlite()
m = Map(center=[-122.4, 37.8], zoom=10)
m
```
