"""Tests for Phase 2 Python API improvements (issue #241)."""

from __future__ import annotations

import asyncio
import warnings
from typing import Any

import pytest

from anymap_ts import (
    ArcGISMap,
    AzureMapsMap,
    CesiumMap,
    ControlGridOptions,
    D3GeoMap,
    DeckGLMap,
    EChartsMap,
    Encoding,
    GeoLibreMap,
    GlobeGLMap,
    GoogleMapsMap,
    KeplerGLMap,
    Layer,
    LayerableMapProtocol,
    LayerHandle,
    LeafletMap,
    MapboxMap,
    MapLibreMap,
    MapProtocol,
    OpenLayersMap,
    PotreeViewer,
    RasterRenderOptions,
    RustGISMap,
    VectorMapProtocol,
)
from anymap_ts.styling import (
    normalize_colormap_colors,
    normalize_colormap_stops,
    resolve_vector_style,
)

SAMPLE_POINTS: dict[str, Any] = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [-122.4, 37.8]},
            "properties": {"name": "SF", "pop": 870000, "region": "West"},
        },
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [-74.0, 40.7]},
            "properties": {"name": "NYC", "pop": 8300000, "region": "East"},
        },
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [-87.6, 41.9]},
            "properties": {"name": "Chicago", "pop": 2700000, "region": "Midwest"},
        },
    ],
}

SAMPLE_POLYGONS: dict[str, Any] = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]],
            },
            "properties": {"id": 1, "value": 10.0, "kind": "urban"},
        },
        {
            "type": "Feature",
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[1, 0], [2, 0], [2, 1], [1, 1], [1, 0]]],
            },
            "properties": {"id": 2, "value": 50.0, "kind": "rural"},
        },
        {
            "type": "Feature",
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[2, 0], [3, 0], [3, 1], [2, 1], [2, 0]]],
            },
            "properties": {"id": 3, "value": 90.0, "kind": "forest"},
        },
    ],
}


def _find_calls(m: Any, method: str) -> list[dict[str, Any]]:
    return [c for c in m._js_calls if c["method"] == method]


class TestStylingNormalizers:
    """Shared colormap and declarative vector style resolution helpers."""

    def test_normalize_colormap_colors_from_name_and_list(self) -> None:
        colors = normalize_colormap_colors("viridis", n=5)
        assert len(colors) == 5
        assert all(c.startswith("#") for c in colors)

        explicit = ["#000000", "#ffffff"]
        assert normalize_colormap_colors(explicit) == explicit

        with pytest.raises(ValueError, match="non-empty"):
            normalize_colormap_colors([])

    def test_normalize_colormap_stops(self) -> None:
        stops = normalize_colormap_stops("plasma", n=4)
        assert len(stops) == 5  # Leading transparent 0.0 stop + 4 palette stops
        assert stops[0] == [0.0, "rgba(0,0,0,0)"]
        assert stops[-1][0] == 1.0
        assert all(isinstance(c, str) and c.startswith("#") for _, c in stops[1:])

        # Pass-through for explicit stops
        custom = [[0.0, "#0000ff"], [1.0, "#ff0000"]]
        assert normalize_colormap_stops(custom) == custom

        # Hex list converted to evenly spaced stops
        from_list = normalize_colormap_stops(["#111111", "#888888", "#eeeeee"])
        assert from_list == [[0.0, "#111111"], [0.5, "#888888"], [1.0, "#eeeeee"]]

    def test_resolve_vector_style_numeric_categorical_and_flat(self) -> None:
        # Numeric column -> graduated paint + legend items
        paint, legend = resolve_vector_style(
            SAMPLE_POLYGONS,
            layer_type="fill",
            color="value",
            colormap="viridis",
            k=3,
            opacity=0.6,
        )
        assert isinstance(paint["fill-color"], list)
        assert paint["fill-opacity"] == 0.6
        assert legend is not None and len(legend) >= 1

        # Categorical column -> match expression + legend items
        paint_cat, legend_cat = resolve_vector_style(
            SAMPLE_POLYGONS,
            layer_type="fill",
            color="kind",
        )
        assert paint_cat["fill-color"][0] == "match"
        assert legend_cat is not None and len(legend_cat) == 3

        # Flat CSS color -> literal color, no auto legend
        paint_flat, legend_flat = resolve_vector_style(
            SAMPLE_POINTS,
            layer_type="circle",
            color="#e63946",
            opacity=0.75,
        )
        assert paint_flat["circle-color"] == "#e63946"
        assert paint_flat["circle-opacity"] == 0.75
        assert legend_flat == []


