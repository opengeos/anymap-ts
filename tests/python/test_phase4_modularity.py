"""Tests for Phase 4 modularity: shared mixins and local static asset server."""

from __future__ import annotations

from urllib.request import urlopen

import pytest

from anymap_ts import MapboxMap, MapLibreMap
from anymap_ts.cdn import get_cdn_config, set_cdn
from anymap_ts.mixins import (
    AnimationMixin,
    DataPipelineMixin,
    GLDeckOverlayMixin,
    LidarMixin,
)
from anymap_ts.static_server import (
    enable_local_static_server,
    get_static_server_url,
    start_static_server,
    stop_static_server,
)


class TestSharedMixins:
    """Verify MapLibreMap and MapboxMap inherit shared modular mixins."""

    def test_mixin_inheritance(self) -> None:
        for cls in (MapLibreMap, MapboxMap):
            assert issubclass(cls, DataPipelineMixin)
            assert issubclass(cls, GLDeckOverlayMixin)
            assert issubclass(cls, LidarMixin)
            assert issubclass(cls, AnimationMixin)

    def test_shared_methods_execute_on_both_backends(self) -> None:
        for widget in (
            MapLibreMap(controls={}),
            MapboxMap(access_token="test", controls={}),
        ):
            widget.add_arc_layer(
                data=[{"source": [-122.4, 37.8], "target": [-74.0, 40.7]}],
                name="arcs",
            )
            widget.add_lidar_control()
            anim_id = widget.animate_along_route([[-122.4, 37.8], [-122.3, 37.7]])
            assert anim_id.startswith("animation-")
            methods = [c["method"] for c in widget._js_calls]
            assert "addArcLayer" in methods
            assert "addLidarControl" in methods
            assert "animateAlongRoute" in methods


class TestLocalStaticServer:
    """Verify lightweight localhost static asset server serves static bundles."""

    def test_start_serve_and_stop(self, tmp_path) -> None:
        from urllib.error import HTTPError

        stop_static_server()
        (tmp_path / "hello.js").write_text("export default 42;", encoding="utf-8")
        (tmp_path / "secret.txt").write_text("nope", encoding="utf-8")
        try:
            with pytest.raises(ValueError, match="allow_custom_dir"):
                start_static_server(static_dir=tmp_path)
            url = start_static_server(static_dir=tmp_path, allow_custom_dir=True)
            assert url.startswith("http://127.0.0.1:")
            assert get_static_server_url() == url
            with urlopen(f"{url}/hello.js", timeout=5) as resp:
                assert resp.status == 200
                assert resp.read().decode("utf-8") == "export default 42;"
                # Custom directories must not broadcast Access-Control-Allow-Origin: *
                assert resp.headers.get("Access-Control-Allow-Origin") is None
            with pytest.raises(HTTPError) as exc_info:
                urlopen(f"{url}/secret.txt", timeout=5)
            assert exc_info.value.code == 403
            with pytest.raises(HTTPError) as dir_exc:
                urlopen(f"{url}/", timeout=5)
            assert dir_exc.value.code == 403
        finally:
            stop_static_server()
            assert get_static_server_url() is None

    def test_enable_local_static_server_configures_cdn(self) -> None:
        prev = get_cdn_config()
        stop_static_server()
        try:
            url = enable_local_static_server()
            cfg = get_cdn_config()
            assert cfg["enabled"] is True
            assert cfg["base_url"] == url
            # Standalone HTML export should inline bundles rather than referencing localhost
            m = MapLibreMap(controls={})
            html = m.to_html() or ""
            assert url not in html
        finally:
            stop_static_server()
            set_cdn(prev["enabled"], base_url="")

    def test_mismatched_config_raises_unless_restart(self, tmp_path) -> None:
        stop_static_server()
        dir_a = tmp_path / "a"
        dir_b = tmp_path / "b"
        dir_a.mkdir()
        dir_b.mkdir()
        try:
            url_a = start_static_server(static_dir=dir_a, allow_custom_dir=True)
            assert start_static_server(static_dir=dir_a, allow_custom_dir=True) == url_a
            with pytest.raises(ValueError, match="already running"):
                start_static_server(static_dir=dir_b, allow_custom_dir=True)
            url_b = start_static_server(
                static_dir=dir_b, restart=True, allow_custom_dir=True
            )
            assert url_b.startswith("http://127.0.0.1:")
        finally:
            stop_static_server()
