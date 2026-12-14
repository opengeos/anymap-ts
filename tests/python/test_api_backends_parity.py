"""Cross-backend API ergonomics and consistency parity tests (issue #241)."""

from __future__ import annotations

import asyncio
import json
import warnings

import pytest

import anymap_ts
from anymap_ts import (
    AnimationHandle,
    AnimationNamespace,
    ArcGISControlsNamespace,
    ArcGISMap,
    AzureControlsNamespace,
    AzureMapsMap,
    BaseControlsNamespace,
    CesiumMap,
    ControlGridOptions,
    ControlsNamespace,
    D3GeoMap,
    DeckGLControlsNamespace,
    DeckGLMap,
    DeckGLNamespace,
    DeckNamespace,
    DrawNamespace,
    EChartsControlsNamespace,
    EChartsMap,
    Encoding,
    GeoLibreMap,
    GlobeGLMap,
    GoogleMapsMap,
    KeplerGLMap,
    Layer,
    LayerHandle,
    LeafletControlsNamespace,
    LeafletDrawNamespace,
    LeafletMap,
    LegendControlsNamespace,
    LidarNamespace,
    MapboxControlsNamespace,
    MapboxMap,
    OpenLayersControlsNamespace,
    OpenLayersDrawNamespace,
    OpenLayersMap,
    PotreeViewer,
    RasterRenderOptions,
    RustGISMap,
    SimpleControlsNamespace,
    VideoLayerHandle,
)

SAMPLE_POINTS = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [-122.4194, 37.7749]},
            "properties": {"name": "San Francisco", "val": 10},
        },
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [-122.2712, 37.8044]},
            "properties": {"name": "Oakland", "val": 25},
        },
    ],
}

SAMPLE_POLYGONS = {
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
                        [-122.3, 37.85],
                        [-122.5, 37.85],
                        [-122.5, 37.7],
                    ]
                ],
            },
            "properties": {"name": "Zone A", "value": 42, "pop": 420},
        },
        {
            "type": "Feature",
            "geometry": {
                "type": "Polygon",
                "coordinates": [
                    [
                        [-122.3, 37.7],
                        [-122.1, 37.7],
                        [-122.1, 37.85],
                        [-122.3, 37.85],
                        [-122.3, 37.7],
                    ]
                ],
            },
            "properties": {"name": "Zone B", "value": 84, "pop": 840},
        },
    ],
}


# ---------------------------------------------------------------------------
# Exports
# ---------------------------------------------------------------------------


def test_top_level_namespace_exports():
    expected = {
        AnimationNamespace,
        ArcGISControlsNamespace,
        AzureControlsNamespace,
        BaseControlsNamespace,
        ControlsNamespace,
        DeckGLControlsNamespace,
        DeckGLNamespace,
        DeckNamespace,
        DrawNamespace,
        EChartsControlsNamespace,
        LeafletControlsNamespace,
        LeafletDrawNamespace,
        LegendControlsNamespace,
        LidarNamespace,
        MapboxControlsNamespace,
        OpenLayersControlsNamespace,
        OpenLayersDrawNamespace,
        SimpleControlsNamespace,
    }
    for cls in expected:
        assert hasattr(anymap_ts, cls.__name__)
        assert cls.__name__ in anymap_ts.__all__


# ---------------------------------------------------------------------------
# MapboxMap full Phase 1 / 2 / 3 parity
# ---------------------------------------------------------------------------


