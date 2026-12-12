"""Tests for the D3GeoMap backend."""

from __future__ import annotations

from anymap_ts import (
    BACKEND_CAPABILITIES,
    D3GeoMap,
    MapWidget,
    explore,
    get_backend_capabilities,
)


def _sample_fc() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"name": "Region A", "val": 42},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [[-20, 10], [20, 10], [20, 40], [-20, 40], [-20, 10]]
                    ],
                },
            }
        ],
    }


def test_d3geo_init_projections_layers_and_svg(tmp_path):
    m = D3GeoMap(projection="equalEarth", graticule=True, sphere=True)
    assert m.projection == "equalEarth"
    assert m.graticule is True

    m.add_geojson(_sample_fc(), name="regions")
    m.add_choropleth(_sample_fc(), column="val", name="choro", cmap="blues")
    m.add_bubbles(_sample_fc(), column="val", name="bub")
    mid = m.add_marker(0.0, 25.0, title="Origin", color="#ef4444")
    m.set_projection("orthographic", rotate=(95, -35, 0))
    m.set_rotate(10, -20, 0)
    m.set_graticule(True, step=(15, 15))
    m.set_sphere(True, fill="#bae6fd", stroke="#64748b")
    m.add_layer_control()
    m.add_legend(title="Demo", labels=["A"], colors=["#60a5fa"])
    m.set_visibility("regions", False)
    m.set_opacity("choro", 0.7)
    m.remove_layer("bub")
    m.remove_marker(mid)

    methods = [c["method"] for c in m._js_calls]
    assert {
        "addGeoJSON",
        "addChoropleth",
        "addBubbles",
        "addMarker",
        "setProjection",
        "setRotate",
        "setGraticule",
        "setSphere",
        "addLayerControl",
        "addLegend",
        "setVisibility",
        "setOpacity",
        "removeLayer",
        "removeMarker",
    }.issubset(methods)

    m._last_svg = "<svg xmlns='http://www.w3.org/2000/svg'></svg>"
    assert "<svg" in str(m.to_svg())
    out = m.to_svg(tmp_path / "map.svg")
    assert out == tmp_path / "map.svg"
    assert (tmp_path / "map.svg").read_text(encoding="utf-8").startswith("<svg")


def test_d3geo_roundtrip_html_and_explore():
    m = D3GeoMap(projection="robinson", rotate=(20, -10, 0), ocean_color="#e0f2fe")
    m.add_geojson(_sample_fc(), name="regions")

    html = m.to_html(title="D3Geo Offline") or ""
    assert "D3Geo Offline" in html

    spec = m.to_dict()
    assert spec["backend"] == "d3geo"
    restored = MapWidget.from_dict(spec)
    assert isinstance(restored, D3GeoMap)
    assert restored.projection == "robinson"
    assert restored.rotate == [20.0, -10.0, 0.0]
    assert restored.ocean_color == "#e0f2fe"

    assert "d3geo" in BACKEND_CAPABILITIES
    caps = get_backend_capabilities("d3geo")
    assert caps["offline_bundle"] is True
    assert caps["globe_3d"] is True

    m_exp = explore(_sample_fc(), backend="d3geo", column="val")
    assert isinstance(m_exp, D3GeoMap)


def test_d3geo_projection_validation_and_choropleth_legend_cleanup():
    import pytest

    with pytest.raises(ValueError, match="Unknown D3-Geo projection"):
        D3GeoMap(projection="notARealProjection")

    m = D3GeoMap(projection="equal-earth")
    assert m.projection == "equalEarth"
    with pytest.raises(ValueError, match="Unknown D3-Geo projection"):
        m.set_projection("bogusProj")

    m.add_choropleth(_sample_fc(), column="val", name="demo", legend=True)
    assert "legend-__choropleth-demo" in m._controls
    m.remove_layer("demo")
    assert "legend-__choropleth-demo" not in m._controls
