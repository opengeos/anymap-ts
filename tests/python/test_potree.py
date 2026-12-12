"""Tests for PotreeViewer widget."""

import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from anymap_ts.potree import PotreeViewer, stop_local_potree_server


class TestPotreeInit:
    """Tests for PotreeViewer initialization."""

    def test_default_init(self):
        v = PotreeViewer()
        assert v.width == "100%"
        assert v.height == "600px"
        assert v.point_budget == 1000000
        assert v.point_size == 1.0
        assert v.fov == 60.0
        assert v.background == "#000000"
        assert v.edl_enabled is True
        assert v.edl_radius == 1.4
        assert v.edl_strength == 0.4
        assert v.show_controls is True
        assert v.point_clouds == {}
        assert v.annotations == {}
        assert v.clip_boxes == []
        assert v.clip_mode == "disabled"
        assert v.camera_position == [0, 0, 100]
        assert v.camera_target == [0, 0, 0]

    def test_custom_init(self):
        v = PotreeViewer(
            width="800px",
            height="500px",
            point_budget=500000,
            point_size=2.0,
            fov=45.0,
            background="#ffffff",
            edl_enabled=False,
            edl_radius=2.0,
            edl_strength=0.7,
            show_controls=False,
        )
        assert v.width == "800px"
        assert v.point_budget == 500000
        assert v.point_size == 2.0
        assert v.fov == 45.0
        assert v.background == "#ffffff"
        assert v.edl_enabled is False
        assert v.edl_radius == 2.0
        assert v.edl_strength == 0.7
        assert v.show_controls is False


class TestPointCloudMethods:
    """Tests for point cloud loading/removal."""

    def test_load_point_cloud(self):
        v = PotreeViewer()
        cid = v.load_point_cloud("https://example.com/cloud.js", name="cloud1")
        assert cid == "cloud1"
        assert "cloud1" in v.point_clouds
        assert v.point_clouds["cloud1"]["url"] == "https://example.com/cloud.js"
        calls = [c for c in v._js_calls if c["method"] == "loadPointCloud"]
        assert len(calls) == 1

    def test_load_point_cloud_auto_name(self):
        v = PotreeViewer()
        cid = v.load_point_cloud("https://example.com/cloud.js")
        assert cid in v.point_clouds
        assert len(v.point_clouds) == 1

    def test_load_point_cloud_custom_material(self):
        v = PotreeViewer()
        v.load_point_cloud(
            "https://example.com/metadata.json",
            name="custom",
            point_size=3.0,
            point_size_type="fixed",
            shape="square",
            color="#ff0000",
            point_color_type="elevation",
            gradient="viridis",
            elevation_range=(10.0, 200.0),
            opacity=0.8,
            fit_to_screen=False,
        )
        material = v.point_clouds["custom"]["material"]
        assert material["size"] == 3.0
        assert material["pointSizeType"] == "fixed"
        assert material["shape"] == "square"
        assert material["color"] == "#ff0000"
        assert material["pointColorType"] == "elevation"
        assert material["gradient"] == "viridis"
        assert material["elevationRange"] == [10.0, 200.0]
        assert material["opacity"] == 0.8
        assert v.point_clouds["custom"]["fit_to_screen"] is False

    def test_remove_point_cloud(self):
        v = PotreeViewer()
        v.load_point_cloud("https://example.com/cloud.js", name="rm-cloud")
        v.remove_point_cloud("rm-cloud")
        assert "rm-cloud" not in v.point_clouds

    def test_remove_nonexistent_point_cloud(self):
        v = PotreeViewer()
        v.remove_point_cloud("nonexistent")

    def test_set_point_cloud_visibility(self):
        v = PotreeViewer()
        v.load_point_cloud("https://example.com/cloud.js", name="cloud1")
        v.set_point_cloud_visibility("cloud1", False)
        assert v.point_clouds["cloud1"]["visible"] is False
        calls = [c for c in v._js_calls if c["method"] == "setPointCloudVisibility"]
        assert len(calls) == 1
        assert calls[0]["kwargs"] == {"name": "cloud1", "visible": False}


