"""Tests for Pillar 1: Full-Geometry GeoArrow Binary Transport & Local Vector Tile Server."""

from __future__ import annotations

import json
import struct
import urllib.error
import urllib.request

import pytest

from anymap_ts import (
    DeckGLMap,
    MapboxMap,
    MapLibreMap,
    pack_geoarrow,
    pack_geoarrow_lines,
    pack_geoarrow_points,
    pack_geoarrow_polygons,
    register_local_vector_layer,
    stop_vector_tile_server,
)


def _sample_lines_fc() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [
                        [-122.43, 37.77],
                        [-122.41, 37.78],
                        [-122.39, 37.79],
                    ],
                },
                "properties": {"route": "Market", "lanes": 6, "speed": 25.0},
            },
            {
                "type": "Feature",
                "geometry": {
                    "type": "MultiLineString",
                    "coordinates": [
                        [[-122.42, 37.76], [-122.40, 37.80]],
                        [[-122.45, 37.75], [-122.44, 37.76]],
                    ],
                },
                "properties": {"route": "Crosstown", "lanes": 4, "speed": 45.0},
            },
        ],
    }


def _sample_polygons_fc() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [-122.42, 37.78],
                            [-122.41, 37.78],
                            [-122.41, 37.79],
                            [-122.42, 37.79],
                            [-122.42, 37.78],
                        ]
                    ],
                },
                "properties": {"district": "A", "height": 120.0, "zone": "civic"},
            },
            {
                "type": "Feature",
                "geometry": {
                    "type": "MultiPolygon",
                    "coordinates": [
                        [
                            [
                                [-122.40, 37.78],
                                [-122.39, 37.78],
                                [-122.39, 37.79],
                                [-122.40, 37.79],
                            ]
                        ]
                    ],
                },
                "properties": {"district": "B", "height": 360.0, "zone": "downtown"},
            },
        ],
    }


def test_pack_geoarrow_points_color_ramp_and_tooltips():
    rows = [
        {"lng": -122.4, "lat": 37.8, "val": 10.0, "city": "SF"},
        {"lng": -74.0, "lat": 40.7, "val": 90.0, "city": "NYC"},
    ]
    meta, buffers = pack_geoarrow_points(
        rows,
        color_column="val",
        colormap="viridis",
        radius_column="val",
        tooltip_properties=["city", "val"],
    )
    assert meta["geometryType"] == "Point"
    assert meta["length"] == 2
    assert len(buffers) == 3
    assert len(buffers[0]) == 2 * 2 * 8
    assert len(buffers[1]) == 2 * 4
    assert len(buffers[2]) == 2 * 4
    # Distinct colors produced by viridis ramp
    assert buffers[1][:4] != buffers[1][4:8]
    assert meta["properties"] == {"city": ["SF", "NYC"], "val": [10.0, 90.0]}


def test_pack_geoarrow_lines_and_auto_detection():
    fc = _sample_lines_fc()
    meta, buffers = pack_geoarrow(
        fc,
        color_column="speed",
        colormap="plasma",
        width_column="lanes",
        tooltip_properties=["route", "lanes"],
    )
    assert meta["geometryType"] == "LineString"
    # 1 LineString + 2 parts from MultiLineString = 3 line parts, 7 vertices total
    assert meta["length"] == 3
    assert meta["vertexCount"] == 7
    assert len(buffers) == 4
    starts = struct.unpack("<4I", buffers[1])
    assert starts == (0, 3, 5, 7)
    widths = struct.unpack("<7f", buffers[3])
    assert widths[:3] == (6.0, 6.0, 6.0)
    assert widths[3:] == (4.0, 4.0, 4.0, 4.0)
    assert meta["properties"]["route"] == ["Market", "Crosstown", "Crosstown"]


def test_pack_geoarrow_polygons_extruded_and_ring_closure():
    fc = _sample_polygons_fc()
    meta, buffers = pack_geoarrow_polygons(
        fc,
        color_column="zone",
        elevation_column="height",
        tooltip_properties=True,
    )
    assert meta["geometryType"] == "Polygon"
    assert meta["extruded"] is True
    assert meta["length"] == 2
    # Second polygon had 4 open coords -> automatically closed to 5 vertices
    assert meta["vertexCount"] == 10
    assert len(buffers) == 4
    starts = struct.unpack("<3I", buffers[1])
    assert starts == (0, 5, 10)
    elevations = struct.unpack("<10f", buffers[3])
    assert elevations[0] == pytest.approx(120.0)
    assert elevations[5] == pytest.approx(360.0)
    # Categorical colors differ between 'civic' and 'downtown'
    assert buffers[2][:4] != buffers[2][5 * 4 : 6 * 4]
    assert meta["properties"]["district"] == ["A", "B"]


