"""Tests for PR 4 performance optimizations and architecture deduplication."""

from __future__ import annotations

import gc
import json
import math
import struct
import urllib.request

import numpy as np
import pandas as pd
import pytest

from anymap_ts import (
    ArcGISMap,
    AzureMapsMap,
    CesiumMap,
    D3GeoMap,
    DeckGLMap,
    EChartsMap,
    GeoLibreMap,
    GlobeGLMap,
    GoogleMapsMap,
    KeplerGLMap,
    LeafletMap,
    MapboxMap,
    MapLibreMap,
    MapWidget,
    OpenLayersMap,
    PotreeViewer,
    RustGISMap,
    compute_viewshed,
    pack_geoarrow_points,
    register_local_vector_layer,
    stop_vector_tile_server,
)
from anymap_ts.base import _validate_json_serializable
from anymap_ts.mixins.deck_overlay import GLDeckOverlayMixin
from anymap_ts.styling import dot_density_data
from anymap_ts.vector_tiles import (
    _layers_registry,
    _registry_lock,
    _SpatialLayerIndex,
    bind_layer_to_widget,
    unregister_local_vector_layer,
)


class TestVectorizedGeoArrowPacking:
    """Verify NumPy/PyArrow fast paths match pure-Python fallback byte-for-byte."""

    def test_pandas_pyarrow_gdf_and_python_fallback_parity(self, monkeypatch):
        pa = pytest.importorskip("pyarrow")
        gpd = pytest.importorskip("geopandas")

        rows = [
            {"lng": -122.4, "lat": 37.8, "val": 10.0, "rad": 4.0, "city": "SF"},
            {"lng": -74.0, "lat": 40.7, "val": 50.0, "rad": 8.0, "city": "NYC"},
            {"lng": float("nan"), "lat": 35.0, "val": 20.0, "rad": 5.0, "city": "BAD"},
            {
                "lng": -87.6,
                "lat": 41.8,
                "val": 90.0,
                "rad": float("nan"),
                "city": "CHI",
            },
        ]
        df = pd.DataFrame(rows)
        tbl = pa.Table.from_pandas(df, preserve_index=False)
        gdf = gpd.GeoDataFrame(
            df[["val", "rad", "city"]],
            geometry=gpd.points_from_xy(df["lng"], df["lat"]),
            crs="EPSG:4326",
        )

        m_df, b_df = pack_geoarrow_points(
            df,
            color_column="val",
            radius_column="rad",
            radius=6.0,
            colormap="viridis",
            tooltip_properties=["city", "val"],
        )
        m_pa, b_pa = pack_geoarrow_points(
            tbl,
            color_column="val",
            radius_column="rad",
            radius=6.0,
            colormap="viridis",
            tooltip_properties=["city", "val"],
        )
        m_gdf, b_gdf = pack_geoarrow_points(
            gdf,
            color_column="val",
            radius_column="rad",
            radius=6.0,
            colormap="viridis",
            tooltip_properties=["city", "val"],
        )

        # Force pure-Python fallback for exact byte parity comparison
        monkeypatch.setattr("anymap_ts.geoarrow._try_import_numpy", lambda: None)
        m_py, b_py = pack_geoarrow_points(
            df,
            color_column="val",
            radius_column="rad",
            radius=6.0,
            colormap="viridis",
            tooltip_properties=["city", "val"],
        )

        for meta, bufs in ((m_df, b_df), (m_pa, b_pa), (m_gdf, b_gdf)):
            assert meta["length"] == 3
            assert meta["bounds"] == pytest.approx(m_py["bounds"])
            assert meta["properties"] == m_py["properties"]
            assert bufs[0] == b_py[0]
            assert bufs[1] == b_py[1]
            assert bufs[2] == b_py[2]

        # Non-finite radius falls back to default radius=6.0
        radii = struct.unpack("<3f", b_df[2])
        assert radii == pytest.approx((4.0, 8.0, 6.0))

    def test_categorical_colors_empty_and_non_point_gdf_centroids(self):
        gpd = pytest.importorskip("geopandas")
        shapely_geom = pytest.importorskip("shapely.geometry")

        # Empty DataFrame
        empty_df = pd.DataFrame({"lng": [], "lat": []})
        meta_empty, bufs_empty = pack_geoarrow_points(empty_df)
        assert meta_empty["length"] == 0
        assert meta_empty["bounds"] is None
        assert bufs_empty == [b"", b"", b""]

        # Categorical color column on DataFrame
        cat_df = pd.DataFrame(
            {"lng": [-122.4, -74.0], "lat": [37.8, 40.7], "cat": ["A", "B"]}
        )
        meta_cat, bufs_cat = pack_geoarrow_points(cat_df, color_column="cat")
        assert meta_cat["length"] == 2
        assert bufs_cat[1][:4] != bufs_cat[1][4:8]

        # Mixed Point + Polygon GeoDataFrame uses centroid for polygons
        poly = shapely_geom.Polygon(
            [(-122.0, 37.0), (-120.0, 37.0), (-120.0, 39.0), (-122.0, 39.0)]
        )
        gdf = gpd.GeoDataFrame(
            {"name": ["pt", "poly"]},
            geometry=[shapely_geom.Point(-122.5, 37.5), poly],
            crs="EPSG:4326",
        )
        meta_mix, bufs_mix = pack_geoarrow_points(gdf, tooltip_properties=["name"])
        assert meta_mix["length"] == 2
        coords = struct.unpack("<4d", bufs_mix[0])
        assert coords == pytest.approx((-122.5, 37.5, -121.0, 38.0))
        assert meta_mix["properties"] == {"name": ["pt", "poly"]}

    def test_explicit_missing_lng_lat_columns_raise_value_error(self, monkeypatch):
        pa = pytest.importorskip("pyarrow")
        df = pd.DataFrame({"lng": [-122.4, -74.0], "lat": [37.8, 40.7]})
        tbl = pa.Table.from_pandas(df, preserve_index=False)
        records = [{"lng": -122.4, "lat": 37.8}]

        for data in (df, tbl, records):
            with pytest.raises(ValueError, match="missing_x"):
                pack_geoarrow_points(data, lng_column="missing_x", lat_column="lat")
            with pytest.raises(ValueError, match="missing_y"):
                pack_geoarrow_points(data, lng_column="lng", lat_column="missing_y")

        # Pure-Python fallback matches the exact same ValueError contract
        monkeypatch.setattr("anymap_ts.geoarrow._try_import_numpy", lambda: None)
        with pytest.raises(ValueError, match="missing_x"):
            pack_geoarrow_points(df, lng_column="missing_x", lat_column="lat")

        # _extract_radii_numpy handles non-ndarray inputs with integer index masks
        from anymap_ts.geoarrow import _extract_radii_numpy

        radii = _extract_radii_numpy(
            np, [2.0, None, 9.0], np.array([0, 2], dtype=np.intp), 2, 5.0
        )
        assert radii.tolist() == pytest.approx([2.0, 9.0])

    def test_mostly_nan_numeric_color_column_matches_python_fallback(self, monkeypatch):
        pa = pytest.importorskip("pyarrow")
        df = pd.DataFrame(
            {
                "lng": [-122.4, -74.0, -87.6, -118.2],
                "lat": [37.8, 40.7, 41.8, 34.0],
                "val": [float("nan"), float("nan"), float("nan"), 42.0],
            }
        )
        tbl = pa.Table.from_pandas(df, preserve_index=False)
        _, b_df = pack_geoarrow_points(df, color_column="val")
        _, b_pa = pack_geoarrow_points(tbl, color_column="val")

        monkeypatch.setattr("anymap_ts.geoarrow._try_import_numpy", lambda: None)
        _, b_py = pack_geoarrow_points(df, color_column="val")
        assert b_df[1] == b_py[1]
        assert b_pa[1] == b_py[1]

    def test_dataframe_skips_invalid_coords_preserves_int64_dates_and_extreme_colors(
        self,
    ):
        gpd = pytest.importorskip("geopandas")
        shapely_geom = pytest.importorskip("shapely.geometry")

        # Invalid string coordinates are skipped rather than raising ValueError
        bad_df = pd.DataFrame(
            {
                "lng": ["10", "bad", "20"],
                "lat": [1.0, 2.0, 3.0],
                "big_id": [9007199254740992, 0, 9007199254740993],
                "extreme": [-1e308, 0.0, 1e308],
            }
        )
        meta, bufs = pack_geoarrow_points(
            bad_df, color_column="extreme", tooltip_properties=["big_id"]
        )
        assert meta["length"] == 2
        assert meta["properties"] == {"big_id": [9007199254740992, 9007199254740993]}
        assert len(bufs[1]) == 8

        # GeoDataFrame datetime64 tooltip column serializes as ISO string, not raw ns int
        gdf = gpd.GeoDataFrame(
            {"ts": pd.to_datetime(["2026-01-15", "2026-06-30"])},
            geometry=[
                shapely_geom.Point(-122.4, 37.8),
                shapely_geom.Point(-74.0, 40.7),
            ],
            crs="EPSG:4326",
        )
        meta_dt, _ = pack_geoarrow_points(gdf, tooltip_properties=["ts"])
        assert meta_dt["properties"]["ts"][0].startswith("2026-01-15")
        assert meta_dt["properties"]["ts"][1].startswith("2026-06-30")