class TestMapboxParity:
    def test_handles_and_unified_removal(self):
        m = MapboxMap(access_token="pk.test")
        h_base = m.add_basemap("OpenStreetMap")
        assert isinstance(h_base, LayerHandle) and isinstance(h_base, str)

        h_vec = m.add_vector(SAMPLE_POINTS, name="pts", color="#ff0000", opacity=0.7)
        assert isinstance(h_vec, LayerHandle)
        assert h_vec == "pts"
        assert h_vec.exists
        assert json.loads(json.dumps({"id": h_vec})) == {"id": "pts"}
        assert h_vec.config is not None
        assert "bounds" in h_vec.config

        h_marker = m.add_marker(-122.4, 37.8, name="sf-pin")
        assert isinstance(h_marker, LayerHandle)
        assert h_marker.exists
        h_marker.remove()
        assert not h_marker.exists
        assert m._js_calls[-1]["method"] == "removeMarker"

        h_video = m.add_video_layer(
            ["https://example.com/v.mp4"],
            coordinates=[
                [-122.5, 37.9],
                [-122.3, 37.9],
                [-122.3, 37.7],
                [-122.5, 37.7],
            ],
            name="vid",
        )
        assert isinstance(h_video, VideoLayerHandle)
        h_video.play().pause().seek(1.5)
        h_video.remove()
        assert not h_video.exists

        h_cog = m.add_cog_layer(
            "https://example.com/dem.tif",
            name="dem",
            options=RasterRenderOptions(opacity=0.6, visible=True),
        )
        assert isinstance(h_cog, LayerHandle)
        assert h_cog.exists
        h_cog.remove()
        assert not h_cog.exists

        h_img = m.add_image_layer(
            "https://example.com/img.png",
            bounds=[-122.5, 37.7, -122.3, 37.9],
            name="img-layer",
        )
        assert isinstance(h_img, LayerHandle)
        assert h_img.exists

        h_anim = m.animate_along_route(
            [[-122.4, 37.7], [-122.3, 37.8]], animation_id="r1"
        )
        assert isinstance(h_anim, AnimationHandle)
        h_anim.pause().resume().set_speed(2.0).stop()

    def test_declarative_vector_and_options(self):
        m = MapboxMap(access_token="pk.test")
        spec = Layer(
            data=SAMPLE_POINTS,
            name="enc-pts",
            encoding=Encoding(color="val", cmap="viridis", opacity=0.8),
        )
        h = m.add_vector(spec, tooltip="<b>{name}</b>", hover_color="#ffff00")
        assert isinstance(h, LayerHandle)
        assert h == "enc-pts"

        m.add_control_grid(options=ControlGridOptions(rows=2, columns=3))
        grid_calls = [c for c in m._js_calls if c["method"] == "addControlGrid"]
        assert grid_calls[-1]["kwargs"]["rows"] == 2
        assert grid_calls[-1]["kwargs"]["columns"] == 3

    def test_parameter_conflicts_and_deprecation(self):
        m = MapboxMap(access_token="pk.test")
        with pytest.raises(ValueError, match="name.*marker_id"):
            m.add_marker(-122.4, 37.8, name="a", marker_id="b")
        with pytest.raises(ValueError, match="coordinates.*bounds"):
            m.add_image_layer(
                "https://example.com/a.png",
                bounds=[-1, -1, 1, 1],
                coordinates=[[-1, 1], [1, 1], [1, -1], [-1, -1]],
            )
        with pytest.raises(ValueError, match="name.*legend_id"):
            m.add_legend(
                title="Legend", labels=["A"], colors=["#fff"], name="a", legend_id="b"
            )
        with pytest.raises(ValueError, match="name.*colorbar_id"):
            m.add_colorbar(name="a", colorbar_id="b")
        with pytest.raises(ValueError, match="colormap.*cmap"):
            m.add_choropleth(
                SAMPLE_POLYGONS, "value", colormap="plasma", cmap="viridis"
            )
        assert m.add_basemap("mapbox://styles/mapbox/dark-v11") is None
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            m.get_draw_data()
        assert any(issubclass(w.category, DeprecationWarning) for w in caught)

    def test_async_rpcs_present_on_mapbox(self):
        m = MapboxMap(access_token="pk.test")
        assert asyncio.iscoroutinefunction(m.get_visible_features_async)
        assert asyncio.iscoroutinefunction(m.to_geojson_async)
        assert asyncio.iscoroutinefunction(m.to_geopandas_async)
        assert asyncio.iscoroutinefunction(m.query_rendered_features_async)
        assert asyncio.iscoroutinefunction(m.get_draw_data_async)
        # Non-GL LeafletMap still must not expose GL-only async RPCs
        assert not hasattr(LeafletMap, "get_visible_features_async")
        assert not hasattr(LeafletMap, "to_geojson_async")

    def test_namespaces_cached_and_non_trait_polluting(self):
        m = MapboxMap(access_token="pk.test")
        assert isinstance(m.deck, DeckNamespace)
        assert isinstance(m.controls, MapboxControlsNamespace)
        assert isinstance(m.draw, DrawNamespace)
        assert isinstance(m.lidar, LidarNamespace)
        assert isinstance(m.animation, AnimationNamespace)

        assert m.deck is m.deck
        assert m.controls is m.controls
        assert m.draw is m.draw
        assert m.lidar is m.lidar
        assert m.animation is m.animation

        traits = set(m.traits().keys())
        for attr in ("deck", "controls", "draw", "lidar", "animation"):
            assert attr not in traits

        h_sc = m.deck.add_scatterplot(
            data=[{"coordinates": [-122.4, 37.8]}], name="sc1"
        )
        assert isinstance(h_sc, LayerHandle)
        assert "sc1" in m.deck.layers
        m.controls.add_layer_control()
        assert "layer-control" in m.controls.names


# ---------------------------------------------------------------------------
# DeckGLMap
# ---------------------------------------------------------------------------


class TestDeckGLParity:
    def test_handles_markers_aliases_and_namespaces(self):
        m = DeckGLMap()
        assert isinstance(m.deck, DeckGLNamespace)
        assert isinstance(m.controls, DeckGLControlsNamespace)
        assert m.deck is m.deck
        assert m.controls is m.controls
        assert "deck" not in m.traits()
        assert "controls" not in m.traits()

        h_base = m.add_basemap("OpenStreetMap")
        assert isinstance(h_base, LayerHandle)

        h_sc = m.deck.add_scatterplot(
            data=[{"coordinates": [-122.4, 37.8]}], name="pts"
        )
        assert isinstance(h_sc, LayerHandle)
        assert h_sc.exists
        assert "pts" in m.layers
        assert "pts" in m.deck.layers

        # Metadata sync + no-op avoidance
        sync_count = 0

        def _on_deck_change(_change):
            nonlocal sync_count
            sync_count += 1

        m.observe(_on_deck_change, names=["_deck_layers"])
        h_sc.hide()
        assert sync_count == 1
        assert h_sc.config is not None and h_sc.config["visible"] is False
        h_sc.hide()  # no-op should not re-sync _deck_layers
        assert sync_count == 1

        h_pin = m.add_marker(-122.4, 37.8, name="hq")
        assert isinstance(h_pin, LayerHandle)
        assert h_pin.exists
        m.clear_layers()  # keeps basemaps and markers
        assert h_pin.exists
        assert not h_sc.exists
        h_pin.remove()
        assert not h_pin.exists
        assert m._js_calls[-1]["method"] == "removeMarker"

        h_cog = m.add_cog_layer(
            "https://example.com/dem.tif",
            name="cog1",
            options=RasterRenderOptions(opacity=0.5, visible=False),
        )
        assert isinstance(h_cog, LayerHandle)
        assert h_cog.config is not None
        assert h_cog.config["opacity"] == 0.5
        assert h_cog.config["visible"] is False

        h_mvt = m.add_mvt_layer(url="https://example.com/{z}/{x}/{y}.pbf", name="mvt1")
        assert isinstance(h_mvt, LayerHandle)

        h_hm = m.add_heatmap_layer(
            data=[{"coordinates": [-122.4, 37.8]}],
            name="hm1",
            colormap="viridis",
        )
        assert isinstance(h_hm, LayerHandle)

        with pytest.raises(ValueError):
            m.add_mvt_layer(data="a", url="b")
        with pytest.raises(ValueError):
            m.add_marker(-122.4, 37.8, name="a", marker_id="b")
        with pytest.raises(ValueError):
            m.add_colorbar(colormap="viridis", cmap="plasma")
        with pytest.raises(ValueError, match="red"):
            m.add_heatmap_layer(
                data=[{"coordinates": [-122.4, 37.8]}],
                colormap=["red", "blue"],
            )

        m.controls.add_legend(items=[{"label": "A", "color": "#fff"}], name="leg1")
        assert "leg1" in m.controls.names
        m.controls.remove_legend("leg1")
        assert "leg1" not in m.controls.names


