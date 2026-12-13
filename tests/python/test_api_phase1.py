"""Tests for Issue #241 Phase 1: LayerHandle returns, unified removal, state sync, typing, and API fixes."""

from __future__ import annotations

import copy
import json
import pickle

import pytest

from anymap_ts import (
    AnimationHandle,
    LayerHandle,
    LeafletMap,
    MapLibreMap,
    MapSpec,
    OpenLayersMap,
    SerializedMapSpec,
    StreamLayerHandle,
    VideoLayerHandle,
)
from anymap_ts.explore import MapSpec as ExploreMapSpec
from anymap_ts.typing import (
    BackendName,
    ClassificationMethod,
    ColormapName,
    ControlPosition,
    LayerType,
    LegendItem,
    ProjectionType,
    ViewState,
)


def _point_fc() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-122.4, 37.8]},
                "properties": {"name": "SF", "val": 10},
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-122.3, 37.7]},
                "properties": {"name": "Oakland", "val": 25},
            },
        ],
    }


def _polygon_fc() -> dict:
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
                "properties": {"name": "Bay", "pop": 100},
            },
            {
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [-122.3, 37.7],
                            [-122.1, 37.7],
                            [-122.1, 37.9],
                            [-122.3, 37.9],
                            [-122.3, 37.7],
                        ]
                    ],
                },
                "properties": {"name": "East", "pop": 250},
            },
        ],
    }


class TestLayerHandleReturnsAndChaining:
    """Every layer-creating method returns a str-compatible LayerHandle."""

    def test_layer_handle_is_str_subclass_and_json_serializable(self) -> None:
        m1 = MapLibreMap(controls={})
        m2 = MapLibreMap(controls={})
        h1 = m1.add_vector(_point_fc(), name="pts")
        h2 = m2.add_vector(_point_fc(), name="pts")

        assert isinstance(h1, LayerHandle)
        assert isinstance(h1, str)
        assert h1 == "pts"
        assert "pts" == h1
        assert h1 != h2  # different parent widgets
        assert h1.id == "pts"
        assert type(h1.id) is str
        assert json.dumps({"layer": h1, h1: True}) == '{"layer": "pts", "pts": true}'

        # copy / deepcopy preserve LayerHandle; pickle round-trips as layer ID string
        assert copy.copy(h1) == h1
        assert isinstance(copy.copy(h1), LayerHandle)
        assert copy.deepcopy(h1) == h1
        assert isinstance(copy.deepcopy(h1), LayerHandle)
        assert pickle.loads(pickle.dumps(h1)) == "pts"

    def test_layer_handle_chaining_helpers(self) -> None:
        m = MapLibreMap(controls={})
        h = m.add_vector(_point_fc(), name="cities")
        res = (
            h.set_opacity(0.6)
            .hide()
            .show()
            .add_tooltip(template="<b>{name}</b>", maxWidth="300px")
            .add_popup(properties=["name", "val"])
            .add_hover_effect(highlight_opacity=0.9)
            .update_data(_point_fc())
            .remove_tooltip()
            .remove_popup()
        )
        assert res is h
        methods = [c["method"] for c in m._js_calls]
        assert "addTooltip" in methods
        assert "addPopup" in methods
        assert "addHoverEffect" in methods
        assert "updateGeoJSONSource" in methods
        assert "removeTooltip" in methods
        assert "removePopup" in methods

    def test_maplibre_add_methods_return_handles(self) -> None:
        m = MapLibreMap(controls={})
        coords4 = [
            [-122.5, 37.9],
            [-122.3, 37.9],
            [-122.3, 37.7],
            [-122.5, 37.7],
        ]

        handles = [
            m.add_basemap("OpenStreetMap"),
            m.add_vector(_point_fc(), name="vec"),
            m.add_geojson(_point_fc(), name="gj"),
            m.add_marker(-122.4, 37.8, name="mk1"),
            m.add_markers([{"lng": -122.4, "lat": 37.8}], name="mks"),
            m.add_heatmap(_point_fc(), name="hm"),
            m.add_tile_layer(
                "https://tile.openstreetmap.org/{z}/{x}/{y}.png", name="xyz"
            ),
            m.add_stac_layer(url="https://example.com/item.json", layer_id="stac1"),
            m.add_cog_layer("https://example.com/dem.tif", name="cog1"),
            m.add_cog_wasm_layer("https://example.com/dem2.tif", name="cogw"),
            m.add_zarr_layer(
                "https://example.com/climate.zarr", variable="temp", name="z1"
            ),
            m.add_pmtiles_layer("https://example.com/data.pmtiles", layer_id="pm1"),
            m.add_flatgeobuf("https://example.com/data.fgb", name="fgb1"),
            m.add_layer("raw1", "circle", {"type": "geojson", "data": _point_fc()}),
            m.add_image_layer("https://example.com/img.png", coords4, name="img1"),
            m.add_cluster_layer(_point_fc(), name="cl1"),
            m.add_choropleth(
                _polygon_fc(), column="pop", k=2, legend=False, layer_id="ch1"
            ),
            m.add_3d_buildings(layer_id="bldg1"),
            m.add_gaussian_splat(
                "https://example.com/scene.splat", -122.4, 37.8, name="sp1"
            ),
            m.add_scatterplot_layer([{"coordinates": [-122.4, 37.8]}], name="deck1"),
            m.add_lidar_layer("https://example.com/cloud.copc.laz", name="lid1"),
            m.add_geoparquet("https://example.com/data.parquet", name="pq1"),
            m.query_sql("SELECT * FROM tbl", name="sql1"),
            m.add_overture_layer(theme="buildings", name="ov1"),
        ]
        for h in handles:
            assert isinstance(h, LayerHandle)
            assert isinstance(h, str)

        vid = m.add_video_layer(["https://example.com/v.mp4"], coords4, name="vid1")
        assert isinstance(vid, VideoLayerHandle)
        assert isinstance(vid, LayerHandle)
        vid.play().pause().seek(2.5)
        assert [c["method"] for c in m._js_calls[-3:]] == [
            "playVideo",
            "pauseVideo",
            "seekVideo",
        ]

        anim = m.animate_along_route(
            [[-122.4, 37.8], [-122.3, 37.7]], animation_id="anim1"
        )
        assert isinstance(anim, AnimationHandle)
        assert isinstance(anim, LayerHandle)
        anim.pause().resume().set_speed(2.0)
        assert [c["method"] for c in m._js_calls[-3:]] == [
            "pauseAnimation",
            "resumeAnimation",
            "setAnimationSpeed",
        ]
        anim.stop()
        assert m._js_calls[-1]["method"] == "stopAnimation"
        assert not anim.exists

        stream = m.add_stream_layer("stream1")
        assert isinstance(stream, StreamLayerHandle)
        assert stream == "stream1"
        assert str(stream) == "stream1"
        assert stream.count == 0
        stream.hide().show().set_opacity(0.5)
        assert stream.exists


