"""Tests for PR 5 strategic features: HeadlessRenderer, Timeline GIF, RasterOverlayMixin, and Agentic GIS MCP tools."""

from __future__ import annotations

import asyncio
import json
import sys
import threading
import types
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import anymap_ts
from anymap_ts import (
    CesiumMap,
    DeckGLMap,
    GoogleMapsMap,
    HeadlessRenderer,
    LeafletMap,
    MapLibreMap,
    MapMcpServer,
    OpenLayersMap,
    PrintLayout,
    explore,
    export_timeline_gif,
)
from anymap_ts.export import (
    _is_blocked_private_network_url,
    _validate_viewport_dimensions,
)
from anymap_ts.timeline import TimelineController

# ---------------------------------------------------------------------------
# Helpers & Fakes
# ---------------------------------------------------------------------------


def _make_fake_playwright() -> tuple[types.ModuleType, dict[str, Any]]:
    """Build a lightweight fake ``playwright.sync_api`` module for deterministic tests."""
    state: dict[str, Any] = {
        "launch_count": 0,
        "close_count": 0,
        "stop_count": 0,
        "contexts": [],
        "route_handlers": [],
        "ws_route_handlers": [],
        "init_scripts": [],
        "goto_urls": [],
        "thread_ids": [],
        "screenshots": [],
        "pdfs": [],
        "svg_html": '<svg xmlns="http://www.w3.org/2000/svg"><circle r="5"/></svg>',
    }

    class FakeLocator:
        @property
        def first(self) -> FakeLocator:
            return self

        def evaluate(self, _expr: str) -> str:
            return str(state["svg_html"])

    class FakePage:
        def goto(self, url: str, **_kwargs: Any) -> None:
            state["goto_urls"].append(url)
            state["thread_ids"].append(threading.get_ident())

        def wait_for_load_state(self, _state: str, **_kwargs: Any) -> None:
            return None

        def wait_for_timeout(self, _ms: int) -> None:
            return None

        def wait_for_selector(self, _sel: str, **_kwargs: Any) -> None:
            return None

        def locator(self, _sel: str) -> FakeLocator:
            return FakeLocator()

        def screenshot(
            self, path: str, type: str = "png", **_kwargs: Any
        ) -> None:  # noqa: A002
            pil_image = pytest.importorskip("PIL.Image")
            out = Path(path)
            idx = len(state["screenshots"])
            img = pil_image.new(
                "RGB",
                (32, 24),
                color=((10 + idx * 60) % 256, (120 + idx * 35) % 256, 200),
            )
            try:
                img.save(out, format="JPEG" if type == "jpeg" else "PNG")
            finally:
                img.close()
            state["screenshots"].append((out, type))

        def pdf(self, path: str, **kwargs: Any) -> None:
            out = Path(path)
            out.write_bytes(b"%PDF-1.4\n%fake\n%%EOF\n")
            state["pdfs"].append((out, kwargs))

    class FakeContext:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs
            self.closed = False
            state["contexts"].append(self)

        def route(self, pattern: str, handler: Any) -> None:
            state["route_handlers"].append((pattern, handler))

        def route_web_socket(self, pattern: str, handler: Any) -> None:
            state["ws_route_handlers"].append((pattern, handler))

        def add_init_script(self, script: str) -> None:
            state["init_scripts"].append(script)

        def new_page(self) -> FakePage:
            return FakePage()

        def close(self) -> None:
            self.closed = True

    class FakeBrowser:
        def __init__(self) -> None:
            self.connected = True

        def is_connected(self) -> bool:
            return self.connected

        def new_context(self, **kwargs: Any) -> FakeContext:
            return FakeContext(**kwargs)

        def close(self) -> None:
            self.connected = False
            state["close_count"] += 1

    class FakeChromium:
        def launch(self, **_kwargs: Any) -> FakeBrowser:
            state["launch_count"] += 1
            state["thread_ids"].append(threading.get_ident())
            return FakeBrowser()

    class FakePW:
        chromium = FakeChromium()

        def stop(self) -> None:
            state["stop_count"] += 1

    class FakePWCM:
        def start(self) -> FakePW:
            return FakePW()

    mod = types.ModuleType("playwright.sync_api")
    mod.sync_playwright = lambda: FakePWCM()  # type: ignore[attr-defined]
    return mod, state


def _sample_xarray():
    xr = pytest.importorskip("xarray")
    return xr.DataArray(
        np.linspace(0.0, 100.0, 16).reshape(4, 4),
        coords={
            "lat": [37.0, 37.5, 38.0, 38.5],
            "lon": [-123.0, -122.5, -122.0, -121.5],
        },
        dims=("lat", "lon"),
    )


def _sample_point_fc() -> dict[str, Any]:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-122.4194, 37.7749]},
                "properties": {"name": "SF", "val": 10},
            }
        ],
    }


def _sample_poly_fc() -> dict[str, Any]:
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
                "properties": {"zone": "Bay"},
            }
        ],
    }


# ---------------------------------------------------------------------------
# Pillar 1: HeadlessRenderer Pool & Timeline GIF Export
# ---------------------------------------------------------------------------


