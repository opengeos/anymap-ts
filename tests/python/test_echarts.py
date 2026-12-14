"""Tests for the EChartsMap widget."""

from __future__ import annotations

from anymap_ts import EChartsMap, explore, get_backend_capabilities


def _sample_fc() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"name": "North", "score": 82.0},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [-10.0, 20.0],
                            [10.0, 20.0],
                            [10.0, 40.0],
                            [-10.0, 40.0],
                            [-10.0, 20.0],
                        ]
                    ],
                },
            },
            {
                "type": "Feature",
                "properties": {"name": "South", "score": 45.0},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [-10.0, -20.0],
                            [10.0, -20.0],
                            [10.0, 0.0],
                            [-10.0, 0.0],
                            [-10.0, -20.0],
                        ]
                    ],
                },
            },
        ],
    }


def test_echarts_init_layers_and_controls():
    m = EChartsMap(theme="dark", renderer="canvas", title="Network Monitor")
    assert m.theme == "dark"
    assert m.renderer == "canvas"

    chor = m.add_choropleth(
        _sample_fc(), value_column="score", name="regions", cmap="teal"
    )
    flows = m.add_flow_lines(
        [{"from": [-5, 30], "to": [5, -10], "fromName": "North", "toName": "South"}],
        name="flows",
    )
    hubs = m.add_effect_scatter(
        [{"name": "North Hub", "lng": -5, "lat": 30, "value": 95}],
        name="hubs",
    )
    pts = m.add_scatter([{"name": "Sensor", "lng": 2, "lat": -5}], name="sensors")
    heat = m.add_heatmap([{"lng": 0, "lat": 10, "weight": 8}], name="heat")
    mid = m.add_marker(-5, 30, popup="HQ", title="HQ")
    m.add_toolbox()
    m.add_layer_control(position="top-right")
    m.add_legend(title="Legend", legend_dict={"High": "#38bdf8"})
    m.set_option({"animationDuration": 400})

    assert set(m._layers.keys()) == {chor, flows, hubs, pts, heat, mid}
    assert "layer-control" in m._controls
    assert "toolbox" in m._controls

    m.set_visibility(flows, False)
    assert m._layers[flows]["visible"] is False
    m.remove_layer(heat)
    assert heat not in m._layers
    m.remove_marker(mid)
    assert mid not in m._layers

    methods = [c["method"] for c in m._js_calls]
    assert "addChoropleth" in methods
    assert "addFlowLines" in methods
    assert "addEffectScatter" in methods
    assert "addScatter" in methods
    assert "addHeatmap" in methods
    assert "addMarker" in methods
    assert "removeMarker" in methods
    assert "setOption" in methods


def test_echarts_svg_roundtrip_html_and_explore():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">'
        '<rect name="Zone A" width="90" height="80"/>'
        "</svg>"
    )
    m = EChartsMap(theme="light", renderer="svg", title="Floorplan")
    m.add_svg_map(svg, map_name="floor1", values={"Zone A": 72}, cmap="ylorrd")

    spec = m.to_dict()
    assert spec["backend"] == "echarts"
    assert spec["echarts_options"]["theme"] == "light"
    assert spec["echarts_options"]["renderer"] == "svg"
    assert spec["echarts_options"]["map_name"] == "floor1"

    restored = EChartsMap.from_dict(spec)
    assert restored.theme == "light"
    assert restored.renderer == "svg"
    assert restored.map_name == "floor1"

    html = m.to_html(title="ECharts Floorplan") or ""
    assert "ECharts Floorplan" in html
    assert "addSvgMap" in html

    caps = get_backend_capabilities("echarts")
    assert caps["offline_bundle"] is True
    assert caps["vector_geojson"] is True

    explored = explore(_sample_fc(), backend="echarts")
    assert isinstance(explored, EChartsMap)


def test_register_map_survives_same_name_remove_layer_compaction():
    """Removing a layer with the same ID as a registered map keeps registerMap."""
    m = EChartsMap()
    m.register_map("districts", _sample_fc())
    m.add_choropleth(
        map_name="districts", data=[{"name": "North", "value": 10}], name="districts"
    )
    m.remove_layer("districts")
    m.add_choropleth(
        map_name="districts", data=[{"name": "North", "value": 20}], name="scores"
    )
    spec = m.to_dict(include_calls=True)
    methods = [c["method"] for c in spec["js_calls"]]
    assert "registerMap" in methods
    assert any(
        c["method"] == "addChoropleth" and c["kwargs"].get("name") == "scores"
        for c in spec["js_calls"]
    )
