"""Regression tests for PR 1 security and redaction hardening."""

from __future__ import annotations

import io
import json
import os
import re
import socket
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from anymap_ts import (
    ArcGISMap,
    AzureMapsMap,
    CesiumMap,
    DeckGLMap,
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
from anymap_ts._http_security import (
    is_loopback_host,
    read_response_bounded,
    validate_http_url_scheme,
    validate_loopback_host_header,
    validate_loopback_origin,
    validate_public_http_url,
)
from anymap_ts.base import _is_sensitive_key
from anymap_ts.cli import _read_url_bounded, _stream_url_to_file, download_assets
from anymap_ts.explore import EXPLORE_SUPPORTED_BACKENDS
from anymap_ts.linked import GridMap
from anymap_ts.mcp_server import MapMcpServer
from anymap_ts.ogc import build_overpass_query, fetch_ogc_features
from anymap_ts.print_composer import PrintLayout
from anymap_ts.stac import search_stac_catalog
from anymap_ts.static_server import start_static_server, stop_static_server
from anymap_ts.storymap import StoryChapter, StoryMap, _safe_image_url
from anymap_ts.utils import _FETCH_URL_VALIDATOR, fetch_geojson
from anymap_ts.vector_tiles import register_local_vector_layer, stop_vector_tile_server


def _extract_state(html: str) -> dict:
    match = re.search(r"const state = (\{.*?\n\});", html, re.DOTALL)
    assert match, "exported page should define the state object"
    return json.loads(match.group(1))


# ---------------------------------------------------------------------------
# 1. Shared HTTP/URL/Loopback Security Module & Wiring
# ---------------------------------------------------------------------------


class TestHttpSecurityModule:
    def test_loopback_host_and_header_validation(self) -> None:
        assert is_loopback_host("127.0.0.1")
        assert is_loopback_host("localhost")
        assert is_loopback_host("::1")
        assert is_loopback_host("[::1]")
        assert not is_loopback_host("0.0.0.0")
        assert not is_loopback_host("[::1]evil.example")

        assert validate_loopback_host_header("127.0.0.1:8765")
        assert validate_loopback_host_header("localhost:3000")
        assert validate_loopback_host_header("[::1]:8080")
        assert not validate_loopback_host_header("")
        assert not validate_loopback_host_header(None)
        assert not validate_loopback_host_header("[::1]evil.example")
        assert not validate_loopback_host_header("127.0.0.1@evil.example")
        assert not validate_loopback_host_header("evil.example:8765")
        assert not validate_loopback_host_header("localhost:notaport")

    def test_loopback_origin_validation(self) -> None:
        assert validate_loopback_origin("http://127.0.0.1:8888")
        assert validate_loopback_origin("https://localhost:8443")
        assert validate_loopback_origin("http://[::1]:8080")
        assert not validate_loopback_origin("file://localhost")
        assert not validate_loopback_origin("ftp://127.0.0.1")
        assert not validate_loopback_origin("https://evil.example")
        assert not validate_loopback_origin("")

    def test_public_http_url_rejects_non_public_and_dns_errors(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for bad in (
            "file:///etc/passwd",
            "ftp://example.com/a",
            "http://127.0.0.1/a",
            "http://localhost./a",
            "http://169.254.169.254/latest/meta-data/",
            "http://100.64.0.1/internal",
            "http://[::ffff:127.0.0.1]/a",
            "http://[::ffff:169.254.169.254]/a",
            "http://service.internal/api",
            "http://printer.local/status",
        ):
            with pytest.raises(ValueError):
                validate_public_http_url(bad)

        def fail_dns(*args, **kwargs):
            raise socket.gaierror("name resolution failed")

        monkeypatch.setattr(socket, "getaddrinfo", fail_dns)
        with pytest.raises(ValueError, match="could not be resolved"):
            validate_public_http_url("https://unresolvable.example/data.json")

        def private_dns(*args, **kwargs):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 0))]

        monkeypatch.setattr(socket, "getaddrinfo", private_dns)
        with pytest.raises(ValueError, match="non-public IP"):
            validate_public_http_url("https://rebind.example/data.json")

        def public_dns(*args, **kwargs):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]

        monkeypatch.setattr(socket, "getaddrinfo", public_dns)
        assert (
            validate_public_http_url("https://public.example/data.json")
            == "https://public.example/data.json"
        )

    def test_read_response_bounded_enforces_header_and_stream_caps(self) -> None:
        class FakeResp:
            def __init__(self, data: bytes, headers: dict[str, str] | None = None):
                self._buf = io.BytesIO(data)
                self.headers = headers or {}

            def read(self, n: int = -1) -> bytes:
                return self._buf.read(n)

        ok = read_response_bounded(FakeResp(b"hello"), max_bytes=10)
        assert ok == b"hello"

        with pytest.raises(ValueError, match="Content-Length"):
            read_response_bounded(
                FakeResp(b"x", headers={"Content-Length": "100"}), max_bytes=10
            )

        with pytest.raises(ValueError, match="exceeded maximum allowed size"):
            read_response_bounded(FakeResp(b"0123456789abcdef"), max_bytes=10)

        class NoSizeArgResp:
            headers: dict[str, str] = {}

            def read(self) -> bytes:
                return b"unbounded"

        with pytest.raises(TypeError):
            read_response_bounded(NoSizeArgResp(), max_bytes=10)

    def test_validate_http_url_scheme(self) -> None:
        assert (
            validate_http_url_scheme("https://example.com/a") == "https://example.com/a"
        )
        with pytest.raises(ValueError, match="Unsupported URL scheme"):
            validate_http_url_scheme("file:///etc/passwd")