class TestUnifiedRemoveLayer:
    """remove_layer() and LayerHandle.remove() dispatch by specialized layer type."""

    def test_remove_layer_dispatches_all_specialized_types(self) -> None:
        m = MapLibreMap(controls={})
        coords4 = [[-122.5, 37.9], [-122.3, 37.9], [-122.3, 37.7], [-122.5, 37.7]]

        cases = [
            (m.add_marker(-122.4, 37.8, name="mk"), "removeMarker"),
            (
                m.add_cog_layer("https://example.com/a.tif", name="cog"),
                "removeCOGLayer",
            ),
            (
                m.add_cog_wasm_layer("https://example.com/b.tif", name="cogw"),
                "removeCogWasmLayer",
            ),
            (
                m.add_zarr_layer("https://example.com/c.zarr", variable="t", name="zr"),
                "removeZarrLayer",
            ),
            (
                m.add_pmtiles_layer("https://example.com/d.pmtiles", layer_id="pm"),
                "removePMTilesLayer",
            ),
            (m.add_cluster_layer(_point_fc(), name="cl"), "removeClusterLayer"),
            (
                m.add_flatgeobuf("https://example.com/e.fgb", name="fgb"),
                "removeFlatGeobuf",
            ),
            (
                m.add_gaussian_splat(
                    "https://example.com/f.splat", -122.4, 37.8, name="sp"
                ),
                "removeGaussianSplat",
            ),
            (
                m.add_video_layer(["https://example.com/v.mp4"], coords4, name="vid"),
                "removeVideoLayer",
            ),
            (
                m.add_lidar_layer("https://example.com/g.copc.laz", name="lid"),
                "removeLidarLayer",
            ),
            (m.add_stream_layer("st"), "removeStreamLayer"),
            (
                m.animate_along_route(
                    [[-122.4, 37.8], [-122.3, 37.7]], animation_id="an"
                ),
                "stopAnimation",
            ),
            (
                m.add_scatterplot_layer([{"coordinates": [-122.4, 37.8]}], name="dk"),
                "removeDeckLayer",
            ),
            (m.add_vector(_point_fc(), name="vec"), "removeLayer"),
        ]

        m._pmtiles_styles["pm"] = [{"id": "sub"}]
        for handle, expected_js_method in cases:
            handle.remove()
            assert m._js_calls[-1]["method"] == expected_js_method
            assert not handle.exists
        assert "pm" not in m._pmtiles_styles


