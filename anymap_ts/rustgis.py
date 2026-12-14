"""RustGIS embedded WebAssembly GIS map widget implementation.

Embeds the RustGIS web app (``https://web.rustgis.app/?embed`` by default, or
a self-hosted build via ``RUSTGIS_WEB_URL`` / ``app_url=...``) inside an iframe
and synchronizes ``.rgis`` project JSON and ``ui.*`` commands over RustGIS's
``postMessage`` protocol. Works with zero external binary dependencies in pure
Python, and can optionally synchronize with a local ``rustgis.Session`` when
the ``rustgis`` Python package is installed.
"""

from __future__ import annotations

import json
import logging
import math
import os
from pathlib import Path
from typing import Any

import traitlets

from ._http_security import validate_http_url_scheme
from .base import (
    MapWidget,
    _normalize_bounds,
    _redact_calls,
    _redact_sensitive_mapping,
    _redact_url_secrets,
)
from .basemaps import get_basemap_url
from .handles import LayerHandle
from .utils import fetch_geojson, get_bounds, to_geojson

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"

DEFAULT_RUSTGIS_APP_URL = "https://web.rustgis.app/"

RUSTGIS_BASEMAPS: dict[str, str] = {
    "paper": "Paper",
    "midnight": "Midnight",
    "ocean": "Ocean",
    "atlas": "Atlas",
    "blank": "Blank",
}

_EARTH_RADIUS_M = 6378137.0
_HALF_WORLD_M = 20037508.342789244
_INITIAL_RES_Z0 = 156543.03392804097


def get_rustgis_web_url() -> str:
    """Return the RustGIS web app URL from ``RUSTGIS_WEB_URL`` or the default."""
    return os.environ.get("RUSTGIS_WEB_URL", "").strip() or DEFAULT_RUSTGIS_APP_URL


def _lnglat_to_mercator(lng: float, lat: float) -> tuple[float, float]:
    """Convert WGS84 ``(lng, lat)`` degrees to Web Mercator meters."""
    clamped_lat = max(-85.05112878, min(85.05112878, float(lat)))
    x = float(lng) * _HALF_WORLD_M / 180.0
    y = math.log(math.tan((90.0 + clamped_lat) * math.pi / 360.0)) * _EARTH_RADIUS_M
    return x, y


def _zoom_to_res(zoom: float) -> float:
    """Convert Web Mercator zoom level to RustGIS camera resolution (m/px)."""
    return float(_INITIAL_RES_Z0 / (2.0 ** max(0.0, min(24.0, float(zoom)))))


def _parse_hex_rgba(
    color: str | tuple[int, ...] | list[int], alpha: float = 1.0
) -> list[int]:
    """Convert a CSS hex color or RGBA tuple into RustGIS's ``[r, g, b, a]`` array."""
    if isinstance(color, (list, tuple)) and len(color) >= 3:
        r, g, b = int(color[0]), int(color[1]), int(color[2])
        a = (
            int(color[3])
            if len(color) >= 4
            else int(round(max(0.0, min(1.0, alpha)) * 255))
        )
        return [r, g, b, a]
    s = str(color).strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) == 6:
        try:
            r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
            return [r, g, b, int(round(max(0.0, min(1.0, alpha)) * 255))]
        except ValueError:
            pass
    return [51, 136, 255, int(round(max(0.0, min(1.0, alpha)) * 255))]


def _normalize_projection(projection: str) -> Any:
    """Convert a user-friendly projection string to RustGIS's JSON representation.

    Matches ``crates/map/src/globe.rs`` ``Projection``: ``WebMercator``,
    ``Globe``, or ``Custom(String)`` (which accepts preset ids like
    ``equal-earth`` / ``robinson``, ``EPSG:<code>``, ``ESRI:<code>``, or
    ``local:lon,lat``).
    """
    raw = str(projection or "WebMercator").strip()
    low = raw.lower().replace(" ", "").replace("_", "").replace("-", "")
    if low in ("mercator", "webmercator", "epsg:3857", "2d"):
        return "WebMercator"
    if low in ("globe", "3d", "scene"):
        return "Globe"
    return {"Custom": raw}


