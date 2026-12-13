"""Tests for the anymap_ts package initialization and exports."""

from __future__ import annotations

import pytest

import anymap_ts
from anymap_ts import (
    BACKEND_CAPABILITIES,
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
    Map,
    MapboxMap,
    MapLibreMap,
    MapProtocol,
    MapWidget,
    OpenLayersMap,
    PotreeViewer,
    RustGISMap,
)

ALL_WIDGET_SPECS = [
    ("maplibre", MapLibreMap, {"controls": {}}),
    ("mapbox", MapboxMap, {"access_token": "test", "controls": {}}),
    ("leaflet", LeafletMap, {"controls": {}}),
    ("openlayers", OpenLayersMap, {"controls": {}}),
    ("deckgl", DeckGLMap, {"controls": {}}),
    ("cesium", CesiumMap, {}),
    ("keplergl", KeplerGLMap, {}),
    ("potree", PotreeViewer, {}),
    ("geolibre", GeoLibreMap, {}),
    ("googlemaps", GoogleMapsMap, {}),
    ("rustgis", RustGISMap, {}),
    ("arcgis", ArcGISMap, {}),
    ("d3geo", D3GeoMap, {}),
    ("globegl", GlobeGLMap, {}),
    ("azuremaps", AzureMapsMap, {}),
    ("echarts", EChartsMap, {}),
]


class TestPackageExports:
    """Tests for package-level exports."""

    def test_version_exists(self) -> None:
        assert hasattr(anymap_ts, "__version__")
        assert isinstance(anymap_ts.__version__, str)
        assert len(anymap_ts.__version__) > 0

    def test_map_is_maplibre(self) -> None:
        assert Map is MapLibreMap

    def test_all_16_backends_exported(self) -> None:
        assert len(ALL_WIDGET_SPECS) == len(BACKEND_CAPABILITIES)
        assert "Map" in anymap_ts.__all__
        for backend_key, widget_cls, _ in ALL_WIDGET_SPECS:
            assert backend_key in BACKEND_CAPABILITIES
            assert widget_cls.__name__ in anymap_ts.__all__


class TestWidgetImportsAndProtocol:
    """Parametrized tests across all 16 mapping widget classes."""

    @pytest.mark.parametrize("backend_key,widget_cls,kwargs", ALL_WIDGET_SPECS)
    def test_widget_instantiation_and_inheritance(
        self, backend_key: str, widget_cls: type[MapWidget], kwargs: dict
    ) -> None:
        del backend_key
        widget = widget_cls(**kwargs)
        assert isinstance(widget, widget_cls)
        assert isinstance(widget, MapWidget)
        assert isinstance(widget, MapProtocol)
        assert callable(widget.call_js_method)
        assert callable(widget.set_center)
        assert callable(widget.set_zoom)
        assert callable(widget.fly_to)
        assert callable(widget.fit_bounds)
        assert callable(widget.to_html)

    def test_deckgl_is_standalone_mapwidget(self) -> None:
        m = DeckGLMap(controls={})
        assert isinstance(m, MapWidget)
        assert isinstance(m, DeckGLMap)
        assert not isinstance(m, MapLibreMap)