# ---------------------------------------------------------------------------
# LeafletMap
# ---------------------------------------------------------------------------


class TestLeafletParity:
    def test_handles_metadata_aliases_and_namespaces(self):
        m = LeafletMap()
        assert isinstance(m.controls, LeafletControlsNamespace)
        assert isinstance(m.draw, LeafletDrawNamespace)
        assert m.controls is m.controls
        assert m.draw is m.draw
        assert "controls" not in m.traits()
        assert "draw" not in m.traits()

        h_vec = m.add_vector(
            Layer(data=SAMPLE_POLYGONS, name="zones"),
            color="#ff0000",
            opacity=0.6,
            visible=False,
        )
        assert isinstance(h_vec, LayerHandle)
        assert h_vec == "zones"
        assert h_vec.exists
        assert h_vec.config is not None
        assert h_vec.config["visible"] is False
        assert "bounds" in h_vec.config

        h_vid = m.add_video_overlay(
            "https://example.com/v.mp4",
            bounds=[[-122.5, 37.7], [-122.3, 37.9]],
            name="vid1",
        )
        assert isinstance(h_vid, VideoLayerHandle)

        h_ch = m.add_choropleth(
            SAMPLE_POLYGONS, value_column="value", layer_id="ch1", cmap="viridis"
        )
        assert isinstance(h_ch, LayerHandle)
        assert h_ch == "ch1"

        with pytest.raises(ValueError):
            m.add_choropleth(
                SAMPLE_POLYGONS, value_column="value", name="a", layer_id="b"
            )
        with pytest.raises(ValueError):
            m.add_heatmap([[37.8, -122.4]], colormap="viridis", cmap="plasma")

        m.controls.add_legend(legend_dict={"Forest": "#228b22"}, name="lc")
        assert "legend-lc" in m.controls.names
        m.controls.remove_legend("lc")
        assert "legend-lc" not in m.controls.names
        assert m.draw.data == {"type": "FeatureCollection", "features": []}


# ---------------------------------------------------------------------------
# OpenLayersMap
# ---------------------------------------------------------------------------


class TestOpenLayersParity:
    def test_handles_markers_bounds_and_namespaces(self):
        m = OpenLayersMap()
        assert isinstance(m.controls, OpenLayersControlsNamespace)
        assert isinstance(m.draw, OpenLayersDrawNamespace)
        assert m.controls is m.controls
        assert m.draw is m.draw
        assert not hasattr(m.controls, "add_legend")

        h_vec = m.add_vector(
            SAMPLE_POLYGONS, name="zones", color="#00ff00", opacity=0.7
        )
        assert isinstance(h_vec, LayerHandle)
        assert h_vec.exists
        assert h_vec.config is not None
        assert "bounds" in h_vec.config
        h_vec.set_opacity(0.4).hide()
        assert h_vec.config["opacity"] == 0.4
        assert h_vec.config["visible"] is False

        h_pin = m.add_marker(-122.4, 37.8, name="pin1")
        assert isinstance(h_pin, LayerHandle)
        assert h_pin.exists
        h_pin.remove()
        assert not h_pin.exists
        assert m._js_calls[-1]["method"] == "removeMarker"

        h_img = m.add_image_layer(
            "https://example.com/img.png",
            coordinates=[
                [-122.5, 37.9],
                [-122.3, 37.9],
                [-122.3, 37.7],
                [-122.5, 37.7],
            ],
            name="img1",
        )
        assert isinstance(h_img, LayerHandle)
        assert h_img.exists

        m.fit_bounds([[-122.5, 37.7], [-122.3, 37.9]])
        assert m._js_calls[-1]["args"][0] == [-122.5, 37.7, -122.3, 37.9]

        with pytest.raises(ValueError):
            m.add_marker(-122.4, 37.8, name="a", marker_id="b")
        with pytest.raises(ValueError):
            m.add_choropleth(
                SAMPLE_POLYGONS, column="value", colormap="viridis", cmap="plasma"
            )
        with pytest.raises(ValueError):
            m.add_image_layer(
                "https://example.com/a.png",
                bounds=[-1, -1, 1, 1],
                coordinates=[[-1, 1], [1, 1], [1, -1], [-1, -1]],
            )

        m.draw.enable("Polygon")
        assert "draw" in m.controls.names
        m.draw.disable()
        assert "draw" not in m.controls.names


# ---------------------------------------------------------------------------
# CesiumMap
# ---------------------------------------------------------------------------


