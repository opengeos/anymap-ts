"""Tests for CDN module loading (issue #92)."""

from __future__ import annotations

import pytest

import anymap_ts
from anymap_ts import (
    DEFAULT_CDN_BASE_URL,
    CesiumMap,
    DeckGLMap,
    KeplerGLMap,
    LeafletMap,
    MapboxMap,
    MapLibreMap,
    OpenLayersMap,
    PotreeViewer,
    __version__,
    get_cdn_base_url,
    get_cdn_config,
    is_cdn_enabled,
    set_cdn,
)
from anymap_ts.base import MapWidget
from anymap_ts.cdn import build_cdn_esm, extract_static_filename

ALL_BACKENDS = [
    (MapLibreMap, "cdn/maplibre.js", "maplibre.css", "maplibre.js"),
    (DeckGLMap, "cdn/deckgl.js", "maplibre.css", "deckgl.js"),
    (MapboxMap, "cdn/mapbox.js", "mapbox.css", "mapbox.js"),
    (LeafletMap, "leaflet.js", "leaflet.css", None),
    (OpenLayersMap, "openlayers.js", "openlayers.css", None),
    (CesiumMap, "cesium.js", "cesium.css", None),
    (KeplerGLMap, "keplergl.js", None, None),
    (PotreeViewer, "potree.js", None, None),
]


@pytest.fixture(autouse=True)
def _reset_cdn_config(monkeypatch):
    """Ensure global CDN state and env vars are clean around each test."""
    monkeypatch.delenv("ANYMAP_USE_CDN", raising=False)
    monkeypatch.delenv("ANYMAP_CDN_URL", raising=False)
    set_cdn(None, base_url="")
    yield
    set_cdn(None, base_url="")


class TestCdnConfiguration:
    """Tests for global and environment CDN configuration."""

    def test_default_disabled(self):
        assert is_cdn_enabled() is False
        assert get_cdn_base_url() == DEFAULT_CDN_BASE_URL
        assert __version__ in DEFAULT_CDN_BASE_URL
        assert get_cdn_config() == {
            "enabled": False,
            "base_url": DEFAULT_CDN_BASE_URL,
        }

    def test_set_cdn_toggles_global_state(self):
        set_cdn(True)
        assert is_cdn_enabled() is True

        set_cdn(False)
        assert is_cdn_enabled() is False

    def test_set_cdn_custom_base_url_strips_trailing_slash(self):
        set_cdn(True, base_url="https://example.com/static/")
        assert get_cdn_base_url() == "https://example.com/static"

        set_cdn(True, base_url="")
        assert get_cdn_base_url() == DEFAULT_CDN_BASE_URL

    @pytest.mark.parametrize("val", ["1", "true", "TRUE", "yes", "on"])
    def test_env_var_enables_cdn(self, monkeypatch, val):
        monkeypatch.setenv("ANYMAP_USE_CDN", val)
        assert is_cdn_enabled() is True

    @pytest.mark.parametrize("val", ["0", "false", "FALSE", "no", "off"])
    def test_env_var_disables_cdn(self, monkeypatch, val):
        monkeypatch.setenv("ANYMAP_USE_CDN", val)
        assert is_cdn_enabled() is False

    def test_env_var_custom_url(self, monkeypatch):
        monkeypatch.setenv("ANYMAP_CDN_URL", "/static/anymap/")
        assert get_cdn_base_url() == "/static/anymap"

    def test_set_cdn_overrides_env_var(self, monkeypatch):
        monkeypatch.setenv("ANYMAP_USE_CDN", "1")
        set_cdn(False)
        assert is_cdn_enabled() is False


