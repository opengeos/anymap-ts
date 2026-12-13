"""Regression tests for PR 2: Core Correctness Bugs."""

from __future__ import annotations

import asyncio
import datetime
import hashlib
import json
import math
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np
import pytest

from anymap_ts import DeckGLMap, MapboxMap, MapLibreMap
from anymap_ts.adapters import _colorize_2d_array, xarray_to_image_overlay
from anymap_ts.analysis import (
    _haversine_m,
    buffer_features,
    clip_features,
    inspect_raster_point,
    spatial_join,
    viewshed_analysis,
)
from anymap_ts.basemaps import get_basemap_url, get_maplibre_style
from anymap_ts.cli import OFFLINE_ASSET_CATALOG
from anymap_ts.cli import main as cli_main
from anymap_ts.export import build_cartographic_html, export_map_image
from anymap_ts.geoarrow import _parse_rgba, pack_geoarrow_points, table_to_arrow_ipc
from anymap_ts.print_composer import PrintLayout, _resolved_bounds_for_map
from anymap_ts.raster_math import compute_band_math, compute_hillshade, compute_slope
from anymap_ts.static_server import start_static_server, stop_static_server
from anymap_ts.streaming import StreamLayerHandle, normalize_stream_feature
from anymap_ts.styling import (
    bivariate_choropleth,
    flow_map_style,
    graduated_style,
)
from anymap_ts.timeline import TimelineController, export_animation
from anymap_ts.utils import (
    compute_breaks,
    get_bounds,
    get_choropleth_colors,
    infer_layer_type,
)
from anymap_ts.vector_tiles import (
    _layers_registry,
    _SpatialLayerIndex,
    should_auto_vector_tile,
    stop_vector_tile_server,
)

# ===========================================================================
# 1. Hillshade azimuth & input guards
# ===========================================================================


def test_hillshade_azimuth_illuminates_nw_facing_slope_from_315():
    """A NW-facing slope lit from azimuth=315 must have maximum illumination."""
    rows, cols = np.mgrid[0:6, 0:6].astype(np.float64)
    # Elevation increases toward SE (+row, +col) => slope faces NW (315 deg)
    nw_slope_dem = (rows + cols) * 10.0
    # Elevation increases toward NW (-row, -col) => slope faces SE (135 deg)
    se_slope_dem = -(rows + cols) * 10.0

    hs_nw = compute_hillshade(
        nw_slope_dem, azimuth=315.0, altitude=45.0, cell_size=10.0
    )
    hs_se = compute_hillshade(
        se_slope_dem, azimuth=315.0, altitude=45.0, cell_size=10.0
    )

    # Interior pixels have exact gradient dx=1, dy=1 -> slope=atan(sqrt(2))
    expected_slope = math.atan(math.hypot(1.0, 1.0))
    alt_rad = math.radians(45.0)
    expected_max = (
        math.sin(alt_rad) * math.cos(expected_slope)
        + math.cos(alt_rad) * math.sin(expected_slope) * 1.0
    )
    assert hs_nw[2, 2] == pytest.approx(expected_max, abs=1e-6)
    assert hs_nw[2, 2] > hs_se[2, 2]


def test_raster_math_input_validation():
    with pytest.raises(ValueError, match="2D array"):
        compute_hillshade(np.array([1.0, 2.0, 3.0]))
    with pytest.raises(ValueError, match="2D array"):
        compute_hillshade(np.ones((1, 4)))
    with pytest.raises(ValueError, match="cell_size"):
        compute_hillshade(np.ones((3, 3)), cell_size=0.0)
    with pytest.raises(ValueError, match="cell_size"):
        compute_slope(np.ones((3, 3)), cell_size=-5.0)
    with pytest.raises(ValueError, match="2D array"):
        compute_slope(np.ones((4, 1)))
    with pytest.raises(ValueError, match="bands"):
        compute_band_math({}, preset="hillshade")


# ===========================================================================
# 2. Adapters, Base, PrintLayout, Export, CLI, Static Server
# ===========================================================================


