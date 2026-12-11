"""Tests for PotreeViewer widget."""

import json

import pytest

from anymap_ts.potree import PotreeViewer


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
        v.add_annotation((1, 2, 3), "Marker")
        v.add_clip_box((0, 0, 0), (5, 5, 5), mode="include")
        html = v.to_html(title="Potree Export Test")
        assert html is not None
        assert "Potree Export Test" in html
        assert '"show_controls": false' in html
        assert '"Marker"' in html
        assert '"clip_mode": "clip_outside"' in html