class TestCameraMethods:
    """Tests for camera control methods."""

    def test_set_camera_position(self):
        v = PotreeViewer()
        v.set_camera_position(10.0, 20.0, 30.0)
        assert v.camera_position == [10.0, 20.0, 30.0]

    def test_set_camera_target(self):
        v = PotreeViewer()
        v.set_camera_target(5.0, 10.0, 15.0)
        assert v.camera_target == [5.0, 10.0, 15.0]

    def test_set_camera_view(self):
        v = PotreeViewer()
        v.set_camera_view("top", duration=200)
        calls = [c for c in v._js_calls if c["method"] == "setCameraView"]
        assert len(calls) == 1
        assert calls[0]["kwargs"] == {"preset": "top", "duration": 200}

    def test_fly_to_point_cloud(self):
        v = PotreeViewer()
        v.fly_to_point_cloud("cloud1")
        calls = [c for c in v._js_calls if c["method"] == "flyToPointCloud"]
        assert len(calls) == 1
        assert calls[0]["kwargs"]["name"] == "cloud1"

    def test_reset_camera(self):
        v = PotreeViewer()
        v.reset_camera()
        calls = [c for c in v._js_calls if c["method"] == "resetCamera"]
        assert len(calls) == 1


class TestVisualizationSettings:
    """Tests for visualization setting methods."""

    def test_set_point_budget(self):
        v = PotreeViewer()
        v.set_point_budget(2000000)
        assert v.point_budget == 2000000

    def test_set_point_size(self):
        v = PotreeViewer()
        v.load_point_cloud("https://example.com/cloud.js", name="c1")
        v.set_point_size(3.0)
        assert v.point_size == 3.0
        assert v.point_clouds["c1"]["material"]["size"] == 3.0

    def test_set_point_size_per_cloud(self):
        v = PotreeViewer()
        v.load_point_cloud("https://example.com/a/cloud.js", name="a")
        v.load_point_cloud("https://example.com/b/cloud.js", name="b")
        v.set_point_size(2.5, name="b")
        assert v.point_size == 1.0
        assert v.point_clouds["a"]["material"]["size"] == 1.0
        assert v.point_clouds["b"]["material"]["size"] == 2.5

    def test_material_setters(self):
        v = PotreeViewer()
        v.load_point_cloud("https://example.com/cloud.js", name="c1")
        v.set_point_size_type("attenuated")
        v.set_point_shape("paraboloid")
        v.set_point_color_type("elevation")
        v.set_gradient("plasma")
        v.set_elevation_range(0.0, 50.0)
        v.set_opacity(0.75)
        v.set_solid_color("#00ff88", name="c1")

        mat = v.point_clouds["c1"]["material"]
        assert mat["pointSizeType"] == "attenuated"
        assert mat["shape"] == "paraboloid"
        assert mat["gradient"] == "plasma"
        assert mat["elevationRange"] == [0.0, 50.0]
        assert mat["opacity"] == 0.75
        assert mat["color"] == "#00ff88"
        assert mat["pointColorType"] == "color"

    def test_set_fov(self):
        v = PotreeViewer()
        v.set_fov(90.0)
        assert v.fov == 90.0

    def test_set_background(self):
        v = PotreeViewer()
        v.set_background("#333333")
        assert v.background == "#333333"

    def test_set_edl(self):
        v = PotreeViewer()
        v.set_edl(enabled=True, radius=2.0, strength=0.8)
        assert v.edl_enabled is True
        assert v.edl_radius == 2.0
        assert v.edl_strength == 0.8

    def test_set_edl_disabled(self):
        v = PotreeViewer()
        v.set_edl(enabled=False)
        assert v.edl_enabled is False

    def test_set_controls_visible(self):
        v = PotreeViewer()
        v.set_controls_visible(False)
        assert v.show_controls is False
        calls = [c for c in v._js_calls if c["method"] == "setControlsVisible"]
        assert len(calls) == 1
        assert calls[0]["kwargs"] == {"visible": False}