def test_adapters_falsy_zero_vmin_vmax_and_band_index_validation():
    arr = np.array([[-10.0, -5.0], [-2.0, 0.0]], dtype=float)
    # vmax=0.0 must not fall back to 1.0
    rgba_zero_max = _colorize_2d_array(
        arr, "viridis", vmin=-10.0, vmax=0.0, nodata=None
    )
    rgba_one_max = _colorize_2d_array(arr, "viridis", vmin=-10.0, vmax=1.0, nodata=None)
    # Value 0.0 maps to top of ramp when vmax=0.0, not 10/11 when vmax=1.0
    assert not np.array_equal(rgba_zero_max[1, 1], rgba_one_max[1, 1])

    class _FakeCoord:
        def __init__(self, vals: list[float]) -> None:
            self.values = np.asarray(vals, dtype=float)

    class _FakeDA:
        def __init__(self, data: np.ndarray) -> None:
            self.values = data
            self.coords = {"x": _FakeCoord([0.0, 1.0]), "y": _FakeCoord([0.0, 1.0])}

    da3 = _FakeDA(np.zeros((2, 2, 2), dtype=float))
    with pytest.raises(ValueError, match="out of range"):
        xarray_to_image_overlay(da3, indexes=0)
    with pytest.raises(ValueError, match="out of range"):
        xarray_to_image_overlay(da3, indexes=3)
    with pytest.raises(ValueError, match="out of range"):
        xarray_to_image_overlay(da3, indexes=[0, 1])
    with pytest.raises(ValueError, match="empty"):
        xarray_to_image_overlay(da3, indexes=[])
    # numpy integer and ndarray indexes work cleanly
    assert xarray_to_image_overlay(da3, indexes=np.int64(1))[0].startswith(
        "data:image/png"
    )
    assert xarray_to_image_overlay(da3, indexes=np.array([1, 2]))[0].startswith(
        "data:image/png"
    )


def test_base_compaction_viewstate_and_remove_stream():
    m = MapLibreMap(center=[10.0, 20.0], zoom=8.0, controls={}, auto_compact=True)

    # Preserve addGeoJSON when another surviving layer references its source
    m.call_js_method(
        "addGeoJSON",
        name="base-vec",
        data={"type": "FeatureCollection", "features": []},
    )
    m.call_js_method(
        "addLayer",
        id="overlay-outline",
        type="line",
        source="base-vec-source",
    )
    m.call_js_method("removeLayer", "base-vec")
    methods = [c["method"] for c in m._js_calls]
    assert "addGeoJSON" in methods

    # Prune _no_html_fallback_call_ids on auto-compact and explicit compact_js_calls
    m.call_js_method_binary("addGeoArrowLayer", [b"\x01\x02"], id="ga-1")
    cid = m._js_calls[-1]["id"]
    m._no_html_fallback_call_ids.add(cid)
    m.call_js_method("removeGeoArrowLayer", "ga-1")
    assert cid not in m._no_html_fallback_call_ids
    assert cid not in m._binary_replay_buffers

    m2 = MapLibreMap(controls={}, auto_compact=False)
    m2.call_js_method_binary("addGeoArrowLayer", [b"\x01\x02"], id="ga-2")
    cid2 = m2._js_calls[-1]["id"]
    m2._no_html_fallback_call_ids.add(cid2)
    m2._js_calls.append(
        {
            "id": cid2 + 1,
            "method": "removeGeoArrowLayer",
            "args": ["ga-2"],
            "kwargs": {},
        }
    )
    m2.compact_js_calls()
    assert cid2 not in m2._no_html_fallback_call_ids

    # Panning updates current_center alone; zoom stays initial until current_zoom syncs
    m.current_center = [12.0, 34.0]
    assert m.viewstate["zoom"] == 8.0

    # viewstate preserves explicit current_zoom == 0.0 once synced, including inside observers
    observed_zooms: list[float] = []
    m.observe(
        lambda _chg: observed_zooms.append(m.viewstate["zoom"]), names=["current_zoom"]
    )
    m.current_zoom = 3.0
    assert observed_zooms == [3.0]
    m.current_zoom = 0.0
    assert m.viewstate["zoom"] == 0.0

    m_sync = MapLibreMap(center=[10.0, 20.0], zoom=8.0, controls={})
    m_sync.current_center = [12.0, 34.0]
    assert m_sync.viewstate["zoom"] == 8.0
    sync_observed: list[float] = []
    m_sync.observe(
        lambda _chg: sync_observed.append(m_sync.viewstate["zoom"]),
        names=["current_zoom"],
    )
    m_sync.set_state({"current_zoom": 4.0})
    assert sync_observed == [4.0]
    m_sync.set_state({"current_zoom": 0.0})
    assert m_sync.viewstate["zoom"] == 0.0

    # Targetless calls for non-setTimeControlStep single-key methods are NOT coalesced together
    m.call_js_method("setVisibility", layer="l1", visible=True)
    m.call_js_method("setVisibility", layer="l2", visible=False)
    vis_calls = [c for c in m._js_calls if c["method"] == "setVisibility"]
    assert len(vis_calls) == 2
    assert (
        len([c for c in m._get_compacted_js_calls() if c["method"] == "setVisibility"])
        == 2
    )

    # removeStreamLayer namespace + setTimeControlStep coalescing
    assert m._REMOVE_METHOD_NAMESPACES["removeStreamLayer"] == "layer"
    assert "setTimeControlStep" in m._COALESCE_SINGLE_KEY_METHODS
    m.call_js_method("addStreamLayer", id="live-1")
    m.call_js_method("removeStreamLayer", id="live-1")
    assert not any(
        c["method"] == "addStreamLayer" and c["kwargs"].get("id") == "live-1"
        for c in m._js_calls
    )
    m.call_js_method("setTimeControlStep", index=0, value="t0", label="t0")
    m.call_js_method("setTimeControlStep", index=1, value="t1", label="t1")
    m.call_js_method("setTimeControlStep", index=2, value="t2", label="t2")
    step_calls = [c for c in m._js_calls if c["method"] == "setTimeControlStep"]
    assert len(step_calls) == 1
    assert step_calls[0]["kwargs"]["index"] == 2


