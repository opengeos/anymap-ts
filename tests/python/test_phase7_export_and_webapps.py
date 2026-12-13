"""Tests for Phase 7: static cartographic export (to_image/to_pdf) and web app helpers."""

from __future__ import annotations

from pathlib import Path

import pytest

from anymap_ts import LeafletMap, MapLibreMap
from anymap_ts.cdn import get_cdn_config, set_cdn
from anymap_ts.export import build_cartographic_html
from anymap_ts.webapps import (
    configure_jupyterlite,
    to_gradio,
    to_iframe_html,
    to_shiny,
)


def _has_playwright_chromium() -> bool:
    """Return True only when Playwright and its Chromium binary are both installed."""
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            exe = pw.chromium.executable_path
            return bool(exe) and Path(exe).is_file()
    except Exception:
        return False


class TestCartographicExport:
    """Tests for cartographic overlay generation and static image/PDF export."""

    def test_build_cartographic_html_overlays_and_xss_escaping(self) -> None:
        base = "<html><body><div id='map'></div></body></html>"
        out = build_cartographic_html(
            base,
            title="Population <script>alert(1)</script>",
            subtitle="2026 Census",
            legend_items=[{"label": "High", "color": "#dc2626"}],
            legend_title="Density",
            north_arrow=True,
            scale_bar=True,
            attribution="OpenStreetMap contributors",
        )
        assert "anymap-print-title" in out
        assert "anymap-print-north" in out
        assert "anymap-print-legend" in out
        assert "anymap-print-scale" in out
        assert "anymap-print-attr" in out
        assert "<script>alert(1)</script>" not in out
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in out

    @pytest.mark.skipif(
        not _has_playwright_chromium(),
        reason="Playwright Chromium browser binary not installed in environment",
    )
    def test_to_image_and_to_pdf_real_headless_chromium(self, tmp_path) -> None:
        m = LeafletMap(center=(-122.4, 37.8), zoom=10)
        m.add_marker(-122.4, 37.8, popup="San Francisco")
        png = m.to_image(
            tmp_path / "map.png",
            width=640,
            height=400,
            title="San Francisco",
            north_arrow=True,
            scale_bar=True,
            wait_ms=800,
        )
        assert png.exists() and png.stat().st_size > 2000
        pdf = m.to_pdf(
            tmp_path / "map.pdf",
            width=640,
            height=400,
            title="San Francisco PDF",
            wait_ms=800,
        )
        assert pdf.exists() and pdf.stat().st_size > 2000


class TestWebAppHelpers:
    """Tests for Marimo/Panel/Streamlit/Gradio/Shiny/JupyterLite helpers."""

    def test_iframe_gradio_shiny_and_jupyterlite(self) -> None:
        m = MapLibreMap(center=(-122.4, 37.8), zoom=10, controls={})
        iframe = to_iframe_html(m, height="500px", use_cdn=True)
        assert "<iframe" in iframe
        assert "500px" in iframe
        assert 'sandbox="allow-scripts"' in iframe

        unsandboxed = to_iframe_html(m, height="500px", use_cdn=True, sandbox=None)
        assert "sandbox=" not in unsandboxed

        gradio_out = to_gradio(m, height="500px", use_cdn=True)
        assert gradio_out is not None

        shiny_out = to_shiny(m, height="500px", use_cdn=True)
        assert shiny_out is not None

        prev = get_cdn_config()
        try:
            configure_jupyterlite()
            assert get_cdn_config()["enabled"] is True
        finally:
            set_cdn(prev["enabled"], base_url="")
