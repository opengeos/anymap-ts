"""Tests for Pillar 4: Solar/3D GIS tools, Indoor Switcher & Universal Reactive Brushing."""

from __future__ import annotations

from datetime import datetime, timezone

import numpy as np
import pytest
import traitlets

from anymap_ts import (
    DeckGLMap,
    LeafletMap,
    MapLibreMap,
    estimate_cut_fill_volume,
    link_brushing,
    measure_3d_distance,
    solar_position,
)


def test_solar_position_solstice_noon_and_night():
    # June solstice near solar noon in Greenwich (lng=0, lat=51.5)
    noon = solar_position(51.5, 0.0, datetime(2025, 6, 21, 12, 0, tzinfo=timezone.utc))
    assert 55.0 < noon["altitude"] < 68.0
    assert 165.0 < noon["azimuth"] < 195.0
    assert noon["zenith"] == pytest.approx(90.0 - noon["altitude"], abs=0.01)

    # Midnight UTC at Greenwich -> sun below horizon
    midnight = solar_position(
        51.5, 0.0, datetime(2025, 6, 21, 0, 0, tzinfo=timezone.utc)
    )
    assert midnight["altitude"] < 0.0


def test_measure_3d_distance_and_cut_fill_volume():
    res = measure_3d_distance((-122.41, 37.78, 0.0), (-122.41, 37.78, 100.0))
    assert res["horizontal_m"] == pytest.approx(0.0, abs=0.01)
    assert res["vertical_m"] == pytest.approx(100.0)
    assert res["distance_3d_m"] == pytest.approx(100.0)
    assert res["slope_degrees"] == pytest.approx(90.0)

    slant = measure_3d_distance((-122.41, 37.78, 10.0), (-122.40, 37.78, 110.0))
    assert slant["distance_3d_m"] > slant["horizontal_m"]
    assert 0.0 < slant["slope_degrees"] < 90.0

    grid = np.array([[12.0, 14.0], [8.0, 10.0]])
    vol = estimate_cut_fill_volume(grid, reference_elevation=10.0, cell_size=2.0)
    # Cut: (2 + 4) * 4 = 24 m3; Fill: (2) * 4 = 8 m3; Net: 16 m3
    assert vol["cut_m3"] == pytest.approx(24.0)
    assert vol["fill_m3"] == pytest.approx(8.0)
    assert vol["net_m3"] == pytest.approx(16.0)
    assert vol["area_m2"] == pytest.approx(16.0)


def test_universal_reactive_brushing_across_maps_and_external_traitlet_widget():
    class MockChartWidget(traitlets.HasTraits):
        hovered_feature = traitlets.Dict(default_value={})
        selected_features = traitlets.List(default_value=[])

    m1 = MapLibreMap(center=[-122.4, 37.8], zoom=10, controls={})
    m2 = DeckGLMap(center=[-122.4, 37.8], zoom=10, controls={})
    m3 = LeafletMap(center=[-122.4, 37.8], zoom=10)
    chart = MockChartWidget()

    seen_selections: list[int] = []
    link = link_brushing(
        [m1, m2, m3, chart],
        sync_hover=True,
        sync_selection=True,
        sync_viewport=True,
        on_selection_change=lambda feats, _src: seen_selections.append(len(feats)),
    )
    assert link.active is True

    # Selection on MapLibre syncs to DeckGL, Leaflet, and Chart without recursion
    m1.set_selected_features([{"id": 1, "name": "SF"}, {"id": 2, "name": "Oakland"}])
    assert len(m2.selected_features) == 2
    assert len(m3.selected_features) == 2
    assert len(chart.selected_features) == 2
    assert seen_selections == [2]

    # Hover on Chart syncs back to all maps
    chart.hovered_feature = {"id": 2, "name": "Oakland"}
    assert m1.hovered_feature["name"] == "Oakland"
    assert m2.hovered_feature["name"] == "Oakland"

    # Viewport bounds sync across maps
    m1.viewport_bounds = [-122.5, 37.7, -122.3, 37.9]
    assert m2.viewport_bounds == [-122.5, 37.7, -122.3, 37.9]

    link.unlink()
    assert link.active is False
    m1.set_selected_features([])
    assert len(m2.selected_features) == 2


def test_indoor_sun_and_selection_controls_emit_js_calls():
    m = MapLibreMap(center=[-122.405, 37.788], zoom=15, controls={})
    m.add_indoor_control(floors=[3, 2, 1], target_layers=["rooms"], active_floor=2)
    sun = m.set_sun_position(azimuth=210.0, altitude=48.0)
    assert sun == {"azimuth": 210.0, "altitude": 48.0}
    m.add_sun_control(initial_hour=15.0)
    m.add_selection_control(mode="box", target_layers=["stations"])

    methods = [c["method"] for c in m._js_calls]
    assert "addIndoorControl" in methods
    assert "setSunPosition" in methods
    assert "addSunControl" in methods
    assert "addSelectionControl" in methods
