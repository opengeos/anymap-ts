"""Tests for the GeoLibreMap widget."""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest

from anymap_ts import GeoLibreMap
from anymap_ts.geolibre import DEFAULT_GEOLIBRE_APP_URL


class TestGeoLibreMapInit:
    """Tests for GeoLibreMap initialization and validation."""

    def test_default_initialization(self):
        m = GeoLibreMap()
        assert m.center == [0.0, 0.0]
        assert m.zoom == 2.0
        assert m.app_url == DEFAULT_GEOLIBRE_APP_URL
        assert m.renderer == "maplibre"
        assert m.layout == ""
        assert m.maponly is False
        assert m.theme == ""
        assert m._initial_view == {}

    def test_custom_options(self):
        m = GeoLibreMap(
            center=(-122.4, 37.8),
            zoom=11,
            bearing=15,
            pitch=45,
            app_url="https://gis.example.org/",
            layout="viewer",
            maponly=True,
            theme="dark",
            renderer="cesium",
            data="https://example.org/places.geojson",
            crs="EPSG:32632",
            plugins=["swipe", "graticule"],
            extra_params={"toolbar": "none"},
        )
        assert m.center == [-122.4, 37.8]
        assert m.zoom == 11.0
        assert m.bearing == 15.0
        assert m.pitch == 45.0
        assert m._initial_view == {
            "center": [-122.4, 37.8],
            "zoom": 11.0,
            "bearing": 15.0,
            "pitch": 45.0,
        }
        assert m.app_url == "https://gis.example.org/"
        assert m.layout == "viewer"
        assert m.maponly is True
        assert m.theme == "dark"
        assert m.renderer == "cesium"
        assert m.initial_data == ["https://example.org/places.geojson"]
        assert m.crs == "EPSG:32632"
        assert m.plugins == ["swipe", "graticule"]
        assert m.extra_params == {"toolbar": "none"}

    def test_invalid_renderer_raises(self):
        with pytest.raises(ValueError, match="Invalid renderer"):
            GeoLibreMap(renderer="unknown")

    def test_invalid_layout_raises(self):
        with pytest.raises(ValueError, match="Invalid layout"):
            GeoLibreMap(layout="invalid")

    def test_invalid_theme_raises(self):
        with pytest.raises(ValueError, match="Invalid theme"):
            GeoLibreMap(theme="sepia")

    def test_project_from_url_dict_and_file(self, tmp_path):
        m_url = GeoLibreMap(project="https://share.geolibre.app/demo.geolibre.json")
        assert m_url.project_url == "https://share.geolibre.app/demo.geolibre.json"
        assert m_url.project_data == {}

        sample = {"version": "1.0", "name": "Sample", "layers": []}
        m_dict = GeoLibreMap(project=sample)
        assert m_dict.project_url == ""
        assert m_dict.project_data == sample

        proj_file = tmp_path / "demo.geolibre.json"
        proj_file.write_text(json.dumps(sample), encoding="utf-8")
        m_file = GeoLibreMap(project=proj_file)
        assert m_file.project_url == ""
        assert m_file.project_data == sample

        with pytest.raises(FileNotFoundError):
            GeoLibreMap(project=str(tmp_path / "missing.geolibre.json"))

        with pytest.raises(ValueError, match="must not be empty"):
            GeoLibreMap(project={})

        empty_file = tmp_path / "empty.geolibre.json"
        empty_file.write_text("{}", encoding="utf-8")
        with pytest.raises(ValueError, match="non-empty JSON object"):
            GeoLibreMap(project=empty_file)