class TestServerAndFetcherHardening:
    def test_static_server_loopback_host_symlink_and_host_header(
        self, tmp_path: Path
    ) -> None:
        stop_static_server()
        outside = tmp_path / "outside.js"
        outside.write_text("secret", encoding="utf-8")
        served = tmp_path / "served"
        served.mkdir()
        (served / "ok.js").write_text("export const x = 1;", encoding="utf-8")
        symlink = served / "escape.js"
        os.symlink(outside, symlink)

        try:
            with pytest.raises(ValueError, match="loopback hosts"):
                start_static_server(
                    static_dir=served, host="0.0.0.0", allow_custom_dir=True
                )

            url = start_static_server(static_dir=served, allow_custom_dir=True)
            with urllib.request.urlopen(f"{url}/ok.js", timeout=5) as resp:
                assert resp.status == 200

            with pytest.raises(urllib.error.HTTPError) as sym_exc:
                urllib.request.urlopen(f"{url}/escape.js", timeout=5)
            assert sym_exc.value.code == 403

            bad_host_req = urllib.request.Request(
                f"{url}/ok.js", headers={"Host": "[::1]evil.example"}
            )
            with pytest.raises(urllib.error.HTTPError) as host_exc:
                urllib.request.urlopen(bad_host_req, timeout=5)
            assert host_exc.value.code == 403
        finally:
            stop_static_server()

    def test_vector_tile_server_rejects_file_origin_and_malformed_host(self) -> None:
        stop_vector_tile_server()
        fc = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {"id": 1},
                    "geometry": {"type": "Point", "coordinates": [0.0, 0.0]},
                }
            ],
        }
        try:
            info = register_local_vector_layer("pts", fc)
            req_origin = urllib.request.Request(
                info["bbox_url"], headers={"Origin": "file://localhost"}
            )
            with pytest.raises(urllib.error.HTTPError) as orig_exc:
                urllib.request.urlopen(req_origin, timeout=5)
            assert orig_exc.value.code == 403

            req_host = urllib.request.Request(
                info["bbox_url"], headers={"Host": "[::1]evil.example"}
            )
            with pytest.raises(urllib.error.HTTPError) as host_exc:
                urllib.request.urlopen(req_host, timeout=5)
            assert host_exc.value.code == 403
        finally:
            stop_vector_tile_server()

    def test_cli_fetch_and_pmtiles_reject_file_urls(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="Unsupported URL scheme"):
            _read_url_bounded("file:///etc/passwd")
        with pytest.raises(ValueError, match="Unsupported URL scheme"):
            _stream_url_to_file("file:///etc/passwd", tmp_path / "out.bin")
        with pytest.raises(ValueError, match="Unsupported URL scheme"):
            download_assets(
                tmp_path / "assets",
                packs=["static"],
                pmtiles_url="file:///etc/passwd",
                dry_run=True,
            )

    def test_fetch_geojson_stac_and_ogc_enforce_scheme_and_validator(self) -> None:
        with pytest.raises(ValueError, match="Unsupported URL scheme"):
            fetch_geojson("file:///etc/passwd")
        with pytest.raises(ValueError, match="Unsupported URL scheme"):
            search_stac_catalog("file:///etc/passwd")
        with pytest.raises(ValueError, match="Unsupported URL scheme"):
            fetch_ogc_features("file:///etc/passwd", "buildings")

        tok = _FETCH_URL_VALIDATOR.set(validate_public_http_url)
        try:
            with pytest.raises(ValueError, match="loopback or internal"):
                fetch_geojson("http://127.0.0.1:8080/data.geojson")
            with pytest.raises(ValueError, match="loopback or internal"):
                search_stac_catalog("http://127.0.0.1:8080/stac")
            with pytest.raises(ValueError, match="loopback or internal"):
                fetch_ogc_features("http://127.0.0.1:8080/ogc", "roads")
        finally:
            _FETCH_URL_VALIDATOR.reset(tok)

    def test_build_overpass_query_validates_finite_bbox(self) -> None:
        with pytest.raises(ValueError):
            build_overpass_query({"amenity": "cafe"}, [0.0, float("nan"), 1.0, 1.0])
        with pytest.raises(ValueError):
            build_overpass_query({"amenity": "cafe"}, [0.0, float("inf"), 1.0, 1.0])
        with pytest.raises(ValueError):
            build_overpass_query(
                {"amenity": "cafe"},
                ["0);out;", 0.0, 1.0, 1.0],  # type: ignore[list-item]
            )
        with pytest.raises(ValueError):
            build_overpass_query({"amenity": "cafe"}, [0.0, 1.0])


