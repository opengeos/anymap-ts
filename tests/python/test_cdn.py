"""Tests for CDN module loading (issue #92)."""

from __future__ import annotations

import pytest

import anymap_ts
from anymap_ts import (
    DEFAULT_CDN_BASE_URL,
    CesiumMap,
    DeckGLMap,
    GeoLibreMap,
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
    (DeckGLMap, "cdn/deckgl.js", "deckgl.css", "deckgl.js"),
    (MapboxMap, "cdn/mapbox.js", "mapbox.css", "mapbox.js"),
    (LeafletMap, "cdn/leaflet.js", "leaflet.css", "leaflet.js"),
    (OpenLayersMap, "cdn/openlayers.js", "openlayers.css", "openlayers.js"),
    (CesiumMap, "cesium.js", "cesium.css", None),
    (KeplerGLMap, "keplergl.js", None, None),
    (PotreeViewer, "cdn/potree.js", None, "potree.js"),
    (GeoLibreMap, "geolibre.js", None, None),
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

        set_cdn(True, base_url="/")
        assert get_cdn_base_url() == "/"
        m_root = MapLibreMap()
        assert '"/cdn/maplibre.js"' in m_root._esm
        assert '"/maplibre.js"' in m_root._esm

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
        assert len(m._esm) < 3500
        assert m._css == ""
        assert js_name in m._esm
        assert DEFAULT_CDN_BASE_URL in m._esm
        if fallback_js:
            assert "_fallbackJsUrl" in m._esm
            assert f"{DEFAULT_CDN_BASE_URL.rstrip('/')}/{fallback_js}" in m._esm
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
        assert len(m._esm) < 3500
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
        assert len(m._esm) < 3500

    def test_env_var_applies_to_new_widgets(self, monkeypatch):
        monkeypatch.setenv("ANYMAP_USE_CDN", "1")
        m = DeckGLMap()
        assert m._use_cdn is True
        assert len(m._esm) < 3500
        assert "deckgl.js" in m._esm

    def test_inline_esm_subclass_unaffected_by_use_cdn(self):
        class _CustomWidget(MapWidget):
            _esm = "export default { render() {} };"

            def _generate_html_template(self):
                return ""

        w = _CustomWidget(use_cdn=True)
        assert w._use_cdn is False
        assert w._esm == "export default { render() {} };"

    def test_custom_maplibre_subclass_preserves_derived_esm(self, tmp_path):
        custom_js = tmp_path / "custom_maplibre.js"
        custom_js.write_text("export default { render() {} };", encoding="utf-8")

        class _CustomMapLibre(MapLibreMap):
            _esm = custom_js

        js_name, css_name, fallback = _CustomMapLibre._cdn_asset_paths()
        assert js_name == "custom_maplibre.js"
        assert css_name == "maplibre.css"
        assert fallback is None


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
        assert len(m._esm) < 3500

    def test_to_html_custom_cdn_url(self):
        m = MapLibreMap()
        html = m.to_html(cdn_url="https://cdn.example.org/anymap")
        assert html is not None
        assert len(html) < 20_000
        assert "https://cdn.example.org/anymap/" in html

    def test_to_html_whitespace_cdn_url_uses_configured_base_url(self):
        m = MapLibreMap()
        html = m.to_html(use_cdn=True, cdn_url="   ")
        assert html is not None
        assert len(html) < 20_000
        assert DEFAULT_CDN_BASE_URL in html

        # Whitespace-only cdn_url without use_cdn=True does not enable CDN
        html_local = m.to_html(cdn_url="   ")
        assert html_local is not None
        assert len(html_local) > 100_000

    def test_to_html_dev_version_falls_back_to_local_with_warning(self, monkeypatch):
        import anymap_ts.cdn as cdn_mod

        monkeypatch.setattr(cdn_mod, "__version__", "0.18.1.dev0")
        m = MapLibreMap()
        with pytest.warns(UserWarning, match="development build"):
            html = m.to_html(use_cdn=True)
        assert html is not None
        assert len(html) > 100_000

    def test_to_html_preserves_widget_cdn_url_after_global_change(self):
        m = MapLibreMap()
        set_cdn(True, base_url="https://other.example/static")
        html = m.to_html(use_cdn=True)
        assert html is not None
        assert DEFAULT_CDN_BASE_URL in html
        assert "https://other.example/static" not in html


class TestCdnHelpers:
    """Tests for low-level helper functions."""

    def test_build_cdn_esm_escapes_urls_and_html_markup(self):
        code = build_cdn_esm(
            'https://example.com/a"b</script><!--&>.js',
            'https://example.com/a"b</script>&>.css',
            fallback_js_url="https://example.com/fallback<tag>.js",
        )
        assert 'a\\"b' in code
        assert "</script" not in code
        assert "<!--" not in code
        assert "\\u003c" in code
        assert "\\u003e" in code
        assert "\\u0026" in code
        assert "_fallbackJsUrl" in code

    def test_build_cdn_esm_fallback_branch_and_dedup(self):
        with_fallback = build_cdn_esm(
            "https://example.com/cdn/maplibre.js",
            fallback_js_url="https://example.com/maplibre.js",
        )
        assert "_fallbackJsUrl" in with_fallback
        assert "import(_fallbackJsUrl)" in with_fallback

        same_url = build_cdn_esm(
            "https://example.com/maplibre.js",
            fallback_js_url="https://example.com/maplibre.js",
        )
        assert "_fallbackJsUrl" not in same_url

    def test_dev_version_falls_back_to_local_with_warning(self, monkeypatch):
        import anymap_ts.cdn as cdn_mod

        monkeypatch.setattr(cdn_mod, "__version__", "0.18.1.dev0")
        with pytest.warns(UserWarning, match="development build"):
            enabled, _ = cdn_mod.resolve_cdn_settings(use_cdn=True)
        assert enabled is False

        # Explicit custom cdn_url still works on dev builds without warning
        enabled_custom, url = cdn_mod.resolve_cdn_settings(
            use_cdn=True, cdn_url="http://localhost:8000/static"
        )
        assert enabled_custom is True
        assert url == "http://localhost:8000/static"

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
