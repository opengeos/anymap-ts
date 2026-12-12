"""Tests for the RustGISMap backend."""

from __future__ import annotations

import json

import pytest

from anymap_ts import (
    BACKEND_CAPABILITIES,
    MapWidget,
    RustGISMap,
    explore,
    get_backend_capabilities,
)


def _sample_fc() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-122.4194, 37.7749]},
                "properties": {"name": "San Francisco", "pop": 870000},
            },
            {
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [-122.45, 37.75],
                            [-122.40, 37.75],
                            [-122.40, 37.80],
                            [-122.45, 37.80],
                            [-122.45, 37.75],
                        ]
                    ],
                },
                "properties": {"name": "Downtown", "area": 12.5},
            },
        ],
    }


def test_rustgis_init_and_project_schema(monkeypatch):
    monkeypatch.delenv("RUSTGIS_WEB_URL", raising=False)
    m = RustGISMap(
        center=[-122.4194, 37.7749],
        zoom=10,
        basemap="Atlas",
        projection="globe",
        theme="dark",
    )
    assert m.app_url == "https://web.rustgis.app/"
    assert m.basemap == "Atlas"
    assert m.projection == "Globe"
    proj = json.loads(m._project)
    assert proj["format"] == 2
    assert proj["maps"][0]["basemap"] == "Atlas"
    assert proj["maps"][0]["projection"] == "Globe"


def test_rustgis_layers_tiles_heatmap_and_ui_commands():
    m = RustGISMap(center=[-122.4, 37.8], zoom=9)
    m.add_basemap("OpenStreetMap")
    m.add_cog_layer("https://example.com/dem.tif", name="dem")
    m.add_pmtiles("https://example.com/world.pmtiles", name="world")
    m.add_geojson(
        _sample_fc(), name="sf", color="#ff0000", label_field="name", fit_bounds=False
    )
    m.add_heatmap([[-122.42, 37.77, 2.0], [-122.41, 37.78, 1.0]], name="heat")

    proj = m.to_rustgis_project()
    amap = proj["maps"][0]
    tile_names = {t["name"] for t in amap["tiles"]}
    layer_names = {lyr["name"] for lyr in amap["layers"]}
    assert {"OpenStreetMap", "dem", "world"}.issubset(tile_names)
    assert {"sf", "heat"}.issubset(layer_names)
    assert "heat-map" in proj["requires"]

    m.set_visibility("sf", False)
    m.set_opacity("sf", 0.25)
    amap2 = m.to_rustgis_project()["maps"][0]
    sf_layer = next(lyr for lyr in amap2["layers"] if lyr["name"] == "sf")
    assert sf_layer["visible"] is False
    assert sf_layer["transparency"] == pytest.approx(0.75)

    m.remove_layer("dem")
    assert all(t["name"] != "dem" for t in m.to_rustgis_project()["maps"][0]["tiles"])

    m.set_projection("equal-earth")
    assert m.to_rustgis_project()["maps"][0]["projection"] == {"Custom": "equal-earth"}

    m.open_pane("symbology", True)
    with pytest.raises(ValueError, match="ui\\."):
        m.run_ui_command("layer.delete")


def test_rustgis_html_redaction_and_roundtrip(tmp_path):
    m = RustGISMap(
        center=[-122.4, 37.8], zoom=10, projection="globe", basemap="Midnight"
    )
    m.add_tile_layer(
        "https://tiles.example.com/{z}/{x}/{y}.png?api_key=SecretTile123", name="sec"
    )
    m.add_geojson(_sample_fc(), name="cities", fit_bounds=False)

    html = m.to_html(title="RustGIS Export") or ""
    assert "SecretTile123" not in html
    assert "web.rustgis.app" in html

    rgis_path = m.save_rgis(tmp_path / "demo.rgis")
    assert rgis_path.exists()
    assert "SecretTile123" not in rgis_path.read_text(encoding="utf-8")

    spec = m.to_dict()
    assert spec["backend"] == "rustgis"
    restored = MapWidget.from_dict(spec)
    assert isinstance(restored, RustGISMap)
    assert restored.projection == "Globe"
    assert restored.basemap == "Midnight"
    assert len(restored.to_rustgis_project()["maps"][0]["layers"]) == 1


def test_rustgis_capabilities_and_explore():
    assert "rustgis" in BACKEND_CAPABILITIES
    caps = get_backend_capabilities("rustgis")
    assert caps["globe_3d"] is True
    assert caps["cog_raster"] is True
    assert caps["offline_bundle"] is False

    m = explore(_sample_fc(), backend="rustgis", basemap="Paper")
    assert isinstance(m, RustGISMap)
    assert len(m.to_rustgis_project()["maps"][0]["layers"]) == 1


def test_geojson_null_leading_geometry_and_mixed_field_types():
    m = RustGISMap()
    fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"score": 10, "val": 1},
                "geometry": None,
            },
            {
                "type": "Feature",
                "properties": {"score": "N/A", "val": float("nan")},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]],
                },
            },
            {
                "type": "Feature",
                "properties": {"score": 20, "val": 2.5},
                "geometry": {"type": "Point", "coordinates": [0, 0]},
            },
        ],
    }
    m.add_geojson(fc, name="mixed")
    ds = m.to_rustgis_project()["maps"][0]["layers"][0]["dataset"]
    assert ds["geometry_type"] == "Polygon"
    assert len(ds["features"]) == 1
    assert ds["features"][0]["id"] == 1
    field_map = {f["name"]: f["ty"] for f in ds["fields"]}
    assert field_map["score"] == "Text"
    assert field_map["val"] == "Double"
    val_idx = [f["name"] for f in ds["fields"]].index("val")
    assert ds["features"][0]["attrs"][val_idx] == "Null"


def test_malformed_inbound_project_is_ignored():
    m = RustGISMap(center=(-83.9, 35.9), zoom=6)
    original = m.to_rustgis_project()
    # Non-dict JSON, non-list maps, and non-dict map entries must be ignored safely
    m._project = "[]"
    assert m.to_rustgis_project() == original
    m._project = '{"format": 2, "maps": null}'
    assert m.to_rustgis_project() == original
    m._project = '{"format": 2, "maps": [1]}'
    assert m.to_rustgis_project() == original
    # Subsequent mutators must still work without AttributeError
    m.set_zoom(8)
    assert m.zoom == 8.0