class TestHeadlessRendererAndTimelineGif:
    """Tests for HeadlessRenderer pooling, asyncio safety, route filtering, and GIF export."""

    def test_top_level_exports(self) -> None:
        assert "HeadlessRenderer" in anymap_ts.__all__
        assert "export_timeline_gif" in anymap_ts.__all__
        assert HeadlessRenderer is anymap_ts.HeadlessRenderer
        assert export_timeline_gif is anymap_ts.export_timeline_gif

    def test_viewport_dimension_validation_and_clamping(self) -> None:
        assert _validate_viewport_dimensions(1280, 720) == (1280, 720)
        assert _validate_viewport_dimensions(4, 8) == (16, 16)
        assert _validate_viewport_dimensions(50000, 20000) == (8192, 8192)
        with pytest.raises(ValueError):
            _validate_viewport_dimensions(0, 500)
        with pytest.raises(ValueError):
            _validate_viewport_dimensions(500, -10)
        with pytest.raises(ValueError):
            _validate_viewport_dimensions(True, 500)

    def test_private_network_url_blocking_logic(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Allowed file URI must match exactly; arbitrary file:// URLs are blocked
        assert (
            _is_blocked_private_network_url(
                "file:///tmp/anymap.html", allowed_file_uri="file:///tmp/anymap.html"
            )
            is False
        )
        assert (
            _is_blocked_private_network_url(
                "file:///etc/passwd", allowed_file_uri="file:///tmp/anymap.html"
            )
            is True
        )
        assert _is_blocked_private_network_url("file:///tmp/anymap.html") is True
        assert _is_blocked_private_network_url("data:image/png;base64,AAAA") is False
        assert _is_blocked_private_network_url("blob:https://example.com/123") is False
        assert _is_blocked_private_network_url("about:blank") is False
        assert _is_blocked_private_network_url("about:srcdoc") is True
        assert (
            _is_blocked_private_network_url("https://8.8.8.8/tiles/0/0/0.png") is False
        )
        assert _is_blocked_private_network_url("wss://8.8.8.8/stream") is False

        # Loopback, RFC-1918, CGNAT/Alibaba metadata (100.64.0.0/10), link-local, metadata, exotic schemes
        for blocked in (
            "http://127.0.0.1:8080/secret",
            "http://localhost/admin",
            "http://[::1]:5000/",
            "http://169.254.169.254/latest/meta-data/",
            "http://100.100.100.200/latest/meta-data/",
            "http://100.64.0.1/cgnat",
            "http://10.0.0.1/internal",
            "http://192.168.1.5/router",
            "http://metadata.google.internal/computeMetadata/v1/",
            "http://db.internal/query",
            "http://printer.local/status",
            "ws://127.0.0.1:9222/devtools",
            "ftp://8.8.8.8/file.bin",
            "",
        ):
            assert _is_blocked_private_network_url(blocked) is True, blocked

        # DNS lookup failure fails closed
        def _fail_dns(*_a: Any, **_k: Any) -> Any:
            raise OSError("dns failure")

        monkeypatch.setattr("anymap_ts._http_security.socket.getaddrinfo", _fail_dns)
        assert (
            _is_blocked_private_network_url("https://unresolvable.invalid/tile.png")
            is True
        )

    def test_headless_renderer_reuses_browser_and_enforces_route_filter(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        fake_mod, state = _make_fake_playwright()
        monkeypatch.setitem(sys.modules, "playwright.sync_api", fake_mod)

        img_path = tmp_path / "shot.png"
        pdf_path = tmp_path / "doc.pdf"

        with HeadlessRenderer(block_private_network=True) as renderer:
            out_img = renderer.render_image(
                "<html><body>map</body></html>",
                img_path,
                width=640,
                height=480,
                wait_ms=0,
            )
            out_pdf = renderer.render_pdf(
                "<html><body>print</body></html>",
                pdf_path,
                width=800,
                height=600,
                wait_ms=0,
            )
            svg_out = renderer.render_svg(
                "<html><body><svg></svg></body></html>",
                width=400,
                height=300,
                wait_ms=0,
            )

        assert out_img.exists()
        assert out_pdf.exists()
        assert svg_out.startswith("<svg ")
        # Single Chromium browser reused across all 3 captures
        assert state["launch_count"] == 1
        assert state["close_count"] == 1
        assert state["stop_count"] == 1
        assert len(state["contexts"]) == 3
        assert all(ctx.closed for ctx in state["contexts"])
        # All Playwright operations ran on the same dedicated worker thread
        assert len(set(state["thread_ids"])) == 1

        # Verify installed route handler blocks private & arbitrary file:// URLs and permits exact temp doc & public URLs
        assert len(state["route_handlers"]) == 3
        _pattern, handler = state["route_handlers"][0]
        allowed_doc_uri = state["goto_urls"][0]
        events: list[tuple[str, str]] = []

        class FakeRoute:
            def __init__(self, url: str) -> None:
                self.request = types.SimpleNamespace(url=url)

            def abort(self, reason: str = "") -> None:
                events.append(("abort", reason))

            def continue_(self) -> None:
                events.append(("continue", self.request.url))

        handler(FakeRoute("http://127.0.0.1:8888/api"))
        handler(FakeRoute("http://169.254.169.254/latest/meta-data/"))
        handler(FakeRoute("http://100.100.100.200/latest/meta-data/"))
        handler(FakeRoute("file:///etc/passwd"))
        handler(FakeRoute(allowed_doc_uri))
        handler(FakeRoute("https://8.8.8.8/tile.png"))
        assert events[0] == ("abort", "blockedbyclient")
        assert events[1] == ("abort", "blockedbyclient")
        assert events[2] == ("abort", "blockedbyclient")
        assert events[3] == ("abort", "blockedbyclient")
        assert events[4][0] == "continue"
        assert events[5][0] == "continue"

        # Verify WebSocket route filter blocks private WS and permits public WSS
        assert len(state["ws_route_handlers"]) == 3
        _ws_pattern, ws_handler = state["ws_route_handlers"][0]
        ws_events: list[str] = []

        class FakeWS:
            def __init__(self, url: str) -> None:
                self.url = url

            def close(self) -> None:
                ws_events.append(f"close:{self.url}")

            def connect_to_server(self) -> None:
                ws_events.append(f"connect:{self.url}")

        ws_handler(FakeWS("ws://127.0.0.1:9222/devtools"))
        ws_handler(FakeWS("wss://8.8.8.8/stream"))
        assert ws_events == [
            "close:ws://127.0.0.1:9222/devtools",
            "connect:wss://8.8.8.8/stream",
        ]

        # Using renderer after exit raises RuntimeError
        with pytest.raises(RuntimeError, match="already been closed"):
            renderer.render_image("<html></html>", tmp_path / "closed.png")

    def test_headless_renderer_high_dpi_paper_size_and_crash_recovery(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        fake_mod, state = _make_fake_playwright()
        monkeypatch.setitem(sys.modules, "playwright.sync_api", fake_mod)

        # High-DPI scale (e.g. 600 DPI -> 6.25) is preserved, not clamped to 4.0
        with HeadlessRenderer() as renderer:
            renderer.render_image(
                "<html></html>",
                tmp_path / "hidpi.png",
                width=640,
                height=480,
                device_scale_factor=6.25,
                wait_ms=0,
            )
            assert state["contexts"][-1].kwargs["device_scale_factor"] == pytest.approx(
                6.25
            )

            # Large PDF paper size keeps requested paper width while clamping viewport
            renderer.render_pdf(
                "<html></html>",
                tmp_path / "wide.pdf",
                width=9000,
                height=700,
                wait_ms=0,
            )
            assert state["contexts"][-1].kwargs["viewport"] == {
                "width": 8192,
                "height": 700,
            }
            assert state["pdfs"][-1][1]["width"] == "9000px"
            assert state["pdfs"][-1][1]["height"] == "700px"

            # Simulated browser crash -> detected via is_connected() and relaunched
            assert renderer._state is not None
            renderer._state.browser.connected = False
            renderer.render_image(
                "<html></html>",
                tmp_path / "after_crash.png",
                width=320,
                height=240,
                wait_ms=0,
            )
            assert state["launch_count"] == 2

        # Explicit max_device_scale_factor rejects rather than silently clamping
        with HeadlessRenderer(max_device_scale_factor=4.0) as limited:
            with pytest.raises(ValueError, match="exceeds configured limit"):
                limited.render_image(
                    "<html></html>",
                    tmp_path / "too_high.png",
                    device_scale_factor=6.25,
                    wait_ms=0,
                )

    def test_headless_renderer_close_bounded_timeout_and_reopen(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        import time

        fake_mod, state = _make_fake_playwright()
        gate = threading.Event()
        orig_pw_fn = fake_mod.sync_playwright

        def _slow_close_pw() -> Any:
            cm = orig_pw_fn()
            orig_start = cm.start

            def _start() -> Any:
                pw = orig_start()
                orig_stop = pw.stop

                def _slow_stop() -> None:
                    gate.wait(timeout=5.0)
                    orig_stop()

                pw.stop = _slow_stop
                return pw

            cm.start = _start
            return cm

        fake_mod.sync_playwright = _slow_close_pw  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "playwright.sync_api", fake_mod)

        renderer = HeadlessRenderer()
        renderer.render_image("<html></html>", tmp_path / "a.png", wait_ms=0)
        t0 = time.monotonic()
        renderer.close(timeout=0.15)
        elapsed = time.monotonic() - t0
        # Bounded shutdown does not hang waiting for the 5-second stalled stop
        assert elapsed < 1.5
        gate.set()

        # Reopening creates a fresh worker + browser cleanly
        fake_mod.sync_playwright = orig_pw_fn  # type: ignore[attr-defined]
        with renderer:
            renderer.render_image("<html></html>", tmp_path / "b.png", wait_ms=0)
        assert (tmp_path / "b.png").exists()
        assert state["launch_count"] == 2

    def test_headless_renderer_timeout_cleans_up_browser_and_uses_set_content(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        import time

        fake_mod, state = _make_fake_playwright()
        block_evt = threading.Event()
        set_content_calls: list[str] = []
        orig_pw_fn = fake_mod.sync_playwright

        def _pw_with_set_content() -> Any:
            cm = orig_pw_fn()
            orig_start = cm.start

            def _start() -> Any:
                pw = orig_start()
                orig_launch = pw.chromium.launch

                def _launch(**kw: Any) -> Any:
                    browser = orig_launch(**kw)
                    orig_ctx = browser.new_context

                    def _new_ctx(**ckw: Any) -> Any:
                        ctx = orig_ctx(**ckw)
                        orig_page = ctx.new_page

                        def _new_page() -> Any:
                            pg = orig_page()

                            def _set_content(html: str, **_kw: Any) -> None:
                                set_content_calls.append(html)
                                block_evt.wait(timeout=5.0)

                            pg.set_content = _set_content
                            return pg

                        ctx.new_page = _new_page
                        return ctx

                    browser.new_context = _new_ctx
                    return browser

                pw.chromium.launch = _launch
                return pw

            cm.start = _start
            return cm

        fake_mod.sync_playwright = _pw_with_set_content  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "playwright.sync_api", fake_mod)

        # Protected render uses set_content (opaque about:blank origin) and blocks all file://
        block_evt.set()
        with HeadlessRenderer(block_private_network=True) as protected:
            protected.render_image(
                "<html><body>ok</body></html>", tmp_path / "sc.png", wait_ms=0
            )
        assert len(set_content_calls) == 1
        assert state["goto_urls"] == []
        _pat, handler = state["route_handlers"][-1]
        aborted: list[str] = []
        handler(
            types.SimpleNamespace(
                request=types.SimpleNamespace(url="file:///etc/hostname"),
                abort=lambda reason="": aborted.append(reason),
                continue_=lambda: None,
            )
        )
        assert aborted == ["blockedbyclient"]

        # Timed-out render does NOT overwrite destination file & tears down browser cleanly
        block_evt.clear()
        renderer = HeadlessRenderer(block_private_network=True, task_timeout_s=0.1)
        renderer.task_timeout_s = 0.1
        slow_out = tmp_path / "slow.png"
        with pytest.raises(TimeoutError, match="timed out"):
            renderer.render_image("<html><body>slow</body></html>", slow_out, wait_ms=0)
        # Retry/fallback writes to the destination path; the late worker must NOT overwrite it
        slow_out.write_bytes(b"FALLBACK-WINNER")
        block_evt.set()
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and state["stop_count"] < 2:
            time.sleep(0.02)
        assert state["close_count"] == 2
        assert state["stop_count"] == 2
        assert slow_out.read_bytes() == b"FALLBACK-WINNER"

    def test_headless_renderer_and_print_layout_pdf_inside_asyncio_loop(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        fake_mod, state = _make_fake_playwright()
        monkeypatch.setitem(sys.modules, "playwright.sync_api", fake_mod)

        caller_thread = threading.get_ident()
        m = MapLibreMap(center=[-122.4, 37.8], zoom=10, controls={})
        layout = PrintLayout(m, title="Asyncio PDF Test")
        out_pdf = tmp_path / "async_layout.pdf"

        async def _run_in_loop() -> Path:
            return layout.to_pdf(out_pdf, wait_ms=0)

        result_path = asyncio.run(_run_in_loop())
        assert result_path.exists()
        assert result_path.read_bytes().startswith(b"%PDF-")
        # Worker thread is distinct from the asyncio event loop thread
        assert state["thread_ids"]
        assert all(tid != caller_thread for tid in state["thread_ids"])

    def test_export_timeline_gif_and_controller_method(self, tmp_path: Path) -> None:
        pil_image = pytest.importorskip("PIL.Image")
        m = MapLibreMap(center=[-122.4, 37.8], zoom=10, controls={})
        seen_steps: list[tuple[int, Any]] = []
        ctrl = TimelineController(
            widget=m,
            steps=["2021", "2022", "2023", "2024"],
            interval_ms=250,
            on_step=lambda idx, val: seen_steps.append((idx, val)),
        )
        ctrl.set_step(2)
        seen_steps.clear()

        colors = [
            (220, 40, 40),
            (40, 180, 70),
            (40, 90, 220),
            (230, 180, 30),
        ]

        def _fake_frame(_widget: Any, idx: int, _step: Any, frame_path: Path) -> Path:
            img = pil_image.new("RGB", (64, 48), color=colors[idx])
            try:
                img.save(frame_path, format="PNG")
            finally:
                img.close()
            return frame_path

        gif_path = tmp_path / "timeline.gif"
        out = ctrl.export_gif(
            gif_path,
            width=64,
            height=48,
            duration_ms=200,
            loop=0,
            frame_renderer=_fake_frame,
        )
        assert out == gif_path
        assert gif_path.exists()
        assert [s[1] for s in seen_steps[:4]] == ["2021", "2022", "2023", "2024"]
        # Restores original step index after export
        assert ctrl.current_index == 2

        with pil_image.open(gif_path) as gif_img:
            assert gif_img.format == "GIF"
            assert gif_img.size == (64, 48)
            assert getattr(gif_img, "n_frames", 1) == 4
            assert getattr(gif_img, "is_animated", False) is True

    def test_export_timeline_gif_reuses_headless_renderer(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        pil_image = pytest.importorskip("PIL.Image")
        fake_mod, state = _make_fake_playwright()
        monkeypatch.setitem(sys.modules, "playwright.sync_api", fake_mod)

        m = LeafletMap(center=(-122.4, 37.8), zoom=10)
        ctrl = TimelineController(widget=m, steps=["t0", "t1", "t2"])
        gif_path = tmp_path / "pooled.gif"

        out = export_timeline_gif(
            m,
            ctrl,
            gif_path,
            width=128,
            height=96,
            duration_ms=150,
            wait_ms=0,
        )
        assert out.exists()
        # Chromium launched only ONCE for all 3 frames
        assert state["launch_count"] == 1
        assert len(state["screenshots"]) == 3
        with pil_image.open(out) as gif_img:
            assert gif_img.format == "GIF"
            assert getattr(gif_img, "n_frames", 1) == 3

    def test_export_timeline_gif_rejects_mismatched_widget_snapshots_callback_and_restores_unfiltered(
        self, tmp_path: Path
    ) -> None:
        pil_image = pytest.importorskip("PIL.Image")
        m_a = MapLibreMap(center=[-122.4, 37.8], zoom=10, controls={})
        m_b = MapLibreMap(center=[-122.4, 37.8], zoom=10, controls={})
        ctrl = TimelineController(
            widget=m_a,
            steps=[2020, 2021],
            target_layer="events",
            time_property="year",
            mode="filter",
        )
        # Mismatched widget is rejected before mutating either map
        with pytest.raises(ValueError, match="does not belong"):
            export_timeline_gif(m_b, ctrl, tmp_path / "bad.gif")

        # Callback reusing a single scratch file produces distinct frames via snapshot
        scratch = tmp_path / "shared_scratch.png"
        frame_colors = [(255, 0, 0), (0, 0, 255)]

        def _reuse_scratch(_widget: Any, idx: int, _step: Any, _fp: Path) -> Path:
            img = pil_image.new("RGB", (16, 16), color=frame_colors[idx])
            try:
                img.save(scratch, format="PNG")
            finally:
                img.close()
            return scratch

        initial_calls = list(m_a._js_calls)
        gif_path = tmp_path / "snap.gif"
        export_timeline_gif(m_a, ctrl, gif_path, frame_renderer=_reuse_scratch)

        # Both distinct colors preserved in the GIF frames
        with pil_image.open(gif_path) as gif_img:
            assert getattr(gif_img, "n_frames", 1) == 2
            gif_img.seek(0)
            px0 = gif_img.convert("RGB").getpixel((8, 8))
            gif_img.seek(1)
            px1 = gif_img.convert("RGB").getpixel((8, 8))
            assert px0 != px1

        # Pre-export unfiltered map state is restored (no lingering setFilter or setTimeControlStep)
        assert m_a._js_calls == initial_calls
        assert ctrl.current_index == 0
        assert ctrl._has_applied_step is False
        # _js_method_counter stays monotonic so live frontend calls are never dropped
        counter_after = m_a._js_method_counter
        m_a.call_js_method("setZoom", 12)
        assert m_a._js_calls[-1]["id"] > counter_after

        # Manual filter edit after controller.set_step(0) is preserved across GIF export
        ctrl.set_step(0)
        m_a.set_filter("events", None)
        calls_with_cleared_filter = list(m_a._js_calls)
        export_timeline_gif(
            m_a, ctrl, tmp_path / "manual_filter.gif", frame_renderer=_reuse_scratch
        )
        assert m_a._js_calls == calls_with_cleared_filter
        assert ctrl.current_index == 0


# ---------------------------------------------------------------------------
# Pillar 2: Universal RasterOverlayMixin & explore(xarray_da)
# ---------------------------------------------------------------------------


class TestUniversalRasterOverlayMixin:
    """Tests for RasterOverlayMixin across non-GL and GL backends."""

    def test_add_xarray_across_non_gl_and_gl_backends(self) -> None:
        da = _sample_xarray()

        # LeafletMap -> addImageOverlay
        lm = LeafletMap(controls={})
        lid = lm.add_xarray(da, name="sst-leaflet", colormap="viridis", opacity=0.75)
        assert lid == "sst-leaflet"
        img_calls = [c for c in lm._js_calls if c["method"] == "addImageOverlay"]
        assert len(img_calls) == 1
        assert img_calls[0]["args"][0].startswith("data:image/png;base64,")
        assert img_calls[0]["kwargs"]["bounds"] == [-123.0, 37.0, -121.5, 38.5]
        assert lm._layers["sst-leaflet"]["bounds"] == [-123.0, 37.0, -121.5, 38.5]

        # OpenLayersMap -> addImageLayer with bounds (NOT 4-corner coordinates)
        om = OpenLayersMap(controls={})
        oid = om.add_xarray(da, name="sst-ol", opacity=0.8)
        assert oid == "sst-ol"
        ol_calls = [c for c in om._js_calls if c["method"] == "addImageLayer"]
        assert len(ol_calls) == 1
        assert ol_calls[0]["kwargs"]["bounds"] == [-123.0, 37.0, -121.5, 38.5]
        assert ol_calls[0]["kwargs"]["url"].startswith("data:image/png;base64,")

        # GoogleMapsMap -> addImageOverlay
        gm = GoogleMapsMap(api_key="test-key")
        gid = gm.add_xarray(da, name="sst-gm", opacity=0.7)
        assert gid == "sst-gm"
        gm_calls = [c for c in gm._js_calls if c["method"] == "addImageOverlay"]
        assert len(gm_calls) == 1
        assert gm_calls[0]["kwargs"]["bounds"] == [-123.0, 37.0, -121.5, 38.5]

        # CesiumMap -> addImageryLayer(type='single_tile', bounds=...)
        cm = CesiumMap()
        cid = cm.add_xarray(da, name="sst-cesium", opacity=0.9)
        assert cid == "sst-cesium"
        cm_calls = [c for c in cm._js_calls if c["method"] == "addImageryLayer"]
        assert len(cm_calls) == 1
        assert cm_calls[0]["kwargs"]["type"] == "single_tile"
        assert cm_calls[0]["kwargs"]["bounds"] == [-123.0, 37.0, -121.5, 38.5]
        assert cm_calls[0]["kwargs"]["alpha"] == pytest.approx(0.9)

        # GL backends still work via DataPipelineMixin(RasterOverlayMixin)
        ml = MapLibreMap(controls={})
        ml.add_xarray(da, name="sst-ml")
        ml_calls = [c for c in ml._js_calls if c["method"] == "addImageLayer"]
        assert len(ml_calls) == 1
        assert len(ml_calls[0]["kwargs"]["coordinates"]) == 4

        dg = DeckGLMap(controls={})
        dg.add_xarray(da, name="sst-dg")
        assert any(c["method"] == "addBitmapLayer" for c in dg._js_calls)

    def test_add_band_math_layer_across_non_gl_backends(self) -> None:
        bands = {"red": np.full((4, 4), 0.2), "nir": np.full((4, 4), 0.7)}
        bounds = [-122.5, 37.7, -122.3, 37.9]

        for cls, expected_method in (
            (LeafletMap, "addImageOverlay"),
            (OpenLayersMap, "addImageLayer"),
            (GoogleMapsMap, "addImageOverlay"),
            (CesiumMap, "addImageryLayer"),
        ):
            widget = cls(api_key="k") if cls is GoogleMapsMap else cls()
            lid = widget.add_band_math_layer(
                bands,
                bounds=bounds,
                preset="ndvi",
                name="ndvi-layer",
                fit_bounds=False,
            )
            assert lid == "ndvi-layer"
            assert any(c["method"] == expected_method for c in widget._js_calls)

    def test_search_stac_on_non_gl_backends(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fake_fc = _sample_poly_fc()
        monkeypatch.setattr(
            "anymap_ts.mixins.raster_overlay.search_stac_catalog",
            lambda **_kwargs: fake_fc,
        )

        lm = LeafletMap(controls={})
        res_no_add = lm.search_stac(
            "https://earth-search.aws.element84.com/v1",
            bbox=[-122.5, 37.7, -122.3, 37.9],
            add_footprints=False,
        )
        assert len(res_no_add["features"]) == 1
        assert not any(c["method"] == "addGeoJSON" for c in lm._js_calls)

        res_add = lm.search_stac(
            "https://earth-search.aws.element84.com/v1",
            bbox=[-122.5, 37.7, -122.3, 37.9],
            add_footprints=True,
            name="stac-footprints",
        )
        assert len(res_add["features"]) == 1
        assert any(c["method"] == "addGeoJSON" for c in lm._js_calls)

    def test_raster_overlay_mixin_preserves_original_api_signatures_and_cesium_fly_to(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        da = _sample_xarray()
        # add_xarray preserves `da=` keyword and default opacity=0.85, and rejects unknown kwargs
        ml = MapLibreMap(controls={})
        ml.add_xarray(da=da, name="x-da", fit_bounds=False)
        img_call = [c for c in ml._js_calls if c["method"] == "addImageLayer"][-1]
        assert img_call["kwargs"]["opacity"] == pytest.approx(0.85)
        with pytest.raises(TypeError):
            CesiumMap().add_xarray(da, nonexistent_typo_arg=True)

        # add_band_math_layer preserves positional `expression` before `preset`, colormap="rdylgn", opacity=0.85
        bands = {"red": np.full((4, 4), 0.2), "nir": np.full((4, 4), 0.7)}
        bounds = [-122.5, 37.7, -122.3, 37.9]
        lid = ml.add_band_math_layer(bands, bounds, "nir - red", fit_bounds=False)
        assert lid.startswith("band-math-")
        bm_call = [c for c in ml._js_calls if c["method"] == "addImageLayer"][-1]
        assert bm_call["kwargs"]["opacity"] == pytest.approx(0.85)

        # search_stac preserves positional (collections, datetime) and defaults (limit=20, add_footprints=True)
        seen: dict[str, Any] = {}

        def _capture_stac(**kwargs: Any) -> dict[str, Any]:
            seen.update(kwargs)
            return _sample_poly_fc()

        monkeypatch.setattr(
            "anymap_ts.mixins.raster_overlay.search_stac_catalog", _capture_stac
        )
        cm = CesiumMap()
        cm.search_stac(
            "https://earth-search.aws.element84.com/v1",
            [-122.5, 37.7, -122.3, 37.9],
            ["sentinel-2-l2a"],
            "2024-01-01/2024-12-31",
            fit_bounds=False,
        )
        assert seen["collections"] == ["sentinel-2-l2a"]
        assert seen["datetime"] == "2024-01-01/2024-12-31"
        assert seen["limit"] == 20
        # Cesium add_geojson received flyTo=False translated from fit_bounds=False
        geo_calls = [c for c in cm._js_calls if c["method"] == "addGeoJSON"]
        assert len(geo_calls) == 1
        assert geo_calls[0]["kwargs"]["flyTo"] is False

        # CesiumMap.add_image_overlay validates bounds
        with pytest.raises(ValueError):
            cm.add_image_overlay("data:image/png;base64,AA==", [1.0, 2.0])
        with pytest.raises(ValueError):
            cm.add_image_overlay("data:image/png;base64,AA==", [10.0, 0.0, 5.0, 10.0])

    @pytest.mark.parametrize(
        ("backend", "expected_cls", "expected_method"),
        [
            ("leaflet", LeafletMap, "addImageOverlay"),
            ("openlayers", OpenLayersMap, "addImageLayer"),
            ("googlemaps", GoogleMapsMap, "addImageOverlay"),
            ("cesium", CesiumMap, "addImageryLayer"),
        ],
    )
    def test_explore_xarray_on_non_gl_backends(
        self,
        backend: str,
        expected_cls: type[Any],
        expected_method: str,
    ) -> None:
        da = _sample_xarray()
        import warnings

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            widget = explore(da, backend=backend, basemap=None, name="sst")

        raster_warns = [
            w for w in caught if "does not support raster layers" in str(w.message)
        ]
        assert not raster_warns
        assert isinstance(widget, expected_cls)
        assert any(c["method"] == expected_method for c in widget._js_calls)
        assert any(c["method"] == "fitBounds" for c in widget._js_calls)


# ---------------------------------------------------------------------------
# Pillar 3: Expanded Agentic GIS Tools in MapMcpServer
# ---------------------------------------------------------------------------


class TestExpandedAgenticMcpTools:
    """Tests for search_stac, add_ogc_layer, run_spatial_analysis, export_print_layout, create_storymap."""

    def test_all_five_tools_registered_in_list_tools(self, tmp_path: Path) -> None:
        server = MapMcpServer(workspace_dir=tmp_path)
        names = {t["name"] for t in server.list_tools()}
        expected = {
            "search_stac",
            "add_ogc_layer",
            "run_spatial_analysis",
            "export_print_layout",
            "create_storymap",
        }
        assert expected.issubset(names)

    def test_mcp_search_stac_and_url_security(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        server = MapMcpServer(workspace_dir=tmp_path)
        server.call_tool("create_map", {"map_id": "m1", "backend": "leaflet"})

        monkeypatch.setattr(
            "anymap_ts.mcp_server.search_stac_catalog",
            lambda **kwargs: {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "id": "S2_001",
                        "geometry": _sample_poly_fc()["features"][0]["geometry"],
                        "properties": {"collection": "sentinel-2-l2a"},
                    }
                ],
            },
        )
        # Stub DNS check for synthetic public host if offline
        monkeypatch.setattr(
            "anymap_ts.mcp_server.socket.getaddrinfo",
            lambda host, *_a, **_k: [(2, 1, 6, "", ("93.184.216.34", 0))],
        )

        res = server.call_tool(
            "search_stac",
            {
                "catalog_url": "https://earth-search.aws.element84.com/v1",
                "bbox": [-122.5, 37.7, -122.3, 37.9],
                "collections": ["sentinel-2-l2a"],
                "limit": 5,
                "map_id": "m1",
                "add_footprints": True,
                "name": "s2-footprints",
            },
        )
        assert res["count"] == 1
        assert res["layer_id"] == "s2-footprints"
        assert any(c["method"] == "addGeoJSON" for c in server.maps["m1"]._js_calls)

        # Reject loopback, private IP, metadata, and file:// URLs
        for bad_url in (
            "http://127.0.0.1:8000/v1",
            "http://localhost/v1",
            "http://169.254.169.254/latest",
            "file:///etc/passwd",
        ):
            with pytest.raises(ValueError):
                server.call_tool("search_stac", {"catalog_url": bad_url})

    def test_mcp_add_ogc_layer_and_url_security(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        server = MapMcpServer(workspace_dir=tmp_path)
        server.call_tool("create_map", {"map_id": "m1", "backend": "maplibre"})

        monkeypatch.setattr(
            "anymap_ts.mcp_server.socket.getaddrinfo",
            lambda host, *_a, **_k: [(2, 1, 6, "", ("93.184.216.34", 0))],
        )
        monkeypatch.setattr(
            "anymap_ts.mcp_server.fetch_ogc_features",
            lambda *_a, **_k: _sample_point_fc(),
        )
        monkeypatch.setattr(
            "anymap_ts.mcp_server.fetch_osm_overpass",
            lambda *_a, **_k: _sample_point_fc(),
        )

        res_ogc = server.call_tool(
            "add_ogc_layer",
            {
                "map_id": "m1",
                "source_type": "ogc_features",
                "base_url": "https://demo.pygeoapi.io/master",
                "collection": "lakes",
                "limit": 10,
                "name": "ogc-lakes",
            },
        )
        assert res_ogc["ok"] is True
        assert res_ogc["layer_id"] == "ogc-lakes"
        assert res_ogc["feature_count"] == 1

        res_osm = server.call_tool(
            "add_ogc_layer",
            {
                "map_id": "m1",
                "source_type": "osm_overpass",
                "tags": {"amenity": "cafe"},
                "bbox": [-122.45, 37.75, -122.40, 37.80],
                "name": "sf-cafes",
            },
        )
        assert res_osm["ok"] is True
        assert res_osm["layer_id"] == "sf-cafes"
        assert res_osm["feature_count"] == 1

        # Reject private/loopback URLs for both OGC and Overpass
        with pytest.raises(ValueError):
            server.call_tool(
                "add_ogc_layer",
                {
                    "map_id": "m1",
                    "source_type": "ogc_features",
                    "base_url": "http://127.0.0.1:9000",
                    "collection": "secret",
                },
            )
        with pytest.raises(ValueError):
            server.call_tool(
                "add_ogc_layer",
                {
                    "map_id": "m1",
                    "source_type": "osm_overpass",
                    "tags": {"amenity": "cafe"},
                    "bbox": [-122.45, 37.75, -122.40, 37.80],
                    "endpoint": "http://192.168.1.1/api/interpreter",
                },
            )

    def test_mcp_run_spatial_analysis_all_ops_and_confinement(
        self, tmp_path: Path
    ) -> None:
        pytest.importorskip("geopandas")
        server = MapMcpServer(workspace_dir=tmp_path)
        server.call_tool("create_map", {"map_id": "m1", "backend": "maplibre"})

        pts_file = tmp_path / "pts.geojson"
        pts_file.write_text(json.dumps(_sample_point_fc()), encoding="utf-8")

        # 1. Buffer from workspace file + add to map + write output inside workspace
        buf_res = server.call_tool(
            "run_spatial_analysis",
            {
                "operation": "buffer",
                "data": "pts.geojson",
                "distance_meters": 500,
                "map_id": "m1",
                "name": "sf-buf",
                "output_path": "out/sf_buf.geojson",
            },
        )
        assert buf_res["operation"] == "buffer"
        assert buf_res["feature_count"] == 1
        assert buf_res["layer_id"] == "sf-buf"
        assert (tmp_path / "out" / "sf_buf.geojson").exists()

        # 2. Clip
        clip_res = server.call_tool(
            "run_spatial_analysis",
            {
                "operation": "clip",
                "data": _sample_point_fc(),
                "mask": _sample_poly_fc(),
            },
        )
        assert clip_res["operation"] == "clip"
        assert clip_res["feature_count"] == 1

        # 3. Spatial join
        sj_res = server.call_tool(
            "run_spatial_analysis",
            {
                "operation": "spatial_join",
                "data": _sample_point_fc(),
                "right": _sample_poly_fc(),
                "predicate": "intersects",
            },
        )
        assert sj_res["operation"] == "spatial_join"
        assert sj_res["feature_count"] == 1
        assert sj_res["geojson"]["features"][0]["properties"]["zone"] == "Bay"

        # 4. Viewshed
        dem = [[100.0 for _ in range(5)] for _ in range(5)]
        vs_res = server.call_tool(
            "run_spatial_analysis",
            {
                "operation": "viewshed",
                "elevations": dem,
                "bounds": [-122.45, 37.75, -122.40, 37.80],
                "observer_lng": -122.425,
                "observer_lat": 37.775,
                "observer_height": 10.0,
                "map_id": "m1",
                "name": "sf-viewshed",
            },
        )
        assert vs_res["operation"] == "viewshed"
        assert vs_res["visible_count"] > 0
        assert vs_res["layer_id"] == "sf-viewshed"

        # Workspace path escape rejected on input and output
        with pytest.raises(ValueError, match="escapes configured workspace"):
            server.call_tool(
                "run_spatial_analysis",
                {
                    "operation": "buffer",
                    "data": "../escape.geojson",
                    "distance_meters": 100,
                },
            )
        with pytest.raises(ValueError, match="escapes configured workspace"):
            server.call_tool(
                "run_spatial_analysis",
                {
                    "operation": "buffer",
                    "data": _sample_point_fc(),
                    "distance_meters": 100,
                    "output_path": "../escape_out.geojson",
                },
            )

        # Single Feature, raw Geometry, and empty FeatureCollection inputs
        single_feat = _sample_point_fc()["features"][0]
        feat_buf = server.call_tool(
            "run_spatial_analysis",
            {"operation": "buffer", "data": single_feat, "distance_meters": 250},
        )
        assert feat_buf["feature_count"] == 1

        raw_geom = {"type": "Point", "coordinates": [-122.4194, 37.7749]}
        geom_buf = server.call_tool(
            "run_spatial_analysis",
            {"operation": "buffer", "data": raw_geom, "distance_meters": 250},
        )
        assert geom_buf["feature_count"] == 1

        empty_fc = {"type": "FeatureCollection", "features": []}
        empty_clip = server.call_tool(
            "run_spatial_analysis",
            {"operation": "clip", "data": empty_fc, "mask": _sample_poly_fc()},
        )
        assert empty_clip["feature_count"] == 0
        empty_sj = server.call_tool(
            "run_spatial_analysis",
            {
                "operation": "spatial_join",
                "data": empty_fc,
                "right": _sample_poly_fc(),
                "how": "left",
            },
        )
        assert empty_sj["feature_count"] == 0

        # Empty GeometryCollection and polar geometry outside UTM coverage do not raise
        empty_gc = server.call_tool(
            "run_spatial_analysis",
            {
                "operation": "buffer",
                "data": {"type": "GeometryCollection", "geometries": []},
                "distance_meters": 100,
            },
        )
        assert empty_gc["feature_count"] == 0

        polar_line = server.call_tool(
            "run_spatial_analysis",
            {
                "operation": "buffer",
                "data": {
                    "type": "LineString",
                    "coordinates": [[0.0, 89.9], [1.0, 89.9]],
                },
                "distance_meters": 100,
            },
        )
        assert polar_line["feature_count"] == 1

    def test_mcp_export_print_layout_svg_html_pdf_and_confinement(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        server = MapMcpServer(workspace_dir=tmp_path)
        server.call_tool(
            "create_map",
            {
                "map_id": "m1",
                "backend": "maplibre",
                "center": [-122.4, 37.8],
                "zoom": 11,
                "options": {
                    "style": "https://tiles.example.com/style.json?api_key=SECRET999"
                },
            },
        )
        server.call_tool(
            "create_map",
            {
                "map_id": "m2",
                "backend": "leaflet",
                "center": [-122.4, 37.8],
                "zoom": 11,
            },
        )

        # SVG export
        svg_res = server.call_tool(
            "export_print_layout",
            {
                "map_ids": ["m1", "m2"],
                "output_path": "prints/dual.svg",
                "title": "Bay Comparison",
                "subtitle": "2026 Atlas",
                "columns": 2,
                "north_arrow": True,
                "scale_bar": True,
                "attribution": "Test Attribution",
            },
        )
        assert svg_res["format"] == "svg"
        svg_file = tmp_path / "prints" / "dual.svg"
        assert svg_file.exists()
        svg_text = svg_file.read_text(encoding="utf-8")
        assert "Bay Comparison" in svg_text
        assert "anymap-north-arrow" in svg_text
        assert "anymap-scale-bar" in svg_text

        # HTML export with duplicate map_ids redacts output AND restores original widget state
        html_res = server.call_tool(
            "export_print_layout",
            {
                "map_ids": ["m1", "m1"],
                "output_path": "prints/single.html",
                "format": "html",
                "title": "Sanitized Print",
            },
        )
        assert html_res["format"] == "html"
        html_text = (tmp_path / "prints" / "single.html").read_text(encoding="utf-8")
        assert "Sanitized Print" in html_text
        assert "SECRET999" not in html_text
        # Original secret still intact on the live widget after duplicate-ID export
        assert "SECRET999" in str(server.maps["m1"].style)

        # Standalone provider credential traits (e.g. Cesium access_token) are redacted in HTML & restored
        cesium_w = CesiumMap(access_token="CESIUM_TOKEN_SECRET_42")
        server.maps["c1"] = cesium_w
        server.call_tool(
            "export_print_layout",
            {
                "map_id": "c1",
                "output_path": "prints/cesium.html",
                "format": "html",
                "title": "Cesium Print",
            },
        )
        cesium_html = (tmp_path / "prints" / "cesium.html").read_text(encoding="utf-8")
        assert "CESIUM_TOKEN_SECRET_42" not in cesium_html
        assert cesium_w.access_token == "CESIUM_TOKEN_SECRET_42"

        # Cesium fit_bounds=False translates to flyTo=False via _add_geojson_to_widget
        MapMcpServer._add_geojson_to_widget(
            cesium_w, _sample_point_fc(), name="pts", fit_bounds=False
        )
        c_geo = [c for c in cesium_w._js_calls if c["method"] == "addGeoJSON"][-1]
        assert c_geo["kwargs"]["flyTo"] is False

        # PDF export via mocked HeadlessRenderer Playwright (clamps huge dimensions & preserves capture tokens)
        fake_mod, pdf_state = _make_fake_playwright()
        monkeypatch.setitem(sys.modules, "playwright.sync_api", fake_mod)
        pdf_res = server.call_tool(
            "export_print_layout",
            {
                "map_id": "m1",
                "output_path": "prints/single.pdf",
                "format": "pdf",
                "title": "PDF Layout",
                "width": 999999,
                "height": 999999,
            },
        )
        assert pdf_res["format"] == "pdf"
        assert (tmp_path / "prints" / "single.pdf").read_bytes().startswith(b"%PDF-")
        assert pdf_state["pdfs"][-1][1]["width"] == "4096px"
        assert pdf_state["pdfs"][-1][1]["height"] == "4096px"
        assert len(pdf_state["route_handlers"]) >= 1

        # Workspace path escape rejected
        with pytest.raises(ValueError, match="escapes configured workspace"):
            server.call_tool(
                "export_print_layout",
                {
                    "map_id": "m1",
                    "output_path": "../outside.svg",
                },
            )

    def test_mcp_create_storymap_file_inline_and_security(self, tmp_path: Path) -> None:
        server = MapMcpServer(workspace_dir=tmp_path)
        server.call_tool(
            "create_map",
            {
                "map_id": "m1",
                "backend": "maplibre",
                "center": [-122.42, 37.77],
                "zoom": 12,
                "options": {
                    "style": "https://tiles.example.com/style.json?token=SUPERSECRET"
                },
            },
        )

        chapters = [
            {
                "id": "start",
                "title": "Golden Gate",
                "description": "Opening chapter.",
                "center": [-122.4783, 37.8199],
                "zoom": 13.5,
            },
            {
                "id": "downtown",
                "title": "Embarcadero",
                "description": "Waterfront view.",
                "center": [-122.393, 37.795],
                "zoom": 14.0,
                "alignment": "right",
            },
        ]

        # File export inside workspace
        res_file = server.call_tool(
            "create_storymap",
            {
                "map_id": "m1",
                "title": "SF Story",
                "subtitle": "Two Stops",
                "theme": "light",
                "chapters": chapters,
                "output_path": "stories/sf.html",
            },
        )
        assert res_file["chapter_count"] == 2
        story_path = tmp_path / "stories" / "sf.html"
        assert story_path.exists()
        story_html = story_path.read_text(encoding="utf-8")
        assert "IntersectionObserver" in story_html
        assert "Golden Gate" in story_html
        assert "SUPERSECRET" not in story_html

        # Inline JSON-RPC response places HTML in content text without duplicating in structuredContent
        rpc = server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 99,
                "method": "tools/call",
                "params": {
                    "name": "create_storymap",
                    "arguments": {
                        "map_id": "m1",
                        "title": "Inline Story",
                        "chapters": chapters,
                    },
                },
            }
        )
        assert rpc is not None
        assert "html" not in rpc["result"]["structuredContent"]
        assert rpc["result"]["structuredContent"]["chapter_count"] == 2
        assert "Inline Story" in rpc["result"]["content"][0]["text"]

        # Reject workspace path escape
        with pytest.raises(ValueError, match="escapes configured workspace"):
            server.call_tool(
                "create_storymap",
                {
                    "map_id": "m1",
                    "chapters": chapters,
                    "output_path": "../escape_story.html",
                },
            )

        # Reject malicious, SVG data URI, or private-network chapter image URLs
        for bad_img in (
            "file:///etc/passwd",
            "javascript:alert(1)",
            "http://127.0.0.1:8080/img.png",
            "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=",
        ):
            with pytest.raises(ValueError):
                server.call_tool(
                    "create_storymap",
                    {
                        "map_id": "m1",
                        "chapters": [{"title": "Bad", "image": bad_img}],
                    },
                )

        # Chapter image URL with trailing token redacts cleanly without breaking HTML attributes
        img_story = server.call_tool(
            "create_storymap",
            {
                "map_id": "m1",
                "title": "Token Img Story",
                "chapters": [
                    {
                        "title": "Chapter 1",
                        "image": "https://cdn.example.com/photo.jpg?token=IMGSECRET",
                    }
                ],
            },
        )
        assert "IMGSECRET" not in img_story["html"]
        assert '" alt="Chapter 1"' in img_story["html"]

        # Standalone provider traits (e.g. Cesium access_token) redacted in create_storymap & restored
        cesium_w = CesiumMap(access_token="CESIUM_STORY_SECRET")
        server.maps["c1"] = cesium_w
        story_res = server.call_tool(
            "create_storymap",
            {"map_id": "c1", "title": "Cesium Story", "chapters": chapters},
        )
        assert "CESIUM_STORY_SECRET" not in story_res["html"]
        assert cesium_w.access_token == "CESIUM_STORY_SECRET"

    def test_mcp_stac_and_ogc_block_ssrf_redirects(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from anymap_ts._http_security import _ValidatingRedirectHandler

        server = MapMcpServer(workspace_dir=tmp_path)
        server.call_tool("create_map", {"map_id": "m1", "backend": "maplibre"})

        monkeypatch.setattr(
            "anymap_ts._http_security.socket.getaddrinfo",
            lambda host, *_a, **_k: [(2, 1, 6, "", ("93.184.216.34", 0))],
        )

        class _RedirectOpener:
            def __init__(self, handler: _ValidatingRedirectHandler) -> None:
                self._handler = handler

            def open(self, req: Any, timeout: float = 30.0) -> Any:
                self._handler.redirect_request(
                    req, None, 302, "Found", {}, "http://127.0.0.1:8080/internal"
                )
                raise AssertionError("redirect validator should have raised ValueError")

        monkeypatch.setattr(
            "anymap_ts._http_security.build_opener",
            lambda handler: _RedirectOpener(handler),
        )

        with pytest.raises(ValueError, match="loopback or internal"):
            server.call_tool(
                "search_stac",
                {"catalog_url": "https://stac.example.com/v1"},
            )

        with pytest.raises(ValueError, match="loopback or internal"):
            server.call_tool(
                "add_ogc_layer",
                {
                    "map_id": "m1",
                    "source_type": "ogc_features",
                    "base_url": "https://ogc.example.com",
                    "collection": "lakes",
                },
            )
