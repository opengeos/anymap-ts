"""Tests for Phase 6: cartographic styling, spatial analysis, OGC protocols, timeline, Gaussian splatting."""

from __future__ import annotations

import numpy as np
import pytest

from anymap_ts import CesiumMap, DeckGLMap, MapLibreMap
from anymap_ts.analysis import (
    buffer_features,
    clip_features,
    compute_elevation_profile,
    inspect_raster_point,
    spatial_join,
    viewshed_analysis,
)
from anymap_ts.ogc import (
    arcgis_tile_url,
    build_arcgis_query_url,
    build_ogc_features_url,
    build_overpass_query,
    build_wfs_url,
    ogc_tiles_url,
    overpass_json_to_geojson,
    overture_maps_pmtiles_url,
)
from anymap_ts.styling import (
    bivariate_choropleth,
    categorical_style,
    dot_density_data,
    flow_map_style,
    graduated_style,
)
from anymap_ts.timeline import TimelineController, export_animation
from anymap_ts.utils import compute_breaks


class TestStylingAndClassification:
    """Tests for thematic styling helpers and expanded classification methods."""

    def test_expanded_classification_breaks(self) -> None:
        vals = [1.0, 2.0, 3.0, 5.0, 8.0, 13.0, 21.0, 34.0, 55.0, 89.0]
        for method in ("fisher_jenks", "headtail_breaks", "std_mean", "box_plot"):
            breaks = compute_breaks(vals, method, 4)
            assert len(breaks) == 5
            assert breaks[0] <= breaks[-1]

    def test_graduated_categorical_bivariate_dot_flow(self) -> None:
        polys = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]],
                    },
                    "properties": {"pop": 500, "income": 40, "zone": "urban"},
                },
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[1, 0], [2, 0], [2, 1], [1, 1], [1, 0]]],
                    },
                    "properties": {"pop": 1500, "income": 80, "zone": "rural"},
                },
            ],
        }
        paint, legend = graduated_style(polys, "pop", k=2, geometry_type="circle")
        assert "circle-color" in paint and "circle-radius" in paint
        assert len(legend) == 2

        cat_paint, cat_legend = categorical_style(polys, "zone", geometry_type="fill")
        assert cat_paint["fill-color"][0] == "match"
        assert len(cat_legend) == 2

        biv_fc, biv_paint, biv_legend = bivariate_choropleth(
            polys, "pop", "income", n=3
        )
        assert len(biv_fc["features"]) == 2
        assert "_bivar_color" in biv_fc["features"][0]["properties"]
        assert len(biv_legend) == 9
        assert "fill-color" in biv_paint

        dots = dot_density_data(polys, "pop", value_per_dot=250, seed=1)
        assert dots["type"] == "FeatureCollection"
        assert len(dots["features"]) == 8  # 2 + 6

        flow = flow_map_style("volume", min_value=0, max_value=1000)
        assert flow["line-width"][0] == "interpolate"


class TestSpatialAnalysis:
    """Tests for buffer, clip, sjoin, elevation profile, viewshed, raster inspection."""

    def test_buffer_clip_and_spatial_join(self) -> None:
        pt = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [-122.4, 37.8]},
                    "properties": {"name": "SF"},
                }
            ],
        }
        buffered = buffer_features(pt, distance_meters=1000)
        assert buffered["features"][0]["geometry"]["type"] in (
            "Polygon",
            "MultiPolygon",
        )

        mask = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [
                            [
                                [-123.0, 37.0],
                                [-122.0, 37.0],
                                [-122.0, 38.5],
                                [-123.0, 38.5],
                                [-123.0, 37.0],
                            ]
                        ],
                    },
                    "properties": {"region": "BayArea"},
                }
            ],
        }
        clipped = clip_features(buffered, mask)
        assert len(clipped["features"]) == 1

        joined = spatial_join(pt, mask)
        assert len(joined["features"]) == 1
        assert joined["features"][0]["properties"]["region"] == "BayArea"

    def test_elevation_profile_viewshed_and_raster_inspect(self) -> None:
        profile = compute_elevation_profile(
            [[-122.5, 37.7], [-122.4, 37.8]],
            elevation_fn=lambda lng, lat: (lng + 123.0) * 100.0 + (lat - 37.0) * 50.0,
            num_samples=10,
        )
        assert len(profile["elevations"]) == 10
        assert profile["total_distance_m"] > 10000
        assert profile["total_gain"] > 0

        vs = viewshed_analysis(
            -122.4,
            37.8,
            10.0,
            elevation_fn=lambda _x, _y: 50.0,
            radius_m=500,
            num_rays=8,
            samples_per_ray=4,
        )
        assert len(vs["features"]) == 32
        assert all(f["properties"]["visible"] is True for f in vs["features"])

        xr = pytest.importorskip("xarray")
        da = xr.DataArray(
            np.array([[10.0, 20.0], [30.0, 40.0]]),
            coords={"lat": [37.0, 38.0], "lon": [-123.0, -122.0]},
            dims=("lat", "lon"),
        )
        sample = inspect_raster_point(da, -122.0, 38.0)
        assert sample["values"] == [40.0]


