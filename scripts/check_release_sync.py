#!/usr/bin/env python3
"""Validate release metadata, backend coverage, and documentation navigation sync.

Checks:
1. ``anymap_ts/_version.py`` matches ``package.json["version"]``.
2. Every backend in ``BACKEND_CAPABILITIES`` is covered in:
   - ``tests/python/test_init.py`` (by widget class name)
   - ``scripts/check_bundle_size.mjs`` (by ``<backend>.js`` budget entry)
3. Every hand-written ``.md`` page under ``docs/`` is referenced in
   ``zensical.toml`` ``nav`` (excluding notebook-generated ``.md`` files).
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_backend_capabilities() -> dict[str, dict[str, bool]]:
    protocols_path = REPO_ROOT / "anymap_ts" / "protocols.py"
    spec = importlib.util.spec_from_file_location("anymap_ts_protocols", protocols_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load {protocols_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return dict(mod.BACKEND_CAPABILITIES)


BACKEND_CAPABILITIES = _load_backend_capabilities()

BACKEND_WIDGET_CLASSES: dict[str, str] = {
    "maplibre": "MapLibreMap",
    "mapbox": "MapboxMap",
    "deckgl": "DeckGLMap",
    "cesium": "CesiumMap",
    "leaflet": "LeafletMap",
    "openlayers": "OpenLayersMap",
    "keplergl": "KeplerGLMap",
    "potree": "PotreeViewer",
    "geolibre": "GeoLibreMap",
    "googlemaps": "GoogleMapsMap",
    "rustgis": "RustGISMap",
    "arcgis": "ArcGISMap",
    "d3geo": "D3GeoMap",
    "globegl": "GlobeGLMap",
    "azuremaps": "AzureMapsMap",
    "echarts": "EChartsMap",
}


def _read_py_version() -> str:
    text = (REPO_ROOT / "anymap_ts" / "_version.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', text, re.MULTILINE)
    if not match:
        raise RuntimeError("Could not parse __version__ from anymap_ts/_version.py")
    return match.group(1)


def _read_npm_version() -> str:
    pkg = json.loads((REPO_ROOT / "package.json").read_text(encoding="utf-8"))
    return str(pkg["version"])


def _iter_nav_targets(node: object) -> list[str]:
    targets: list[str] = []
    if isinstance(node, list):
        for item in node:
            targets.extend(_iter_nav_targets(item))
    elif isinstance(node, dict):
        for value in node.values():
            if isinstance(value, str):
                targets.append(value)
            else:
                targets.extend(_iter_nav_targets(value))
    return targets


def _extract_zensical_nav_targets() -> set[str]:
    zensical_path = REPO_ROOT / "zensical.toml"
    try:
        import tomllib

        data = tomllib.loads(zensical_path.read_text(encoding="utf-8"))
        return set(_iter_nav_targets(data["project"]["nav"]))
    except ModuleNotFoundError:
        try:
            import tomli  # type: ignore[import-not-found]

            data = tomli.loads(zensical_path.read_text(encoding="utf-8"))
            return set(_iter_nav_targets(data["project"]["nav"]))
        except ModuleNotFoundError:
            text = zensical_path.read_text(encoding="utf-8")
            return set(re.findall(r'=\s*"([^"]+\.md)"', text))


def main() -> int:
    errors: list[str] = []

    # 1. Version parity
    py_ver = _read_py_version()
    npm_ver = _read_npm_version()
    if py_ver != npm_ver:
        errors.append(
            f"Version mismatch: anymap_ts/_version.py={py_ver!r} != package.json={npm_ver!r}"
        )

    # 2. BACKEND_CAPABILITIES coverage in test_init.py and check_bundle_size.mjs
    test_init_text = (REPO_ROOT / "tests" / "python" / "test_init.py").read_text(
        encoding="utf-8"
    )
    bundle_budget_text = (REPO_ROOT / "scripts" / "check_bundle_size.mjs").read_text(
        encoding="utf-8"
    )

    for backend in sorted(BACKEND_CAPABILITIES):
        cls_name = BACKEND_WIDGET_CLASSES.get(backend)
        if cls_name is None:
            errors.append(
                f"Backend {backend!r} missing from BACKEND_WIDGET_CLASSES in scripts/check_release_sync.py"
            )
        elif f'("{backend}", {cls_name},' not in test_init_text:
            errors.append(
                f"Backend {backend!r} ({cls_name}) is not tested in ALL_WIDGET_SPECS in tests/python/test_init.py"
            )

        bundle_key = f"'{backend}.js'"
        if (
            bundle_key not in bundle_budget_text
            and f'"{backend}.js"' not in bundle_budget_text
        ):
            errors.append(
                f"Backend {backend!r} ({backend}.js) missing from scripts/check_bundle_size.mjs"
            )

    # 3. Zero orphaned hand-written .md pages under docs/ outside zensical.toml nav
    docs_dir = REPO_ROOT / "docs"
    nav_targets = _extract_zensical_nav_targets()
    notebook_generated = {
        nb.relative_to(docs_dir).with_suffix(".md").as_posix()
        for nb in docs_dir.rglob("*.ipynb")
        if ".ipynb_checkpoints" not in nb.parts
    }
    handwritten_mds = {
        md.relative_to(docs_dir).as_posix()
        for md in docs_dir.rglob("*.md")
        if md.relative_to(docs_dir).as_posix() not in notebook_generated
    }
    orphaned = sorted(handwritten_mds - nav_targets)
    if orphaned:
        errors.append(
            f"Orphaned hand-written docs pages not in zensical.toml nav: {orphaned}"
        )

    if errors:
        print("Release sync check FAILED:")
        for err in errors:
            print(f"  - {err}")
        return 1

    print(
        f"Release sync check OK: version={py_ver}, "
        f"backends={len(BACKEND_CAPABILITIES)}, "
        f"handwritten_docs={len(handwritten_mds)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