def test_print_layout_bounds_and_pdf_in_running_event_loop(tmp_path: Path):
    m = MapLibreMap(center=[-122.4, 37.8], zoom=12.0, controls={})
    layout = PrintLayout(m, title="Test Layout")
    assert layout._resolved_bounds() == _resolved_bounds_for_map(m, None)

    out_pdf = tmp_path / "layout.pdf"
    captured_args: dict[str, Any] = {}

    def fake_render(
        html_path: Path,
        out_path: Path,
        width: int,
        height: int,
        device_scale_factor: float,
        wait_ms: int,
        as_pdf: bool,
    ) -> tuple[bool, str]:
        captured_args["as_pdf"] = as_pdf
        captured_args["width"] = width
        captured_args["height"] = height
        out_path.write_bytes(b"%PDF-1.4\n%mock\n")
        return True, ""

    async def _run_inside_loop() -> Path:
        with patch(
            "anymap_ts.export._render_via_playwright_python", side_effect=fake_render
        ):
            return layout.to_pdf(out_pdf)

    res = asyncio.run(_run_inside_loop())
    assert res == out_pdf.resolve()
    assert out_pdf.read_bytes().startswith(b"%PDF-1.4")
    assert captured_args == {"as_pdf": True, "width": 1000, "height": 700}

    # If self.to_html() raises, to_pdf falls back to WeasyPrint vector rendering
    fallback_pdf = tmp_path / "fallback.pdf"
    fake_weasy = type(
        "_FakeWeasy",
        (),
        {
            "HTML": staticmethod(
                lambda string: type(
                    "_Doc",
                    (),
                    {
                        "write_pdf": lambda _self, p: Path(p).write_bytes(
                            b"%PDF-1.4\n%weasy\n"
                        )
                    },
                )()
            )
        },
    )
    import sys

    with (
        patch.object(layout, "to_html", side_effect=OSError("missing bundle")),
        patch.dict(sys.modules, {"weasyprint": fake_weasy}),
    ):
        res_fb = layout.to_pdf(fallback_pdf)
    assert res_fb == fallback_pdf.resolve()
    assert fallback_pdf.read_bytes().startswith(b"%PDF-1.4\n%weasy")


def test_export_build_html_last_body_and_real_webp(tmp_path: Path):
    raw = (
        "<html><body>"
        "<script>const s = '</body>';</script>"
        "<div id='map'></div>"
        "</body></html>"
    )
    out_html = build_cartographic_html(raw, title="My Title")
    assert out_html.index("const s = '</body>';") < out_html.index("anymap-print-title")
    assert out_html.rindex("anymap-print-title") < out_html.rindex("</body>")

    from PIL import Image

    m = MapLibreMap(controls={})
    webp_out = tmp_path / "map.webp"

    def fake_pw(
        html_path: Path,
        capture_path: Path,
        width: int,
        height: int,
        scale: float,
        wait_ms: int,
        as_pdf: bool,
    ) -> tuple[bool, str]:
        img = Image.new("RGBA", (16, 16), (255, 0, 0, 255))
        img.save(capture_path, format="PNG")
        return True, ""

    with patch("anymap_ts.export._render_via_playwright_python", side_effect=fake_pw):
        export_map_image(m, webp_out, width=16, height=16)

    raw_bytes = webp_out.read_bytes()
    assert raw_bytes[:4] == b"RIFF"
    assert raw_bytes[8:12] == b"WEBP"