def _geojson_to_rustgis_dataset(name: str, geojson: dict[str, Any]) -> dict[str, Any]:
    """Convert a GeoJSON FeatureCollection/Feature/Geometry into a RustGIS Dataset dict."""
    if geojson.get("type") == "FeatureCollection":
        raw_features = list(geojson.get("features") or [])
    elif geojson.get("type") == "Feature":
        raw_features = [geojson]
    elif "type" in geojson and "coordinates" in geojson:
        raw_features = [{"type": "Feature", "geometry": geojson, "properties": {}}]
    else:
        raw_features = []

    # Discover field names and infer a consistent RustGIS FieldType across all rows.
    # Widening rules: Integer + Double -> Double; any other mismatch -> Text.
    inferred: dict[str, str | None] = {}
    for feat in raw_features:
        props = feat.get("properties") or {}
        if not isinstance(props, dict):
            continue
        for k, v in props.items():
            key = str(k)
            if key not in inferred:
                inferred[key] = None
            if v is None:
                continue
            if isinstance(v, bool):
                val_type = "Boolean"
            elif isinstance(v, int):
                val_type = "Integer"
            elif isinstance(v, float):
                val_type = "Double"
            else:
                val_type = "Text"

            cur = inferred[key]
            if cur is None:
                inferred[key] = val_type
            elif cur != val_type:
                if {cur, val_type} == {"Integer", "Double"}:
                    inferred[key] = "Double"
                else:
                    inferred[key] = "Text"

    field_types: dict[str, str] = {k: (t or "Text") for k, t in inferred.items()}
    field_names = list(field_types.keys())
    fields = [{"name": k, "ty": field_types[k], "alias": None} for k in field_names]

    def encode_value(val: Any, ftype: str) -> Any:
        if val is None:
            return "Null"
        if ftype == "Boolean":
            return {"Bool": val} if isinstance(val, bool) else "Null"
        if ftype == "Integer":
            if isinstance(val, int) and not isinstance(val, bool):
                return {"Int": int(val)}
            return "Null"
        if ftype == "Double":
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                fval = float(val)
                return {"Float": fval} if math.isfinite(fval) else "Null"
            return "Null"
        return {"Text": str(val)}

    def encode_geom(geom: dict[str, Any] | None) -> tuple[str, dict[str, Any]] | None:
        if not isinstance(geom, dict):
            return None
        gtype = str(geom.get("type") or "")
        coords = geom.get("coordinates")
        if not coords:
            return None
        if gtype == "Point":
            return "Point", {"Point": {"x": float(coords[0]), "y": float(coords[1])}}
        if gtype == "MultiPoint":
            return "MultiPoint", {
                "MultiPoint": [{"x": float(c[0]), "y": float(c[1])} for c in coords]
            }
        if gtype == "LineString":
            return "Line", {
                "Line": [[{"x": float(c[0]), "y": float(c[1])} for c in coords]]
            }
        if gtype == "MultiLineString":
            return "Line", {
                "Line": [
                    [{"x": float(c[0]), "y": float(c[1])} for c in line]
                    for line in coords
                ]
            }
        if gtype == "Polygon":
            return "Polygon", {
                "Polygon": [
                    [
                        [{"x": float(c[0]), "y": float(c[1])} for c in ring]
                        for ring in coords
                    ]
                ]
            }
        if gtype == "MultiPolygon":
            return "Polygon", {
                "Polygon": [
                    [
                        [{"x": float(c[0]), "y": float(c[1])} for c in ring]
                        for ring in poly
                    ]
                    for poly in coords
                ]
            }
        return None

    detected_type: str | None = None
    features: list[dict[str, Any]] = []
    for feat in raw_features:
        encoded = encode_geom(feat.get("geometry"))
        if encoded is None:
            continue
        gkind, gval = encoded
        if detected_type is None:
            detected_type = gkind
        elif gkind != detected_type:
            logger.warning(
                "Skipping %s feature in RustGIS dataset %r (dataset geometry_type is %s)",
                gkind,
                name,
                detected_type,
            )
            continue
        props = feat.get("properties") or {}
        attrs = [encode_value(props.get(k), field_types[k]) for k in field_names]
        features.append({"id": len(features) + 1, "geometry": gval, "attrs": attrs})

    return {
        "name": name,
        "geometry_type": detected_type or "Point",
        "fields": fields,
        "features": features,
        "source": None,
    }