class TestDeclarativeAddVector:
    """Declarative styling, explore.Layer / Encoding, and interactivity on add_vector."""

    def test_add_vector_numeric_color_tooltip_popup_hover_legend(self) -> None:
        m = MapLibreMap()
        handle = m.add_vector(
            SAMPLE_POLYGONS,
            name="parcels",
            color="value",
            colormap="YlOrRd",
            k=3,
            opacity=0.75,
            visible=False,
            before_id="water",
            legend=True,
            legend_title="Parcel Value",
            tooltip=["id", "value"],
            popup=True,
            hover=True,
        )
        assert isinstance(handle, LayerHandle)
        assert handle == "parcels"

        layer_calls = _find_calls(m, "addGeoJSON")
        assert len(layer_calls) == 1
        spec = layer_calls[0]["kwargs"]
        assert spec["name"] == "parcels"
        assert spec["beforeId"] == "water"
        assert isinstance(spec["paint"]["fill-color"], list)
        assert spec["paint"]["fill-opacity"] == 0.75
        vis_calls = _find_calls(m, "setVisibility")
        assert vis_calls[-1]["args"] == ["parcels", False]

        assert m._layers["parcels"]["visible"] is False
        assert m._layers["parcels"]["opacity"] == 0.75

        assert len(_find_calls(m, "addTooltip")) == 1
        assert len(_find_calls(m, "addPopup")) == 1
        assert len(_find_calls(m, "addHoverEffect")) == 1
        legend_calls = _find_calls(m, "addLegend")
        assert len(legend_calls) == 1
        assert legend_calls[0]["kwargs"]["title"] == "Parcel Value"

    def test_add_vector_accepts_explore_layer_and_encoding(self) -> None:
        m = MapLibreMap()
        spec_layer = Layer(
            data=SAMPLE_POINTS,
            name="cities",
            encoding=Encoding(color="region", opacity=0.9),
            tooltip=True,
        )
        handle = m.add_vector(spec_layer, legend=True)
        assert handle == "cities"
        spec = _find_calls(m, "addGeoJSON")[-1]["kwargs"]
        assert spec["paint"]["circle-color"][0] == "match"
        assert spec["paint"]["circle-opacity"] == 0.9
        assert len(_find_calls(m, "addTooltip")) == 1
        assert len(_find_calls(m, "addLegend")) == 1

    def test_add_geojson_forwards_declarative_kwargs(self) -> None:
        m = MapLibreMap()
        handle = m.add_geojson(
            SAMPLE_POINTS,
            name="pts",
            color="#3366ff",
            opacity=0.5,
            visible=False,
            before_id="labels",
            tooltip="name",
        )
        assert handle == "pts"
        spec = _find_calls(m, "addGeoJSON")[-1]["kwargs"]
        assert spec["beforeId"] == "labels"
        assert spec["paint"]["circle-color"] == "#3366ff"
        assert spec["paint"]["circle-opacity"] == 0.5
        assert _find_calls(m, "setVisibility")[-1]["args"] == ["pts", False]
        assert len(_find_calls(m, "addTooltip")) == 1