# ---------------------------------------------------------------------------
# 2. MCP Server Hardening
# ---------------------------------------------------------------------------


class TestMcpHardening:
    def test_mcp_redacts_direct_credential_traits_without_mutating_live_map(
        self, tmp_path: Path
    ) -> None:
        server = MapMcpServer(workspace_dir=tmp_path)
        mb = MapboxMap(access_token="pk.secret-mapbox-token", controls={})
        cs = CesiumMap(access_token="cesium-secret-ion-token")
        az = AzureMapsMap(subscription_key="azure-secret-sub-key")
        server.maps["mb"] = mb
        server.maps["cs"] = cs
        server.maps["az"] = az

        for mid, secret, attr in (
            ("mb", "pk.secret-mapbox-token", "access_token"),
            ("cs", "cesium-secret-ion-token", "access_token"),
            ("az", "azure-secret-sub-key", "subscription_key"),
        ):
            assert server._has_redacted_credentials(server.maps[mid]) is True
            exported = server.call_tool("export_map_html", {"map_id": mid})
            assert secret not in exported["html"]
            assert getattr(server.maps[mid], attr) == secret

    def test_mcp_feature_type_cannot_smuggle_urls_in_project_or_data(
        self, tmp_path: Path
    ) -> None:
        server = MapMcpServer(workspace_dir=tmp_path)
        server.call_tool("create_map", {"map_id": "m", "backend": "maplibre"})

        # Root project spec with "type": "Feature" rejected
        smuggled_project = {
            "type": "Feature",
            "schema_version": "1.0",
            "backend": "maplibre",
            "js_calls": [
                {
                    "id": 1,
                    "method": "addTileLayer",
                    "args": [],
                    "kwargs": {"url": "file:///etc/passwd"},
                }
            ],
        }
        proj_path = tmp_path / "smuggled.anymap.json"
        proj_path.write_text(json.dumps(smuggled_project), encoding="utf-8")
        with pytest.raises(ValueError, match="must not contain a 'type' key"):
            server.call_tool(
                "load_project", {"map_id": "bad", "input_path": "smuggled.anymap.json"}
            )

        # Dict claiming "type": "Feature" cannot smuggle url/data keys
        with pytest.raises(ValueError, match="file:// URLs are not allowed"):
            server.call_tool(
                "add_layer",
                {
                    "map_id": "m",
                    "layer_kind": "geojson",
                    "params": {
                        "data": {
                            "type": "Feature",
                            "geometry": {"type": "Point", "coordinates": [0, 0]},
                            "properties": {"name": "ok"},
                            "url": "file:///etc/passwd",
                        }
                    },
                },
            )

        # Fake Feature without "geometry" cannot hide URLs inside "properties"
        with pytest.raises(ValueError, match="file:// URLs are not allowed"):
            server._sanitize_data_param(
                {"type": "Feature", "properties": {"url": "file:///etc/passwd"}}
            )

    def test_mcp_create_backend_blocks_custom_assets_plugins_and_bad_urls(
        self, tmp_path: Path
    ) -> None:
        server = MapMcpServer(workspace_dir=tmp_path)

        with pytest.raises(ValueError, match="not allowed over MCP"):
            server.call_tool(
                "create_map",
                {
                    "map_id": "k",
                    "backend": "keplergl",
                    "options": {"allow_custom_assets": True},
                },
            )

        with pytest.raises(ValueError, match="not allowed over MCP"):
            server.call_tool(
                "create_map",
                {
                    "map_id": "g",
                    "backend": "geolibre",
                    "options": {"plugins": ["swipe"]},
                },
            )

        with pytest.raises(ValueError, match="loopback or internal"):
            server.call_tool(
                "create_map",
                {
                    "map_id": "ml-style",
                    "backend": "maplibre",
                    "options": {"style": "http://127.0.0.1:8080/style.json"},
                },
            )

        with pytest.raises(ValueError, match="file:// URLs are not allowed"):
            server.call_tool(
                "create_map",
                {
                    "map_id": "gl-img",
                    "backend": "globegl",
                    "options": {"globe_image_url": "file:///etc/passwd"},
                },
            )

        with pytest.raises(ValueError, match="loopback or internal"):
            server.call_tool(
                "create_map",
                {
                    "map_id": "arc-portal",
                    "backend": "arcgis",
                    "options": {"portal_url": "http://127.0.0.1:7443/portal"},
                },
            )

    def test_mcp_basemap_strips_leading_whitespace_before_scheme_check(
        self, tmp_path: Path
    ) -> None:
        server = MapMcpServer(workspace_dir=tmp_path)
        server.call_tool("create_map", {"map_id": "m", "backend": "maplibre"})
        with pytest.raises(ValueError, match="file:// URLs are not allowed"):
            server.call_tool(
                "add_layer",
                {
                    "map_id": "m",
                    "layer_kind": "basemap",
                    "params": {"basemap": "   file:///etc/passwd"},
                },
            )

    def test_mcp_export_image_uses_capture_html_releases_lock_and_filters_routes(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import threading

        server = MapMcpServer(workspace_dir=tmp_path)
        mb = MapboxMap(access_token="pk.super-secret-render", controls={})
        server.maps["mb"] = mb

        captured: dict[str, object] = {}

        def fake_render(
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
            captured["html"] = html_text
            captured["width"] = width
            captured["height"] = height
            lock_free_from_other_thread: list[bool] = []

            def probe_lock() -> None:
                acquired = server._lock.acquire(blocking=False)
                if acquired:
                    server._lock.release()
                lock_free_from_other_thread.append(acquired)

            t = threading.Thread(target=probe_lock)
            t.start()
            t.join(timeout=5)
            captured["lock_released"] = bool(
                lock_free_from_other_thread and lock_free_from_other_thread[0]
            )
            out_path.write_bytes(b"\x89PNG\r\n\x1a\nfake")

        monkeypatch.setattr(
            MapMcpServer,
            "_render_html_to_file_via_playwright",
            classmethod(fake_render),
        )
        res = server.call_tool(
            "export_map_image",
            {
                "map_id": "mb",
                "output_path": "out.png",
                "width": 99999,
                "height": 10,
            },
        )
        assert res["format"] == "png"
        assert captured["width"] == 4096
        assert captured["height"] == 64
        # Capture HTML uses _to_html_for_capture so Mapbox basemaps render in Playwright
        assert "pk.super-secret-render" in str(captured["html"])
        # Slow Playwright render must not hold server._lock
        assert captured["lock_released"] is True

        # User-visible export_map_html still redacts the token
        exported_html = server.call_tool("export_map_html", {"map_id": "mb"})
        assert "pk.super-secret-render" not in exported_html["html"]

        # Route guard policy verification
        allowed_uri = (tmp_path / "map.html").resolve().as_uri()
        assert MapMcpServer._is_allowed_playwright_request(allowed_uri, allowed_uri)
        assert MapMcpServer._is_allowed_playwright_request(
            "data:image/png;base64,AAAA", allowed_uri
        )
        assert MapMcpServer._is_allowed_playwright_request(
            "blob:null/1234", allowed_uri
        )
        assert not MapMcpServer._is_allowed_playwright_request(
            "file:///etc/passwd", allowed_uri
        )
        assert not MapMcpServer._is_allowed_playwright_request(
            "http://127.0.0.1:8080/internal", allowed_uri
        )
        assert not MapMcpServer._is_allowed_playwright_request(
            "http://169.254.169.254/latest/meta-data/", allowed_uri
        )

        # Per-host cache inside route guard avoids redundant DNS lookups per tile
        dns_calls = 0

        def counting_dns(*args, **kwargs):
            nonlocal dns_calls
            dns_calls += 1
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]

        monkeypatch.setattr(socket, "getaddrinfo", counting_dns)
        host_cache: dict[str, bool] = {}
        assert MapMcpServer._is_allowed_playwright_request(
            "https://tiles.example.org/0/0/0.png", allowed_uri, host_cache
        )
        assert MapMcpServer._is_allowed_playwright_request(
            "https://tiles.example.org/1/0/0.png", allowed_uri, host_cache
        )
        assert dns_calls == 1

    def test_mcp_daemon_threads_and_explore_data_schema_enum(
        self, tmp_path: Path
    ) -> None:
        server = MapMcpServer(workspace_dir=tmp_path)
        tools = {t["name"]: t for t in server.list_tools()}
        explore_enum = tools["explore_data"]["inputSchema"]["properties"]["backend"][
            "enum"
        ]
        assert explore_enum == list(EXPLORE_SUPPORTED_BACKENDS)
        assert "geolibre" not in explore_enum
        assert "keplergl" not in explore_enum
        assert "potree" not in explore_enum

        httpd = server.create_http_server(host="127.0.0.1", port=0)
        try:
            assert httpd.daemon_threads is True
        finally:
            httpd.server_close()

        try:
            server.start_preview_server(port=0)
            assert server._preview_server is not None
            assert server._preview_server.daemon_threads is True
        finally:
            server.stop_preview_server()


# ---------------------------------------------------------------------------
# 3. HTML & Project Secret Redaction Across All Backends + Validation
# ---------------------------------------------------------------------------


class TestBackendRedactionAndValidation:
    def test_sensitive_key_regex_and_geolibre_project_redaction(self) -> None:
        for key in ("subscription_key", "azure_key", "SubscriptionKey", "AzureKey"):
            assert _is_sensitive_key(key)

        m = MapLibreMap(controls={})
        m._sources = {
            "s1": {
                "type": "raster",
                "tiles": [
                    "https://tiles.example.com/{z}/{x}/{y}.png?api_key=TOPSECRET"
                ],
                "data": "https://data.example.com/a.geojson?token=DATA_SECRET",
            }
        }
        m._layers = {
            "l1": {
                "id": "l1",
                "type": "raster",
                "source": "s1",
                "paint": {"subscription_key": "SUB_SECRET", "raster-opacity": 0.9},
            }
        }
        proj = m.to_geolibre_project()
        dumped = json.dumps(proj)
        assert "TOPSECRET" not in dumped
        assert "DATA_SECRET" not in dumped
        assert "SUB_SECRET" not in dumped
        assert "REDACTED" in dumped

    def test_cesium_and_mapbox_redact_access_token_by_default(self) -> None:
        mb = MapboxMap(
            access_token="pk.mapbox-secret-123",
            style="https://api.example.com/style.json?access_token=style-secret-456",
            controls={},
        )
        mb.add_tile_layer(
            "https://tiles.example.com/{z}/{x}/{y}.png?api_key=tile-secret"
        )
        html_default = mb.to_html() or ""
        assert "pk.mapbox-secret-123" not in html_default
        assert "style-secret-456" not in html_default
        assert "tile-secret" not in html_default
        assert _extract_state(html_default)["access_token"] == ""

        html_with_key = mb.to_html(include_api_key=True) or ""
        assert _extract_state(html_with_key)["access_token"] == "pk.mapbox-secret-123"

        html_capture = mb._to_html_for_capture() or ""
        assert _extract_state(html_capture)["access_token"] == "pk.mapbox-secret-123"

        cs = CesiumMap(access_token="cesium-secret-999")
        cs.add_basemap(
            "https://tiles.example.com/{z}/{x}/{y}.png?api_key=cs-tile-secret"
        )
        cs_html = cs.to_html() or ""
        assert "cesium-secret-999" not in cs_html
        assert "cs-tile-secret" not in cs_html
        assert _extract_state(cs_html)["access_token"] == ""
        assert (
            _extract_state(cs.to_html(include_api_key=True) or "")["access_token"]
            == "cesium-secret-999"
        )
        assert (
            _extract_state(cs._to_html_for_capture() or "")["access_token"]
            == "cesium-secret-999"
        )

    def test_all_other_backends_redact_url_secrets_in_html_and_dict(self) -> None:
        secret = "SUPER_SECRET_KEY_XYZ"
        secret_url = f"https://tiles.example.com/layer?api_key={secret}"

        gl = GeoLibreMap(
            app_url=f"https://web.geolibre.app/?token={secret}",
            data=[secret_url],
            extra_params={"api_key": secret},
        )
        assert secret not in (gl.to_html() or "")
        assert secret not in json.dumps(gl.to_dict())

        ml = MapLibreMap(style=secret_url, controls={})
        ml.add_tile_layer(secret_url, name="t")
        assert secret not in (ml.to_html() or "")

        dk = DeckGLMap(controls={})
        dk.add_tile_layer(secret_url, name="t")
        assert secret not in (dk.to_html() or "")

        lf = LeafletMap()
        lf.add_tile_layer(secret_url, name="t")
        assert secret not in (lf.to_html() or "")

        ol = OpenLayersMap()
        ol.add_tile_layer(secret_url, name="t")
        assert secret not in (ol.to_html() or "")

        pt = PotreeViewer()
        pt.point_clouds = {"c1": {"url": secret_url}}
        assert secret not in (pt.to_html() or "")

        kp = KeplerGLMap(asset_base_url=secret_url, allow_custom_assets=True)
        kp.config = {"token": secret}
        assert secret not in (kp.to_html() or "")

        gg = GlobeGLMap(globe_image_url=secret_url)
        assert secret not in (gg.to_html() or "")
        assert secret not in json.dumps(gg.to_dict())

        ag = ArcGISMap(portal_url=secret_url)
        assert secret not in (ag.to_html() or "")
        assert secret not in json.dumps(ag.to_dict())

        rg = RustGISMap(app_url=f"https://web.rustgis.app/?token={secret}")
        assert secret not in (rg.to_html() or "")
        assert secret not in json.dumps(rg.to_dict())

        gm = GoogleMapsMap(api_key=secret)
        assert secret not in (gm.to_html() or "")

    def test_app_url_and_arcgis_sdk_version_validation(self) -> None:
        with pytest.raises(ValueError, match="Unsupported URL scheme"):
            GeoLibreMap(app_url="javascript:alert(1)")
        with pytest.raises(ValueError, match="Unsupported URL scheme"):
            GeoLibreMap.from_dict(
                {
                    "backend": "geolibre",
                    "geolibre_options": {"app_url": "file:///etc/passwd"},
                }
            )

        with pytest.raises(ValueError, match="Unsupported URL scheme"):
            RustGISMap(app_url="javascript:alert(1)")
        with pytest.raises(ValueError, match="Unsupported URL scheme"):
            RustGISMap.from_dict(
                {
                    "backend": "rustgis",
                    "rustgis_options": {"app_url": "file:///etc/passwd"},
                }
            )

        with pytest.raises(ValueError, match="Invalid ArcGIS sdk_version"):
            ArcGISMap(sdk_version="4.32/../../evil")
        with pytest.raises(ValueError, match="Invalid ArcGIS sdk_version"):
            ArcGISMap.from_dict(
                {
                    "backend": "arcgis",
                    "arcgis_options": {"sdk_version": "4.32?x=1"},
                }
            )
        assert ArcGISMap(sdk_version="4.32.1").sdk_version == "4.32.1"

    def test_mapbox_add_marker_and_add_markers_forward_allow_html(self) -> None:
        mb = MapboxMap(access_token="pk.test", controls={})
        mb.add_marker(-122.4, 37.8, popup="<b>Plain</b>")
        assert mb._js_calls[-1]["method"] == "addMarker"
        assert mb._js_calls[-1]["kwargs"]["allowHtml"] is False

        mb.add_marker(-122.4, 37.8, popup="<b>Rich</b>", allow_html=True)
        assert mb._js_calls[-1]["kwargs"]["allowHtml"] is True

        mb.add_markers(
            [{"lng": -122.4, "lat": 37.8, "popup": "<b>Item</b>"}],
            popup_column="popup",
        )
        assert mb._js_calls[-1]["method"] == "addMarkers"
        assert mb._js_calls[-1]["kwargs"]["allowHtml"] is False

        mb.add_markers(
            [{"lng": -122.4, "lat": 37.8, "popup": "<b>Item</b>"}],
            popup_column="popup",
            allow_html=True,
        )
        assert mb._js_calls[-1]["kwargs"]["allowHtml"] is True


# ---------------------------------------------------------------------------
# 4. CSS & Script Escaping in Python HTML Generators
# ---------------------------------------------------------------------------


class TestPythonHtmlGeneratorsHardening:
    def test_print_composer_sanitizes_legend_swatch_color(self) -> None:
        m = LeafletMap()
        layout = PrintLayout(
            m,
            legend_items=[
                {
                    "label": "Bad",
                    "color": "red; background-image:url(https://evil.example)",
                }
            ],
        )
        html = layout.to_html()
        assert "evil.example" not in html
        assert 'style="background:#3388ff"' in html
        svg = layout.to_svg()
        assert "evil.example" not in svg

    def test_linked_grid_validates_css_lengths(self) -> None:
        m1 = LeafletMap()
        m2 = LeafletMap()
        grid = GridMap(
            [m1, m2],
            gap="8px; } body { background: url(https://evil.example)",
            cell_height="400px; } .x { color: red",
            sync=False,
        )
        html = grid.to_html() or ""
        assert "evil.example" not in html
        assert ".x { color: red" not in html
        assert "gap: 8px;" in html
        assert "height: 400px;" in html

    def test_storymap_escapes_script_and_restricts_image_urls(self) -> None:
        assert (
            _safe_image_url("https://example.com/a.png") == "https://example.com/a.png"
        )
        assert (
            _safe_image_url("HTTPS://example.com/a.png") == "HTTPS://example.com/a.png"
        )
        assert _safe_image_url("data:image/png;base64,iVBORw0KGgo=") is not None
        assert _safe_image_url("DATA:IMAGE/WEBP;BASE64,UklGRg==") is not None
        assert _safe_image_url("data:image/svg+xml,<svg onload=alert(1)>") is None
        assert _safe_image_url("DATA:IMAGE/SVG+XML;base64,PHN2Zz4=") is None
        assert _safe_image_url("javascript:alert(1)") is None

        m = LeafletMap()
        story = StoryMap(
            m,
            chapters=[
                StoryChapter(
                    id="ch1<!--\u2028",
                    title="Chapter 1",
                    image="data:image/svg+xml,<svg onload=evil()/>",
                )
            ],
        )
        html = story.to_html()
        assert 'class="story-img"' not in html
        assert "onload=evil()" not in html
        chapters_script = html.split("var chapters = ", 1)[1].split(";\n", 1)[0]
        assert "\u2028" not in chapters_script
        assert "<!--" not in chapters_script
        assert "\\u003c" in chapters_script
        assert "\\u2028" in chapters_script
