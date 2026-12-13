"""Air-gapped offline asset management CLI for anymap-ts."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import shutil
import sys
import urllib.request
from pathlib import Path
from typing import Any

STATIC_DIR = Path(__file__).parent / "static"
DEFAULT_MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024  # 100 MiB per remote file

OFFLINE_ASSET_CATALOG: dict[str, dict[str, Any]] = {
    "static": {
        "description": "Bundled anymap-ts JS/CSS widget bundles and split CDN chunks (copied locally).",
        "source": "local",
    },
    "duckdb": {
        "description": "DuckDB-Wasm browser runtime (.wasm + Web Workers) for offline GeoParquet & SQL queries.",
        "source": "remote",
        "files": {
            "duckdb/package.json": {
                "url": "https://cdn.jsdelivr.net/npm/@duckdb/duckdb-wasm@1.32.0/package.json",
                "sha256": "825e3d7ce1166ff2d6fa6bd4fe709f097b499b65a44c19cfa85191b3fcda9718",
            },
            "duckdb/duckdb-mvp.wasm": {
                "url": "https://cdn.jsdelivr.net/npm/@duckdb/duckdb-wasm@1.32.0/dist/duckdb-mvp.wasm",
                "sha256": "45d72a81fba8e57693d890da837c7041310e385e75619a8559839b15388dfe97",
            },
            "duckdb/duckdb-browser-mvp.worker.js": {
                "url": "https://cdn.jsdelivr.net/npm/@duckdb/duckdb-wasm@1.32.0/dist/duckdb-browser-mvp.worker.js",
                "sha256": "b0387027f174e2b60c2d5cfa31cecca9b89d8a9762346b6449a784cd1c4dde3c",
            },
            "duckdb/duckdb-eh.wasm": {
                "url": "https://cdn.jsdelivr.net/npm/@duckdb/duckdb-wasm@1.32.0/dist/duckdb-eh.wasm",
                "sha256": "4c221bfa59c11f24dbd750e70c90b9252eca6eec5633936e6a2ec766e55fd879",
            },
            "duckdb/duckdb-browser-eh.worker.js": {
                "url": "https://cdn.jsdelivr.net/npm/@duckdb/duckdb-wasm@1.32.0/dist/duckdb-browser-eh.worker.js",
                "sha256": "f8ab72b6b90b3ad83077d47426d4a99d5d9a4c7e07cba1a2be37d655adc7c1ab",
            },
        },
    },
    "cesium": {
        "description": "CesiumJS 1.148.1 core JS/CSS and package manifest (for full air-gapped 3D globe use, mirror Cesium Workers/Assets separately).",
        "source": "remote",
        "files": {
            "cesium/package.json": {
                "url": "https://cdn.jsdelivr.net/npm/cesium@1.148.1/package.json",
                "sha256": "938b270aab8a10327a0d8600655ce74efeb948ba2e825433611e8ba2fcbfc842",
            },
            "cesium/Cesium.js": {
                "url": "https://cdn.jsdelivr.net/npm/cesium@1.148.1/Build/Cesium/Cesium.js",
                "sha256": "6593bc54266c8335d3409010a2274abd39906e5c61d335c4d2dad8515ae87778",
            },
            "cesium/Widgets/widgets.css": {
                "url": "https://cdn.jsdelivr.net/npm/cesium@1.148.1/Build/Cesium/Widgets/widgets.css",
                "sha256": "702c5adf3d16ec7f1c03cc5fb7ecb823af6c59fa192789fb2c859ac7a11f4a0c",
            },
        },
    },
    "keplergl": {
        "description": "Pinned Kepler.gl 3.2.6 + React/Redux runtime with SHA-384 integrity verification.",
        "source": "remote",
        "files": {
            "keplergl/keplergl.min.css": {
                "url": "https://cdn.jsdelivr.net/npm/kepler.gl@3.2.6/umd/keplergl.min.css",
                "integrity": "sha384-u8qEnz9ltEEh5MmHMTKZ2g+/pjPg1fI4Jgnmpu/UocZD3zCuGfldxCPCNdA6N9LS",
            },
            "keplergl/react.production.min.js": {
                "url": "https://cdn.jsdelivr.net/npm/react@18.3.1/umd/react.production.min.js",
                "integrity": "sha384-DGyLxAyjq0f9SPpVevD6IgztCFlnMF6oW/XQGmfe+IsZ8TqEiDrcHkMLKI6fiB/Z",
            },
            "keplergl/react-dom.production.min.js": {
                "url": "https://cdn.jsdelivr.net/npm/react-dom@18.3.1/umd/react-dom.production.min.js",
                "integrity": "sha384-gTGxhz21lVGYNMcdJOyq01Edg0jhn/c22nsx0kyqP0TxaV5WVdsSH1fSDUf5YJj1",
            },
            "keplergl/redux.min.js": {
                "url": "https://cdn.jsdelivr.net/npm/redux@4.2.1/dist/redux.min.js",
                "integrity": "sha384-rG4GKxh/ojcHqPD0zvAWGoTbdtGOR9jTH1oeTQ5pnRNDgts3oclAi9EI63TxXfMb",
            },
            "keplergl/react-redux.min.js": {
                "url": "https://cdn.jsdelivr.net/npm/react-redux@8.1.3/dist/react-redux.min.js",
                "integrity": "sha384-SolceUhVnIawRDbgCOJYlDOxNY288CfgrFwenvmpC4S9ucmE/Sd+rBLIKeoI/3u1",
            },
            "keplergl/react-is.production.min.js": {
                "url": "https://cdn.jsdelivr.net/npm/react-is@18.3.1/umd/react-is.production.min.js",
                "integrity": "sha384-XYVQ7LtYqgha4ByzNRLR6NHo9p0yVDvmTNuQkiIweU0U8WqLWBkH1L771VlP6fYx",
            },
            "keplergl/styled-components.min.js": {
                "url": "https://cdn.jsdelivr.net/npm/styled-components@6.1.8/dist/styled-components.min.js",
                "integrity": "sha384-kVzFUnoDFb5otuQ40F8HfY1/VWy+z4vDBuws9bxMLWv60gu1KlsJb49KJqwnqJvI",
            },
            "keplergl/keplergl.min.js": {
                "url": "https://cdn.jsdelivr.net/npm/kepler.gl@3.2.6/umd/keplergl.min.js",
                "integrity": "sha384-suBnOQlWyunpE4xAsqdwCES/aBXIO+ufS/S7pOauvSrbpHGqntRQkKFMRXQlfP1B",
            },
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


def _is_safe_relative_path(root: Path, rel: str) -> tuple[bool, Path | None]:
    """Ensure ``rel`` is a relative path that resolves strictly inside ``root``."""
    if not isinstance(rel, str) or not rel:
        return False, None
    rel_path = Path(rel)
    if rel_path.is_absolute() or ".." in rel_path.parts:
        return False, None
    try:
        resolved = (root / rel_path).resolve()
    except OSError:
        return False, None
    if not resolved.is_relative_to(root):
        return False, None
    return True, resolved


def _read_url_bounded(
    url: str,
    *,
    timeout: float = 30.0,
    max_bytes: int = DEFAULT_MAX_DOWNLOAD_BYTES,
) -> bytes:
    """Read a remote URL into bytes while enforcing a hard size cap."""
    chunks: list[bytes] = []
    total = 0
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ValueError(
                    f"Remote asset {url!r} exceeded maximum allowed size of {max_bytes} bytes."
                )
            chunks.append(chunk)
    return b"".join(chunks)


def _stream_url_to_file(
    url: str,
    dest: Path,
    *,
    timeout: float = 30.0,
    max_bytes: int | None = None,
) -> int:
    """Stream a remote URL directly to disk in chunks without buffering it in memory."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    total = 0
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp, tmp.open("wb") as fh:
            while True:
                chunk = resp.read(262144)
                if not chunk:
                    break
                total += len(chunk)
                if max_bytes is not None and max_bytes > 0 and total > max_bytes:
                    raise ValueError(
                        f"Remote asset {url!r} exceeded maximum allowed size of {max_bytes} bytes."
                    )
                fh.write(chunk)
        tmp.replace(dest)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return total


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
    """Verify every file in ``asset_dir/manifest.json`` matches its SHA-256 hash.

    Rejects manifest entries that escape ``asset_dir`` (absolute paths, ``..``,
    or symlinks outside the root) and reports any unexpected files present on
    disk that are not listed in ``manifest.json``.

    Note: ``manifest.json`` is stored inside ``asset_dir`` itself, so for
    adversarial threat models verify ``manifest.json`` against an out-of-band
    checksum or signature before trusting its contents.
    """
    root = Path(asset_dir).resolve()
    manifest_path = root / "manifest.json"
    if not manifest_path.exists():
        return False, {
            "error": f"Missing manifest.json in {root}",
            "missing": [],
            "corrupted": [],
            "invalid_paths": [],
            "unexpected": [],
        }

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries: dict[str, dict[str, Any]] = manifest.get("files") or {}
    missing: list[str] = []
    corrupted: list[str] = []
    invalid_paths: list[str] = []
    verified_rels: set[str] = set()

    for rel, meta in entries.items():
        safe, target = _is_safe_relative_path(root, rel)
        if not safe or target is None:
            invalid_paths.append(str(rel))
            continue
        normalized_rel = target.relative_to(root).as_posix()
        verified_rels.add(normalized_rel)
        if not target.is_file():
            missing.append(rel)
            continue
        actual = sha256_file(target)
        if actual != meta.get("sha256"):
            corrupted.append(rel)

    unexpected: list[str] = []
    for file_path in sorted(root.rglob("*")):
        if not file_path.is_file():
            continue
        disk_rel = file_path.relative_to(root).as_posix()
        if disk_rel == "manifest.json":
            continue
        if disk_rel not in verified_rels:
            unexpected.append(disk_rel)

    ok = (
        len(missing) == 0
        and len(corrupted) == 0
        and len(invalid_paths) == 0
        and len(unexpected) == 0
    )
    return ok, {
        "verified": len(entries) - len(missing) - len(corrupted) - len(invalid_paths),
        "total": len(entries),
        "missing": missing,
        "corrupted": corrupted,
        "invalid_paths": invalid_paths,
        "unexpected": unexpected,
    }