class TestParameterStandardization:
    """Standardized name, colormap, filter, visibility, opacity, before_id, options."""

    def test_name_and_layer_id_aliases_and_conflicts(self) -> None:
        m = MapLibreMap()

        h1 = m.add_choropleth(
            SAMPLE_POLYGONS,
            column="value",
            name="choro1",
            colormap="viridis",
            k=3,
            opacity=0.6,
            visible=False,
            before_id="roads",
        )
        assert h1 == "choro1"
        assert m._layers["choro1"]["visible"] is False
        assert m._layers["choro1"]["opacity"] == 0.6
        choro_kw = _find_calls(m, "addChoropleth")[0]["kwargs"]
        assert choro_kw["beforeId"] == "roads"
        assert choro_kw["fillOpacity"] == 0.6
        assert _find_calls(m, "setVisibility")[-1]["args"] == ["choro1", False]

        with pytest.raises(ValueError, match="not both"):
            m.add_choropleth(
                SAMPLE_POLYGONS,
                column="value",
                layer_id="a",
                name="b",
            )

        h2 = m.add_pmtiles_layer(
            "https://example.com/tiles.pmtiles",
            name="pm1",
            opacity=0.5,
            visible=False,
            before_id="roads",
        )
        assert h2 == "pm1"
        pm_call = _find_calls(m, "addPMTilesLayer")[-1]["kwargs"]
        assert pm_call["id"] == "pm1"
        assert pm_call["beforeId"] == "roads"
        assert pm_call["opacity"] == 0.5
        assert pm_call["visible"] is False

        h3 = m.add_3d_buildings(name="bldg")
        assert h3 == "bldg"
        assert "bldg" in m._layers

        m.add_legend(
            title="Test",
            labels=["Low", "High"],
            colors=["#00f", "#f00"],
            name="my-legend",
        )
        assert "my-legend" in m._controls

        m.add_colorbar(colormap="viridis", vmin=0, vmax=1, name="my-cbar")
        assert "my-cbar" in m._controls

        with pytest.raises(ValueError, match="not both"):
            m.add_colorbar(colormap="viridis", colorbar_id="a", name="b")

    def test_colormap_normalization_in_heatmap_and_zarr(self) -> None:
        m = MapLibreMap()
        h_heat = m.add_heatmap(
            SAMPLE_POINTS,
            name="heat1",
            colormap="plasma",
            opacity=0.7,
            visible=False,
            before_id="labels",
        )
        assert h_heat == "heat1"
        heat_spec = _find_calls(m, "addGeoJSON")[-1]["kwargs"]
        assert heat_spec["beforeId"] == "labels"
        assert heat_spec["paint"]["heatmap-opacity"] == 0.7
        assert heat_spec["paint"]["heatmap-color"][0] == "interpolate"
        assert _find_calls(m, "setVisibility")[-1]["args"] == ["heat1", False]

        h_zarr = m.add_zarr_layer(
            "https://example.com/data.zarr",
            variable="temp",
            name="zarr1",
            colormap="viridis",
        )
        assert h_zarr == "zarr1"
        zarr_call = _find_calls(m, "addZarrLayer")[-1]["kwargs"]
        assert isinstance(zarr_call["colormap"], list)
        assert len(zarr_call["colormap"]) == 8

    def test_filter_alias_across_sync_and_async(self) -> None:
        m = MapLibreMap()
        m.add_vector(SAMPLE_POINTS, name="pts")
        m.set_filter("pts", filter=["==", ["get", "region"], "West"])
        assert m._layers["pts"]["filter"] == ["==", ["get", "region"], "West"]

        with pytest.raises(ValueError, match="Conflicting"):
            m.set_filter("pts", ["==", 1, 1], filter=["==", 2, 2])

        dispatched: list[tuple[str, dict[str, Any]]] = []
        orig_ephemeral = m._call_js_method_ephemeral

        def spy_ephemeral(method: str, *args: Any, **kwargs: Any) -> None:
            dispatched.append((method, kwargs))
            orig_ephemeral(method, *args, **kwargs)

        m._call_js_method_ephemeral = spy_ephemeral  # type: ignore[method-assign]

        m.query_rendered_features(layers=["pts"], filter=["==", ["get", "name"], "SF"])
        assert dispatched[-1][0] == "queryRenderedFeatures"
        assert dispatched[-1][1]["filter"] == ["==", ["get", "name"], "SF"]

        m.query_source_features("pts", filter=["==", ["get", "name"], "NYC"])
        assert dispatched[-1][0] == "querySourceFeatures"
        assert dispatched[-1][1]["filter"] == ["==", ["get", "name"], "NYC"]

    def test_tile_layer_before_id_and_visible(self) -> None:
        m = MapLibreMap()
        h = m.add_tile_layer(
            "https://tile.example.com/{z}/{x}/{y}.png",
            name="tiles1",
            opacity=0.6,
            visible=False,
            before_id="water",
        )
        assert h == "tiles1"
        call_kw = _find_calls(m, "addTileLayer")[-1]["kwargs"]
        assert call_kw["beforeId"] == "water"
        assert _find_calls(m, "setVisibility")[-1]["args"] == ["tiles1", False]
        assert m._layers["tiles1"]["visible"] is False

    def test_options_dataclasses_and_raster_backend_routing(self) -> None:
        m = MapLibreMap()
        opts = RasterRenderOptions(
            colormap="terrain",
            rescale=[0.0, 2500.0],
            opacity=0.8,
            nodata=-9999.0,
            indexes=[1],
            fit_bounds=False,
        )
        h_cog = m.add_cog_layer(
            "https://example.com/dem.tif", name="cog1", options=opts
        )
        assert h_cog == "cog1"
        cog_kw = _find_calls(m, "addCOGLayer")[-1]["kwargs"]
        assert cog_kw["opacity"] == 0.8
        assert cog_kw["fitBounds"] is False

        h_wasm = m.add_cog_wasm_layer(
            "https://example.com/dem.tif", name="wasm1", options=opts
        )
        assert h_wasm == "wasm1"
        wasm_kw = _find_calls(m, "addCogWasmLayer")[-1]["kwargs"]
        assert wasm_kw["colormap"] == "terrain"
        assert wasm_kw["rescale"] == [0.0, 2500.0]
        assert wasm_kw["opacity"] == 0.8
        assert wasm_kw["nodata"] == -9999.0
        assert wasm_kw["fitBounds"] is False

        # add_raster(..., backend="deckgl") delegates to add_cog_layer with deckgl options
        deck_opts = RasterRenderOptions(opacity=0.8, fit_bounds=False)
        h_deck = m.add_raster(
            "https://example.com/dem.tif",
            name="r_deck",
            backend="deckgl",
            options=deck_opts,
        )
        assert h_deck == "r_deck"
        deck_cog_kw = _find_calls(m, "addCOGLayer")[-1]["kwargs"]
        assert deck_cog_kw["id"] == "r_deck"
        assert deck_cog_kw["opacity"] == 0.8
        assert deck_cog_kw["fitBounds"] is False

        grid_opts = ControlGridOptions(
            exclude=["minimap"],
            rows=2,
            columns=3,
            collapsed=False,
            title="Tools",
            gap=4,
        )
        m.add_control_grid(options=grid_opts)
        grid_kw = _find_calls(m, "addControlGrid")[-1]["kwargs"]
        assert grid_kw["exclude"] == ["minimap"]
        assert grid_kw["rows"] == 2
        assert grid_kw["columns"] == 3
        assert grid_kw["collapsed"] is False
        assert grid_kw["title"] == "Tools"
        assert grid_kw["gap"] == 4

    def test_add_image_layer_accepts_bounds_or_coordinates(self) -> None:
        m = MapLibreMap()
        h = m.add_image_layer(
            "https://example.com/overlay.png",
            bounds=[-122.5, 37.7, -122.3, 37.9],
            name="img-bounds",
            opacity=0.7,
        )
        assert h == "img-bounds"
        img_kw = _find_calls(m, "addImageLayer")[-1]["kwargs"]
        assert img_kw["coordinates"] == [
            [-122.5, 37.9],
            [-122.3, 37.9],
            [-122.3, 37.7],
            [-122.5, 37.7],
        ]

        with pytest.raises(ValueError, match="Either 'coordinates' or 'bounds'"):
            m.add_image_layer("https://example.com/overlay.png")


