"""Tests for Pillar 6: explore(), MapSpec, Offline Asset CLI, Scoped Redaction & GeoLibre Schema."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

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
    if not (repo_root / "node_modules" / "esbuild").exists():
        pytest.skip("node_modules/esbuild not installed (verified in JS CI job)")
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
    assert data["sourceModule"] == "src/core/geoarrow.ts"
    assert data["zeroCopyVerified"] is True

    bad = subprocess.run(
        [
            "node",
            str(repo_root / "scripts" / "benchmark_perf.mjs"),
            "--points",
            "abc",
        ],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode == 1
    assert "Invalid --points" in bad.stderr


def test_explore_accepts_list_of_coordinate_dicts_and_escapes_tooltip():
    records = [
        {"city": "San Francisco", "lng": -122.4194, "lat": 37.7749, "pop": 870000},
        {"city": "Austin", "lng": -97.7431, "lat": 30.2672, "pop": 960000},
    ]
    m = explore(records, tooltip=["city", "pop"], basemap=None)
    assert isinstance(m, MapLibreMap)
    assert any(c["method"] == "addGeoJSON" for c in m._js_calls)

    # MapSpec JSON round-trip with deep-copy isolation
    spec = MapSpec(layers=[Layer(data=records, name="cities", tooltip=["city"])])
    d = spec.to_dict()
    assert json.loads(json.dumps(d)) == d
    d["layers"][0]["data"][0]["city"] = "Mutated"
    assert records[0]["city"] == "San Francisco"

    # Tooltip passes safe properties list (escaped in JS) and never injects raw HTML template
    xss_fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-122.4, 37.8]},
                "properties": {"<img src=x onerror=1>": "val", "safe_name": "SF"},
            }
        ],
    }
    m_xss = explore(xss_fc, tooltip=True, basemap=None)
    tooltip_calls = [c for c in m_xss._js_calls if c["method"] == "addTooltip"]
    assert tooltip_calls
    kw = tooltip_calls[0]["kwargs"]
    assert kw.get("template") in (None, "")
    assert "<img src=x onerror=1>" in (kw.get("properties") or [])
    from anymap_ts.explore import _build_tooltip_template

    tmpl = _build_tooltip_template(xss_fc, True)
    assert tmpl == "<strong>safe_name:</strong> {safe_name}"
    assert "<img" not in tmpl


def test_explore_thematic_fallback_and_warnings():
    import pytest

    # DeckGLMap routes column= via add_geoarrow without warning
    m_dg = explore(
        _sample_points_fc(),
        column="pop",
        backend="deckgl",
        basemap=None,
    )
    assert isinstance(m_dg, DeckGLMap)
    assert any(c["method"] == "addGeoArrowLayer" for c in m_dg._js_calls)

    # LeafletMap cannot apply column= to point features -> warns loudly
    with pytest.warns(UserWarning, match="cannot apply thematic encoding"):
        explore(_sample_points_fc(), column="pop", backend="leaflet", basemap=None)

    # Raster layer on backend without add_xarray -> warns loudly
    with pytest.warns(UserWarning, match="does not support raster layers"):
        MapSpec(
            backend="leaflet",
            basemap=None,
            layers=[Layer(data="fake.nc", kind="raster", name="sst")],
        ).build()


def test_to_geolibre_project_redacts_basemap_url_secrets():
    m = MapLibreMap(
        style="https://tiles.example.com/style.json?api_key=TOPSECRET123",
        center=[-122.4, 37.8],
        zoom=10,
        controls={},
    )
    proj = m.to_geolibre_project(name="Redacted Basemap")
    assert "TOPSECRET123" not in proj["basemap"]


def test_verify_assets_rejects_traversal_and_unexpected_files(tmp_path):
    asset_dir = tmp_path / "offline-sec"
    download_assets(asset_dir, packs=["static"])

    # Unexpected extra file on disk fails verification
    (asset_dir / "injected.js").write_text("alert(1)", encoding="utf-8")
    ok_unexp, rep_unexp = verify_assets(asset_dir)
    assert ok_unexp is False
    assert "injected.js" in rep_unexp["unexpected"]
    (asset_dir / "injected.js").unlink()

    # Path traversal entry in manifest.json fails verification
    manifest_path = asset_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"]["../escape.txt"] = {"sha256": "0" * 64, "bytes": 0}
    manifest["files"]["/etc/passwd"] = {"sha256": "0" * 64, "bytes": 0}
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    ok_trav, rep_trav = verify_assets(asset_dir)
    assert ok_trav is False
    assert "../escape.txt" in rep_trav["invalid_paths"]
    assert "/etc/passwd" in rep_trav["invalid_paths"]


def test_cli_serve_passes_allow_custom_dir(tmp_path, monkeypatch):
    asset_dir = tmp_path / "offline-serve"
    download_assets(asset_dir, packs=["static"])
    captured: dict = {}

    def fake_start(target_dir, host="127.0.0.1", port=8765, allow_custom_dir=False):
        captured["target_dir"] = target_dir
        captured["allow_custom_dir"] = allow_custom_dir
        return f"http://{host}:{port}"

    def fake_stop():
        captured["stopped"] = True

    def raise_interrupt(_seconds):
        raise KeyboardInterrupt

    import time

    import anymap_ts.static_server as ss

    monkeypatch.setattr(ss, "start_static_server", fake_start)
    monkeypatch.setattr(ss, "stop_static_server", fake_stop)
    monkeypatch.setattr(time, "sleep", raise_interrupt)

    rc = cli_main(["serve", str(asset_dir), "--port", "8765"])
    assert rc == 0
    assert captured["allow_custom_dir"] is True
    assert captured["stopped"] is True
