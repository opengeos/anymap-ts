"""Tests for KeplerGLMap widget."""

import json
import os
from unittest.mock import patch

import pytest

from anymap_ts.keplergl import KeplerGLMap


class TestKeplerGLInit:
    """Tests for KeplerGLMap initialization."""

    def test_default_init(self):
        m = KeplerGLMap()
        assert m.center == [-122.4, 37.8]
        assert m.zoom == 10.0
        assert m.width == "100%"
        assert m.height == "600px"
        assert m.config == {}
        assert m.datasets == {}
        assert m.read_only is False
        assert m.show_data_table is True

    def test_custom_init(self):
        m = KeplerGLMap(
            center=(10, 20),
            zoom=5.0,
            read_only=True,
            show_data_table=False,
        )
        assert m.center == [10, 20]
        assert m.zoom == 5.0
        assert m.read_only is True
        assert m.show_data_table is False

    def test_mapbox_token_from_env(self):
        with patch.dict(os.environ, {"MAPBOX_TOKEN": "pk.test"}):
            m = KeplerGLMap()
            assert m.mapbox_token == "pk.test"

    def test_mapbox_token_explicit(self):
        m = KeplerGLMap(mapbox_token="pk.explicit")
        assert m.mapbox_token == "pk.explicit"

    def test_custom_config(self):
        cfg = {"visState": {"layers": []}}
        m = KeplerGLMap(config=cfg)
        assert m.config == cfg


class TestKeplerGLData:
    """Tests for data management methods."""

    def test_add_data_dict(self):
        m = KeplerGLMap()
        geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [-122.4, 37.8]},
                    "properties": {"name": "SF"},
                }
            ],
        }
        m.add_data(geojson, name="cities")
        assert "cities" in m.datasets
        assert m.datasets["cities"]["info"]["id"] == "cities"

    def test_add_data_auto_name(self):
        m = KeplerGLMap()
        m.add_data({"type": "FeatureCollection", "features": []})
        assert len(m.datasets) == 1

    def test_remove_data(self):
        m = KeplerGLMap()
        m.add_data({"type": "FeatureCollection", "features": []}, name="rm-data")
        m.remove_data("rm-data")
        assert "rm-data" not in m.datasets

    def test_remove_nonexistent_data(self):
        m = KeplerGLMap()
        m.remove_data("nonexistent")

    def test_process_data_geojson(self):
        m = KeplerGLMap()
        geojson = {"type": "FeatureCollection", "features": []}
        result = m._process_data(geojson)
        assert result["type"] == "geojson"

    def test_process_data_dict_passthrough(self):
        m = KeplerGLMap()
        data = {"fields": [{"name": "x"}], "rows": [[1]]}
        result = m._process_data(data)
        assert result == data


class TestKeplerGLConfig:
    """Tests for configuration methods."""

    def test_set_config(self):
        m = KeplerGLMap()
        cfg = {"visState": {"layers": []}}
        m.set_config(cfg)
        assert m.config == cfg
        assert m.get_state()["config"] == cfg
        assert not m._js_calls

    def test_get_config(self):
        m = KeplerGLMap()
        cfg = {"visState": {"layers": []}}
        m.config = cfg
        assert m.get_config() == cfg

    def test_save_config(self, tmp_path):
        m = KeplerGLMap()
        m.config = {"test": True}
        fpath = tmp_path / "config.json"
        m.save_config(str(fpath))
        with open(fpath) as f:
            saved = json.load(f)
        assert saved == {"test": True}

    def test_load_config(self, tmp_path):
        fpath = tmp_path / "config.json"
        with open(fpath, "w") as f:
            json.dump({"loaded": True}, f)
        m = KeplerGLMap()
        m.load_config(str(fpath))
        assert m.config == {"loaded": True}


class TestKeplerGLFilter:
    """Tests for add_filter."""

    def test_add_filter(self):
        m = KeplerGLMap()
        m.add_filter("data_1", "temperature", filter_type="range", value=[0, 100])
        assert m.get_state()["config"]["visState"]["filters"] == [
            {
                "dataId": ["data_1"],
                "name": ["temperature"],
                "type": "range",
                "value": [0, 100],
            }
        ]
        assert not m._js_calls


class TestKeplerGLFlyTo:
    """Tests for fly_to."""

    def test_fly_to(self):
        m = KeplerGLMap()
        m.fly_to(-122.4, 37.8, zoom=12)
        assert m.get_state()["center"] == [-122.4, 37.8]
        assert m.get_state()["zoom"] == 12
        assert not m._js_calls


