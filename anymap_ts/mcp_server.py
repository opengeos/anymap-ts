"""Production Model Context Protocol (MCP) server for anymap-ts.

Zero-dependency JSON-RPC 2.0 MCP server supporting stdio and loopback
Streamable HTTP transports, all 16 anymap-ts mapping backends, typed tools,
live map resources, cartographic workflow prompts, workspace-confined HTML /
image / project exports, and an optional local HTTP preview server.

Run directly via::

    anymap-ts-mcp
    anymap-ts mcp --transport stdio
    anymap-ts mcp --transport http --port 8765
    python -m anymap_ts.mcp_server
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import contextlib
import html as html_lib
import inspect
import json
import math
import os
import socket
import sys
import tempfile
import threading
import urllib.parse
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from ._http_security import (
    LOOPBACK_HOSTS,
    is_loopback_host,
    validate_loopback_host_header,
    validate_loopback_origin,
    validate_public_http_url,
)
from ._version import __version__
from .ai_control import (
    ACTION_SCHEMAS,
    apply_action,
    describe_state,
    dispatch_choropleth,
)
from .base import (
    MapWidget,
    _redact_calls,
    _redact_sensitive_mapping,
    _redact_sensitive_value,
    _redact_url_secrets,
)
from .basemaps import BASEMAP_SHORTCUTS, MAPLIBRE_STYLES, get_basemap_names
from .explore import EXPLORE_SUPPORTED_BACKENDS, explore
from .export import HeadlessRenderer, build_cartographic_html
from .ogc import fetch_ogc_features, fetch_osm_overpass
from .print_composer import PrintLayout
from .protocols import BACKEND_CAPABILITIES, recommend_backend
from .solar import compute_viewshed
from .stac import search_stac_catalog
from .storymap import _SAFE_DATA_IMAGE_RE, StoryChapter, StoryMap
from .utils import _FETCH_URL_VALIDATOR

SUPPORTED_PROTOCOL_VERSIONS: tuple[str, ...] = ("2025-03-26", "2024-11-05")
MAX_HTTP_BODY_BYTES = 16 * 1024 * 1024  # 16 MiB
MIN_IMAGE_DIM = 64
MAX_IMAGE_DIM = 4096

SERVER_INSTRUCTIONS = (
    "anymap-ts MCP server manages interactive geospatial maps across 16 mapping "
    "backends (maplibre, mapbox, leaflet, openlayers, deckgl, cesium, keplergl, "
    "potree, geolibre, googlemaps, rustgis, arcgis, d3geo, globegl, echarts, "
    "azuremaps). Use recommend_backend or list_backends to select an engine, "
    "create_map or explore_data to start a map, add_layer, add_ogc_layer, "
    "search_stac, run_spatial_analysis, or apply_map_action to author data and "
    "camera moves, export_map_html, export_map_image, export_print_layout, or "
    "create_storymap to save outputs inside the workspace, and "
    "start_preview_server to inspect maps live in a browser."
)


def _is_loopback_origin(origin: str) -> bool:
    """Return True if an HTTP Origin header refers strictly to a loopback host."""
    return validate_loopback_origin(origin)


def _is_loopback_host_header(host_header: str) -> bool:
    """Return True if an HTTP Host header refers strictly to a loopback host."""
    return validate_loopback_host_header(host_header)


def _validate_remote_url(url: str) -> str:
    """Reject loopback, private, link-local, or cloud-metadata HTTP(S) targets (SSRF guard)."""
    return validate_public_http_url(url, require_dns=False)


def _validate_http_remote_url(raw_url: Any) -> str:
    """Validate that ``raw_url`` is a public ``http://`` or ``https://`` URL."""
    if not isinstance(raw_url, str) or not raw_url.strip():
        raise ValueError("URL parameter must be a non-empty string")
    cleaned = raw_url.strip()
    lower = cleaned.lower()
    if not lower.startswith(("http://", "https://")):
        raise ValueError(
            f"Remote URL {cleaned!r} must use 'http://' or 'https://' over MCP"
        )
    return _validate_remote_url(cleaned)


def _validate_bbox(raw_bbox: Any) -> list[float]:
    """Validate a ``[west, south, east, north]`` bounding box."""
    if not isinstance(raw_bbox, (list, tuple)) or len(raw_bbox) != 4:
        raise ValueError("bbox must contain 4 numbers: [west, south, east, north]")
    vals: list[float] = []
    for item in raw_bbox:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ValueError("bbox values must be finite numbers")
        fval = float(item)
        if not math.isfinite(fval):
            raise ValueError("bbox values must be finite numbers")
        vals.append(fval)
    return vals


def _safe_map_id(map_id: str) -> str:
    clean = str(map_id or "").strip()
    if not clean:
        raise ValueError("map_id must be a non-empty string")
    if "/" in clean or "\\" in clean or ".." in clean:
        raise ValueError("map_id must not contain path separators or '..'")
    return clean


