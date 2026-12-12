"""Tests for the GlobeGLMap Three.js 3D storytelling globe backend."""

from __future__ import annotations

import pytest

from anymap_ts import (
    BACKEND_CAPABILITIES,
    GlobeGLMap,
    MapWidget,
    explore,
    get_backend_capabilities,
)


def _sample_fc():
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"name": "North America", "score": 82},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [[-125, 25], [-70, 25], [-70, 55], [-125, 55], [-125, 25]]
                    ],
                },
            },
            {
                "type": "Feature",
                "properties": {"name": "Europe", "score": 91},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [[-10, 36], [30, 36], [30, 62], [-10, 62], [-10, 36]]
                    ],
                },
            },
        ],
    }


def test_globegl_init_layers_and_controls():
    with pytest.raises(ValueError, match="Unknown globe_texture"):
        GlobeGLMap(globe_texture="invalid-tex")

    m = GlobeGLMap(
        center=[-40, 25], altitude=2.0, globe_texture="night", auto_rotate=True
    )
    assert m.globe_texture == "night"
    assert m.auto_rotate is True

    m.add_arcs(
        [{"startLat": 40.7, "startLng": -74.0, "endLat": 51.5, "endLng": -0.1}],
        name="flights",
    )
    m.add_points([{"lat": 40.7, "lng": -74.0, "altitude": 0.2}], name="spikes")
    m.add_rings([{"lat": 40.7, "lng": -74.0}], name="hubs")
    m.add_choropleth(_sample_fc(), column="score", name="regions", cmap="viridis")
    m.add_hex_bins([{"lat": 40.7, "lng": -74.0, "weight": 5}], name="hex")
    m.add_paths([{"points": [[40.7, -74.0], [51.5, -0.1]]}], name="tracks")
    m.add_labels([{"lat": 40.7, "lng": -74.0, "text": "NYC"}], name="cities")
    mid = m.add_marker(-74.0, 40.7, popup="New York")
    m.add_layer_control()
    m.add_legend("Routes", labels=["Active"], colors=["#38bdf8"])
    m.set_point_of_view(35.9, -83.9, altitude=1.8)
    m.set_auto_rotate(False)
    m.set_globe_texture("blue-marble")
    m.set_atmosphere(True, color="#60a5fa", altitude=0.2)

    assert "legend-__choropleth-regions" in m._controls
    m.remove_layer("regions")
    assert "legend-__choropleth-regions" not in m._controls
    m.remove_marker(mid)

    methods = {c["method"] for c in m._js_calls}
    assert {
        "addArcs",
        "addPoints",
        "addRings",
        "addChoropleth",
        "addHexBins",
        "addPaths",
        "addLabels",
        "addMarker",
        "removeMarker",
        "addLayerControl",
        "addLegend",
        "setPointOfView",
        "setAutoRotate",
        "setGlobeTexture",
        "setAtmosphere",
        "removeLayer",
    }.issubset(methods)


def test_globegl_roundtrip_html_and_explore():
    m = GlobeGLMap(
        center=[-30, 35],
        globe_texture="dark",
        auto_rotate=True,
        atmosphere_color="#a855f7",
    )
    m.add_geojson(_sample_fc(), name="regions")

    html = m.to_html(title="GlobeGL Standalone") or ""
    assert "GlobeGL Standalone" in html

    spec = m.to_dict()
    assert spec["backend"] == "globegl"
    restored = MapWidget.from_dict(spec)
    assert isinstance(restored, GlobeGLMap)
    assert restored.globe_texture == "dark"
    assert restored.auto_rotate is True
    assert restored.atmosphere_color == "#a855f7"

    assert "globegl" in BACKEND_CAPABILITIES
    caps = get_backend_capabilities("globegl")
    assert caps["globe_3d"] is True
    assert caps["offline_bundle"] is True

    m_exp = explore(_sample_fc(), backend="globegl", column="score")
    assert isinstance(m_exp, GlobeGLMap)

    import pytest

    with pytest.raises(ValueError, match="Unknown cmap"):
        m.add_choropleth(_sample_fc(), column="score", cmap="not_a_real_cmap")
