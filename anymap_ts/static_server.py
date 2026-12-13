"""Lightweight localhost HTTP static asset server for local Jupyter notebooks.

Serves ``anymap_ts/static/`` over ``http://127.0.0.1:<port>/`` with CORS headers
so widgets can load ES modules from localhost (~1 KB WebSocket payload) instead
of transmitting 15 to 18 MB inline bundles over Jupyter's WebSocket comm.
"""

from __future__ import annotations

import functools
import http.server
import socket
import socketserver
import threading
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

STATIC_DIR = Path(__file__).parent / "static"


_ALLOWED_ASSET_EXTENSIONS: frozenset[str] = frozenset(
    {".js", ".mjs", ".css", ".map", ".wasm", ".png", ".svg", ".woff2"}
)
_ALLOWED_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1", "[::1]"})


class _CORSStaticHandler(http.server.SimpleHTTPRequestHandler):
    """HTTP handler serving static JS/CSS bundles with loopback protections."""

    def __init__(
        self,
        *args: Any,
        directory: str | None = None,
        is_bundled: bool | None = None,
        **kwargs: Any,
    ) -> None:
        self._is_bundled = (
            bool(is_bundled)
            if is_bundled is not None
            else (
                Path(directory).resolve() == STATIC_DIR.resolve()
                if directory is not None
                else False
            )
        )
        super().__init__(*args, directory=directory, **kwargs)

    def _validate_request(self) -> bool:
        host_header = (self.headers.get("Host") or "").strip().lower()
        if host_header:
            if host_header.startswith("["):
                hostname = host_header.split("]", 1)[0] + "]"
            else:
                hostname = host_header.split(":", 1)[0]
            if hostname not in _ALLOWED_HOSTS:
                self.send_error(403, "Forbidden Host header")
                return False
        req_path = self.path.split("?", 1)[0].split("#", 1)[0]
        ext = Path(req_path).suffix.lower()
        if ext not in _ALLOWED_ASSET_EXTENSIONS:
            self.send_error(403, "Forbidden file type")
            return False
        return True

    def do_GET(self) -> None:  # noqa: N802
        if not self._validate_request():
            return
        super().do_GET()

    def do_HEAD(self) -> None:  # noqa: N802
        if not self._validate_request():
            return
        super().do_HEAD()

    def list_directory(self, path: str | object) -> None:  # type: ignore[override]
        self.send_error(403, "Directory listings are disabled")
        return None

    def end_headers(self) -> None:
        if self._is_bundled:
            self.send_header("Access-Control-Allow-Origin", "*")
        else:
            origin = (self.headers.get("Origin") or "").strip()
            if origin:
                parsed = urlsplit(origin)
                if parsed.scheme in ("http", "https") and parsed.hostname in (
                    "127.0.0.1",
                    "localhost",
                    "::1",
                ):
                    self.send_header("Access-Control-Allow-Origin", origin)
                    self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Cache-Control", "public, max-age=3600")
        super().end_headers()

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        # Silence per-request stderr noise inside notebooks
        return


class _ThreadingTCPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class _ThreadingTCPServerV6(_ThreadingTCPServer):
    address_family = socket.AF_INET6


_server_lock = threading.Lock()
_server_instance: _ThreadingTCPServer | None = None
_server_url: str | None = None
_server_config: tuple[str, str, int] | None = None


def start_static_server(
    static_dir: Path | str | None = None,
    host: str = "127.0.0.1",
    port: int = 0,
    restart: bool = False,
    allow_custom_dir: bool = False,
) -> str:
    """Start (or return the URL of) the background localhost static asset server.

    Note:
        Because the server binds to loopback (``127.0.0.1``) by default, it is
        intended for local Jupyter sessions where the browser runs on the same
        machine as the Python kernel (not remote or hosted JupyterHub/Colab).
        Because responses include permissive CORS headers so browser ES modules
        can load bundles, serving arbitrary directories outside ``STATIC_DIR``
        requires passing ``allow_custom_dir=True`` explicitly.

    Args:
        static_dir: Directory to serve (defaults to ``anymap_ts/static``).
        host: Bind address (default ``127.0.0.1``).
        port: TCP port (``0`` picks an available ephemeral port).
        restart: If ``True`` and a server is already running with different
            parameters, restart it with the new configuration.
        allow_custom_dir: Explicit opt-in required when ``static_dir`` points
            outside the bundled ``anymap_ts/static`` directory.

    Returns:
        Base URL such as ``http://127.0.0.1:54321``.

    Raises:
        ValueError: If ``static_dir`` is outside ``STATIC_DIR`` without
            ``allow_custom_dir=True``, or if the server is already running with
            different parameters and ``restart=False``.
    """
    global _server_instance, _server_url, _server_config
    resolved_default = STATIC_DIR.resolve()
    resolved_dir = (
        Path(static_dir) if static_dir is not None else STATIC_DIR
    ).resolve()
    if resolved_dir != resolved_default and not allow_custom_dir:
        raise ValueError(
            "Serving a custom static_dir over CORS-enabled localhost HTTP requires "
            "explicit opt-in via allow_custom_dir=True."
        )
    directory = str(resolved_dir)
    with _server_lock:
        if _server_instance is not None and _server_url is not None:
            same_dir = _server_config is not None and _server_config[0] == directory
            same_host = _server_config is not None and _server_config[1] == host
            same_port = port == 0 or (
                _server_config is not None and _server_config[2] == port
            )
            if same_dir and same_host and same_port:
                return _server_url
            if not restart:
                raise ValueError(
                    "Static server is already running with a different configuration. "
                    "Pass restart=True or call stop_static_server() first."
                )
            _server_instance.shutdown()
            _server_instance.server_close()
            _server_instance = None
            _server_url = None
            _server_config = None

        is_bundled = resolved_dir == resolved_default
        handler = functools.partial(
            _CORSStaticHandler, directory=directory, is_bundled=is_bundled
        )
        server_cls = _ThreadingTCPServerV6 if ":" in host else _ThreadingTCPServer
        server = server_cls((host, port), handler)
        bound_port = server.server_address[1]
        thread = threading.Thread(
            target=server.serve_forever,
            name="anymap-ts-static-server",
            daemon=True,
        )
        thread.start()
        _server_instance = server
        host_url = f"[{host}]" if ":" in host and not host.startswith("[") else host
        _server_url = f"http://{host_url}:{bound_port}"
        _server_config = (directory, host, bound_port)
        return _server_url


def get_static_server_url() -> str | None:
    """Return the running local static server URL, or ``None`` if not started."""
    return _server_url


def stop_static_server() -> None:
    """Stop the background localhost static asset server if running."""
    global _server_instance, _server_url, _server_config
    with _server_lock:
        if _server_instance is not None:
            _server_instance.shutdown()
            _server_instance.server_close()
            _server_instance = None
            _server_url = None
            _server_config = None


def enable_local_static_server(
    host: str = "127.0.0.1",
    port: int = 0,
) -> str:
    """Start the local static asset server and configure CDN mode to point at it.

    Combines offline/local reliability with tiny (~1 KB) WebSocket payloads.
    """
    from .cdn import set_cdn

    url = start_static_server(host=host, port=port)
    set_cdn(True, base_url=url)
    return url


__all__ = [
    "enable_local_static_server",
    "get_static_server_url",
    "start_static_server",
    "stop_static_server",
]
