"""Tests for standalone DeckGLMap widget."""

from __future__ import annotations

import json
import re

import pytest

from anymap_ts.base import MapWidget
from anymap_ts.deckgl import DeckGLMap
from anymap_ts.maplibre import MapLibreMap


class TestDeckGLInit:
    """Tests for standalone DeckGLMap initialization."""

    def test_default_init(self):
        m = DeckGLMap(controls={})
        assert isinstance(m, MapWidget)
        assert not isinstance(m, MapLibreMap)
        assert m.center == [0.0, 0.0]
        assert m.zoom == 2.0
        assert m._deck_layers == {}
        assert m.bearing == 0.0
        assert m.pitch == 0.0
        assert m.view_type == "map"
        assert m.background_color == "#0d1117"
        assert m.hover_tooltip is True
        # Inherited from ipywidgets.DOMWidget; must stay None (not clobbered)
        assert m.tooltip is None

    def test_custom_init(self):
        m = DeckGLMap(
            center=(-122.4, 37.8),
            zoom=10.0,
            bearing=45.0,
            pitch=30.0,
            view_type="globe",
            background_color="#111111",
            tooltip=False,
            controls={},
        )
        assert m.center == [-122.4, 37.8]
        assert m.zoom == 10.0
        assert m.bearing == 45.0
        assert m.pitch == 30.0
        assert m.view_type == "globe"
        assert m.background_color == "#111111"
        assert m.hover_tooltip is False
        # Inherited from ipywidgets.DOMWidget; must stay None (not clobbered)
        assert m.tooltip is None

    def test_default_controls_and_initial_basemap(self):
        m = DeckGLMap(basemap="CartoDB.DarkMatter")
        methods = [c["method"] for c in m._js_calls]
        assert "addBasemap" in methods
        assert "addControl" in methods
        assert "navigation" in m._controls
        assert "attribution" in m._controls

    def test_legacy_style_alias_maps_to_basemap(self, monkeypatch):
        monkeypatch.delenv("CARTO_API_KEY", raising=False)
        with pytest.warns(UserWarning, match="CARTO_API_KEY"):
            m = DeckGLMap(style="dark-matter", controls={})
        basemap_calls = [c for c in m._js_calls if c["method"] == "addBasemap"]
        assert len(basemap_calls) == 1
        assert "World_Dark_Gray_Base" in basemap_calls[0]["args"][0]

        monkeypatch.setenv("CARTO_API_KEY", "demo-key")
        m_key = DeckGLMap(style="dark-matter", controls={})
        key_calls = [c for c in m_key._js_calls if c["method"] == "addBasemap"]
        assert len(key_calls) == 1
        assert "cartocdn.com/dark_all" in key_calls[0]["args"][0]
        assert "key=demo-key" in key_calls[0]["args"][0]

    def test_standalone_api_methods_present(self):
        m = DeckGLMap(controls={})
        for attr in (
            "add_basemap",
            "remove_basemap",
            "add_vector",
            "add_geojson",
            "add_marker",
            "add_layer_control",
            "add_legend",
            "add_colorbar",
            "add_stac_layer",
            "add_cog_layer",
            "set_view",
            "set_lighting",
            "set_tooltip",
            "set_background_color",
            "fly_to",
            "fit_bounds",
        ):
            assert hasattr(m, attr)


class TestDeckGLBasemap:
    """Tests for native DeckGL TileLayer basemaps."""

    def test_add_and_remove_basemap(self):
        m = DeckGLMap(controls={})
        m.add_basemap("OpenStreetMap", opacity=0.9)
        assert "basemap-OpenStreetMap" in m._layers
        calls = [c for c in m._js_calls if c["method"] == "addBasemap"]
        assert len(calls) == 1
        assert "tile.openstreetmap.org" in calls[0]["args"][0]
        assert calls[0]["kwargs"]["opacity"] == 0.9

        m.remove_basemap("OpenStreetMap")
        assert "basemap-OpenStreetMap" not in m._layers


