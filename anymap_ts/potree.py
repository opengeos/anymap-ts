"""Potree point cloud viewer widget implementation.

Uses potree-core (npm) + Three.js for bundled point cloud rendering.
Supports Potree 1.x (cloud.js) and Potree 2.0 (metadata.json) formats
with Eye Dome Lighting (EDL), multiple color modes, 3D annotations,
clipping boxes, point picking, and an interactive overlay control panel.
"""

from __future__ import annotations

import atexit
import mimetypes
import re
import secrets
import threading
import warnings
from collections.abc import Sequence
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, overload
from urllib.parse import quote, unquote, urlparse
from urllib.request import url2pathname

import traitlets

from .base import MapWidget, _redact_calls, _redact_sensitive_mapping
from .handles import LayerHandle
from .typing import ColormapName

# Path to bundled static assets
STATIC_DIR = Path(__file__).parent / "static"

_REMOTE_URL_RE = re.compile(r"^(?:https?://|blob:|data:|//)", re.IGNORECASE)
_LOCAL_SERVER_URL_RE = re.compile(r"^http://127\.0\.0\.1:\d+/pc/")
_BYTE_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$", re.IGNORECASE)
_STREAM_CHUNK_SIZE = 64 * 1024
_ALLOWED_POTREE_EXTENSIONS = frozenset({".js", ".json", ".bin", ".hrc", ".las", ".laz"})
_VALID_POINT_SIZE_TYPES = frozenset({"fixed", "attenuated", "adaptive"})
_VALID_POINT_SHAPES = frozenset({"square", "circle", "paraboloid"})
_VALID_COLOR_TYPES = frozenset(
    {
        "rgb",
        "rgba",
        "color",
        "depth",
        "height",
        "elevation",
        "intensity",
        "intensity_gradient",
        "lod",
        "level_of_detail",
        "point_index",
        "classification",
        "return_number",
        "source",
        "normal",
        "normals",
        "phong",
        "rgb_height",
        "composite",
    }
)
_VALID_GRADIENTS = frozenset(
    {
        "spectral",
        "viridis",
        "plasma",
        "inferno",
        "rainbow",
        "grayscale",
        "yellow_green",
    }
)
_VALID_CLIP_MODES = frozenset(
    {"disabled", "clip_outside", "clip_inside", "highlight_inside"}
)
_VALID_CLIP_BOX_MODES = frozenset({"include", "exclude"})


def _validate_choice(value: str, allowed: frozenset[str], param: str) -> str:
    if value not in allowed:
        opts = ", ".join(sorted(allowed))
        raise ValueError(f"Invalid {param} {value!r}; expected one of: {opts}")
    return value


