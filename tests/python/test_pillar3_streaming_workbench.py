"""Tests for Pillar 3: Real-Time Streaming, Workbench Controls, Band Math & STAC."""

from __future__ import annotations

import asyncio
import base64

import numpy as np
import pytest

from anymap_ts import (
    BAND_MATH_PRESETS,
    MapLibreMap,
    StreamLayerHandle,
    compute_band_math,
    compute_hillshade,
    compute_slope,
)
from anymap_ts.raster_math import band_math_to_image_overlay
from anymap_ts.stac import build_zarr_scrubber_config, normalize_stac_response


def test_stream_layer_handle_ring_buffer_trails_and_async():
    m = MapLibreMap(center=[-122.4, 37.8], zoom=11, controls={})
    stream = m.add_stream_layer(
        name="fleet",
        id_field="vid",
        max_features=2,
        trail_length=3,
    )
    assert isinstance(stream, StreamLayerHandle)

    accepted = stream.push(
        [
            {"vid": "A", "lng": -122.42, "lat": 37.78, "speed": 20},
            {"vid": "B", "lng": -122.40, "lat": 37.79, "speed": 30},
        ]
    )
    assert accepted == 2
    assert stream.count == 2

    stream.push({"vid": "A", "lng": -122.41, "lat": 37.785, "speed": 25})
    trails = stream.trails_feature_collection()
    assert len(trails["features"]) == 1
    assert trails["features"][0]["geometry"]["type"] == "LineString"
    assert len(trails["features"][0]["geometry"]["coordinates"]) == 2

    # Ring buffer caps at max_features=2 and evicts least-recently updated entity (B), keeping A & C
    stream.push({"vid": "C", "lng": -122.39, "lat": 37.80})
    assert stream.count == 2
    remaining_ids = {
        f["properties"]["vid"] for f in stream.to_feature_collection()["features"]
    }
    assert remaining_ids == {"A", "C"}

    async def _gen():
        yield [{"vid": "A", "lng": -122.40, "lat": 37.79}]
        yield [{"vid": "C", "lng": -122.38, "lat": 37.81}]

    total = asyncio.run(stream.stream_async(_gen(), max_batches=2))
    assert total == 2

    stream.clear()
    assert stream.count == 0
    stream.remove()


def test_compute_band_math_presets_custom_and_security():
    red = np.array([[0.2, 0.4], [0.1, 0.5]])
    nir = np.array([[0.8, 0.4], [0.9, 0.1]])

    assert "ndvi" in BAND_MATH_PRESETS
    ndvi = compute_band_math({"red": red, "nir": nir}, preset="ndvi")
    assert ndvi.shape == (2, 2)
    assert ndvi[0, 0] == pytest.approx((0.8 - 0.2) / (0.8 + 0.2 + 1e-6), rel=1e-4)
    assert ndvi[1, 1] < 0

    custom = compute_band_math(
        {"a": red, "b": nir}, expression="clip((b - a) * 2.0, -1, 1)"
    )
    assert custom[0, 0] == pytest.approx(1.0)

    # Terrain presets
    dem = np.arange(16, dtype=np.float64).reshape(4, 4) * 10.0
    hs = compute_hillshade(dem)
    sl = compute_slope(dem)
    assert hs.shape == (4, 4)
    assert 0.0 <= hs.min() <= hs.max() <= 1.0
    assert sl.min() > 0.0

    # Security: arbitrary code execution or attribute access must be rejected
    with pytest.raises(ValueError):
        compute_band_math({"a": red}, expression="__import__('os').system('echo pwn')")
    with pytest.raises(ValueError):
        compute_band_math({"a": red}, expression="a.__class__.__bases__")


def test_band_math_to_image_overlay_and_map_method():
    arr = np.linspace(-1.0, 1.0, 16).reshape(4, 4)
    data_url, bounds = band_math_to_image_overlay(arr, [-122.5, 37.7, -122.3, 37.9])
    assert data_url.startswith("data:image/png;base64,")
    png_bytes = base64.b64decode(data_url.split(",", 1)[1])
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"
    assert bounds == [-122.5, 37.7, -122.3, 37.9]

    # Arrays containing +-inf and NaN colorize safely without IndexError
    inf_arr = np.array([[0.0, np.inf], [-np.inf, 1.0]], dtype=np.float64)
    inf_url, _ = band_math_to_image_overlay(inf_arr, [-122.5, 37.7, -122.3, 37.9])
    assert inf_url.startswith("data:image/png;base64,")

    m = MapLibreMap(center=[-122.4, 37.8], zoom=10, controls={})
    lid = m.add_band_math_layer(
        {"red": np.full((4, 4), 0.2), "nir": np.full((4, 4), 0.7)},
        bounds=[-122.5, 37.7, -122.3, 37.9],
        preset="ndvi",
        name="ndvi-test",
        fit_bounds=False,
    )
    assert lid == "ndvi-test"


def test_workbench_controls_stac_and_zarr_scrubber():
    fc = normalize_stac_response(
        {
            "type": "FeatureCollection",
            "features": [
                {
                    "id": "S2A_123",
                    "collection": "sentinel-2-l2a",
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
                    "properties": {"datetime": "2025-06-01T18:00:00Z"},
                    "assets": {"visual": {"href": "https://example.com/tci.tif"}},
                }
            ],
        }
    )
    assert len(fc["features"]) == 1
    assert fc["features"][0]["properties"]["stac_id"] == "S2A_123"
    assert fc["features"][0]["properties"]["asset_keys"] == ["visual"]

    cfg = build_zarr_scrubber_config(
        "zarr-1",
        {"time": ["2024", "2025"], "depth": [0, 50]},
        initial={"time": "2025"},
    )
    assert cfg["dimensions"][0]["index"] == 1

    m = MapLibreMap(center=[-122.4, 37.8], zoom=10, controls={})
    m.add_attribute_table(fc, title="STAC Items")
    m.add_sql_console(default_sql="SELECT 1")
    m.add_zarr_scrubber("zarr-1", {"time": ["2024", "2025"]})
    m.add_stac_search(collections=["sentinel-2-l2a"])

    methods = [c["method"] for c in m._js_calls]
    assert "addAttributeTable" in methods
    assert "addSqlConsole" in methods
    assert "addZarrScrubber" in methods
    assert "addStacSearch" in methods
