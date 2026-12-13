"""Cross-backend parity, GeoJSON loading, CDN wiring, and packaging tests."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from anymap_ts import (
    BACKEND_CAPABILITIES,
    AzureMapsMap,
    CesiumMap,
    D3GeoMap,
    DeckGLMap,
    EChartsMap,
    GeoLibreMap,
    LeafletMap,
    MapLibreMap,
    OpenLayersMap,
    PotreeViewer,
    explore,
    get_backend_capabilities,
)
from anymap_ts.explore import Layer, MapSpec
from anymap_ts.utils import load_feature_collection

REPO_ROOT = Path(__file__).resolve().parents[2]


def _sample_point_fc() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-122.4, 37.8]},
                "properties": {"name": "SF", "val": 10},
            }
        ],
    }


def _sample_poly_fc() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [-122.5, 37.7],
                            [-122.3, 37.7],
                            [-122.3, 37.9],
                            [-122.5, 37.9],
                            [-122.5, 37.7],
                        ]
                    ],
                },
                "properties": {"name": "Bay", "val": 42},
            }
        ],
    }


class TestLoadFeatureCollection:
    """Tests for shared utils.load_feature_collection()."""

    def test_normalizes_feature_and_geometry_and_json_string(self) -> None:
        geom = {"type": "Point", "coordinates": [-122.4, 37.8]}
        fc_from_geom = load_feature_collection(geom)
        assert fc_from_geom["type"] == "FeatureCollection"
        assert len(fc_from_geom["features"]) == 1
        assert fc_from_geom["features"][0]["geometry"] == geom

        feat = {"type": "Feature", "geometry": geom, "properties": {"id": 1}}
        fc_from_feat = load_feature_collection(feat)
        assert fc_from_feat == {"type": "FeatureCollection", "features": [feat]}

        fc_from_str = load_feature_collection(json.dumps(feat))
        assert fc_from_str == {"type": "FeatureCollection", "features": [feat]}

    def test_loads_url_and_local_file_and_handles_long_string_oserror(
        self, monkeypatch, tmp_path: Path
    ) -> None:
        fc = _sample_point_fc()
        called_urls: list[str] = []

        def fake_fetch(url: str) -> dict:
            called_urls.append(url)
            return fc

        monkeypatch.setattr("anymap_ts.utils.fetch_geojson", fake_fetch)

        loaded_url = load_feature_collection("https://example.com/points.geojson")
        assert loaded_url == fc
        assert called_urls == ["https://example.com/points.geojson"]

        # Plain dict with {"type": "url"} must not trigger a server-side fetch
        with pytest.raises(ValueError):
            load_feature_collection(
                {"type": "url", "url": "https://example.com/unintended.geojson"}
            )
        assert called_urls == ["https://example.com/points.geojson"]

        geo_file = tmp_path / "points.geojson"
        geo_file.write_text(json.dumps(fc), encoding="utf-8")
        assert load_feature_collection(geo_file) == fc

        bad_file = tmp_path / "bad.geojson"
        bad_file.write_text("{not-valid-json", encoding="utf-8")
        with pytest.raises(ValueError, match="Invalid GeoJSON file"):
            load_feature_collection(bad_file)

        # Overly long JSON string should not crash Path.is_file() with OSError
        big_fc = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [0, 0]},
                    "properties": {"blob": "x" * 10_000},
                }
            ],
        }
        assert len(load_feature_collection(json.dumps(big_fc))["features"]) == 1

    def test_url_loading_across_backends(self, monkeypatch) -> None:
        poly_fc = _sample_poly_fc()
        pt_fc = _sample_point_fc()

        def fake_fetch(url: str) -> dict:
            return poly_fc if "poly" in url else pt_fc

        monkeypatch.setattr("anymap_ts.utils.fetch_geojson", fake_fetch)
        monkeypatch.setattr("anymap_ts.d3geo.fetch_geojson", fake_fetch)

        az = AzureMapsMap()
        az.add_geojson("https://example.com/pts.geojson", name="az-pts")
        assert any(c["method"] == "addGeoJSON" for c in az._js_calls)

        ec = EChartsMap()
        ec.add_geojson("https://example.com/poly.geojson", name="ec-poly")
        assert any(c["method"] == "addGeoJSON" for c in ec._js_calls)

        ol = OpenLayersMap(controls={})
        ol.add_heatmap("https://example.com/pts.geojson", name="ol-heat")
        ol.add_cluster_layer("https://example.com/pts.geojson", name="ol-cluster")
        ol.add_choropleth(
            "https://example.com/poly.geojson", column="val", k=2, name="ol-choro"
        )
        assert {"addHeatmap", "addClusterLayer", "addChoropleth"}.issubset(
            {c["method"] for c in ol._js_calls}
        )

        lf = LeafletMap(controls={})
        lf.add_choropleth(
            "https://example.com/poly.geojson", value_column="val", name="lf-choro"
        )
        lf.add_cluster_layer("https://example.com/pts.geojson", name="lf-cluster")
        assert {"addChoropleth", "addClusterLayer"}.issubset(
            {c["method"] for c in lf._js_calls}
        )

        d3 = D3GeoMap()
        d3.add_topojson("https://example.com/world.topo.json", name="topo")
        assert any(c["method"] == "addTopoJSON" for c in d3._js_calls)


class TestCrossBackendParity:
    """Tests for unified LayerHandle, remove_layer, set_opacity, and API parity."""

    def test_cesium_remove_layer_dispatches_by_type(self) -> None:
        m = CesiumMap()
        m.add_imagery_layer("https://example.com/{z}/{x}/{y}.png", name="img1")
        m.add_3d_tileset("https://example.com/tileset.json", name="tiles1")
        m.add_geojson(_sample_point_fc(), name="gj1")
        m.add_entity("box", -122.4, 37.8, name="box1")
        m.add_gltf_model("https://example.com/m.glb", -122.4, 37.8, name="model1")

        m.layer("img1").remove()
        m.layer("tiles1").remove()
        m.layer("gj1").remove()
        m.layer("box1").remove()
        m.layer("model1").remove()

        methods = [c["method"] for c in m._js_calls]
        assert "removeImageryLayer" in methods
        assert "remove3DTileset" in methods
        assert "removeDataSource" in methods
        assert methods.count("removeEntity") == 2
        assert m._layers == {}

        # Untracked layer IDs should be a no-op without emitting removeDataSource
        calls_before = len(m._js_calls)
        m.remove_layer("nonexistent-layer")
        assert len(m._js_calls) == calls_before

    def test_potree_set_opacity_both_signatures(self) -> None:
        v = PotreeViewer()
        v.load_point_cloud("https://example.com/cloud.js", name="pc1")

        # LayerHandle / cross-backend (layer_id, opacity) signature
        v.layer("pc1").set_opacity(0.4)
        assert v._js_calls[-1]["method"] == "setOpacity"
        assert v._js_calls[-1]["kwargs"] == {"opacity": 0.4, "name": "pc1"}

        # Keyword cross-backend signature
        v.set_opacity(layer_id="pc1", opacity=0.35)
        assert v._js_calls[-1]["kwargs"] == {"opacity": 0.35, "name": "pc1"}

        # Mixed positional layer_id + keyword opacity
        v.set_opacity("pc1", opacity=0.45)
        assert v._js_calls[-1]["kwargs"] == {"opacity": 0.45, "name": "pc1"}

        # Legacy (opacity, name=...) signature
        v.set_opacity(0.75, name="pc1")
        assert v._js_calls[-1]["kwargs"] == {"opacity": 0.75, "name": "pc1"}

        v.set_opacity(opacity=0.6, name="pc1")
        assert v._js_calls[-1]["kwargs"] == {"opacity": 0.6, "name": "pc1"}

        v.set_opacity(0.9)
        assert v._js_calls[-1]["kwargs"] == {"opacity": 0.9}

        with pytest.raises(TypeError):
            v.set_opacity("pc1")  # type: ignore[call-overload]
        with pytest.raises(TypeError):
            v.set_opacity(layer_id="pc1", name="pc1", opacity=0.5)  # type: ignore[call-overload]

    def test_d3geo_invalid_topojson_string_raises_value_error(self) -> None:
        d3 = D3GeoMap()
        with pytest.raises(ValueError, match="Invalid TopoJSON string"):
            d3.add_topojson("{not-valid-json")

    def test_azuremaps_add_basemap_native_style_and_xyz_fallback(self) -> None:
        m = AzureMapsMap()
        res = m.add_basemap("night")
        assert res == "night"
        assert m.map_style == "night"
        assert m._js_calls[-1]["method"] == "setStyle"

        tile_id = m.add_basemap("OpenStreetMap")
        assert tile_id == "OpenStreetMap"
        assert m._js_calls[-1]["method"] == "addTileLayer"

    def test_leaflet_html_template_includes_draw_data(self) -> None:
        m = LeafletMap(controls={})
        m._draw_data = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [-122.4, 37.8]},
                    "properties": {"tag": "drawn-feature-sentinel"},
                }
            ],
        }
        html = m.to_html() or ""
        assert '"draw_data"' in html
        assert "drawn-feature-sentinel" in html

    def test_d3geo_add_marker_positional_popup_and_tooltip(self) -> None:
        m = D3GeoMap()
        m.add_marker(-122.4, 37.8, "San Francisco", tooltip="Bay Area")
        call = m._js_calls[-1]
        assert call["method"] == "addMarker"
        assert call["kwargs"]["popup"] == "San Francisco"
        assert call["kwargs"]["title"] == "Bay Area"

    def test_explore_supports_geolibre_and_geoarrow_bounds(self) -> None:
        m_geo = explore(_sample_point_fc(), backend="geolibre")
        assert isinstance(m_geo, GeoLibreMap)

        spec = MapSpec(
            layers=[Layer(data=_sample_point_fc(), name="pts", kind="geoarrow")],
            backend="maplibre",
            basemap=None,
        )
        m_ga = spec.build()
        assert isinstance(m_ga, MapLibreMap)
        assert any(c["method"] == "fitBounds" for c in m_ga._js_calls)

    def test_path_exists_oserror_guarded_on_long_strings(self) -> None:
        long_str = "x" * 10_000
        m_deck = DeckGLMap(controls={})
        assert m_deck._process_deck_data(long_str) == long_str

        m_ml = MapLibreMap(controls={})
        assert m_ml._process_deck_data(long_str) == long_str
        m_ml.add_lidar_layer(source=f"https://example.com/{long_str}.copc.laz")
        assert m_ml._js_calls[-1]["kwargs"]["isBase64"] is False

    def test_cdn_asset_paths_wired_for_split_backends(self) -> None:
        assert DeckGLMap._cdn_asset_paths() == (
            "cdn/deckgl.js",
            "deckgl.css",
            "deckgl.js",
        )
        assert PotreeViewer._cdn_asset_paths() == ("cdn/potree.js", None, "potree.js")
        assert OpenLayersMap._cdn_asset_paths() == (
            "cdn/openlayers.js",
            "openlayers.css",
            "openlayers.js",
        )
        assert LeafletMap._cdn_asset_paths() == (
            "cdn/leaflet.js",
            "leaflet.css",
            "leaflet.js",
        )

    def test_capabilities_reconciled(self) -> None:
        assert get_backend_capabilities("openlayers")["legend_colorbar"] is False
        assert get_backend_capabilities("arcgis")["vector_tiles_pmtiles"] is False
        assert len(BACKEND_CAPABILITIES) == 16

    def test_release_sync_script_passes(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(REPO_ROOT / "scripts" / "check_release_sync.py")],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
