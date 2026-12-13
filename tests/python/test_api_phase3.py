"""Tests for Phase 3 Python API improvements: bound accessor namespaces (issue #241)."""

from __future__ import annotations

import asyncio
import inspect
import json
from pathlib import Path
from typing import Any

import pytest

from anymap_ts import (
    AnimationHandle,
    AnimationNamespace,
    ControlGridOptions,
    ControlsNamespace,
    DeckNamespace,
    DrawNamespace,
    GeoPhotoControlHandle,
    LayerHandle,
    LidarNamespace,
    MapLibreMap,
)

SAMPLE_POINTS = [
    {"coordinates": [-122.4, 37.8], "name": "SF", "value": 10},
    {"coordinates": [-74.0, 40.7], "name": "NYC", "value": 20},
]

SAMPLE_GEOJSON: dict[str, Any] = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [-122.4, 37.8]},
            "properties": {"name": "SF", "value": 10},
        },
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [-74.0, 40.7]},
            "properties": {"name": "NYC", "value": 20},
        },
    ],
}


def _find_calls(m: MapLibreMap, method: str) -> list[dict[str, Any]]:
    return [c for c in m._js_calls if c["method"] == method]


class TestNamespaceLifecycleAndCaching:
    """Namespaces are lazily cached, non-trait-polluting, and constructor-safe."""

    def test_namespaces_are_cached_and_typed(self) -> None:
        m = MapLibreMap(controls={"navigation": True})

        assert isinstance(m.deck, DeckNamespace)
        assert isinstance(m.controls, ControlsNamespace)
        assert isinstance(m.draw, DrawNamespace)
        assert isinstance(m.lidar, LidarNamespace)
        assert isinstance(m.animation, AnimationNamespace)
        assert isinstance(m.geophoto, GeoPhotoControlHandle)

        # Cached identity on repeated access
        assert m.deck is m.deck
        assert m.controls is m.controls
        assert m.draw is m.draw
        assert m.lidar is m.lidar
        assert m.animation is m.animation
        assert m.geophoto is m.geophoto

        # Does not pollute traitlets or serialized map dict
        for attr in ("deck", "controls", "draw", "lidar", "animation", "geophoto"):
            assert attr not in m.traits()
        assert "navigation" in m.controls
        assert repr(m.deck).startswith("DeckNamespace(")
        assert repr(m.controls).startswith("ControlsNamespace(")
        assert repr(m.draw).startswith("DrawNamespace(")
        assert repr(m.lidar).startswith("LidarNamespace(")
        assert repr(m.animation).startswith("AnimationNamespace(")
        assert repr(m.geophoto).startswith("GeoPhotoControlHandle(")