class MapMcpServer:
    """Model Context Protocol (MCP) JSON-RPC 2.0 server managing live map widgets."""

    PROTOCOL_VERSION = "2024-11-05"

    def __init__(
        self,
        initial_maps: dict[str, Any] | None = None,
        *,
        workspace_dir: str | Path | None = None,
    ) -> None:
        self.maps: dict[str, Any] = dict(initial_maps or {})
        raw_ws = workspace_dir or os.environ.get("ANYMAP_MCP_WORKSPACE") or os.getcwd()
        self.workspace_dir: Path = Path(raw_ws).expanduser().resolve()
        self._lock = threading.RLock()
        self._preview_server: ThreadingHTTPServer | None = None
        self._preview_thread: threading.Thread | None = None
        self._preview_url: str | None = None

    # -------------------------------------------------------------------------
    # Path Confinement & Backend Registry
    # -------------------------------------------------------------------------

    def _resolve_workspace_path(self, raw_path: str | Path) -> Path:
        """Resolve ``raw_path`` strictly inside ``self.workspace_dir``."""
        if not raw_path or not str(raw_path).strip():
            raise ValueError("Path must be a non-empty string")
        candidate = Path(str(raw_path)).expanduser()
        if not candidate.is_absolute():
            candidate = self.workspace_dir / candidate
        resolved = candidate.resolve()
        if not resolved.is_relative_to(self.workspace_dir):
            raise ValueError(
                f"Path {raw_path!r} escapes configured workspace {str(self.workspace_dir)!r}"
            )
        return resolved

    def _sanitize_url_param(self, raw_url: Any) -> str:
        """Validate a URL or confine a local path strictly inside ``self.workspace_dir``."""
        if not isinstance(raw_url, str) or not raw_url.strip():
            raise ValueError("URL parameter must be a non-empty string")
        cleaned = raw_url.strip()
        lower = cleaned.lower()
        if lower.startswith("file:"):
            raise ValueError("file:// URLs are not allowed over MCP")
        if lower.startswith(("javascript:", "vbscript:")):
            raise ValueError("Script URLs are not allowed over MCP")
        if lower.startswith(("http://", "https://")):
            return _validate_remote_url(cleaned)
        if lower.startswith(("data:", "blob:")):
            raise ValueError("data: and blob: URLs are not allowed over MCP")
        return str(self._resolve_workspace_path(cleaned))

    _URL_SCHEME_PREFIXES: tuple[str, ...] = (
        "http://",
        "https://",
        "file:",
        "javascript:",
        "vbscript:",
        "data:",
        "blob:",
    )

    @classmethod
    def _sanitize_inline_string(cls, raw: str, *, context: str = "MCP") -> str:
        """Reject disallowed URL schemes and validate HTTP(S) URLs on arbitrary string fields."""
        cleaned = raw.strip()
        low = cleaned.lower()
        if low.startswith("file:"):
            raise ValueError(f"file:// URLs are not allowed in {context}")
        if low.startswith(("javascript:", "vbscript:", "data:", "blob:")):
            raise ValueError(
                f"Script, data:, and blob: URLs are not allowed in {context}"
            )
        if low.startswith(("http://", "https://")):
            return _validate_remote_url(cleaned)
        return raw

    def _sanitize_nested_value(self, obj: Any, *, context: str = "MCP") -> Any:
        """Recursively sanitize nested dicts/lists while preserving genuine GeoJSON Feature properties."""
        url_keys = {
            "url",
            "project_url",
            "app_url",
            "tile_url",
            "tiles",
            "pmtiles_url",
            "asset_base_url",
            "portal_url",
            "globe_image_url",
            "bump_image_url",
            "background_image_url",
            "sprite",
            "glyphs",
        }
        path_keys = {
            "data",
            "initial_data",
            "project",
            "geojson",
            "file",
            "filepath",
            "path",
        }

        if isinstance(obj, list):
            return [self._sanitize_nested_value(item, context=context) for item in obj]
        if isinstance(obj, dict):
            is_feature = obj.get("type") == "Feature" and "geometry" in obj
            out: dict[str, Any] = {}
            for k, v in obj.items():
                if is_feature and k == "properties" and isinstance(v, dict):
                    out[k] = v
                    continue
                kl = str(k).lower()
                if (
                    (kl in url_keys or kl.endswith("_url"))
                    and isinstance(v, str)
                    and v.strip()
                ):
                    out[k] = self._sanitize_url_param(v)
                elif kl == "tiles" and isinstance(v, list):
                    out[k] = [
                        (
                            self._sanitize_url_param(t)
                            if isinstance(t, str)
                            else self._sanitize_nested_value(t, context=context)
                        )
                        for t in v
                    ]
                elif kl in path_keys and isinstance(v, (str, dict, list)):
                    out[k] = self._sanitize_data_param(v)
                elif kl == "style":
                    if isinstance(v, str) and v.strip():
                        if v.strip().lower().startswith(self._URL_SCHEME_PREFIXES):
                            out[k] = self._sanitize_url_param(v)
                        else:
                            out[k] = v
                    else:
                        out[k] = self._sanitize_nested_value(v, context=context)
                else:
                    out[k] = self._sanitize_nested_value(v, context=context)
            return out
        if isinstance(obj, str):
            return self._sanitize_inline_string(obj, context=context)
        return obj

    def _sanitize_data_param(self, raw_data: Any) -> Any:
        """Confine local file paths and validate URLs inside ``data`` without mutating GeoJSON properties."""
        if isinstance(raw_data, str):
            cleaned = raw_data.strip()
            lower = cleaned.lower()
            if lower.startswith("file:"):
                raise ValueError("file:// URLs are not allowed over MCP")
            if lower.startswith(("javascript:", "vbscript:", "data:", "blob:")):
                raise ValueError(
                    "Script, data:, and blob: URLs are not allowed over MCP"
                )
            if lower.startswith(("http://", "https://")):
                return _validate_remote_url(cleaned)
            if lower.startswith(("{", "[")):
                # Only treat as inline JSON if it parses strictly as valid JSON;
                # otherwise confine it as a workspace file path (blocks `{x}/../etc`).
                try:
                    parsed = json.loads(cleaned)
                except json.JSONDecodeError:
                    return str(self._resolve_workspace_path(cleaned))
                return self._sanitize_data_param(parsed)
            return str(self._resolve_workspace_path(cleaned))
        if isinstance(raw_data, list):
            return [
                (
                    self._sanitize_data_param(item)
                    if isinstance(item, (str, dict, list))
                    else item
                )
                for item in raw_data
            ]
        if isinstance(raw_data, dict):
            return self._sanitize_nested_value(raw_data, context="MCP data")
        return raw_data

    def _sanitize_project_spec(self, spec: Any) -> dict[str, Any]:
        """Validate URL and path fields inside a loaded ``.anymap.json`` project spec."""
        if not isinstance(spec, dict):
            raise ValueError("Project spec must be a JSON object")
        if "type" in spec:
            raise ValueError("Project spec root must not contain a 'type' key")
        sanitized = self._sanitize_nested_value(spec, context="MCP project specs")
        if not isinstance(sanitized, dict):
            raise ValueError("Project spec must be a JSON object")
        return sanitized

    @staticmethod
    def _backend_registry() -> dict[str, type[Any]]:
        from . import (
            ArcGISMap,
            AzureMapsMap,
            CesiumMap,
            D3GeoMap,
            DeckGLMap,
            EChartsMap,
            GeoLibreMap,
            GlobeGLMap,
            GoogleMapsMap,
            KeplerGLMap,
            LeafletMap,
            MapboxMap,
            MapLibreMap,
            OpenLayersMap,
            PotreeViewer,
            RustGISMap,
        )

        return {
            "maplibre": MapLibreMap,
            "mapbox": MapboxMap,
            "leaflet": LeafletMap,
            "openlayers": OpenLayersMap,
            "deckgl": DeckGLMap,
            "cesium": CesiumMap,
            "keplergl": KeplerGLMap,
            "potree": PotreeViewer,
            "geolibre": GeoLibreMap,
            "googlemaps": GoogleMapsMap,
            "rustgis": RustGISMap,
            "arcgis": ArcGISMap,
            "d3geo": D3GeoMap,
            "globegl": GlobeGLMap,
            "echarts": EChartsMap,
            "azuremaps": AzureMapsMap,
        }

    def _create_backend(
        self,
        backend: str,
        center: list[float] | None = None,
        zoom: float | None = None,
        options: dict[str, Any] | None = None,
    ) -> Any:
        registry = self._backend_registry()
        key = backend.strip().lower()
        cls = registry.get(key)
        if cls is None:
            raise ValueError(
                f"Unknown backend {backend!r}. Choose from {sorted(registry)}"
            )
        sig = inspect.signature(cls.__init__)
        has_var_kw = any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        )
        allowed_params = {
            pname
            for pname, param in sig.parameters.items()
            if pname != "self"
            and not pname.startswith("_")
            and param.kind
            not in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
        }
        if has_var_kw:
            allowed_params |= {"width", "height", "style"}

        kwargs: dict[str, Any] = {}
        if center is not None:
            if not isinstance(center, (list, tuple)) or len(center) < 2:
                raise ValueError("center must be a [lng, lat] pair")
            if "center" in allowed_params:
                kwargs["center"] = [float(center[0]), float(center[1])]
        if zoom is not None and "zoom" in allowed_params:
            kwargs["zoom"] = float(zoom)

        # Allow safe non-secret constructor options accepted by the target backend
        blocked_keys = {
            "api_key",
            "access_token",
            "subscription_key",
            "token",
            "google_api_key",
            "ion_token",
            "mapbox_token",
            "cesium_token",
            "azure_key",
            "secret",
            "password",
            "allow_custom_assets",
            "plugins",
        }
        file_option_keys = {
            "project",
            "data",
            "initial_data",
            "geojson",
            "file",
            "filepath",
            "path",
        }
        url_option_keys = {
            "url",
            "project_url",
            "app_url",
            "asset_base_url",
            "portal_url",
            "globe_image_url",
            "bump_image_url",
            "background_image_url",
        }
        for opt_key, opt_val in (options or {}).items():
            if not isinstance(opt_key, str) or not opt_key.strip():
                raise ValueError("Option keys must be non-empty strings")
            if opt_key.startswith("_"):
                raise ValueError(
                    f"Private widget attribute {opt_key!r} is not allowed over MCP"
                )
            norm_key = opt_key.strip().lower()
            if norm_key in blocked_keys:
                if norm_key in {"allow_custom_assets", "plugins"}:
                    raise ValueError(f"Option {opt_key!r} is not allowed over MCP.")
                raise ValueError(
                    f"Passing secret parameter {opt_key!r} over MCP is not allowed; "
                    "configure provider credentials via environment variables instead."
                )
            if opt_key in {"center", "zoom"} and opt_key not in allowed_params:
                continue
            if opt_key not in allowed_params:
                raise ValueError(
                    f"Unsupported option {opt_key!r} for backend {key!r}. "
                    f"Allowed options: {sorted(allowed_params)}"
                )
            if norm_key in file_option_keys:
                opt_val = self._sanitize_data_param(opt_val)
            elif norm_key in url_option_keys or norm_key.endswith("_url"):
                if isinstance(opt_val, str) and not opt_val.strip():
                    opt_val = ""
                elif opt_val is not None:
                    opt_val = self._sanitize_url_param(opt_val)
            elif norm_key == "style":
                if isinstance(opt_val, str) and opt_val.strip():
                    if opt_val.strip().lower().startswith(self._URL_SCHEME_PREFIXES):
                        opt_val = self._sanitize_url_param(opt_val)
                elif isinstance(opt_val, dict):
                    opt_val = self._sanitize_nested_value(opt_val, context="MCP style")
            kwargs[opt_key] = opt_val
        return cls(**kwargs)

    _DIRECT_SECRET_TRAITS: tuple[str, ...] = (
        "access_token",
        "mapbox_token",
        "api_key",
        "subscription_key",
    )

    _REDACTABLE_STATE_TRAITS: tuple[str, ...] = (
        "_js_calls",
        "_layers",
        "_sources",
        "_controls",
        "_plugins",
        "project_data",
        "extra_params",
        "initial_data",
        "project_url",
        "app_url",
        "portal_url",
        "globe_image_url",
        "bump_image_url",
        "background_image_url",
        "style",
    )

    @classmethod
    def _has_redacted_credentials(cls, widget: Any) -> bool:
        """Return True if any live widget trait contains credentials that redaction alters."""
        trait_vals = getattr(widget, "_trait_values", None)
        if not isinstance(trait_vals, dict):
            return False
        for secret_key in cls._DIRECT_SECRET_TRAITS:
            sval = trait_vals.get(secret_key)
            if isinstance(sval, str) and sval.strip():
                return True
        for key in cls._REDACTABLE_STATE_TRAITS:
            val = trait_vals.get(key)
            if val is None:
                continue
            if key == "_js_calls" and isinstance(val, list):
                if _redact_calls(list(val)) != val:
                    return True
            elif isinstance(val, dict):
                if _redact_sensitive_mapping(dict(val)) != val:
                    return True
            elif isinstance(val, list):
                if _redact_sensitive_value(list(val)) != val:
                    return True
            elif isinstance(val, str):
                if _redact_url_secrets(val) != val:
                    return True
        return False

    @classmethod
    @contextlib.contextmanager
    def _redacted_widgets(cls, widgets: list[Any]):
        """Temporarily redact sensitive widget traits while exporting HTML/PDF."""
        saved_all: list[tuple[dict[str, Any], dict[str, Any]]] = []
        seen_ids: set[int] = set()
        try:
            for widget in widgets:
                trait_vals = getattr(widget, "_trait_values", None)
                if not isinstance(trait_vals, dict):
                    continue
                if id(trait_vals) in seen_ids:
                    continue
                seen_ids.add(id(trait_vals))
                saved: dict[str, Any] = {}
                saved_all.append((trait_vals, saved))
                for secret_key in cls._DIRECT_SECRET_TRAITS:
                    if secret_key in trait_vals and trait_vals[secret_key]:
                        saved[secret_key] = trait_vals[secret_key]
                        trait_vals[secret_key] = ""
                for key in cls._REDACTABLE_STATE_TRAITS:
                    if key in trait_vals and trait_vals[key] is not None:
                        saved[key] = trait_vals[key]
                        val = trait_vals[key]
                        if key == "_js_calls" and isinstance(val, list):
                            trait_vals[key] = _redact_calls(list(val))
                        elif isinstance(val, dict):
                            trait_vals[key] = _redact_sensitive_mapping(dict(val))
                        elif isinstance(val, list):
                            trait_vals[key] = _redact_sensitive_value(list(val))
                        elif isinstance(val, str):
                            trait_vals[key] = _redact_url_secrets(val)
            yield
        finally:
            for trait_vals, saved in reversed(saved_all):
                for key, orig in saved.items():
                    trait_vals[key] = orig

    @staticmethod
    def _add_geojson_to_widget(
        widget: Any,
        fc: dict[str, Any],
        name: str,
        fit_bounds: bool = True,
    ) -> str:
        """Add a GeoJSON FeatureCollection to ``widget`` if supported."""
        add_fn = getattr(widget, "add_geojson", None)
        if not callable(add_fn):
            raise ValueError(
                f"Backend {type(widget).__name__} does not support GeoJSON layers."
            )
        params = inspect.signature(add_fn).parameters
        if "fly_to" in params and "fit_bounds" not in params:
            res = add_fn(fc, name=name, fly_to=fit_bounds)
        elif "fit_bounds" in params:
            res = add_fn(fc, name=name, fit_bounds=fit_bounds)
        else:
            res = add_fn(fc, name=name)
        return str(res or name)

    @classmethod
    def _export_redacted_html(cls, widget: Any, title: str) -> str:
        """Render standalone HTML with credentials redacted without mutating live state."""
        with cls._redacted_widgets([widget]):
            html_out = widget.to_html(title=title) or ""
        return str(_redact_url_secrets(html_out))

    @staticmethod
    def _export_capture_html(widget: Any, title: str) -> str:
        """Render temporary HTML for headless Playwright image/PDF/SVG capture.

        Prefers ``widget._to_html_for_capture(title=...)`` when available so
        token-backed backends (Mapbox, Cesium, Azure, ArcGIS, Google Maps) can
        authenticate basemap tiles inside the short-lived Playwright document
        guarded by ``_install_playwright_route_guard``. User-visible HTML
        exports (``export_map_html`` and the preview server) continue to use
        ``_export_redacted_html``.
        """
        capture_fn = getattr(widget, "_to_html_for_capture", None)
        if callable(capture_fn):
            return str(capture_fn(title=title) or "")
        return str(widget.to_html(title=title) or "")

    @staticmethod
    def _is_allowed_playwright_request(
        url: str,
        allowed_file_uri: str,
        host_cache: dict[str, bool] | None = None,
    ) -> bool:
        """Allow only the temporary local HTML document, data:/blob:, and public HTTP(S) URLs."""
        cleaned = (url or "").strip()
        if not cleaned:
            return False
        low = cleaned.lower()
        if low.startswith(("data:", "blob:")):
            return True
        if low.startswith("file:"):
            base_uri = cleaned.split("#", 1)[0].split("?", 1)[0]
            return base_uri == allowed_file_uri
        if low.startswith(("http://", "https://")):
            host_key: str | None = None
            if host_cache is not None:
                try:
                    parsed = urllib.parse.urlsplit(cleaned)
                    _ = parsed.port
                    host_key = (parsed.hostname or "").strip().lower()
                except ValueError:
                    return False
                if not host_key:
                    return False
                cached = host_cache.get(host_key)
                if cached is not None:
                    return cached
            try:
                validate_public_http_url(cleaned, require_dns=True)
                allowed = True
            except ValueError:
                allowed = False
            if host_cache is not None and host_key:
                host_cache[host_key] = allowed
            return allowed
        return False

    @classmethod
    def _install_playwright_route_guard(cls, page: Any, html_path: Path) -> None:
        """Attach a Playwright network route filter blocking non-public and loopback requests.

        Known limitation: Chromium resolves hostnames independently after
        ``validate_public_http_url`` runs, so a DNS-rebinding TOCTOU window
        remains for attacker-controlled DNS resolvers.
        """
        allowed_uri = html_path.resolve().as_uri()
        host_cache: dict[str, bool] = {}

        def _handle_route(route: Any) -> None:
            req_url = str(getattr(route.request, "url", "") or "")
            if cls._is_allowed_playwright_request(req_url, allowed_uri, host_cache):
                route.continue_()
            else:
                route.abort("blockedbyclient")

        page.route("**/*", _handle_route)

    @classmethod
    def _render_svg_via_playwright(cls, html_text: str, width: int, height: int) -> str:
        """Render an SVG map widget in headless Playwright and return its outerHTML."""
        try:
            with HeadlessRenderer(block_private_network=True) as renderer:
                return renderer.render_svg(
                    html_text,
                    width=width,
                    height=height,
                )
        except Exception:
            return ""

    @classmethod
    def _render_html_to_file_via_playwright(
        cls,
        html_text: str,
        out_path: Path,
        *,
        width: int,
        height: int,
        as_pdf: bool,
        img_format: str = "png",
        wait_ms: int = 2500,
    ) -> None:
        """Render temporary capture HTML to PNG/JPEG/PDF in headless Playwright with network SSRF filtering."""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError(
                "Static image/PDF export over MCP requires Python Playwright "
                "(`pip install playwright && playwright install chromium`)."
            ) from exc

        def _run_sync() -> None:
            with tempfile.TemporaryDirectory(prefix="anymap_mcp_export_") as tmpdir:
                html_path = Path(tmpdir) / "map.html"
                html_path.write_text(html_text, encoding="utf-8")
                with sync_playwright() as pw:
                    browser = pw.chromium.launch(
                        headless=True,
                        args=[
                            "--use-gl=angle",
                            "--use-angle=swiftshader",
                            "--enable-webgl",
                        ],
                    )
                    try:
                        context = browser.new_context(
                            viewport={"width": width, "height": height},
                            device_scale_factor=1.0,
                        )
                        page = context.new_page()
                        cls._install_playwright_route_guard(page, html_path)
                        page.goto(
                            html_path.resolve().as_uri(),
                            wait_until="load",
                            timeout=60000,
                        )
                        try:
                            page.wait_for_load_state("networkidle", timeout=10000)
                        except Exception:
                            pass
                        if wait_ms > 0:
                            page.wait_for_timeout(wait_ms)
                        if as_pdf:
                            page.pdf(
                                path=str(out_path),
                                width=f"{width}px",
                                height=f"{height}px",
                                print_background=True,
                            )
                        else:
                            page.screenshot(
                                path=str(out_path),
                                type="jpeg" if img_format == "jpeg" else "png",
                                full_page=False,
                            )
                    finally:
                        browser.close()

        has_running_loop = False
        try:
            asyncio.get_running_loop()
            has_running_loop = True
        except RuntimeError:
            has_running_loop = False

        if has_running_loop:
            with ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(_run_sync).result()
        else:
            _run_sync()

    # -------------------------------------------------------------------------
    # MCP Tools Discovery
    # -------------------------------------------------------------------------

    def list_tools(self) -> list[dict[str, Any]]:
        """Return MCP tool definitions exposed by this server."""
        backend_enum = sorted(self._backend_registry().keys())
        return [
            {
                "name": "list_backends",
                "description": (
                    "List all 16 supported anymap-ts mapping backends and their "
                    "feature capability flags."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "backend": {
                            "type": "string",
                            "description": "Optional single backend name to inspect.",
                        }
                    },
                },
            },
            {
                "name": "recommend_backend",
                "description": (
                    "Recommend the best mapping backends matching a list of required "
                    "capability keys (e.g. ['globe_3d', 'offline_bundle'] or ['cog_raster'])."
                ),
                "inputSchema": {
                    "type": "object",
                    "required": ["requirements"],
                    "properties": {
                        "requirements": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Capability flags that must be True.",
                        }
                    },
                },
            },
            {
                "name": "list_basemaps",
                "description": "List available xyzservices/built-in basemap names.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Optional case-insensitive substring filter.",
                        },
                        "limit": {
                            "type": "integer",
                            "default": 50,
                            "minimum": 1,
                            "maximum": 500,
                        },
                    },
                },
            },
            {
                "name": "create_map",
                "description": (
                    "Create a new named map widget on any of the 16 supported backends."
                ),
                "inputSchema": {
                    "type": "object",
                    "required": ["map_id"],
                    "properties": {
                        "map_id": {"type": "string"},
                        "backend": {
                            "type": "string",
                            "enum": backend_enum,
                            "default": "maplibre",
                        },
                        "center": {
                            "type": "array",
                            "items": {"type": "number"},
                            "minItems": 2,
                            "maxItems": 2,
                            "description": "[longitude, latitude]",
                        },
                        "zoom": {"type": "number"},
                        "width": {"type": "string"},
                        "height": {"type": "string"},
                        "options": {
                            "type": "object",
                            "description": (
                                "Optional backend-specific keyword arguments such as "
                                "style, projection, globe_texture, theme, renderer, "
                                "basemap, scene, map_type, pitch, bearing."
                            ),
                        },
                    },
                },
            },
            {
                "name": "list_maps",
                "description": "List all active maps managed in the current MCP session.",
                "inputSchema": {"type": "object", "properties": {}},
            },
            {
                "name": "delete_map",
                "description": "Delete a named map from the current MCP session.",
                "inputSchema": {
                    "type": "object",
                    "required": ["map_id"],
                    "properties": {"map_id": {"type": "string"}},
                },
            },
            {
                "name": "describe_map_state",
                "description": (
                    "Inspect sanitized camera, layer, control, and selection state of a map."
                ),
                "inputSchema": {
                    "type": "object",
                    "required": ["map_id"],
                    "properties": {"map_id": {"type": "string"}},
                },
            },
            {
                "name": "list_map_actions",
                "description": (
                    "Return the formal JSON schemas for all typed actions accepted "
                    "by apply_map_action."
                ),
                "inputSchema": {"type": "object", "properties": {}},
            },
            {
                "name": "apply_map_action",
                "description": (
                    "Validate and apply a typed map action (fly_to, fit_bounds, "
                    "add_basemap, add_geojson, add_tile_layer, add_choropleth, "
                    "add_heatmap, add_marker, add_legend, add_layer_control, "
                    "set_visibility, set_opacity, set_paint_property, remove_layer)."
                ),
                "inputSchema": {
                    "type": "object",
                    "required": ["map_id", "action"],
                    "properties": {
                        "map_id": {"type": "string"},
                        "action": {"type": "object"},
                    },
                },
            },
            {
                "name": "add_layer",
                "description": (
                    "High-level layer authoring tool supporting basemap, tile, geojson, "
                    "vector, choropleth, heatmap, marker, cog, pmtiles, arcs, "
                    "flow_lines, effect_scatter, svg_map, layer_control, and legend."
                ),
                "inputSchema": {
                    "type": "object",
                    "required": ["map_id", "layer_kind"],
                    "properties": {
                        "map_id": {"type": "string"},
                        "layer_kind": {
                            "type": "string",
                            "enum": [
                                "basemap",
                                "tile",
                                "geojson",
                                "vector",
                                "choropleth",
                                "heatmap",
                                "marker",
                                "cog",
                                "pmtiles",
                                "arcs",
                                "flow_lines",
                                "effect_scatter",
                                "svg_map",
                                "layer_control",
                                "legend",
                            ],
                        },
                        "params": {
                            "type": "object",
                            "description": "Parameters forwarded to the backend's add_* method.",
                        },
                    },
                },
            },
            {
                "name": "explore_data",
                "description": (
                    "One-line data exploration creating a styled map widget from "
                    "GeoJSON, coordinate dicts, or a workspace vector file."
                ),
                "inputSchema": {
                    "type": "object",
                    "required": ["map_id", "data"],
                    "properties": {
                        "map_id": {"type": "string"},
                        "data": {
                            "description": (
                                "GeoJSON dict, list of coordinate dicts, or relative "
                                "file path inside the workspace."
                            )
                        },
                        "backend": {
                            "type": "string",
                            "enum": list(EXPLORE_SUPPORTED_BACKENDS),
                            "default": "maplibre",
                        },
                        "column": {"type": "string"},
                        "cmap": {"type": "string"},
                        "name": {"type": "string"},
                        "legend": {"type": "boolean", "default": True},
                    },
                },
            },
            {
                "name": "export_map_html",
                "description": (
                    "Export a named map to standalone HTML with secrets redacted. "
                    "Pass output_path to save inside the workspace instead of returning "
                    "the full HTML body."
                ),
                "inputSchema": {
                    "type": "object",
                    "required": ["map_id"],
                    "properties": {
                        "map_id": {"type": "string"},
                        "title": {"type": "string"},
                        "output_path": {
                            "type": "string",
                            "description": "Optional file path inside the workspace to write HTML.",
                        },
                    },
                },
            },
            {
                "name": "export_map_image",
                "description": (
                    "Export a named map to PNG/JPEG (via headless Chromium), "
                    "PDF, or native SVG (for D3GeoMap) inside the workspace."
                ),
                "inputSchema": {
                    "type": "object",
                    "required": ["map_id", "output_path"],
                    "properties": {
                        "map_id": {"type": "string"},
                        "output_path": {"type": "string"},
                        "format": {
                            "type": "string",
                            "enum": ["png", "jpeg", "pdf", "svg"],
                            "default": "png",
                        },
                        "width": {
                            "type": "integer",
                            "default": 1280,
                            "minimum": MIN_IMAGE_DIM,
                            "maximum": MAX_IMAGE_DIM,
                        },
                        "height": {
                            "type": "integer",
                            "default": 720,
                            "minimum": MIN_IMAGE_DIM,
                            "maximum": MAX_IMAGE_DIM,
                        },
                        "title": {"type": "string"},
                        "return_image": {
                            "type": "boolean",
                            "default": False,
                            "description": (
                                "When true and format is png/jpeg, also return an "
                                "inline base64 MCP image block for visual inspection."
                            ),
                        },
                    },
                },
            },
            {
                "name": "get_map_spec",
                "description": (
                    "Return the sanitized declarative project specification (to_dict) "
                    "for a named map."
                ),
                "inputSchema": {
                    "type": "object",
                    "required": ["map_id"],
                    "properties": {
                        "map_id": {"type": "string"},
                        "include_calls": {"type": "boolean", "default": True},
                    },
                },
            },
            {
                "name": "save_project",
                "description": (
                    "Save a named map's declarative JSON project specification to a "
                    "file inside the workspace."
                ),
                "inputSchema": {
                    "type": "object",
                    "required": ["map_id", "output_path"],
                    "properties": {
                        "map_id": {"type": "string"},
                        "output_path": {"type": "string"},
                    },
                },
            },
            {
                "name": "load_project",
                "description": (
                    "Load a saved declarative JSON project file from the workspace "
                    "into a named map in the current session."
                ),
                "inputSchema": {
                    "type": "object",
                    "required": ["map_id", "input_path"],
                    "properties": {
                        "map_id": {"type": "string"},
                        "input_path": {"type": "string"},
                    },
                },
            },
            {
                "name": "start_preview_server",
                "description": (
                    "Start (or return) a loopback 127.0.0.1 HTTP preview server "
                    "serving live standalone HTML pages for all active maps."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "port": {
                            "type": "integer",
                            "default": 0,
                            "description": "Port to bind on 127.0.0.1 (0 picks a free port).",
                        }
                    },
                },
            },
            {
                "name": "search_stac",
                "description": (
                    "Query a public STAC API catalog and optionally add matched "
                    "item footprints as a GeoJSON layer on an active map."
                ),
                "inputSchema": {
                    "type": "object",
                    "required": ["catalog_url"],
                    "properties": {
                        "catalog_url": {
                            "type": "string",
                            "description": "Public HTTP(S) STAC API base URL or /search endpoint.",
                        },
                        "bbox": {
                            "type": "array",
                            "items": {"type": "number"},
                            "minItems": 4,
                            "maxItems": 4,
                            "description": "[west, south, east, north] bounding box filter.",
                        },
                        "collections": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Optional STAC collection IDs.",
                        },
                        "datetime": {
                            "type": "string",
                            "description": "Optional RFC 3339 datetime or interval string.",
                        },
                        "query": {
                            "type": "object",
                            "description": "Optional STAC query property filter.",
                        },
                        "limit": {
                            "type": "integer",
                            "default": 10,
                            "minimum": 1,
                            "maximum": 100,
                        },
                        "map_id": {
                            "type": "string",
                            "description": "Optional active map ID to receive footprint polygons.",
                        },
                        "add_footprints": {
                            "type": "boolean",
                            "description": "Add matched footprints to map_id (defaults to true when map_id is set).",
                        },
                        "name": {
                            "type": "string",
                            "description": "Optional layer name when adding footprints.",
                        },
                        "fit_bounds": {"type": "boolean", "default": True},
                    },
                },
            },
            {
                "name": "add_ogc_layer",
                "description": (
                    "Fetch features from a public OGC API - Features collection or "
                    "OpenStreetMap Overpass endpoint and add them to an active map."
                ),
                "inputSchema": {
                    "type": "object",
                    "required": ["map_id", "source_type"],
                    "properties": {
                        "map_id": {"type": "string"},
                        "source_type": {
                            "type": "string",
                            "enum": ["ogc_features", "osm_overpass"],
                        },
                        "base_url": {
                            "type": "string",
                            "description": "Public HTTP(S) OGC API - Features server base URL (for ogc_features).",
                        },
                        "collection": {
                            "type": "string",
                            "description": "OGC API - Features collection ID (for ogc_features).",
                        },
                        "filter_cql": {
                            "type": "string",
                            "description": "Optional CQL filter expression (for ogc_features).",
                        },
                        "tags": {
                            "type": "object",
                            "description": "OSM tag filter mapping (for osm_overpass).",
                        },
                        "endpoint": {
                            "type": "string",
                            "description": "Optional Overpass API HTTP(S) endpoint URL (for osm_overpass).",
                        },
                        "bbox": {
                            "type": "array",
                            "items": {"type": "number"},
                            "minItems": 4,
                            "maxItems": 4,
                            "description": "[west, south, east, north] bounding box.",
                        },
                        "limit": {
                            "type": "integer",
                            "default": 100,
                            "minimum": 1,
                            "maximum": 1000,
                        },
                        "timeout": {
                            "type": "integer",
                            "default": 25,
                            "minimum": 1,
                            "maximum": 60,
                        },
                        "name": {"type": "string"},
                        "fit_bounds": {"type": "boolean", "default": True},
                    },
                },
            },
            {
                "name": "run_spatial_analysis",
                "description": (
                    "Run geospatial analysis (buffer, clip, spatial_join, or viewshed) "
                    "on GeoJSON or workspace files, optionally adding the result to an active map."
                ),
                "inputSchema": {
                    "type": "object",
                    "required": ["operation"],
                    "properties": {
                        "operation": {
                            "type": "string",
                            "enum": ["buffer", "clip", "spatial_join", "viewshed"],
                        },
                        "data": {
                            "description": "GeoJSON object or workspace file path (primary/left dataset)."
                        },
                        "distance_meters": {
                            "type": "number",
                            "description": "Buffer radius in meters (for buffer).",
                        },
                        "mask": {
                            "description": "Clip polygon mask GeoJSON or workspace file path (for clip)."
                        },
                        "right": {
                            "description": "Right-hand GeoJSON or workspace file path (for spatial_join)."
                        },
                        "predicate": {
                            "type": "string",
                            "enum": [
                                "intersects",
                                "contains",
                                "within",
                                "crosses",
                                "touches",
                                "overlaps",
                            ],
                            "default": "intersects",
                        },
                        "how": {
                            "type": "string",
                            "enum": ["inner", "left", "right"],
                            "default": "inner",
                        },
                        "elevations": {
                            "type": "array",
                            "description": "2D elevation grid in meters (for viewshed).",
                        },
                        "bounds": {
                            "type": "array",
                            "items": {"type": "number"},
                            "minItems": 4,
                            "maxItems": 4,
                            "description": "DEM [west, south, east, north] bounds (for viewshed).",
                        },
                        "observer_lng": {"type": "number"},
                        "observer_lat": {"type": "number"},
                        "observer_height": {"type": "number", "default": 2.0},
                        "target_height": {"type": "number", "default": 0.0},
                        "max_distance_m": {"type": "number"},
                        "earth_curvature": {"type": "boolean", "default": True},
                        "map_id": {
                            "type": "string",
                            "description": "Optional active map ID to display the output layer.",
                        },
                        "name": {
                            "type": "string",
                            "description": "Optional output layer name when map_id is set.",
                        },
                        "fit_bounds": {"type": "boolean", "default": True},
                        "output_path": {
                            "type": "string",
                            "description": "Optional workspace path to write the output GeoJSON.",
                        },
                    },
                },
            },
            {
                "name": "export_print_layout",
                "description": (
                    "Build a publication-ready PrintLayout from one or more active maps "
                    "and export SVG, HTML, or PDF strictly inside the workspace."
                ),
                "inputSchema": {
                    "type": "object",
                    "required": ["output_path"],
                    "properties": {
                        "map_id": {
                            "type": "string",
                            "description": "Single active map ID (use map_id or map_ids).",
                        },
                        "map_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "minItems": 1,
                            "description": "One or more active map IDs to compose in the layout.",
                        },
                        "output_path": {
                            "type": "string",
                            "description": "Workspace-relative or workspace-confined output file path.",
                        },
                        "format": {
                            "type": "string",
                            "enum": ["svg", "html", "pdf"],
                            "description": "Output format (defaults to suffix or 'svg').",
                        },
                        "title": {"type": "string", "default": "Map Layout"},
                        "subtitle": {"type": "string", "default": ""},
                        "author": {"type": "string", "default": ""},
                        "attribution": {
                            "type": "string",
                            "default": "Created with anymap-ts",
                        },
                        "legend_items": {
                            "type": "array",
                            "items": {"type": "object"},
                        },
                        "north_arrow": {"type": "boolean", "default": True},
                        "scale_bar": {"type": "boolean", "default": True},
                        "scale_units": {
                            "type": "string",
                            "enum": ["metric", "imperial"],
                            "default": "metric",
                        },
                        "graticule": {"type": "boolean", "default": True},
                        "inset_map": {"type": "boolean", "default": True},
                        "columns": {"type": "integer", "default": 1, "minimum": 1},
                        "width": {
                            "type": "integer",
                            "default": 1000,
                            "minimum": 400,
                            "maximum": MAX_IMAGE_DIM,
                        },
                        "height": {
                            "type": "integer",
                            "default": 700,
                            "minimum": 300,
                            "maximum": MAX_IMAGE_DIM,
                        },
                        "bounds": {
                            "type": "array",
                            "items": {"type": "number"},
                            "minItems": 4,
                            "maxItems": 4,
                        },
                        "vector_only": {"type": "boolean", "default": False},
                    },
                },
            },
            {
                "name": "create_storymap",
                "description": (
                    "Build a scrollytelling StoryMap HTML page from an active map and "
                    "chapter list, saving inside the workspace or returning HTML."
                ),
                "inputSchema": {
                    "type": "object",
                    "required": ["map_id", "chapters"],
                    "properties": {
                        "map_id": {"type": "string"},
                        "title": {"type": "string", "default": "StoryMap"},
                        "subtitle": {"type": "string", "default": ""},
                        "theme": {
                            "type": "string",
                            "enum": ["dark", "light"],
                            "default": "dark",
                        },
                        "chapters": {
                            "type": "array",
                            "minItems": 1,
                            "items": {
                                "type": "object",
                                "required": ["title"],
                                "properties": {
                                    "id": {"type": "string"},
                                    "title": {"type": "string"},
                                    "description": {"type": "string"},
                                    "center": {
                                        "type": "array",
                                        "items": {"type": "number"},
                                        "minItems": 2,
                                        "maxItems": 2,
                                    },
                                    "zoom": {"type": "number"},
                                    "bearing": {"type": "number"},
                                    "pitch": {"type": "number"},
                                    "layers": {"type": "object"},
                                    "layer_opacity": {"type": "object"},
                                    "image": {"type": "string"},
                                    "alignment": {
                                        "type": "string",
                                        "enum": ["left", "right"],
                                    },
                                },
                            },
                        },
                        "output_path": {
                            "type": "string",
                            "description": "Optional workspace-confined file path to write StoryMap HTML.",
                        },
                    },
                },
            },
        ]

    # -------------------------------------------------------------------------
    # MCP Resources & Prompts
    # -------------------------------------------------------------------------

    def list_resources(self) -> list[dict[str, Any]]:
        """Return static and active-map MCP resources."""
        resources: list[dict[str, Any]] = [
            {
                "uri": "anymap://backends",
                "name": "Supported Mapping Backends",
                "description": "Capability matrix for all 16 anymap-ts mapping backends.",
                "mimeType": "application/json",
            },
            {
                "uri": "anymap://basemaps",
                "name": "Available Basemaps",
                "description": "Catalog of available xyzservices and built-in basemaps.",
                "mimeType": "application/json",
            },
            {
                "uri": "anymap://actions",
                "name": "Typed Map Action Schemas",
                "description": "JSON schemas for all validated apply_map_action operations.",
                "mimeType": "application/json",
            },
            {
                "uri": "anymap://maps",
                "name": "Active Session Maps",
                "description": "Summary of all map widgets currently active in this server.",
                "mimeType": "application/json",
            },
        ]
        with self._lock:
            map_ids = sorted(self.maps.keys())
        for map_id in map_ids:
            resources.append(
                {
                    "uri": f"anymap://maps/{map_id}/state",
                    "name": f"Map State ({map_id})",
                    "description": f"Sanitized live camera, layer, and control state of {map_id}.",
                    "mimeType": "application/json",
                }
            )
            resources.append(
                {
                    "uri": f"anymap://maps/{map_id}/spec",
                    "name": f"Map Project Spec ({map_id})",
                    "description": f"Declarative project specification for {map_id}.",
                    "mimeType": "application/json",
                }
            )
        return resources

    def list_resource_templates(self) -> list[dict[str, Any]]:
        """Return URI templates for dynamic per-map resources."""
        return [
            {
                "uriTemplate": "anymap://maps/{map_id}/state",
                "name": "Map State",
                "description": "Sanitized camera, layer, and control state for a map ID.",
                "mimeType": "application/json",
            },
            {
                "uriTemplate": "anymap://maps/{map_id}/spec",
                "name": "Map Project Specification",
                "description": "Declarative project spec (to_dict) for a map ID.",
                "mimeType": "application/json",
            },
        ]

    def read_resource(self, uri: str) -> dict[str, Any]:
        """Read an ``anymap://`` resource URI and return an MCP resource content item."""
        if uri == "anymap://backends":
            payload: Any = BACKEND_CAPABILITIES
        elif uri == "anymap://basemaps":
            payload = {
                "basemaps": sorted(
                    set(get_basemap_names()) | set(BASEMAP_SHORTCUTS.keys())
                ),
                "shortcuts": sorted(BASEMAP_SHORTCUTS.keys()),
                "maplibre_styles": sorted(MAPLIBRE_STYLES.keys()),
            }
        elif uri == "anymap://actions":
            payload = {"actions": ACTION_SCHEMAS}
        elif uri == "anymap://maps":
            with self._lock:
                payload = {
                    "maps": [
                        {"map_id": mid, **describe_state(w)}
                        for mid, w in sorted(self.maps.items())
                    ]
                }
        elif uri.startswith("anymap://maps/"):
            rest = uri[len("anymap://maps/") :]
            parts = rest.split("/")
            if len(parts) != 2 or parts[1] not in {"state", "spec"}:
                raise ValueError(f"Unknown resource URI: {uri!r}")
            map_id, kind = parts
            with self._lock:
                if map_id not in self.maps:
                    raise ValueError(
                        f"Map {map_id!r} not found. Active maps: {sorted(self.maps)}"
                    )
                widget = self.maps[map_id]
                payload = (
                    describe_state(widget) if kind == "state" else widget.to_dict()
                )
        else:
            raise ValueError(f"Unknown resource URI: {uri!r}")

        return {
            "uri": uri,
            "mimeType": "application/json",
            "text": json.dumps(payload, indent=2),
        }

    def list_prompts(self) -> list[dict[str, Any]]:
        """Return built-in cartographic workflow prompts."""
        return [
            {
                "name": "create_thematic_map",
                "description": (
                    "Guide creating a styled thematic choropleth or point map and "
                    "exporting it to HTML or PNG."
                ),
                "arguments": [
                    {
                        "name": "topic",
                        "description": "Subject of the map (e.g. 'World Population').",
                        "required": True,
                    },
                    {
                        "name": "backend",
                        "description": "Preferred backend (default: maplibre, d3geo, or echarts).",
                        "required": False,
                    },
                ],
            },
            {
                "name": "build_3d_globe",
                "description": (
                    "Guide building a 3D storytelling globe with arcs, rings, and "
                    "extruded choropleths using GlobeGLMap or CesiumMap."
                ),
                "arguments": [
                    {
                        "name": "story",
                        "description": "What global flows or metrics to visualize.",
                        "required": True,
                    },
                    {
                        "name": "texture",
                        "description": "Globe texture preset (night, blue-marble, dark, day).",
                        "required": False,
                    },
                ],
            },
            {
                "name": "compare_backends",
                "description": (
                    "Select the best anymap-ts backend for a given set of geospatial "
                    "requirements."
                ),
                "arguments": [
                    {
                        "name": "requirements",
                        "description": "Comma-separated capability requirements.",
                        "required": True,
                    }
                ],
            },
        ]

    def get_prompt(
        self, name: str, arguments: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Render a named MCP prompt with arguments."""
        args = dict(arguments or {})
        if name == "create_thematic_map":
            topic = str(args.get("topic") or "Geospatial Data")
            backend = str(args.get("backend") or "maplibre")
            text = (
                f"Create an interactive thematic map about '{topic}' using the "
                f"'{backend}' backend via anymap-ts MCP tools: call create_map, "
                "add a basemap if appropriate, add the GeoJSON or choropleth layer "
                "with add_layer, add a legend and layer control, and export the "
                "finished map with export_map_html or start_preview_server."
            )
            return {
                "description": f"Thematic map workflow for {topic}",
                "messages": [
                    {"role": "user", "content": {"type": "text", "text": text}}
                ],
            }
        if name == "build_3d_globe":
            story = str(args.get("story") or "Global network flows")
            texture = str(args.get("texture") or "night")
            text = (
                f"Build a 3D WebGL storytelling globe for '{story}' using "
                f"create_map(backend='globegl', options={{'globe_texture': '{texture}'}}). "
                "Add animated great-circle routes with add_layer(layer_kind='arcs'), "
                "highlight key hubs, attach a layer control, and export standalone HTML."
            )
            return {
                "description": f"3D globe workflow for {story}",
                "messages": [
                    {"role": "user", "content": {"type": "text", "text": text}}
                ],
            }
        if name == "compare_backends":
            reqs = str(args.get("requirements") or "vector_geojson")
            text = (
                f"Use recommend_backend and list_backends to evaluate which "
                f"anymap-ts backends best satisfy: {reqs}. Summarize tradeoffs "
                "(offline support, API key requirements, 3D/projection features)."
            )
            return {
                "description": "Backend selection workflow",
                "messages": [
                    {"role": "user", "content": {"type": "text", "text": text}}
                ],
            }
        raise ValueError(f"Unknown prompt: {name!r}")

    # -------------------------------------------------------------------------
    # Local Preview Server (Loopback-Only)
    # -------------------------------------------------------------------------

    def start_preview_server(self, port: int = 0) -> str:
        """Start a loopback-only HTTP preview server for active maps."""
        with self._lock:
            if self._preview_server is not None and self._preview_url is not None:
                return self._preview_url

            server_ref = self

            class PreviewHandler(BaseHTTPRequestHandler):
                def do_GET(self) -> None:  # noqa: N802
                    host_hdr = self.headers.get("Host")
                    if not _is_loopback_host_header(host_hdr or ""):
                        self.send_response(403)
                        self.end_headers()
                        return
                    parsed = urllib.parse.urlparse(self.path)
                    path = parsed.path
                    if path in {"/", "/index.html"}:
                        with server_ref._lock:
                            snapshot = sorted(server_ref.maps.items())
                        items = []
                        for mid, widget in snapshot:
                            safe_mid = html_lib.escape(mid)
                            safe_cls = html_lib.escape(type(widget).__name__)
                            href = urllib.parse.quote(f"{mid}.html")
                            items.append(
                                f'<li><a href="/{href}">{safe_mid}</a> ({safe_cls})</li>'
                            )
                        body = (
                            "<!doctype html><html><head><meta charset='utf-8'>"
                            "<title>anymap-ts MCP Previews</title></head><body>"
                            "<h1>anymap-ts Active Maps</h1><ul>"
                            + ("".join(items) or "<li>No active maps yet.</li>")
                            + "</ul></body></html>"
                        ).encode("utf-8")
                        self.send_response(200)
                        self.send_header("Content-Type", "text/html; charset=utf-8")
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                        return

                    if path.startswith("/") and path.endswith(".html"):
                        raw_name = urllib.parse.unquote(path[1:-5])
                        with server_ref._lock:
                            widget = server_ref.maps.get(raw_name)
                            html_str = (
                                server_ref._export_redacted_html(
                                    widget, title=f"anymap-ts: {raw_name}"
                                )
                                if widget is not None
                                else None
                            )
                        if html_str is not None:
                            body = html_str.encode("utf-8")
                            self.send_response(200)
                            self.send_header("Content-Type", "text/html; charset=utf-8")
                            self.send_header("Content-Length", str(len(body)))
                            self.end_headers()
                            self.wfile.write(body)
                            return

                    self.send_response(404)
                    self.end_headers()

                def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                    return

            class _PreviewHTTPServer(ThreadingHTTPServer):
                daemon_threads = True
                allow_reuse_address = True

            httpd = _PreviewHTTPServer(("127.0.0.1", int(port)), PreviewHandler)
            bound_port = httpd.server_address[1]
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            self._preview_server = httpd
            self._preview_thread = thread
            self._preview_url = f"http://127.0.0.1:{bound_port}"
            return self._preview_url

    def stop_preview_server(self) -> None:
        """Stop the local preview server if running."""
        with self._lock:
            httpd = self._preview_server
            self._preview_server = None
            self._preview_thread = None
            self._preview_url = None
        if httpd is not None:
            httpd.shutdown()
            httpd.server_close()

    # -------------------------------------------------------------------------
    # Tool Execution
    # -------------------------------------------------------------------------

    def _dispatch_add_layer(
        self, widget: Any, layer_kind: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        p = dict(params or {})

        # Confine any local file paths passed in `data` or `url`
        if "data" in p:
            p["data"] = self._sanitize_data_param(p["data"])
        if "url" in p:
            p["url"] = self._sanitize_url_param(p["url"])

        if layer_kind == "basemap":
            basemap = str(
                p.pop("basemap", None) or p.pop("name", None) or "OpenStreetMap"
            ).strip()
            if basemap.lower().startswith(self._URL_SCHEME_PREFIXES):
                basemap = self._sanitize_url_param(basemap)
            explicit_name = p.get("name")
            res = widget.add_basemap(basemap, **p)
            return {"layer_id": res or explicit_name or basemap}
        if layer_kind == "tile":
            url = str(p.pop("url"))
            res = widget.add_tile_layer(url, **p)
            return {"layer_id": res}
        if layer_kind == "geojson":
            data = p.pop("data")
            res = widget.add_geojson(data, **p)
            return {"layer_id": res}
        if layer_kind == "vector":
            data = p.pop("data")
            res = widget.add_vector(data, **p)
            return {"layer_id": res}
        if layer_kind == "choropleth":
            data = p.pop("data", None)
            col_a = p.pop("column", None)
            col_b = p.pop("value_column", None)
            if col_a is not None and col_b is not None and str(col_a) != str(col_b):
                raise ValueError(
                    f"Conflicting choropleth column aliases: column={col_a!r} vs value_column={col_b!r}"
                )
            col_raw = col_a if col_a is not None else col_b
            if col_raw is None:
                if isinstance(data, list):
                    col_raw = "value"
                else:
                    raise ValueError(
                        "Choropleth layer requires a 'column' (or 'value_column') parameter."
                    )
            res = dispatch_choropleth(widget, data, str(col_raw), **p)
            return {"layer_id": res}
        if layer_kind == "heatmap":
            data = p.pop("data")
            res = widget.add_heatmap(data, **p)
            return {"layer_id": res}
        if layer_kind == "marker":
            lng = float(p.pop("lng"))
            lat = float(p.pop("lat"))
            res = widget.add_marker(lng, lat, **p)
            return {"marker_id": res}
        if layer_kind == "cog":
            url = str(p.pop("url"))
            res = widget.add_cog_layer(url, **p)
            return {"layer_id": res}
        if layer_kind == "pmtiles":
            url = str(p.pop("url"))
            add_pm = getattr(widget, "add_pmtiles_layer", None) or getattr(
                widget, "add_pmtiles", None
            )
            if add_pm is None:
                raise ValueError(
                    f"Backend {type(widget).__name__} does not support PMTiles layers."
                )
            pm_sig = inspect.signature(add_pm).parameters
            if "layer_id" in pm_sig and "name" not in pm_sig and "name" in p:
                p.setdefault("layer_id", p.pop("name"))
            res = add_pm(url, **p)
            return {"layer_id": res}
        if layer_kind == "arcs":
            data = p.pop("data")
            res = widget.add_arcs(data, **p)
            return {"layer_id": res}
        if layer_kind == "flow_lines":
            data = p.pop("data")
            res = widget.add_flow_lines(data, **p)
            return {"layer_id": res}
        if layer_kind == "effect_scatter":
            data = p.pop("data")
            res = widget.add_effect_scatter(data, **p)
            return {"layer_id": res}
        if layer_kind == "svg_map":
            svg = str(p.pop("svg"))
            res = widget.add_svg_map(svg, **p)
            return {"layer_id": res}
        if layer_kind == "layer_control":
            widget.add_layer_control(**p)
            return {"control": "layer-control"}
        if layer_kind == "legend":
            widget.add_legend(**p)
            return {"control": "legend"}

        raise ValueError(f"Unsupported layer_kind: {layer_kind!r}")

    def call_tool(
        self, name: str, arguments: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Dispatch a named MCP tool call and return a JSON-serializable result."""
        token = _FETCH_URL_VALIDATOR.set(validate_public_http_url)
        try:
            if name == "export_map_image":
                return self._export_map_image(dict(arguments or {}))
            if name == "export_print_layout":
                return self._export_print_layout(dict(arguments or {}))
            with self._lock:
                return self._call_tool_inner(name, arguments)
        finally:
            _FETCH_URL_VALIDATOR.reset(token)

    def _export_print_layout(self, args: dict[str, Any]) -> dict[str, Any]:
        """Snapshot print layout under ``self._lock`` and run PDF rendering outside it."""
        with self._lock:
            raw_ids = args.get("map_ids")
            if raw_ids is not None:
                if not isinstance(raw_ids, list) or not raw_ids:
                    raise ValueError("map_ids must be a non-empty list of map IDs")
                map_ids = [_safe_map_id(str(mid)) for mid in raw_ids]
            elif args.get("map_id") is not None:
                map_ids = [_safe_map_id(str(args["map_id"]))]
            else:
                raise ValueError("export_print_layout requires 'map_id' or 'map_ids'")

            widgets: list[Any] = []
            for mid in map_ids:
                if mid not in self.maps:
                    raise ValueError(
                        f"Map {mid!r} not found. Active maps: {sorted(self.maps)}"
                    )
                widgets.append(self.maps[mid])

            out_path = self._resolve_workspace_path(str(args["output_path"]))
            raw_fmt = args.get("format")
            if raw_fmt is not None:
                fmt = str(raw_fmt).strip().lower()
            else:
                suffix = out_path.suffix.lower()
                if suffix == ".html" or suffix == ".htm":
                    fmt = "html"
                elif suffix == ".pdf":
                    fmt = "pdf"
                else:
                    fmt = "svg"
            if fmt not in {"svg", "html", "pdf"}:
                raise ValueError(
                    f"Unsupported layout format {fmt!r}. Choose from 'svg', 'html', or 'pdf'."
                )

            layout_bounds = (
                _validate_bbox(args["bounds"])
                if args.get("bounds") is not None
                else None
            )
            legend_items = (
                list(args["legend_items"])
                if isinstance(args.get("legend_items"), list)
                else None
            )
            width_val = args.get("width")
            height_val = args.get("height")
            layout_w = max(
                400,
                min(MAX_IMAGE_DIM, int(1000 if width_val is None else width_val)),
            )
            layout_h = max(
                300,
                min(MAX_IMAGE_DIM, int(700 if height_val is None else height_val)),
            )
            cols_val = args.get("columns")
            layout = PrintLayout(
                widgets,
                title=str(args.get("title", "Map Layout")),
                subtitle=str(args.get("subtitle", "")),
                author=str(args.get("author", "")),
                attribution=str(args.get("attribution", "Created with anymap-ts")),
                legend_items=legend_items,
                north_arrow=bool(args.get("north_arrow", True)),
                scale_bar=bool(args.get("scale_bar", True)),
                scale_units=str(args.get("scale_units", "metric")),
                graticule=bool(args.get("graticule", True)),
                inset_map=bool(args.get("inset_map", True)),
                columns=int(1 if cols_val is None else cols_val),
                width=layout_w,
                height=layout_h,
                bounds=layout_bounds,
            )
            out_path.parent.mkdir(parents=True, exist_ok=True)
            if fmt == "svg":
                with self._redacted_widgets(widgets):
                    layout.to_svg(out_path)
                return {
                    "map_ids": map_ids,
                    "format": fmt,
                    "output_path": str(out_path),
                    "bytes": out_path.stat().st_size,
                }
            if fmt == "html":
                with self._redacted_widgets(widgets):
                    html_text = str(_redact_url_secrets(layout.to_html()))
                out_path.write_text(html_text, encoding="utf-8")
                return {
                    "map_ids": map_ids,
                    "format": fmt,
                    "output_path": str(out_path),
                    "bytes": out_path.stat().st_size,
                }

            # PDF: snapshot capture HTML (preserving provider tokens for short-lived
            # protected Chromium rendering) or redacted SVG under lock, then render outside lock.
            vector_only = bool(args.get("vector_only", False))
            capture_html = "" if vector_only else layout.to_html(use_capture=True)
            fallback_svg = ""
            if vector_only:
                with self._redacted_widgets(widgets):
                    fallback_svg = layout.to_svg()

        playwright_err: Exception | None = None
        if not vector_only:
            try:
                with HeadlessRenderer(block_private_network=True) as renderer:
                    renderer.render_pdf(
                        capture_html,
                        out_path,
                        width=layout_w,
                        height=layout_h,
                        wait_ms=1500,
                    )
                return {
                    "map_ids": map_ids,
                    "format": "pdf",
                    "output_path": str(out_path),
                    "bytes": out_path.stat().st_size,
                }
            except Exception as exc:
                playwright_err = exc

        try:
            import weasyprint  # type: ignore[import-untyped]

            if not fallback_svg:
                with self._lock, self._redacted_widgets(widgets):
                    fallback_svg = layout.to_svg()
            html_wrap = (
                "<!DOCTYPE html><html><body style='margin:0;padding:0'>"
                f"{fallback_svg}</body></html>"
            )
            weasyprint.HTML(string=html_wrap).write_pdf(str(out_path))
        except ImportError as exc:
            detail = f" (Playwright error: {playwright_err})" if playwright_err else ""
            raise ImportError(
                "PDF export requires either 'playwright' (pip install playwright && "
                "playwright install chromium) or 'weasyprint' (pip install weasyprint)."
                + detail
            ) from (playwright_err or exc)

        return {
            "map_ids": map_ids,
            "format": "pdf",
            "output_path": str(out_path),
            "bytes": out_path.stat().st_size,
        }

    def _export_map_image(self, args: dict[str, Any]) -> dict[str, Any]:
        """Snapshot map capture HTML under ``self._lock`` and run Playwright outside it."""
        map_id = _safe_map_id(str(args.get("map_id", "")))
        with self._lock:
            if map_id not in self.maps:
                raise ValueError(
                    f"Map {map_id!r} not found. Active maps: {sorted(self.maps)}"
                )
            widget = self.maps[map_id]
            out_path = self._resolve_workspace_path(str(args["output_path"]))
            fmt = str(args.get("format", "png")).strip().lower()
            if fmt == "jpg":
                fmt = "jpeg"
            if fmt not in {"png", "jpeg", "pdf", "svg"}:
                raise ValueError(
                    f"Unsupported export format {fmt!r}. Choose from 'png', 'jpeg', 'pdf', or 'svg'."
                )
            width = max(MIN_IMAGE_DIM, min(MAX_IMAGE_DIM, int(args.get("width", 1280))))
            height = max(
                MIN_IMAGE_DIM, min(MAX_IMAGE_DIM, int(args.get("height", 720)))
            )
            export_title: str | None = (
                str(args["title"]) if args.get("title") is not None else None
            )
            return_image = bool(args.get("return_image", False))

            if fmt != "pdf" and fmt != "svg":
                # Reject mismatched image file extensions so file suffix matches encoded bytes
                allowed_suffixes = {".jpg", ".jpeg"} if fmt == "jpeg" else {".png"}
                if out_path.suffix and out_path.suffix.lower() not in allowed_suffixes:
                    raise ValueError(
                        f"Output path extension {out_path.suffix!r} does not match "
                        f"requested format {fmt!r} (expected {sorted(allowed_suffixes)})."
                    )

            svg_text = ""
            capture_html = ""
            if fmt == "svg":
                if not hasattr(widget, "to_svg"):
                    raise ValueError(
                        f"Backend {type(widget).__name__} does not support native SVG export; "
                        "use D3GeoMap or export PNG/PDF instead."
                    )
                svg_text = str(widget.to_svg() or "").strip()
                if not svg_text:
                    capture_html = self._export_capture_html(
                        widget, title=export_title or map_id
                    )
            else:
                capture_html = self._export_capture_html(
                    widget, title=export_title or map_id
                )

        if fmt == "svg":
            if not svg_text:
                svg_text = self._render_svg_via_playwright(
                    capture_html, width=width, height=height
                ).strip()
            if not svg_text:
                raise ValueError(
                    "No SVG content available to export: widget has not rendered "
                    "SVG yet and headless Playwright SVG capture is unavailable."
                )
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(svg_text, encoding="utf-8")
            return {
                "map_id": map_id,
                "format": "svg",
                "output_path": str(out_path),
                "bytes": len(svg_text.encode("utf-8")),
            }

        out_path.parent.mkdir(parents=True, exist_ok=True)
        html_doc = build_cartographic_html(
            capture_html,
            title=export_title,
            north_arrow=(fmt == "pdf"),
            scale_bar=(fmt == "pdf"),
        )
        if fmt == "pdf":
            self._render_html_to_file_via_playwright(
                html_doc,
                out_path,
                width=width,
                height=height,
                as_pdf=True,
            )
            return {
                "map_id": map_id,
                "format": "pdf",
                "output_path": str(out_path),
                "bytes": out_path.stat().st_size,
            }
        self._render_html_to_file_via_playwright(
            html_doc,
            out_path,
            width=width,
            height=height,
            as_pdf=False,
            img_format=fmt,
        )
        raw_bytes = out_path.read_bytes()

        actual_fmt = "jpeg" if raw_bytes.startswith(b"\xff\xd8\xff") else "png"
        result_info: dict[str, Any] = {
            "map_id": map_id,
            "format": actual_fmt,
            "output_path": str(out_path),
            "bytes": len(raw_bytes),
        }
        if return_image:
            result_info["_mcp_image"] = {
                "type": "image",
                "data": base64.b64encode(raw_bytes).decode("ascii"),
                "mimeType": f"image/{actual_fmt}",
            }
        return result_info

    def _call_tool_inner(
        self, name: str, arguments: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        args = dict(arguments or {})

        if name == "list_backends":
            single = args.get("backend")
            if single:
                key = str(single).strip().lower()
                if key not in BACKEND_CAPABILITIES:
                    raise ValueError(
                        f"Unknown backend {single!r}. Available: {sorted(BACKEND_CAPABILITIES)}"
                    )
                return {"backend": key, "capabilities": BACKEND_CAPABILITIES[key]}
            return {
                "count": len(BACKEND_CAPABILITIES),
                "backends": sorted(BACKEND_CAPABILITIES.keys()),
                "capabilities": BACKEND_CAPABILITIES,
            }

        if name == "recommend_backend":
            reqs = list(args.get("requirements") or [])
            matches = recommend_backend(reqs)
            return {"requirements": reqs, "recommended": matches}

        if name == "list_basemaps":
            query = str(args.get("query") or "").strip().lower()
            limit = max(1, min(500, int(args.get("limit", 50))))
            names = sorted(set(get_basemap_names()) | set(BASEMAP_SHORTCUTS.keys()))
            if query:
                names = [n for n in names if query in n.lower()]
            return {
                "total": len(names),
                "basemaps": names[:limit],
                "maplibre_styles": sorted(MAPLIBRE_STYLES.keys()),
            }

        if name == "list_map_actions":
            return {"actions": ACTION_SCHEMAS}

        if name == "list_maps":
            return {
                "count": len(self.maps),
                "maps": [
                    {"map_id": mid, **describe_state(w)}
                    for mid, w in sorted(self.maps.items())
                ],
            }

        if name == "create_map":
            map_id = _safe_map_id(str(args["map_id"]))
            opts = dict(args.get("options") or {})
            if "width" in args and args["width"] is not None:
                opts.setdefault("width", str(args["width"]))
            if "height" in args and args["height"] is not None:
                opts.setdefault("height", str(args["height"]))
            widget = self._create_backend(
                backend=str(args.get("backend", "maplibre")),
                center=args.get("center"),
                zoom=args.get("zoom"),
                options=opts,
            )
            self.maps[map_id] = widget
            return {"map_id": map_id, "state": describe_state(widget)}

        if name == "explore_data":
            map_id = _safe_map_id(str(args["map_id"]))
            raw_data = self._sanitize_data_param(args["data"])
            explore_kwargs: dict[str, Any] = {
                "backend": str(args.get("backend", "maplibre")),
                "legend": bool(args.get("legend", True)),
            }
            if args.get("column"):
                explore_kwargs["column"] = str(args["column"])
            if args.get("cmap"):
                explore_kwargs["cmap"] = str(args["cmap"])
            if args.get("name"):
                explore_kwargs["name"] = str(args["name"])
            widget = explore(raw_data, **explore_kwargs)
            self.maps[map_id] = widget
            return {"map_id": map_id, "state": describe_state(widget)}

        if name == "load_project":
            map_id = _safe_map_id(str(args["map_id"]))
            in_path = self._resolve_workspace_path(str(args["input_path"]))
            raw_spec = json.loads(in_path.read_text(encoding="utf-8"))
            spec = self._sanitize_project_spec(raw_spec)
            widget = MapWidget.from_dict(spec)
            self.maps[map_id] = widget
            return {
                "map_id": map_id,
                "input_path": str(in_path),
                "state": describe_state(widget),
            }

        if name == "start_preview_server":
            port = int(args.get("port", 0))
            base_url = self.start_preview_server(port=port)
            map_urls = {
                mid: f"{base_url}/{urllib.parse.quote(mid)}.html"
                for mid in sorted(self.maps.keys())
            }
            return {"url": base_url, "maps": map_urls}

        if name == "search_stac":
            catalog_url = _validate_http_remote_url(args.get("catalog_url"))
            bbox = (
                _validate_bbox(args["bbox"]) if args.get("bbox") is not None else None
            )
            collections_raw = args.get("collections")
            collections = (
                [str(c) for c in collections_raw]
                if collections_raw is not None
                else None
            )
            dt_str = str(args["datetime"]) if args.get("datetime") is not None else None
            query_raw = args.get("query")
            stac_query = dict(query_raw) if isinstance(query_raw, dict) else None
            raw_limit = args.get("limit")
            limit = max(1, min(100, int(10 if raw_limit is None else raw_limit)))

            raw_map_id = args.get("map_id")
            target_map_id: str | None = (
                _safe_map_id(str(raw_map_id)) if raw_map_id is not None else None
            )
            add_footprints = (
                bool(args["add_footprints"])
                if "add_footprints" in args and args["add_footprints"] is not None
                else (target_map_id is not None)
            )
            if add_footprints and target_map_id is None:
                raise ValueError("map_id is required when add_footprints is True")
            target_widget: Any = None
            if target_map_id is not None:
                if target_map_id not in self.maps:
                    raise ValueError(
                        f"Map {target_map_id!r} not found. Active maps: {sorted(self.maps)}"
                    )
                target_widget = self.maps[target_map_id]

            fc = search_stac_catalog(
                catalog_url=catalog_url,
                bbox=bbox,
                collections=collections,
                datetime=dt_str,
                query=stac_query,
                limit=limit,
            )
            added_layer_id: str | None = None
            if add_footprints and target_widget is not None and fc.get("features"):
                layer_name = str(args.get("name") or "stac-results")
                fit_bounds = bool(args.get("fit_bounds", True))
                added_layer_id = self._add_geojson_to_widget(
                    target_widget,
                    fc,
                    name=layer_name,
                    fit_bounds=fit_bounds,
                )
            res_stac: dict[str, Any] = {
                "catalog_url": catalog_url,
                "count": len(fc.get("features") or []),
                "features": fc,
            }
            if target_map_id is not None:
                res_stac["map_id"] = target_map_id
            if added_layer_id is not None:
                res_stac["layer_id"] = added_layer_id
            return res_stac

        if name == "run_spatial_analysis":
            from .analysis import buffer_features, clip_features, spatial_join

            op = str(args.get("operation") or "").strip().lower()
            if op not in {"buffer", "clip", "spatial_join", "viewshed"}:
                raise ValueError(
                    f"Unsupported spatial analysis operation {op!r}. "
                    "Choose from 'buffer', 'clip', 'spatial_join', or 'viewshed'."
                )

            raw_map_id = args.get("map_id")
            target_map_id = (
                _safe_map_id(str(raw_map_id)) if raw_map_id is not None else None
            )
            target_widget = None
            if target_map_id is not None:
                if target_map_id not in self.maps:
                    raise ValueError(
                        f"Map {target_map_id!r} not found. Active maps: {sorted(self.maps)}"
                    )
                target_widget = self.maps[target_map_id]

            out_raw = args.get("output_path")
            out_path: Path | None = (
                self._resolve_workspace_path(str(out_raw)) if out_raw else None
            )

            extra_meta: dict[str, Any] = {}
            if op == "buffer":
                if "data" not in args:
                    raise ValueError("buffer operation requires 'data'")
                dist_raw = args.get("distance_meters")
                if isinstance(dist_raw, bool) or not isinstance(dist_raw, (int, float)):
                    raise ValueError(
                        "buffer operation requires a numeric 'distance_meters'"
                    )
                dist_m = float(dist_raw)
                if not math.isfinite(dist_m):
                    raise ValueError("distance_meters must be finite")
                data_san = self._sanitize_data_param(args["data"])
                fc = buffer_features(data_san, dist_m)
                extra_meta["distance_meters"] = dist_m
            elif op == "clip":
                if "data" not in args or "mask" not in args:
                    raise ValueError("clip operation requires 'data' and 'mask'")
                data_san = self._sanitize_data_param(args["data"])
                mask_san = self._sanitize_data_param(args["mask"])
                fc = clip_features(data_san, mask_san)
            elif op == "spatial_join":
                left_raw = args.get("data", args.get("left"))
                if left_raw is None or "right" not in args:
                    raise ValueError(
                        "spatial_join operation requires 'data' and 'right'"
                    )
                predicate = str(args.get("predicate", "intersects"))
                how = str(args.get("how", "inner"))
                left_san = self._sanitize_data_param(left_raw)
                right_san = self._sanitize_data_param(args["right"])
                fc = spatial_join(left_san, right_san, predicate=predicate, how=how)
                extra_meta["predicate"] = predicate
                extra_meta["how"] = how
            else:  # viewshed
                if "elevations" not in args or "bounds" not in args:
                    raise ValueError(
                        "viewshed operation requires 'elevations' and 'bounds'"
                    )
                if "observer_lng" not in args or "observer_lat" not in args:
                    raise ValueError(
                        "viewshed operation requires 'observer_lng' and 'observer_lat'"
                    )
                elev = args["elevations"]
                if not isinstance(elev, list) or not elev:
                    raise ValueError(
                        "viewshed elevations must be a non-empty 2D list of numbers"
                    )
                if len(elev) > 256 or any(
                    not isinstance(row, list) or len(row) > 256 for row in elev
                ):
                    raise ValueError(
                        "viewshed elevations grid exceeds maximum allowed size of 256x256"
                    )
                vs_bounds = _validate_bbox(args["bounds"])
                vs_res = compute_viewshed(
                    elevations=elev,
                    bounds=vs_bounds,
                    observer_lng=float(args["observer_lng"]),
                    observer_lat=float(args["observer_lat"]),
                    observer_height=float(args.get("observer_height", 2.0)),
                    target_height=float(args.get("target_height", 0.0)),
                    max_distance_m=(
                        float(args["max_distance_m"])
                        if args.get("max_distance_m") is not None
                        else None
                    ),
                    earth_curvature=bool(args.get("earth_curvature", True)),
                )
                fc = vs_res["geojson"]
                extra_meta.update(
                    {
                        "visible_count": vs_res["visible_count"],
                        "total_count": vs_res["total_count"],
                        "visible_fraction": vs_res["visible_fraction"],
                        "observer": vs_res["observer"],
                    }
                )

            added_layer_id = None
            if target_widget is not None:
                layer_name = str(args.get("name") or f"{op}-result")
                fit_bounds = bool(args.get("fit_bounds", True))
                added_layer_id = self._add_geojson_to_widget(
                    target_widget, fc, name=layer_name, fit_bounds=fit_bounds
                )

            if out_path is not None:
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(json.dumps(fc, indent=2), encoding="utf-8")

            res_analysis: dict[str, Any] = {
                "operation": op,
                "feature_count": len(fc.get("features") or []),
                "geojson": fc,
                **extra_meta,
            }
            if target_map_id is not None:
                res_analysis["map_id"] = target_map_id
            if added_layer_id is not None:
                res_analysis["layer_id"] = added_layer_id
            if out_path is not None:
                res_analysis["output_path"] = str(out_path)
            return res_analysis

        # Map-scoped tools
        map_scoped_tools = {
            "delete_map",
            "describe_map_state",
            "apply_map_action",
            "add_layer",
            "add_ogc_layer",
            "create_storymap",
            "get_map_spec",
            "save_project",
            "export_map_html",
        }
        if name not in map_scoped_tools:
            raise ValueError(f"Unknown MCP tool: {name!r}")

        map_id = _safe_map_id(str(args.get("map_id", "")))
        if map_id not in self.maps:
            raise ValueError(
                f"Map {map_id!r} not found. Active maps: {sorted(self.maps)}"
            )
        widget = self.maps[map_id]

        if name == "delete_map":
            del self.maps[map_id]
            return {"deleted": map_id, "remaining": sorted(self.maps.keys())}

        if name == "describe_map_state":
            return describe_state(widget)

        if name == "apply_map_action":
            raw_action = args["action"]
            if isinstance(raw_action, dict):
                # Normalize both flat and nested {"type": ..., "params": {...}} forms
                if isinstance(raw_action.get("params"), dict):
                    action_payload: dict[str, Any] = {
                        "type": raw_action.get("type"),
                        **raw_action["params"],
                    }
                else:
                    action_payload = dict(raw_action)
                if "url" in action_payload:
                    action_payload["url"] = self._sanitize_url_param(
                        action_payload["url"]
                    )
                if "data" in action_payload:
                    action_payload["data"] = self._sanitize_data_param(
                        action_payload["data"]
                    )
                if "basemap" in action_payload and isinstance(
                    action_payload["basemap"], str
                ):
                    bm_val = action_payload["basemap"].strip()
                    if bm_val.lower().startswith(
                        (
                            "http://",
                            "https://",
                            "file:",
                            "javascript:",
                            "vbscript:",
                            "data:",
                            "blob:",
                        )
                    ):
                        action_payload["basemap"] = self._sanitize_url_param(bm_val)
                return apply_action(widget, action_payload)
            return apply_action(widget, raw_action)

        if name == "add_layer":
            layer_kind = str(args["layer_kind"])
            layer_params = dict(args.get("params") or {})
            detail = self._dispatch_add_layer(widget, layer_kind, layer_params)
            return {
                "ok": True,
                "map_id": map_id,
                "layer_kind": layer_kind,
                **detail,
                "state": describe_state(widget),
            }

        if name == "add_ogc_layer":
            source_type = str(args.get("source_type") or "").strip().lower()
            if source_type not in {"ogc_features", "osm_overpass"}:
                raise ValueError(
                    f"Unsupported source_type {source_type!r}. "
                    "Choose 'ogc_features' or 'osm_overpass'."
                )
            fit_bounds = bool(args.get("fit_bounds", True))
            if source_type == "ogc_features":
                base_url = _validate_http_remote_url(args.get("base_url"))
                collection = str(args.get("collection") or "").strip()
                if not collection:
                    raise ValueError(
                        "ogc_features requires a non-empty 'collection' name"
                    )
                bbox = (
                    _validate_bbox(args["bbox"])
                    if args.get("bbox") is not None
                    else None
                )
                raw_ogc_limit = args.get("limit")
                limit = max(
                    1,
                    min(1000, int(100 if raw_ogc_limit is None else raw_ogc_limit)),
                )
                filter_cql = (
                    str(args["filter_cql"])
                    if args.get("filter_cql") is not None
                    else None
                )
                fc = fetch_ogc_features(
                    base_url,
                    collection,
                    bbox=bbox,
                    limit=limit,
                    filter_cql=filter_cql,
                )
                default_name = f"ogc-{collection}"
            else:
                tags_raw = args.get("tags")
                if not isinstance(tags_raw, dict) or not tags_raw:
                    raise ValueError(
                        "osm_overpass requires a non-empty 'tags' dictionary"
                    )
                if args.get("bbox") is None:
                    raise ValueError("osm_overpass requires a 'bbox' parameter")
                bbox = _validate_bbox(args["bbox"])
                endpoint = _validate_http_remote_url(
                    args.get("endpoint") or "https://overpass-api.de/api/interpreter"
                )
                timeout = max(1, min(60, int(args.get("timeout", 25))))
                fc = fetch_osm_overpass(
                    tags_raw, bbox, endpoint=endpoint, timeout=timeout
                )
                default_name = "osm-overpass"

            layer_name = str(args.get("name") or default_name)
            layer_id = self._add_geojson_to_widget(
                widget, fc, name=layer_name, fit_bounds=fit_bounds
            )
            return {
                "ok": True,
                "map_id": map_id,
                "source_type": source_type,
                "layer_id": layer_id,
                "feature_count": len(fc.get("features") or []),
                "state": describe_state(widget),
            }

        if name == "create_storymap":
            raw_chapters = args.get("chapters")
            if not isinstance(raw_chapters, list) or not raw_chapters:
                raise ValueError(
                    "create_storymap requires a non-empty list of 'chapters'"
                )
            story_title = str(args.get("title", "StoryMap"))
            story_subtitle = str(args.get("subtitle", ""))
            story_theme = str(args.get("theme", "dark"))

            out_raw = args.get("output_path")
            out_path = self._resolve_workspace_path(str(out_raw)) if out_raw else None

            default_center = list(getattr(widget, "center", [-122.4194, 37.7749]))
            chapter_objs: list[StoryChapter] = []
            for idx, item in enumerate(raw_chapters):
                if not isinstance(item, dict):
                    raise ValueError(f"Chapter at index {idx} must be a JSON object")
                img_raw = item.get("image")
                safe_img: str | None = None
                if img_raw is not None and str(img_raw).strip():
                    img_str = str(img_raw).strip()
                    img_low = img_str.lower()
                    if img_low.startswith(("http://", "https://")):
                        safe_img = _redact_url_secrets(
                            _validate_http_remote_url(img_str)
                        )
                    elif _SAFE_DATA_IMAGE_RE.fullmatch(img_str):
                        safe_img = img_str
                    else:
                        raise ValueError(
                            f"Chapter image URL {img_str!r} is not allowed over MCP"
                        )
                raw_center = item.get("center", default_center)
                if not isinstance(raw_center, (list, tuple)) or len(raw_center) < 2:
                    raise ValueError(f"Chapter {idx} center must be a [lng, lat] pair")
                chapter_objs.append(
                    StoryChapter(
                        id=str(item.get("id") or f"chapter-{idx + 1}"),
                        title=str(item.get("title") or f"Chapter {idx + 1}"),
                        description=str(item.get("description", "")),
                        center=[float(raw_center[0]), float(raw_center[1])],
                        zoom=float(item.get("zoom", 11.0)),
                        bearing=float(item.get("bearing", 0.0)),
                        pitch=float(item.get("pitch", 0.0)),
                        layers=dict(item.get("layers") or {}),
                        layer_opacity=dict(item.get("layer_opacity") or {}),
                        image=safe_img,
                        alignment=str(item.get("alignment", "left")),
                    )
                )

            story = StoryMap(
                widget,
                chapters=chapter_objs,
                title=story_title,
                subtitle=story_subtitle,
                theme=story_theme,
            )
            with self._redacted_widgets([widget]):
                html_text = story.to_html()

            if out_path is not None:
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(html_text, encoding="utf-8")
                return {
                    "map_id": map_id,
                    "title": story_title,
                    "chapter_count": len(chapter_objs),
                    "output_path": str(out_path),
                    "html_length": out_path.stat().st_size,
                }
            return {
                "map_id": map_id,
                "title": story_title,
                "chapter_count": len(chapter_objs),
                "html_length": len(html_text),
                "html": html_text,
            }

        if name == "get_map_spec":
            include_calls = bool(args.get("include_calls", True))
            return dict(widget.to_dict(include_calls=include_calls))

        if name == "save_project":
            out_path = self._resolve_workspace_path(str(args["output_path"]))
            out_path.parent.mkdir(parents=True, exist_ok=True)
            redacted_any = self._has_redacted_credentials(widget)
            spec = widget.to_dict()
            serialized = json.dumps(spec, indent=2)
            out_path.write_text(serialized, encoding="utf-8")
            return {
                "map_id": map_id,
                "output_path": str(out_path),
                "bytes": out_path.stat().st_size,
                "credentials_redacted": redacted_any,
            }

        if name == "export_map_html":
            title = str(args.get("title", map_id))
            out_raw = args.get("output_path")
            html_text = self._export_redacted_html(widget, title=title)
            if out_raw:
                out_path = self._resolve_workspace_path(str(out_raw))
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(html_text, encoding="utf-8")
                size = out_path.stat().st_size
                return {
                    "map_id": map_id,
                    "output_path": str(out_path),
                    "html_length": size,
                }
            return {"map_id": map_id, "html_length": len(html_text), "html": html_text}

        raise ValueError(f"Unknown MCP tool: {name!r}")

    # -------------------------------------------------------------------------
    # JSON-RPC 2.0 Dispatcher
    # -------------------------------------------------------------------------

    def handle_request(self, message: Any) -> dict[str, Any] | None:
        """Process a single JSON-RPC 2.0 MCP request and return the response dict."""
        if not isinstance(message, dict):
            return {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32600, "message": "Invalid Request"},
            }
        has_id = "id" in message
        req_id = message.get("id")
        method = message.get("method")
        params = message.get("params") or {}

        # JSON-RPC 2.0 notifications (requests omitting "id") must not receive a response
        if not has_id or (
            req_id is None and str(method or "").startswith("notifications/")
        ):
            return None

        return self._handle_request_dispatch(req_id, method, params)

    def _handle_request_dispatch(
        self, req_id: Any, method: Any, params: dict[str, Any]
    ) -> dict[str, Any]:
        try:
            if method == "initialize":
                requested_ver = str(params.get("protocolVersion") or "")
                negotiated = (
                    requested_ver
                    if requested_ver in SUPPORTED_PROTOCOL_VERSIONS
                    else self.PROTOCOL_VERSION
                )
                result: Any = {
                    "protocolVersion": negotiated,
                    "capabilities": {
                        "tools": {},
                        "resources": {},
                        "prompts": {},
                    },
                    "serverInfo": {
                        "name": "anymap-ts-mcp",
                        "version": __version__,
                    },
                    "instructions": SERVER_INSTRUCTIONS,
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": self.list_tools()}
            elif method == "tools/call":
                tool_name = str(params.get("name", ""))
                tool_args = params.get("arguments") or {}
                payload = self.call_tool(tool_name, tool_args)
                if (
                    tool_name in {"export_map_html", "create_storymap"}
                    and "html" in payload
                ):
                    structured = {k: v for k, v in payload.items() if k != "html"}
                    result = {
                        "content": [{"type": "text", "text": str(payload["html"])}],
                        "structuredContent": structured,
                    }
                elif "_mcp_image" in payload:
                    img_block = payload.pop("_mcp_image")
                    result = {
                        "content": [
                            {"type": "text", "text": json.dumps(payload)},
                            img_block,
                        ],
                        "structuredContent": payload,
                    }
                else:
                    result = {
                        "content": [{"type": "text", "text": json.dumps(payload)}],
                        "structuredContent": payload,
                    }
            elif method == "resources/list":
                result = {"resources": self.list_resources()}
            elif method == "resources/templates/list":
                result = {"resourceTemplates": self.list_resource_templates()}
            elif method == "resources/read":
                uri = str(params.get("uri", ""))
                result = {"contents": [self.read_resource(uri)]}
            elif method == "prompts/list":
                result = {"prompts": self.list_prompts()}
            elif method == "prompts/get":
                prompt_name = str(params.get("name", ""))
                prompt_args = params.get("arguments") or {}
                result = self.get_prompt(prompt_name, prompt_args)
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32000, "message": str(exc)},
            }

    # -------------------------------------------------------------------------
    # Transports: stdio & Loopback Streamable HTTP
    # -------------------------------------------------------------------------

    def serve_stdio(self) -> None:
        """Run a line-delimited JSON-RPC 2.0 MCP loop on stdin/stdout."""
        proto_out = sys.stdout
        try:
            for line in sys.stdin:
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    msg = json.loads(stripped)
                except json.JSONDecodeError as exc:
                    err = {
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {"code": -32700, "message": f"Parse error: {exc}"},
                    }
                    proto_out.write(json.dumps(err) + "\n")
                    proto_out.flush()
                    continue
                # Route any incidental backend print() diagnostics (such as
                # missing token notices) to stderr so stdout stays strictly
                # valid JSON-RPC 2.0 frames.
                with contextlib.redirect_stdout(sys.stderr):
                    resp = self.handle_request(msg)
                if resp is not None:
                    proto_out.write(json.dumps(resp) + "\n")
                    proto_out.flush()
        finally:
            self.stop_preview_server()

    def create_http_server(
        self,
        host: str = "127.0.0.1",
        port: int = 8765,
    ) -> ThreadingHTTPServer:
        """Create a loopback-only Streamable HTTP JSON-RPC 2.0 MCP server."""
        if not is_loopback_host(host):
            raise ValueError(
                f"HTTP MCP transport only binds to loopback hosts ({sorted(LOOPBACK_HOSTS)}), "
                f"got {host!r}."
            )
        bind_host = host.strip().strip("[]")
        mcp_server = self
        session_id = uuid.uuid4().hex

        class McpHttpHandler(BaseHTTPRequestHandler):
            def _send_json(self, status: int, body: Any) -> None:
                raw = json.dumps(body).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Mcp-Session-Id", session_id)
                self.end_headers()
                self.wfile.write(raw)

            def _check_origin(self) -> bool:
                host_hdr = self.headers.get("Host")
                if not _is_loopback_host_header(host_hdr or ""):
                    self._send_json(
                        403, {"error": "Forbidden non-loopback Host header"}
                    )
                    return False
                origin = self.headers.get("Origin")
                if origin and not _is_loopback_origin(origin):
                    self._send_json(
                        403, {"error": "Forbidden non-loopback Origin header"}
                    )
                    return False
                return True

            def do_GET(self) -> None:  # noqa: N802
                if not self._check_origin():
                    return
                if self.path == "/health":
                    with mcp_server._lock:
                        active_maps = len(mcp_server.maps)
                    self._send_json(
                        200,
                        {
                            "status": "ok",
                            "server": "anymap-ts-mcp",
                            "version": __version__,
                            "active_maps": active_maps,
                        },
                    )
                    return
                self._send_json(404, {"error": "Not found"})

            def do_POST(self) -> None:  # noqa: N802
                if not self._check_origin():
                    return
                if self.path not in {"/mcp", "/"}:
                    self._send_json(404, {"error": "Not found"})
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    self._send_json(400, {"error": "Invalid Content-Length"})
                    return
                if length <= 0:
                    self._send_json(400, {"error": "Request body must not be empty"})
                    return
                if length > MAX_HTTP_BODY_BYTES:
                    self._send_json(413, {"error": "Request body size exceeds limit"})
                    return
                raw = self.rfile.read(length)
                try:
                    msg = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    self._send_json(
                        400,
                        {
                            "jsonrpc": "2.0",
                            "id": None,
                            "error": {
                                "code": -32700,
                                "message": f"Parse error: {exc}",
                            },
                        },
                    )
                    return
                resp = mcp_server.handle_request(msg)
                if resp is None:
                    self.send_response(202)
                    self.send_header("Mcp-Session-Id", session_id)
                    self.end_headers()
                    return
                self._send_json(200, resp)

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        class _LoopbackHTTPServer(ThreadingHTTPServer):
            daemon_threads = True
            allow_reuse_address = True
            address_family = socket.AF_INET6 if ":" in bind_host else socket.AF_INET

        return _LoopbackHTTPServer((bind_host, int(port)), McpHttpHandler)

    def serve_http(self, host: str = "127.0.0.1", port: int = 8765) -> None:
        """Serve MCP JSON-RPC 2.0 over loopback HTTP at ``http://<host>:<port>/mcp``."""
        httpd = self.create_http_server(host=host, port=port)
        bound_port = httpd.server_address[1]
        url_host = f"[{host}]" if ":" in host else host
        sys.stderr.write(
            f"[anymap-ts-mcp] Listening on http://{url_host}:{bound_port}/mcp "
            f"(workspace: {self.workspace_dir})\n"
        )
        sys.stderr.flush()
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            httpd.server_close()
            self.stop_preview_server()


