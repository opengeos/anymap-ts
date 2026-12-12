"""Tests for Phase 2 core features: compaction, LayerHandle, async RPC, project spec, protocols."""

from __future__ import annotations

import asyncio
import json

import pytest

from anymap_ts import (
    LeafletMap,
    MapLibreMap,
    MapWidget,
)
from anymap_ts.handles import LayerHandle
from anymap_ts.protocols import (
    BACKEND_CAPABILITIES,
    MapProtocol,
    get_backend_capabilities,
    recommend_backend,
)


class TestReplayCompaction:
    """Tests for _js_calls compaction."""

    def test_remove_layer_prunes_prior_add_and_setters(self) -> None:
        m = MapLibreMap(controls={}, auto_compact=True)
        m.add_geojson(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [0, 0]},
                        "properties": {"name": "a"},
                    }
                ],
            },
            name="temp-layer",
        )
        m.set_opacity("temp-layer", 0.5)
        m.set_visibility("temp-layer", False)
        assert any(c["method"] == "addGeoJSON" for c in m._js_calls)

        m.remove_layer("temp-layer")
        methods = [c["method"] for c in m._js_calls]
        assert "addGeoJSON" not in methods
        assert "setOpacity" not in methods
        assert "setVisibility" not in methods
        assert methods[-1] == "removeLayer"

    def test_coalesces_repeated_setters(self) -> None:
        m = MapLibreMap(controls={})
        m.set_opacity("cities", 0.2)
        m.set_opacity("cities", 0.6)
        m.set_opacity("cities", 0.9)
        pruned = m.compact_js_calls()
        assert pruned == 2
        opacity_calls = [c for c in m._js_calls if c["method"] == "setOpacity"]
        assert len(opacity_calls) == 1
        assert opacity_calls[0]["args"] == ["cities", 0.9]

    def test_coalesces_paint_property_per_property_name(self) -> None:
        m = MapLibreMap(controls={}, auto_compact=True)
        m.set_paint_property("cities", "circle-color", "#111")
        m.set_paint_property("cities", "circle-radius", 5)
        m.set_paint_property("cities", "circle-color", "#222")
        paint_calls = [c for c in m._js_calls if c["method"] == "setPaintProperty"]
        assert len(paint_calls) == 2
        assert paint_calls[0]["args"] == ["cities", "circle-radius", 5]
        assert paint_calls[1]["args"] == ["cities", "circle-color", "#222"]


class TestLayerHandle:
    """Tests for fluent LayerHandle API."""

    def test_fluent_chaining_and_string_equality(self) -> None:
        m = MapLibreMap(controls={})
        m.add_geojson(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [-122.4, 37.8]},
                        "properties": {},
                    }
                ],
            },
            name="pts",
        )
        handle = m.layer("pts")
        assert isinstance(handle, LayerHandle)
        assert handle == "pts"
        assert str(handle) == "pts"
        assert handle.exists is True
        assert "pts" in m.layers

        returned = handle.set_opacity(0.4).hide().show().set_paint("circle-radius", 8)
        assert returned is handle
        assert m._js_calls[-1]["method"] == "setPaintProperty"

        handle.remove()
        assert handle.exists is False


class TestReactiveBrushingAndAsyncRpc:
    """Tests for reactive brushing traits and async RPC."""

    def test_brushing_callbacks(self) -> None:
        m = MapLibreMap(controls={})
        hovered: list[dict] = []
        selected: list[list] = []
        m.on_hover(hovered.append)
        m.on_select(selected.append)

        m.hovered_feature = {"id": 1, "properties": {"name": "SF"}}
        m.set_selected_features([{"id": 1}, {"id": 2}])
        assert hovered[-1]["id"] == 1
        assert len(selected[-1]) == 2

    def test_async_rpc_roundtrip(self) -> None:
        m = MapLibreMap(controls={})

        sent: list[dict] = []

        def fake_send(content, buffers=None):
            sent.append(content)
            if content.get("type") == "js_rpc":
                m._on_custom_msg(
                    m,
                    {
                        "type": "js_rpc_response",
                        "request_id": content["request_id"],
                        "result": [{"id": 42, "properties": {"city": "NYC"}}],
                        "error": None,
                    },
                )

        m.send = fake_send  # type: ignore[method-assign]
        res = asyncio.run(m.query_rendered_features_async(layers=["cities"]))
        assert len(res) == 1
        assert res[0]["id"] == 42
        assert sent[-1]["method"] == "rpcQueryRenderedFeatures"

    def test_binary_call_replay_buffers(self) -> None:
        m = MapLibreMap(controls={})
        captured: list[tuple] = []

        def fake_send(content, buffers=None):
            captured.append((content, buffers))

        m.send = fake_send  # type: ignore[method-assign]
        payload = b"\x01\x02\x03\x04"
        m.call_js_method_binary("addGeoArrowLayer", [payload], id="arrow-1")
        assert captured[-1][1] == [payload]

        # Simulate view requesting replay
        captured.clear()
        m._on_custom_msg(m, {"type": "request_replay", "after_id": 0})
        assert any(buf == [payload] for _, buf in captured)