def _empty_rustgis_project(
    *,
    name: str = "anymap-ts",
    center: tuple[float, float] = (0.0, 20.0),
    zoom: float = 2.0,
    bearing: float = 0.0,
    pitch: float = 0.0,
    basemap: str = "Paper",
    projection: Any = "WebMercator",
    graticule: bool = True,
) -> dict[str, Any]:
    """Create a schema-v2 RustGIS project dictionary."""
    mx, my = _lnglat_to_mercator(center[0], center[1])
    return {
        "format": 2,
        "name": name,
        "maps": [
            {
                "name": "Map",
                "layers": [],
                "basemap": basemap,
                "camera": {
                    "center": {"x": mx, "y": my},
                    "res": _zoom_to_res(zoom),
                    "bearing": float(bearing),
                    "pitch": float(pitch),
                },
                "bookmarks": [],
                "graticule": bool(graticule),
                "projection": projection,
                "popup_mode": "Topmost",
                "label_display": {
                    "paused": False,
                    "locked": False,
                    "show_unplaced": False,
                },
                "editing": {
                    "relationships": [],
                    "snapping": {
                        "enabled": False,
                        "tolerance_px": 10.0,
                        "vertex": True,
                        "edge": True,
                        "end": True,
                    },
                    "topology": [],
                    "settings": {
                        "enabled": True,
                        "show_vertices": True,
                        "elevation": "None",
                        "ground_to_grid": None,
                    },
                },
                "swipe": None,
                "view": {
                    "effects": {
                        "stars": True,
                        "sun_time": None,
                        "weather": "None",
                        "vignette": False,
                        "edges": False,
                        "tilt_shift": False,
                        "grain": False,
                        "brightness": 0.0,
                        "contrast": 0.0,
                        "saturation": 0.0,
                        "sepia": 0.0,
                    },
                    "wireframe": False,
                    "clip_distance": None,
                    "terrain": None,
                },
                "animation": [],
                "next_layer_id": 1,
                "tiles": [],
            }
        ],
        "active_map": 0,
        "tables": [],
        "next_table_id": 1,
        "gp_history": [],
        "layouts": [],
        "folders": [],
        "styles": [],
        "ramps": [],
        "tasks": [],
        "gp_env": {"extent": None, "cell_size": None},
        "models": [],
        "workspaces": [],
        "link_views": False,
        "jobs": [],
        "offline_areas": [],
        "reports": [],
        "presentations": [],
        "notebooks": [],
        "dl_models": [],
        "shared": [],
        "data_stores": [],
    }