class TestCesiumParity:
    def test_handles_aliases_sync_and_controls(self):
        m = CesiumMap(access_token="tok")
        assert isinstance(m.controls, SimpleControlsNamespace)
        assert m.controls is m.controls
        assert "controls" not in m.traits()

        h_base = m.add_basemap("OpenStreetMap")
        assert isinstance(h_base, LayerHandle)

        h_img = m.add_imagery_layer(
            "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
            name="osm",
            opacity=0.8,
            visible=False,
        )
        assert isinstance(h_img, LayerHandle)
        assert h_img.config is not None
        assert h_img.config["opacity"] == 0.8
        assert h_img.config["visible"] is False
        h_img.show().set_opacity(0.5)
        assert h_img.config["visible"] is True
        assert h_img.config["opacity"] == 0.5
        h_img.remove()
        assert not h_img.exists
        assert m._js_calls[-1]["method"] == "removeImageryLayer"

        h_ov = m.add_image_layer(
            "https://example.com/a.png",
            coordinates=[
                [-122.5, 37.9],
                [-122.3, 37.9],
                [-122.3, 37.7],
                [-122.5, 37.7],
            ],
            name="ov1",
        )
        assert isinstance(h_ov, LayerHandle)
        assert h_ov.exists

        h_geo = m.add_geojson(SAMPLE_POINTS, name="pts", fit_bounds=True)
        assert isinstance(h_geo, LayerHandle)
        assert h_geo.config is not None and "bounds" in h_geo.config
        h_geo_nofit = m.add_geojson(SAMPLE_POINTS, name="pts2", fit_bounds=False)
        assert h_geo_nofit.config is not None and "bounds" not in h_geo_nofit.config
        h_geo.remove()
        assert m._js_calls[-1]["method"] == "removeDataSource"

        h_tile = m.add_3d_tileset("https://example.com/tileset.json", name="bldg")
        assert isinstance(h_tile, LayerHandle)
        h_tile.remove()
        assert m._js_calls[-1]["method"] == "remove3DTileset"

        h_ent = m.add_entity("point", -122.4, 37.8, name="pt1")
        assert isinstance(h_ent, LayerHandle)
        h_ent.remove()
        assert m._js_calls[-1]["method"] == "removeEntity"

        with pytest.raises(ValueError):
            m.add_imagery_layer("https://x/{z}/{x}/{y}.png", alpha=0.5, opacity=0.5)
        with pytest.raises(ValueError):
            m.add_image_layer("https://example.com/a.png")

        m.controls.add_legend(
            title="Classes", legend_dict={"Water": "#0000ff"}, name="c_leg"
        )
        assert "legend-c_leg" in m.controls.names
        m.controls.remove_legend("c_leg")
        assert "legend-c_leg" not in m.controls.names


# ---------------------------------------------------------------------------
# GoogleMapsMap, ArcGISMap, AzureMapsMap
# ---------------------------------------------------------------------------


class TestGoogleMapsParity:
    def test_handles_markers_aliases_and_controls(self):
        m = GoogleMapsMap(api_key="test-key")
        assert isinstance(m.controls, SimpleControlsNamespace)
        assert m.controls is m.controls

        assert m.add_basemap("satellite") is None
        assert m.map_type == "satellite"

        h_geo = m.add_geojson(SAMPLE_POINTS, name="pts", visible=False)
        assert isinstance(h_geo, LayerHandle)
        assert h_geo.config is not None
        assert h_geo.config["visible"] is False
        assert "bounds" in h_geo.config
        h_geo.show().set_opacity(0.6)
        assert h_geo.config["opacity"] == 0.6

        h_pin = m.add_marker(-122.4, 37.8, name="gpin")
        assert isinstance(h_pin, LayerHandle)
        assert h_pin.exists
        h_pin.remove()
        assert not h_pin.exists
        assert m._js_calls[-1]["method"] == "removeMarker"

        h_img = m.add_image_layer(
            "https://example.com/g.png",
            coordinates=[
                [-122.5, 37.9],
                [-122.3, 37.9],
                [-122.3, 37.7],
                [-122.5, 37.7],
            ],
            name="gimg",
        )
        assert isinstance(h_img, LayerHandle)

        with pytest.raises(ValueError):
            m.add_marker(-122.4, 37.8, name="a", marker_id="b")
        with pytest.raises(ValueError):
            m.add_image_layer("https://example.com/g.png")

        m.controls.add_legend(legend_dict={"A": "#111"}, name="gleg")
        assert "legend-gleg" in m.controls.names
        m.controls.remove_legend("gleg")
        assert "legend-gleg" not in m.controls.names


class TestArcGISParity:
    def test_handles_markers_sync_and_controls(self):
        m = ArcGISMap()
        assert isinstance(m.controls, ArcGISControlsNamespace)
        assert m.controls is m.controls

        h_geo = m.add_geojson(SAMPLE_POINTS, name="pts")
        assert isinstance(h_geo, LayerHandle)
        assert h_geo.config is not None and "bounds" in h_geo.config
        h_geo.set_opacity(0.4).hide()
        assert h_geo.config["opacity"] == 0.4
        assert h_geo.config["visible"] is False
        # Clamping backwards compatibility
        m.set_opacity("pts", 1.5)
        assert h_geo.config["opacity"] == 1.0

        h_pin = m.add_marker(-122.4, 37.8, name="apin")
        assert isinstance(h_pin, LayerHandle)
        assert h_pin.exists
        h_pin.remove()
        assert not h_pin.exists
        assert m._js_calls[-1]["method"] == "removeMarker"

        with pytest.raises(ValueError):
            m.add_marker(-122.4, 37.8, name="a", marker_id="b")

        m.controls.add_basemap_gallery()
        m.controls.add_search()
        m.controls.add_legend(legend_dict={"Land": "#0f0"}, name="aleg")
        assert {"basemap-gallery", "search", "legend-aleg"}.issubset(m.controls.names)


class TestAzureMapsParity:
    def test_handles_markers_bounds_and_controls(self):
        m = AzureMapsMap(subscription_key="sub-key")
        assert isinstance(m.controls, AzureControlsNamespace)
        assert m.controls is m.controls

        h_geo = m.add_geojson(SAMPLE_POINTS, name="pts")
        assert isinstance(h_geo, LayerHandle)
        assert h_geo.config is not None
        h_geo.set_opacity(0.5).hide()
        assert h_geo.config["opacity"] == 0.5
        assert h_geo.config["visible"] is False

        h_pin = m.add_marker(-122.4, 37.8, name="azpin")
        assert isinstance(h_pin, LayerHandle)
        assert h_pin.exists
        h_pin.remove()
        assert not h_pin.exists
        assert m._js_calls[-1]["method"] == "removeMarker"

        h_w = m.add_weather("radar", name="wx")
        assert isinstance(h_w, LayerHandle)
        assert h_w.exists

        m.fit_bounds([[-122.5, 37.7], [-122.3, 37.9]])
        assert m._js_calls[-1]["kwargs"]["bounds"] == [-122.5, 37.7, -122.3, 37.9]

        with pytest.raises(ValueError):
            m.add_marker(-122.4, 37.8, name="a", marker_id="b")

        m.controls.add("zoom", position="top-left")
        m.controls.add_legend(items=[{"label": "Rain", "color": "#00f"}], name="wxleg")
        assert "legend-wxleg" in m.controls.names