class TestCrossBackendHarmonization:
    """Harmonized parameter names across Leaflet, DeckGL, OpenLayers, and base fit_bounds."""

    def test_leaflet_harmonized_methods(self) -> None:
        m = LeafletMap()

        h_m = m.add_marker(-122.4, 37.8, popup="SF", name="sf-pin")
        assert isinstance(h_m, LayerHandle)
        assert h_m == "sf-pin"

        h_ch = m.add_choropleth(
            SAMPLE_POLYGONS,
            column="value",
            colormap="viridis",
            k=3,
            name="lf-choro",
        )
        assert isinstance(h_ch, LayerHandle)
        assert h_ch == "lf-choro"
        ch_kw = _find_calls(m, "addChoropleth")[-1]["kwargs"]
        assert len(ch_kw["colors"]) == 3

        with pytest.raises(ValueError, match="n_classes must be an integer"):
            m.add_choropleth(SAMPLE_POLYGONS, column="value", k=0)

        with pytest.raises(ValueError, match="Conflicting choropleth column"):
            m.add_choropleth(SAMPLE_POLYGONS, value_column="value", column="other")

        m.add_legend(
            title="Scale",
            labels=["Low", "High"],
            colors=["#0000ff", "#ff0000"],
        )
        leg_kw = _find_calls(m, "addLegend")[-1]["kwargs"]
        assert leg_kw["items"] == [
            {"label": "Low", "color": "#0000ff"},
            {"label": "High", "color": "#ff0000"},
        ]

        h_img1 = m.add_image_layer(
            "https://example.com/a.png",
            bounds=[-122.5, 37.7, -122.3, 37.9],
            name="lf-img1",
        )
        assert h_img1 == "lf-img1"

        h_img2 = m.add_image_layer(
            "https://example.com/b.png",
            coordinates=[
                [-122.5, 37.9],
                [-122.3, 37.9],
                [-122.3, 37.7],
                [-122.5, 37.7],
            ],
            name="lf-img2",
        )
        assert h_img2 == "lf-img2"

    def test_deckgl_add_tile_layer_url_alias(self) -> None:
        m = DeckGLMap()
        h = m.add_tile_layer(
            url="https://tile.openstreetmap.org/{z}/{x}/{y}.png",
            name="osm-deck",
        )
        assert isinstance(h, LayerHandle)
        assert h == "osm-deck"
        kw = _find_calls(m, "addTileLayer")[-1]["kwargs"]
        assert kw["data"] == "https://tile.openstreetmap.org/{z}/{x}/{y}.png"

        with pytest.raises(ValueError, match="Conflicting"):
            m.add_tile_layer(data="https://a", url="https://b")

    def test_openlayers_choropleth_colormap_alias(self) -> None:
        m = OpenLayersMap()
        m.add_choropleth(
            SAMPLE_POLYGONS,
            column="value",
            colormap="viridis",
            k=3,
            name="ol-choro",
        )
        assert "ol-choro" in m._layers

    def test_fit_bounds_handles_numpy_2d_array(self) -> None:
        np = pytest.importorskip("numpy")
        m = MapLibreMap()
        arr = np.array([[-122.5, 37.7], [-122.3, 37.9]])
        m.fit_bounds(arr)
        call = _find_calls(m, "fitBounds")[-1]
        assert call["args"][0] == [-122.5, 37.7, -122.3, 37.9]


