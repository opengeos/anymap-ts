# arcgis module

!!! note "API key and public basemaps"
    `ArcGISMap` loads Esri's ArcGIS Maps SDK for JavaScript (4.x) from `js.arcgis.com` at runtime. Public basemaps (`"osm"`, `"topo-vector"`, `"satellite"`, `"hybrid"`, `"gray-vector"`, `"dark-gray-vector"`) and public ArcGIS REST services work without an API key. Set `ARCGIS_API_KEY` or pass `api_key="..."` for `arcgis/*` basemaps and private Portal items; `to_html()` redacts `api_key` and URL secrets by default.

::: anymap_ts.arcgis