def test_cli_duckdb_1_32_catalog_and_serve_finally(monkeypatch: pytest.MonkeyPatch):
    duck_files = OFFLINE_ASSET_CATALOG["duckdb"]["files"]
    for rel, spec in duck_files.items():
        assert "@duckdb/duckdb-wasm@1.32.0/" in spec["url"]
        assert len(spec["sha256"]) == 64

    # Verify against local node_modules only when installed version matches catalog (1.32.0)
    nm_root = (
        Path(__file__).resolve().parents[2] / "node_modules" / "@duckdb" / "duckdb-wasm"
    )
    pkg_json = nm_root / "package.json"
    if (
        pkg_json.exists()
        and json.loads(pkg_json.read_text(encoding="utf-8")).get("version") == "1.32.0"
    ):
        mapping = {
            "duckdb/package.json": nm_root / "package.json",
            "duckdb/duckdb-mvp.wasm": nm_root / "dist" / "duckdb-mvp.wasm",
            "duckdb/duckdb-browser-mvp.worker.js": nm_root
            / "dist"
            / "duckdb-browser-mvp.worker.js",
            "duckdb/duckdb-eh.wasm": nm_root / "dist" / "duckdb-eh.wasm",
            "duckdb/duckdb-browser-eh.worker.js": nm_root
            / "dist"
            / "duckdb-browser-eh.worker.js",
        }
        for rel, local_file in mapping.items():
            actual = hashlib.sha256(local_file.read_bytes()).hexdigest()
            assert duck_files[rel]["sha256"] == actual

    import anymap_ts.static_server as ss

    stopped = {"called": False}
    monkeypatch.setattr(
        ss, "start_static_server", lambda *a, **k: "http://127.0.0.1:9999"
    )
    monkeypatch.setattr(
        ss, "stop_static_server", lambda: stopped.__setitem__("called", True)
    )
    monkeypatch.setattr(
        "time.sleep", lambda _s: (_ for _ in ()).throw(RuntimeError("boom"))
    )
    with pytest.raises(RuntimeError, match="boom"):
        cli_main(["serve", "."])
    assert stopped["called"] is True