class TestDeckNamespace:
    """Bound m.deck.* accessor disambiguates deck.gl layers from native MapLibre layers."""

    def test_disambiguates_geojson_and_heatmap_from_native(self) -> None:
        m = MapLibreMap(controls={})

        native_gj = m.add_geojson(SAMPLE_GEOJSON, name="native-gj")
        deck_gj = m.deck.add_geojson(SAMPLE_GEOJSON, name="deck-gj")
        native_hm = m.add_heatmap(SAMPLE_GEOJSON, name="native-hm")
        deck_hm = m.deck.add_heatmap(SAMPLE_POINTS, name="deck-hm")

        assert isinstance(native_gj, LayerHandle)
        assert isinstance(deck_gj, LayerHandle)
        assert isinstance(native_hm, LayerHandle)
        assert isinstance(deck_hm, LayerHandle)

        # Native MapLibre methods emit addGeoJSON; deck.gl emits deck-specific methods
        assert len(_find_calls(m, "addGeoJSON")) == 2
        assert len(_find_calls(m, "addGeoJsonLayer")) == 1
        assert len(_find_calls(m, "addHeatmapLayer")) == 1

        # m.deck.layers returns only deck.gl layers, not native MapLibre layers
        deck_ids = [str(h) for h in m.deck.layers]
        assert deck_ids == ["deck-gj", "deck-hm"]

    def test_all_deck_layer_wrappers_and_type_aware_remove(self) -> None:
        m = MapLibreMap(controls={})

        h_scatter = m.deck.add_scatterplot(SAMPLE_POINTS, name="sc1")
        h_arc = m.deck.add_arc(
            [{"source": [-122.4, 37.8], "target": [-74.0, 40.7]}], name="arc1"
        )
        h_pc = m.deck.add_point_cloud([{"position": [-122.4, 37.8, 10]}], name="pc1")
        h_hex = m.deck.add_hexagon(SAMPLE_POINTS, name="hex1")
        h_grid = m.deck.add_grid(SAMPLE_POINTS, name="grid1")
        h_gc = m.deck.add_grid_cell(SAMPLE_POINTS, name="gc1")
        h_col = m.deck.add_column(SAMPLE_POINTS, name="col1")
        h_path = m.deck.add_path(
            [{"path": [[-122.4, 37.8], [-74.0, 40.7]]}], name="path1"
        )
        h_poly = m.deck.add_polygon(
            [{"polygon": [[0, 0], [1, 0], [1, 1], [0, 0]]}], name="poly1"
        )
        h_spoly = m.deck.add_solid_polygon(
            [{"polygon": [[0, 0], [1, 0], [1, 1], [0, 0]]}], name="spoly1"
        )
        h_line = m.deck.add_line(
            [{"source": [-122.4, 37.8], "target": [-74.0, 40.7]}], name="line1"
        )
        h_icon = m.deck.add_icon(SAMPLE_POINTS, name="icon1")
        h_text = m.deck.add_text(SAMPLE_POINTS, name="text1")
        h_contour = m.deck.add_contour(SAMPLE_POINTS, name="contour1")
        h_sg = m.deck.add_screen_grid(SAMPLE_POINTS, name="sg1")
        h_trips = m.deck.add_trips(
            [{"path": [[-122.4, 37.8], [-74.0, 40.7]], "timestamps": [0, 10]}],
            name="trips1",
        )
        h_bmp = m.deck.add_bitmap(
            "https://example.com/img.png",
            bounds=[-122.5, 37.7, -122.3, 37.9],
            name="bmp1",
        )
        h_generic = m.deck.add_layer("ScatterplotLayer", SAMPLE_POINTS, name="gen1")

        handles = [
            h_scatter,
            h_arc,
            h_pc,
            h_hex,
            h_grid,
            h_gc,
            h_col,
            h_path,
            h_poly,
            h_spoly,
            h_line,
            h_icon,
            h_text,
            h_contour,
            h_sg,
            h_trips,
            h_bmp,
            h_generic,
        ]
        assert all(isinstance(h, LayerHandle) for h in handles)
        assert len(m.deck.layers) == len(handles)

        # Removal dispatches removeDeckLayer and cleans up _layers
        m.deck.remove(h_arc)
        assert _find_calls(m, "removeDeckLayer")[-1]["args"] == ["arc1"]
        assert "arc1" not in m._layers

        m.deck.remove(h_pc)
        assert _find_calls(m, "removeDeckLayer")[-1]["args"] == ["pc1"]
        assert "pc1" not in m._layers

        m.deck.remove(h_scatter)
        assert _find_calls(m, "removeDeckLayer")[-1]["args"] == ["sc1"]
        assert "sc1" not in m._layers

        # Unknown deck ID still forwards cleanly to removeDeckLayer
        m.deck.remove("external-deck-id")
        assert _find_calls(m, "removeDeckLayer")[-1]["args"] == ["external-deck-id"]

        with pytest.raises(ValueError, match="non-empty"):
            m.deck.remove("")

    def test_namespace_signatures_are_introspectable(self) -> None:
        m = MapLibreMap(controls={})
        scatter_params = inspect.signature(m.deck.add_scatterplot).parameters
        assert {"data", "name", "radius_scale", "opacity"}.issubset(scatter_params)

        hex_params = inspect.signature(m.deck.add_hexagon).parameters
        assert {"data", "name", "radius", "extruded"}.issubset(hex_params)

        legend_params = inspect.signature(m.controls.add_legend).parameters
        assert {"title", "labels", "colors", "name"}.issubset(legend_params)

        route_params = inspect.signature(m.animation.along_route).parameters
        assert {"route", "duration", "loop", "animation_id"}.issubset(route_params)


