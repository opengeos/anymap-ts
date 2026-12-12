"""Air-gapped offline asset management CLI for anymap-ts."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import urllib.request
from pathlib import Path
from typing import Any

STATIC_DIR = Path(__file__).parent / "static"

OFFLINE_ASSET_CATALOG: dict[str, dict[str, Any]] = {
    "static": {
        "description": "Bundled anymap-ts JS/CSS widget bundles and split CDN chunks (copied locally).",
        "source": "local",
    },
    "duckdb": {
        "description": "DuckDB-Wasm browser runtime metadata for offline GeoParquet & SQL queries.",
        "source": "remote",
        "files": {
            "duckdb/package.json": "https://cdn.jsdelivr.net/npm/@duckdb/duckdb-wasm@1.29.0/package.json",
        },
    },
    "cesium": {
        "description": "CesiumJS release manifest for offline 3D globe deployments.",
        "source": "remote",
        "files": {
            "cesium/package.json": "https://cdn.jsdelivr.net/npm/cesium@1.148.1/package.json",
        },
    },
}


def sha256_file(path: Path) -> str:
    """Compute hex SHA-256 digest of a file."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def generate_manifest(asset_dir: str | Path) -> dict[str, Any]:
    """Generate and persist a SHA-256 ``manifest.json`` for all files in ``asset_dir``."""
    root = Path(asset_dir).resolve()
    files: dict[str, dict[str, Any]] = {}
    for file_path in sorted(root.rglob("*")):
        if not file_path.is_file():
            continue
        rel = file_path.relative_to(root).as_posix()
        if rel == "manifest.json":
            continue
        files[rel] = {
            "sha256": sha256_file(file_path),
            "bytes": file_path.stat().st_size,
        }
    manifest = {"version": "1.0", "file_count": len(files), "files": files}
    (root / "manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    return manifest


def verify_assets(asset_dir: str | Path) -> tuple[bool, dict[str, Any]]:
    """Verify every file in ``asset_dir/manifest.json`` exists and matches its SHA-256 hash."""
    root = Path(asset_dir).resolve()
    manifest_path = root / "manifest.json"
    if not manifest_path.exists():
        return False, {
            "error": f"Missing manifest.json in {root}",
            "missing": [],
            "corrupted": [],
        }

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries: dict[str, dict[str, Any]] = manifest.get("files") or {}
    missing: list[str] = []
    corrupted: list[str] = []

    for rel, meta in entries.items():
        target = root / rel
        if not target.is_file():
            missing.append(rel)
            continue
        actual = sha256_file(target)
        if actual != meta.get("sha256"):
            corrupted.append(rel)

    ok = len(missing) == 0 and len(corrupted) == 0
    return ok, {
        "verified": len(entries) - len(missing) - len(corrupted),
        "total": len(entries),
        "missing": missing,
        "corrupted": corrupted,
    }


def download_assets(
    asset_dir: str | Path,
    packs: list[str] | tuple[str, ...] = ("static",),
    dry_run: bool = False,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Populate an offline asset directory with local static bundles and/or remote packs."""
    root = Path(asset_dir).resolve()
    copied: list[str] = []
    if not dry_run:
        root.mkdir(parents=True, exist_ok=True)

    for pack in packs:
        key = pack.strip().lower()
        if key not in OFFLINE_ASSET_CATALOG:
            raise ValueError(
                f"Unknown asset pack {pack!r}. Choose from {sorted(OFFLINE_ASSET_CATALOG)}"
            )
        entry = OFFLINE_ASSET_CATALOG[key]
        if entry["source"] == "local":
            if STATIC_DIR.exists():
                for src in sorted(STATIC_DIR.rglob("*")):
                    if not src.is_file():
                        continue
                    rel = src.relative_to(STATIC_DIR).as_posix()
                    copied.append(rel)
                    if not dry_run:
                        dest = root / rel
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src, dest)
        else:
            for rel, url in (entry.get("files") or {}).items():
                copied.append(rel)
                if not dry_run:
                    dest = root / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with urllib.request.urlopen(url, timeout=timeout) as resp:
                        dest.write_bytes(resp.read())

    manifest = (
        generate_manifest(root)
        if not dry_run
        else {"version": "1.0", "file_count": len(copied), "files": {}}
    )
    return {
        "asset_dir": str(root),
        "packs": list(packs),
        "files": copied,
        "manifest": manifest,
    }


def build_parser() -> argparse.ArgumentParser:
    """Construct the ``anymap-ts`` CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="anymap-ts",
        description="Offline asset bundler, verifier, and loopback static server for anymap-ts.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list-assets", help="List available offline asset packs.")

    dl = sub.add_parser(
        "download-assets",
        help="Prepare an offline asset directory with SHA-256 manifest.",
    )
    dl.add_argument("target_dir", help="Destination directory for offline assets.")
    dl.add_argument(
        "--packs",
        nargs="+",
        default=["static"],
        help="Asset packs to include (default: static).",
    )
    dl.add_argument(
        "--dry-run", action="store_true", help="List files without writing to disk."
    )

    ver = sub.add_parser(
        "verify-assets", help="Verify SHA-256 integrity of an offline asset directory."
    )
    ver.add_argument("target_dir", help="Directory containing manifest.json.")

    srv = sub.add_parser(
        "serve", help="Serve an offline asset directory over loopback HTTP."
    )
    srv.add_argument("target_dir", help="Directory to serve.")
    srv.add_argument(
        "--host", default="127.0.0.1", help="Loopback bind host (default: 127.0.0.1)."
    )
    srv.add_argument(
        "--port", type=int, default=8765, help="Port to bind (default: 8765)."
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point for the ``anymap-ts`` console script."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "list-assets":
        for name, meta in OFFLINE_ASSET_CATALOG.items():
            print(f"{name:10s} [{meta['source']}] {meta['description']}")
        return 0

    if args.command == "download-assets":
        res = download_assets(args.target_dir, packs=args.packs, dry_run=args.dry_run)
        print(f"Prepared {len(res['files'])} file(s) in {res['asset_dir']}")
        return 0

    if args.command == "verify-assets":
        ok, report = verify_assets(args.target_dir)
        print(json.dumps(report, indent=2))
        return 0 if ok else 1

    if args.command == "serve":
        import time

        from .static_server import start_static_server, stop_static_server

        url = start_static_server(args.target_dir, host=args.host, port=args.port)
        print(f"Serving offline assets at {url}")
        print("  export ANYMAP_USE_CDN=1")
        print(f"  export ANYMAP_CDN_URL={url}")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            stop_static_server()
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())


__all__ = [
    "OFFLINE_ASSET_CATALOG",
    "build_parser",
    "download_assets",
    "generate_manifest",
    "main",
    "sha256_file",
    "verify_assets",
]
