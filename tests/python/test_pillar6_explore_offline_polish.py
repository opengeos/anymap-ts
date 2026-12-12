"""Tests for Pillar 6: explore(), MapSpec, Offline Asset CLI, Scoped Redaction & GeoLibre Schema."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import anymap_ts
from anymap_ts import (
    DeckGLMap,
    Encoding,
    GeoLibreMap,
    Layer,
    LeafletMap,
    MapLibreMap,
    MapSpec,
    explore,
)
from anymap_ts.base import _redact_sensitive_mapping
from anymap_ts.cli import download_assets, verify_assets
from anymap_ts.cli import main as cli_main


def _sample_points_fc() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-122.4194, 37.7749]},
                "properties": {"name": "San Francisco", "pop": 870000},
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-97.7431, 30.2672]},
                "properties": {"name": "Austin", "pop": 960000},
            },
        ],
    }


def _sample_polygons_fc() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [-122.5, 37.7],
                            [-122.4, 37.7],
                            [-122.4, 37.8],
                            [-122.5, 37.8],
                            [-122.5, 37.7],
                        ]
                    ],
                },
                "properties": {"region": "West", "score": 25.0},
            },
            {
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [-122.4, 37.7],
                            [-122.3, 37.7],
                            [-122.3, 37.8],
                            [-122.4, 37.8],
                            [-122.4, 37.7],
                        ]
                    ],
                },
                "properties": {"region": "East", "score": 85.0},
            },
        ],
    }


def test_explore_one_liner_and_backend_selection():
    m_ml = explore(_sample_points_fc(), tooltip=["name", "pop"])
    assert isinstance(m_ml, MapLibreMap)
    assert any(c["method"] == "addGeoJSON" for c in m_ml._js_calls)

    m_lf = explore(_sample_points_fc(), backend="leaflet", basemap="OpenStreetMap")
    assert isinstance(m_lf, LeafletMap)

    m_dg = anymap_ts.explore(_sample_points_fc(), backend="deckgl")
    assert isinstance(m_dg, DeckGLMap)

    # Polygon choropleth with column=
    m_choro = explore(
        _sample_polygons_fc(),
        column="score",
        cmap="viridis",
        scheme="equal_interval",
        k=2,
        name="regions",
    )
    assert isinstance(m_choro, MapLibreMap)


def test_declarative_map_spec_roundtrip():
    spec = MapSpec(
        basemap="CartoDB.DarkMatter",
        backend="maplibre",
        center=[-122.4, 37.78],
        zoom=11.0,
        layers=[
            Layer(
                data=_sample_points_fc(),
                name="cities",
                encoding=Encoding(color="pop", cmap="plasma", opacity=0.9),
                tooltip=["name"],
            )
        ],
    )
    as_dict = spec.to_dict()
    rebuilt = MapSpec.from_dict(as_dict)
    assert rebuilt.basemap == "CartoDB.DarkMatter"
    assert rebuilt.layers[0].encoding.cmap == "plasma"

    widget = rebuilt.build()
    assert isinstance(widget, MapLibreMap)
    assert widget.center == [-122.4, 37.78]


def test_offline_cli_download_verify_and_tamper_detection(tmp_path):
    assert cli_main(["list-assets"]) == 0

    asset_dir = tmp_path / "offline-bundle"
    res = download_assets(asset_dir, packs=["static"])
    assert res["manifest"]["file_count"] > 0
    assert (asset_dir / "manifest.json").exists()

    ok, report = verify_assets(asset_dir)
    assert ok is True
    assert report["verified"] == report["total"]
    assert cli_main(["verify-assets", str(asset_dir)]) == 0

    # Tamper with one file -> verify_assets must detect corruption
    first_rel = next(iter(res["manifest"]["files"].keys()))
    (asset_dir / first_rel).write_bytes(b"corrupted-payload")
    ok_after, report_after = verify_assets(asset_dir)
    assert ok_after is False
    assert first_rel in report_after["corrupted"]
    assert cli_main(["verify-assets", str(asset_dir)]) == 1


def test_scoped_redaction_preserves_geojson_feature_properties_while_scrubbing_secrets():
    payload = {
        "api_key": "sk-secret-top-level",
        "accessToken": "pk.secret-token",
        "url": "https://tiles.example.com/{z}/{x}/{y}.png?api_key=MYSECRET",
        "data": {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [-122.4, 37.8]},
                    "properties": {
                        "key": "CA-SF",
                        "token": "route-42",
                        "name": "Station",
                        "link": "https://example.com/info?token=LEAKED",
                    },
                }
            ],
        },
    }
    redacted = _redact_sensitive_mapping(payload)
    # Config credentials stripped
    assert "api_key" not in redacted
    assert "accessToken" not in redacted
    assert "MYSECRET" not in redacted["url"]

    # GeoJSON Feature user properties named 'key'/'token' preserved, while URL secrets inside values are still redacted
    props = redacted["data"]["features"][0]["properties"]
    assert props["key"] == "CA-SF"
    assert props["token"] == "route-42"
    assert props["name"] == "Station"
    assert "LEAKED" not in props["link"]


def test_to_geolibre_project_alignment_and_geolibre_ingestion():
    m = MapLibreMap(center=[-122.4, 37.8], zoom=11, controls={})
    m.add_geojson(_sample_points_fc(), name="cities", fit_bounds=False)
    proj = m.to_geolibre_project(name="Bay Cities")

    assert proj["version"] == "1.0"
    assert proj["name"] == "Bay Cities"
    assert proj["metadata"]["generator"] == "anymap-ts"
    assert proj["metadata"]["backend"] == "MapLibreMap"
    assert proj["renderer"] == "maplibre"
    assert proj["camera"]["center"] == proj["view"]["center"]
    assert len(proj["layers"]) >= 1

    # Can be passed directly into GeoLibreMap(project=...)
    gl = GeoLibreMap(project=proj)
    assert gl.project_data == proj


def test_perf_benchmark_script_runs_cleanly():
    repo_root = Path(__file__).resolve().parents[2]
    proc = subprocess.run(
        [
            "node",
            str(repo_root / "scripts" / "benchmark_perf.mjs"),
            "--points",
            "10000",
            "--json",
        ],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["numPoints"] == 10000
    assert data["zeroCopyVerified"] is True