# ---------------------------------------------------------------------------
# D3GeoMap, GlobeGLMap, EChartsMap
# ---------------------------------------------------------------------------


class TestD3GeoParity:
    def test_handles_aliases_markers_and_controls(self):
        m = D3GeoMap()
        assert isinstance(m.controls, SimpleControlsNamespace)
        assert m.controls is m.controls

        h_ch = m.add_choropleth(
            SAMPLE_POLYGONS,
            column="value",
            layer_id="ch1",
            colormap="plasma",
            fit_bounds=True,
            visible=False,
        )
        assert isinstance(h_ch, LayerHandle)
        assert h_ch == "ch1"
        assert h_ch.config is not None
        assert h_ch.config["visible"] is False
        assert "bounds" in h_ch.config
        h_ch.show().set_opacity(0.75)
        assert h_ch.config["opacity"] == 0.75
        m.set_opacity("ch1", -0.5)
        assert h_ch.config["opacity"] == 0.0

        h_pin = m.add_marker(-122.4, 37.8, name="d3pin")
        assert isinstance(h_pin, LayerHandle)
        assert h_pin.exists
        h_pin.remove()
        assert not h_pin.exists
        assert m._js_calls[-1]["method"] == "removeMarker"

        with pytest.raises(ValueError):
            m.add_choropleth(
                SAMPLE_POLYGONS, "value", colormap="viridis", cmap="plasma"
            )
        with pytest.raises(ValueError):
            m.add_choropleth(SAMPLE_POLYGONS, "value", name="a", layer_id="b")
        with pytest.raises(ValueError):
            m.add_marker(-122.4, 37.8, name="a", marker_id="b")

        m.controls.add_legend(items=[{"label": "High", "color": "#f00"}], name="d3leg")
        assert "legend-d3leg" in m.controls.names
        m.controls.remove_legend("d3leg")
        assert "legend-d3leg" not in m.controls.names


class TestGlobeGLParity:
    def test_handles_aliases_markers_and_controls(self):
        m = GlobeGLMap()
        assert isinstance(m.controls, LegendControlsNamespace)
        assert m.controls is m.controls

        h_arc = m.add_arcs(
            [{"startLat": 37.7, "startLng": -122.4, "endLat": 40.7, "endLng": -74.0}],
            name="routes",
        )
        assert isinstance(h_arc, LayerHandle)
        h_arc.hide()
        assert h_arc.config is not None and h_arc.config["visible"] is False

        h_ch = m.add_choropleth(
            SAMPLE_POLYGONS, column="value", layer_id="gch", colormap="plasma"
        )
        assert isinstance(h_ch, LayerHandle)
        assert h_ch == "gch"
        assert h_ch.config is not None

        h_pin = m.add_marker(-122.4, 37.8, name="glpin")
        assert isinstance(h_pin, LayerHandle)
        assert h_pin.exists
        h_pin.remove()
        assert not h_pin.exists
        assert m._js_calls[-1]["method"] == "removeMarker"

        with pytest.raises(ValueError):
            m.add_choropleth(
                SAMPLE_POLYGONS, "value", colormap="viridis", cmap="plasma"
            )
        with pytest.raises(ValueError):
            m.add_choropleth(SAMPLE_POLYGONS, "value", name="a", layer_id="b")
        with pytest.raises(ValueError):
            m.add_marker(-122.4, 37.8, name="a", marker_id="b")

        m.controls.add_legend(
            items=[{"label": "Arc", "color": "#38bdf8"}], name="glleg"
        )
        assert "legend-glleg" in m.controls.names


class TestEChartsParity:
    def test_handles_aliases_markers_and_controls(self):
        m = EChartsMap()
        assert isinstance(m.controls, EChartsControlsNamespace)
        assert m.controls is m.controls

        h_ch = m.add_choropleth(
            SAMPLE_POLYGONS, column="pop", layer_id="ech", colormap="plasma"
        )
        assert isinstance(h_ch, LayerHandle)
        assert h_ch == "ech"
        assert h_ch.config is not None
        h_ch.hide()
        assert h_ch.config["visible"] is False

        h_hm = m.add_heatmap(
            [{"lng": -122.4, "lat": 37.8, "value": 5}], name="ehm", colormap="viridis"
        )
        assert isinstance(h_hm, LayerHandle)

        h_svg = m.add_svg_map(
            '<svg><rect name="Room A" width="10" height="10"/></svg>',
            values={"Room A": 10},
            colormap="viridis",
        )
        assert isinstance(h_svg, LayerHandle)

        h_pin = m.add_marker(-122.4, 37.8, name="epin")
        assert isinstance(h_pin, LayerHandle)
        assert h_pin.exists
        h_pin.remove()
        assert not h_pin.exists
        assert m._js_calls[-1]["method"] == "removeMarker"

        with pytest.raises(ValueError):
            m.add_choropleth(SAMPLE_POLYGONS, value_column="pop", column="value")
        with pytest.raises(ValueError):
            m.add_choropleth(SAMPLE_POLYGONS, colormap="viridis", cmap="plasma")
        with pytest.raises(ValueError):
            m.add_heatmap([], colormap="viridis", cmap="plasma")
        with pytest.raises(ValueError):
            m.add_svg_map("<svg/>", colormap="viridis", cmap="plasma")
        with pytest.raises(ValueError):
            m.add_marker(-122.4, 37.8, name="a", marker_id="b")

        m.controls.add_toolbox()
        m.controls.add_legend(items=[{"label": "A", "color": "#fff"}], name="eleg")
        assert {"toolbox", "legend-eleg"}.issubset(m.controls.names)


