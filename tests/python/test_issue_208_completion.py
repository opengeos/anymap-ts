"""Tests for Issue #208 completion items across Pillars 1, 3, 4, 5, and 6."""

from __future__ import annotations

import base64
import hashlib
import subprocess
from pathlib import Path

import numpy as np
import pytest

from anymap_ts import (
    CesiumMap,
    MapLibreMap,
    PrintLayout,
    compute_viewshed,
)
from anymap_ts.cli import (
    OFFLINE_ASSET_CATALOG,
    _verify_sri_integrity,
    download_assets,
)
from anymap_ts.vector_tiles import should_auto_vector_tile, stop_vector_tile_server


def test_auto_vector_tile_detection_and_dispatch():
    fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [-122.4 + i * 0.001, 37.8],
                },
                "properties": {"id": i, "label": "x" * 200},
            }
            for i in range(40)
        ],
    }
    assert should_auto_vector_tile(fc, threshold_mb=50.0) is False
    # Tiny threshold triggers auto-tiling
    assert should_auto_vector_tile(fc, threshold_mb=0.001) is True

    m = MapLibreMap(center=[-122.4, 37.8], zoom=10, controls={})
    try:
        m.add_vector(
            fc,
            name="oversized-auto",
            auto_vector_tile=True,
            vector_tile_threshold_mb=0.001,
            fit_bounds=False,
        )
        assert m._layers["oversized-auto"]["type"] == "local_vector_tiles"
    finally:
        stop_vector_tile_server()


def test_add_gpu_band_math_sends_binary_float32_buffers():
    m = MapLibreMap(center=[-122.4, 37.8], zoom=10, controls={})
    nir = np.array([[0.8, 0.2], [0.6, 0.1]], dtype=np.float32)
    red = np.array([[0.2, 0.7], [0.3, 0.4]], dtype=np.float32)

    layer_id = m.add_gpu_band_math(
        {"nir": nir, "red": red},
        bounds=[-122.5, 37.7, -122.3, 37.9],
        preset="ndvi",
        colormap="rdylgn",
        name="ndvi-gpu",
        fit_bounds=False,
    )
    assert layer_id == "ndvi-gpu"
    calls = [c for c in m._js_calls if c["method"] == "addGpuBandMathLayer"]
    assert len(calls) == 1
    assert calls[0]["kwargs"]["width"] == 2
    assert calls[0]["kwargs"]["height"] == 2
    assert calls[0]["kwargs"]["preset"] == "ndvi"
    assert len(m._binary_replay_buffers) == 1
    first_bufs = next(iter(m._binary_replay_buffers.values()))
    assert len(first_bufs) == 2
    assert len(first_bufs[0]) == 16  # 4 float32 values = 16 bytes


def test_compute_viewshed_and_map_integrations():
    bounds = [-122.5, 37.7, -122.4, 37.8]
    # Flat terrain -> all cells visible
    flat = np.full((7, 7), 100.0)
    res_flat = compute_viewshed(
        flat,
        bounds=bounds,
        observer_lng=-122.45,
        observer_lat=37.75,
        observer_height=5.0,
    )
    assert res_flat["visible_fraction"] == 1.0
    assert res_flat["visible_count"] == 49
    assert len(res_flat["geojson"]["features"]) == 49

    # Tall north-south wall in column 4 blocks observer in column 1 from seeing columns 5-6
    walled = np.full((7, 7), 100.0)
    walled[:, 4] = 900.0
    res_wall = compute_viewshed(
        walled,
        bounds=bounds,
        observer_lng=-122.485,
        observer_lat=37.75,
        observer_height=2.0,
    )
    assert res_wall["visible_fraction"] < 0.85
    assert res_wall["visible_mask"][3][6] is False

    # Wire directly onto MapLibreMap and CesiumMap
    ml = MapLibreMap(center=[-122.45, 37.75], zoom=11, controls={})
    ml_res = ml.add_viewshed(
        walled,
        bounds=bounds,
        observer_lng=-122.485,
        observer_lat=37.75,
        name="vs-ml",
        fit_bounds=False,
    )
    assert ml_res["visible_count"] == res_wall["visible_count"]
    assert "vs-ml" in ml._layers

    cs = CesiumMap(center=[-122.45, 37.75], zoom=11)
    cs_res = cs.add_viewshed(
        walled,
        bounds=bounds,
        observer_lng=-122.485,
        observer_lat=37.75,
        name="vs-cs",
        fly_to=False,
    )
    assert cs_res["visible_count"] == res_wall["visible_count"]


