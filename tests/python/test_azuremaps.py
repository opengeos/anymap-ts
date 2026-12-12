"""Tests for the AzureMapsMap widget."""

from __future__ import annotations

from anymap_ts import AzureMapsMap, explore, get_backend_capabilities


def _sample_fc() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"name": "Space Needle"},
                "geometry": {"type": "Point", "coordinates": [-122.3493, 47.6205]},
            }
        ],
    }


def test_azuremaps_init_layers_controls_and_redaction():
    m = AzureMapsMap(
        center=[-122.3321, 47.6062],
        zoom=11,
        pitch=35,
        bearing=15,
        style="night",
        subscription_key="super-secret-azure-key-12345",
    )
    assert m.map_style == "night"
    assert m.pitch == 35.0

    t_id = m.add_basemap("OpenStreetMap")
    g_id = m.add_geojson(_sample_fc(), name="landmarks")
    h_id = m.add_heatmap([{"lng": -122.34, "lat": 47.61, "weight": 4}], name="heat")
    w_id = m.add_weather("radar", name="radar")
    mid = m.add_marker(-122.33, 47.60, title="Seattle", popup="Hello")
    m.set_traffic(incidents=True, flow="relative")
    m.add_control("zoom", position="top-left")
    m.add_layer_control(position="top-right")
    m.add_legend(title="Legend", legend_dict={"Landmark": "#ef4444"})
    m.fly_to(-122.35, 47.62, zoom=13, pitch=45)
    m.fit_bounds([-122.4, 47.55, -122.25, 47.68])

    assert {t_id, g_id, h_id, w_id}.issubset(set(m._layers.keys()))
    m.set_visibility(g_id, False)
    assert m._layers[g_id]["visible"] is False
    m.set_opacity(t_id, 0.7)
    m.remove_layer(h_id)
    assert h_id not in m._layers
    m.remove_marker(mid)

    # Secret redaction checks
    spec = m.to_dict()
    assert spec["backend"] == "azuremaps"
    assert "super-secret-azure-key-12345" not in str(spec)
    assert spec["azuremaps_options"]["map_style"] == "night"

    restored = AzureMapsMap.from_dict(spec)
    assert restored.map_style == "night"
    assert restored.pitch == 45.0

    html_default = m.to_html(title="Azure Maps Export") or ""
    assert "Azure Maps Export" in html_default
    assert "super-secret-azure-key-12345" not in html_default

    html_capture = m._to_html_for_capture(title="Capture") or ""
    assert "super-secret-azure-key-12345" in html_capture

    # Azure subscription-key query parameter redaction
    m_url = AzureMapsMap(style="road", subscription_key="k")
    m_url.add_tile_layer(
        "https://atlas.microsoft.com/map/tile?api-version=2.0&tilesetId=microsoft.weather.radar.main&subscription-key=QUERY_SECRET_999&zoom={z}&x={x}&y={y}",
        name="custom-radar",
    )
    assert "QUERY_SECRET_999" not in str(m_url.to_dict())
    assert "QUERY_SECRET_999" not in (m_url.to_html() or "")

    caps = get_backend_capabilities("azuremaps")
    assert caps["basemaps"] is True
    assert caps["offline_bundle"] is False


def test_azuremaps_explore_integration():
    m = explore(_sample_fc(), backend="azuremaps")
    assert isinstance(m, AzureMapsMap)
