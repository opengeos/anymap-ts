"""Tests for the ArcGISMap backend."""

from __future__ import annotations

from anymap_ts import (
    BACKEND_CAPABILITIES,
    ArcGISMap,
    MapWidget,
    explore,
    get_backend_capabilities,
)
from anymap_ts.export import _render_html_for_capture


def _sample_fc() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-122.4194, 37.7749]},
                "properties": {"name": "San Francisco"},
            }
        ],
    }


def test_arcgis_init_and_env_key(monkeypatch):
    monkeypatch.setenv("ARCGIS_API_KEY", "AAPK_ENV_KEY")
    m = ArcGISMap(
        center=[-122.4, 37.8], zoom=11, basemap="topo-vector", scene=True, tilt=50
    )
    assert m.api_key == "AAPK_ENV_KEY"
    assert m.scene is True
    assert m.ground == "world-elevation"
    assert m.tilt == 50.0


def test_arcgis_enterprise_layers_markers_and_widgets(monkeypatch):
    monkeypatch.delenv("ARCGIS_API_KEY", raising=False)
    m = ArcGISMap(center=[-122.4, 37.8], zoom=10)
    m.add_basemap("hybrid")
    m.add_basemap("OpenStreetMap")
    m.add_feature_layer(
        "https://services.arcgis.com/demo/FeatureServer/0",
        name="parcels",
        definition_expression="POP > 100",
    )
    m.add_map_image_layer(
        "https://sampleserver6.arcgisonline.com/arcgis/rest/services/USA/MapServer",
        name="usa",
    )
    m.add_tile_service_layer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer",
        name="imagery",
    )
    m.add_vector_tile_layer(
        "https://basemaps.arcgis.com/arcgis/rest/services/World_Basemap_v2/VectorTileServer",
        name="vtile",
    )
    m.add_wms_layer("https://example.com/wms", layers=["layer1"], name="wms")
    m.add_geojson(_sample_fc(), name="cities", fit_bounds=False)
    mid = m.add_marker(-122.4194, 37.7749, popup="SF", title="SF")
    m.add_layer_control()
    m.add_legend()
    m.add_basemap_gallery()
    m.add_search_control()
    m.set_visibility("parcels", False)
    m.set_opacity("parcels", 0.5)
    m.remove_layer("wms")
    m.remove_marker(mid)

    methods = [c["method"] for c in m._js_calls]
    assert {
        "setBasemap",
        "addTileLayer",
        "addFeatureLayer",
        "addMapImageLayer",
        "addTileServiceLayer",
        "addVectorTileLayer",
        "addWmsLayer",
        "addGeoJSON",
        "addMarker",
        "addLayerControl",
        "addLegend",
        "addBasemapGallery",
        "addSearchControl",
        "setVisibility",
        "setOpacity",
        "removeLayer",
        "removeMarker",
    }.issubset(methods)


def test_arcgis_html_redaction_capture_and_roundtrip(monkeypatch):
    monkeypatch.delenv("ARCGIS_API_KEY", raising=False)
    m = ArcGISMap(
        center=[-122.4, 37.8],
        zoom=12,
        basemap="satellite",
        scene=True,
        tilt=45,
        heading=30,
        theme="dark",
        api_key="AAPK_SECRET_999",
    )
    m.add_tile_layer(
        "https://tiles.example.com/{z}/{x}/{y}.png?token=TileTok888", name="sec"
    )

    html_safe = m.to_html(title="ArcGIS Safe") or ""
    assert "AAPK_SECRET_999" not in html_safe
    assert "TileTok888" not in html_safe

    html_cap = _render_html_for_capture(m, title="Capture", use_cdn=False, cdn_url=None)
    assert "AAPK_SECRET_999" in html_cap

    spec = m.to_dict()
    assert spec["backend"] == "arcgis"
    assert "AAPK_SECRET_999" not in str(spec)

    restored = MapWidget.from_dict(spec)
    assert isinstance(restored, ArcGISMap)
    assert restored.scene is True
    assert restored.basemap == "satellite"
    assert restored.theme == "dark"
    assert restored.tilt == 45.0
    assert restored.heading == 30.0
    assert restored.api_key == ""


def test_arcgis_capabilities_and_explore():
    assert "arcgis" in BACKEND_CAPABILITIES
    caps = get_backend_capabilities("arcgis")
    assert caps["globe_3d"] is True
    assert caps["ogc_enterprise"] is True
    assert caps["vector_tiles_pmtiles"] is False
    assert caps["offline_bundle"] is False

    m = explore(_sample_fc(), backend="arcgis", basemap="osm")
    assert isinstance(m, ArcGISMap)
    assert any(c["method"] == "addGeoJSON" for c in m._js_calls)

    # ai_control-compatible legend and marker signatures
    m.add_legend(
        title="Land Cover", labels=["Forest", "Water"], colors=["#228b22", "#1e90ff"]
    )
    m.add_legend("bottom-left")
    m.add_marker(-122.4, 37.8, tooltip="Bay Area", popup="SF")
    legend_calls = [c for c in m._js_calls if c["method"] == "addLegend"]
    assert legend_calls[-2]["kwargs"]["title"] == "Land Cover"
    assert legend_calls[-1]["kwargs"]["position"] == "bottom-left"
    marker_call = [c for c in m._js_calls if c["method"] == "addMarker"][-1]
    assert marker_call["kwargs"]["title"] == "Bay Area"
