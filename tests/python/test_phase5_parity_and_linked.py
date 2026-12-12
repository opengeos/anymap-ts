"""Tests for Phase 5: Cesium/Leaflet/KeplerGL parity and linked multi-map views."""

from __future__ import annotations

import pytest

from anymap_ts import (
    CesiumMap,
    DeckGLMap,
    GridMap,
    KeplerGLMap,
    LeafletMap,
    MapLibreMap,
    link_maps,
)


class TestCesiumParity:
    """Tests for expanded Cesium 3D GIS capabilities."""

    def test_xyzservices_basemap_and_3d_methods(self) -> None:
        m = CesiumMap(center=(-122.4, 37.8), zoom=10)
        m.add_basemap("Esri.WorldImagery")
        assert any(
            c["method"] == "addBasemap" and "arcgisonline" in str(c["args"][0]).lower()
            for c in m._js_calls
        )

        m.add_vector(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [-122.4, 37.8]},
                        "properties": {"name": "SF"},
                    }
                ],
            },
            name="pts",
        )
        m.add_czml("https://example.com/track.czml", name="track")
        m.add_kml("https://example.com/places.kml", name="places")
        m.add_gltf_model(
            "https://example.com/drone.glb", -122.4, 37.8, height=500, name="drone"
        )
        m.add_entity("box", -122.4, 37.8, height=100, name="cube", label="Cube")
        m.add_google_photorealistic_3d_tiles(api_key="test-key")
        m.set_terrain_exaggeration(2.5)
        m.set_clock(
            start_time="2026-01-01T00:00:00Z",
            stop_time="2026-01-02T00:00:00Z",
            multiplier=60.0,
        )
        m.add_clipping_planes("globe", [{"normal": [0, 0, -1], "distance": 100}])
        m.add_layer_control()
        m.add_legend("Elevation", ["Low", "High"], ["#00f", "#f00"])

        methods = {c["method"] for c in m._js_calls}
        assert {
            "addBasemap",
            "addGeoJSON",
            "addCZML",
            "addKML",
            "addGltfModel",
            "addEntity",
            "add3DTileset",
            "setTerrainExaggeration",
            "setClock",
            "addClippingPlanes",
            "addLayerControl",
            "addLegend",
        }.issubset(methods)

        m.remove_entity("cube")
        m.remove_clipping_planes("globe")
        m.remove_legend()
        m.remove_layer_control()


class TestLeafletParity:
    """Tests for Leaflet clustering, drawing, measuring, fullscreen, locate, minimap."""

    def test_leaflet_parity_controls_and_clusters(self) -> None:
        m = LeafletMap(controls={})
        fc = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [-122.4, 37.8]},
                    "properties": {"id": 1},
                },
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [-122.41, 37.81]},
                    "properties": {"id": 2},
                },
            ],
        }
        lid = m.add_cluster_layer(fc, name="pts-cluster", cluster_radius=50)
        assert lid == "pts-cluster"
        m.add_draw_control()
        assert m.get_draw_data()["type"] == "FeatureCollection"
        m.clear_draw_data()
        m.add_measure_control(unit="imperial")
        m.add_fullscreen_control()
        m.add_locate_control()
        m.add_minimap_control()

        methods = {c["method"] for c in m._js_calls}
        assert {
            "addClusterLayer",
            "addDrawControl",
            "clearDrawData",
            "addMeasureControl",
            "addFullscreenControl",
            "addLocateControl",
            "addMinimapControl",
        }.issubset(methods)


class TestKeplerGLParity:
    """Tests for KeplerGL bidirectional sync traits and custom asset base URL."""

    def test_keplergl_traits(self) -> None:
        with pytest.raises(ValueError, match="allow_custom_assets=True"):
            KeplerGLMap(asset_base_url="http://localhost:8080/kepler")

        with pytest.raises(ValueError, match="https://"):
            KeplerGLMap(
                asset_base_url="http://untrusted.example.com/kepler",
                allow_custom_assets=True,
            )

        m = KeplerGLMap(
            asset_base_url="http://localhost:8080/kepler",
            allow_custom_assets=True,
        )
        assert m.asset_base_url == "http://localhost:8080/kepler"
        assert m.allow_custom_assets is True
        assert m.active_filters == []
        assert m.selected_features == []


class TestLinkedMapsAndGridMap:
    """Tests for cross-backend camera linking and GridMap layout/export."""

    def test_cross_backend_camera_sync_and_unlink(self) -> None:
        m1 = MapLibreMap(center=(0.0, 0.0), zoom=2, controls={})
        m2 = CesiumMap(center=(0.0, 0.0), zoom=2)
        m3 = DeckGLMap(center=(0.0, 0.0), zoom=2, controls={})

        link = link_maps(m1, m2, m3, sync_bearing=True, sync_pitch=True)
        assert link.active is True

        m1.center = [-122.4, 37.8]
        m1.zoom = 12.0
        m1.pitch = 45.0
        assert m2.center == [-122.4, 37.8]
        assert m2.zoom == 12.0
        assert m3.center == [-122.4, 37.8]
        assert m3.pitch == 45.0

        link.unlink()
        assert link.active is False
        m1.zoom = 5.0
        assert m2.zoom == 12.0

    def test_link_maps_requires_at_least_two(self) -> None:
        with pytest.raises(ValueError, match="at least 2"):
            link_maps(MapLibreMap(controls={}))

    def test_grid_map_html_export(self, tmp_path) -> None:
        m1 = LeafletMap(center=(-122.4, 37.8), zoom=10)
        m2 = MapLibreMap(center=(-122.4, 37.8), zoom=10, controls={})
        grid = GridMap([m1, m2], columns=2, titles=["Leaflet", "MapLibre"])

        out = tmp_path / "grid.html"
        grid.to_html(out, title="Side by Side")
        html = out.read_text(encoding="utf-8")
        assert "Side by Side" in html
        assert "Leaflet" in html
        assert "MapLibre" in html
        assert html.count("<iframe") == 2
        grid.unlink()