def test_static_server_pmtiles_json_and_http_range(tmp_path: Path):
    (tmp_path / "sample.pmtiles").write_bytes(b"0123456789abcdef")
    (tmp_path / "manifest.json").write_text('{"ok": true}', encoding="utf-8")

    stop_static_server()
    try:
        base = start_static_server(tmp_path, allow_custom_dir=True)
        # .json is allowed and advertises Accept-Ranges
        with urllib.request.urlopen(f"{base}/manifest.json") as resp:
            assert resp.status == 200
            assert resp.headers.get("Accept-Ranges") == "bytes"
            assert json.loads(resp.read().decode("utf-8")) == {"ok": True}

        # .pmtiles range request returns 206 Partial Content
        req = urllib.request.Request(
            f"{base}/sample.pmtiles", headers={"Range": "bytes=2-5"}
        )
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 206
            assert resp.headers.get("Content-Range") == "bytes 2-5/16"
            assert resp.read() == b"2345"

        # Suffix range
        req_suffix = urllib.request.Request(
            f"{base}/sample.pmtiles", headers={"Range": "bytes=-4"}
        )
        with urllib.request.urlopen(req_suffix) as resp:
            assert resp.status == 206
            assert resp.headers.get("Content-Range") == "bytes 12-15/16"
            assert resp.read() == b"cdef"

        # Unsatisfiable range returns 416
        req_oob = urllib.request.Request(
            f"{base}/sample.pmtiles", headers={"Range": "bytes=100-200"}
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(req_oob)
        assert exc_info.value.code == 416
        assert exc_info.value.headers.get("Content-Range") == "bytes */16"

        # Multi-range, malformed, and overlong ranges are ignored per RFC 9110 -> 200
        for bad_range in ("bytes=0-1,3-4", "bytes=-", f"bytes=0-{'9' * 5000}"):
            req_bad = urllib.request.Request(
                f"{base}/sample.pmtiles", headers={"Range": bad_range}
            )
            with urllib.request.urlopen(req_bad) as resp:
                assert resp.status == 200
                assert resp.read() == b"0123456789abcdef"

        # If-Range with stale date ignores Range -> 200; matching Last-Modified -> 206
        with urllib.request.urlopen(f"{base}/sample.pmtiles") as full_resp:
            last_mod = full_resp.headers.get("Last-Modified")
        assert last_mod is not None
        req_stale = urllib.request.Request(
            f"{base}/sample.pmtiles",
            headers={
                "Range": "bytes=2-5",
                "If-Range": "Wed, 21 Oct 2015 07:28:00 GMT",
            },
        )
        with urllib.request.urlopen(req_stale) as resp:
            assert resp.status == 200
            assert resp.read() == b"0123456789abcdef"
        req_match = urllib.request.Request(
            f"{base}/sample.pmtiles",
            headers={"Range": "bytes=2-5", "If-Range": last_mod},
        )
        with urllib.request.urlopen(req_match) as resp:
            assert resp.status == 206
            assert resp.read() == b"2345"

        # If-Range with huge year falls back cleanly to 200 instead of raising OverflowError
        req_overflow = urllib.request.Request(
            f"{base}/sample.pmtiles",
            headers={
                "Range": "bytes=2-5",
                "If-Range": "Wed, 21 Oct 9999999999999999999999 07:28:00 GMT",
            },
        )
        with urllib.request.urlopen(req_overflow) as resp:
            assert resp.status == 200
            assert resp.read() == b"0123456789abcdef"

        # If-Modified-Since matching Last-Modified returns 304 even with Range header
        req_ims = urllib.request.Request(
            f"{base}/sample.pmtiles",
            headers={"Range": "bytes=2-5", "If-Modified-Since": last_mod},
        )
        with pytest.raises(urllib.error.HTTPError) as ims_exc:
            urllib.request.urlopen(req_ims)
        assert ims_exc.value.code == 304

        # HEAD ignores Range per RFC 9110 section 14.2
        req_head = urllib.request.Request(
            f"{base}/sample.pmtiles",
            headers={"Range": "bytes=2-5"},
            method="HEAD",
        )
        with urllib.request.urlopen(req_head) as resp:
            assert resp.status == 200
            assert resp.headers.get("Content-Length") == "16"

        # Hidden dot-segments are rejected with 403
        hidden_dir = tmp_path / ".vscode"
        hidden_dir.mkdir()
        (hidden_dir / "settings.json").write_text('{"secret": 1}', encoding="utf-8")
        with pytest.raises(urllib.error.HTTPError) as hidden_exc:
            urllib.request.urlopen(f"{base}/.vscode/settings.json")
        assert hidden_exc.value.code == 403

        # Symlink escaping serving directory is rejected on normal GET and Range GET
        outside = tmp_path.parent / f"outside_{tmp_path.name}.json"
        outside.write_text('{"cred": "no"}', encoding="utf-8")
        link = tmp_path / "escape.json"
        link.symlink_to(outside)
        try:
            with pytest.raises(urllib.error.HTTPError) as sym_exc:
                urllib.request.urlopen(f"{base}/escape.json")
            assert sym_exc.value.code == 403
            req_sym_range = urllib.request.Request(
                f"{base}/escape.json", headers={"Range": "bytes=0-4"}
            )
            with pytest.raises(urllib.error.HTTPError) as sym_range_exc:
                urllib.request.urlopen(req_sym_range)
            assert sym_range_exc.value.code == 403
        finally:
            outside.unlink(missing_ok=True)
    finally:
        stop_static_server()


# ===========================================================================
# 3. Utility, Mixin & Backend Edge-Case Fixes
# ===========================================================================


def test_utils_edge_cases():
    gpd = pytest.importorskip("geopandas")
    empty_gdf = gpd.GeoDataFrame({"geometry": []}, crs="EPSG:4326")
    assert get_bounds(empty_gdf) is None

    assert infer_layer_type({"type": "Feature", "geometry": None}) == "circle"
    assert (
        infer_layer_type(
            {
                "type": "FeatureCollection",
                "features": [
                    {"type": "Feature", "geometry": None},
                    {
                        "type": "Feature",
                        "geometry": {"type": "Polygon", "coordinates": []},
                    },
                ],
            }
        )
        == "fill"
    )

    with pytest.raises(ValueError):
        get_choropleth_colors("viridis", 0)
    with pytest.raises(ValueError):
        compute_breaks([1.0, 2.0], "quantile", 0)
    with pytest.raises(ValueError):
        compute_breaks([float("nan"), float("inf")], "quantile", 3)

    breaks = compute_breaks(
        [float("nan"), 1.0, 2.0, 3.0, float("inf")], "equal_interval", 2
    )
    assert breaks == [1.0, 2.0, 3.0]


def test_geoarrow_isfinite_rgba_clamping_and_custom_geom_col():
    assert _parse_rgba("#zzzzzz") == (51, 136, 255, 210)
    assert _parse_rgba([-10, 300, 128, 999]) == (0, 255, 128, 255)

    # GeoJSON with NaN/Inf points filtered out
    fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [1.0, 2.0]},
                "properties": {},
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [float("nan"), 2.0]},
                "properties": {},
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [1.0, float("inf")]},
                "properties": {},
            },
        ],
    }
    meta, _ = pack_geoarrow_points(fc)
    assert meta["length"] == 1

    # List of dicts and tuples with non-finite coords filtered out
    meta_d, _ = pack_geoarrow_points(
        [{"lng": 1.0, "lat": 2.0}, {"lng": float("nan"), "lat": 3.0}]
    )
    assert meta_d["length"] == 1
    meta_t, _ = pack_geoarrow_points([(1.0, 2.0), (float("inf"), 3.0)])
    assert meta_t["length"] == 1

    # GeoDataFrame with custom active geometry column name
    gpd = pytest.importorskip("geopandas")
    pytest.importorskip("pyarrow")
    from shapely.geometry import Point

    gdf = gpd.GeoDataFrame(
        {"val": [1], "geom": [Point(-122.4, 37.8)]}, geometry="geom", crs="EPSG:4326"
    )
    ipc_bytes = table_to_arrow_ipc(gdf)
    assert len(ipc_bytes) > 0

    # Ordinary pandas DataFrame with a 'geometry' column stays on Arrow/pandas path
    import pandas as pd

    plain_df = pd.DataFrame({"geometry": [b"abc"], "value": [1]})
    plain_ipc = table_to_arrow_ipc(plain_df)
    assert len(plain_ipc) > 0


