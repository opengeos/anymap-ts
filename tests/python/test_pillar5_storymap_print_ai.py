"""Tests for Pillar 5: StoryMap, Publication PrintLayout Composer & Typed AI/MCP Server."""

from __future__ import annotations

import pytest

from anymap_ts import (
    ACTION_SCHEMAS,
    LeafletMap,
    MapLibreMap,
    MapMcpServer,
    PrintLayout,
    StoryChapter,
    StoryMap,
    apply_action,
    compute_scale_bar,
    describe_state,
    validate_action,
)


def test_storymap_builder_roundtrip_and_xss_safe_html(tmp_path):
    m = MapLibreMap(center=[-122.44, 37.78], zoom=12, controls={})
    story = (
        StoryMap(m, title="Bay Tour <script>alert(1)</script>", theme="light")
        .add_chapter(
            StoryChapter(
                id="intro",
                title="Golden Gate",
                description="Overview <img src=x onerror=alert(2)>",
                center=[-122.4783, 37.8199],
                zoom=13.5,
                image="javascript:alert(3)",
            )
        )
        .add_chapter(
            id="city",
            title="Downtown",
            description="Waterfront skyline.",
            center=[-122.399, 37.792],
            zoom=14.0,
            alignment="right",
        )
    )
    spec = story.to_dict()
    assert len(spec["chapters"]) == 2
    rebuilt = StoryMap.from_dict(m, spec)
    assert rebuilt.chapters[1].id == "city"

    out_html = tmp_path / "story.html"
    html_text = story.to_html(out_html)
    assert out_html.exists()
    assert "IntersectionObserver" in html_text
    assert "<script>alert(1)</script>" not in html_text
    assert "javascript:alert(3)" not in html_text
    assert "iframe" in story._repr_html_()


def test_print_layout_scale_bar_svg_and_html(tmp_path):
    metric = compute_scale_bar(lat=37.78, zoom=12, units="metric")
    assert metric["unit"] in ("m", "km")
    assert metric["width_px"] >= 24

    imperial = compute_scale_bar(lat=37.78, zoom=12, units="imperial")
    assert imperial["unit"] in ("ft", "mi")

    m1 = MapLibreMap(center=[-122.4194, 37.7749], zoom=11, controls={})
    m2 = LeafletMap(center=[-122.4194, 37.7749], zoom=11)
    layout = PrintLayout(
        [m1, m2],
        title="Dual Comparison Map",
        subtitle="San Francisco Bay",
        author="QA",
        legend_items=[{"label": "Urban", "color": "#2563eb"}],
        columns=2,
        graticule=True,
        inset_map=True,
    )

    svg_path = tmp_path / "layout.svg"
    svg = layout.to_svg(svg_path)
    assert svg_path.exists()
    assert svg.startswith("<svg ")
    assert "anymap-graticule" in svg
    assert "anymap-inset-map" in svg
    assert "anymap-north-arrow" in svg
    assert "anymap-scale-bar" in svg
    assert "anymap-svg-legend" in svg

    html_path = tmp_path / "layout.html"
    html_text = layout.to_html(html_path)
    assert html_path.exists()
    assert "Dual Comparison Map" in html_text
    assert "print-inset" in html_text
    assert "print-scale" in html_text


def test_ai_control_validation_and_dispatch():
    m = MapLibreMap(center=[-122.4, 37.8], zoom=10, controls={})
    state = describe_state(m)
    assert state["backend"] == "MapLibreMap"
    assert set(ACTION_SCHEMAS.keys()).issubset(set(state["available_actions"]))

    res = apply_action(
        m,
        {
            "type": "fly_to",
            "lng": -74.0,
            "lat": 40.7,
            "zoom": 12,
            "pitch": 45,
            "bearing": 30,
        },
    )
    assert res["ok"] is True
    assert any(c["method"] == "flyTo" for c in m._js_calls)

    res2 = apply_action(
        m,
        {
            "type": "add_marker",
            "params": {"lng": -74.0, "lat": 40.7, "popup": "NYC"},
        },
    )
    assert res2["ok"] is True

    # Strict validation rejects unknown actions, out-of-range values, and unknown keys
    with pytest.raises(ValueError, match="Unsupported action"):
        validate_action({"type": "exec_shell"})
    with pytest.raises(ValueError, match="must be <="):
        validate_action({"type": "fly_to", "lng": 999, "lat": 0})
    with pytest.raises(ValueError, match="must be finite"):
        validate_action({"type": "fly_to", "lng": float("nan"), "lat": 0})
    with pytest.raises(ValueError, match="Unknown parameter"):
        validate_action({"type": "remove_layer", "layer_id": "x", "evil": 1})


def test_mcp_server_json_rpc_lifecycle():
    server = MapMcpServer()

    init_resp = server.handle_request(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize"}
    )
    assert init_resp is not None
    assert init_resp["result"]["serverInfo"]["name"] == "anymap-ts-mcp"

    list_resp = server.handle_request(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
    )
    assert list_resp is not None
    tool_names = [t["name"] for t in list_resp["result"]["tools"]]
    assert "create_map" in tool_names
    assert "apply_map_action" in tool_names

    create_resp = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "create_map",
                "arguments": {
                    "map_id": "city-map",
                    "backend": "maplibre",
                    "center": [-122.4, 37.8],
                    "zoom": 11,
                },
            },
        }
    )
    assert create_resp is not None
    assert create_resp["result"]["structuredContent"]["map_id"] == "city-map"

    act_resp = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "apply_map_action",
                "arguments": {
                    "map_id": "city-map",
                    "action": {
                        "type": "fly_to",
                        "lng": -122.42,
                        "lat": 37.77,
                        "zoom": 13,
                    },
                },
            },
        }
    )
    assert act_resp is not None
    assert act_resp["result"]["structuredContent"]["ok"] is True

    # Unknown method returns standard JSON-RPC -32601 error
    err_resp = server.handle_request({"jsonrpc": "2.0", "id": 5, "method": "nope"})
    assert err_resp is not None
    assert err_resp["error"]["code"] == -32601

    # Non-dict JSON-RPC payload returns -32600 Invalid Request without crashing
    invalid_resp = server.handle_request(["not", "an", "object"])
    assert invalid_resp is not None
    assert invalid_resp["error"]["code"] == -32600

    # export_map_html avoids duplicating full HTML in structuredContent
    exp_resp = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {"name": "export_map_html", "arguments": {"map_id": "city-map"}},
        }
    )
    assert exp_resp is not None
    assert "html" not in exp_resp["result"]["structuredContent"]
    assert exp_resp["result"]["structuredContent"]["html_length"] > 0
    assert len(exp_resp["result"]["content"][0]["text"]) > 0