class TestDeckGLLayers:
    """Tests for all DeckGL layer methods."""

    def test_add_scatterplot_basic(self):
        m = DeckGLMap(controls={})
        data = [
            {"coordinates": [-122.4, 37.8], "value": 100},
            {"coordinates": [-74.0, 40.7], "value": 200},
        ]
        m.add_scatterplot_layer(data, name="scatter")
        assert "scatter" in m._deck_layers
        calls = [c for c in m._js_calls if c["method"] == "addScatterplotLayer"]
        assert len(calls) == 1

    def test_add_arc_layer(self):
        m = DeckGLMap(controls={})
        data = [{"source": [-122.4, 37.8], "target": [-74.0, 40.7]}]
        m.add_arc_layer(data, name="arcs")
        assert "arcs" in m._deck_layers

    def test_add_hexagon_layer(self):
        m = DeckGLMap(controls={})
        data = [{"coordinates": [-122.4, 37.8]}, {"coordinates": [-122.3, 37.7]}]
        m.add_hexagon_layer(data, name="hexagons")
        assert "hexagons" in m._deck_layers

    def test_add_heatmap_layer(self):
        m = DeckGLMap(controls={})
        data = [{"coordinates": [-122.4, 37.8], "weight": 1}]
        m.add_heatmap_layer(data, name="heat")
        assert "heat" in m._deck_layers

    def test_add_path_layer(self):
        m = DeckGLMap(controls={})
        data = [{"path": [[-122.4, 37.8], [-122.3, 37.7]]}]
        m.add_path_layer(data, name="paths")
        assert "paths" in m._deck_layers

    def test_add_polygon_layer(self):
        m = DeckGLMap(controls={})
        data = [
            {
                "polygon": [
                    [-122.5, 37.7],
                    [-122.3, 37.7],
                    [-122.3, 37.9],
                    [-122.5, 37.9],
                ]
            },
        ]
        m.add_polygon_layer(data, name="polygons")
        assert "polygons" in m._deck_layers

    def test_add_grid_layer(self):
        m = DeckGLMap(controls={})
        data = [{"coordinates": [-122.4, 37.8]}]
        m.add_grid_layer(data, name="grid")
        assert "grid" in m._deck_layers

    def test_add_geojson_layer(self, geojson_point, tmp_path, monkeypatch):
        m = DeckGLMap(controls={})
        fc = {"type": "FeatureCollection", "features": [geojson_point]}
        m.add_geojson_layer(fc, name="deck-geo")
        assert "deck-geo" in m._deck_layers

        # Non-JSON local vector file paths route through to_geojson
        gpkg = tmp_path / "sample.gpkg"
        gpkg.write_bytes(b"placeholder")
        monkeypatch.setattr("anymap_ts.deckgl.to_geojson", lambda _p: fc)
        m.add_geojson_layer(gpkg, name="deck-gpkg")
        call = [c for c in m._js_calls if c["method"] == "addGeoJsonLayer"][-1]
        assert call["kwargs"]["data"] == fc

    def test_add_trips_and_animation_controls(self):
        m = DeckGLMap(controls={})
        trips = [
            {"waypoints": [[-122.4, 37.8], [-122.5, 37.7]], "timestamps": [0, 100]}
        ]
        m.add_trips_layer(trips, name="trips", animate=False, current_time=40)
        assert "trips" in m._deck_layers
        m.set_trips_time("trips", 60)
        m.pause_trips("trips")
        m.play_trips("trips", speed=25)
        methods = [c["method"] for c in m._js_calls]
        assert methods[-3:] == ["setTripsTime", "pauseTrips", "playTrips"]

    def test_add_generic_and_additional_layers(self):
        m = DeckGLMap(controls={})
        pts = [{"coordinates": [-122.4, 37.8], "value": 10}]
        m.add_deckgl_layer("ScatterplotLayer", pts, name="gen")
        m.add_column_layer(pts, name="cols")
        m.add_grid_cell_layer(pts, name="gcell")
        m.add_contour_layer(pts, name="cont")
        m.add_screen_grid_layer(pts, name="sgrid")
        m.add_icon_layer(pts, name="icons")
        m.add_text_layer([{"coordinates": [-122.4, 37.8], "text": "SF"}], name="lbls")
        m.add_point_cloud_layer([{"position": [-122.4, 37.8, 10]}], name="pc")
        m.add_line_layer(
            [{"sourcePosition": [-122.4, 37.8], "targetPosition": [-122.5, 37.7]}],
            name="lines",
        )
        m.add_bitmap_layer(
            "https://example.com/img.png", [-123, 37, -122, 38], name="bmp"
        )
        m.add_tile_layer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", name="tiles")
        m.add_cog_layer("https://example.com/cog.tif", name="cog")
        assert len(m._deck_layers) == 12