class TestAsyncRpcParity:
    """Async RPC query methods and get_draw_data deprecation."""

    def test_async_rpc_query_methods_and_feature_collection(self) -> None:
        m = MapLibreMap()
        recorded: list[tuple[str, dict[str, Any]]] = []

        async def fake_rpc(
            method: str,
            *args: Any,
            timeout: float = 10.0,
            **kwargs: Any,
        ) -> Any:
            recorded.append((method, kwargs))
            if method == "rpcQueryRenderedFeatures":
                return SAMPLE_POINTS["features"][:1]
            if method == "rpcQuerySourceFeatures":
                return SAMPLE_POINTS["features"][:2]
            if method == "rpcGetVisibleFeatures":
                return SAMPLE_POINTS
            if method == "rpcGetLayerData":
                return SAMPLE_POINTS
            if method == "rpcQueryCogWasmPoint":
                return {"coordinates": [-122.4, 37.8], "values": [42.0]}
            return None

        m._call_js_rpc_async = fake_rpc  # type: ignore[method-assign]

        async def _run() -> None:
            fc_rendered = await m.query_rendered_features_async(
                layers=["pts"],
                filter=["==", ["get", "name"], "SF"],
                as_feature_collection=True,
            )
            assert isinstance(fc_rendered, dict)
            assert fc_rendered["type"] == "FeatureCollection"
            assert len(fc_rendered["features"]) == 1

            fc_source = await m.query_source_features_async(
                "pts",
                filter=["==", ["get", "region"], "West"],
                as_feature_collection=True,
            )
            assert isinstance(fc_source, dict)
            assert len(fc_source["features"]) == 2

            vis = await m.get_visible_features_async(layers=["pts"])
            assert vis["type"] == "FeatureCollection"
            assert len(vis["features"]) == 3

            gj = await m.to_geojson_async("pts")
            assert gj["type"] == "FeatureCollection"

            pt = await m.query_cog_wasm_point_async("cog1", -122.4, 37.8)
            assert pt["values"] == [42.0]

        asyncio.run(_run())
        rpc_methods = [name for name, _ in recorded]
        assert rpc_methods == [
            "rpcQueryRenderedFeatures",
            "rpcQuerySourceFeatures",
            "rpcGetVisibleFeatures",
            "rpcGetLayerData",
            "rpcQueryCogWasmPoint",
        ]

    def test_to_geopandas_async(self) -> None:
        pytest.importorskip("geopandas")
        m = MapLibreMap()

        async def fake_rpc(
            method: str, *args: Any, timeout: float = 10.0, **kwargs: Any
        ) -> Any:
            return SAMPLE_POINTS

        m._call_js_rpc_async = fake_rpc  # type: ignore[method-assign]
        gdf = asyncio.run(m.to_geopandas_async("pts"))
        assert len(gdf) == 3
        assert set(gdf["name"]) == {"SF", "NYC", "Chicago"}

    def test_get_draw_data_emits_deprecation_warning(self) -> None:
        m = MapLibreMap()
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            data = m.get_draw_data()
        assert data["type"] == "FeatureCollection"
        assert any(issubclass(w.category, DeprecationWarning) for w in caught)

    def test_save_draw_data_does_not_emit_deprecation_warning(self, tmp_path) -> None:
        pytest.importorskip("geopandas")
        m = MapLibreMap()
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            m.save_draw_data(tmp_path / "empty.geojson")
        assert not any(issubclass(w.category, DeprecationWarning) for w in caught)


