"""Regression tests for Issue #196 (sync protocol, state ownership, lifecycle, exports)."""

from __future__ import annotations

import json
import time

import pandas as pd
import pytest

from anymap_ts import (
    CesiumMap,
    DeckGLMap,
    KeplerGLMap,
    LeafletMap,
    MapboxMap,
    MapLibreMap,
    OpenLayersMap,
    PotreeViewer,
)


class TestSyncProtocolAndState:
    """Verify O(1) custom-message transport, JSON validation, and secret isolation."""

    def test_js_calls_is_not_synced_and_sends_single_call_messages(self):
        m = MapLibreMap(controls={})
        sent = []
        m.send = lambda msg, buffers=None: sent.append(msg)

        assert "_js_calls" not in m.get_state()

        m.call_js_method("setOpacity", "layer-a", 0.5)
        m.call_js_method("setVisibility", "layer-a", False)

        assert len(sent) == 2
        assert sent[0]["type"] == "js_call"
        assert sent[0]["call"]["method"] == "setOpacity"
        assert sent[1]["type"] == "js_call"
        assert sent[1]["call"]["method"] == "setVisibility"
        assert len(m._js_calls) == 2

    def test_large_vector_followed_by_many_small_calls_is_fast_and_o1(self):
        m = MapLibreMap(controls={})
        sent_sizes = []
        m.send = lambda msg, buffers=None: sent_sizes.append(len(json.dumps(msg)))

        fc = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [i * 0.001, 0.0]},
                    "properties": {"i": i},
                }
                for i in range(5000)
            ],
        }
        m.add_vector(fc, name="big-pts")
        t0 = time.perf_counter()
        for idx in range(200):
            m.set_opacity("big-pts", (idx % 10) / 10.0)
        elapsed = time.perf_counter() - t0

        # Subsequent small calls must NOT re-serialize the large vector payload.
        assert sent_sizes[0] > 100_000
        assert max(sent_sizes[1:]) < 500
        assert elapsed < 1.0

    def test_request_replay_sends_only_missed_calls(self):
        m = MapLibreMap(controls={})
        sent = []
        m.send = lambda msg, buffers=None: sent.append(msg)

        m.call_js_method("m1")
        m.call_js_method("m2")
        m.call_js_method("m3")
        sent.clear()

        m._handle_custom_msg({"type": "request_replay", "after_id": 1}, [])

        assert len(sent) == 1
        assert sent[0]["type"] == "js_calls_replay"
        assert [c["method"] for c in sent[0]["calls"]] == ["m2", "m3"]

    def test_non_json_value_raises_without_poisoning_widget(self):
        m = MapLibreMap(controls={})
        m.call_js_method("goodBefore", value=1)

        with pytest.raises(TypeError):
            m.call_js_method("badCall", bad=object())

        # Counter and replay log are unaffected, and later calls still work.
        assert len(m._js_calls) == 1
        m.call_js_method("goodAfter", value=2)
        assert [c["method"] for c in m._js_calls] == ["goodBefore", "goodAfter"]
        assert [c["id"] for c in m._js_calls] == [1, 2]

    def test_keplergl_dataframe_timestamps_and_nan_are_json_serializable(self):
        df = pd.DataFrame(
            {
                "lat": [37.7, 37.8],
                "lng": [-122.4, -122.5],
                "ts": [pd.Timestamp("2025-01-01 12:00:00"), pd.NaT],
                "val": [1.5, float("nan")],
            }
        )
        m = KeplerGLMap()
        m.add_data(df, name="events")

        rows = m.datasets["events"]["data"]["rows"]
        assert rows[0][2] == "2025-01-01T12:00:00"
        assert rows[1][2] is None
        assert rows[1][3] is None
        # Entire call log must serialize cleanly
        json.dumps(m._js_calls)

    def test_geoagent_secrets_stay_out_of_saved_notebook_widget_state(
        self, monkeypatch
    ):
        monkeypatch.setenv("OPENAI_API_KEY", "sk-env-secret")
        sent = []
        m = MapLibreMap(controls={})
        m.send = lambda msg, buffers=None: sent.append(msg)

        m.add_geoagent_control(
            api_keys={"anthropic": "sk-explicit-secret"},
            earth_engine={"accessToken": "ya29.ee-secret", "projectId": "proj-1"},
        )

        # Saved notebook widget state (get_state) must contain zero secrets.
        state_json = json.dumps(m.get_state())
        for secret in ("sk-env-secret", "sk-explicit-secret", "ya29.ee-secret"):
            assert secret not in state_json
        assert m._controls["geoagent-control"]["earthEngine"] == {"projectId": "proj-1"}
        assert "apiKeys" not in m._controls["geoagent-control"]

        # Live widget still receives credentials over the non-persisted custom message.
        live = [s["call"] for s in sent if s.get("type") == "js_call"][-1]
        assert live["method"] == "addGeoAgentControl"
        assert live["kwargs"]["apiKeys"]["openai-chat"] == "sk-env-secret"
        assert live["kwargs"]["apiKeys"]["anthropic"] == "sk-explicit-secret"
        assert live["kwargs"]["earthEngine"]["accessToken"] == "ya29.ee-secret"


