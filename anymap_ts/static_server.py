"""Lightweight localhost HTTP static asset server for local Jupyter notebooks.

Serves ``anymap_ts/static/`` over ``http://127.0.0.1:<port>/`` with CORS headers
so widgets can load ES modules from localhost (~1 KB WebSocket payload) instead
of transmitting 15 to 18 MB inline bundles over Jupyter's WebSocket comm.
"""

from __future__ import annotations

import functools
import http.server
import socketserver
import threading
from pathlib import Path

STATIC_DIR = Path(__file__).parent / "static"


class _CORSStaticHandler(http.server.SimpleHTTPRequestHandler):
    """HTTP handler serving static JS/CSS bundles with permissive CORS headers."""

    def end_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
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


_server_lock = threading.Lock()
_server_instance: _ThreadingTCPServer | None = None
_server_url: str | None = None


def start_static_server(
    static_dir: Path | str | None = None,
    host: str = "127.0.0.1",
    port: int = 0,
) -> str:
    """Start (or return the URL of) the background localhost static asset server.

    Args:
        static_dir: Directory to serve (defaults to ``anymap_ts/static``).
        host: Bind address (default ``127.0.0.1``).
        port: TCP port (``0`` picks an available ephemeral port).

    Returns:
        Base URL such as ``http://127.0.0.1:54321``.
    """
    global _server_instance, _server_url
    with _server_lock:
        if _server_instance is not None and _server_url is not None:
            return _server_url

        directory = str(Path(static_dir) if static_dir is not None else STATIC_DIR)
        handler = functools.partial(_CORSStaticHandler, directory=directory)
        server = _ThreadingTCPServer((host, port), handler)
        bound_port = server.server_address[1]
        thread = threading.Thread(
            target=server.serve_forever,
            name="anymap-ts-static-server",
            daemon=True,
        )
        thread.start()
        _server_instance = server
        _server_url = f"http://{host}:{bound_port}"
        return _server_url


def get_static_server_url() -> str | None:
    """Return the running local static server URL, or ``None`` if not started."""
    return _server_url


def stop_static_server() -> None:
    """Stop the background localhost static asset server if running."""
    global _server_instance, _server_url
    with _server_lock:
        if _server_instance is not None:
            _server_instance.shutdown()
            _server_instance.server_close()
            _server_instance = None
            _server_url = None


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
