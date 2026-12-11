"""Tests for the standalone HTML exports across all map backends."""

from __future__ import annotations

import json
import re

import pytest

from anymap_ts import (
    CesiumMap,
    DeckGLMap,
    KeplerGLMap,
    LeafletMap,
    MapboxMap,
    MapLibreMap,
    OpenLayersMap,
    PotreeViewer,
)

BUNDLE_EXPORT_MAPS = [
    MapLibreMap,
    DeckGLMap,
    MapboxMap,
    LeafletMap,
    OpenLayersMap,
    CesiumMap,
    PotreeViewer,
]


def _extract_state(html: str) -> dict:
    match = re.search(r"const state = (\{.*?\n\});", html, re.DOTALL)
    assert match, "exported HTML should define const state"
    return json.loads(match.group(1))


@pytest.mark.parametrize("map_cls", BUNDLE_EXPORT_MAPS, ids=lambda c: c.__name__)
def test_bundle_export_uses_real_widget_bundle_and_mock_model(map_cls) -> None:
    """Bundle-backed exports embed the real widget ESM bundle and mock model."""
    m = map_cls()
    html = m.to_html(title="Bundle Export Test")

    assert "<title>Bundle Export Test</title>" in html
    assert 'id="anymap-bundle"' in html
    assert "function createStandaloneModel(" in html
    assert "URL.createObjectURL(blob)" in html
    state = _extract_state(html)
    assert "js_calls" in state


def test_maplibre_export_preserves_layers_sources_and_draw_data() -> None:
    """Exported state includes layers, sources, draw_data, and calls."""
    m = MapLibreMap(controls={})
    m.add_layer(
        "pts-layer",
        "circle",
        source={
            "type": "geojson",
            "data": {"type": "FeatureCollection", "features": []},
        },
    )
    m.load_draw_data(
        {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [0, 0]},
                    "properties": {},
                }
            ],
        }
    )

    state = _extract_state(m.to_html())

    assert "pts-layer-source" in state["sources"]
    assert "pts-layer" in state["layers"]
    assert len(state["draw_data"]["features"]) == 1


def test_keplergl_export_replays_js_calls_and_merges_config() -> None:
    """KeplerGL HTML export includes config layers/filters and replays js_calls."""
    m = KeplerGLMap()
    m.add_layer("point", "d1", {"lat": "lat", "lng": "lng"}, label="Sites")
    m.add_filter("d1", "score", filter_type="range", value=[1, 5])
    html = m.to_html()

    assert "state.js_calls" in html
    state = _extract_state(html)
    assert state["config"]["visState"]["layers"][0]["config"]["label"] == "Sites"
    assert state["config"]["visState"]["filters"][0]["name"] == ["score"]