class TestFastCallValidation:
    """Verify lightweight recursive JSON validation matches json.dumps semantics."""

    def test_valid_and_invalid_values(self):
        _validate_json_serializable(
            {
                "a": 1,
                "b": [1.5, True, False, None, "ok", (2, 3)],
                "c": {"nested": [1, 2, 3]},
            }
        )

        with pytest.raises(TypeError):
            _validate_json_serializable({"bad": object()})

        with pytest.raises(TypeError):
            _validate_json_serializable({(1, 2): "bad-key"})

        # Circular list and dict detection
        cyc_list: list = []
        cyc_list.append(cyc_list)
        with pytest.raises(ValueError, match="Circular"):
            _validate_json_serializable(cyc_list)

        cyc_dict: dict = {}
        cyc_dict["self"] = cyc_dict
        with pytest.raises(ValueError, match="Circular"):
            _validate_json_serializable(cyc_dict)

        # allow_nan semantics
        _validate_json_serializable(
            {"x": float("nan"), "y": float("inf")}, allow_nan=True
        )
        with pytest.raises(ValueError):
            _validate_json_serializable({"x": float("nan")}, allow_nan=False)
        with pytest.raises(ValueError):
            _validate_json_serializable([float("inf")], allow_nan=False)

        # OrderedDict / dict subclass with None values must be accepted
        from collections import OrderedDict

        _validate_json_serializable(OrderedDict(x=None, y=[None]), allow_nan=True)
        _validate_json_serializable(OrderedDict(x=None, y=[None]), allow_nan=False)

        # Tuples containing credentials are redacted recursively
        from anymap_ts.base import _redact_sensitive_value

        redacted = _redact_sensitive_value(
            ({"api_key": "SECRET", "ok": 1}, "https://x.test/?token=SECRET")
        )
        assert redacted == ({"ok": 1}, "https://x.test/?token=REDACTED")