class TestReviewRegressions:
    """Regression tests for Phase 2 code review findings."""

    def test_add_raster_deckgl_validates_options_and_emits_add_cog_layer(self) -> None:
        m = MapLibreMap()
        with pytest.raises(ValueError, match="raw bytes"):
            m.add_raster(b"II*\x00fake", backend="deckgl")

        with pytest.raises(ValueError, match="colormap"):
            m.add_raster(
                "https://example.com/dem.tif",
                name="dem-styled",
                backend="deckgl",
                colormap="viridis",
                vmin=0.0,
                vmax=100.0,
            )

        handle = m.add_raster(
            "https://example.com/rgb.tif",
            name="rgb-deck",
            backend="deckgl",
            opacity=0.75,
            fit_bounds=False,
        )
        assert handle == "rgb-deck"
        cog_kw = _find_calls(m, "addCOGLayer")[-1]["kwargs"]
        assert cog_kw["id"] == "rgb-deck"
        assert cog_kw["opacity"] == 0.75
        assert cog_kw["fitBounds"] is False

    def test_all_null_column_raises_clear_error(self) -> None:
        null_fc = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [0, 0]},
                    "properties": {"empty_col": None},
                }
            ],
        }
        with pytest.raises(ValueError, match="only null values"):
            resolve_vector_style(null_fc, layer_type="circle", color="empty_col")

    def test_explicit_colormap_and_k_override_encoding(self) -> None:
        m = MapLibreMap()
        m.add_vector(
            SAMPLE_POLYGONS,
            name="enc-override",
            encoding=Encoding(color="value", cmap="plasma", k=2),
            colormap="viridis",
            k=3,
        )
        paint = _find_calls(m, "addGeoJSON")[-1]["kwargs"]["paint"]
        # viridis starts with #440154 (plasma starts with #0d0887)
        assert "#440154" in str(paint["fill-color"])

    def test_tooltip_string_property_vs_template(self) -> None:
        m = MapLibreMap()
        m.add_vector(SAMPLE_POINTS, name="p1", tooltip="name")
        t1 = _find_calls(m, "addTooltip")[-1]["kwargs"]
        assert t1["properties"] == ["name"]
        assert t1["template"] == ""

        m.add_vector(SAMPLE_POINTS, name="p2", tooltip="{name}: {pop}")
        t2 = _find_calls(m, "addTooltip")[-1]["kwargs"]
        assert t2["template"] == "{name}: {pop}"

    def test_async_layer_rpcs_scoped_to_maplibre_and_validate_reply(self) -> None:
        assert not hasattr(LeafletMap, "to_geojson_async")
        assert not hasattr(LeafletMap, "get_visible_features_async")

        m = MapLibreMap()

        async def bad_rpc(*args: Any, **kwargs: Any) -> Any:
            return {"error": "unknown"}

        m._call_js_rpc_async = bad_rpc  # type: ignore[method-assign]
        with pytest.raises(RuntimeError, match="Unexpected RPC response"):
            asyncio.run(m.to_geojson_async("missing"))

    def test_resolve_vector_style_layer_types(self) -> None:
        paint_ext, legend_ext = resolve_vector_style(
            SAMPLE_POLYGONS,
            layer_type="fill-extrusion",
            color="value",
            k=3,
            opacity=0.8,
        )
        assert "fill-extrusion-color" in paint_ext
        assert "fill-color" not in paint_ext
        assert paint_ext["fill-extrusion-opacity"] == 0.8
        assert len(legend_ext) >= 1

        paint_sym, _ = resolve_vector_style(
            SAMPLE_POINTS,
            layer_type="symbol",
            color="#222222",
            opacity=0.9,
        )
        assert paint_sym["text-color"] == "#222222"
        assert paint_sym["text-opacity"] == 0.9
        assert "fill-color" not in paint_sym

        with pytest.raises(ValueError, match="not supported"):
            resolve_vector_style(SAMPLE_POINTS, layer_type="heatmap", color="#ff0000")

    def test_leaflet_marker_auto_id_tracks_layer_and_removes(self) -> None:
        m = LeafletMap()
        handle = m.add_marker(-122.4, 37.8, popup="Auto")
        assert isinstance(handle, LayerHandle)
        assert str(handle).startswith("marker")
        assert str(handle) in m._layers
        add_call = _find_calls(m, "addMarker")[-1]
        assert add_call["kwargs"]["id"] == str(handle)

        handle.remove()
        assert str(handle) not in m._layers
        rm_call = _find_calls(m, "removeMarker")[-1]
        assert rm_call["args"] == [str(handle)]

    def test_explicit_args_override_options_even_at_default_values(self) -> None:
        m = MapLibreMap()
        m.add_control_grid(
            collapsed=True,
            gap=2,
            options=ControlGridOptions(collapsed=False, gap=8),
        )
        grid_kw = _find_calls(m, "addControlGrid")[-1]["kwargs"]
        assert grid_kw["collapsed"] is True
        assert grid_kw["gap"] == 2

        m.add_cog_layer(
            "https://example.com/dem.tif",
            name="cog-explicit",
            opacity=1.0,
            fit_bounds=True,
            options=RasterRenderOptions(opacity=0.4, fit_bounds=False),
        )
        cog_kw = _find_calls(m, "addCOGLayer")[-1]["kwargs"]
        assert cog_kw["opacity"] == 1.0
        assert cog_kw["fitBounds"] is True

    def test_query_filter_conflict_raises(self) -> None:
        m = MapLibreMap()
        with pytest.raises(ValueError, match="Conflicting"):
            m.query_rendered_features(
                filter_expression=["==", 1, 1], filter=["==", 2, 2]
            )
        with pytest.raises(ValueError, match="Conflicting"):
            m.query_source_features(
                "s1", filter_expression=["==", 1, 1], filter=["==", 2, 2]
            )
        with pytest.raises(ValueError, match="Conflicting"):
            asyncio.run(
                m.query_rendered_features_async(
                    filter_expr=["==", 1, 1], filter=["==", 2, 2]
                )
            )
        with pytest.raises(ValueError, match="Conflicting"):
            asyncio.run(
                m.query_source_features_async(
                    "s1", filter_expr=["==", 1, 1], filter=["==", 2, 2]
                )
            )

    def test_normalize_colormap_colors_single_color(self) -> None:
        one = normalize_colormap_colors("viridis", n=1)
        assert len(one) == 1
        assert one[0].startswith("#")
        with pytest.raises(ValueError, match="n must be >= 1"):
            normalize_colormap_colors("viridis", n=0)
        with pytest.raises(ValueError, match="non-empty"):
            normalize_colormap_stops([])

    def test_image_layer_rejects_both_coordinates_and_bounds(self) -> None:
        coords4 = [[0, 1], [1, 1], [1, 0], [0, 0]]
        m = MapLibreMap()
        with pytest.raises(ValueError, match="not both"):
            m.add_image_layer(
                "https://example.com/a.png",
                coordinates=coords4,
                bounds=[0, 0, 1, 1],
            )
        lf = LeafletMap()
        with pytest.raises(ValueError, match="not both"):
            lf.add_image_layer(
                "https://example.com/a.png",
                bounds=[0, 0, 1, 1],
                coordinates=coords4,
            )

    def test_add_raster_deckgl_rejects_local_file(self, tmp_path) -> None:
        m = MapLibreMap()
        local_tif = tmp_path / "dem.tif"
        local_tif.write_bytes(b"II*\x00fake")
        with pytest.raises(ValueError, match="local file path"):
            m.add_raster(local_tif, backend="deckgl")

    def test_add_vector_auto_vector_tile_rejects_declarative_color(
        self, monkeypatch
    ) -> None:
        from anymap_ts import vector_tiles

        monkeypatch.setattr(
            vector_tiles, "should_auto_vector_tile", lambda data, threshold_mb=50: True
        )
        m = MapLibreMap()
        with pytest.raises(ValueError, match="auto_vector_tile=True"):
            m.add_vector(SAMPLE_POINTS, color="pop", auto_vector_tile=True)