class TestCdnWidgetPayload:
    """Tests that CDN mode replaces multi-MB _esm/_css with a tiny loader."""

    @pytest.mark.parametrize("map_cls,js_name,css_name,fallback_js", ALL_BACKENDS)
    def test_use_cdn_produces_small_esm_and_empty_css(
        self, map_cls, js_name, css_name, fallback_js
    ):
        m = map_cls(use_cdn=True)
        assert m._use_cdn is True
        assert len(m._esm) < 2500
        assert m._css == ""
        assert js_name in m._esm
        assert DEFAULT_CDN_BASE_URL in m._esm
        if fallback_js:
            assert "_fallbackJsUrl" in m._esm
            assert f"/{fallback_js}" in m._esm
        else:
            assert "_fallbackJsUrl" not in m._esm
        if css_name:
            assert css_name in m._esm
        else:
            assert "_loadCss" not in m._esm

    def test_default_mode_uses_local_bundle(self):
        m = MapLibreMap()
        assert m._use_cdn is False
        assert len(m._esm) > 100_000

    def test_cdn_url_argument_implicitly_enables_cdn(self):
        m = MapLibreMap(cdn_url="/static/anymap/")
        assert m._use_cdn is True
        assert len(m._esm) < 2500
        assert "/static/anymap/" in m._esm
        assert "maplibre.js" in m._esm
        assert "maplibre.css" in m._esm

    def test_explicit_use_cdn_false_overrides_global_and_url(self):
        set_cdn(True, base_url="https://example.com/static")
        m = MapLibreMap(use_cdn=False)
        assert m._use_cdn is False
        assert len(m._esm) > 100_000

    def test_global_set_cdn_applies_to_new_widgets(self):
        set_cdn(True)
        m = MapLibreMap()
        assert m._use_cdn is True
        assert len(m._esm) < 2500

    def test_env_var_applies_to_new_widgets(self, monkeypatch):
        monkeypatch.setenv("ANYMAP_USE_CDN", "1")
        m = DeckGLMap()
        assert m._use_cdn is True
        assert len(m._esm) < 2500
        assert "deckgl.js" in m._esm

    def test_inline_esm_subclass_unaffected_by_use_cdn(self):
        class _CustomWidget(MapWidget):
            _esm = "export default { render() {} };"

            def _generate_html_template(self):
                return ""

        w = _CustomWidget(use_cdn=True)
        assert w._esm == "export default { render() {} };"


class TestCdnHtmlExport:
    """Tests for to_html() CDN and offline export modes."""

    def test_cdn_widget_to_html_is_small(self):
        m = MapLibreMap(use_cdn=True)
        html = m.to_html(title="CDN Export")
        assert html is not None
        assert len(html) < 20_000
        assert "maplibre.js" in html
        assert DEFAULT_CDN_BASE_URL in html

    def test_local_widget_to_html_with_use_cdn_true(self):
        m = MapLibreMap()
        html = m.to_html(title="Small Export", use_cdn=True)
        assert html is not None
        assert len(html) < 20_000
        assert "maplibre.js" in html
        # Widget's own _esm remains local
        assert len(m._esm) > 100_000

    def test_cdn_widget_to_html_with_use_cdn_false_embeds_local_bundle(self):
        m = MapLibreMap(use_cdn=True)
        html = m.to_html(title="Offline Export", use_cdn=False)
        assert html is not None
        assert len(html) > 100_000
        assert DEFAULT_CDN_BASE_URL not in html
        # Widget's own _esm remains tiny CDN loader
        assert len(m._esm) < 2500

    def test_to_html_custom_cdn_url(self):
        m = MapLibreMap()
        html = m.to_html(cdn_url="https://cdn.example.org/anymap")
        assert html is not None
        assert len(html) < 20_000
        assert "https://cdn.example.org/anymap/" in html


class TestCdnHelpers:
    """Tests for low-level helper functions."""

    def test_build_cdn_esm_escapes_urls(self):
        code = build_cdn_esm(
            'https://example.com/a"b.js',
            'https://example.com/a"b.css',
        )
        assert 'a\\"b.js' in code
        assert 'a\\"b.css' in code

    def test_extract_static_filename_handles_none_and_inline_string(self):
        assert extract_static_filename(None) is None
        assert extract_static_filename("export default {}") is None

    def test_public_exports(self):
        for name in (
            "DEFAULT_CDN_BASE_URL",
            "set_cdn",
            "is_cdn_enabled",
            "get_cdn_base_url",
            "get_cdn_config",
        ):
            assert hasattr(anymap_ts, name)
