"""Lightweight localhost HTTP static asset server for local Jupyter notebooks.

Serves ``anymap_ts/static/`` over ``http://127.0.0.1:<port>/`` with CORS headers
so widgets can load ES modules from localhost (~1 KB WebSocket payload) instead
of transmitting 15 to 18 MB inline bundles over Jupyter's WebSocket comm.
"""

from __future__ import annotations

import functools
import http.server
import os
import re
import socket
import socketserver
import threading
from datetime import timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from ._http_security import (
    LOOPBACK_HOSTS,
    is_loopback_host,
    validate_loopback_host_header,
    validate_loopback_origin,
)

STATIC_DIR = Path(__file__).parent / "static"


_ALLOWED_ASSET_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".js",
        ".mjs",
        ".css",
        ".map",
        ".wasm",
        ".png",
        ".svg",
        ".woff2",
        ".pmtiles",
        ".json",
    }
)
_BYTE_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$", re.IGNORECASE)
_MAX_RANGE_DIGITS = 20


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

    def translate_path(self, path: str) -> str:
        translated = super().translate_path(path)
        root = Path(self.directory).resolve()
        try:
            resolved = Path(translated).resolve()
        except OSError:
            return str(root / "__forbidden__")
        if not resolved.is_relative_to(root):
            return str(root / "__forbidden__")
        return translated

    def _validate_request(self) -> bool:
        if not validate_loopback_host_header(self.headers.get("Host")):
            self.send_error(403, "Forbidden Host header")
            return False
        req_path = self.path.split("?", 1)[0].split("#", 1)[0]
        decoded_path = unquote(req_path)
        segments = [seg for seg in decoded_path.replace("\\", "/").split("/") if seg]
        if any(seg.startswith(".") for seg in segments):
            self.send_error(403, "Forbidden path")
            return False
        ext = Path(decoded_path).suffix.lower()
        if ext not in _ALLOWED_ASSET_EXTENSIONS:
            self.send_error(403, "Forbidden file type")
            return False
        raw_translated = super().translate_path(self.path)
        root = Path(self.directory).resolve()
        try:
            resolved = Path(raw_translated).resolve()
        except OSError:
            self.send_error(403, "Forbidden path")
            return False
        if not resolved.is_relative_to(root):
            self.send_error(403, "Forbidden path")
            return False
        if any(part.startswith(".") for part in resolved.relative_to(root).parts):
            self.send_error(403, "Forbidden path")
            return False
        return True

    @staticmethod
    def _parse_http_date_ts(header_val: str) -> int | None:
        try:
            dt = parsedate_to_datetime(header_val)
        except (TypeError, ValueError, OverflowError):
            return None
        if dt is None:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        try:
            return int(dt.timestamp())
        except (ValueError, OverflowError, OSError):
            return None

    def _serve_byte_range(self) -> bool:
        """Handle single HTTP GET byte-range requests (206 / 416). Returns True if handled."""
        range_header = (self.headers.get("Range") or "").strip()
        if not range_header:
            return False

        path = self.translate_path(self.path)
        if not os.path.isfile(path):
            return False

        try:
            fh = open(path, "rb")
        except OSError:
            return False

        with fh:
            try:
                fs = os.fstat(fh.fileno())
            except OSError:
                return False
            file_size = fs.st_size
            mtime_sec = int(fs.st_mtime)

            # RFC 9110 section 14.2: evaluate conditional GET before Range so
            # matching If-Modified-Since falls through to 304 Not Modified.
            if not self.headers.get("If-None-Match"):
                ims = (self.headers.get("If-Modified-Since") or "").strip()
                if ims:
                    ims_ts = self._parse_http_date_ts(ims)
                    if ims_ts is not None and ims_ts >= mtime_sec:
                        return False

            # RFC 9110 section 13.1.5: evaluate If-Range before honoring Range.
            if_range = (self.headers.get("If-Range") or "").strip()
            if if_range:
                if if_range.startswith(('"', "W/", "w/")):
                    return False
                if_range_ts = self._parse_http_date_ts(if_range)
                if if_range_ts is None or if_range_ts != mtime_sec:
                    return False

            # RFC 9110 section 14.1.2 / 14.2: ignore unsupported, malformed, or
            # multi-range Range headers and fall through to a full 200 response.
            match = _BYTE_RANGE_RE.match(range_header)
            if not match:
                return False

            start_str, end_str = match.group(1), match.group(2)
            if (
                (not start_str and not end_str)
                or len(start_str) > _MAX_RANGE_DIGITS
                or len(end_str) > _MAX_RANGE_DIGITS
            ):
                return False

            try:
                if not start_str:
                    suffix = int(end_str)
                    if suffix <= 0 or file_size == 0:
                        self.send_response(416, "Range Not Satisfiable")
                        self.send_header("Content-Range", f"bytes */{file_size}")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return True
                    start = max(0, file_size - suffix)
                    end = file_size - 1
                else:
                    start = int(start_str)
                    if end_str:
                        end = int(end_str)
                        if end < start:
                            return False
                    else:
                        end = file_size - 1
                    if start >= file_size:
                        self.send_response(416, "Range Not Satisfiable")
                        self.send_header("Content-Range", f"bytes */{file_size}")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return True
                    end = min(end, file_size - 1)
            except ValueError:
                return False

            length = end - start + 1
            ctype = self.guess_type(path)
            self.send_response(206, "Partial Content")
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
            self.send_header("Content-Length", str(length))
            self.send_header("Last-Modified", self.date_time_string(fs.st_mtime))
            self.end_headers()
            fh.seek(start)
            remaining = length
            while remaining > 0:
                chunk = fh.read(min(65536, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)
            return True

    def do_GET(self) -> None:  # noqa: N802
        if not self._validate_request():
            return
        if self._serve_byte_range():
            return
        super().do_GET()

    def do_HEAD(self) -> None:  # noqa: N802
        if not self._validate_request():
            return
        # RFC 9110 section 14.2: Range applies only to GET requests.
        super().do_HEAD()

    def list_directory(self, path: str | object) -> None:  # type: ignore[override]
        self.send_error(403, "Directory listings are disabled")
        return None

    def end_headers(self) -> None:
        if self._is_bundled:
            self.send_header("Access-Control-Allow-Origin", "*")
        else:
            origin = (self.headers.get("Origin") or "").strip()
            if origin and validate_loopback_origin(origin):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header(
            "Access-Control-Expose-Headers",
            "Content-Range, Content-Length, Accept-Ranges",
        )
        self.send_header("Cache-Control", "public, max-age=3600")
        super().end_headers()

    def do_OPTIONS(self) -> None:  # noqa: N802
        if not validate_loopback_host_header(self.headers.get("Host")):
            self.send_error(403, "Forbidden Host header")
            return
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
        requires passing ``allow_custom_dir=True`` explicitly. Allowed static
        asset extensions include ``.json`` and ``.pmtiles`` (for style/manifest
        metadata and local tile archives); hidden dot-segments and paths
        resolving outside ``static_dir`` are rejected with 403.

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
    if not is_loopback_host(host):
        raise ValueError(
            f"Static server only binds to loopback hosts ({sorted(LOOPBACK_HOSTS)}), got {host!r}."
        )
    bind_host = host.strip().strip("[]")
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
            same_host = _server_config is not None and _server_config[1] == bind_host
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
        server_cls = _ThreadingTCPServerV6 if ":" in bind_host else _ThreadingTCPServer
        server = server_cls((bind_host, port), handler)
        bound_port = server.server_address[1]
        thread = threading.Thread(
            target=server.serve_forever,
            name="anymap-ts-static-server",
            daemon=True,
        )
        thread.start()
        _server_instance = server
        host_url = f"[{bind_host}]" if ":" in bind_host else bind_host
        _server_url = f"http://{host_url}:{bound_port}"
        _server_config = (directory, bind_host, bound_port)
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
