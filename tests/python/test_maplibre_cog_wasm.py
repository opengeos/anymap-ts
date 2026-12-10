"""Tests for MapLibreMap client-side cog-tiler-wasm integration."""

from __future__ import annotations

import base64
import builtins
from pathlib import Path

import pytest

from anymap_ts import MapLibreMap


def test_add_cog_wasm_layer_from_bytes():
    """Test adding a WASM COG layer directly from raw COG bytes."""
    m = MapLibreMap()
    raw = b"II*\x00synthetic-cog-bytes"
    m.add_cog_wasm_layer(
        raw,
        name="emit-rgb",
        bidx=[1, 2, 3],
        vmin=0.0,
        vmax=0.4,
        colormap="viridis",
        stretch="sqrt",
        gamma=1.2,
        opacity=0.8,
        nodata=-9999.0,
        reversed=True,
    )

    assert "emit-rgb" in m._layers
    assert m._layers["emit-rgb"]["backend"] == "cog-tiler-wasm"
    assert "url" not in m._layers["emit-rgb"]

    call = m._js_calls[-1]
    assert call["method"] == "addCogWasmLayer"
    kwargs = call["kwargs"]
    assert kwargs["id"] == "emit-rgb"
    assert kwargs["isBase64"] is True
    assert base64.b64decode(kwargs["source"]) == raw
    assert kwargs["bidx"] == [1, 2, 3]
    assert kwargs["vmin"] == 0.0
    assert kwargs["vmax"] == 0.4
    assert kwargs["colormap"] == "viridis"
    assert kwargs["stretch"] == "sqrt"
    assert kwargs["gamma"] == 1.2
    assert kwargs["opacity"] == 0.8
    assert kwargs["nodata"] == -9999.0
    assert kwargs["reversed"] is True


def test_add_cog_wasm_layer_from_local_file(tmp_path: Path):
    """Test adding a WASM COG layer from a local file path."""
    cog_file = tmp_path / "pace_chla.tif"
    payload = b"II*\x00pace-chla-cog"
    cog_file.write_bytes(payload)

    m = MapLibreMap()
    m.add_cog_wasm_layer(cog_file, colormap="turbo", vmin=0.0, vmax=10.0)

    assert "pace_chla" in m._layers
    call = m._js_calls[-1]
    assert call["method"] == "addCogWasmLayer"
    assert call["kwargs"]["id"] == "pace_chla"
    assert call["kwargs"]["isBase64"] is True
    assert base64.b64decode(call["kwargs"]["source"]) == payload


def test_add_cog_wasm_layer_from_url():
    """Test adding a WASM COG layer from a remote HTTPS URL."""
    url = "https://example.com/scene_cog.tif"
    m = MapLibreMap()
    m.add_cog_wasm_layer(url, name="remote-cog", rescale=[[0, 1], [0, 1], [0, 1]])

    assert m._layers["remote-cog"]["url"] == url
    call = m._js_calls[-1]
    assert call["method"] == "addCogWasmLayer"
    assert call["kwargs"]["source"] == url
    assert call["kwargs"]["isBase64"] is False
    assert call["kwargs"]["rescale"] == [[0, 1], [0, 1], [0, 1]]


def test_update_query_and_remove_cog_wasm_layer():
    """Test restyling, querying, and removing a WASM COG layer."""
    m = MapLibreMap()
    m.add_cog_wasm_layer(b"II*\x00cog", name="scene")

    m.update_cog_wasm_layer(
        "scene",
        colormap="plasma",
        vmin=0.05,
        vmax=0.25,
        gamma=1.5,
        opacity=0.7,
    )
    upd = m._js_calls[-1]
    assert upd["method"] == "updateCogWasmLayer"
    assert upd["kwargs"] == {
        "id": "scene",
        "colormap": "plasma",
        "vmin": 0.05,
        "vmax": 0.25,
        "gamma": 1.5,
        "opacity": 0.7,
    }

    m.query_cog_wasm_point("scene", -90.1, 29.3, bidx=[1, 2])
    qry = m._js_calls[-1]
    assert qry["method"] == "queryCogWasmPoint"
    assert qry["kwargs"] == {
        "id": "scene",
        "lng": -90.1,
        "lat": 29.3,
        "bidx": [1, 2],
    }

    m.remove_cog_wasm_layer("scene")
    assert "scene" not in m._layers
    rem = m._js_calls[-1]
    assert rem["method"] == "removeCogWasmLayer"
    assert rem["args"] == ["scene"]


def test_add_raster_routes_bytes_and_wasm_fallback(monkeypatch, tmp_path: Path):
    """Test add_raster routes bytes and falls back to WASM when localtileserver is absent."""
    m = MapLibreMap()
    raw = b"II*\x00in-memory-cog"
    m.add_raster(
        raw, name="mem-raster", indexes=[1], colormap="viridis", vmin=0, vmax=1
    )
    assert m._js_calls[-1]["method"] == "addCogWasmLayer"
    assert m._js_calls[-1]["kwargs"]["bidx"] == [1]

    # Simulate missing localtileserver in Pyodide/WASM environment
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "localtileserver" or name.startswith("localtileserver."):
            raise ImportError("No module named 'localtileserver'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    local_tif = tmp_path / "sample.tif"
    local_tif.write_bytes(b"II*\x00local-tif")

    m.add_raster(local_tif, name="fallback-raster", colormap="magma")
    assert m._js_calls[-1]["method"] == "addCogWasmLayer"
    assert m._js_calls[-1]["kwargs"]["id"] == "fallback-raster"
    assert m._js_calls[-1]["kwargs"]["isBase64"] is True

    # Explicit localtileserver backend still raises ImportError
    with pytest.raises(ImportError, match="localtileserver is required"):
        m.add_raster(local_tif, backend="localtileserver")


def test_add_cog_layer_wasm_backend_and_bytes():
    """Test add_cog_layer routes backend='wasm' and bytes to addCogWasmLayer."""
    m = MapLibreMap()

    # Default URL still uses deck.gl addCOGLayer
    m.add_cog_layer("https://example.com/a.tif", name="deck-cog")
    assert m._js_calls[-1]["method"] == "addCOGLayer"

    # Explicit backend='wasm' routes to addCogWasmLayer
    m.add_cog_layer(
        "https://example.com/b.tif",
        name="wasm-url-cog",
        backend="wasm",
        colormap="turbo",
    )
    assert m._js_calls[-1]["method"] == "addCogWasmLayer"
    assert m._js_calls[-1]["kwargs"]["colormap"] == "turbo"

    # Raw bytes automatically route to addCogWasmLayer
    m.add_cog_layer(b"II*\x00bytes-cog", name="wasm-bytes-cog", bidx=[3, 2, 1])
    assert m._js_calls[-1]["method"] == "addCogWasmLayer"
    assert m._js_calls[-1]["kwargs"]["isBase64"] is True
    assert m._js_calls[-1]["kwargs"]["bidx"] == [3, 2, 1]
