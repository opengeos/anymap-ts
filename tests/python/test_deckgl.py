"""Tests for standalone DeckGLMap widget."""

from __future__ import annotations

import json
import re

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
        assert m.tooltip is None

    def test_default_controls_and_initial_basemap(self):
        m = DeckGLMap(basemap="CartoDB.DarkMatter")
        methods = [c["method"] for c in m._js_calls]
        assert "addBasemap" in methods
        assert "addControl" in methods
        assert "navigation" in m._controls
        assert "attribution" in m._controls

    def test_legacy_style_alias_maps_to_basemap(self):
        m = DeckGLMap(style="dark-matter", controls={})
        basemap_calls = [c for c in m._js_calls if c["method"] == "addBasemap"]
        assert len(basemap_calls) == 1
        assert "cartocdn.com/dark_all" in basemap_calls[0]["args"][0]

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

    def test_add_geojson_layer(self, geojson_point):
        m = DeckGLMap(controls={})
        fc = {"type": "FeatureCollection", "features": [geojson_point]}
        m.add_geojson_layer(fc, name="deck-geo")
        assert "deck-geo" in m._deck_layers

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

    def test_add_vector_and_marker(self, geojson_point):
        m = DeckGLMap(controls={})
        m.add_vector(geojson_point, name="vec")
        assert "vec" in m._layers
        assert "vec" in m._deck_layers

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

    def test_html_export_embeds_standalone_deckgl_state(self):
        m = DeckGLMap(
            center=(-122.4, 37.8), zoom=10, pitch=35, view_type="map", controls={}
        )
        m.add_basemap("CartoDB.DarkMatter")
        m.add_scatterplot_layer([{"coordinates": [-122.4, 37.8]}], name="pts")
        html = m.to_html(title="Standalone DeckGL")
        assert html is not None
        assert "<title>Standalone DeckGL</title>" in html
        match = re.search(r"const state = (\{.*?\n\});", html, re.DOTALL)
        assert match is not None
        state = json.loads(match.group(1))
        assert state["pitch"] == 35.0
        assert state["view_type"] == "map"
        assert "pts" in state["deckLayers"]