class TestProjectSpecSerialization:
    """Tests for to_dict / from_dict / save / load / to_geolibre_project."""

    def test_roundtrip_json_and_backend_resolution(self, tmp_path) -> None:
        m = LeafletMap(center=(-122.4, 37.8), zoom=11, height="500px")
        m.add_marker(-122.4, 37.8, popup="SF")

        out = tmp_path / "project.json"
        m.save(out)
        data = json.loads(out.read_text(encoding="utf-8"))
        assert data["schema_version"] == "1.0"
        assert data["backend"] == "leaflet"

        restored = MapWidget.load(out)
        assert isinstance(restored, LeafletMap)
        assert restored.center == [-122.4, 37.8]
        assert restored.zoom == 11.0
        assert any(c["method"] == "addMarker" for c in restored._js_calls)

    def test_to_geolibre_project(self) -> None:
        m = MapLibreMap(center=(-122.4, 37.8), zoom=9, controls={})
        m.add_geojson(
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
            name="cities",
        )
        proj = m.to_geolibre_project("My Project")
        assert proj["name"] == "My Project"
        assert proj["view"]["center"] == [-122.4, 37.8]
        assert len(proj["layers"]) >= 1

    def test_to_dict_and_save_redact_secrets(self, tmp_path) -> None:
        m = MapLibreMap(controls={})
        m.call_js_method(
            "addGoogle3DTiles",
            url="https://tile.googleapis.com/v1/3dtiles/root.json?key=SECRET_GMAPS_KEY",
            apiKeys={"mapbox": "pk.secret_token"},
            apiKey="raw_api_key_secret",
            cesium_token="cesium_secret_tok",
            nested_list=[{"googleApiKey": "nested_google_secret"}],
            earthEngine={"accessToken": "ya29.secret_ee_token", "tokenType": "Bearer"},
        )
        spec = m.to_dict()
        dumped = json.dumps(spec)
        assert "SECRET_GMAPS_KEY" not in dumped
        assert "pk.secret_token" not in dumped
        assert "raw_api_key_secret" not in dumped
        assert "cesium_secret_tok" not in dumped
        assert "nested_google_secret" not in dumped
        assert "ya29.secret_ee_token" not in dumped
        assert "REDACTED" in dumped

        out = tmp_path / "redacted.json"
        m.save(out)
        saved_text = out.read_text(encoding="utf-8")
        assert "SECRET_GMAPS_KEY" not in saved_text
        assert "pk.secret_token" not in saved_text
        assert "ya29.secret_ee_token" not in saved_text

    def test_from_dict_refuses_load_plugin_by_default_and_redacts_style_url(
        self,
    ) -> None:
        m = MapLibreMap(
            style="https://api.maptiler.com/maps/streets/style.json?key=SECRET_STYLE_KEY",
            controls={},
        )
        spec = m.to_dict()
        assert "SECRET_STYLE_KEY" not in json.dumps(spec)

        unsafe_spec = {
            "schema_version": "1.0",
            "backend": "maplibre",
            "center": [0, 0],
            "zoom": 0,
            "js_calls": [
                {
                    "id": 1,
                    "method": "loadPlugin",
                    "args": [],
                    "kwargs": {"js_code": "alert(1)"},
                }
            ],
        }
        with pytest.raises(ValueError, match="allow_plugins=True"):
            MapWidget.from_dict(unsafe_spec)

        trusted = MapWidget.from_dict(unsafe_spec, allow_plugins=True)
        assert trusted.zoom == 0.0
        assert any(c["method"] == "loadPlugin" for c in trusted._js_calls)


class TestProtocolsAndCapabilities:
    """Tests for MapProtocol and backend capability matrix."""

    def test_protocol_and_recommendations(self) -> None:
        m = MapLibreMap(controls={})
        assert isinstance(m, MapProtocol)
        assert "maplibre" in BACKEND_CAPABILITIES
        caps = get_backend_capabilities("maplibre")
        assert caps["geoarrow_binary"] is True
        matches = recommend_backend(["cog_raster", "globe_3d"])
        assert "maplibre" in matches
        with pytest.raises(ValueError, match="Unknown backend"):
            get_backend_capabilities("nonexistent")