def test_versioned_config_round_trip(tmp_path):
    original = {"version": "v1", "config": {"mapState": {"pitch": 30}}}
    m = KeplerGLMap(config=original)
    m.add_layer("point", "sites", {"lat": "lat", "lng": "lng"})
    m.add_filter("sites", "score", value=[1, 5])
    m.fly_to(12, 40, 8)
    path = tmp_path / "config.json"
    m.save_config(path)
    loaded = KeplerGLMap()
    loaded.load_config(path)
    assert loaded.config == m.config
    assert "visState" not in loaded.config
    config = loaded.config["config"]
    assert config["visState"]["layers"][0]["config"]["dataId"] == "sites"
    assert config["visState"]["filters"][0]["value"] == [1, 5]
    assert config["mapState"] == {
        "pitch": 30,
        "latitude": 40,
        "longitude": 12,
        "zoom": 8,
    }
    assert original == {"version": "v1", "config": {"mapState": {"pitch": 30}}}


def test_export_uses_current_data_only():
    m = KeplerGLMap(mapbox_token="pk.test-only")
    m.add_data([{"lat": 1, "lng": 2, "label": "removed-row"}], name="old")
    m.remove_data("old")
    m.add_data([{"lat": 3, "lng": 4, "label": "current-row"}], name="old")
    html = m.to_html()
    assert "pk.test-only" not in html
    assert "removed-row" not in json.dumps(m._js_calls)
    assert "removed-row" not in html
    assert html.count("current-row") == 1


def test_read_records_from_json(tmp_path):
    path = tmp_path / "records.json"
    records = [{"lat": 37.8, "lng": -122.4}]
    path.write_text(json.dumps(records))
    m = KeplerGLMap()
    m.add_data(path, name="sites")
    assert m.datasets["sites"]["data"] == records


@pytest.mark.parametrize("root", ["records.json", None, 1, ["not a row"]])
def test_reject_invalid_json_root(tmp_path, monkeypatch, root):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "records.json").write_text(json.dumps(root))
    with pytest.raises(ValueError):
        KeplerGLMap().add_data("records.json")


@pytest.mark.parametrize("wrapped", [False, True])
def test_fly_to_keeps_config_zoom(wrapped):
    config = {"mapState": {"zoom": 5}}
    m = KeplerGLMap(config={"version": "v1", "config": config} if wrapped else config)
    for zoom, expected in [(None, 5), (0, 0)]:
        m.fly_to(12, 40, zoom)
        assert m.zoom == expected
        assert m.config.get("config", m.config)["mapState"]["zoom"] == expected
        assert m.get_state()["zoom"] == expected


def test_replay_only_commands_outside_snapshot():
    m = KeplerGLMap()
    m.add_data([{"lat": 1, "lng": 2}], name="sites")
    m.add_filter("sites", "lat")
    m.remove_data("sites")
    m.call_js_method("flyTo", lng=12, lat=40, zoom=8)
    messages = []
    m.send = messages.append
    m._on_custom_msg(m, {"type": "request_replay"})
    assert messages == [{"type": "js_calls_replay", "calls": [m._js_calls[-1]]}]


def test_camera_survives_filter_update():
    m = KeplerGLMap(config={"mapState": {"longitude": 12, "latitude": 40, "zoom": 5}})
    m.set_zoom(3)
    assert m.center == [12, 40]
    m.set_center(30, 50)
    m.add_filter("sites", "value")
    assert m.config["mapState"] == {"longitude": 30, "latitude": 50, "zoom": 3}


def test_dict_requires_geojson_or_fields_and_rows():
    m = KeplerGLMap()
    with pytest.raises(ValueError, match="fields and rows"):
        m.add_data({"lat": [1], "lng": [2]})
    m.add_data({"type": "GeometryCollection", "geometries": []}, name="shapes")
    assert m.datasets["shapes"]["data"]["type"] == "geojson"


def test_camera_traits_override_previous_config():
    m = KeplerGLMap(config={"mapState": {"longitude": 11, "latitude": 42, "zoom": 5}})
    assert (m.center, m.zoom) == ([11, 42], 5)
    m.zoom = 12
    m.fly_to(14, 41)
    assert m.zoom == 12
    m.center = [1, 2]
    m.set_zoom(3)
    assert m.center == [1, 2]
    assert m.config["mapState"] == {"longitude": 1, "latitude": 2, "zoom": 3}
    m.set_config({"mapState": {"zoom": 7}})
    assert (m.center, m.zoom) == ([1, 2], 7)
    assert not m._js_calls


def test_dataset_path_errors(tmp_path):
    m = KeplerGLMap()
    path = tmp_path / "data.parquet"
    with pytest.raises(ValueError, match="does not exist"):
        m.add_data(path)
    path.touch()
    with pytest.raises(ValueError, match="Unsupported dataset file type"):
        m.add_data(path)