class TestGeoLibreMapMethods:
    """Tests for GeoLibreMap JS method queuing."""

    def test_view_and_layer_methods(self):
        m = GeoLibreMap(center=(-122.4, 37.8), zoom=10)
        fc = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [-122.4, 37.8]},
                    "properties": {"name": "SF"},
                }
            ],
        }
        m.add_geojson(fc, name="cities", style={"fillColor": "#ff0000"})
        m.set_visibility("cities", False)
        m.set_opacity("cities", 0.5)
        m.set_layer_style("cities", {"fillOpacity": 0.7})
        m.set_filter("cities", ["==", ["get", "name"], "SF"])
        m.set_labels("cities", {"enabled": True, "field": "name"})
        m.zoom_to_layer("cities")
        m.remove_layer("cities")

        methods = [c["method"] for c in m._js_calls]
        assert methods == [
            "addGeoJSON",
            "setVisibility",
            "setOpacity",
            "setLayerStyle",
            "setFilter",
            "setLabels",
            "zoomToLayer",
            "removeLayer",
        ]
        assert "cities" not in m._layers

    def test_unnamed_layer_ids_are_monotonic_and_never_collide(self):
        m = GeoLibreMap()
        fc = {"type": "FeatureCollection", "features": []}
        m.add_geojson(fc)
        m.add_geojson(fc)
        m.remove_layer("geojson-0")
        m.add_geojson(fc)
        assert sorted(m._layers.keys()) == ["geojson-1", "geojson-2"]

    def test_serialization_error_does_not_register_layer(self):
        m = GeoLibreMap()
        fc = {"type": "FeatureCollection", "features": []}
        with pytest.raises(TypeError):
            m.add_geojson(fc, name="bad", style={"not_json": {1, 2}})
        assert "bad" not in m._layers

    def test_add_geojson_resolves_url_in_python(self):
        m = GeoLibreMap()
        resolved = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [-122.4, 37.8]},
                    "properties": {},
                }
            ],
        }
        with patch(
            "anymap_ts.geolibre.fetch_geojson", return_value=resolved
        ) as mock_fetch:
            m.add_geojson("https://example.org/places.geojson", name="places")
        mock_fetch.assert_called_once_with("https://example.org/places.geojson")
        call = m._js_calls[-1]
        assert call["kwargs"]["data"] == resolved
        assert call["kwargs"]["bounds"] == [-122.4, 37.8, -122.4, 37.8]

    def test_tile_cog_basemap_and_geolibre_commands(self):
        m = GeoLibreMap()
        m.add_basemap("OpenStreetMap")
        m.add_basemap("https://basemaps.cartocdn.com/gl/positron-gl-style/style.json")
        m.add_basemap("https://tiles.example.org/{z}/{x}/{y}.png", name="custom_xyz")
        m.add_cog_layer(
            "https://data.source.coop/giswqs/opengeos/dem.tif",
            name="dem",
            colormap="viridis",
            rescale=(0, 1000),
        )
        m.fly_to(-73.98, 40.75, zoom=12, pitch=45)
        m.fit_bounds([-123, 37, -122, 38])
        m.set_renderer("cesium")
        m.set_control_visible("layers", False)
        m.call_command("listLayers", call_key="all_layers", timeout=120)

        methods = [c["method"] for c in m._js_calls]
        assert methods == [
            "addTileLayer",
            "addBasemap",
            "addTileLayer",
            "addCOGLayer",
            "flyTo",
            "fitBounds",
            "setRenderer",
            "setControlVisible",
            "callCommand",
        ]
        assert m._js_calls[-1]["kwargs"]["timeoutMs"] == 120_000
        assert m.renderer == "cesium"

    def test_add_basemap_rejects_unknown_provider(self):
        m = GeoLibreMap()
        with pytest.raises(ValueError, match="Unknown basemap"):
            m.add_basemap("OpenStreetMp")

    def test_load_project_preserves_startup_project_for_replay(self):
        proj_a = {"version": "1.0", "name": "A", "layers": []}
        proj_b = {"version": "1.0", "name": "B", "layers": []}
        m = GeoLibreMap(project=proj_a)
        m.call_command("listLayers")
        m.load_project(proj_b)

        assert m.project_data == proj_a
        assert [c["method"] for c in m._js_calls] == ["callCommand", "loadProject"]
        assert m._js_calls[-1]["kwargs"]["project"] == proj_b

        with pytest.raises(ValueError, match="must not be empty"):
            m.load_project({})

    def test_fit_bounds_validation(self):
        m = GeoLibreMap()
        m.fit_bounds([-122.5, 37.7, -122.3, 37.9], padding=20, duration=500)
        assert m._js_calls[-1]["method"] == "fitBounds"
        assert m._js_calls[-1]["args"] == [[-122.5, 37.7, -122.3, 37.9]]
        with pytest.raises(ValueError, match="4 numbers"):
            m.fit_bounds([-122, 37])

    def test_set_view_keeps_camera_traits_coherent_for_later_set_zoom(self):
        m = GeoLibreMap(center=(0.0, 0.0), zoom=2.0)
        zoom_changes: list[float] = []
        center_changes: list[list[float]] = []
        m.observe(lambda change: zoom_changes.append(change["new"]), names="zoom")
        m.observe(lambda change: center_changes.append(change["new"]), names="center")

        m.set_view(center=(-122.4, 37.8), zoom=12.0, bearing=15.0, pitch=30.0)
        assert m.center == [-122.4, 37.8]
        assert m.zoom == 12.0
        assert m.bearing == 15.0
        assert m.pitch == 30.0
        assert m._view_sync_seq == 1
        assert m._js_calls[-1]["method"] == "setView"

        # Returning to the original constructor values must still trigger trait changes.
        m.set_zoom(2.0)
        m.set_center(0.0, 0.0)
        assert zoom_changes == [12.0, 2.0]
        assert center_changes == [[-122.4, 37.8], [0.0, 0.0]]
        assert m._view_sync_seq == 1

    def test_to_html_local_and_cdn(self):
        m = GeoLibreMap(center=(-122.4, 37.8), zoom=10, layout="viewer")
        html_local = m.to_html(title="GeoLibre Demo", use_cdn=False)
        assert html_local is not None
        assert "GeoLibre Demo" in html_local
        assert "https://web.geolibre.app/" in html_local
        assert "geolibre:ready" in html_local

        html_cdn = m.to_html(title="GeoLibre CDN", use_cdn=True)
        assert html_cdn is not None
        assert "geolibre.js" in html_cdn
