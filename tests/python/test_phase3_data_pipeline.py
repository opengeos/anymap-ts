"""Tests for Phase 3 data pipeline: GeoArrow binary, GeoParquet, DuckDB SQL, scientific adapters."""

from __future__ import annotations

import struct

import numpy as np
import pandas as pd
import pytest

from anymap_ts import DeckGLMap, MapLibreMap
from anymap_ts.adapters import (
    arrow_to_geojson,
    dataframe_to_geojson,
    duckdb_to_geojson,
    geoparquet_to_geojson,
    xarray_to_image_overlay,
)
from anymap_ts.geoarrow import pack_geoarrow_points, table_to_arrow_ipc
from anymap_ts.utils import to_geojson


class TestScientificAdapters:
    """Tests for pandas, PyArrow, DuckDB, GeoParquet, and xarray adapters."""

    def test_pandas_latlon_to_geojson(self) -> None:
        df = pd.DataFrame(
            {
                "name": ["SF", "NYC"],
                "longitude": [-122.4194, -74.006],
                "latitude": [37.7749, 40.7128],
                "pop": [870000, 8300000],
            }
        )
        fc = to_geojson(df)
        assert fc["type"] == "FeatureCollection"
        assert len(fc["features"]) == 2
        assert fc["features"][0]["geometry"]["coordinates"] == [-122.4194, 37.7749]
        assert fc["features"][0]["properties"]["name"] == "SF"

    def test_pandas_wkt_to_geojson(self) -> None:
        df = pd.DataFrame(
            {
                "city": ["Austin"],
                "wkt": ["POINT (-97.7431 30.2672)"],
            }
        )
        fc = dataframe_to_geojson(df)
        assert len(fc["features"]) == 1
        assert fc["features"][0]["geometry"]["type"] == "Point"
        assert abs(fc["features"][0]["geometry"]["coordinates"][0] - (-97.7431)) < 1e-4

    def test_pyarrow_table_to_geojson(self) -> None:
        pa = pytest.importorskip("pyarrow")
        tbl = pa.table(
            {
                "lng": [-122.4, -118.2],
                "lat": [37.8, 34.05],
                "label": ["SF", "LA"],
            }
        )
        fc = to_geojson(tbl)
        assert len(fc["features"]) == 2
        assert fc["features"][1]["properties"]["label"] == "LA"
        assert len(arrow_to_geojson(tbl)["features"]) == 2

    def test_duckdb_relation_to_geojson(self) -> None:
        duckdb = pytest.importorskip("duckdb")

        rel = duckdb.sql(
            "SELECT 'Denver' AS city, -104.99 AS lng, 39.74 AS lat "
            "UNION ALL SELECT 'Seattle', -122.33, 47.61"
        )
        fc = to_geojson(rel)
        assert len(fc["features"]) == 2
        assert (
            len(
                duckdb_to_geojson(duckdb.sql("SELECT -104.99 AS lng, 39.74 AS lat"))[
                    "features"
                ]
            )
            == 1
        )

    def test_local_parquet_to_geojson_and_sql(self, tmp_path) -> None:
        pa = pytest.importorskip("pyarrow")
        pq = pytest.importorskip("pyarrow.parquet")
        tbl = pa.table(
            {
                "name": ["A", "B", "C"],
                "lng": [-122.4, -121.0, -120.0],
                "lat": [37.8, 38.0, 39.0],
                "score": [10, 50, 90],
            }
        )
        pq_path = tmp_path / "points.parquet"
        pq.write_table(tbl, pq_path)

        fc_all = to_geojson(pq_path)
        assert len(fc_all["features"]) == 3

        fc_filtered = geoparquet_to_geojson(pq_path, where="score >= 50", limit=1)
        assert len(fc_filtered["features"]) == 1
        assert fc_filtered["features"][0]["properties"]["score"] >= 50

    def test_xarray_dataarray_overlay_and_maplibre(self) -> None:
        xr = pytest.importorskip("xarray")
        da = xr.DataArray(
            np.linspace(0, 100, 16).reshape(4, 4),
            coords={
                "lat": [37.0, 37.5, 38.0, 38.5],
                "lon": [-123.0, -122.5, -122.0, -121.5],
            },
            dims=("lat", "lon"),
        )
        data_url, bounds = xarray_to_image_overlay(da, colormap="viridis")
        assert data_url.startswith("data:image/png;base64,")
        assert bounds == [-123.0, 37.0, -121.5, 38.5]

        m = MapLibreMap(controls={})
        m.add_raster(da, name="temp-grid")
        assert any(c["method"] == "addImageLayer" for c in m._js_calls)


class TestGeoArrowAndGeoParquetWidgetMethods:
    """Tests for binary GeoArrow, remote/local GeoParquet, and DuckDB SQL methods."""

    def test_pack_geoarrow_points_and_arrow_ipc(self) -> None:
        df = pd.DataFrame(
            {
                "lng": [-122.4, -74.0],
                "lat": [37.8, 40.7],
                "size": [4.0, 12.0],
            }
        )
        meta, buffers = pack_geoarrow_points(df, color="#ff0000", radius_column="size")
        assert meta["length"] == 2
        assert meta["bounds"] == [-122.4, 37.8, -74.0, 40.7]
        assert len(buffers) == 3
        coords = struct.unpack("<4d", buffers[0])
        assert coords == (-122.4, 37.8, -74.0, 40.7)
        radii = struct.unpack("<2f", buffers[2])
        assert radii == (4.0, 12.0)

        pa = pytest.importorskip("pyarrow")
        ipc_bytes = table_to_arrow_ipc(pa.Table.from_pandas(df))
        assert len(ipc_bytes) > 0

    def test_deckgl_and_maplibre_add_geoarrow(self) -> None:
        df = pd.DataFrame({"lng": [-122.4, -122.2], "lat": [37.8, 37.7]})

        for widget in (DeckGLMap(controls={}), MapLibreMap(controls={})):
            sent_buffers: list = []

            def _capture(content, buffers=None, _buf=sent_buffers):
                if buffers:
                    _buf.append(buffers)

            widget.send = _capture  # type: ignore[method-assign]
            lid = widget.add_geoarrow(df, name="binary-pts", color=[255, 80, 0, 255])
            assert lid == "binary-pts"
            assert len(sent_buffers) == 1
            assert len(sent_buffers[0]) == 3
            assert widget._js_calls[-1]["method"] == "addGeoArrowLayer"

    def test_remote_geoparquet_and_local_sql(self) -> None:
        m = MapLibreMap(controls={})
        lid = m.add_geoparquet(
            "https://example.com/buildings.parquet",
            name="remote-pq",
            where="height > 20",
            limit=500,
        )
        assert lid == "remote-pq"
        assert m._js_calls[-1]["method"] == "addGeoParquetLayer"
        assert m._js_calls[-1]["kwargs"]["where"] == "height > 20"

        pytest.importorskip("duckdb")
        lid2 = m.query_sql(
            "SELECT -122.4 AS lng, 37.8 AS lat, 'SF' AS city",
            name="local-sql",
            local=True,
        )
        assert lid2 == "local-sql"
        assert any(c["method"] == "addGeoJSON" for c in m._js_calls)
