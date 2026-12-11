"""Tests for the standalone HTML export templates."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

TEMPLATES = Path(__file__).resolve().parents[2] / "anymap_ts" / "templates"
MAPLIBRE_TEMPLATES = ["maplibre.html", "deckgl.html"]


@pytest.mark.parametrize("name", MAPLIBRE_TEMPLATES)
def test_maplibre_plugins_pin_the_page_maplibre_version(name: str) -> None:
    """Plugins loaded from esm.sh must share the page's MapLibre and luma.gl.

    esm.sh resolves an open-ended ``maplibre-gl`` peer to the newest release, and
    MapLibre 6 broke the default import the plugins use, so the control grid and
    GeoEditor silently disappeared from exported HTML (#184). luma.gl likewise
    refuses to start when a plugin brings a version other than the deck.gl bundle's.

    Args:
        name: Template file name.
    """
    html = (TEMPLATES / name).read_text(encoding="utf-8")

    script = re.search(r"unpkg\.com/maplibre-gl@([0-9.]+)/dist/maplibre-gl\.js", html)
    assert script, "maplibre-gl script tag should pin an exact version"
    page_version = script.group(1)
    assert re.fullmatch(r"\d+\.\d+\.\d+", page_version)

    declared = re.search(r"const MAPLIBRE_VERSION = '([0-9.]+)';", html)
    assert declared and declared.group(1) == page_version

    deck_script = re.search(r"unpkg\.com/deck\.gl@([0-9.]+)/dist\.min\.js", html)
    assert deck_script, "deck.gl script tag should pin an exact version"
    deck_declared = re.search(r"const DECK_VERSION = '([0-9.]+)';", html)
    assert deck_declared and deck_declared.group(1) == deck_script.group(1)
    assert "`maplibre-gl@${MAPLIBRE_VERSION}`" in html
    assert "`@luma.gl/${p}@${DECK_VERSION}`" in html

    plugin_imports = re.findall(r"esm\.sh/(maplibre-gl-[a-z-]+@[^'`\s)]+)", html)
    assert plugin_imports, "expected maplibre-gl plugins loaded from esm.sh"
    for spec in plugin_imports:
        assert spec.endswith("?deps=${PLUGIN_DEPS}"), f"{spec} must pin its peers"
