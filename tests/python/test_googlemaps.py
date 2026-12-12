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
    m.add_tile_layer(
        "https://tiles.example.com/{z}/{x}/{y}.png?key=TileSecret777",
        name="secret-tiles",
    )
    html_safe = m.to_html(title="Safe Export") or ""
    assert "AIzaSuperSecretKey999" not in html_safe
    assert "TileSecret777" not in html_safe

    html_with_key = m.to_html(title="Local Preview", include_api_key=True) or ""
    assert "AIzaSuperSecretKey999" in html_with_key
    assert "TileSecret777" not in html_with_key


def test_googlemaps_capabilities_and_explore(monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "AIzaTest")
    assert "googlemaps" in BACKEND_CAPABILITIES
    caps = get_backend_capabilities("googlemaps")
    assert caps["basemaps"] is True
    assert caps["vector_geojson"] is True
    assert caps["offline_bundle"] is False

    m = explore(
        _sample_fc(), backend="googlemaps", basemap="roadmap", opacity=0.0, popup=False
    )
    assert isinstance(m, GoogleMapsMap)
    geojson_calls = [c for c in m._js_calls if c["method"] == "addGeoJSON"]
    assert geojson_calls
    assert geojson_calls[-1]["kwargs"]["style"]["fillOpacity"] == 0.0
    assert geojson_calls[-1]["kwargs"]["popupProperties"] is False


def test_googlemaps_project_roundtrip_and_marker_counter(monkeypatch):
    from anymap_ts.base import MapWidget
    from anymap_ts.export import _render_html_for_capture

    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
    m = GoogleMapsMap(
        center=[-122.4194, 37.7749],
        zoom=13,
        map_type="satellite",
        tilt=45,
        heading=90,
        map_id="DEMO_MAP_ID",
        traffic=True,
        transit=True,
        bicycling=False,
        api_key="AIzaRoundTripSecret",
    )
    m0 = m.add_marker(-122.4194, 37.7749, popup="First")
    assert m0 == "marker-0"

    # Capture helper keeps key for short-lived Playwright PNG/PDF capture
    capture_html = _render_html_for_capture(
        m, title="Export", use_cdn=False, cdn_url=None
    )
    assert "AIzaRoundTripSecret" in capture_html

    spec = m.to_dict()
    assert spec["backend"] == "googlemaps"
    assert "AIzaRoundTripSecret" not in str(spec)

    # Restore via base MapWidget.from_dict() AND verify Google settings + marker ID counter
    restored = MapWidget.from_dict(spec)
    assert isinstance(restored, GoogleMapsMap)
    assert restored.map_type == "satellite"
    assert restored.style == "satellite"
    assert restored.tilt == 45.0
    assert restored.heading == 90.0
    assert restored.map_id == "DEMO_MAP_ID"
    assert restored.traffic_enabled is True
    assert restored.transit_enabled is True
    assert restored.bicycling_enabled is False
    assert restored.api_key == ""

    m1 = restored.add_marker(-122.41, 37.78, popup="Second")
    assert m1 == "marker-1"