class TestOGCAndEnterpriseProtocols:
    """Tests for OGC API, WFS, ArcGIS REST, Overpass, and Overture Maps URLs/methods."""

    def test_protocol_url_builders_and_overpass_parser(self) -> None:
        assert "collections/buildings/items" in build_ogc_features_url(
            "https://demo.pygeoapi.io/master",
            "buildings",
            bbox=[-1, -1, 1, 1],
            limit=50,
        )
        assert "{z}/{y}/{x}" in ogc_tiles_url("https://tiles.example.com", "ortho")
        assert "GetFeature" in build_wfs_url("https://wfs.example.com", "ns:roads")
        assert arcgis_tile_url("https://server/MapServer").endswith("/tile/{z}/{y}/{x}")
        assert "f=geojson" in build_arcgis_query_url("https://server/FeatureServer/0")
        ql = build_overpass_query({"amenity": "cafe"}, [-122.45, 37.75, -122.4, 37.8])
        assert '["amenity"="cafe"]' in ql

        escaped_ql = build_overpass_query(
            {"amenity": 'cafe"test'}, [-122.45, 37.75, -122.4, 37.8]
        )
        assert r"cafe\"test" in escaped_ql

        arcgis_with_token = build_arcgis_query_url(
            "https://server/FeatureServer/0?token=abc123", where="1=1"
        )
        assert "/FeatureServer/0/query?" in arcgis_with_token
        assert "token=abc123" in arcgis_with_token

        fc = overpass_json_to_geojson(
            {
                "elements": [
                    {
                        "type": "node",
                        "id": 1,
                        "lon": -122.4,
                        "lat": 37.8,
                        "tags": {"name": "Bean"},
                    },
                    {
                        "type": "way",
                        "id": 2,
                        "center": {"lon": -122.41, "lat": 37.79},
                        "tags": {"name": "Park"},
                    },
                ]
            }
        )
        assert len(fc["features"]) == 2
        assert "overturemaps.org" in overture_maps_pmtiles_url("buildings")

    def test_ogc_mixin_on_maplibre(self) -> None:
        m = MapLibreMap(controls={})
        lid = m.add_ogc_tiles("https://tiles.example.com", "roads", name="ogc-roads")
        assert lid == "ogc-roads"
        m.add_arcgis_layer(
            "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer",
            name="esri",
        )
        m.add_overture_layer(theme="buildings", name="ov-bldg")
        methods = {c["method"] for c in m._js_calls}
        assert {"addTileLayer", "addPMTilesLayer"}.issubset(methods)


class TestTimelineAndGaussianSplat:
    """Tests for unified timeline controller, GIF export, and 3D Gaussian Splatting."""

    def test_timeline_across_backends_and_gif_export(self, tmp_path) -> None:
        m = MapLibreMap(controls={})
        seen: list[tuple[int, int]] = []
        ctrl = m.add_time_control(
            steps=[2020, 2021, 2022],
            target_layer="events",
            time_property="year",
            on_step=lambda i, v: seen.append((i, v)),
        )
        assert isinstance(ctrl, TimelineController)
        ctrl.next_step()
        assert ctrl.current_step == 2021
        assert seen[-1] == (1, 2021)
        assert any(c["method"] == "setFilter" for c in m._js_calls)

        # Also works on Cesium (clock mode) and DeckGL (trips mode)
        c = CesiumMap()
        c_ctrl = c.add_time_control(
            steps=["2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"], mode="cesium_clock"
        )
        c_ctrl.next_step()
        assert any(call["method"] == "setClock" for call in c._js_calls)

        d = DeckGLMap(controls={})
        d_ctrl = d.add_time_control(
            steps=[0, 100, 200], target_layer="trips-1", mode="trips"
        )
        d_ctrl.set_step(2)
        assert any(call["method"] == "setTripsTime" for call in d._js_calls)

        # GIF assembly
        pil_image = pytest.importorskip("PIL.Image")
        f1 = tmp_path / "f1.png"
        f2 = tmp_path / "f2.png"
        pil_image.new("RGBA", (32, 32), (255, 0, 0, 255)).save(f1)
        pil_image.new("RGBA", (32, 32), (0, 0, 255, 255)).save(f2)
        gif = export_animation([f1, f2], tmp_path / "anim.gif", fps=5)
        assert gif.exists() and gif.stat().st_size > 0

    def test_maplibre_gaussian_splat(self) -> None:
        m = MapLibreMap(controls={})
        lid = m.add_gaussian_splat(
            "https://example.com/scene.splat", -122.4, 37.8, altitude=50, name="scene1"
        )
        assert lid == "scene1"
        assert m._js_calls[-1]["method"] == "addGaussianSplat"
        m.remove_gaussian_splat("scene1")
        assert m._js_calls[-1]["method"] == "removeGaussianSplat"
