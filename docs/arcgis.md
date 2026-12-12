# arcgis module

!!! note "API key and public basemaps"
    `ArcGISMap` loads Esri's ArcGIS Maps SDK for JavaScript (4.x) from `js.arcgis.com` at runtime. Public basemaps (`"osm"`, `"topo-vector"`, `"satellite"`, `"hybrid"`, `"gray-vector"`, `"dark-gray-vector"`) and public ArcGIS REST services work without an API key. Set `ARCGIS_API_KEY` or pass `api_key="..."` for `arcgis/*` basemaps and private Portal items; `to_html()` redacts `api_key` and URL secrets by default. Note that when `ARCGIS_API_KEY` is set in the environment, its value is synced to the browser via the `api_key` widget trait, so clear saved widget state before committing `.ipynb` notebooks (or omit `ARCGIS_API_KEY` when using public basemaps).

::: anymap_ts.arcgis
