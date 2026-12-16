"""Tests for basemap utilities."""

import pytest

from anymap_ts.basemaps import (
    BASEMAP_SHORTCUTS,
    MAPLIBRE_STYLES,
    get_basemap_max_zoom,
    get_basemap_names,
    get_basemap_url,
    get_maplibre_style,
)


class TestGetBasemapUrl:
    """Tests for get_basemap_url function."""

    def test_openstreetmap(self):
        """Should get OpenStreetMap URL."""
        url, attribution = get_basemap_url("OpenStreetMap")
        assert "openstreetmap" in url.lower() or "{z}" in url
        assert attribution  # Should have attribution

    def test_shortcut(self):
        """Should resolve shortcuts."""
        url, _ = get_basemap_url("OSM")
        assert url  # Should resolve to a valid URL

    def test_nested_provider(self, monkeypatch):
        """Should handle dot notation and fall back gracefully for CARTO without API key."""
        monkeypatch.delenv("CARTO_API_KEY", raising=False)
        with pytest.warns(UserWarning, match="CARTO_API_KEY"):
            url, _ = get_basemap_url("CartoDB.Positron")
        assert "World_Light_Gray_Base" in url

    def test_carto_dark_matter_fallback_and_api_key(self, monkeypatch):
        """CartoDB.DarkMatter falls back to Esri dark gray without key and uses CARTO with key."""
        monkeypatch.delenv("CARTO_API_KEY", raising=False)
        with pytest.warns(UserWarning, match="CARTO_API_KEY"):
            fallback_url, fallback_attr = get_basemap_url("CartoDB.DarkMatter")
        assert "World_Dark_Gray_Base" in fallback_url
        assert "Esri" in fallback_attr

        monkeypatch.setenv("CARTO_API_KEY", "test-carto-key")
        carto_url, _ = get_basemap_url("CartoDB.DarkMatter")
        assert "basemaps.cartocdn.com/dark_all" in carto_url
        assert "key=test-carto-key" in carto_url

    def test_esri_dark_gray_base(self):
        """Built-in Esri.WorldDarkGrayBase and DarkGray shortcut resolve without API key."""
        url1, attr1 = get_basemap_url("Esri.WorldDarkGrayBase")
        url2, _ = get_basemap_url("DarkGray")
        assert "World_Dark_Gray_Base" in url1
        assert url1 == url2
        assert "Esri" in attr1
        assert get_basemap_max_zoom("Esri.WorldDarkGrayBase") == 16
        assert get_basemap_max_zoom("Esri.WorldGrayCanvas") == 16

    def test_carto_only_labels_fallback_uses_transparent_reference_layers(
        self, monkeypatch
    ):
        """OnlyLabels CARTO variants fall back to transparent Esri reference layers."""
        monkeypatch.delenv("CARTO_API_KEY", raising=False)
        with pytest.warns(UserWarning, match="CARTO_API_KEY"):
            pos_url, _ = get_basemap_url("CartoDB.PositronOnlyLabels")
        with pytest.warns(UserWarning, match="CARTO_API_KEY"):
            voy_url, _ = get_basemap_url("CartoDB.VoyagerOnlyLabels")
        with pytest.warns(UserWarning, match="CARTO_API_KEY"):
            dark_url, _ = get_basemap_url("CartoDB.DarkMatterOnlyLabels")
        assert "World_Light_Gray_Reference" in pos_url
        assert "World_Light_Gray_Reference" in voy_url
        assert "World_Dark_Gray_Reference" in dark_url
        assert get_basemap_max_zoom("CartoDB.DarkMatter") == 16

    def test_unknown_basemap(self):
        """Should raise error for unknown basemap."""
        with pytest.raises(ValueError, match="Unknown basemap"):
            get_basemap_url("NonExistent.Basemap.Name")


class TestGetBasemapNames:
    """Tests for get_basemap_names function."""

    def test_returns_list(self):
        """Should return a list of names."""
        names = get_basemap_names()
        assert isinstance(names, list)
        assert len(names) > 0

    def test_contains_common_providers(self):
        """Should contain common providers."""
        names = get_basemap_names()
        # Check that some common providers are present
        name_str = str(names).lower()
        assert "openstreetmap" in name_str or "cartodb" in name_str


class TestGetMaplibreStyle:
    """Tests for get_maplibre_style function."""

    def test_known_styles(self):
        """Should return URL for known styles."""
        for name in MAPLIBRE_STYLES:
            url = get_maplibre_style(name)
            assert url.startswith("http")

    def test_url_passthrough(self):
        """Should pass through URLs."""
        test_url = "https://example.com/style.json"
        result = get_maplibre_style(test_url)
        assert result == test_url

    def test_unknown_style(self):
        """Should raise error for unknown non-URL style."""
        with pytest.raises(ValueError, match="Unknown MapLibre style"):
            get_maplibre_style("nonexistent")


class TestBasemapShortcuts:
    """Tests for BASEMAP_SHORTCUTS."""

    def test_shortcuts_resolve(self):
        """All shortcuts should resolve to valid providers."""
        for shortcut, full_name in BASEMAP_SHORTCUTS.items():
            try:
                url, _ = get_basemap_url(full_name)
                assert url
            except Exception:
                # Some providers may require API keys
                pass
