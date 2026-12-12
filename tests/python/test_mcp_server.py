"""Comprehensive tests for the anymap-ts Model Context Protocol (MCP) server."""

from __future__ import annotations

import json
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
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_cli_mcp_parsers():
    cli_args = build_parser().parse_args(
        ["mcp", "--transport", "http", "--port", "9001"]
    )
    assert cli_args.command == "mcp"
    assert cli_args.transport == "http"
    assert cli_args.port == 9001

    mcp_args = build_mcp_parser().parse_args(["--transport", "stdio"])
    assert mcp_args.transport == "stdio"