def test_pack_geoarrow_lines_direct():
    fc = _sample_lines_fc()
    meta, buffers = pack_geoarrow_lines(fc, width=5.0, color="#22d3ee")
    assert meta["geometryType"] == "LineString"
    assert meta["length"] == 3
    assert len(buffers) == 4


def test_pack_geoarrow_geodataframe():
    gpd = pytest.importorskip("geopandas")
    shapely_geom = pytest.importorskip("shapely.geometry")

    gdf = gpd.GeoDataFrame(
        {"name": ["P1"], "h": [150.0]},
        geometry=[
            shapely_geom.Polygon(
                [(-122.4, 37.7), (-122.3, 37.7), (-122.3, 37.8), (-122.4, 37.8)]
            )
        ],
        crs="EPSG:4326",
    )
    meta, buffers = pack_geoarrow(
        gdf,
        elevation_column="h",
        color_column="h",
        tooltip_properties=["name"],
    )
    assert meta["geometryType"] == "Polygon"
    assert meta["length"] == 1
    assert meta["extruded"] is True
    assert len(buffers) == 4
    assert meta["properties"] == {"name": ["P1"]}


@pytest.mark.parametrize("map_cls", [MapLibreMap, DeckGLMap, MapboxMap])
def test_add_geoarrow_full_geometry_across_backends(map_cls):
    m = map_cls(center=[-122.41, 37.785], zoom=12)
    lid_lines = m.add_geoarrow(
        _sample_lines_fc(),
        name="lines-arrow",
        color_column="speed",
        width_column="lanes",
        tooltip_properties=["route"],
        fit_bounds=False,
    )
    lid_polys = m.add_geoarrow(
        _sample_polygons_fc(),
        name="polys-arrow",
        elevation_column="height",
        extruded=True,
        tooltip_properties=["district"],
        fit_bounds=False,
    )
    assert lid_lines == "lines-arrow"
    assert lid_polys == "polys-arrow"
    assert m._layers["lines-arrow"]["geometry_type"] == "LineString"
    assert m._layers["polys-arrow"]["geometry_type"] == "Polygon"

    # HTML export lazily embeds base64 fallback buffers for all geometries
    html = m.to_html(title="Full GeoArrow Export")
    assert "addGeoArrowLayer" in html
    assert "buffersBase64" in html


