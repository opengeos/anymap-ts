"""Tests for documentation navigation, notebook discovery, and internal links."""

from __future__ import annotations

import importlib.util
import json
import pathlib
import re

import pytest

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10 fallback
    try:
        import tomli as tomllib  # type: ignore[no-redef]
    except ModuleNotFoundError:
        tomllib = None  # type: ignore[assignment]

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"
ZENSICAL_CONFIG = REPO_ROOT / "zensical.toml"
CONVERT_SCRIPT = REPO_ROOT / "scripts" / "convert_notebooks.py"

# Files generated during CI docs builds (e.g. `npm run build:examples`).
CI_GENERATED_DOCS = {"examples/index.html"}

MD_LINK_RE = re.compile(r'!?\[[^\]]*\]\(([^)\s]+)(?:\s+"[^"]*")?\)')


def _load_convert_notebooks():
    spec = importlib.util.spec_from_file_location("convert_notebooks", CONVERT_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _iter_nav_targets(node) -> list[str]:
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


def _expected_generated_md_paths() -> set[str]:
    module = _load_convert_notebooks()
    return {
        nb.relative_to(DOCS_DIR).with_suffix(".md").as_posix()
        for nb in module.discover_notebooks(DOCS_DIR)
    }


def _load_zensical_config() -> dict:
    if tomllib is None:
        pytest.skip("tomllib/tomli is required to parse zensical.toml")
    with ZENSICAL_CONFIG.open("rb") as fh:
        return tomllib.load(fh)


def test_all_nav_entries_have_sources() -> None:
    """Every local nav target in zensical.toml must exist or come from a notebook."""
    config = _load_zensical_config()

    generated_mds = _expected_generated_md_paths()
    missing: list[str] = []

    for target in _iter_nav_targets(config["project"]["nav"]):
        if target.startswith(("http://", "https://")) or target in CI_GENERATED_DOCS:
            continue
        if (DOCS_DIR / target).is_file() or target in generated_mds:
            continue
        missing.append(target)

    assert not missing, f"Missing nav targets in zensical.toml: {missing}"


def test_all_docs_notebooks_are_discovered_and_in_nav() -> None:
    """Every docs notebook must be discovered by convert_notebooks.py and listed in nav."""
    config = _load_zensical_config()

    nav_targets = set(_iter_nav_targets(config["project"]["nav"]))
    discovered = _expected_generated_md_paths()
    all_notebooks = {
        nb.relative_to(DOCS_DIR).with_suffix(".md").as_posix()
        for nb in DOCS_DIR.rglob("*.ipynb")
        if ".ipynb_checkpoints" not in nb.parts
    }

    undiscovered = sorted(all_notebooks - discovered)
    not_in_nav = sorted(all_notebooks - nav_targets)

    assert not undiscovered, f"Notebooks missed by convert_notebooks.py: {undiscovered}"
    assert not not_in_nav, f"Notebooks missing from zensical.toml nav: {not_in_nav}"


COLAB_BADGE_LINK_RE = re.compile(
    r"\[!\[[^\]]*\]\(https://colab\.research\.google\.com/assets/colab-badge\.svg\)\]\(([^)\s]+)\)"
)


def test_all_docs_notebooks_have_colab_badges() -> None:
    """Every docs example notebook must include a Colab badge pointing to itself."""
    missing: list[str] = []
    for nb_path in sorted(DOCS_DIR.rglob("*.ipynb")):
        if ".ipynb_checkpoints" in nb_path.parts:
            continue
        rel = nb_path.relative_to(REPO_ROOT).as_posix()
        expected_url = f"https://colab.research.google.com/github/opengeos/anymap-ts/blob/main/{rel}"
        data = json.loads(nb_path.read_text(encoding="utf-8"))
        matched = False
        for cell in data.get("cells", []):
            if cell.get("cell_type") != "markdown":
                continue
            src = "".join(cell.get("source", []))
            if any(
                m.group(1) == expected_url for m in COLAB_BADGE_LINK_RE.finditer(src)
            ):
                matched = True
                break
        if not matched:
            missing.append(rel)

    assert not missing, f"Notebooks missing matching Colab badge: {missing}"


def test_relative_links_in_handwritten_docs_resolve() -> None:
    """Relative links in hand-written docs Markdown files must resolve cleanly."""
    generated_mds = _expected_generated_md_paths()
    handwritten = sorted(
        list(DOCS_DIR.glob("*.md")) + list((DOCS_DIR / "typescript").rglob("*.md"))
    )

    broken: list[tuple[str, str]] = []
    for md_file in handwritten:
        text = md_file.read_text(encoding="utf-8")
        for match in MD_LINK_RE.finditer(text):
            raw_target = match.group(1)
            if raw_target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            path_part = raw_target.split("#", 1)[0].split("?", 1)[0]
            if not path_part:
                continue
            resolved = (md_file.parent / path_part).resolve()
            try:
                rel_docs = resolved.relative_to(DOCS_DIR.resolve()).as_posix()
            except ValueError:
                broken.append((md_file.relative_to(REPO_ROOT).as_posix(), raw_target))
                continue
            if (
                resolved.is_file()
                or rel_docs in generated_mds
                or rel_docs in CI_GENERATED_DOCS
            ):
                continue
            broken.append((md_file.relative_to(REPO_ROOT).as_posix(), raw_target))

    assert not broken, f"Broken relative links in docs: {broken}"
