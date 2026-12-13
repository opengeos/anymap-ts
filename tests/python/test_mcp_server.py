"""Comprehensive tests for the anymap-ts Model Context Protocol (MCP) server."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from anymap_ts.cli import build_parser
from anymap_ts.mcp_server import MapMcpServer, build_mcp_parser


def _sample_fc() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"name": "Region A", "score": 85.0},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [[-10, 20], [10, 20], [10, 40], [-10, 40], [-10, 20]]
                    ],
                },
            }
        ],
    }


def test_mcp_initialize_ping_discovery_and_all_16_backends(tmp_path: Path):
    server = MapMcpServer(workspace_dir=tmp_path)

    init = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-03-26"},
        }
    )
    assert init is not None
    assert init["result"]["protocolVersion"] == "2025-03-26"
    assert init["result"]["serverInfo"]["name"] == "anymap-ts-mcp"
    assert set(init["result"]["capabilities"].keys()) == {
        "tools",
        "resources",
        "prompts",
    }

    ping = server.handle_request({"jsonrpc": "2.0", "id": 2, "method": "ping"})
    assert ping == {"jsonrpc": "2.0", "id": 2, "result": {}}

    # Notification must not produce a response
    assert (
        server.handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"})
        is None
    )

    backends = server.call_tool("list_backends")
    assert backends["count"] == 16
    assert {"globegl", "echarts", "azuremaps", "d3geo", "arcgis", "rustgis"}.issubset(
        set(backends["backends"])
    )

    rec = server.call_tool(
        "recommend_backend", {"requirements": ["globe_3d", "offline_bundle"]}
    )
    assert "globegl" in rec["recommended"]
    assert "d3geo" in rec["recommended"]

    basemaps = server.call_tool("list_basemaps", {"query": "osm", "limit": 10})
    assert basemaps["total"] >= 1

    # Every one of the 16 backends instantiates cleanly via create_map
    for backend in backends["backends"]:
        res = server.call_tool(
            "create_map",
            {
                "map_id": f"m-{backend}",
                "backend": backend,
                "center": [0, 20],
                "zoom": 2,
            },
        )
        assert res["map_id"] == f"m-{backend}"

    listing = server.call_tool("list_maps")
    assert listing["count"] == 16

    deleted = server.call_tool("delete_map", {"map_id": "m-leaflet"})
    assert deleted["deleted"] == "m-leaflet"
    assert "m-leaflet" not in deleted["remaining"]


def test_mcp_layers_explore_projects_exports_resources_prompts_and_preview(
    tmp_path: Path,
):
    server = MapMcpServer(workspace_dir=tmp_path)

    # Create GlobeGL and add arcs + layer control
    server.call_tool(
        "create_map",
        {
            "map_id": "globe",
            "backend": "globegl",
            "options": {"globe_texture": "night"},
        },
    )
    arc_res = server.call_tool(
        "add_layer",
        {
            "map_id": "globe",
            "layer_kind": "arcs",
            "params": {
                "name": "routes",
                "data": [
                    {
                        "startLat": 40.7,
                        "startLng": -74.0,
                        "endLat": 51.5,
                        "endLng": -0.1,
                    }
                ],
            },
        },
    )
    assert arc_res["ok"] is True
    assert arc_res["state"]["layer_count"] == 1

    # Explore data on ECharts backend
    exp = server.call_tool(
        "explore_data",
        {
            "map_id": "ec",
            "data": _sample_fc(),
            "backend": "echarts",
            "column": "score",
        },
    )
    assert exp["state"]["backend"] == "EChartsMap"

    # Typed action: add_layer_control
    act = server.call_tool(
        "apply_map_action",
        {
            "map_id": "ec",
            "action": {"type": "add_layer_control", "position": "top-right"},
        },
    )
    assert act["ok"] is True

    # Save & reload project spec inside workspace
    saved = server.call_tool(
        "save_project", {"map_id": "globe", "output_path": "out/globe.anymap.json"}
    )
    assert Path(saved["output_path"]).is_file()
    loaded = server.call_tool(
        "load_project",
        {"map_id": "globe-restored", "input_path": "out/globe.anymap.json"},
    )
    assert loaded["state"]["backend"] == "GlobeGLMap"

    # Export HTML to file inside workspace
    html_res = server.call_tool(
        "export_map_html",
        {"map_id": "ec", "title": "ECharts Demo", "output_path": "out/ec.html"},
    )
    html_file = Path(html_res["output_path"])
    assert html_file.is_file()
    assert "ECharts Demo" in html_file.read_text(encoding="utf-8")

    # Resources & templates
    rlist = server.handle_request(
        {"jsonrpc": "2.0", "id": 10, "method": "resources/list"}
    )
    assert rlist is not None
    uris = [r["uri"] for r in rlist["result"]["resources"]]
    assert "anymap://backends" in uris
    assert "anymap://maps/globe/state" in uris
    assert "anymap://maps/globe/spec" in uris

    rread = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 11,
            "method": "resources/read",
            "params": {"uri": "anymap://maps/globe/state"},
        }
    )
    assert rread is not None
    state_json = json.loads(rread["result"]["contents"][0]["text"])
    assert state_json["backend"] == "GlobeGLMap"

    # Prompts
    plist = server.handle_request(
        {"jsonrpc": "2.0", "id": 12, "method": "prompts/list"}
    )
    assert plist is not None
    assert len(plist["result"]["prompts"]) >= 3
    pget = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 13,
            "method": "prompts/get",
            "params": {
                "name": "build_3d_globe",
                "arguments": {"story": "Global shipping", "texture": "night"},
            },
        }
    )
    assert pget is not None
    assert "Global shipping" in pget["result"]["messages"][0]["content"]["text"]

    # Local loopback preview server
    try:
        prev = server.call_tool("start_preview_server", {"port": 0})
        assert prev["url"].startswith("http://127.0.0.1:")
        with urllib.request.urlopen(prev["url"] + "/", timeout=5) as resp:
            index_html = resp.read().decode("utf-8")
            assert "globe" in index_html
        with urllib.request.urlopen(prev["maps"]["ec"], timeout=5) as resp:
            page_html = resp.read().decode("utf-8")
            assert "anymap-ts: ec" in page_html
    finally:
        server.stop_preview_server()


def test_mcp_security_path_confinement_and_secret_blocking(tmp_path: Path):
    server = MapMcpServer(workspace_dir=tmp_path)
    server.call_tool("create_map", {"map_id": "m", "backend": "maplibre"})

    # Path traversal rejected
    with pytest.raises(ValueError, match="escapes configured workspace"):
        server.call_tool(
            "export_map_html", {"map_id": "m", "output_path": "../escape.html"}
        )

    with pytest.raises(ValueError, match="escapes configured workspace"):
        server.call_tool(
            "save_project", {"map_id": "m", "output_path": "/tmp/outside.json"}
        )

    # file:// URL rejected in add_layer
    with pytest.raises(ValueError, match="file:// URLs are not allowed"):
        server.call_tool(
            "add_layer",
            {
                "map_id": "m",
                "layer_kind": "tile",
                "params": {"url": "file:///etc/passwd"},
            },
        )

    # Local COG path outside workspace rejected in add_layer
    with pytest.raises(ValueError, match="escapes configured workspace"):
        server.call_tool(
            "add_layer",
            {
                "map_id": "m",
                "layer_kind": "cog",
                "params": {"url": "/etc/passwd"},
            },
        )

    # file:// URL and escaping data path rejected in apply_map_action
    with pytest.raises(ValueError, match="file:// URLs are not allowed"):
        server.call_tool(
            "apply_map_action",
            {
                "map_id": "m",
                "action": {"type": "add_tile_layer", "url": "file:///etc/passwd"},
            },
        )

    with pytest.raises(ValueError, match="escapes configured workspace"):
        server.call_tool(
            "apply_map_action",
            {
                "map_id": "m",
                "action": {"type": "add_geojson", "data": "../outside.geojson"},
            },
        )

    # Private widget traits blocked on create_map
    with pytest.raises(ValueError, match="Private widget attribute"):
        server.call_tool(
            "create_map",
            {
                "map_id": "bad-trait",
                "backend": "maplibre",
                "options": {"_esm": "alert(1)"},
            },
        )

    # Secret parameters blocked on create_map
    with pytest.raises(ValueError, match="secret parameter"):
        server.call_tool(
            "create_map",
            {
                "map_id": "bad",
                "backend": "azuremaps",
                "options": {"subscription_key": "secret123"},
            },
        )


def test_mcp_stdio_subprocess_end_to_end(tmp_path: Path):
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize"},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "create_map",
                "arguments": {"map_id": "sub", "backend": "d3geo"},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "export_map_html",
                "arguments": {"map_id": "sub", "output_path": "sub.html"},
            },
        },
    ]
    stdin_payload = "\n".join(json.dumps(r) for r in requests) + "\n"
    proc = subprocess.run(
        [sys.executable, "-m", "anymap_ts.mcp_server", "--workspace", str(tmp_path)],
        input=stdin_payload,
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    lines = [
        json.loads(line) for line in proc.stdout.strip().splitlines() if line.strip()
    ]
    assert len(lines) == 3  # notification produces no line
    assert lines[0]["id"] == 1
    assert lines[1]["result"]["structuredContent"]["map_id"] == "sub"
    assert (tmp_path / "sub.html").is_file()


def test_mcp_http_transport_and_origin_guard(tmp_path: Path):
    server = MapMcpServer(workspace_dir=tmp_path)
    with pytest.raises(ValueError, match="loopback hosts"):
        server.create_http_server(host="0.0.0.0", port=0)

    httpd = server.create_http_server(host="127.0.0.1", port=0)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"
        with urllib.request.urlopen(f"{base}/health", timeout=5) as resp:
            health = json.loads(resp.read().decode("utf-8"))
            assert health["status"] == "ok"
            assert health["server"] == "anymap-ts-mcp"

        req = urllib.request.Request(
            f"{base}/mcp",
            data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode(),
            headers={
                "Content-Type": "application/json",
                "Origin": "http://localhost:3000",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            assert body == {"jsonrpc": "2.0", "id": 1, "result": {}}

        # Non-loopback Origin rejected with 403
        evil_req = urllib.request.Request(
            f"{base}/mcp",
            data=json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}).encode(),
            headers={
                "Content-Type": "application/json",
                "Origin": "https://evil.example",
            },
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(evil_req, timeout=5)
        assert exc_info.value.code == 403

        # Non-loopback Host rejected with 403 (DNS rebinding guard)
        rebind_req = urllib.request.Request(
            f"{base}/mcp",
            data=json.dumps({"jsonrpc": "2.0", "id": 3, "method": "ping"}).encode(),
            headers={"Content-Type": "application/json", "Host": "evil.example:8765"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as host_exc:
            urllib.request.urlopen(rebind_req, timeout=5)
        assert host_exc.value.code == 403
        # Empty POST body returns 400 (not 413)
        empty_req = urllib.request.Request(
            f"{base}/mcp",
            data=b"",
            headers={"Content-Type": "application/json", "Content-Length": "0"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as empty_exc:
            urllib.request.urlopen(empty_req, timeout=5)
        assert empty_exc.value.code == 400
    finally:
        httpd.shutdown()
        httpd.server_close()

    # Probe IPv6 loopback first; when IPv6 is enabled, create_http_server must succeed
    ipv6_available = False
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as probe:
            probe.bind(("::1", 0))
            ipv6_available = True
    except OSError:
        ipv6_available = False

    if ipv6_available:
        httpd6 = server.create_http_server(host="::1", port=0)
        port6 = httpd6.server_address[1]
        t6 = threading.Thread(target=httpd6.serve_forever, daemon=True)
        t6.start()
        try:
            with urllib.request.urlopen(
                f"http://[::1]:{port6}/health", timeout=5
            ) as r6:
                health6 = json.loads(r6.read().decode("utf-8"))
                assert health6["status"] == "ok"
        finally:
            httpd6.shutdown()
            httpd6.server_close()


def test_cli_mcp_parsers():
    cli_args = build_parser().parse_args(
        ["mcp", "--transport", "http", "--port", "9001"]
    )
    assert cli_args.command == "mcp"
    assert cli_args.transport == "http"
    assert cli_args.port == 9001

    mcp_args = build_mcp_parser().parse_args(["--transport", "stdio"])
    assert mcp_args.transport == "stdio"


def test_mcp_backend_adapters_redaction_geolibre_roundtrip_and_svg_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    server = MapMcpServer(workspace_dir=tmp_path)

    # 1. OpenLayers add_layer_control does not fail with unexpected position kwarg
    server.call_tool("create_map", {"map_id": "ol", "backend": "openlayers"})
    res_ol = server.call_tool(
        "apply_map_action",
        {"map_id": "ol", "action": {"type": "add_layer_control"}},
    )
    assert res_ol["ok"] is True

    # 2. MapLibre add_heatmap accepts GeoJSON FeatureCollection dict
    server.call_tool("create_map", {"map_id": "ml", "backend": "maplibre"})
    pts_fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"weight": 3},
                "geometry": {"type": "Point", "coordinates": [-122.4, 37.8]},
            }
        ],
    }
    res_hm = server.call_tool(
        "apply_map_action",
        {
            "map_id": "ml",
            "action": {"type": "add_heatmap", "data": pts_fc, "name": "hm"},
        },
    )
    assert res_hm["ok"] is True

    # 3. Leaflet add_choropleth adapts column -> value_column and cmap -> colors
    server.call_tool("create_map", {"map_id": "lf", "backend": "leaflet"})
    poly_fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"name": "A", "score": 10},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]],
                },
            },
            {
                "type": "Feature",
                "properties": {"name": "B", "score": 50},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[1, 0], [2, 0], [2, 1], [1, 1], [1, 0]]],
                },
            },
        ],
    }
    res_lf_act = server.call_tool(
        "apply_map_action",
        {
            "map_id": "lf",
            "action": {
                "type": "add_choropleth",
                "data": poly_fc,
                "column": "score",
                "cmap": "viridis",
                "name": "lf-choro-1",
            },
        },
    )
    assert res_lf_act["ok"] is True
    res_lf_layer = server.call_tool(
        "add_layer",
        {
            "map_id": "lf",
            "layer_kind": "choropleth",
            "params": {
                "data": poly_fc,
                "column": "score",
                "cmap": "plasma",
                "name": "lf-choro-2",
            },
        },
    )
    assert res_lf_layer["ok"] is True

    # 4. Constructor file options (geolibre project/data, echarts geojson) confined
    with pytest.raises(ValueError, match="escapes configured workspace"):
        server.call_tool(
            "create_map",
            {
                "map_id": "gl-bad",
                "backend": "geolibre",
                "options": {"project": "/etc/passwd"},
            },
        )

    # 5. GeoLibre save_project / load_project preserves startup data URL
    startup_url = "https://example.com/cities.geojson"
    server.call_tool(
        "create_map",
        {
            "map_id": "gl",
            "backend": "geolibre",
            "options": {"data": [startup_url], "layout": "viewer"},
        },
    )
    server.call_tool("save_project", {"map_id": "gl", "output_path": "gl.anymap.json"})
    server.call_tool("delete_map", {"map_id": "gl"})
    server.call_tool("load_project", {"map_id": "gl2", "input_path": "gl.anymap.json"})
    assert server.maps["gl2"].initial_data == [startup_url]
    assert server.maps["gl2"].layout == "viewer"

    # 6. export_map_html redacts tile URL credentials without mutating live map
    server.call_tool(
        "add_layer",
        {
            "map_id": "ml",
            "layer_kind": "tile",
            "params": {
                "url": "https://tiles.example.com/{z}/{x}/{y}.png?api_key=demo-secret",
                "name": "secret-tiles",
            },
        },
    )
    inline_exp = server.call_tool("export_map_html", {"map_id": "ml"})
    assert "demo-secret" not in inline_exp["html"]
    assert "REDACTED" in inline_exp["html"]
    server.call_tool(
        "export_map_html", {"map_id": "ml", "output_path": "redacted.html"}
    )
    saved_html = (tmp_path / "redacted.html").read_text(encoding="utf-8")
    assert "demo-secret" not in saved_html
    # Live widget retains original tile URL
    assert any(
        "demo-secret" in json.dumps(call) for call in server.maps["ml"]._js_calls
    )

    # 7. Unrendered SVG export fails cleanly without creating or truncating file
    server.call_tool("create_map", {"map_id": "d3", "backend": "d3geo"})
    monkeypatch.setattr(
        MapMcpServer, "_render_svg_via_playwright", staticmethod(lambda *a, **k: "")
    )
    sentinel = tmp_path / "existing.svg"
    sentinel.write_text("<svg>keep</svg>", encoding="utf-8")
    with pytest.raises(ValueError, match="No SVG content available"):
        server.call_tool(
            "export_map_image",
            {"map_id": "d3", "output_path": "existing.svg", "format": "svg"},
        )
    assert sentinel.read_text(encoding="utf-8") == "<svg>keep</svg>"

    # 8. Mapbox missing-token warning does not corrupt MCP stdio JSON-RPC stdout
    env = dict(os.environ)
    env.pop("MAPBOX_TOKEN", None)
    stdio_reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize"},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "create_map",
                "arguments": {"map_id": "mb", "backend": "mapbox"},
            },
        },
    ]
    proc = subprocess.run(
        [sys.executable, "-m", "anymap_ts.mcp_server", "--workspace", str(tmp_path)],
        input="\n".join(json.dumps(r) for r in stdio_reqs) + "\n",
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=True,
    )
    frames = [
        json.loads(line) for line in proc.stdout.strip().splitlines() if line.strip()
    ]
    assert len(frames) == 2
    assert frames[1]["result"]["structuredContent"]["map_id"] == "mb"

    # 9. SSRF guard rejects cloud metadata and loopback URLs
    with pytest.raises(ValueError, match="non-public network"):
        server.call_tool(
            "add_layer",
            {
                "map_id": "ml",
                "layer_kind": "geojson",
                "params": {"data": "http://169.254.169.254/latest/meta-data/"},
            },
        )
    with pytest.raises(ValueError, match="loopback or internal"):
        server.call_tool(
            "add_layer",
            {
                "map_id": "ml",
                "layer_kind": "tile",
                "params": {"url": "http://127.0.0.1:8080/{z}/{x}/{y}.png"},
            },
        )

    # 10. load_project sanitizes file:// and SSRF URLs inside project files
    bad_spec = {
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
    bad_proj = tmp_path / "evil.anymap.json"
    bad_proj.write_text(json.dumps(bad_spec), encoding="utf-8")
    with pytest.raises(ValueError, match="file:// URLs are not allowed"):
        server.call_tool(
            "load_project", {"map_id": "evil", "input_path": "evil.anymap.json"}
        )

    # 11. basemap with explicit basemap + name keeps name; missing choropleth column raises
    bm_res = server.call_tool(
        "add_layer",
        {
            "map_id": "ml",
            "layer_kind": "basemap",
            "params": {"basemap": "OpenStreetMap", "name": "osm-custom"},
        },
    )
    assert bm_res["ok"] is True
    assert any(
        c["method"] == "addBasemap" and c["kwargs"].get("name") == "osm-custom"
        for c in server.maps["ml"]._js_calls
    )

    with pytest.raises(ValueError, match="requires a 'column'"):
        server.call_tool(
            "add_layer",
            {"map_id": "ml", "layer_kind": "choropleth", "params": {"data": poly_fc}},
        )

    # 12. Unknown tool name without map_id reports Unknown MCP tool
    with pytest.raises(ValueError, match="Unknown MCP tool"):
        server.call_tool("does_not_exist", {})

    # 13. Dict-form data URLs and positional project spec args are sanitized
    with pytest.raises(ValueError, match="file:// URLs are not allowed"):
        server.call_tool(
            "add_layer",
            {
                "map_id": "ml",
                "layer_kind": "vector",
                "params": {"data": {"type": "url", "url": "file:///etc/passwd"}},
            },
        )
    with pytest.raises(ValueError, match="non-public network"):
        server.call_tool(
            "add_layer",
            {
                "map_id": "ml",
                "layer_kind": "vector",
                "params": {
                    "data": {"type": "url", "url": "http://169.254.169.254/latest/"}
                },
            },
        )
    pos_spec = {
        "schema_version": "1.0",
        "backend": "openlayers",
        "js_calls": [
            {
                "id": 1,
                "method": "addGeoJSONFromURL",
                "args": ["http://127.0.0.1:8080/internal.geojson"],
                "kwargs": {},
            }
        ],
    }
    pos_proj = tmp_path / "pos_ssrf.anymap.json"
    pos_proj.write_text(json.dumps(pos_spec), encoding="utf-8")
    with pytest.raises(ValueError, match="loopback or internal"):
        server.call_tool(
            "load_project", {"map_id": "pos-bad", "input_path": "pos_ssrf.anymap.json"}
        )

    # 14. PMTiles layer works on MapLibreMap (add_pmtiles_layer)
    pm_res = server.call_tool(
        "add_layer",
        {
            "map_id": "ml",
            "layer_kind": "pmtiles",
            "params": {
                "url": "https://example.com/tiles.pmtiles",
                "source_layer": "roads",
                "name": "roads-pm",
            },
        },
    )
    assert pm_res["ok"] is True

    # 15. Mismatched image extension rejected clearly
    with pytest.raises(ValueError, match="does not match requested format"):
        server.call_tool(
            "export_map_image",
            {"map_id": "ml", "output_path": "wrong.jpg", "format": "png"},
        )

    # 16. save_project reports credentials_redacted when secrets were scrubbed
    saved_secret = server.call_tool(
        "save_project", {"map_id": "ml", "output_path": "ml_redacted.anymap.json"}
    )
    assert saved_secret["credentials_redacted"] is True

    # 17. GeoJSON feature properties named path/file/url are preserved untouched
    prop_fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"path": "trail-1", "file": "/etc/x", "name": "Trail"},
                "geometry": {"type": "Point", "coordinates": [-122.4, 37.8]},
            }
        ],
    }
    server.call_tool(
        "add_layer",
        {
            "map_id": "ml",
            "layer_kind": "geojson",
            "params": {"data": prop_fc, "name": "trails"},
        },
    )
    trails_calls = [
        c for c in server.maps["ml"]._js_calls if c["kwargs"].get("name") == "trails"
    ]
    assert trails_calls
    saved_props = trails_calls[-1]["kwargs"]["data"]["features"][0]["properties"]
    assert saved_props["path"] == "trail-1"
    assert saved_props["file"] == "/etc/x"

    # 18. Nested action.params URL/data sanitization + non-JSON '{...}' path confinement
    with pytest.raises(ValueError, match="file:// URLs are not allowed"):
        server.call_tool(
            "apply_map_action",
            {
                "map_id": "ml",
                "action": {
                    "type": "add_geojson",
                    "params": {"data": "file:///etc/passwd"},
                },
            },
        )
    with pytest.raises(ValueError, match="escapes configured workspace"):
        server.call_tool(
            "create_map",
            {
                "map_id": "gl-brace",
                "backend": "geolibre",
                "options": {"project": "{not-json}/../../etc/passwd"},
            },
        )
    with pytest.raises(ValueError, match="data: and blob: URLs are not allowed"):
        server.call_tool(
            "create_map",
            {
                "map_id": "gl-data-url",
                "backend": "geolibre",
                "options": {"app_url": "data:text/html,<script>alert(1)</script>"},
            },
        )

    # 19. MapLibre choropleth adapts name -> layer_id, n_classes bounded, aliases checked
    ch_ml = server.call_tool(
        "apply_map_action",
        {
            "map_id": "ml",
            "action": {
                "type": "add_choropleth",
                "data": poly_fc,
                "column": "score",
                "name": "ml-choro",
            },
        },
    )
    assert ch_ml["ok"] is True
    with pytest.raises(ValueError, match="Conflicting choropleth column aliases"):
        server.call_tool(
            "add_layer",
            {
                "map_id": "lf",
                "layer_kind": "choropleth",
                "params": {
                    "data": poly_fc,
                    "column": "score",
                    "value_column": "other",
                },
            },
        )
    with pytest.raises(
        ValueError, match="n_classes must be an integer between 1 and 256"
    ):
        server.call_tool(
            "add_layer",
            {
                "map_id": "lf",
                "layer_kind": "choropleth",
                "params": {
                    "data": poly_fc,
                    "column": "score",
                    "cmap": "viridis",
                    "n_classes": 100000,
                },
            },
        )
    res_ol_pos = server.call_tool(
        "apply_map_action",
        {
            "map_id": "ol",
            "action": {"type": "add_layer_control", "position": "bottom-left"},
        },
    )
    assert res_ol_pos["ok"] is True
    assert server.maps["ol"]._controls["layer-control"]["position"] == "bottom-left"

    # 20. Heatmap array input works on MapLibreMap via apply_map_action
    hm_arr = server.call_tool(
        "apply_map_action",
        {
            "map_id": "ml",
            "action": {
                "type": "add_heatmap",
                "data": [[-122.4, 37.8, 1.5]],
                "name": "hm-arr",
            },
        },
    )
    assert hm_arr["ok"] is True