def test_print_layout_svg_renders_vector_overlays():
    m = MapLibreMap(center=[-122.42, 37.77], zoom=11, controls={})
    m.add_geojson(
        {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [-122.4194, 37.7749]},
                    "properties": {"name": "SF"},
                },
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[-122.48, 37.75], [-122.38, 37.80]],
                    },
                    "properties": {"name": "Route"},
                },
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [
                            [
                                [-122.46, 37.74],
                                [-122.40, 37.74],
                                [-122.40, 37.79],
                                [-122.46, 37.79],
                                [-122.46, 37.74],
                            ]
                        ],
                    },
                    "properties": {"name": "Zone"},
                },
            ],
        },
        name="demo-vectors",
        fit_bounds=False,
    )
    pl = PrintLayout(
        m,
        title="Vector SVG Map",
        bounds=[-122.52, 37.70, -122.32, 37.84],
    )
    svg = pl.to_svg()
    assert 'class="anymap-svg-vectors"' in svg
    assert "<circle " in svg
    assert "<polyline " in svg
    assert "<polygon " in svg
    assert "clipPath" in svg


def test_offline_cli_full_runtime_catalog_sri_and_pmtiles(tmp_path):
    assert {"static", "duckdb", "cesium", "keplergl"}.issubset(
        set(OFFLINE_ASSET_CATALOG.keys())
    )
    assert "duckdb/duckdb-mvp.wasm" in OFFLINE_ASSET_CATALOG["duckdb"]["files"]
    assert "cesium/Cesium.js" in OFFLINE_ASSET_CATALOG["cesium"]["files"]
    assert "keplergl/keplergl.min.js" in OFFLINE_ASSET_CATALOG["keplergl"]["files"]

    # Dry-run across all packs + custom PMTiles URL
    res = download_assets(
        tmp_path / "dry-offline",
        packs=["static", "duckdb", "cesium", "keplergl"],
        pmtiles_url="https://example.com/world.pmtiles",
        dry_run=True,
    )
    assert "duckdb/duckdb-mvp.wasm" in res["files"]
    assert "keplergl/keplergl.min.js" in res["files"]
    assert "pmtiles/basemap.pmtiles" in res["files"]

    # SRI verification passes on matching digest and rejects tampered payload
    payload = b"hello-anymap-sri"
    good_sri = "sha384-" + base64.b64encode(hashlib.sha384(payload).digest()).decode(
        "ascii"
    )
    _verify_sri_integrity(payload, good_sri, "test.js")
    with pytest.raises(ValueError, match="SRI integrity mismatch"):
        _verify_sri_integrity(b"tampered", good_sri, "test.js")


def test_benchmark_perf_assert_budget_cli():
    repo_root = Path(__file__).resolve().parents[2]
    if not (repo_root / "node_modules" / "esbuild").exists():
        pytest.skip("node_modules/esbuild not installed (verified in JS CI job)")
    proc = subprocess.run(
        [
            "node",
            str(repo_root / "scripts" / "benchmark_perf.mjs"),
            "--points",
            "10000",
            "--assert-budget",
        ],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "Zero-copy unpack time" in proc.stdout


def test_issue_208_review_regressions():
    # Sparse bandSlots preserve b2 when b1 is omitted
    m = MapLibreMap(center=[-122.4, 37.8], zoom=10, controls={})
    b0 = np.ones((2, 2), dtype=np.float32)
    b2 = np.full((2, 2), 3.0, dtype=np.float32)
    m.add_gpu_band_math(
        {"b0": b0, "b2": b2},
        bounds=[-122.5, 37.7, -122.3, 37.9],
        expression="b0 + b2",
        name="sparse-slots",
        fit_bounds=False,
    )
    calls = [c for c in m._js_calls if c["method"] == "addGpuBandMathLayer"]
    assert calls[-1]["kwargs"]["bandSlots"] == [0, 2]

    # Viewshed rejects out-of-bounds observer and NaN observer elevation
    dem = np.full((4, 4), 100.0)
    with pytest.raises(ValueError, match="outside DEM bounds"):
        compute_viewshed(
            dem, bounds=[0.0, 0.0, 1.0, 1.0], observer_lng=-5.0, observer_lat=0.5
        )
    nan_dem = np.full((4, 4), np.nan)
    with pytest.raises(ValueError, match="non-finite DEM elevation"):
        compute_viewshed(
            nan_dem, bounds=[0.0, 0.0, 1.0, 1.0], observer_lng=0.5, observer_lat=0.5
        )

    # PrintLayout.to_svg preserves explicit fill-opacity=0.0
    m2 = MapLibreMap(center=[-122.42, 37.77], zoom=11, controls={})
    m2.add_geojson(
        {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [
                            [
                                [-122.46, 37.74],
                                [-122.40, 37.74],
                                [-122.40, 37.79],
                                [-122.46, 37.74],
                            ]
                        ],
                    },
                    "properties": {},
                }
            ],
        },
        name="zero-op",
        paint={"fill-color": "#2563eb", "fill-opacity": 0},
        fit_bounds=False,
    )
    svg = PrintLayout(m2, bounds=[-122.5, 37.7, -122.3, 37.85]).to_svg()
    assert 'fill-opacity="0.00"' in svg

    # Every remote DuckDB and Cesium catalog entry has a pinned sha256
    for pack_name in ("duckdb", "cesium"):
        for rel, meta in OFFLINE_ASSET_CATALOG[pack_name]["files"].items():
            assert "sha256" in meta, f"Missing sha256 pin for {rel}"