def test_analysis_edge_cases():
    # Antipodal points must not raise math domain error
    d = _haversine_m(0.0, 0.0, 180.0, 0.0)
    assert math.isfinite(d) and d > 20_000_000

    # Single Feature accepted in buffer_features, clip_features, spatial_join
    pt_feat = {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [-122.4, 37.8]},
        "properties": {"id": 1},
    }
    poly_feat = {
        "type": "Feature",
        "geometry": {
            "type": "Polygon",
            "coordinates": [
                [[-123, 37], [-122, 37], [-122, 38], [-123, 38], [-123, 37]]
            ],
        },
        "properties": {"zone": "bay"},
    }
    assert len(buffer_features(pt_feat, 100.0)["features"]) == 1
    assert len(clip_features(pt_feat, poly_feat)["features"]) == 1
    joined = spatial_join(pt_feat, poly_feat)
    assert len(joined["features"]) == 1
    assert joined["features"][0]["properties"]["zone"] == "bay"

    empty_fc: dict[str, Any] = {"type": "FeatureCollection", "features": []}
    assert spatial_join(pt_feat, empty_fc, how="inner")["features"] == []
    left_joined = spatial_join(pt_feat, empty_fc, how="left")
    assert len(left_joined["features"]) == 1
    assert left_joined["features"][0]["properties"]["id"] == 1
    right_joined = spatial_join(empty_fc, poly_feat, how="right")
    assert len(right_joined["features"]) == 1
    assert right_joined["features"][0]["properties"]["zone"] == "bay"

    with pytest.raises(ValueError, match="radius_m"):
        viewshed_analysis(0.0, 0.0, 10.0, lambda x, y: 0.0, radius_m=0.0)

    # Projected xarray DataArray reprojection in inspect_raster_point
    xr = pytest.importorskip("xarray")
    pytest.importorskip("rioxarray")

    # Web Mercator coords for (lng=0, lat=0) -> (0, 0), and (lng=1, lat=0) -> (~111319.5, 0)
    da = xr.DataArray(
        np.array([[10.0, 42.0], [20.0, 30.0]]),
        dims=("y", "x"),
        coords={"y": [0.0, 111319.5], "x": [0.0, 111319.5]},
    )
    da = da.rio.write_crs("EPSG:3857")
    res = inspect_raster_point(da, lng=1.0, lat=0.0)
    assert res["values"] == [42.0]