class TestAll16BackendsSerializationRoundTrip:
    """Verify declarative to_dict() / from_dict() round-trip for all 16 backends."""

    def test_seven_older_backends_and_mapbox_preserve_state_without_secrets(self):
        # 1. MapLibreMap
        ml = MapLibreMap(
            center=(-122.4, 37.8),
            zoom=11.0,
            projection="globe",
            antialias=False,
            double_click_zoom=False,
            controls={},
        )
        ml_r = MapWidget.from_dict(ml.to_dict())
        assert isinstance(ml_r, MapLibreMap)
        assert ml_r.projection == "globe"
        assert ml_r.antialias is False
        assert ml_r.double_click_zoom is False
        assert ml_r._controls == {}

        # 2. MapboxMap
        mb = MapboxMap(
            center=(-74.0, 40.7),
            zoom=10.0,
            access_token="pk.super_secret_mapbox",
            controls={},
        )
        mb.antialias = False
        mb.double_click_zoom = False
        mb_spec = mb.to_dict()
        assert "pk.super_secret_mapbox" not in json.dumps(mb_spec)
        mb_r = MapWidget.from_dict(mb_spec)
        assert isinstance(mb_r, MapboxMap)
        assert mb_r.antialias is False
        assert mb_r.double_click_zoom is False

        # 3. DeckGLMap
        dk = DeckGLMap(
            center=(-122.4, 37.8),
            zoom=9.0,
            view_type="globe",
            background_color="#112233",
            tooltip="Val: {v}",
            min_zoom=1.0,
            max_zoom=18.0,
            min_pitch=5.0,
            max_pitch=75.0,
            controls={},
        )
        dk_r = MapWidget.from_dict(dk.to_dict())
        assert isinstance(dk_r, DeckGLMap)
        assert dk_r.view_type == "globe"
        assert dk_r.background_color == "#112233"
        assert dk_r.hover_tooltip == "Val: {v}"
        assert dk_r.min_zoom == 1.0
        assert dk_r.max_zoom == 18.0
        assert dk_r.min_pitch == 5.0
        assert dk_r.max_pitch == 75.0
        assert dk_r._controls == {}

        # 4. LeafletMap
        lf = LeafletMap(center=(-122.4, 37.8), zoom=12.0, controls={})
        lf._draw_data = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [0, 0]},
                    "properties": {"k": 1},
                }
            ],
        }
        lf_r = MapWidget.from_dict(lf.to_dict())
        assert isinstance(lf_r, LeafletMap)
        assert lf_r._draw_data == lf._draw_data
        assert lf_r._controls == {}

        # 5. OpenLayersMap
        ol = OpenLayersMap(
            center=(-122.4, 37.8),
            zoom=8.0,
            projection="EPSG:4326",
            rotation=0.5,
            controls={},
        )
        ol_r = MapWidget.from_dict(ol.to_dict())
        assert isinstance(ol_r, OpenLayersMap)
        assert ol_r.projection == "EPSG:4326"
        assert ol_r.rotation == pytest.approx(0.5)
        assert ol_r._controls == {}

        # 6. CesiumMap
        cs = CesiumMap(
            center=(-122.4, 37.8),
            zoom=6.0,
            access_token="cesium_secret_ion_token",
        )
        cs.terrain_enabled = True
        cs.camera_height = 25000.0
        cs.heading = 45.0
        cs.roll = 2.5
        cs_spec = cs.to_dict()
        assert "cesium_secret_ion_token" not in json.dumps(cs_spec)
        cs_r = MapWidget.from_dict(cs_spec)
        assert isinstance(cs_r, CesiumMap)
        assert cs_r.terrain_enabled is True
        assert cs_r.camera_height == pytest.approx(25000.0)
        assert cs_r.heading == pytest.approx(45.0)
        assert cs_r.roll == pytest.approx(2.5)

        # 7. KeplerGLMap
        kp = KeplerGLMap(
            center=(-122.4, 37.8),
            zoom=10.0,
            read_only=True,
            show_data_table=False,
            mapbox_token="pk.kepler_secret_token",
        )
        kp.datasets = {
            "pts": {"info": {"id": "pts"}, "data": {"fields": [], "rows": []}}
        }
        kp_spec = kp.to_dict()
        assert "pk.kepler_secret_token" not in json.dumps(kp_spec)
        kp_r = MapWidget.from_dict(kp_spec)
        assert isinstance(kp_r, KeplerGLMap)
        assert kp_r.read_only is True
        assert kp_r.show_data_table is False
        assert "pts" in kp_r.datasets

        # 8. PotreeViewer
        pt = PotreeViewer(
            point_budget=250_000,
            point_size=2.5,
            fov=50.0,
            background="#101820",
            edl_enabled=False,
            edl_radius=2.0,
            edl_strength=0.8,
        )
        pt.clip_mode = "clip_inside"
        pt.camera_position = [1.0, 2.0, 3.0]
        pt.camera_target = [4.0, 5.0, 6.0]
        pt.annotations = {"a1": {"title": "Tower"}}
        pt_r = MapWidget.from_dict(pt.to_dict())
        assert isinstance(pt_r, PotreeViewer)
        assert pt_r.point_budget == 250_000
        assert pt_r.point_size == pytest.approx(2.5)
        assert pt_r.fov == pytest.approx(50.0)
        assert pt_r.background == "#101820"
        assert pt_r.edl_enabled is False
        assert pt_r.edl_radius == pytest.approx(2.0)
        assert pt_r.edl_strength == pytest.approx(0.8)
        assert pt_r.clip_mode == "clip_inside"
        assert pt_r.camera_position == [1.0, 2.0, 3.0]
        assert pt_r.camera_target == [4.0, 5.0, 6.0]
        assert pt_r.annotations == {"a1": {"title": "Tower"}}

    def test_eight_newer_backends_round_trip(self):
        instances = [
            (GeoLibreMap(center=(-122.4, 37.8), zoom=10, theme="dark"), GeoLibreMap),
            (
                GoogleMapsMap(center=(-122.4, 37.8), zoom=10, api_key="GMAPS_SECRET"),
                GoogleMapsMap,
            ),
            (RustGISMap(center=(-122.4, 37.8), zoom=9, theme="dark"), RustGISMap),
            (
                ArcGISMap(center=(-122.4, 37.8), zoom=9, api_key="ARCGIS_SECRET"),
                ArcGISMap,
            ),
            (D3GeoMap(projection="orthographic", graticule=True), D3GeoMap),
            (GlobeGLMap(center=(-122.4, 37.8), zoom=3, auto_rotate=True), GlobeGLMap),
            (
                AzureMapsMap(
                    center=(-122.4, 37.8), zoom=9, subscription_key="AZURE_SECRET"
                ),
                AzureMapsMap,
            ),
            (EChartsMap(theme="light", renderer="svg"), EChartsMap),
        ]
        for widget, expected_cls in instances:
            spec = widget.to_dict()
            dumped = json.dumps(spec)
            for secret in ("GMAPS_SECRET", "ARCGIS_SECRET", "AZURE_SECRET"):
                assert secret not in dumped
            restored = MapWidget.from_dict(spec)
            assert isinstance(restored, expected_cls)

    def test_url_traits_redaction_and_secret_trait_exclusion(self):
        class _CustomWidget(MapWidget):
            _esm = ""
            _serialized_traits = ("public_opt", "secret_opt")
            _url_traits = ("tile_endpoint",)
            _secret_traits = ("secret_opt",)

            public_opt = "hello"
            secret_opt = "DO_NOT_LEAK"
            tile_endpoint = (
                "https://tiles.example.com/{z}/{x}/{y}.png?api_key=TOP_SECRET"
            )

        w = _CustomWidget()
        spec = w.to_dict()
        assert spec["traits"]["public_opt"] == "hello"
        assert "secret_opt" not in spec["traits"]
        assert "TOP_SECRET" not in spec["traits"]["tile_endpoint"]
        assert "REDACTED" in spec["traits"]["tile_endpoint"]