# ---------------------------------------------------------------------------
# GeoLibreMap, RustGISMap, KeplerGLMap, PotreeViewer
# ---------------------------------------------------------------------------


class TestGeoLibreParity:
    def test_handles_options_bounds_and_sync(self):
        m = GeoLibreMap()
        h_geo = m.add_geojson(SAMPLE_POINTS, name="pts", visible=False)
        assert isinstance(h_geo, LayerHandle)
        assert h_geo.config is not None
        assert h_geo.config["visible"] is False
        assert "bounds" in h_geo.config

        h_geo.show().set_opacity(0.6)
        assert h_geo.config["visible"] is True
        assert h_geo.config["opacity"] == 0.6

        m.set_filter("pts", filter=["==", "name", "San Francisco"])
        assert h_geo.config["filter"] == ["==", "name", "San Francisco"]
        m.set_filter("pts", None)
        assert h_geo.config["filter"] is None
        with pytest.raises(TypeError, match="missing required argument"):
            m.set_filter("pts")
        with pytest.raises(ValueError):
            m.set_filter("pts", ["==", "a", 1], filter=["==", "b", 2])
        assert m.add_basemap("https://example.com/style.json") is None

        h_cog = m.add_cog_layer(
            "https://example.com/dem.tif",
            name="dem",
            options=RasterRenderOptions(opacity=0.5, visible=False, fit_bounds=False),
        )
        assert isinstance(h_cog, LayerHandle)
        assert h_cog.config is not None
        assert h_cog.config["opacity"] == 0.5
        assert h_cog.config["visible"] is False

        m.fit_bounds([[-122.5, 37.7], [-122.3, 37.9]])
        assert m._js_calls[-1]["args"][0] == [-122.5, 37.7, -122.3, 37.9]


class TestRustGISParity:
    def test_handles_aliases_bounds_and_sync(self):
        m = RustGISMap()
        base_res = m.add_basemap("Midnight")
        assert base_res == "Midnight"
        assert not isinstance(base_res, LayerHandle)
        assert m.basemap == "Midnight"

        h_pm = m.add_pmtiles_layer("https://example.com/data.pmtiles", layer_id="pm1")
        assert isinstance(h_pm, LayerHandle)
        assert h_pm == "pm1"
        assert h_pm.exists

        h_geo = m.add_geojson(SAMPLE_POINTS, name="pts", fit_bounds=True)
        assert isinstance(h_geo, LayerHandle)
        assert h_geo.config is not None and "bounds" in h_geo.config
        h_geo.set_opacity(0.4).hide()
        assert h_geo.config["opacity"] == 0.4
        assert h_geo.config["visible"] is False
        # Clamping backwards compatibility
        m.set_opacity("pts", 1.5)
        assert h_geo.config["opacity"] == 1.0

        h_hm = m.add_heatmap([[-122.4, 37.8, 1.0]], name="rhm", colormap="Viridis")
        assert isinstance(h_hm, LayerHandle)
        assert h_hm.exists

        m.fit_bounds([[-122.5, 37.7], [-122.3, 37.9]])

        with pytest.raises(ValueError):
            m.add_pmtiles_layer("https://example.com/a.pmtiles", name="a", layer_id="b")
        with pytest.raises(ValueError):
            m.add_heatmap([[-122.4, 37.8]], colormap="Viridis", ramp="Inferno")


class TestKeplerGLParity:
    def test_handles_and_removal(self):
        m = KeplerGLMap()
        h_data = m.add_data(
            [{"lat": 37.77, "lng": -122.42, "v": 1}],
            name="trips",
        )
        assert isinstance(h_data, LayerHandle)
        assert h_data == "trips"
        assert h_data.exists
        assert "trips" in m.layers

        h_layer = m.add_layer(
            "point",
            h_data,
            columns={"lat": "lat", "lng": "lng"},
            name="trip_points",
        )
        assert isinstance(h_layer, LayerHandle)
        assert h_layer == "trip_points"
        assert h_layer.exists
        assert h_layer.config is not None

        h_layer.remove()
        assert not h_layer.exists
        assert h_data.exists

        h_data.remove()
        assert not h_data.exists
        assert "trips" not in m.layers

        with pytest.raises(ValueError):
            m.add_layer("point", "trips", {}, label="a", name="b")


class TestPotreeParity:
    def test_handles_aliases_and_unified_removal(self):
        m = PotreeViewer()
        h_pc = m.load_point_cloud(
            "https://example.com/cloud.js",
            name="lidar1",
            colormap="viridis",
            opacity=0.9,
        )
        assert isinstance(h_pc, LayerHandle)
        assert h_pc == "lidar1"
        assert h_pc.exists
        assert "lidar1" in m.layers
        assert h_pc.config is not None
        assert h_pc.config["material"]["gradient"] == "viridis"

        h_pc.hide().set_opacity(0.5)
        assert h_pc.config["visible"] is False
        assert h_pc.config["material"]["opacity"] == 0.5

        h_ann = m.add_annotation([1, 2, 3], "Peak", name="ann1")
        assert isinstance(h_ann, LayerHandle)
        assert h_ann.exists
        h_ann.remove()
        assert not h_ann.exists

        h_box = m.add_clip_box([0, 0, 0], [10, 10, 10], name="box1")
        h_box2 = m.add_clip_box([5, 5, 5], [10, 10, 10], name="box2")
        m.set_clip_mode("clip_inside")
        assert isinstance(h_box, LayerHandle)
        assert h_box.exists
        assert h_box.config is not None
        h_box.remove()
        assert not h_box.exists
        assert h_box2.exists
        assert m._js_calls[-1]["method"] == "setClipMode"
        assert m._js_calls[-1]["kwargs"]["mode"] == "clip_inside"
        h_box2.remove()
        assert not h_box2.exists

        h_pc.remove()
        assert not h_pc.exists
        assert "lidar1" not in m.layers

        with pytest.raises(ValueError):
            m.load_point_cloud(
                "https://example.com/c.js", colormap="viridis", gradient="plasma"
            )
        with pytest.raises(ValueError):
            m.add_annotation([0, 0, 0], "A", name="a", annotation_id="b")
        with pytest.raises(ValueError):
            m.add_clip_box([0, 0, 0], [1, 1, 1], name="a", box_id="b")