def test_timeline_validation_and_animation(tmp_path: Path):
    m = MapLibreMap(controls={})
    with pytest.raises(ValueError, match="labels length"):
        TimelineController(m, steps=[1, 2, 3], labels=["a", "b"])
    # Empty labels list falls back to stringified steps
    tc_empty = TimelineController(m, steps=[1, 2], labels=[])
    assert tc_empty.labels == ["1", "2"]

    from PIL import Image

    p1 = tmp_path / "f1.png"
    p2 = tmp_path / "f2.png"
    Image.new("RGB", (8, 8), (255, 0, 0)).save(p1)
    Image.new("RGB", (8, 8), (0, 0, 255)).save(p2)
    gif_out = tmp_path / "anim.gif"
    export_animation([p1, p2], gif_out, fps=5.0)
    assert gif_out.exists()
    assert gif_out.read_bytes()[:6] in (b"GIF87a", b"GIF89a")


def test_streaming_omits_null_id_and_guards_nonfinite_trails():
    feat = normalize_stream_feature({"lng": -122.4, "lat": 37.8, "name": "a"})
    assert feat is not None
    assert "id" not in feat

    feat_raw = normalize_stream_feature(
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [1.0, 2.0]},
            "properties": {},
        }
    )
    assert feat_raw is not None
    assert "id" not in feat_raw

    m = MapLibreMap(controls={})
    handle = StreamLayerHandle(m, "s1", trail_length=5, id_field="unit")
    accepted = handle.push(
        [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [float("nan"), 1.0]},
                "properties": {"unit": "u1"},
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": ["bad", 1.0]},
                "properties": {"unit": "u2"},
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [10.0, 20.0]},
                "properties": {"unit": "u3"},
            },
        ]
    )
    assert accepted == 1
    assert "u1" not in handle._by_id and "u1" not in handle._trails
    assert "u2" not in handle._by_id and "u2" not in handle._trails
    assert "u3" in handle._by_id and handle._trails["u3"][0] == [10.0, 20.0]


def test_styling_guards():
    fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [0, 0]},
                "properties": {"v": 10},
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [1, 1]},
                "properties": {"v": 20},
            },
        ],
    }
    # Simulate classifier returning fewer breaks than k+1
    with patch("anymap_ts.styling.compute_breaks", return_value=[10.0, 20.0]):
        paint, legend = graduated_style(fc, "v", k=5)
        assert len(legend) == 1
        assert "circle-color" in paint

    with pytest.raises(ValueError, match="n between 1 and 3"):
        bivariate_choropleth(fc, "v", "v", n=4)

    with pytest.raises(ValueError, match="strictly less"):
        flow_map_style("flow", min_value=10.0, max_value=10.0)


def test_basemaps_guards():
    with pytest.raises(ValueError):
        get_basemap_url("__class__")
    with pytest.raises(ValueError):
        get_basemap_url("CartoDB")
    with pytest.raises(ValueError):
        get_maplibre_style("http_not_a_url")
    assert (
        get_maplibre_style("https://example.com/style.json")
        == "https://example.com/style.json"
    )


def test_vector_tiles_antimeridian_and_datetime_serialization():
    feats = [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [175.0, 10.0]},
            "properties": {"id": "east"},
        },
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [-175.0, 10.0]},
            "properties": {"id": "west"},
        },
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [0.0, 10.0]},
            "properties": {"id": "mid"},
        },
    ]
    index = _SpatialLayerIndex(feats)
    res = index.query_bbox(170.0, 0.0, -170.0, 20.0)
    ids = {f["properties"]["id"] for f in res["features"]}
    assert ids == {"east", "west"}

    fc_dt = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [0, 0]},
                "properties": {"ts": datetime.datetime(2025, 1, 1)},
            }
        ],
    }
    assert should_auto_vector_tile(fc_dt, threshold_mb=50.0) is False