def run_mcp_server(
    *,
    transport: str = "stdio",
    host: str = "127.0.0.1",
    port: int = 8765,
    workspace_dir: str | Path | None = None,
) -> int:
    """Start the anymap-ts MCP server with the chosen transport."""
    explicit_ws = workspace_dir or os.environ.get("ANYMAP_MCP_WORKSPACE")
    server = MapMcpServer(workspace_dir=workspace_dir)
    if not explicit_ws and server.workspace_dir in {
        Path("/").resolve(),
        Path.home().resolve(),
    }:
        sys.stderr.write(
            f"[anymap-ts-mcp] Warning: --workspace / ANYMAP_MCP_WORKSPACE not set; "
            f"defaulting to broad directory {server.workspace_dir}. "
            "Pass --workspace <project-dir> to tighten file confinement.\n"
        )
        sys.stderr.flush()
    if transport == "http":
        server.serve_http(host=host, port=port)
    else:
        server.serve_stdio()
    return 0


def build_mcp_parser() -> argparse.ArgumentParser:
    """Build argument parser for the ``anymap-ts-mcp`` console entrypoint."""
    parser = argparse.ArgumentParser(
        prog="anymap-ts-mcp",
        description="Run the Model Context Protocol (MCP) server for anymap-ts.",
    )
    parser.add_argument(
        "--transport",
        choices=("stdio", "http"),
        default="stdio",
        help="MCP transport mode (default: stdio).",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Loopback bind host for HTTP transport (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Port for HTTP transport (default: 8765).",
    )
    parser.add_argument(
        "--workspace",
        default=None,
        help="Directory confining file read/write operations (default: current working directory).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for ``anymap-ts-mcp`` and ``python -m anymap_ts.mcp_server``."""
    args = build_mcp_parser().parse_args(argv)
    return run_mcp_server(
        transport=args.transport,
        host=args.host,
        port=args.port,
        workspace_dir=args.workspace,
    )


if __name__ == "__main__":
    sys.exit(main())


__all__ = [
    "LOOPBACK_HOSTS",
    "MapMcpServer",
    "SERVER_INSTRUCTIONS",
    "SUPPORTED_PROTOCOL_VERSIONS",
    "build_mcp_parser",
    "main",
    "run_mcp_server",
]