class TestAnnotationsAndClipping:
    """Tests for 3D annotations, clip boxes, and HTML export."""

    def test_annotations_lifecycle(self):
        v = PotreeViewer()
        ann_id = v.add_annotation(
            position=(1, 2, 3),
            title="Peak",
            description="Highest point",
            camera_position=(10, -10, 15),
            camera_target=(1, 2, 3),
        )
        assert ann_id in v.annotations
        assert v.annotations[ann_id]["title"] == "Peak"
        assert v.annotations[ann_id]["position"] == [1.0, 2.0, 3.0]
        assert v.annotations[ann_id]["cameraPosition"] == [10.0, -10.0, 15.0]

        v.remove_annotation(ann_id)
        assert ann_id not in v.annotations

        v.add_annotation((0, 0, 0), "Origin")
        v.clear_annotations()
        assert v.annotations == {}

    def test_auto_ids_skip_occupied_manual_ids(self):
        v = PotreeViewer()
        v.add_annotation((0, 0, 0), "Manual", annotation_id="annotation_0")
        auto_ann = v.add_annotation((1, 1, 1), "Auto")
        assert auto_ann != "annotation_0"
        assert len(v.annotations) == 2

        v2 = PotreeViewer()
        v2.add_clip_box((0, 0, 0), (1, 1, 1), box_id="clipbox_0")
        auto_box = v2.add_clip_box((2, 2, 2), (1, 1, 1))
        assert auto_box != "clipbox_0"
        assert len(v2.clip_boxes) == 2

    def test_clip_boxes_lifecycle(self):
        v = PotreeViewer()
        box_id = v.add_clip_box(center=(1, 2, 3), size=(10, 10, 5), mode="include")
        assert v.clip_mode == "clip_outside"
        assert len(v.clip_boxes) == 1
        assert v.clip_boxes[0]["id"] == box_id
        assert v.clip_boxes[0]["mode"] == "include"

        v.set_clip_mode("highlight_inside")
        assert v.clip_mode == "highlight_inside"

        v.clear_clip_boxes()
        assert v.clip_boxes == []
        assert v.clip_mode == "disabled"

    def test_html_export_includes_full_state(self):
        v = PotreeViewer(show_controls=False)
        v.load_point_cloud("https://example.com/cloud.js", name="c1")
        ann_id = v.add_annotation((1, 2, 3), "Marker")
        box_id = v.add_clip_box((0, 0, 0), (5, 5, 5), mode="include")
        html = v.to_html(title="Potree Export Test")
        assert html is not None
        assert "Potree Export Test" in html

        # Extract the serialized `const state = {...};` snapshot directly
        marker = "const state = "
        start = html.index(marker) + len(marker)
        end = html.index(";\n", start)
        state = json.loads(html[start:end])
        assert state["show_controls"] is False
        assert state["clip_mode"] == "clip_outside"
        assert ann_id in state["annotations"]
        assert state["annotations"][ann_id]["title"] == "Marker"
        assert any(b["id"] == box_id for b in state["clip_boxes"])
        assert "c1" in state["point_clouds"]