class TestLayerStateSyncAndZoom:
    """Mutators sync self._layers and stored bounds power LayerHandle.zoom_to()."""

    def test_mutators_sync_layer_metadata_and_geolibre_export(self) -> None:
        m = MapLibreMap(controls={})
        h = m.add_vector(_point_fc(), name="pts", fit_bounds=True)
        assert h.config is not None
        assert h.config["bounds"] == [-122.4, 37.7, -122.3, 37.8]

        h.set_visibility(False).set_opacity(0.35).set_paint("circle-color", "#ff0000")
        h.set_layout("line-cap", "round").set_filter([">=", ["get", "val"], 15])

        cfg = h.config
        assert cfg is not None
        assert cfg["visible"] is False
        assert cfg["opacity"] == pytest.approx(0.35)
        assert cfg["paint"]["circle-color"] == "#ff0000"
        assert cfg["layout"]["line-cap"] == "round"
        assert cfg["filter"] == [">=", ["get", "val"], 15]

        proj = m.to_geolibre_project("Sync Check")
        layer_entry = next(layer for layer in proj["layers"] if layer["id"] == "pts")
        assert layer_entry["visible"] is False
        assert layer_entry["opacity"] == pytest.approx(0.35)
        assert layer_entry["style"]["circle-color"] == "#ff0000"

        # Repeated identical mutator values do not re-trigger _layers traitlet sync
        sync_events: list[dict] = []
        m.observe(lambda change: sync_events.append(change), names=["_layers"])
        h.set_opacity(0.35)
        h.set_visibility(False)
        assert sync_events == []

        # set_layout("visibility", "visible") updates visible flag
        h.set_layout("visibility", "visible")
        assert h.config["visible"] is True

        # zoom_to uses stored bounds directly (fitBounds instead of zoomToLayer)
        h.zoom_to(padding=20, duration=500)
        assert m._js_calls[-1]["method"] == "fitBounds"
        assert m._js_calls[-1]["args"] == [[-122.4, 37.7, -122.3, 37.8]]

        # update_data updates stored bounds so zoom_to uses the new extent
        new_fc = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [-74.0, 40.7]},
                    "properties": {"name": "NYC"},
                },
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [-73.9, 40.8]},
                    "properties": {"name": "Queens"},
                },
            ],
        }
        h.update_data(new_fc)
        assert h.config["bounds"] == [-74.0, 40.7, -73.9, 40.8]
        h.zoom_to()
        assert m._js_calls[-1]["args"] == [[-74.0, 40.7, -73.9, 40.8]]


class TestTypingAndApiPaperCuts:
    """Typing exports, MapSpec disambiguation, fit_bounds normalization, popup/tooltip parity."""

    def test_typing_exports_and_mapspec_no_collision(self) -> None:
        import anymap_ts.typing as typing_mod

        assert MapSpec is ExploreMapSpec
        assert SerializedMapSpec is not MapSpec
        with pytest.warns(DeprecationWarning, match="SerializedMapSpec"):
            assert typing_mod.MapSpec is SerializedMapSpec
        for alias in (
            BackendName,
            ClassificationMethod,
            ColormapName,
            ControlPosition,
            LayerType,
            LegendItem,
            ProjectionType,
            ViewState,
        ):
            assert alias is not None

    def test_fit_bounds_normalizes_nested_and_flat_bounds(self) -> None:
        m = MapLibreMap(controls={})
        m.fit_bounds([[-122.5, 37.7], [-122.3, 37.9]], padding=30, duration=400)
        assert m._js_calls[-1]["method"] == "fitBounds"
        assert m._js_calls[-1]["args"] == [[-122.5, 37.7, -122.3, 37.9]]

        m.fit_bounds([-122.5, 37.7, -122.3, 37.9])
        assert m._js_calls[-1]["args"] == [[-122.5, 37.7, -122.3, 37.9]]

    def test_tooltip_kwargs_and_remove_popup(self) -> None:
        m = MapLibreMap(controls={})
        m.add_tooltip("cities", template="<b>{name}</b>", maxWidth="320px")
        assert m._js_calls[-1]["method"] == "addTooltip"
        assert m._js_calls[-1]["kwargs"]["maxWidth"] == "320px"

        m.add_popup("cities", properties=["name"])
        m.remove_popup("cities")
        assert m._js_calls[-1]["method"] == "removePopup"
        assert m._js_calls[-1]["kwargs"] == {"layerId": "cities"}

    def test_layer_handle_popup_safe_on_non_gl_widgets(self) -> None:
        lf = LeafletMap(controls={})
        lf.layer("pts").add_popup(properties=["name"]).remove_popup()
        assert lf._js_calls[-2]["method"] == "addPopup"
        assert lf._js_calls[-1]["method"] == "removePopup"

        ol = OpenLayersMap(controls={})
        ol.layer("pts").add_popup(template="<b>{name}</b>").remove_popup()
        assert ol._js_calls[-2]["method"] == "addPopup"
        assert ol._js_calls[-1]["method"] == "removePopup"