class TestCrossBackendProtocols:
    """Protocol conformance across all 16 map backend classes."""

    ALL_BACKENDS = [
        MapLibreMap,
        MapboxMap,
        LeafletMap,
        OpenLayersMap,
        DeckGLMap,
        CesiumMap,
        KeplerGLMap,
        PotreeViewer,
        GeoLibreMap,
        GoogleMapsMap,
        RustGISMap,
        ArcGISMap,
        D3GeoMap,
        GlobeGLMap,
        AzureMapsMap,
        EChartsMap,
    ]

    VECTOR_BACKENDS = [
        cls for cls in ALL_BACKENDS if cls not in (KeplerGLMap, PotreeViewer)
    ]

    LAYERABLE_BACKENDS = [
        MapLibreMap,
        MapboxMap,
        LeafletMap,
        OpenLayersMap,
        DeckGLMap,
        CesiumMap,
        GeoLibreMap,
        GoogleMapsMap,
        RustGISMap,
        ArcGISMap,
        AzureMapsMap,
    ]

    @pytest.mark.parametrize("cls", ALL_BACKENDS)
    def test_all_backends_conform_to_map_protocol(self, cls: type) -> None:
        for attr in (
            "fly_to",
            "set_center",
            "set_zoom",
            "to_html",
            "layers",
            "layer",
            "to_dict",
            "save",
        ):
            assert hasattr(cls, attr), f"{cls.__name__} missing MapProtocol.{attr}"
        assert isinstance(cls.__new__(cls), MapProtocol)

    @pytest.mark.parametrize("cls", VECTOR_BACKENDS)
    def test_vector_backends_conform_to_vector_protocol(self, cls: type) -> None:
        for attr in ("add_geojson", "add_vector", "remove_layer", "set_visibility"):
            assert hasattr(
                cls, attr
            ), f"{cls.__name__} missing VectorMapProtocol.{attr}"
        assert isinstance(cls.__new__(cls), VectorMapProtocol)

    @pytest.mark.parametrize("cls", LAYERABLE_BACKENDS)
    def test_layerable_backends_conform_to_layerable_protocol(self, cls: type) -> None:
        for attr in ("add_basemap", "set_opacity"):
            assert hasattr(
                cls, attr
            ), f"{cls.__name__} missing LayerableMapProtocol.{attr}"
        assert isinstance(cls.__new__(cls), LayerableMapProtocol)