class TestControlsNamespaceAndGeoPhotoHandle:
    """Bound m.controls.* accessor and GeoPhotoControlHandle."""

    def test_core_legend_colorbar_and_ui_controls(self) -> None:
        m = MapLibreMap(controls={})
        assert len(m.controls) == 0
        assert bool(m.controls) is True

        m.controls.add("navigation", position="top-right")
        assert "navigation" in m.controls
        assert m.controls.names == ["navigation"]
        assert list(m.controls) == ["navigation"]
        assert "navigation" in m.controls.active

        m.controls.add_layer_control(collapsed=True)
        m.controls.add_grid(options=ControlGridOptions(exclude=["minimap"], rows=2))
        assert _find_calls(m, "addControlGrid")[-1]["kwargs"]["rows"] == 2

        m.controls.add_legend(
            title="Legend",
            labels=["Low", "High"],
            colors=["#00f", "#f00"],
            name="leg1",
        )
        m.controls.update_legend("leg1", title="Updated Legend")
        m.controls.remove_legend("leg1")

        m.controls.add_colorbar(colormap="viridis", vmin=0, vmax=100, name="cb1")
        m.controls.update_colorbar("cb1", vmin=10, vmax=90)
        m.controls.remove_colorbar("cb1")

        m.controls.add_search()
        m.controls.remove_search()
        m.controls.add_measure()
        m.controls.remove_measure()
        m.controls.add_print()
        m.controls.remove_print()
        m.controls.add_coordinates()
        m.controls.remove_coordinates()
        m.controls.add_style_switcher({"Dark": "https://example.com/dark.json"})
        m.controls.remove_style_switcher()
        m.controls.add_opacity_slider("layer-a")
        m.controls.remove_opacity_slider("layer-a")
        m.controls.add_time_slider(
            "layer-a", property="year", min_value=2000, max_value=2025
        )
        m.controls.remove_time_slider()
        m.controls.add_split_map("left-layer", "right-layer")
        m.controls.remove_split_map()
        m.controls.add_swipe_map("left-layer", "right-layer")
        m.controls.remove_swipe_map()

        m.controls.add_cog()
        m.controls.add_zarr()
        m.controls.add_pmtiles()
        m.controls.add_vector()

        m.controls.add_geoagent(use_env_keys=False)
        assert isinstance(m.controls.geoagent_state, dict)
        m.controls.set_geoagent_state(collapsed=False)
        m.controls.remove_geoagent()

        m.controls.add_attribute_table(SAMPLE_GEOJSON, name="tbl-a")
        m.controls.remove_attribute_table()
        m.controls.add_sql_console()
        m.controls.remove_sql_console()
        m.controls.add_stac_search()
        m.controls.remove_stac_search()
        m.controls.add_zarr_scrubber("zarr-a", dimensions={"time": ["2020", "2021"]})
        m.controls.remove_zarr_scrubber()

        m.controls.remove("navigation")
        assert "navigation" not in m.controls

    def test_geophoto_control_handle_chaining(self) -> None:
        m = MapLibreMap(controls={})
        assert m.geophoto.exists is False
        with pytest.raises(RuntimeError, match="not registered"):
            m.geophoto.load_zip("https://example.com/photos.zip")
        with pytest.raises(RuntimeError, match="not registered"):
            m.geophoto.play()

        gp = m.controls.add_geophoto(position="top-left", collapsed=False)
        assert isinstance(gp, GeoPhotoControlHandle)
        assert gp is m.geophoto
        assert gp.widget is m
        assert gp.exists is True

        (
            gp.load_zip("https://example.com/photos.zip")
            .load_urls(
                "https://example.com/traj.geojson",
                trajectory_json_url="https://example.com/traj.json",
            )
            .select_camera(3)
            .next_camera()
            .prev_camera()
            .play()
            .stop()
            .clear()
        )
        assert (
            _find_calls(m, "loadGeoPhotoZip")[-1]["kwargs"]["url"]
            == "https://example.com/photos.zip"
        )
        assert _find_calls(m, "geoPhotoSelectCamera")[-1]["kwargs"]["index"] == 3
        assert len(_find_calls(m, "geoPhotoNextCamera")) == 1
        assert len(_find_calls(m, "geoPhotoPrevCamera")) == 1
        assert len(_find_calls(m, "geoPhotoPlay")) == 1
        assert len(_find_calls(m, "geoPhotoStop")) == 1
        assert len(_find_calls(m, "geoPhotoClearData")) == 1

        gp.remove()
        assert gp.exists is False
        assert len(_find_calls(m, "removeGeoPhotoControl")) == 1

        # Flat method also returns the same GeoPhotoControlHandle
        gp2 = m.add_geophoto_control()
        assert isinstance(gp2, GeoPhotoControlHandle)
        assert gp2.exists is True