class _LocalPotreeServer:
    """Thread-safe localhost HTTP server with Range and CORS support for Potree files.

    Binds strictly to ``127.0.0.1`` on an ephemeral OS-assigned port and only
    serves files inside explicitly registered point cloud directories, guarded
    by per-directory random mount tokens and strict path-traversal checks.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._mounts_by_token: dict[str, Path] = {}
        self._tokens_by_dir: dict[Path, str] = {}
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        with self._lock:
            self._ensure_started_locked()
            assert self._httpd is not None
            return int(self._httpd.server_address[1])

    def _ensure_started_locked(self) -> None:
        if self._httpd is not None:
            return
        server_ref = self

        class _Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:
                # Suppress noisy stdout/stderr logging in Jupyter notebooks.
                return

            def _send_cors_headers(self) -> None:
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Range, Content-Type")
                self.send_header(
                    "Access-Control-Expose-Headers",
                    "Content-Length, Content-Range, Accept-Ranges",
                )

            def _resolve_target(self) -> Path | None:
                parsed = urlparse(self.path)
                raw_path = unquote(parsed.path)
                if "\x00" in raw_path:
                    return None
                parts = [p for p in raw_path.split("/") if p]
                if len(parts) < 3 or parts[0] != "pc":
                    return None
                token = parts[1]
                rel_parts = parts[2:]
                if any(p in (".", "..") for p in rel_parts):
                    return None
                root = server_ref._get_mount(token)
                if root is None:
                    return None
                try:
                    candidate = root.joinpath(*rel_parts).resolve(strict=True)
                except OSError:
                    return None
                if not candidate.is_file():
                    return None
                if candidate.suffix.lower() not in _ALLOWED_POTREE_EXTENSIONS:
                    return None
                try:
                    candidate.relative_to(root)
                except ValueError:
                    return None
                return candidate

            def do_OPTIONS(self) -> None:  # noqa: N802
                self.send_response(HTTPStatus.NO_CONTENT)
                self._send_cors_headers()
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_HEAD(self) -> None:  # noqa: N802
                self._serve_file(send_body=False)

            def do_GET(self) -> None:  # noqa: N802
                self._serve_file(send_body=True)

            def _serve_file(self, send_body: bool) -> None:
                target = self._resolve_target()
                if target is None:
                    self.send_response(HTTPStatus.NOT_FOUND)
                    self._send_cors_headers()
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return

                file_size = target.stat().st_size
                content_type = _guess_potree_mime(target)
                range_header = self.headers.get("Range")

                start = 0
                end = file_size - 1
                status = HTTPStatus.OK

                if range_header:
                    match = _BYTE_RANGE_RE.match(range_header.strip())
                    if not match or (not match.group(1) and not match.group(2)):
                        self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                        self._send_cors_headers()
                        self.send_header("Content-Range", f"bytes */{file_size}")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return

                    start_str, end_str = match.group(1), match.group(2)
                    if start_str == "":
                        suffix_len = int(end_str)
                        if suffix_len <= 0 or file_size == 0:
                            self.send_response(
                                HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE
                            )
                            self._send_cors_headers()
                            self.send_header("Content-Range", f"bytes */{file_size}")
                            self.send_header("Content-Length", "0")
                            self.end_headers()
                            return
                        start = max(0, file_size - suffix_len)
                        end = file_size - 1
                    else:
                        start = int(start_str)
                        end = int(end_str) if end_str != "" else max(file_size - 1, 0)
                        if start >= file_size or end < start:
                            self.send_response(
                                HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE
                            )
                            self._send_cors_headers()
                            self.send_header("Content-Range", f"bytes */{file_size}")
                            self.send_header("Content-Length", "0")
                            self.end_headers()
                            return
                        end = min(end, file_size - 1)
                    status = HTTPStatus.PARTIAL_CONTENT

                content_length = 0 if file_size == 0 else (end - start + 1)

                self.send_response(status)
                self._send_cors_headers()
                self.send_header("Content-Type", content_type)
                self.send_header("Accept-Ranges", "bytes")
                if status == HTTPStatus.PARTIAL_CONTENT:
                    self.send_header(
                        "Content-Range", f"bytes {start}-{end}/{file_size}"
                    )
                self.send_header("Content-Length", str(content_length))
                self.end_headers()

                if not send_body or content_length == 0:
                    return

                try:
                    with target.open("rb") as fh:
                        fh.seek(start)
                        remaining = content_length
                        while remaining > 0:
                            chunk = fh.read(min(_STREAM_CHUNK_SIZE, remaining))
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            remaining -= len(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        httpd.daemon_threads = True
        thread = threading.Thread(
            target=httpd.serve_forever,
            name="anymap-potree-local-server",
            daemon=True,
        )
        thread.start()
        self._httpd = httpd
        self._thread = thread

    def _get_mount(self, token: str) -> Path | None:
        with self._lock:
            return self._mounts_by_token.get(token)

    def mount_file(self, file_path: Path) -> str:
        """Mount ``file_path.parent`` and return a localhost URL for ``file_path``."""
        resolved = file_path.expanduser().resolve(strict=True)
        if not resolved.is_file():
            raise FileNotFoundError(f"Potree metadata file not found: {file_path}")
        root_dir = resolved.parent
        with self._lock:
            self._ensure_started_locked()
            assert self._httpd is not None
            token = self._tokens_by_dir.get(root_dir)
            if token is None:
                token = secrets.token_urlsafe(12)
                self._tokens_by_dir[root_dir] = token
                self._mounts_by_token[token] = root_dir
            port = int(self._httpd.server_address[1])
        encoded_name = quote(resolved.name)
        return f"http://127.0.0.1:{port}/pc/{token}/{encoded_name}"

    def stop(self) -> None:
        """Shut down the local HTTP server and clear registered mounts."""
        with self._lock:
            httpd = self._httpd
            thread = self._thread
            self._httpd = None
            self._thread = None
            self._mounts_by_token.clear()
            self._tokens_by_dir.clear()
        if httpd is not None:
            httpd.shutdown()
            httpd.server_close()
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)


def _guess_potree_mime(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".json":
        return "application/json"
    if suffix == ".js":
        return "application/javascript"
    if suffix in (".bin", ".hrc", ".las", ".laz"):
        return "application/octet-stream"
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


_local_potree_server = _LocalPotreeServer()
atexit.register(_local_potree_server.stop)


def stop_local_potree_server() -> None:
    """Stop the background localhost server used for local Potree point clouds."""
    _local_potree_server.stop()


def _resolve_local_potree_entry(path: Path) -> Path:
    """Resolve a local file or Potree folder to ``metadata.json`` or ``cloud.js``."""
    expanded = path.expanduser()
    if not expanded.exists():
        raise FileNotFoundError(f"Local point cloud path does not exist: {path}")
    if expanded.is_dir():
        for candidate in ("metadata.json", "cloud.js"):
            entry = expanded / candidate
            if entry.is_file():
                return entry
        raise FileNotFoundError(
            f"No Potree metadata.json or cloud.js found in directory: {expanded}"
        )
    if not expanded.is_file():
        raise FileNotFoundError(f"Local point cloud path is not a file: {expanded}")
    return expanded


def _resolve_point_cloud_url(
    url_or_path: str | Path, *, require_local: bool = False
) -> str:
    """Return an HTTP(S) URL for a remote URL or a local Potree path.

    Local paths (``Path`` objects, ``file://`` URLs, existing local files or
    Potree directories, or absolute filesystem paths) are served via a
    localhost Range/CORS-capable HTTP server.
    """
    if isinstance(url_or_path, Path):
        entry = _resolve_local_potree_entry(url_or_path)
        return _local_potree_server.mount_file(entry)

    raw = url_or_path.strip()
    if not raw:
        raise ValueError("Point cloud URL or path cannot be empty.")
    if not require_local and _REMOTE_URL_RE.match(raw):
        return raw

    if raw.lower().startswith("file://"):
        parsed = urlparse(raw)
        local_path = Path(url2pathname(parsed.path))
        entry = _resolve_local_potree_entry(local_path)
        return _local_potree_server.mount_file(entry)

    expanded = Path(raw).expanduser()
    if expanded.exists():
        entry = _resolve_local_potree_entry(expanded)
        return _local_potree_server.mount_file(entry)

    # Explicit local paths that do not exist should fail fast with a clear error.
    is_explicit_local = (
        require_local
        or raw.startswith(("~", "./", "../", ".\\", "..\\"))
        or (
            expanded.is_absolute()
            and not raw.startswith(("/files/", "/static/", "/lab/", "/tree/"))
        )
    )
    if is_explicit_local:
        raise FileNotFoundError(f"Local point cloud path does not exist: {raw}")

    return raw


class PotreeViewer(MapWidget):
    """Interactive point cloud viewer using Potree.

    Potree is a WebGL-based point cloud renderer for large-scale LiDAR
    datasets. This class provides a Python interface for loading and
    visualizing Potree 1.x (``cloud.js``) and Potree 2.0 (``metadata.json``)
    point clouds using potree-core + Three.js (bundled).

    Example:
        >>> from anymap_ts import PotreeViewer
        >>> viewer = PotreeViewer()
        >>> url = "https://potree.github.io/potree/pointclouds/lion_takanawa/cloud.js"
        >>> viewer.load_point_cloud(url)
        >>> viewer
    """

    # ESM module for frontend
    _esm = STATIC_DIR / "potree.js"

    _serialized_traits = (
        "point_clouds",
        "annotations",
        "clip_boxes",
        "clip_mode",
        "camera_position",
        "camera_target",
        "edl_enabled",
        "edl_radius",
        "edl_strength",
        "fov",
        "background",
        "point_budget",
        "point_size",
    )

    @classmethod
    def _cdn_asset_paths(cls) -> tuple[str | None, str | None, str | None]:
        """Use the code-split Potree CDN entry with flat-bundle fallback."""
        js_name, css_name, _ = super()._cdn_asset_paths()
        if js_name != "potree.js":
            return (js_name, css_name, None)
        return ("cdn/potree.js", css_name, "potree.js")

    # Potree-specific traits
    point_budget = traitlets.Int(1000000).tag(sync=True)
    point_size = traitlets.Float(1.0).tag(sync=True)
    fov = traitlets.Float(60.0).tag(sync=True)
    background = traitlets.Unicode("#000000").tag(sync=True)
    show_controls = traitlets.Bool(True).tag(sync=True)

    # EDL (Eye Dome Lighting) settings
    edl_enabled = traitlets.Bool(True).tag(sync=True)
    edl_radius = traitlets.Float(1.4).tag(sync=True)
    edl_strength = traitlets.Float(0.4).tag(sync=True)

    # Point clouds, annotations, and clipping
    point_clouds = traitlets.Dict({}).tag(sync=True)
    annotations = traitlets.Dict({}).tag(sync=True)
    clip_boxes: traitlets.List[Any] = traitlets.List([]).tag(sync=True)
    clip_mode = traitlets.Unicode("disabled").tag(sync=True)

    # Camera (native Potree Z-up coordinates)
    camera_position: traitlets.List[Any] = traitlets.List([0.0, 0.0, 100.0]).tag(
        sync=True
    )
    camera_target: traitlets.List[Any] = traitlets.List([0.0, 0.0, 0.0]).tag(sync=True)

    def __init__(
        self,
        width: str = "100%",
        height: str = "600px",
        point_budget: int = 1000000,
        point_size: float = 1.0,
        fov: float = 60.0,
        background: str = "#000000",
        edl_enabled: bool = True,
        edl_radius: float = 1.4,
        edl_strength: float = 0.4,
        show_controls: bool = True,
        **kwargs,
    ):
        """Initialize a Potree viewer.

        Args:
            width: Widget width as CSS string.
            height: Widget height as CSS string.
            point_budget: Maximum number of points to render.
            point_size: Default point size.
            fov: Field of view in degrees.
            background: Background color (hex string).
            edl_enabled: Enable Eye Dome Lighting.
            edl_radius: Eye Dome Lighting neighborhood radius.
            edl_strength: Eye Dome Lighting shading strength.
            show_controls: Show the built-in toolbar, controls drawer, and HUD.
            **kwargs: Additional widget arguments.
        """
        # Potree uses 3D Z-up coordinates rather than 2D map center/zoom
        super().__init__(
            center=[0, 0],
            zoom=1,
            width=width,
            height=height,
            point_budget=point_budget,
            point_size=point_size,
            fov=fov,
            background=background,
            edl_enabled=edl_enabled,
            edl_radius=edl_radius,
            edl_strength=edl_strength,
            show_controls=show_controls,
            **kwargs,
        )
        self.point_clouds = {}
        self.annotations = {}
        self.clip_boxes = []

    # -------------------------------------------------------------------------
    # Point Cloud Methods
    # -------------------------------------------------------------------------

    def load_point_cloud(
        self,
        url: str | Path,
        name: str | None = None,
        visible: bool = True,
        point_size: float | None = None,
        point_size_type: str = "adaptive",
        shape: str = "circle",
        color: str | None = None,
        point_color_type: str | None = None,
        gradient: str | None = None,
        elevation_range: tuple[float, float] | None = None,
        opacity: float | None = None,
        fit_to_screen: bool = True,
        *,
        colormap: ColormapName | str | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Load a Potree 1.x or 2.0 point cloud from a URL or local path.

        Supports both remote HTTP(S) URLs and local filesystem paths (either a
        Potree directory or a ``cloud.js`` / ``metadata.json`` file). Local
        paths are automatically served over a background localhost HTTP server
        with CORS and HTTP Range support.

        Args:
            url: HTTP(S) URL or local filesystem path to a Potree directory,
                ``cloud.js``, or ``metadata.json`` file.
            name: Point cloud name (auto-generated if omitted).
            visible: Whether point cloud is visible.
            point_size: Point size (overrides viewer default).
            point_size_type: ``'fixed'``, ``'attenuated'``, or ``'adaptive'``.
            shape: Point shape (``'square'``, ``'circle'``, or ``'paraboloid'``).
            color: Solid point color hex string (switches color mode to ``'color'``
                unless ``point_color_type`` is specified).
            point_color_type: Color attribute mode (``'rgb'``, ``'elevation'``,
                ``'intensity'``, ``'intensity_gradient'``, ``'classification'``,
                ``'normal'``, ``'lod'``, ``'color'``, ``'depth'``,
                ``'return_number'``, ``'source'``, ``'composite'``).
            gradient: Legacy alias for ``colormap`` for elevation/intensity modes
                (``'spectral'``, ``'viridis'``, ``'plasma'``, ``'inferno'``,
                ``'rainbow'``, ``'grayscale'``, ``'yellow_green'``).
            elevation_range: Optional ``(min_z, max_z)`` tuple for elevation coloring.
            opacity: Point opacity between 0.0 and 1.0.
            fit_to_screen: Automatically frame the camera on the loaded point cloud.
            colormap: Canonical alias for ``gradient``.
            **kwargs: Additional material options.

        Returns:
            :class:`~anymap_ts.handles.LayerHandle` for the loaded point cloud.
        """
        if colormap is not None and gradient is not None:
            raise ValueError("Pass either 'colormap' or 'gradient', not both")
        resolved_gradient = str(colormap) if colormap is not None else gradient
        if opacity is not None:
            self._validate_opacity(opacity)

        resolved_url = _resolve_point_cloud_url(url)
        if name is None:
            cloud_id = self._next_id("pointcloud", sep="_")
            while cloud_id in self.point_clouds:
                cloud_id = self._next_id("pointcloud", sep="_")
        else:
            cloud_id = name

        material: dict[str, Any] = {
            "size": point_size if point_size is not None else self.point_size,
            "pointSizeType": point_size_type,
            "shape": shape,
            "color": color,
            **kwargs,
        }
        if point_color_type is not None:
            material["pointColorType"] = point_color_type
        if resolved_gradient is not None:
            material["gradient"] = resolved_gradient
        if elevation_range is not None:
            material["elevationRange"] = list(elevation_range)
        if opacity is not None:
            material["opacity"] = opacity

        self.point_clouds = {
            **self.point_clouds,
            cloud_id: {
                "url": resolved_url,
                "name": cloud_id,
                "visible": visible,
                "fit_to_screen": fit_to_screen,
                "material": material,
            },
        }

        self.call_js_method(
            "loadPointCloud",
            url=resolved_url,
            name=cloud_id,
            visible=visible,
            fitToScreen=fit_to_screen,
            material=material,
        )
        return LayerHandle(self, cloud_id, resource_type="point_cloud")

    def load_local_point_cloud(
        self,
        path: str | Path,
        name: str | None = None,
        visible: bool = True,
        point_size: float | None = None,
        point_size_type: str = "adaptive",
        shape: str = "circle",
        color: str | None = None,
        point_color_type: str | None = None,
        gradient: str | None = None,
        elevation_range: tuple[float, float] | None = None,
        opacity: float | None = None,
        fit_to_screen: bool = True,
        *,
        colormap: ColormapName | str | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Load a local Potree 1.x or 2.0 point cloud directory or metadata file.

        Starts a localhost (``127.0.0.1``) HTTP server with CORS and HTTP
        byte-range support so the browser can stream octree nodes directly from
        disk. Note that the metadata file's parent directory is mounted under an
        ephemeral random token (restricted to Potree extensions
        ``.js/.json/.bin/.hrc/.las/.laz``); keep each point cloud in its own
        dedicated folder rather than a shared directory.

        Args:
            path: Local path to a Potree directory (containing ``metadata.json``
                or ``cloud.js``) or directly to ``metadata.json`` / ``cloud.js``.
            name: Point cloud name (defaults to the directory name when omitted).
            visible: Whether point cloud is visible.
            point_size: Point size (overrides viewer default).
            point_size_type: ``'fixed'``, ``'attenuated'``, or ``'adaptive'``.
            shape: Point shape (``'square'``, ``'circle'``, or ``'paraboloid'``).
            color: Solid point color hex string.
            point_color_type: Color attribute mode.
            gradient: Color gradient name (legacy alias for ``colormap``).
            elevation_range: Optional ``(min_z, max_z)`` tuple.
            opacity: Point opacity between 0.0 and 1.0.
            fit_to_screen: Automatically frame the camera on the loaded point cloud.
            colormap: Canonical alias for ``gradient``.
            **kwargs: Additional material options.

        Returns:
            :class:`~anymap_ts.handles.LayerHandle` for the loaded point cloud.
        """
        resolved_url = _resolve_point_cloud_url(path, require_local=True)
        if name is None:
            raw = str(path).strip()
            if raw.lower().startswith("file://"):
                p = Path(url2pathname(urlparse(raw).path)).resolve()
            else:
                p = Path(path).expanduser().resolve()
            candidate_name = p.name if p.is_dir() else p.parent.name
            name = candidate_name or None
        return self.load_point_cloud(
            url=resolved_url,
            name=name,
            visible=visible,
            point_size=point_size,
            point_size_type=point_size_type,
            shape=shape,
            color=color,
            point_color_type=point_color_type,
            gradient=gradient,
            colormap=colormap,
            elevation_range=elevation_range,
            opacity=opacity,
            fit_to_screen=fit_to_screen,
            **kwargs,
        )

    def remove_point_cloud(self, name: str) -> None:
        """Remove a point cloud.

        Args:
            name: Point cloud name to remove.
        """
        cid = str(name)
        if cid in self.point_clouds:
            clouds = dict(self.point_clouds)
            del clouds[cid]
            self.point_clouds = clouds
        self.call_js_method("removePointCloud", name=cid)

    def set_point_cloud_visibility(self, name: str, visible: bool) -> None:
        """Set point cloud visibility.

        Args:
            name: Point cloud name.
            visible: Whether to show the point cloud.
        """
        cid = str(name)
        if cid in self.point_clouds:
            clouds = {
                k: ({**v, "visible": visible} if k == cid else v)
                for k, v in self.point_clouds.items()
            }
            self.point_clouds = clouds
        self.call_js_method("setPointCloudVisibility", name=cid, visible=visible)

    def set_visibility(self, layer_id: str, visible: bool) -> None:
        """Set visibility of a point cloud layer (cross-backend alias)."""
        self.set_point_cloud_visibility(str(layer_id), bool(visible))

    def _remove_clip_box(self, clip_box_id: str) -> None:
        """Remove a single clip box by identifier."""
        lid = str(clip_box_id)
        remaining_boxes = [
            b
            for b in self.clip_boxes
            if not (isinstance(b, dict) and b.get("id") == lid)
        ]
        if len(remaining_boxes) != len(self.clip_boxes):
            if not remaining_boxes:
                self.clear_clip_boxes()
            else:
                self.clip_boxes = remaining_boxes
                self.call_js_method("clearClipBoxes")
                for box in remaining_boxes:
                    self.call_js_method("addClipBox", **box)
                self.call_js_method("setClipMode", mode=self.clip_mode)

    def remove_layer(self, layer_id: str) -> None:
        """Remove a point cloud, annotation, or clip box by identifier."""
        lid = str(layer_id)
        if lid in self.point_clouds:
            self.remove_point_cloud(lid)
            return
        if lid in self.annotations:
            self.remove_annotation(lid)
            return
        self._remove_clip_box(lid)

    def _update_stored_material(
        self, patch: dict[str, Any], name: str | None = None
    ) -> None:
        """Mirror material updates into ``self.point_clouds`` for HTML export."""
        if not self.point_clouds:
            return
        updated: dict[str, Any] = {}
        for k, v in self.point_clouds.items():
            if name is None or k == name:
                mat = {**(v.get("material") or {}), **patch}
                updated[k] = {**v, "material": mat}
            else:
                updated[k] = v
        self.point_clouds = updated

    # -------------------------------------------------------------------------
    # Camera Methods
    # -------------------------------------------------------------------------

    def set_camera_position(
        self,
        x: float,
        y: float,
        z: float,
    ) -> None:
        """Set camera position in Z-up world coordinates.

        Args:
            x: X coordinate.
            y: Y coordinate.
            z: Z coordinate (elevation).
        """
        self.camera_position = [x, y, z]
        self.call_js_method("setCameraPosition", x=x, y=y, z=z)

    def set_camera_target(
        self,
        x: float,
        y: float,
        z: float,
    ) -> None:
        """Set camera target (look-at point) in Z-up world coordinates.

        Args:
            x: X coordinate.
            y: Y coordinate.
            z: Z coordinate (elevation).
        """
        self.camera_target = [x, y, z]
        self.call_js_method("setCameraTarget", x=x, y=y, z=z)

    def set_camera_view(self, preset: str, duration: int = 350) -> None:
        """Move camera to a standard orthographic-style view preset.

        Args:
            preset: One of ``'isometric'``, ``'top'``, ``'bottom'``,
                ``'front'``, ``'back'``, ``'left'``, ``'right'``.
            duration: Animation duration in milliseconds (0 for instant).
        """
        self.call_js_method("setCameraView", preset=preset, duration=duration)

    def fly_to_point_cloud(
        self,
        name: str | None = None,
        duration: int = 350,
    ) -> None:
        """Fly to a point cloud or all loaded point clouds.

        Args:
            name: Point cloud name (None to frame all visible clouds).
            duration: Animation duration in milliseconds (0 for instant).
        """
        self.call_js_method("flyToPointCloud", name=name, duration=duration)

    def reset_camera(self) -> None:
        """Reset camera to frame the active point cloud(s)."""
        self.call_js_method("resetCamera")

    # -------------------------------------------------------------------------
    # Visualization Settings
    # -------------------------------------------------------------------------

    def set_point_budget(self, budget: int) -> None:
        """Set the point budget (max points to render).

        Args:
            budget: Maximum number of points.
        """
        self.point_budget = budget
        self.call_js_method("setPointBudget", budget=budget)

    def set_point_size(self, size: float, name: str | None = None) -> None:
        """Set point size globally or for a specific point cloud.

        Args:
            size: Point size.
            name: Optional point cloud name (None applies to all).
        """
        if name is None:
            self.point_size = size
        self._update_stored_material({"size": size}, name=name)
        kwargs: dict[str, Any] = {"size": size}
        if name is not None:
            kwargs["name"] = name
        self.call_js_method("setPointSize", **kwargs)

    def set_point_size_type(self, size_type: str, name: str | None = None) -> None:
        """Set point size attenuation mode.

        Args:
            size_type: ``'fixed'``, ``'attenuated'``, or ``'adaptive'``.
            name: Optional point cloud name (None applies to all).
        """
        _validate_choice(size_type, _VALID_POINT_SIZE_TYPES, "size_type")
        self._update_stored_material({"pointSizeType": size_type}, name=name)
        kwargs: dict[str, Any] = {"sizeType": size_type}
        if name is not None:
            kwargs["name"] = name
        self.call_js_method("setPointSizeType", **kwargs)

    def set_point_shape(self, shape: str, name: str | None = None) -> None:
        """Set point shape.

        Args:
            shape: ``'square'``, ``'circle'``, or ``'paraboloid'``.
            name: Optional point cloud name (None applies to all).
        """
        _validate_choice(shape, _VALID_POINT_SHAPES, "shape")
        self._update_stored_material({"shape": shape}, name=name)
        kwargs: dict[str, Any] = {"shape": shape}
        if name is not None:
            kwargs["name"] = name
        self.call_js_method("setPointShape", **kwargs)

    def set_point_color_type(self, color_type: str, name: str | None = None) -> None:
        """Set point coloring mode.

        Args:
            color_type: One of ``'rgb'``, ``'elevation'``, ``'intensity'``,
                ``'intensity_gradient'``, ``'classification'``, ``'normal'``,
                ``'lod'``, ``'color'``, ``'depth'``, ``'return_number'``,
                ``'source'``, ``'composite'``.
            name: Optional point cloud name (None applies to all).
        """
        _validate_choice(color_type.lower(), _VALID_COLOR_TYPES, "color_type")
        self._update_stored_material({"pointColorType": color_type}, name=name)
        kwargs: dict[str, Any] = {"colorType": color_type}
        if name is not None:
            kwargs["name"] = name
        self.call_js_method("setPointColorType", **kwargs)

    def set_solid_color(self, color: str, name: str | None = None) -> None:
        """Color points with a uniform hex color.

        Args:
            color: Hex color string (e.g. ``'#ff5500'``).
            name: Optional point cloud name (None applies to all).
        """
        self._update_stored_material(
            {"color": color, "pointColorType": "color"}, name=name
        )
        kwargs: dict[str, Any] = {"color": color}
        if name is not None:
            kwargs["name"] = name
        self.call_js_method("setSolidColor", **kwargs)

    def set_gradient(self, gradient: str, name: str | None = None) -> None:
        """Set color gradient used for elevation or intensity_gradient coloring.

        Args:
            gradient: One of ``'spectral'``, ``'viridis'``, ``'plasma'``,
                ``'inferno'``, ``'rainbow'``, ``'grayscale'``, ``'yellow_green'``.
            name: Optional point cloud name (None applies to all).
        """
        _validate_choice(gradient, _VALID_GRADIENTS, "gradient")
        self._update_stored_material({"gradient": gradient}, name=name)
        kwargs: dict[str, Any] = {"gradient": gradient}
        if name is not None:
            kwargs["name"] = name
        self.call_js_method("setGradient", **kwargs)

    def set_elevation_range(
        self,
        min_height: float,
        max_height: float,
        name: str | None = None,
    ) -> None:
        """Set elevation range used for elevation-based coloring.

        Args:
            min_height: Minimum Z elevation.
            max_height: Maximum Z elevation.
            name: Optional point cloud name (None applies to all).
        """
        self._update_stored_material(
            {"elevationRange": [min_height, max_height]}, name=name
        )
        kwargs: dict[str, Any] = {"min": min_height, "max": max_height}
        if name is not None:
            kwargs["name"] = name
        self.call_js_method("setElevationRange", **kwargs)

    @overload
    def set_opacity(self, layer_id: str, opacity: float) -> None: ...

    @overload
    def set_opacity(self, opacity: float, name: str | None = None) -> None: ...

    def set_opacity(
        self,
        *args: Any,
        layer_id: str | None = None,
        opacity: float | None = None,
        name: str | None = None,
    ) -> None:
        """Set point cloud opacity.

        Accepts both the cross-backend ``set_opacity(layer_id, opacity)``
        calling convention (positional or keyword, as used by
        :class:`LayerHandle` and ``ai_control``) and the legacy
        ``set_opacity(opacity, name=None)`` form.
        """
        if len(args) > 2:
            raise TypeError(
                f"set_opacity() takes at most 2 positional arguments ({len(args)} given)"
            )
        if layer_id is not None and name is not None:
            raise TypeError(
                "set_opacity() cannot accept both 'layer_id' and 'name' keyword arguments"
            )

        target_name: str | None = layer_id if layer_id is not None else name
        opacity_arg: Any = opacity

        if len(args) == 2:
            if target_name is not None or opacity_arg is not None:
                raise TypeError(
                    "set_opacity() got multiple values for layer or opacity argument"
                )
            first, second = args
            if isinstance(first, str):
                target_name = first
                opacity_arg = second
            else:
                opacity_arg = first
                target_name = str(second) if second is not None else None
        elif len(args) == 1:
            first = args[0]
            if isinstance(first, str):
                if target_name is not None:
                    raise TypeError(
                        "set_opacity() got multiple values for layer argument"
                    )
                target_name = first
            else:
                if opacity_arg is not None:
                    raise TypeError(
                        "set_opacity() got multiple values for argument 'opacity'"
                    )
                opacity_arg = first

        if opacity_arg is None or isinstance(opacity_arg, (bool, str)):
            raise TypeError("set_opacity() requires a numeric opacity value")

        opacity_val = float(opacity_arg)
        self._update_stored_material({"opacity": opacity_val}, name=target_name)
        kwargs: dict[str, Any] = {"opacity": opacity_val}
        if target_name is not None:
            kwargs["name"] = target_name
        self.call_js_method("setOpacity", **kwargs)

    def set_fov(self, fov: float) -> None:
        """Set field of view.

        Args:
            fov: Field of view in degrees.
        """
        self.fov = fov
        self.call_js_method("setFOV", fov=fov)

    def set_background(self, color: str) -> None:
        """Set background color.

        Args:
            color: Background color (hex string).
        """
        self.background = color
        self.call_js_method("setBackground", color=color)

    def set_edl(
        self,
        enabled: bool = True,
        radius: float = 1.4,
        strength: float = 0.4,
    ) -> None:
        """Configure Eye Dome Lighting.

        Args:
            enabled: Whether to enable EDL.
            radius: EDL radius.
            strength: EDL strength.
        """
        self.edl_enabled = enabled
        self.edl_radius = radius
        self.edl_strength = strength
        self.call_js_method(
            "setEDL",
            enabled=enabled,
            radius=radius,
            strength=strength,
        )

    def set_controls_visible(self, visible: bool) -> None:
        """Show or hide the built-in overlay toolbar, controls drawer, and HUD.

        Args:
            visible: Whether controls should be visible.
        """
        self.show_controls = visible
        self.call_js_method("setControlsVisible", visible=visible)

    # -------------------------------------------------------------------------
    # Annotations
    # -------------------------------------------------------------------------

    def add_annotation(
        self,
        position: Sequence[float],
        title: str,
        description: str = "",
        camera_position: Sequence[float] | None = None,
        camera_target: Sequence[float] | None = None,
        annotation_id: str | None = None,
        *,
        name: str | None = None,
    ) -> LayerHandle:
        """Add a 3D annotation marker in world coordinates.

        Args:
            position: ``(x, y, z)`` position in point cloud coordinates.
            title: Marker label.
            description: Optional popup description shown on click.
            camera_position: Optional ``(x, y, z)`` camera position to fly to on click.
            camera_target: Optional ``(x, y, z)`` camera target to look at on click.
            annotation_id: Optional unique identifier (legacy alias for ``name``).
            name: Optional canonical identifier (auto-generated if omitted).

        Returns:
            :class:`~anymap_ts.handles.LayerHandle` for the annotation.
        """
        if name is not None and annotation_id is not None:
            raise ValueError("Pass either 'name' or 'annotation_id', not both")
        explicit_id = name or annotation_id
        if explicit_id is None:
            ann_id = self._next_id("annotation", sep="_")
            while ann_id in self.annotations:
                ann_id = self._next_id("annotation", sep="_")
        else:
            ann_id = explicit_id
        entry: dict[str, Any] = {
            "id": ann_id,
            "position": [float(position[0]), float(position[1]), float(position[2])],
            "title": title,
            "description": description,
        }
        if camera_position is not None:
            entry["cameraPosition"] = [
                float(camera_position[0]),
                float(camera_position[1]),
                float(camera_position[2]),
            ]
        if camera_target is not None:
            entry["cameraTarget"] = [
                float(camera_target[0]),
                float(camera_target[1]),
                float(camera_target[2]),
            ]

        self.annotations = {**self.annotations, ann_id: entry}
        self.call_js_method("addAnnotation", **entry)
        return LayerHandle(self, ann_id, resource_type="annotation")

    def remove_annotation(self, annotation_id: str) -> None:
        """Remove a 3D annotation by identifier.

        Args:
            annotation_id: Annotation ID returned by :meth:`add_annotation`.
        """
        aid = str(annotation_id)
        if aid in self.annotations:
            anns = dict(self.annotations)
            del anns[aid]
            self.annotations = anns
        self.call_js_method("removeAnnotation", id=aid)

    def clear_annotations(self) -> None:
        """Remove all 3D annotations."""
        self.annotations = {}
        self.call_js_method("clearAnnotations")

    # -------------------------------------------------------------------------
    # Clip Boxes
    # -------------------------------------------------------------------------

    def add_clip_box(
        self,
        center: Sequence[float],
        size: Sequence[float],
        mode: str | None = None,
        box_id: str | None = None,
        *,
        name: str | None = None,
    ) -> LayerHandle:
        """Add a 3D clipping box volume.

        Args:
            center: ``(x, y, z)`` center of the box in world coordinates.
            size: ``(width, depth, height)`` dimensions of the box.
            mode: Optional per-box mode (``'include'`` or ``'exclude'``). When
                omitted, inherits the global :meth:`set_clip_mode`.
            box_id: Optional identifier for replacing/tracking the box (legacy alias for ``name``).
            name: Optional canonical identifier for the clip box.

        Returns:
            :class:`~anymap_ts.handles.LayerHandle` for the clip box.
        """
        if name is not None and box_id is not None:
            raise ValueError("Pass either 'name' or 'box_id', not both")
        explicit_id = name or box_id
        existing_ids = {b.get("id") for b in self.clip_boxes}
        if explicit_id is None:
            cid = self._next_id("clipbox", sep="_")
            while cid in existing_ids:
                cid = self._next_id("clipbox", sep="_")
        else:
            cid = explicit_id
        entry: dict[str, Any] = {
            "id": cid,
            "center": [float(center[0]), float(center[1]), float(center[2])],
            "size": [float(size[0]), float(size[1]), float(size[2])],
        }
        if mode is not None:
            _validate_choice(mode, _VALID_CLIP_BOX_MODES, "mode")
            entry["mode"] = mode

        existing = [b for b in self.clip_boxes if b.get("id") != cid]
        self.clip_boxes = existing + [entry]
        if self.clip_mode == "disabled":
            self.clip_mode = "clip_outside"
        self.call_js_method("addClipBox", **entry)
        return LayerHandle(self, cid, resource_type="clip_box")

    def set_clip_mode(self, mode: str) -> None:
        """Set the global clipping mode for clip boxes.

        Args:
            mode: One of ``'disabled'``, ``'clip_outside'``, ``'clip_inside'``,
                or ``'highlight_inside'``.
        """
        _validate_choice(mode, _VALID_CLIP_MODES, "clip_mode")
        self.clip_mode = mode
        self.call_js_method("setClipMode", mode=mode)

    def clear_clip_boxes(self) -> None:
        """Remove all clipping boxes and disable clipping."""
        self.clip_boxes = []
        self.clip_mode = "disabled"
        self.call_js_method("clearClipBoxes")

    # -------------------------------------------------------------------------
    # HTML Export
    # -------------------------------------------------------------------------

    def _generate_html_template(self) -> str:
        """Generate standalone HTML for Potree viewer using the built bundle.

        Note:
            Point clouds loaded from local filesystem paths reference an
            ephemeral localhost server that only runs while the Python process
            is alive. A ``UserWarning`` is emitted when exporting such clouds.
        """
        local_clouds = [
            name
            for name, cfg in self.point_clouds.items()
            if _LOCAL_SERVER_URL_RE.match(str(cfg.get("url", "")))
        ]
        if local_clouds:
            warnings.warn(
                "Exported HTML references ephemeral localhost URLs for local "
                f"point cloud(s) {local_clouds}; they will stop loading once "
                "this Python process exits. Host the Potree files on an HTTP "
                "server for permanent standalone HTML exports.",
                UserWarning,
                stacklevel=3,
            )
        state = {
            "point_budget": self.point_budget,
            "point_size": self.point_size,
            "fov": self.fov,
            "background": self.background,
            "show_controls": self.show_controls,
            "edl_enabled": self.edl_enabled,
            "edl_radius": self.edl_radius,
            "edl_strength": self.edl_strength,
            "point_clouds": _redact_sensitive_mapping(dict(self.point_clouds)),
            "annotations": _redact_sensitive_mapping(dict(self.annotations)),
            "clip_boxes": self.clip_boxes,
            "clip_mode": self.clip_mode,
            "camera_position": self.camera_position,
            "camera_target": self.camera_target,
            "width": self.width,
            "height": self.height,
            "js_calls": _redact_calls(self._get_export_js_calls()),
        }
        return self._generate_bundle_html(state)