class TestLocalPointCloudServer:
    """Tests for serving local Potree 1.x and 2.0 point clouds over localhost."""

    def teardown_method(self):
        stop_local_potree_server()

    def test_load_local_potree_v1_file_and_nested_data(self, tmp_path):
        scan_dir = tmp_path / "my_lion"
        (scan_dir / "data" / "r").mkdir(parents=True)
        cloud_js = scan_dir / "cloud.js"
        cloud_js.write_text('{"version": "1.7"}', encoding="utf-8")
        bin_file = scan_dir / "data" / "r" / "r.bin"
        bin_file.write_bytes(b"\x01\x02\x03\x04\x05\x06\x07\x08")

        v = PotreeViewer()
        cid = v.load_point_cloud(cloud_js, name="local_lion")
        assert cid == "local_lion"
        served_url = v.point_clouds["local_lion"]["url"]
        assert served_url.startswith("http://127.0.0.1:")
        assert served_url.endswith("/cloud.js")

        # Verify cloud.js is served with CORS headers
        with urlopen(served_url) as resp:
            assert resp.status == 200
            assert resp.headers.get("Access-Control-Allow-Origin") == "*"
            assert json.loads(resp.read().decode("utf-8"))["version"] == "1.7"

        # Verify nested octree file is accessible under the same mount
        nested_url = served_url.replace("/cloud.js", "/data/r/r.bin")
        with urlopen(nested_url) as resp:
            assert resp.status == 200
            assert resp.read() == b"\x01\x02\x03\x04\x05\x06\x07\x08"

    def test_load_local_potree_v2_directory_and_range_requests(self, tmp_path):
        scan_dir = tmp_path / "pump_scan"
        scan_dir.mkdir()
        (scan_dir / "metadata.json").write_text('{"version": "2.0"}', encoding="utf-8")
        octree_bytes = bytes(range(256))
        (scan_dir / "octree.bin").write_bytes(octree_bytes)

        v = PotreeViewer()
        # Passing the directory directly auto-detects metadata.json
        cid = v.load_local_point_cloud(scan_dir)
        assert cid == "pump_scan"
        served_url = v.point_clouds["pump_scan"]["url"]
        assert served_url.endswith("/metadata.json")

        # Verify HTTP 206 byte-range streaming
        octree_url = served_url.replace("/metadata.json", "/octree.bin")
        req = Request(octree_url, headers={"Range": "bytes=10-19"})
        with urlopen(req) as resp:
            assert resp.status == 206
            assert resp.headers.get("Content-Range") == "bytes 10-19/256"
            assert resp.headers.get("Accept-Ranges") == "bytes"
            assert resp.read() == octree_bytes[10:20]

        # Verify out-of-range returns HTTP 416
        bad_req = Request(octree_url, headers={"Range": "bytes=500-600"})
        with pytest.raises(HTTPError) as exc_info:
            urlopen(bad_req)
        assert exc_info.value.code == 416

        # Verify OPTIONS preflight returns 204 with CORS headers
        opt_req = Request(octree_url, method="OPTIONS")
        with urlopen(opt_req) as resp:
            assert resp.status == 204
            assert resp.headers.get("Access-Control-Allow-Origin") == "*"

        # Verify HEAD returns Content-Length with empty body
        head_req = Request(octree_url, method="HEAD")
        with urlopen(head_req) as resp:
            assert resp.status == 200
            assert resp.headers.get("Content-Length") == "256"
            assert resp.read() == b""

    def test_load_local_file_uri_and_missing_paths(self, tmp_path):
        scan_dir = tmp_path / "uri_scan"
        scan_dir.mkdir()
        meta = scan_dir / "metadata.json"
        meta.write_text('{"version": "2.0"}', encoding="utf-8")

        v = PotreeViewer()
        v.load_point_cloud(meta.as_uri(), name="from_uri")
        assert v.point_clouds["from_uri"]["url"].startswith("http://127.0.0.1:")

        with pytest.raises(FileNotFoundError):
            v.load_point_cloud(tmp_path / "does_not_exist" / "cloud.js")

        empty_dir = tmp_path / "empty_dir"
        empty_dir.mkdir()
        with pytest.raises(FileNotFoundError):
            v.load_local_point_cloud(empty_dir)

    def test_local_server_blocks_path_traversal_and_outside_symlinks(self, tmp_path):
        secret = tmp_path / "secret.json"
        secret.write_text('{"secret": true}', encoding="utf-8")

        scan_dir = tmp_path / "public_scan"
        scan_dir.mkdir()
        (scan_dir / "cloud.js").write_text('{"version": "1.7"}', encoding="utf-8")
        (scan_dir / "notes.txt").write_text("disallowed extension", encoding="utf-8")
        escape_link = scan_dir / "escape.json"
        escape_link.symlink_to(secret)

        v = PotreeViewer()
        v.load_point_cloud(scan_dir / "cloud.js", name="pub")
        served_url = v.point_clouds["pub"]["url"]
        base_url = served_url.rsplit("/", 1)[0]

        for bad_path in (
            f"{base_url}/../secret.json",
            f"{base_url}/%2e%2e/secret.json",
            f"{base_url}/escape.json",
            f"{base_url}/notes.txt",
        ):
            with pytest.raises(HTTPError) as exc_info:
                urlopen(bad_path)
            assert exc_info.value.code == 404

        with pytest.warns(UserWarning, match="ephemeral localhost"):
            v.to_html()

    def test_invalid_enum_values_raise_value_error(self):
        v = PotreeViewer()
        with pytest.raises(ValueError, match="clip"):
            v.set_clip_mode("invalid_mode")
        with pytest.raises(ValueError, match="color_type"):
            v.set_point_color_type("invalid_color")
        with pytest.raises(ValueError, match="gradient"):
            v.set_gradient("invalid_gradient")
        with pytest.raises(ValueError, match="shape"):
            v.set_point_shape("triangle")
        with pytest.raises(ValueError, match="size_type"):
            v.set_point_size_type("huge")
        with pytest.raises(ValueError, match="mode"):
            v.add_clip_box((0, 0, 0), (1, 1, 1), mode="both")