def test_mixins_and_backends_state_tracking_and_stac_choropleth():
    m = MapLibreMap(controls={})
    # Query methods are ephemeral (not added to _js_calls)
    before = len(m._js_calls)
    m.query_rendered_features(layers=["l1"])
    m.query_source_features("s1")
    m.get_visible_features(layers=["l1"])
    m.to_geojson("s1")
    assert len(m._js_calls) == before

    # Stream layer removal clears _layers
    handle = m.add_stream_layer(name="stream-x")
    assert "stream-x" in m._layers
    handle.remove()
    assert "stream-x" not in m._layers

    # GPU band math tracks layer in _layers and _layer_dict on MapLibre only
    lid = m.add_gpu_band_math(
        {
            "nir": np.ones((4, 4), dtype=np.float32),
            "red": np.zeros((4, 4), dtype=np.float32),
        },
        bounds=[-1, -1, 1, 1],
        preset="ndvi",
        name="gpu-ndvi",
        fit_bounds=False,
    )
    assert lid == "gpu-ndvi"
    assert "gpu-ndvi" in m._layers
    assert "gpu-ndvi" in m._layer_dict.get("Raster", [])

    class CustomMap(MapLibreMap):
        pass

    cm = CustomMap(controls={})
    cm.add_gpu_band_math(
        {"nir": np.ones((4, 4), dtype=np.float32)},
        bounds=[-1, -1, 1, 1],
        name="gpu-sub",
        fit_bounds=False,
    )
    assert "gpu-sub" in cm._layers

    mb_gpu = MapboxMap(controls={})
    mb_gpu.add_gpu_band_math(
        {"nir": np.ones((4, 4), dtype=np.float32)},
        bounds=[-1, -1, 1, 1],
        name="gpu-mb",
        fit_bounds=False,
    )
    assert "gpu-mb" not in mb_gpu._layers
    assert "gpu-mb" not in mb_gpu._layer_dict.get("Raster", [])

    # remove_lidar_layer clears _layer_dict
    m.add_lidar_layer("https://example.com/a.copc.laz", name="lid1")
    assert "lid1" in m._layer_dict.get("LiDAR", [])
    m.remove_lidar_layer("lid1")
    assert "lid1" not in m._layer_dict.get("LiDAR", [])

    # remove_colorbar / remove_legend / update_colorbar match custom IDs by type
    m.add_colorbar(colormap="viridis", vmin=0, vmax=1, colorbar_id="elev-bar")
    m.update_colorbar(label="Elevation (m)", opacity=0.75)
    assert m._controls["elev-bar"]["label"] == "Elevation (m)"
    assert m._controls["elev-bar"]["opacity"] == 0.75
    m.remove_colorbar()
    assert "elev-bar" not in m._controls

    m.add_legend(title="Custom", labels=["A"], colors=["#ff0000"], legend_id="my-leg")
    m.remove_legend()
    assert "my-leg" not in m._controls

    # DeckGLMap.remove_deck_layer and clear_layers unregister stored server_key
    stop_vector_tile_server()
    try:
        dm = DeckGLMap(controls={})
        fc_small = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [0.0, 0.0]},
                    "properties": {},
                }
            ],
        }
        dm.add_local_vector_tiles(fc_small, name="roads", fit_bounds=False)
        roads_key = dm._layers["roads"]["server_key"]
        assert roads_key in _layers_registry
        dm.remove_deck_layer("roads")
        assert roads_key not in _layers_registry

        dm.add_local_vector_tiles(fc_small, name="rivers", fit_bounds=False)
        rivers_key = dm._layers["rivers"]["server_key"]
        assert rivers_key in _layers_registry
        dm.clear_layers()
        assert rivers_key not in _layers_registry
    finally:
        stop_vector_tile_server()

    # MapLibre & Mapbox add_stac_layer + add_choropleth manual breaks + null geometry/props
    for cls in (MapLibreMap, MapboxMap):
        w = cls(controls={})
        prev_layers = w._layers
        w.add_stac_layer(
            url="https://example.com/item.json",
            assets=["red", "green", "blue"],
            opacity=0.6,
            layer_id="stac-1",
        )
        assert w._layers is not prev_layers
        assert w._layers["stac-1"]["opacity"] == 0.6
        tile_call = [c for c in w._js_calls if c["method"] == "addTileLayer"][-1]
        tile_url = tile_call["args"][0]
        assert "/stac/tiles/WebMercatorQuad/{z}/{x}/{y}?" in tile_url
        assert "assets=red&assets=green&assets=blue" in tile_url
        assert tile_call["kwargs"]["opacity"] == 0.6

        # Manual breaks with default k=5 but 4 breaks (3 classes) + null geometry/props
        choro_fc = {
            "type": "FeatureCollection",
            "features": [
                {"type": "Feature", "geometry": None, "properties": None},
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]],
                    },
                    "properties": {"v": 25},
                },
            ],
        }
        w.add_choropleth(
            choro_fc,
            column="v",
            classification="manual",
            breaks=[0, 10, 50, 100],
            layer_id="ch-1",
            fit_bounds=False,
        )
        legend_calls = [c for c in w._js_calls if c["method"] == "addLegend"]
        assert len(legend_calls[-1]["kwargs"]["items"]) == 3

        # add_markers handles null geometry / null properties safely
        w.add_markers(
            {
                "type": "FeatureCollection",
                "features": [
                    {"type": "Feature", "geometry": None, "properties": None},
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [1.0, 2.0]},
                        "properties": None,
                    },
                ],
            },
            popup_column="name",
        )
