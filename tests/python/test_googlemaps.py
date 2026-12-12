"""Tests for GoogleMapsMap backend."""

from __future__ import annotations

import pytest

from anymap_ts import (
    BACKEND_CAPABILITIES,
    GoogleMapsMap,
    MapProtocol,
    explore,
    get_backend_capabilities,
)
from anymap_ts.googlemaps import GOOGLE_MAP_TYPES, get_google_maps_api_key


def _sample_fc() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-122.4194, 37.7749]},
                "properties": {"name": "San Francisco", "pop": 870000},
            }
        ],
    }


def test_googlemaps_init_env_and_validation(monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "AIzaEnvTestKey")
    assert get_google_maps_api_key() == "AIzaEnvTestKey"

    m = GoogleMapsMap(
        center=(-122.4194, 37.7749),
        zoom=12,
        map_type="hybrid",
        tilt=45.0,
        heading=90.0,
        traffic=True,
    )
    assert isinstance(m, MapProtocol)
    assert m.api_key == "AIzaEnvTestKey"
    assert m.center == [-122.4194, 37.7749]
    assert m.zoom == 12.0
    assert m.map_type == "hybrid"
    assert m.tilt == 45.0
    assert m.heading == 90.0
    assert m.traffic_enabled is True

    with pytest.raises(ValueError, match="Invalid Google Maps map_type"):
        GoogleMapsMap(map_type="invalid_type")

    assert {"roadmap", "satellite", "hybrid", "terrain"} == GOOGLE_MAP_TYPES


def test_googlemaps_layers_markers_shapes_and_controls():
    m = GoogleMapsMap(center=[-122.4194, 37.7749], zoom=11, api_key="AIzaExplicit")

    # Basemaps (native + xyzservices)
    m.add_basemap("satellite")
    assert m.map_type == "satellite"
    m.add_basemap("OpenStreetMap", opacity=0.6)
    assert "OpenStreetMap" in m._layers

    # GeoJSON / Vector
    gid = m.add_vector(_sample_fc(), name="cities", fit_bounds=False)
    assert gid == "cities"
    assert "cities" in m._layers

    # Markers & Popups
    mid = m.add_marker(-122.4194, 37.7749, popup="SF", label="S")
    assert mid
    mids = m.add_markers([{"lng": -122.4, "lat": 37.8, "popup": "Bay"}])
    assert len(mids) == 1
    m.remove_marker(mid)
    m.show_popup(-122.4194, 37.7749, "Hello Google Maps")

    # Shapes, GroundOverlay & Heatmap
    m.add_polyline([[-122.45, 37.75], [-122.40, 37.80]], name="route")
    m.add_polygon(
        [[-122.45, 37.75], [-122.40, 37.75], [-122.40, 37.80], [-122.45, 37.75]],
        name="zone",
    )
    m.add_circle(-122.4194, 37.7749, radius=500, name="buf")
    m.add_rectangle([-122.46, 37.74, -122.38, 37.81], name="bbox")
    m.add_image_overlay(
        "https://example.com/overlay.png",
        bounds=[-122.5, 37.7, -122.3, 37.9],
        name="img",
    )
    m.add_heatmap([[-122.4194, 37.7749, 2.0]], name="heat")

    # Native Google layers & Street View
    m.set_traffic_layer(True)
    m.set_transit_layer(True)
    m.set_bicycling_layer(True)
    m.set_street_view(-122.4194, 37.7749, heading=120.0, pitch=10.0, visible=True)

    # Controls & visibility/opacity/removal
    m.add_layer_control(position="top-right")
    m.add_legend(title="Cities", labels=["Major"], colors=["#2563eb"])
    m.set_visibility("cities", False)
    assert m._layers["cities"]["visible"] is False
    m.set_opacity("cities", 0.4)
    m.remove_layer("cities")
    assert "cities" not in m._layers
    m.remove_legend()
    m.remove_layer_control()

    methods = {c["method"] for c in m._js_calls}
    assert {
        "setMapType",
        "addTileLayer",
        "addGeoJSON",
        "addMarker",
        "removeMarker",
        "showPopup",
        "addPolyline",
        "addPolygon",
        "addCircle",
        "addRectangle",
        "addImageOverlay",
        "addHeatmap",
        "setTrafficLayer",
        "setTransitLayer",
        "setBicyclingLayer",
        "setStreetView",
        "addLayerControl",
        "addLegend",
        "setVisibility",
        "setOpacity",
        "removeLayer",
    }.issubset(methods)


def test_googlemaps_html_export_redacts_api_key_by_default():
    m = GoogleMapsMap(
        center=[-122.4194, 37.7749],
        zoom=12,
        api_key="AIzaSuperSecretKey999",
    )
    html_safe = m.to_html(title="Safe Export") or ""
    assert "AIzaSuperSecretKey999" not in html_safe

    html_with_key = m.to_html(title="Local Preview", include_api_key=True) or ""
    assert "AIzaSuperSecretKey999" in html_with_key


def test_googlemaps_capabilities_and_explore(monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "AIzaTest")
    assert "googlemaps" in BACKEND_CAPABILITIES
    caps = get_backend_capabilities("googlemaps")
    assert caps["basemaps"] is True
    assert caps["vector_geojson"] is True
    assert caps["offline_bundle"] is False

    m = explore(_sample_fc(), backend="googlemaps", basemap="roadmap")
    assert isinstance(m, GoogleMapsMap)
    assert any(c["method"] == "addGeoJSON" for c in m._js_calls)