def test_local_vector_tile_server_bbox_tiles_and_host_validation():
    try:
        fc = _sample_polygons_fc()
        info = register_local_vector_layer(
            "test-parcels", fc, max_features_per_tile=100
        )
        assert info["feature_count"] == 2
        assert info["bounds"] is not None
        assert "/tiles/test-parcels/{z}/{x}/{y}.geojson" in info["tile_url"]

        # Query full bbox
        with urllib.request.urlopen(info["bbox_url"], timeout=5) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
        assert len(data["features"]) == 2

        # Query tight bbox around first polygon only
        tight_url = f"{info['bbox_url']}?bbox=-122.425,37.775,-122.405,37.795"
        with urllib.request.urlopen(tight_url, timeout=5) as resp:
            tight = json.loads(resp.read().decode("utf-8"))
        assert len(tight["features"]) == 1
        assert tight["features"][0]["properties"]["district"] == "A"

        # Query world tile z=0/x=0/y=0
        tile_0 = info["tile_url"].format(z=0, x=0, y=0)
        with urllib.request.urlopen(tile_0, timeout=5) as resp:
            tile_fc = json.loads(resp.read().decode("utf-8"))
        assert len(tile_fc["features"]) == 2

        # Strict Host header validation rejects DNS rebinding attempts
        req = urllib.request.Request(
            info["bbox_url"], headers={"Host": "evil.example.com:8080"}
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(req, timeout=5)
        assert exc_info.value.code == 403

        # Missing or wrong session token is rejected with 403
        base_host = info["bbox_url"].split("/", 3)[:3]
        wrong_token_url = "/".join(base_host) + "/wrong-token/bbox/test-parcels"
        with pytest.raises(urllib.error.HTTPError) as exc_tok:
            urllib.request.urlopen(wrong_token_url, timeout=5)
        assert exc_tok.value.code == 403

        # Non-finite bbox coordinates return 400 cleanly
        nan_bbox_url = f"{info['bbox_url']}?bbox=nan,nan,nan,nan"
        with pytest.raises(urllib.error.HTTPError) as exc_nan:
            urllib.request.urlopen(nan_bbox_url, timeout=5)
        assert exc_nan.value.code == 400

        # Literal non-ASCII byte in token path returns 403 cleanly (no TypeError crash)
        import socket as _sock
        from urllib.parse import urlsplit as _urlsplit

        parsed_u = _urlsplit(info["bbox_url"])
        with _sock.create_connection(
            (parsed_u.hostname or "127.0.0.1", parsed_u.port or 80), timeout=5
        ) as s:
            s.sendall(
                b"GET /t\xf6ken/bbox/test-parcels HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n"
            )
            raw_resp = s.recv(1024).decode("latin-1")
        assert "403" in raw_resp.splitlines()[0]

        # Cross-origin non-loopback Origin header is rejected with 403
        req_origin = urllib.request.Request(
            info["bbox_url"], headers={"Origin": "https://evil.example.com"}
        )
        with pytest.raises(urllib.error.HTTPError) as exc_origin:
            urllib.request.urlopen(req_origin, timeout=5)
        assert exc_origin.value.code == 403

        # Out-of-range tile coordinates return 400 cleanly
        bad_tile = info["tile_url"].format(z=99, x=0, y=0)
        with pytest.raises(urllib.error.HTTPError) as exc_tile:
            urllib.request.urlopen(bad_tile, timeout=5)
        assert exc_tile.value.code == 400

        # Non-loopback host binding is rejected
        with pytest.raises(ValueError, match="loopback"):
            register_local_vector_layer("bad-host", fc, host="0.0.0.0")

        # Encoded layer IDs with slashes/spaces work cleanly
        info_slash = register_local_vector_layer("survey/2026 area", fc)
        with urllib.request.urlopen(info_slash["bbox_url"], timeout=5) as resp:
            assert resp.status == 200
            assert len(json.loads(resp.read().decode("utf-8"))["features"]) == 2

        # Widget integration via add_local_vector_tiles
        m = MapLibreMap(center=[-122.41, 37.785], zoom=12)
        lid = m.add_local_vector_tiles(fc, name="indexed-parcels")
        assert lid == "indexed-parcels"
        assert m._layers[lid]["type"] == "local_vector_tiles"
        assert m._layers[lid]["feature_count"] == 2
    finally:
        stop_vector_tile_server()


def test_geoarrow_positional_backwards_compat_and_edge_cases():
    rows = [
        {"lon": -122.4, "lat": 37.8, "tags": ["a", "b"]},
        {"lon": -74.0, "lat": 40.7, "tags": ["c"]},
    ]
    # Existing positional call order add_geoarrow(data, name, lng_column, lat_column)
    m = MapLibreMap(center=[-98.5, 39.8], zoom=4)
    lid = m.add_geoarrow(rows, "pts", "lon", "lat", fit_bounds=False)
    assert lid == "pts"
    assert m._layers[lid]["length"] == 2

    # Unhashable categorical color_column values do not raise TypeError
    meta, _ = pack_geoarrow_points(
        rows, lng_column="lon", lat_column="lat", color_column="tags"
    )
    assert meta["length"] == 2

    # Standalone Point Feature works directly in pack_geoarrow
    feat = {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [-122.4, 37.8]},
        "properties": {"name": "SF"},
    }
    meta_f, _ = pack_geoarrow(feat, tooltip_properties=["name"])
    assert meta_f["length"] == 1
    assert meta_f["properties"] == {"name": ["SF"]}

    # Mixed geometry families emit a warning instead of silently dropping features
    mixed_fc = {
        "type": "FeatureCollection",
        "features": [
            feat,
            _sample_polygons_fc()["features"][0],
        ],
    }
    with pytest.warns(UserWarning, match="Mixed geometry families"):
        meta_m, _ = pack_geoarrow(mixed_fc)
    assert meta_m["geometryType"] == "Point"
    assert meta_m["length"] == 1

    # Invalid geometry_type raises ValueError instead of silently falling back
    with pytest.raises(ValueError, match="Unsupported geometry_type"):
        pack_geoarrow(feat, geometry_type="Polygn")