class TestReviewRound2Regressions:
    """Regression tests for review feedback across handles, encodings, and backends."""

    def test_potree_same_name_registry_isolation(self):
        m = PotreeViewer()
        h_pc = m.load_point_cloud("https://example.com/c.js", name="same")
        h_ann = m.add_annotation([1, 2, 3], "Label", name="same")
        h_box = m.add_clip_box([0, 0, 0], [1, 1, 1], name="same")

        assert h_pc.config is not None and "url" in h_pc.config
        assert h_ann.config is not None and h_ann.config["title"] == "Label"
        assert h_box.config is not None and h_box.config["size"] == [1.0, 1.0, 1.0]

        h_ann.remove()
        assert not h_ann.exists
        assert h_pc.exists
        assert h_box.exists

        h_box.remove()
        assert not h_box.exists
        assert h_pc.exists

        h_pc.remove()
        assert not h_pc.exists

    def test_kepler_unique_layer_ids_and_dataset_isolation(self):
        m = KeplerGLMap()
        h_data = m.add_data([{"lat": 37.77, "lng": -122.42}], name="trips")
        h_same = m.add_layer(
            "point", "trips", {"lat": "lat", "lng": "lng"}, name="trips"
        )
        h_u1 = m.add_layer("point", "trips", {"lat": "lat", "lng": "lng"})
        h_u2 = m.add_layer("point", "trips", {"lat": "lat", "lng": "lng"})

        assert h_u1 != h_u2
        assert h_u1.exists and h_u2.exists

        # Removing visualization layer named "trips" must not remove dataset "trips"
        h_same.remove()
        assert not h_same.exists
        assert h_data.exists

        # Removing one unnamed layer must not remove the second
        h_u1.remove()
        assert not h_u1.exists
        assert h_u2.exists

    def test_basemap_handles_registered_with_frontend_ids(self):
        cs = CesiumMap(access_token="tok")
        h_cs = cs.add_basemap("OpenStreetMap")
        assert h_cs.exists
        h_cs.remove()
        assert not h_cs.exists
        assert cs._js_calls[-1]["method"] == "removeImageryLayer"

        lf = LeafletMap()
        h_lf = lf.add_basemap("OpenStreetMap")
        assert h_lf == "basemap-OpenStreetMap"
        assert h_lf.exists

        ol = OpenLayersMap()
        h_ol = ol.add_basemap("OpenStreetMap")
        assert h_ol == "basemap-OpenStreetMap"
        assert h_ol.exists

        mb = MapboxMap(access_token="pk.test")
        h_mb = mb.add_basemap("OpenStreetMap")
        assert h_mb == "basemap-OpenStreetMap"
        assert h_mb.exists

    def test_deckgl_visibility_encoding_update_and_heatmap_namespace(self):
        m = DeckGLMap()
        h_gc = m.add_great_circle_layer(data=[], name="gc", visible=False)
        assert h_gc.config is not None
        assert h_gc.config["visible"] is False

        h_mvt = m.add_mvt_layer(
            "https://tiles.example.com/{z}/{x}/{y}.pbf", name="mvt", opacity=0.4
        )
        m.deck.update(h_mvt, opacity=0.2, visible=False)
        assert h_mvt.config is not None
        assert h_mvt.config["opacity"] == 0.2
        assert h_mvt.config["visible"] is False

        # Declarative Layer geometry encoding
        spec = Layer(
            data=SAMPLE_POLYGONS,
            name="extruded",
            encoding=Encoding(extruded=True, elevation=100),
        )
        m.add_vector(spec, fit_bounds=False)
        add_call = [c for c in m._js_calls if c["method"] == "addGeoJsonLayer"][-1]
        assert add_call["kwargs"]["extruded"] is True
        assert add_call["kwargs"]["getElevation"] == 100
        # Default Encoding opacity (0.85) must not overwrite add_geojson_layer's default (0.8)
        assert add_call["kwargs"]["opacity"] == 0.8
        assert "bounds" not in m._deck_layers["extruded"]

        # DeckGLNamespace.add_heatmap uses DeckGLMap.add_heatmap_layer colormap conversion
        m.deck.add_heatmap(
            data=[{"coordinates": [-122.4, 37.8]}],
            name="hm-ns",
            colormap="viridis",
        )
        hm_call = [c for c in m._js_calls if c["method"] == "addHeatmapLayer"][-1]
        assert isinstance(hm_call["kwargs"]["colorRange"], list)
        assert len(hm_call["kwargs"]["colorRange"]) == 6

    def test_mapbox_encoding_scheme_defaults_hover_and_flatgeobuf(self):
        m = MapboxMap(access_token="pk.test")

        # Default Encoding() on Layer must not inject opacity=0.85
        plain_layer = Layer(data=SAMPLE_POINTS, name="plain")
        m.add_vector(plain_layer, fit_bounds=False)
        plain_call = [c for c in m._js_calls if c["method"] == "addGeoJSON"][-1]
        assert plain_call["kwargs"]["paint"]["circle-opacity"] == 0.8

        # Encoding.scheme="equal_interval" is honored
        fc = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [i, 0]},
                    "properties": {"v": v},
                }
                for i, v in enumerate([0, 1, 2, 100])
            ],
        }
        m.add_vector(
            fc,
            name="eq",
            encoding=Encoding(color="v", scheme="equal_interval", k=2),
            fit_bounds=False,
        )
        eq_call = [c for c in m._js_calls if c["method"] == "addGeoJSON"][-1]
        step_expr = eq_call["kwargs"]["paint"]["circle-color"]
        assert step_expr[0] == "step"
        assert step_expr[3] == 50.0

        # hover=True populates missing IDs while preserving supplied IDs and applies visible highlight
        mixed_fc = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "id": 42,
                    "geometry": {"type": "Point", "coordinates": [0, 0]},
                    "properties": {},
                },
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [1, 1]},
                    "properties": {},
                },
            ],
        }
        m.add_vector(mixed_fc, name="hov", hover=True, fit_bounds=False)
        hov_add = [c for c in m._js_calls if c["method"] == "addGeoJSON"][-1]
        feats = hov_add["kwargs"]["data"]["features"]
        assert feats[0]["id"] == 42
        assert feats[1]["id"] == 0
        hov_call = [c for c in m._js_calls if c["method"] == "addHoverEffect"][-1]
        assert hov_call["kwargs"]["highlightColor"] is not None
        assert hov_call["kwargs"]["highlightOpacity"] is not None

        # FlatGeobuf passes initial opacity/visible in addFlatGeobuf without racy follow-up calls
        m.add_flatgeobuf(
            "https://example.com/d.fgb", name="fgb", opacity=0.2, visible=False
        )
        assert m._js_calls[-1]["method"] == "addFlatGeobuf"
        assert m._js_calls[-1]["kwargs"]["opacity"] == 0.2
        assert m._js_calls[-1]["kwargs"]["visible"] is False

    def test_openlayers_url_color_and_non_gl_set_opacity_clamping(self):
        ol = OpenLayersMap()
        ol.add_vector("https://example.com/a.geojson", name="u", color="#ff0000")
        url_call = [c for c in ol._js_calls if c["method"] == "addGeoJSONFromURL"][-1]
        assert url_call["kwargs"]["style"]["fillColor"] == "#ff0000"
        assert url_call["kwargs"]["style"]["strokeColor"] == "#ff0000"

        # Non-GL set_opacity clamps [0, 1] consistently across backends
        ol.set_opacity("u", 1.5)
        assert ol._layers["u"]["opacity"] == 1.0
        ol.set_opacity("u", -0.5)
        assert ol._layers["u"]["opacity"] == 0.0

        cs = CesiumMap(access_token="tok")
        cs.add_imagery_layer(
            "https://tile.openstreetmap.org/{z}/{x}/{y}.png", name="im"
        )
        cs.set_opacity("im", 2.0)
        assert cs._layers["im"]["opacity"] == 1.0

        lf = LeafletMap()
        lf.add_vector(SAMPLE_POINTS, name="p", fit_bounds=False)
        lf.set_opacity("p", -1.0)
        assert lf._layers["p"]["opacity"] == 0.0

        dk = DeckGLMap()
        dk.add_vector(SAMPLE_POINTS, name="d", fit_bounds=False)
        dk.set_opacity("d", 1.8)
        assert dk._deck_layers["d"]["opacity"] == 1.0

    def test_round3_lazy_zoom_echarts_svg_and_mapbox_add_geojson_scheme(self):
        # Lazy bounds zoom_to() works when fit_bounds=False on D3Geo, OpenLayers, DeckGL, RustGIS
        for m in (D3GeoMap(), OpenLayersMap(), DeckGLMap()):
            h = m.add_vector(SAMPLE_POINTS, name="lazy", fit_bounds=False)
            assert h.config is not None and "bounds" not in h.config
            h.zoom_to()
            assert m._js_calls[-1]["method"] == "fitBounds"
            assert h.config is not None and "bounds" in h.config

        rg = RustGISMap()
        h_rg = rg.add_vector(SAMPLE_POINTS, name="lazy-rg", fit_bounds=False)
        assert h_rg.config is not None and "bounds" not in h_rg.config
        h_rg.zoom_to()
        assert h_rg.config is not None and "bounds" in h_rg.config

        # ECharts set_opacity updates metadata, choropleth lazy zoom works,
        # and add_svg_map without values returns plain str
        ec = EChartsMap()
        h_ch = ec.add_choropleth(SAMPLE_POLYGONS, value_column="value", name="ch")
        h_ch.zoom_to()
        assert h_ch.config is not None and "bounds" in h_ch.config
        ec.remove_layer("ch")
        assert "ch" not in ec._lazy_bounds_sources
        h_sc = ec.add_scatter([{"lng": -122.4, "lat": 37.8, "value": 10}], name="sc")
        h_sc.set_opacity(0.5)
        assert h_sc.config is not None and h_sc.config["opacity"] == 0.5
        svg_res = ec.add_svg_map("<svg/>", map_name="floor")
        assert isinstance(svg_res, str) and not isinstance(svg_res, LayerHandle)
        assert svg_res == "floor"

        # Mapbox add_geojson forwards Encoding.scheme when classification is omitted
        mb = MapboxMap(access_token="pk.test")
        fc = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [i, 0]},
                    "properties": {"v": v},
                }
                for i, v in enumerate([0, 1, 2, 100])
            ],
        }
        mb.add_geojson(
            fc,
            name="eq-gj",
            encoding=Encoding(color="v", scheme="equal_interval", k=2),
            fit_bounds=False,
        )
        eq_call = [c for c in mb._js_calls if c["method"] == "addGeoJSON"][-1]
        assert eq_call["kwargs"]["paint"]["circle-color"][3] == 50.0

        # KeplerGL layer IDs never collide with existing dataset IDs
        kp = KeplerGLMap()
        h_ds = kp.add_data([{"lat": 37.77, "lng": -122.42}], name="trips")
        h_lyr = kp.add_layer(
            "point", "trips", {"lat": "lat", "lng": "lng"}, name="trips"
        )
        assert h_lyr != h_ds
        assert h_lyr.config is not None and h_lyr.config["config"]["label"] == "trips"
        kp.remove_layer(h_lyr)
        assert not h_lyr.exists
        assert h_ds.exists