class TestDrawLidarAnimationNamespaces:
    """Bound m.draw.*, m.lidar.*, and m.animation.* accessors."""

    def test_draw_namespace_sync_and_async(self, tmp_path: Path) -> None:
        m = MapLibreMap(controls={})
        m.draw.enable(position="top-left")
        assert "draw-control" in m.controls

        m.draw.load(SAMPLE_GEOJSON)
        assert len(m.draw.data["features"]) == 2

        pytest.importorskip("geopandas")
        out_path = tmp_path / "drawn.geojson"
        m.draw.save(out_path)
        assert out_path.exists()
        saved = json.loads(out_path.read_text(encoding="utf-8"))
        assert saved["type"] == "FeatureCollection"
        assert len(saved["features"]) == 2

        async def fake_rpc(
            method: str, *args: Any, timeout: float = 10.0, **kwargs: Any
        ) -> Any:
            assert method == "rpcGetDrawData"
            return SAMPLE_GEOJSON

        m._call_js_rpc_async = fake_rpc  # type: ignore[method-assign]
        fresh = asyncio.run(m.draw.get_data_async())
        assert len(fresh["features"]) == 2

        m.draw.clear()
        assert m.draw.data["features"] == []

    def test_lidar_namespace(self) -> None:
        m = MapLibreMap(controls={})
        m.lidar.add_control(position="top-right")
        h = m.lidar.add("https://example.com/cloud.copc.laz", name="cloud1")
        assert isinstance(h, LayerHandle)
        assert h == "cloud1"
        assert "layers=1" in repr(m.lidar)

        m.lidar.set_color_scheme("elevation")
        m.lidar.set_point_size(3.0)
        m.lidar.set_opacity(0.8)
        assert (
            _find_calls(m, "setLidarColorScheme")[-1]["kwargs"]["colorScheme"]
            == "elevation"
        )
        assert _find_calls(m, "setLidarPointSize")[-1]["kwargs"]["pointSize"] == 3.0
        assert _find_calls(m, "setLidarOpacity")[-1]["kwargs"]["opacity"] == 0.8

        m.lidar.remove(h)
        assert "cloud1" not in m._layers
        assert len(_find_calls(m, "removeLidarLayer")) == 1

    def test_animation_namespace(self) -> None:
        m = MapLibreMap(controls={})
        route = [[-122.4, 37.8], [-122.3, 37.9]]
        anim = m.animation.along_route(route, animation_id="trip1", duration=5000)
        assert isinstance(anim, AnimationHandle)
        assert anim == "trip1"

        m.animation.pause(anim)
        m.animation.resume(anim)
        m.animation.set_speed(anim, 2.5)
        m.animation.stop(anim)

        assert _find_calls(m, "pauseAnimation")[-1]["args"] == ["trip1"]
        assert _find_calls(m, "resumeAnimation")[-1]["args"] == ["trip1"]
        assert _find_calls(m, "setAnimationSpeed")[-1]["args"] == ["trip1", 2.5]
        assert _find_calls(m, "stopAnimation")[-1]["args"] == ["trip1"]