class TestVectorTileServerUpgrades:
    """Verify once-on-index sanitization, LRU caching, clipping/simplification, and weakref cleanup."""

    def test_index_time_sanitization_lru_cache_and_clipping(self):
        # Build a large polygon spanning beyond a single z=4 tile plus a point with NaN property
        ring = []
        for i in range(64):
            ang = 2.0 * math.pi * i / 64
            ring.append([-120.0 + 15.0 * math.cos(ang), 38.0 + 15.0 * math.sin(ang)])
        ring.append(ring[0])
        feats = [
            {
                "type": "Feature",
                "geometry": {"type": "Polygon", "coordinates": [ring]},
                "properties": {"id": "big-poly", "score": float("nan")},
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-122.4, 37.8]},
                "properties": {"id": "sf-pt", "score": float("inf")},
            },
        ]

        idx = _SpatialLayerIndex(feats, tile_cache_size=2)
        # Sanitized once inside __init__
        assert idx.items[0][1]["properties"]["score"] is None
        assert idx.items[1][1]["properties"]["score"] is None

        # Tile covering SF at z=6
        z, x, y = 6, 10, 24
        clipped = idx.query_tile(z, x, y, clip_to_tile=True, simplify=True)
        raw = idx.query_tile(z, x, y, clip_to_tile=False, simplify=False)
        assert len(clipped["features"]) == len(raw["features"])
        # Point geometry is preserved verbatim
        pts_clipped = [
            f for f in clipped["features"] if f["geometry"]["type"] == "Point"
        ]
        assert len(pts_clipped) == 1
        assert pts_clipped[0]["geometry"]["coordinates"] == [-122.4, 37.8]
        # Clipped polygon stays within buffered tile bounds when Shapely is installed
        try:
            import shapely  # noqa: F401

            has_shapely = True
        except ImportError:
            has_shapely = False
        if has_shapely:
            poly_clipped = [
                f for f in clipped["features"] if f["geometry"]["type"] != "Point"
            ][0]
            all_xs = [
                c[0]
                for ring_c in poly_clipped["geometry"]["coordinates"]
                for c in ring_c
            ]
            assert min(all_xs) > -130.0
            assert max(all_xs) < -115.0

        # LRU cache hit / miss / eviction
        b1 = idx.get_tile_bytes(6, 10, 24)
        b2 = idx.get_tile_bytes(6, 10, 24)
        assert b1 == b2
        assert idx.tile_cache_misses == 1
        assert idx.tile_cache_hits == 1
        idx.get_tile_bytes(6, 11, 24)
        idx.get_tile_bytes(6, 12, 24)  # Exceeds cache_size=2 -> evicts (6, 10, 24)
        assert len(idx._tile_cache) == 2
        assert (6, 10, 24) not in idx._tile_cache

    def test_http_tile_cache_and_weakref_cleanup(self):
        fc = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [-122.4, 37.8]},
                    "properties": {"val": float("nan")},
                }
            ],
        }
        try:

            class _DummyWidget:
                pass

            w = _DummyWidget()
            info = register_local_vector_layer("weakref-layer", fc, tile_cache_size=4)
            bind_layer_to_widget(w, "weakref-layer")
            assert "weakref-layer" in _layers_registry

            tile_url = info["tile_url"].format(z=2, x=0, y=1)
            with urllib.request.urlopen(tile_url, timeout=5) as resp:
                assert resp.status == 200
                data1 = json.loads(resp.read().decode("utf-8"))
            with urllib.request.urlopen(tile_url, timeout=5) as resp:
                assert resp.status == 200
                data2 = json.loads(resp.read().decode("utf-8"))
            assert data1 == data2
            assert _layers_registry["weakref-layer"].tile_cache_hits >= 1

            # Drop widget -> weakref finalizer cleans up the registered layer
            del w
            gc.collect()
            assert "weakref-layer" not in _layers_registry

            # Collecting an older widget must not evict a newer replacement layer
            w_old = _DummyWidget()
            w_new = _DummyWidget()
            register_local_vector_layer("shared-key", fc)
            bind_layer_to_widget(w_old, "shared-key")
            register_local_vector_layer("shared-key", fc)
            bind_layer_to_widget(w_new, "shared-key")
            del w_old
            gc.collect()
            assert "shared-key" in _layers_registry
            del w_new
            gc.collect()
            assert "shared-key" not in _layers_registry
        finally:
            stop_vector_tile_server()

    def test_registry_lock_is_reentrant_for_gc_finalizers(self):
        fc = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [-122.4, 37.8]},
                    "properties": {},
                }
            ],
        }
        try:
            register_local_vector_layer("reentrant-layer", fc)
            assert "reentrant-layer" in _layers_registry
            # Simulate a GC weakref finalizer invoking unregister on the same thread
            # while _registry_lock is already held
            with _registry_lock:
                unregister_local_vector_layer("reentrant-layer")
            assert "reentrant-layer" not in _layers_registry
        finally:
            stop_vector_tile_server()

    def test_tile_cache_byte_budget_and_registry_eviction_warning(self):
        feats = [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-122.4, 37.8]},
                "properties": {"payload": "x" * 200},
            }
        ]
        # Allow 10 tiles by count, but cap total cached bytes so only 1 tile fits
        idx = _SpatialLayerIndex(feats, tile_cache_size=10, max_tile_cache_bytes=400)
        b1 = idx.get_tile_bytes(6, 10, 24)
        assert len(b1) <= 400
        assert len(idx._tile_cache) == 1
        idx.get_tile_bytes(6, 11, 24)
        assert idx._tile_cache_bytes <= 400

        fc = {"type": "FeatureCollection", "features": feats}
        try:
            register_local_vector_layer("cap-layer-1", fc, max_registered_layers=1)
            with pytest.warns(RuntimeWarning, match="cap-layer-1"):
                register_local_vector_layer("cap-layer-2", fc, max_registered_layers=1)
            assert "cap-layer-1" not in _layers_registry
            assert "cap-layer-2" in _layers_registry
        finally:
            stop_vector_tile_server()