def test_new_camera_supersedes_queued_fly_to():
    m = KeplerGLMap()
    m.call_js_method("addFilter", filter={"name": ["score"]})
    m.call_js_method("flyTo", lng=12, lat=40, zoom=8)
    m.center = [15, 42]
    assert [call["method"] for call in m._js_calls] == ["addFilter"]
    assert '"flyTo"' not in m.to_html().split('id="anymap-bundle"')[0]
    m.call_js_method("flyTo", lng=12, lat=40, zoom=8)
    m.set_config({"mapState": {"zoom": 4}})
    assert m._js_calls[0]["kwargs"] == {"lng": 12, "lat": 40, "zoom": 4}


def test_config_replacement_discards_only_older_config_commands():
    m = KeplerGLMap()
    m.call_js_method("setConfig", config={"mapState": {"zoom": 5}})
    m.call_js_method("addFilter", filter={"name": ["score"]})
    m.set_config({"mapState": {"zoom": 7}})
    assert m.zoom == 7
    m.call_js_method("setConfig", config={"mapState": {"zoom": 9}})
    assert [c["method"] for c in m._js_calls] == ["setConfig"]
    assert m._js_calls[-1]["kwargs"]["config"]["mapState"]["zoom"] == 9


def test_equal_fly_to_supersedes_replay_and_moves_live_view():
    m = KeplerGLMap()
    m.call_js_method("flyTo", lng=2.35, lat=48.86, zoom=8)
    messages = []
    m.send = messages.append
    m.fly_to(-122.4, 37.8, zoom=10)
    assert not m._js_calls
    assert messages[0]["call"]["method"] == "flyTo"
    assert messages[0]["call"]["kwargs"] == {"lng": -122.4, "lat": 37.8, "zoom": 10}


def test_equal_config_supersedes_old_camera():
    m = KeplerGLMap(config={"mapState": {"longitude": 12, "latitude": 40, "zoom": 5}})
    m.call_js_method("addFilter", filter={"name": ["score"]})
    m.call_js_method("flyTo", lng=2, lat=3, zoom=8)
    m.set_config(m.config)
    assert not m._js_calls
    assert (m.center, m.zoom) == ([12, 40], 5)


def test_preprocessed_rows_are_json_safe():
    m = KeplerGLMap()
    m.add_data(
        {
            "fields": [{"name": "score", "type": "real"}],
            "rows": [[float("nan")], [float("inf")], [-float("inf")], [2]],
        },
        name="test",
    )
    assert m.datasets["test"]["data"]["rows"] == [[None], [None], [None], [2]]
    json.dumps(m.datasets, allow_nan=False)


def test_empty_replay_acknowledgement():
    m = KeplerGLMap()
    messages = []
    m.send = messages.append
    m._on_custom_msg(m, {"type": "request_replay", "reply_if_empty": True})
    assert messages == [{"type": "js_calls_replay", "calls": []}]


def test_nullable_dataframe_values():
    pd = pytest.importorskip("pandas")
    m = KeplerGLMap()
    frame = pd.DataFrame(
        {
            "count": pd.array([1, pd.NA], dtype="Int64"),
            "score": pd.array([2.5, pd.NA], dtype="Float64"),
            "name": pd.array(["A", pd.NA], dtype="string"),
        }
    )
    m.add_data(frame, name="sites")
    data = m.datasets["sites"]["data"]
    assert [field["type"] for field in data["fields"]] == ["integer", "real", "string"]
    assert data["rows"] == [[1, 2.5, "A"], [None, None, None]]


def test_equal_partial_reset_preserves_only_unspecified_camera_fields():
    m = KeplerGLMap(config={"mapState": {"zoom": 5}})
    m.call_js_method("flyTo", lng=2, lat=3, zoom=8)
    m.call_js_method("addLayer", layer={"id": "old"})
    m.call_js_method("addFilter", filter={"name": ["old"]})
    m.set_config(m.config)
    m.call_js_method("addFilter", filter={"name": ["new"]})
    assert [c["method"] for c in m._js_calls] == ["flyTo", "addFilter"]
    assert m._js_calls[0]["kwargs"] == {"lng": 2, "lat": 3, "zoom": 5}


def test_camera_write_invalidates_older_raw_config():
    m = KeplerGLMap(config={"mapState": {"zoom": 5}})
    m.call_js_method("setConfig", config={"mapState": {"zoom": 8}})
    m.zoom = 6
    assert m.config["mapState"]["zoom"] == 6
    assert not m._js_calls