class TestDeckGLLayerManagement:
    """Tests for layer removal, visibility, opacity, and updates."""

    def test_remove_deck_layer(self):
        m = DeckGLMap(controls={})
        m.add_scatterplot_layer([{"coordinates": [-122.4, 37.8]}], name="rm-scatter")
        m.remove_deck_layer("rm-scatter")
        assert "rm-scatter" not in m._deck_layers

    def test_remove_nonexistent_deck_layer(self):
        m = DeckGLMap(controls={})
        m.remove_deck_layer("nonexistent")

    def test_visibility_opacity_update_clear(self):
        m = DeckGLMap(controls={})
        m.add_scatterplot_layer([{"coordinates": [-122.4, 37.8]}], name="layer")
        m.set_deck_layer_visibility("layer", False)
        m.set_deck_layer_opacity("layer", 0.5)
        m.update_deck_layer("layer", radiusScale=3)
        m.clear_layers()
        assert m._deck_layers == {}
        methods = [c["method"] for c in m._js_calls]
        assert "setDeckLayerVisibility" in methods
        assert "setDeckLayerOpacity" in methods
        assert "updateDeckLayer" in methods
        assert "clearLayers" in methods


class TestDeckGLControlsAndCamera:
    """Tests for controls, vector convenience, markers, camera, views, and HTML export."""

    def test_add_vector_and_marker(self, geojson_point, tmp_path):
        m = DeckGLMap(controls={})
        m.add_vector(geojson_point, name="vec")
        assert "vec" in m._layers
        assert "vec" in m._deck_layers

        # Local .geojson files load directly without requiring geopandas
        gj_path = tmp_path / "sample.geojson"
        gj_path.write_text(json.dumps(geojson_point), encoding="utf-8")
        m.add_vector(gj_path, name="vec-file")
        assert "vec-file" in m._deck_layers

        mid = m.add_marker(-122.4, 37.8, popup="SF", name="deck-marker")
        assert mid == "deck-marker"
        m.remove_marker(mid)

    def test_controls_and_camera_methods(self):
        m = DeckGLMap(controls={})
        m.add_layer_control(position="top-left", collapsed=False)
        lg = m.add_legend(title="Legend", labels=["A", "B"], colors=["#f00", "#00f"])
        cb = m.add_colorbar(vmin=0, vmax=100, label="Elevation")
        assert "layer-control" in m._controls
        assert lg in m._controls
        assert cb in m._controls

        m.set_pitch(45)
        m.set_bearing(30)
        m.set_view("globe")
        m.set_lighting(enabled=True)
        m.set_background_color("#000000")
        m.set_tooltip("Value: {value}")
        m.fly_to(-122.4, 37.8, zoom=12, pitch=35)
        m.reset_view()

        assert m.pitch == 45.0
        assert m.bearing == 30.0
        assert m.view_type == "globe"
        assert m.background_color == "#000000"
        assert m.hover_tooltip == "Value: {value}"

    def test_controls_true_enables_defaults(self):
        m = DeckGLMap(controls=True)
        assert "navigation" in m._controls
        assert "attribution" in m._controls

    def test_style_xyz_template_precedes_aliases_and_unknown_warns(self):
        url = "https://tiles.example.org/voyager/{z}/{x}/{y}.png"
        m = DeckGLMap(style=url, controls={})
        basemap_calls = [c for c in m._js_calls if c["method"] == "addBasemap"]
        assert len(basemap_calls) == 1
        assert basemap_calls[0]["args"][0] == url

        with pytest.warns(UserWarning, match="Unrecognized DeckGLMap style"):
            DeckGLMap(style="https://demotiles.maplibre.org/style.json", controls={})

        with pytest.warns(UserWarning, match="MapLibre style dicts"):
            DeckGLMap(style={"version": 8, "sources": {}, "layers": []}, controls={})

        # Non-provider attributes on xyzservices.providers (e.g. "flatten") warn cleanly
        with pytest.warns(UserWarning, match="Unrecognized DeckGLMap style"):
            DeckGLMap(style="flatten", controls={})

        m2 = DeckGLMap(controls={})
        with pytest.raises(ValueError, match="Unknown basemap"):
            m2.add_basemap("flatten")

    def test_remove_basemap_with_basemap_prefix(self, geojson_point):
        m = DeckGLMap(controls={})
        m.add_basemap(
            "https://tile.openstreetmap.org/{z}/{x}/{y}.png", name="basemap-custom"
        )
        assert "basemap-basemap-custom" in m._layers
        m.remove_basemap("basemap-custom")
        assert "basemap-basemap-custom" not in m._layers

        # Removing a basemap with the same name as a vector preserves the vector
        m.add_vector(geojson_point, name="shared")
        m.add_basemap("https://tile.openstreetmap.org/{z}/{x}/{y}.png", name="shared")
        assert "shared" in m._layers
        assert "basemap-shared" in m._layers
        m.remove_basemap("shared")
        assert "basemap-shared" not in m._layers
        assert "shared" in m._layers

    def test_stac_layer_route_and_repeated_assets(self):
        m = DeckGLMap(controls={})
        m.add_stac_layer(
            url="https://example.com/item.json",
            assets=["red", "green", "blue"],
            rescale=[0, 3000],
        )
        call = [c for c in m._js_calls if c["method"] == "addTileLayer"][-1]
        data_url = call["kwargs"]["data"]
        assert "/stac/tiles/WebMercatorQuad/{z}/{x}/{y}?" in data_url
        assert "assets=red&assets=green&assets=blue" in data_url
        assert "rescale=0%2C3000" in data_url

    def test_cog_before_id_warns_deprecated(self):
        m = DeckGLMap(controls={})
        with pytest.warns(DeprecationWarning, match="before_id"):
            m.add_cog_layer("https://example.com/cog.tif", before_id="some-layer")

    def test_clear_layers_also_clears_vectors_and_keeps_basemaps(self, geojson_point):
        m = DeckGLMap(controls={})
        m.add_basemap("OpenStreetMap")
        m.add_vector(geojson_point, name="vec1")
        assert "vec1" in m._layers
        m.clear_layers()
        assert "vec1" not in m._layers
        assert "basemap-OpenStreetMap" in m._layers

    def test_fly_to_preserves_base_positional_duration(self):
        m = DeckGLMap(controls={})
        m.fly_to(-122.4, 37.8, 12, 1500, pitch=40, bearing=10)
        call = [c for c in m._js_calls if c["method"] == "flyTo"][-1]
        assert call["args"] == [-122.4, 37.8]
        assert call["kwargs"]["zoom"] == 12
        assert call["kwargs"]["duration"] == 1500
        assert call["kwargs"]["pitch"] == 40
        assert call["kwargs"]["bearing"] == 10

    def test_html_export_embeds_standalone_deckgl_state(self):
        m = DeckGLMap(
            center=(-122.4, 37.8), zoom=10, pitch=35, view_type="map", controls={}
        )
        m.set_pitch(60)
        assert m.initial_view_state["pitch"] == 35.0
        m.add_basemap("CartoDB.DarkMatter")
        m.add_scatterplot_layer([{"coordinates": [-122.4, 37.8]}], name="pts")
        html = m.to_html(title="Standalone DeckGL")
        assert html is not None
        assert "<title>Standalone DeckGL</title>" in html
        match = re.search(r"const state = (\{.*?\n\});", html, re.DOTALL)
        assert match is not None
        state = json.loads(match.group(1))
        assert state["pitch"] == 60.0
        assert state["initial_view_state"]["pitch"] == 35.0
        assert state["view_type"] == "map"
        assert "pts" in state["deckLayers"]