class TestViewshedDotDensityAndDeckDedup:
    """Verify O(N) viewshed, prepared dot density, and DeckGLMap mixin deduplication."""

    def test_viewshed_include_geojson_false_and_accuracy(self):
        n = 25
        dem = np.full((n, n), 100.0)
        dem[:, 15] = 400.0  # Tall ridge blocking everything past col 15
        bounds = [-122.5, 37.5, -122.0, 38.0]

        res_with = compute_viewshed(
            dem, bounds, -122.4, 37.75, observer_height=25.0, include_geojson=True
        )
        res_without = compute_viewshed(
            dem, bounds, -122.4, 37.75, observer_height=25.0, include_geojson=False
        )
        assert res_with["visible_mask"] == res_without["visible_mask"]
        assert res_with["visible_count"] == res_without["visible_count"]
        assert res_without["geojson"] is None
        assert len(res_with["geojson"]["features"]) == res_with["visible_count"]
        # Cells behind the ridge at row 12, col 20 must be blocked
        assert res_with["visible_mask"][12][20] is False
        # Cells in front of the ridge (within Earth horizon for 25m tower) must be visible
        assert res_with["visible_mask"][12][10] is True

    def test_viewshed_exact_agreement_with_brute_force_reference(self):
        rng = np.random.default_rng(123)
        rows, cols = 29, 31
        yy, xx = np.mgrid[0:rows, 0:cols]
        # Complex terrain with two ridges, a valley, random relief, and NaN holes
        dem = (
            150.0
            + 80.0 * np.sin(xx / 3.5) * np.cos(yy / 4.0)
            + 140.0 * np.exp(-((xx - 19.0) ** 2) / 6.0)
            - 70.0 * np.exp(-((yy - 14.0) ** 2) / 8.0)
            + rng.normal(0.0, 12.0, (rows, cols))
        )
        dem[5, 10] = np.nan
        dem[14, 18] = np.nan
        bounds = [-122.5, 37.5, -122.0, 38.0]
        obs_lng, obs_lat = -122.36, 37.76

        def _brute_force_viewshed(
            elev: np.ndarray,
            bnds: list[float],
            olng: float,
            olat: float,
            obs_h: float,
            tgt_h: float,
            max_dist: float | None,
            curv: bool,
        ) -> list[list[bool]]:
            west, south, east, north = map(float, bnds)
            r_cnt, c_cnt = elev.shape
            dx_deg = (east - west) / c_cnt
            dy_deg = (north - south) / r_cnt
            mid_lat = 0.5 * (south + north)
            m_lat = 111_320.0
            m_lng = 111_320.0 * max(0.01, math.cos(math.radians(mid_lat)))
            oc = int(max(0, min(c_cnt - 1, math.floor((olng - west) / dx_deg))))
            orow = int(max(0, min(r_cnt - 1, math.floor((north - olat) / dy_deg))))
            oz = float(elev[orow, oc]) + obs_h
            eff_r = 6_371_008.8 / (1.0 - 0.13)
            vis = np.zeros((r_cnt, c_cnt), dtype=bool)
            vis[orow, oc] = True
            for r in range(r_cnt):
                lat = north - (r + 0.5) * dy_deg
                dy_m = (lat - olat) * m_lat
                for c in range(c_cnt):
                    if r == orow and c == oc:
                        continue
                    tg = elev[r, c]
                    if not math.isfinite(tg):
                        continue
                    lng = west + (c + 0.5) * dx_deg
                    dist_m = math.hypot((lng - olng) * m_lng, dy_m)
                    if max_dist is not None and dist_m > max_dist:
                        continue
                    if dist_m <= 1e-6:
                        vis[r, c] = True
                        continue
                    c_tgt = (dist_m * dist_m) / (2.0 * eff_r) if curv else 0.0
                    t_slope = (float(tg) + tgt_h - c_tgt - oz) / dist_m
                    dr = r - orow
                    dc = c - oc
                    steps = max(abs(dr), abs(dc))
                    if steps <= 1:
                        vis[r, c] = True
                        continue
                    blocked = False
                    for k in range(1, steps):
                        frac = k / steps
                        sr = int(np.rint(orow + dr * frac))
                        sc = int(np.rint(oc + dc * frac))
                        sv = elev[sr, sc]
                        if not math.isfinite(sv):
                            continue
                        sd = dist_m * frac
                        cs = (sd * sd) / (2.0 * eff_r) if curv else 0.0
                        if (float(sv) - cs - oz) / sd > t_slope:
                            blocked = True
                            break
                    if not blocked:
                        vis[r, c] = True
            return vis.tolist()

        for earth_curv, max_dist in ((True, None), (False, 25_000.0)):
            actual = compute_viewshed(
                dem,
                bounds,
                obs_lng,
                obs_lat,
                observer_height=20.0,
                target_height=3.0,
                max_distance_m=max_dist,
                earth_curvature=earth_curv,
                include_geojson=False,
            )
            expected = _brute_force_viewshed(
                dem, bounds, obs_lng, obs_lat, 20.0, 3.0, max_dist, earth_curv
            )
            assert actual["visible_mask"] == expected

    def test_dot_density_prepared_polygon_containment(self):
        shapely_geom = pytest.importorskip("shapely.geometry")
        # Concave L-shaped polygon
        ring = [
            [-122.0, 37.0],
            [-121.0, 37.0],
            [-121.0, 37.4],
            [-121.6, 37.4],
            [-121.6, 38.0],
            [-122.0, 38.0],
            [-122.0, 37.0],
        ]
        fc = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Polygon", "coordinates": [ring]},
                    "properties": {"pop": 2000},
                }
            ],
        }
        dots = dot_density_data(fc, "pop", value_per_dot=100.0, seed=7)
        assert len(dots["features"]) == 20
        poly = shapely_geom.Polygon(ring)
        for feat in dots["features"]:
            pt = shapely_geom.Point(feat["geometry"]["coordinates"])
            assert poly.contains(pt)

    def test_deckgl_inherits_gl_deck_overlay_mixin(self):
        assert issubclass(DeckGLMap, GLDeckOverlayMixin)
        m = DeckGLMap(controls={})
        m.add_text_layer([{"coordinates": [-122.4, 37.8], "text": "Hi"}], name="txt")
        assert "txt" in m._deck_layers
        assert "txt" not in m._layers
        txt_call = [c for c in m._js_calls if c["method"] == "addTextLayer"][-1]
        assert txt_call["kwargs"]["getColor"] == [255, 255, 255, 255]

        m.add_arc_layer(
            [{"source": [0, 0], "target": [1, 1]}], name="arc1", greatCircle=True
        )
        assert "arc1" in m._deck_layers
        assert m._js_calls[-1]["kwargs"]["greatCircle"] is True
        m.remove_arc_layer("arc1")
        assert "arc1" not in m._deck_layers
        assert m._js_calls[-1]["method"] == "removeDeckLayer"
        assert m._js_calls[-1]["args"] == ["arc1"]

        m.add_point_cloud_layer([{"position": [0, 0, 10]}], name="pc1")
        assert "pc1" in m._deck_layers
        m.remove_point_cloud_layer("pc1")
        assert "pc1" not in m._deck_layers
        assert m._js_calls[-1]["method"] == "removeDeckLayer"
        assert m._js_calls[-1]["args"] == ["pc1"]
