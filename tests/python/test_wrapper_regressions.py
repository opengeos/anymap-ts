"""Regression tests for Python wrapper bugs found in the codebase audit."""

from __future__ import annotations

import pytest

from anymap_ts import CesiumMap, DeckGLMap, LeafletMap, MapboxMap, MapLibreMap
from anymap_ts.utils import build_step_expression, get_bounds, to_geojson

gpd = pytest.importorskip("geopandas")
pd = pytest.importorskip("pandas")
shapely_geometry = pytest.importorskip("shapely.geometry")

POINT_FC = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [-122.4, 37.8]},
            "properties": {"name": "a"},
        }
    ],
}


def _gdf_3857():
    """Return a one-point GeoDataFrame in Web Mercator near San Francisco.

    Returns:
        A GeoDataFrame in EPSG:3857 with a timestamp column.
    """
    gdf = gpd.GeoDataFrame(
        {"when": [pd.Timestamp("2024-01-01")]},
        geometry=[shapely_geometry.Point(-122.4, 37.8)],
        crs="EPSG:4326",
    )
    return gdf.to_crs(epsg=3857)


def _last_call(m, method):
    """Return the most recent queued JS call with the given method name.

    Args:
        m: The map widget.
        method: The JS method name.

    Returns:
        The call dict.
    """
    return [c for c in m._js_calls if c["method"] == method][-1]


def test_to_geojson_reprojects_to_wgs84():
    """A projected GeoDataFrame is sent as longitude/latitude."""
    lng, lat = to_geojson(_gdf_3857())["features"][0]["geometry"]["coordinates"]

    assert lng == pytest.approx(-122.4)
    assert lat == pytest.approx(37.8)


def test_get_bounds_reprojects_to_wgs84():
    """Bounds of a projected GeoDataFrame are in longitude/latitude."""
    assert get_bounds(_gdf_3857()) == pytest.approx([-122.4, 37.8, -122.4, 37.8])


@pytest.mark.parametrize("map_cls", [MapLibreMap, MapboxMap, DeckGLMap])
def test_deck_layer_gdf_is_wgs84_and_json_safe(map_cls):
    """deck.gl layers get WGS84 GeoJSON with JSON-safe property values.

    Args:
        map_cls: The map widget class under test.
    """
    data = map_cls()._process_deck_data(_gdf_3857())

    feature = data["features"][0]
    assert feature["geometry"]["coordinates"][0] == pytest.approx(-122.4)
    assert isinstance(feature["properties"]["when"], str)


def test_leaflet_add_geojson_url_does_not_recurse(monkeypatch):
    """A GeoJSON URL is fetched once instead of recursing forever.

    Args:
        monkeypatch: Pytest fixture used to stub the network fetch.
    """
    fetched = []

    def fake_fetch(url):
        fetched.append(url)
        return POINT_FC

    monkeypatch.setattr("anymap_ts.leaflet.fetch_geojson", fake_fetch)
    m = LeafletMap()

    m.add_geojson("https://example.com/a.geojson", name="a")

    assert fetched == ["https://example.com/a.geojson"]
    call = _last_call(m, "addGeoJSON")
    assert call["kwargs"]["data"] == POINT_FC
    assert call["kwargs"]["bounds"] == pytest.approx([-122.4, 37.8, -122.4, 37.8])


def test_deckgl_add_stac_layer():
    """DeckGLMap.add_stac_layer works with DeckGLMap's add_tile_layer."""
    m = DeckGLMap()

    m.add_stac_layer(url="https://example.com/item.json", assets=["visual"])

    call = _last_call(m, "addTileLayer")
    assert "/stac/tiles/" in call["kwargs"]["data"]


def test_cesium_add_geojson_url_passes_url():
    """Cesium receives the URL string, which GeoJsonDataSource.load fetches."""
    m = CesiumMap()

    m.add_geojson("https://example.com/a.geojson")

    assert _last_call(m, "addGeoJSON")["kwargs"]["data"] == (
        "https://example.com/a.geojson"
    )


def test_step_expression_stops_are_strictly_ascending():
    """Repeated quantile breaks do not produce duplicate step stops."""
    expr = build_step_expression(
        "v", [0, 0, 0, 0, 2, 3], ["c0", "c1", "c2", "c3", "c4"]
    )

    assert expr == ["step", ["get", "v"], "c0", 0, "c3", 2, "c4"]
    stops = expr[3::2]
    assert stops == sorted(set(stops))


def test_step_expression_unchanged_for_distinct_breaks():
    """Distinct breaks keep the previous output."""
    expr = build_step_expression("v", [0, 1, 2, 3], ["a", "b", "c"])

    assert expr == ["step", ["get", "v"], "a", 1, "b", 2, "c"]


def test_maplibre_update_legend_uses_a_handled_method_and_syncs():
    """MapLibre update_legend re-sends addLegend and syncs _controls."""
    m = MapLibreMap()
    m.add_legend(title="Old", labels=["a"], colors=["#000"], legend_id="lg")
    changes = []
    m.observe(changes.append, names=["_controls"])

    m.update_legend("lg", title="New", labels=["x", "y"], colors=["#111", "#222"])

    call = m._js_calls[-1]
    assert call["method"] == "addLegend"
    assert call["kwargs"]["id"] == "lg"
    assert call["kwargs"]["title"] == "New"
    assert call["kwargs"]["position"] == "bottom-right"
    assert call["kwargs"]["items"] == [
        {"label": "x", "color": "#111"},
        {"label": "y", "color": "#222"},
    ]
    assert changes, "_controls change should be synced"
    assert m._controls["lg"]["title"] == "New"


def test_mapbox_update_legend_syncs_controls():
    """Mapbox update_legend reassigns _controls so the change syncs."""
    m = MapboxMap()
    m.add_legend(title="Old", labels=["a"], colors=["#000"], legend_id="lg")
    changes = []
    m.observe(changes.append, names=["_controls"])

    m.update_legend("lg", title="New")

    assert changes, "_controls change should be synced"
    assert m._controls["lg"]["title"] == "New"


def test_maplibre_update_colorbar_syncs_controls():
    """update_colorbar reassigns _controls so the change syncs."""
    m = MapLibreMap()
    m.add_colorbar(colormap="viridis", vmin=0, vmax=1, colorbar_id="cb")
    key = next(k for k in ("label", "vmin", "vmax") if k in m._controls["cb"])
    changes = []
    m.observe(changes.append, names=["_controls"])

    m.update_colorbar("cb", **{key: 5})

    assert changes, "_controls change should be synced"
    assert m._controls["cb"][key] == 5