class TestLayerLifecycle:
    """Verify monotonic IDs, source cleanup, and draw data preservation."""

    def test_maplibre_auto_ids_never_collide_after_removal(self):
        pt = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [0, 0]},
                    "properties": {},
                }
            ],
        }
        m = MapLibreMap(controls={})
        m.add_vector(pt)
        m.add_vector(pt)
        ids_before = list(m._layers.keys())
        assert len(ids_before) == 2

        m.remove_layer(ids_before[0])
        m.add_vector(pt)

        ids_after = list(m._layers.keys())
        assert len(ids_after) == 2
        assert len(set(ids_after)) == 2
        assert ids_after[-1] not in ids_before

    def test_openlayers_unnamed_markers_get_distinct_ids(self):
        m = OpenLayersMap()
        m.add_marker(-122.4, 37.8)
        m.add_marker(-122.5, 37.9)

        marker_calls = [c for c in m._js_calls if c["method"] == "addMarker"]
        assert len(marker_calls) == 2
        assert marker_calls[0]["kwargs"]["id"] != marker_calls[1]["kwargs"]["id"]

    def test_other_backends_auto_ids_are_monotonic(self):
        pt = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [0, 0]},
                    "properties": {},
                }
            ],
        }
        for cls in (MapboxMap, LeafletMap, OpenLayersMap):
            m = cls()
            m.add_vector(pt)
            m.add_vector(pt)
            first = next(iter(m._layers))
            second = list(m._layers)[1]
            m.remove_layer(first)
            m.add_vector(pt)
            third = list(m._layers)[-1]
            assert third not in (first, second)

        c = CesiumMap()
        c.add_geojson(pt)
        c.add_geojson(pt)
        c_first = next(iter(c._layers))
        c.remove_data_source(c_first)
        c.add_geojson(pt)
        assert len(c._layers) == 2

        d = DeckGLMap(controls={})
        d.add_scatterplot_layer(data=[{"coordinates": [0, 0]}])
        d.add_scatterplot_layer(data=[{"coordinates": [1, 1]}])
        d_first = next(iter(d._deck_layers))
        d.remove_deck_layer(d_first)
        d.add_scatterplot_layer(data=[{"coordinates": [2, 2]}])
        assert len(d._deck_layers) == 2

        p = PotreeViewer()
        p.load_point_cloud("https://example.com/a/cloud.js")
        p.load_point_cloud("https://example.com/b/cloud.js")
        p_first = next(iter(p.point_clouds))
        p.remove_point_cloud(p_first)
        p.load_point_cloud("https://example.com/c/cloud.js")
        assert len(p.point_clouds) == 2

    def test_remove_layer_cleans_unused_source_and_keeps_shared_source(self):
        for cls in (MapLibreMap, MapboxMap):
            m = cls(controls={}) if cls is MapLibreMap else cls()
            src = {
                "type": "geojson",
                "data": {"type": "FeatureCollection", "features": []},
            }
            m.add_layer("layer-a", "circle", source=src)
            assert "layer-a-source" in m._sources

            # Add second layer sharing the same source
            m.add_layer("layer-b", "line", source="layer-a-source")
            m.remove_layer("layer-a")
            assert "layer-a-source" in m._sources  # still referenced by layer-b

            m.remove_layer("layer-b")
            assert "layer-a-source" not in m._sources  # now unused -> removed

    def test_get_draw_data_is_ephemeral_and_does_not_enter_replay_log(self):
        m = MapLibreMap(controls={})
        fc = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [1, 2]},
                    "properties": {},
                }
            ],
        }
        m.add_draw_control()
        m.load_draw_data(fc)
        sent = []
        m.send = lambda msg, buffers=None: sent.append(msg)

        result = m.get_draw_data()

        assert result == fc
        methods_in_replay = [c["method"] for c in m._js_calls]
        assert "getDrawData" not in methods_in_replay
        assert "loadDrawData" not in methods_in_replay
        assert any(s.get("call", {}).get("method") == "getDrawData" for s in sent)

    def test_add_draw_control_forwards_extra_geo_editor_options(self):
        m = MapLibreMap(controls={})
        m.add_draw_control(enableToolShortcuts=False, showHelpButton=False)

        call = next(c for c in m._js_calls if c["method"] == "addDrawControl")
        for config in (call["kwargs"], m._controls["draw-control"]):
            assert config["enableToolShortcuts"] is False
            assert config["showHelpButton"] is False