def _verify_sri_integrity(payload: bytes, integrity: str, label: str) -> None:
    """Verify an SRI integrity digest (e.g. ``sha384-...`` or ``sha256-...``)."""
    algo, _, expected_b64 = integrity.partition("-")
    algo_lower = algo.strip().lower()
    if algo_lower not in ("sha256", "sha384", "sha512") or not expected_b64:
        raise ValueError(
            f"Unsupported SRI integrity string {integrity!r} for {label!r}"
        )
    digest = getattr(hashlib, algo_lower)(payload).digest()
    actual_b64 = base64.b64encode(digest).decode("ascii")
    if actual_b64 != expected_b64:
        raise ValueError(
            f"SRI integrity mismatch for {label!r}: expected {integrity}, "
            f"got {algo_lower}-{actual_b64}."
        )


def download_assets(
    asset_dir: str | Path,
    packs: list[str] | tuple[str, ...] = ("static",),
    dry_run: bool = False,
    timeout: float = 30.0,
    max_bytes: int = DEFAULT_MAX_DOWNLOAD_BYTES,
    pmtiles_url: str | None = None,
    max_pmtiles_bytes: int | None = 1024 * 1024 * 1024,
) -> dict[str, Any]:
    """Populate an offline asset directory with local static bundles, remote runtimes, and optional PMTiles.

    Remote catalog entries with pinned ``sha256`` or SRI ``integrity`` digests
    are verified in memory before being written to disk.
    """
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
            for rel, spec in (entry.get("files") or {}).items():
                url = spec["url"] if isinstance(spec, dict) else str(spec)
                expected_sha = spec.get("sha256") if isinstance(spec, dict) else None
                expected_sri = spec.get("integrity") if isinstance(spec, dict) else None
                copied.append(rel)
                if not dry_run:
                    safe, remote_dest = _is_safe_relative_path(root, rel)
                    if not safe or remote_dest is None:
                        raise ValueError(
                            f"Unsafe target path {rel!r} in asset catalog."
                        )
                    payload = _read_url_bounded(
                        url, timeout=timeout, max_bytes=max_bytes
                    )
                    if expected_sha:
                        actual_sha = hashlib.sha256(payload).hexdigest()
                        if actual_sha != expected_sha:
                            raise ValueError(
                                f"SHA-256 mismatch for {rel!r} from {url!r}: "
                                f"expected {expected_sha}, got {actual_sha}."
                            )
                    if expected_sri:
                        _verify_sri_integrity(payload, expected_sri, rel)
                    remote_dest.parent.mkdir(parents=True, exist_ok=True)
                    remote_dest.write_bytes(payload)

    if pmtiles_url:
        rel_pmtiles = "pmtiles/basemap.pmtiles"
        copied.append(rel_pmtiles)
        if not dry_run:
            safe_pm, pmtiles_dest = _is_safe_relative_path(root, rel_pmtiles)
            if not safe_pm or pmtiles_dest is None:
                raise ValueError(
                    f"Unsafe PMTiles destination path {rel_pmtiles!r} (resolves outside {root})."
                )
            _stream_url_to_file(
                pmtiles_url,
                pmtiles_dest,
                timeout=timeout,
                max_bytes=max_pmtiles_bytes,
            )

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
        "--pmtiles-url",
        default=None,
        help="Optional Protomaps .pmtiles URL to mirror locally into pmtiles/basemap.pmtiles.",
    )
    dl.add_argument(
        "--max-pmtiles-mb",
        type=int,
        default=1024,
        help="Maximum allowed PMTiles download size in MiB (0 for unlimited; default: 1024).",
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

    mcp_cmd = sub.add_parser(
        "mcp",
        help="Run the Model Context Protocol (MCP) server for AI clients (stdio or loopback HTTP).",
    )
    mcp_cmd.add_argument(
        "--transport",
        choices=("stdio", "http"),
        default="stdio",
        help="MCP transport mode (default: stdio).",
    )
    mcp_cmd.add_argument(
        "--host",
        default="127.0.0.1",
        help="Loopback bind host for HTTP transport (default: 127.0.0.1).",
    )
    mcp_cmd.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Port for HTTP transport (default: 8765).",
    )
    mcp_cmd.add_argument(
        "--workspace",
        default=None,
        help="Directory confining file read/write operations (default: current working directory).",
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
        max_pm = (
            None if args.max_pmtiles_mb <= 0 else int(args.max_pmtiles_mb) * 1024 * 1024
        )
        res = download_assets(
            args.target_dir,
            packs=args.packs,
            dry_run=args.dry_run,
            pmtiles_url=args.pmtiles_url,
            max_pmtiles_bytes=max_pm,
        )
        print(f"Prepared {len(res['files'])} file(s) in {res['asset_dir']}")
        return 0

    if args.command == "verify-assets":
        ok, report = verify_assets(args.target_dir)
        print(json.dumps(report, indent=2))
        return 0 if ok else 1

    if args.command == "serve":
        import time

        from .static_server import start_static_server, stop_static_server

        url = start_static_server(
            args.target_dir,
            host=args.host,
            port=args.port,
            allow_custom_dir=True,
        )
        print(f"Serving offline assets at {url}")
        print("  export ANYMAP_USE_CDN=1")
        print(f"  export ANYMAP_CDN_URL={url}")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            stop_static_server()
        return 0

    if args.command == "mcp":
        from .mcp_server import run_mcp_server

        return run_mcp_server(
            transport=args.transport,
            host=args.host,
            port=args.port,
            workspace_dir=args.workspace,
        )

    return 1


if __name__ == "__main__":
    sys.exit(main())


__all__ = [
    "DEFAULT_MAX_DOWNLOAD_BYTES",
    "OFFLINE_ASSET_CATALOG",
    "build_parser",
    "download_assets",
    "generate_manifest",
    "main",
    "sha256_file",
    "verify_assets",
]
