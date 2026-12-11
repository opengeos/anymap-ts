"""Pytest configuration and fixtures."""

import pytest


@pytest.fixture
def geojson_point():
    """Sample GeoJSON point."""
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [-122.4, 37.8]},
        "properties": {"name": "Test Point"},
    }


@pytest.fixture
def geojson_polygon():
    """Sample GeoJSON polygon."""
    return {
        "type": "Feature",
        "geometry": {
            "type": "Polygon",
            "coordinates": [
                [
                    [-122.5, 37.7],
                    [-122.3, 37.7],
                    [-122.3, 37.9],
                    [-122.5, 37.9],
                    [-122.5, 37.7],
                ]
            ],
        },
        "properties": {"name": "Test Polygon"},
    }


@pytest.fixture
def geojson_line():
    """Sample GeoJSON line."""
    return {
        "type": "Feature",
        "geometry": {
            "type": "LineString",
            "coordinates": [
                [-122.5, 37.7],
                [-122.4, 37.8],
                [-122.3, 37.9],
            ],
        },
        "properties": {"name": "Test Line"},
    }


@pytest.fixture
def feature_collection(geojson_point, geojson_polygon, geojson_line):
    """Sample GeoJSON FeatureCollection."""
    return {
        "type": "FeatureCollection",
        "features": [geojson_point, geojson_polygon, geojson_line],
    }


# Environment variables that MapLibreMap.add_geoagent_control reads. Tests that
# need one set it explicitly, so values from the developer's shell must not leak in.
_GEOAGENT_ENV_VARS = (
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "GOOGLE_GENERATIVE_AI_API_KEY",
    "AWS_BEARER_TOKEN_BEDROCK",
    "BEDROCK_API_KEY",
    "AWS_BEDROCK_API_KEY",
    "GEE_OAUTH_CLIENT_ID",
    "GEE_PROJECT_ID",
)


@pytest.fixture(autouse=True)
def _clear_geoagent_env(monkeypatch):
    """Remove GeoAgent provider credentials from the test environment.

    Args:
        monkeypatch: Pytest fixture used to delete the variables.
    """
    for name in _GEOAGENT_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
