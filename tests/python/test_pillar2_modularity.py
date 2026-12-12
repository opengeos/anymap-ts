"""Tests for Pillar 2: Shared GL Python Mixins & Code-Split Bundle Budgets."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from anymap_ts import MapboxMap, MapLibreMap
from anymap_ts.mixins import GLControlsMixin, GLLayersMixin


def test_gl_mixins_inherited_by_maplibre_and_mapbox():
    for cls in (MapLibreMap, MapboxMap):
        assert issubclass(cls, GLLayersMixin)
        assert issubclass(cls, GLControlsMixin)


@pytest.mark.parametrize("map_cls", [MapLibreMap, MapboxMap])
def test_shared_gl_layer_and_control_methods_work_identically(map_cls):
    m = map_cls(center=[-122.4, 37.8], zoom=10, controls={})

    # Layer styling & visibility helpers from GLLayersMixin
    m.set_visibility("my-layer", False)
    m.set_opacity("my-layer", 0.5)
    m.set_paint_property("my-layer", "fill-color", "#ff0000")
    m.set_layout_property("my-layer", "visibility", "visible")
    m.set_filter("my-layer", ["==", ["get", "active"], True])
    m.move_layer("my-layer", "other-layer")
    m.add_tooltip("my-layer", template="<b>{name}</b>")
    m.remove_tooltip("my-layer")
    m.set_projection("globe")

    # Controls from GLControlsMixin
    m.add_colorbar(
        colormap="viridis", vmin=0, vmax=100, label="Value", colorbar_id="cb1"
    )
    m.remove_colorbar("cb1")
    m.add_search_control(position="top-left")
    m.remove_search_control()
    m.add_measure_control(position="top-right")
    m.remove_measure_control()
    m.add_print_control(position="top-right")
    m.remove_print_control()
    m.add_coordinates_control(position="bottom-left")
    m.remove_coordinates_control()

    methods_called = [c["method"] for c in m._js_calls]
    for expected in (
        "setVisibility",
        "setOpacity",
        "setPaintProperty",
        "setLayoutProperty",
        "setFilter",
        "moveLayer",
        "addTooltip",
        "removeTooltip",
        "setProjection",
        "addColorbar",
        "removeColorbar",
        "addSearchControl",
        "removeSearchControl",
        "addMeasureControl",
        "removeMeasureControl",
        "addPrintControl",
        "removePrintControl",
        "addCoordinatesControl",
        "removeCoordinatesControl",
    ):
        assert expected in methods_called


def test_bundle_size_checker_reports_cdn_chunks():
    repo_root = Path(__file__).resolve().parents[2]
    script = repo_root / "scripts" / "check_bundle_size.mjs"
    result = subprocess.run(
        ["node", str(script), "--report"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr + result.stdout
    assert "All bundle sizes within budget." in result.stdout