class RustGISMap(MapWidget):
    """Interactive GIS widget powered by RustGIS WebAssembly (`web.rustgis.app`).

    Embeds the RustGIS web app via ``?embed`` and exchanges ``.rgis`` project
    JSON and ``ui.*`` commands over ``postMessage``. Supports 2D Web Mercator,
    3D Globe, Equal Earth, Robinson, custom EPSG projections, XYZ/Vector/COG/
    PMTiles/WMS/Zarr tile layers, GeoJSON/GeoDataFrame vector layers, heatmaps,
    UI themes, and optional live sync with a ``rustgis.Session``.

    Example:
        >>> from anymap_ts import RustGISMap
        >>> m = RustGISMap(center=[-122.4194, 37.7749], zoom=10, projection="globe")
        >>> m.add_basemap("OpenStreetMap")
        >>> m
    """

    _esm = STATIC_DIR / "rustgis.js"

    app_url = traitlets.Unicode(DEFAULT_RUSTGIS_APP_URL).tag(sync=True)
    lang = traitlets.Unicode("").tag(sync=True)
    theme = traitlets.Unicode("").tag(sync=True)
    projection = traitlets.Unicode("WebMercator").tag(sync=True)
    basemap = traitlets.Unicode("Paper").tag(sync=True)
    bearing = traitlets.Float(0.0).tag(sync=True)
    pitch = traitlets.Float(0.0).tag(sync=True)
    _project = traitlets.Unicode("").tag(sync=True)
    _command_results = traitlets.List(traitlets.Dict(), default_value=[]).tag(sync=True)

    def __init__(
        self,
        center: tuple[float, float] | list[float] = (0.0, 20.0),
        zoom: float = 2.0,
        width: str = "100%",
        height: str = "650px",
        *,
        basemap: str = "Paper",
        projection: str = "mercator",
        bearing: float = 0.0,
        pitch: float = 0.0,
        graticule: bool = True,
        theme: str = "",
        lang: str = "",
        app_url: str | None = None,
        project: dict[str, Any] | str | Path | None = None,
        session: Any = None,
        **kwargs: Any,
    ) -> None:
        resolved_url = validate_http_url_scheme(
            (app_url or get_rustgis_web_url()).strip()
        )
        norm_basemap = RUSTGIS_BASEMAPS.get(basemap.strip().lower(), "Paper")
        proj_json = _normalize_projection(projection)
        proj_label = proj_json if isinstance(proj_json, str) else proj_json["Custom"]

        self._session = session
        self._project_dict: dict[str, Any] = _empty_rustgis_project(
            center=(float(center[0]), float(center[1])),
            zoom=float(zoom),
            bearing=float(bearing),
            pitch=float(pitch),
            basemap=norm_basemap,
            projection=proj_json,
            graticule=graticule,
        )

        super().__init__(
            center=[float(center[0]), float(center[1])],
            zoom=float(zoom),
            width=width,
            height=height,
            style=norm_basemap,
            app_url=resolved_url,
            lang=str(lang or ""),
            theme=str(theme or ""),
            projection=str(proj_label),
            basemap=norm_basemap,
            bearing=float(bearing),
            pitch=float(pitch),
            **kwargs,
        )

        if session is not None and hasattr(session, "run"):
            saved = session.run("project.saveText")
            if isinstance(saved, str) and saved.strip():
                self._project_dict = json.loads(saved)
        elif project is not None:
            self.load_project(project)

        self._sync_project_trait()

        # If a non-builtin basemap name (like "OpenStreetMap") was passed, add it as a tile layer.
        if basemap.strip().lower() not in RUSTGIS_BASEMAPS:
            self.add_basemap(basemap)

        # Keep local dict synced when user edits in the RustGIS web app.
        self.observe(self._on_project_from_app, names=["_project"])

    @property
    def session(self) -> Any:
        """Optional bound ``rustgis.Session`` if provided."""
        return self._session

    def _active_map(self) -> dict[str, Any]:
        maps = self._project_dict.setdefault("maps", [])
        if not maps:
            maps.append(_empty_rustgis_project()["maps"][0])
        idx = int(self._project_dict.get("active_map", 0))
        if idx < 0 or idx >= len(maps):
            idx = 0
        active: dict[str, Any] = maps[idx]
        return active

    def _sync_project_trait(self) -> None:
        text = json.dumps(self._project_dict, separators=(",", ":"), allow_nan=False)
        self._suppress_project_observe = True
        try:
            self._project = text
        finally:
            self._suppress_project_observe = False
        if self._session is not None and hasattr(self._session, "run"):
            try:
                self._session.run("project.openText", {"text": text})
            except Exception as exc:
                logger.debug("RustGIS session project.openText failed: %s", exc)

    def _on_project_from_app(self, change: dict[str, Any]) -> None:
        if getattr(self, "_suppress_project_observe", False):
            return
        text = change.get("new")
        if not isinstance(text, str) or not text.strip():
            return
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return
        if (
            not isinstance(parsed, dict)
            or not isinstance(parsed.get("maps"), list)
            or not all(isinstance(m, dict) for m in parsed["maps"])
        ):
            logger.debug("Ignoring invalid RustGIS project payload from embedded app")
            return
        self._project_dict = parsed
        if self._session is not None and hasattr(self._session, "run"):
            try:
                self._session.run("project.openText", {"text": text})
            except Exception as exc:
                logger.debug("RustGIS session project.openText failed: %s", exc)

    # -------------------------------------------------------------------------
    # View, Projection & Appearance
    # -------------------------------------------------------------------------

    def set_center(self, lng: float, lat: float) -> None:
        """Center the map at ``(lng, lat)``."""
        self.center = [float(lng), float(lat)]
        mx, my = _lnglat_to_mercator(lng, lat)
        cam = self._active_map().setdefault("camera", {})
        cam["center"] = {"x": mx, "y": my}
        self._sync_project_trait()

    def set_zoom(self, zoom: float) -> None:
        """Set the map zoom level."""
        self.zoom = float(zoom)
        cam = self._active_map().setdefault("camera", {})
        cam["res"] = _zoom_to_res(zoom)
        self._sync_project_trait()

    def fly_to(
        self,
        lng: float,
        lat: float,
        zoom: float | None = None,
        duration: int = 2000,
        *,
        bearing: float | None = None,
        pitch: float | None = None,
    ) -> None:
        """Move the camera to ``(lng, lat)`` with optional zoom, bearing, and pitch."""
        del duration
        self.center = [float(lng), float(lat)]
        mx, my = _lnglat_to_mercator(lng, lat)
        cam = self._active_map().setdefault("camera", {})
        cam["center"] = {"x": mx, "y": my}
        if zoom is not None:
            self.zoom = float(zoom)
            cam["res"] = _zoom_to_res(zoom)
        if bearing is not None:
            self.bearing = float(bearing)
            cam["bearing"] = float(bearing)
        if pitch is not None:
            self.pitch = float(pitch)
            cam["pitch"] = float(pitch)
        self._sync_project_trait()

    def fit_bounds(
        self,
        bounds: list[Any],
        padding: int = 50,
        duration: int = 1000,
    ) -> None:
        """Fit camera to ``[west, south, east, north]`` or ``[[w, s], [e, n]]``."""
        del padding, duration
        west, south, east, north = _normalize_bounds(bounds)
        cx = (west + east) / 2.0
        cy = (south + north) / 2.0
        mx0, my0 = _lnglat_to_mercator(west, south)
        mx1, my1 = _lnglat_to_mercator(east, north)
        span = max(abs(mx1 - mx0), abs(my1 - my0), 100.0)
        res = span / 800.0
        zoom = max(0.0, min(20.0, math.log2(_INITIAL_RES_Z0 / res)))
        self.fly_to(cx, cy, zoom=zoom)

    def set_projection(self, projection: str) -> None:
        """Set map projection: ``"mercator"``, ``"globe"``, ``"equal-earth"``, ``"robinson"``, or ``"EPSG:<code>"``."""
        proj_json = _normalize_projection(projection)
        self._active_map()["projection"] = proj_json
        self.projection = (
            proj_json if isinstance(proj_json, str) else proj_json["Custom"]
        )
        self._sync_project_trait()

    def set_basemap(self, basemap: str) -> None:
        """Set built-in RustGIS backdrop (``Paper``, ``Midnight``, ``Ocean``, ``Atlas``, ``Blank``)."""
        key = basemap.strip().lower()
        if key not in RUSTGIS_BASEMAPS:
            raise ValueError(
                f"Unknown RustGIS built-in basemap {basemap!r}. "
                f"Choose from {sorted(RUSTGIS_BASEMAPS.values())} or use add_basemap()."
            )
        label = RUSTGIS_BASEMAPS[key]
        self._active_map()["basemap"] = label
        self.basemap = label
        self.style = label
        self._sync_project_trait()

    def set_graticule(self, visible: bool = True) -> None:
        """Toggle coordinate graticule lines."""
        self._active_map()["graticule"] = bool(visible)
        self._sync_project_trait()

    # -------------------------------------------------------------------------
    # Basemaps & Tile Layers (XYZ, Vector, COG, PMTiles, WMS, Zarr)
    # -------------------------------------------------------------------------

    def add_basemap(
        self, basemap: str = "OpenStreetMap", **kwargs: Any
    ) -> LayerHandle | str:
        """Add a built-in RustGIS backdrop or an ``xyzservices`` tile basemap."""
        key = basemap.strip().lower()
        if key in RUSTGIS_BASEMAPS:
            self.set_basemap(basemap)
            return RUSTGIS_BASEMAPS[key]
        url, attribution = get_basemap_url(basemap)
        layer_name = str(kwargs.pop("name", basemap))
        return self.add_tile_layer(
            url,
            name=layer_name,
            attribution=str(kwargs.pop("attribution", attribution)),
            kind="raster",
            **kwargs,
        )

    def add_tile_layer(
        self,
        url: str,
        name: str | None = None,
        *,
        kind: str = "raster",
        attribution: str = "",
        opacity: float = 1.0,
        visible: bool = True,
        min_zoom: int = 0,
        max_zoom: int = 22,
        tile_size: int = 256,
        tms: bool = False,
        overlay: bool = False,
    ) -> LayerHandle:
        """Add a RustGIS tile layer (``raster``, ``vector``, ``style``, ``pmtiles``, ``cog``, ``wms``, ``zarr``).

        Note that tile URLs (including any query tokens) are synced to the
        embedded RustGIS origin so the browser can fetch tiles; ``to_html()``,
        ``to_dict()``, and ``save_rgis()`` redact secret query parameters by
        default.
        """
        clamped_opacity = max(0.0, min(1.0, float(opacity)))
        layer_id = name or self._next_id("tile")
        tiles = self._active_map().setdefault("tiles", [])
        tiles[:] = [t for t in tiles if t.get("name") != layer_id]
        tile_entry: dict[str, Any] = {
            "name": layer_id,
            "kind": str(kind),
            "url": str(url),
            "minZoom": int(min_zoom),
            "maxZoom": int(max_zoom),
            "tileSize": int(tile_size),
            "attribution": str(attribution),
            "visible": bool(visible),
            "opacity": clamped_opacity,
        }
        if tms:
            tile_entry["tms"] = True
        if overlay:
            tile_entry["overlay"] = True
        tiles.append(tile_entry)
        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": f"tile:{kind}",
                "url": url,
                "opacity": clamped_opacity,
                "visible": bool(visible),
            },
        }
        self._sync_project_trait()
        return LayerHandle(self, layer_id)

    def add_cog_layer(
        self,
        url: str,
        name: str | None = None,
        opacity: float = 1.0,
        visible: bool = True,
    ) -> LayerHandle:
        """Add a Cloud Optimized GeoTIFF (COG) layer rendered natively in RustGIS."""
        return self.add_tile_layer(
            url,
            name=name or self._next_id("cog"),
            kind="cog",
            opacity=opacity,
            visible=visible,
        )

    def add_pmtiles(
        self,
        url: str,
        name: str | None = None,
        opacity: float = 1.0,
        visible: bool = True,
    ) -> LayerHandle:
        """Add a PMTiles archive layer rendered natively in RustGIS."""
        return self.add_tile_layer(
            url,
            name=name or self._next_id("pmtiles"),
            kind="pmtiles",
            opacity=opacity,
            visible=visible,
        )

    def add_pmtiles_layer(
        self,
        url: str,
        name: str | None = None,
        *,
        layer_id: str | None = None,
        opacity: float = 1.0,
        visible: bool = True,
    ) -> LayerHandle:
        """Cross-backend alias for :meth:`add_pmtiles`."""
        if name is not None and layer_id is not None:
            raise ValueError("Pass either 'name' or 'layer_id', not both")
        return self.add_pmtiles(
            url,
            name=name or layer_id,
            opacity=opacity,
            visible=visible,
        )

    # -------------------------------------------------------------------------
    # Vector & Heatmap Layers
    # -------------------------------------------------------------------------

    def add_geojson(
        self,
        data: dict[str, Any] | str | Path,
        name: str | None = None,
        *,
        color: str = "#3388ff",
        stroke_color: str = "#1d4ed8",
        stroke_width: float = 1.6,
        opacity: float = 0.85,
        point_size: float = 6.0,
        visible: bool = True,
        fit_bounds: bool = True,
        label_field: str | None = None,
        heatmap: dict[str, Any] | None = None,
    ) -> LayerHandle:
        """Add GeoJSON data (dict, URL, file path, or GeoDataFrame) as a native RustGIS vector layer."""
        self._validate_opacity(opacity)
        if isinstance(data, str) and (
            data.startswith("http://") or data.startswith("https://")
        ):
            fc = fetch_geojson(data)
        else:
            fc = to_geojson(data)

        layer_id = name or self._next_id("geojson")
        dataset = _geojson_to_rustgis_dataset(layer_id, fc)
        amap = self._active_map()
        layers = amap.setdefault("layers", [])
        layers[:] = [lyr for lyr in layers if lyr.get("name") != layer_id]

        next_id = int(amap.get("next_layer_id", 1))
        amap["next_layer_id"] = next_id + 1

        fill_rgba = _parse_hex_rgba(color, 1.0)
        stroke_rgba = _parse_hex_rgba(stroke_color, 1.0)
        transparency = max(0.0, min(1.0, 1.0 - float(opacity)))

        layer_entry: dict[str, Any] = {
            "id": next_id,
            "name": layer_id,
            "visible": bool(visible),
            "dataset": dataset,
            "renderer": {
                "Single": {
                    "fill": fill_rgba,
                    "stroke": stroke_rgba,
                    "stroke_width": float(stroke_width),
                    "size": float(point_size),
                    "marker": "Circle",
                }
            },
            "labels": {
                "enabled": bool(label_field),
                "field": label_field or "",
                "size": 10.0,
                "color": [43, 43, 43, 255],
                "halo": True,
                "bold": False,
                "min_scale": None,
                "max_scale": None,
                "closest": None,
                "farthest": None,
                "placement": "Auto",
                "italic": False,
            },
            "transparency": transparency,
            "min_scale": None,
            "max_scale": None,
            "definition_query": None,
            "selection": [],
            "expanded": True,
            "selectable": True,
            "graphics": False,
            "blend": "Normal",
            "mask": None,
            "display_filters": [],
            "aggregation": heatmap,
            "extrusion": None,
            "priority": 0,
            "geometry_rev": 0,
        }
        layers.append(layer_entry)

        data_bounds = get_bounds(fc) if fit_bounds else None
        synced = False
        if fit_bounds and data_bounds:
            west, south, east, north = data_bounds
            if abs(east - west) > 1e-6 or abs(north - south) > 1e-6:
                self.fit_bounds([west, south, east, north])
                synced = True
            else:
                self.fly_to(west, south, zoom=max(float(self.zoom), 10.0))
                synced = True

        meta: dict[str, Any] = {
            "id": layer_id,
            "type": "geojson",
            "opacity": float(opacity),
            "visible": bool(visible),
        }
        if data_bounds is not None:
            meta["bounds"] = data_bounds
        else:
            self._register_lazy_bounds(layer_id, fc)
        self._layers = {
            **self._layers,
            layer_id: meta,
        }
        if not synced:
            self._sync_project_trait()
        return LayerHandle(self, layer_id)

    def add_vector(
        self,
        data: Any,
        name: str | None = None,
        **kwargs: Any,
    ) -> LayerHandle:
        """Add vector data (GeoDataFrame, GeoJSON, Shapefile, GeoPackage, etc.)."""
        return self.add_geojson(data, name=name, **kwargs)

    def add_heatmap(
        self,
        data: list[list[float] | tuple[float, ...]],
        name: str | None = None,
        *,
        radius: float = 25.0,
        opacity: float = 0.85,
        ramp: str | None = None,
        colormap: str | None = None,
        max_intensity: float | None = None,
    ) -> LayerHandle:
        """Add a point heatmap layer from ``[[lng, lat], ...]`` or ``[[lng, lat, weight], ...]``."""
        if ramp is not None and colormap is not None:
            raise ValueError("Pass either 'colormap' or 'ramp', not both")
        resolved_ramp = (
            str(colormap)
            if colormap is not None
            else (str(ramp) if ramp is not None else "Inferno")
        )
        features = []
        max_w = 1.0
        for pt in data:
            w = float(pt[2]) if len(pt) >= 3 else 1.0
            if w > max_w:
                max_w = w
            features.append(
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Point",
                        "coordinates": [float(pt[0]), float(pt[1])],
                    },
                    "properties": {"weight": w},
                }
            )
        fc = {"type": "FeatureCollection", "features": features}
        agg = {
            "hexagons": False,
            "size": 24.0,
            "heat": {
                "radius": float(radius),
                "weight": "weight",
                "max": float(max_intensity if max_intensity is not None else max_w),
                "ramp": resolved_ramp,
            },
        }
        self._project_dict.setdefault("requires", [])
        if "heat-map" not in self._project_dict["requires"]:
            self._project_dict["requires"].append("heat-map")
        return self.add_geojson(
            fc,
            name=name or self._next_id("heatmap"),
            opacity=opacity,
            point_size=0.0,
            heatmap=agg,
            fit_bounds=False,
        )

    # -------------------------------------------------------------------------
    # Layer Management
    # -------------------------------------------------------------------------

    def set_visibility(self, layer_id: str, visible: bool) -> None:
        """Show or hide a vector or tile layer by name."""
        lid = str(layer_id)
        amap = self._active_map()
        for lyr in amap.get("layers", []):
            if lyr.get("name") == lid:
                lyr["visible"] = bool(visible)
        for tile in amap.get("tiles", []):
            if tile.get("name") == lid:
                tile["visible"] = bool(visible)
        self._update_layer_meta(lid, visible=bool(visible))
        self._sync_project_trait()

    def set_opacity(self, layer_id: str, opacity: float) -> None:
        """Set layer opacity in ``[0.0, 1.0]`` (clamped for backwards compatibility)."""
        lid = str(layer_id)
        val = max(0.0, min(1.0, float(opacity)))
        amap = self._active_map()
        for lyr in amap.get("layers", []):
            if lyr.get("name") == lid:
                lyr["transparency"] = 1.0 - val
        for tile in amap.get("tiles", []):
            if tile.get("name") == lid:
                tile["opacity"] = val
        self._update_layer_meta(lid, opacity=val)
        self._sync_project_trait()

    def remove_layer(self, layer_id: str) -> None:
        """Remove a vector or tile layer by name."""
        lid = str(layer_id)
        amap = self._active_map()
        amap["layers"] = [
            lyr for lyr in amap.get("layers", []) if lyr.get("name") != lid
        ]
        amap["tiles"] = [t for t in amap.get("tiles", []) if t.get("name") != lid]
        if lid in self._layers:
            updated = dict(self._layers)
            del updated[lid]
            self._layers = updated
        self._sync_project_trait()

    # -------------------------------------------------------------------------
    # UI Commands (`ui.*`) & Project I/O
    # -------------------------------------------------------------------------

    def run_ui_command(
        self, command: str, params: dict[str, Any] | None = None
    ) -> None:
        """Run an allowed RustGIS ``ui.*`` interface command inside the embedded app."""
        cmd = str(command).strip()
        if not cmd.startswith("ui."):
            raise ValueError(
                f"Embedded RustGIS only allows ui.* commands, got {command!r}."
            )
        self.call_js_method("runCommand", cmd, params=dict(params or {}))

    def set_theme(self, theme: str) -> None:
        """Switch the RustGIS UI theme (``"light"`` or ``"dark"``)."""
        norm = "dark" if str(theme).strip().lower() == "dark" else "light"
        self.theme = norm
        self.run_ui_command("ui.theme", {"dark": norm == "dark"})

    def set_language(self, lang: str) -> None:
        """Switch the RustGIS interface language (e.g. ``"en"``, ``"de"``, ``"ja"``)."""
        self.lang = str(lang)
        self.run_ui_command("ui.language", {"lang": str(lang)})

    def open_pane(self, pane: str, visible: bool = True) -> None:
        """Toggle a RustGIS UI pane (e.g. ``"contents"``, ``"symbology"``, ``"geoprocessing"``)."""
        self.run_ui_command(f"ui.pane.{pane.strip()}", {"visible": bool(visible)})

    def load_project(self, project: dict[str, Any] | str | Path) -> None:
        """Load a ``.rgis`` project from a dictionary, JSON string, or file path."""
        if isinstance(project, dict):
            parsed = dict(project)
        elif isinstance(project, Path) or (
            isinstance(project, str) and not project.lstrip().startswith("{")
        ):
            parsed = json.loads(Path(project).read_text(encoding="utf-8"))
        else:
            parsed = json.loads(str(project))
        if not isinstance(parsed, dict) or "maps" not in parsed:
            raise ValueError(
                "Invalid RustGIS project: expected a JSON object with a 'maps' list."
            )
        self._project_dict = parsed
        self._sync_project_trait()

    def to_rustgis_project(self) -> dict[str, Any]:
        """Return a deep copy of the current ``.rgis`` project dictionary with URL secrets redacted."""
        copy: dict[str, Any] = json.loads(json.dumps(self._project_dict))
        for m in copy.get("maps", []):
            for tile in m.get("tiles", []):
                if isinstance(tile.get("url"), str):
                    tile["url"] = _redact_url_secrets(tile["url"])
        return copy

    def save_rgis(self, filepath: str | Path) -> Path:
        """Write the current ``.rgis`` project JSON to disk."""
        out = Path(filepath)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(self.to_rustgis_project(), indent=2),
            encoding="utf-8",
        )
        return out

    # -------------------------------------------------------------------------
    # Project Serialization & HTML Export
    # -------------------------------------------------------------------------

    def to_dict(self, include_calls: bool = True) -> dict[str, Any]:
        """Serialize this RustGIS widget to an ``anymap-ts`` project spec.

        Secret query parameters in tile URLs are redacted to ``REDACTED`` so
        exported specs never leak credentials; re-supply credentials after
        ``from_dict()`` if restored tile layers require authentication.
        """
        spec = super().to_dict(include_calls=include_calls)
        spec["rustgis_options"] = {
            "app_url": _redact_url_secrets(str(self.app_url)),
            "lang": str(self.lang),
            "theme": str(self.theme),
            "projection": str(self.projection),
            "basemap": str(self.basemap),
            "project": self.to_rustgis_project(),
        }
        return spec

    @classmethod
    def from_dict(
        cls,
        spec: dict[str, Any],
        *,
        allow_plugins: bool = False,
    ) -> RustGISMap:
        """Reconstruct a :class:`RustGISMap` from a spec produced by :meth:`to_dict`."""
        widget = super().from_dict(spec, allow_plugins=allow_plugins)
        assert isinstance(widget, RustGISMap)
        opts = spec.get("rustgis_options")
        if isinstance(opts, dict):
            if opts.get("app_url"):
                widget.app_url = validate_http_url_scheme(str(opts["app_url"]))
            if opts.get("lang") is not None:
                widget.lang = str(opts["lang"])
            if opts.get("theme") is not None:
                widget.theme = str(opts["theme"])
            if opts.get("projection"):
                widget.projection = str(opts["projection"])
            if opts.get("basemap"):
                widget.basemap = str(opts["basemap"])
            if isinstance(opts.get("project"), dict):
                widget.load_project(opts["project"])
        return widget

    def _generate_html_template(self) -> str:
        """Generate standalone HTML for RustGIS using the built bundle."""
        state = {
            "center": self.center,
            "zoom": self.zoom,
            "width": self.width,
            "height": self.height,
            "app_url": _redact_url_secrets(self.app_url),
            "lang": self.lang,
            "theme": self.theme,
            "projection": self.projection,
            "basemap": self.basemap,
            "_project": json.dumps(self.to_rustgis_project(), separators=(",", ":")),
            "layers": _redact_sensitive_mapping(dict(self._layers)),
            "controls": _redact_sensitive_mapping(dict(self._controls)),
            "js_calls": _redact_calls(self._get_export_js_calls()),
        }
        return self._generate_bundle_html(state)


__all__ = [
    "DEFAULT_RUSTGIS_APP_URL",
    "RUSTGIS_BASEMAPS",
    "RustGISMap",
    "get_rustgis_web_url",
]
