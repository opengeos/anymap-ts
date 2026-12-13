"""Programmatic static cartographic image and PDF export for anymap-ts."""

from __future__ import annotations

import asyncio
import html as html_lib
import ipaddress
import math
import re
import shutil
import subprocess
import tempfile
import threading
import urllib.parse
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, TypeVar

from ._http_security import _is_public_ip, validate_public_http_url

if TYPE_CHECKING:
    from .base import MapWidget

_T = TypeVar("_T")

_MIN_VIEWPORT_DIM = 16
_MAX_VIEWPORT_DIM = 8192
_DEFAULT_CHROMIUM_ARGS: tuple[str, ...] = (
    "--use-gl=angle",
    "--use-angle=swiftshader",
    "--enable-webgl",
)
_BLOCK_WS_INIT_SCRIPT = (
    "Object.defineProperty(window, 'WebSocket', {"
    "value: function BlockedWebSocket() {"
    "throw new Error('WebSocket connections are blocked in private-network-protected renders');"
    "},"
    "writable: false, configurable: false});"
)


_SAFE_CSS_COLOR_RE = re.compile(
    r"^(?:#[0-9a-fA-F]{3,8}|rgba?\([\d\s.,%/+-]+\)|hsla?\([\d\s.,%degturnrad/+-]+\)|[a-zA-Z]+)$"
)


def _safe_css_color(value: object, fallback: str = "#3388ff") -> str:
    s = str(value or "").strip()
    if _SAFE_CSS_COLOR_RE.match(s):
        return s
    return fallback


def build_cartographic_html(
    map_html: str,
    title: str | None = None,
    subtitle: str | None = None,
    legend_items: list[dict[str, str]] | None = None,
    legend_title: str | None = None,
    north_arrow: bool = False,
    scale_bar: bool = False,
    attribution: str | None = None,
) -> str:
    """Wrap standalone map HTML with publication-ready cartographic layout overlays."""
    overlays: list[str] = []

    if title or subtitle:
        t_html = (
            f'<div style="font-size:20px;font-weight:700;color:#0f172a;">{html_lib.escape(title)}</div>'
            if title
            else ""
        )
        s_html = (
            f'<div style="font-size:13px;color:#475569;margin-top:2px;">{html_lib.escape(subtitle)}</div>'
            if subtitle
            else ""
        )
        overlays.append(
            f'<div class="anymap-print-title" style="position:fixed;top:16px;left:16px;z-index:9999;'
            f"background:rgba(255,255,255,0.94);padding:10px 16px;border-radius:8px;"
            f'box-shadow:0 2px 10px rgba(0,0,0,0.18);font-family:system-ui,sans-serif;">'
            f"{t_html}{s_html}</div>"
        )

    if north_arrow:
        overlays.append(
            '<div class="anymap-print-north" style="position:fixed;top:16px;right:16px;z-index:9999;'
            "background:rgba(255,255,255,0.92);width:44px;height:44px;border-radius:50%;"
            'display:flex;align-items:center;justify-content:center;box-shadow:0 2px 8px rgba(0,0,0,0.18);">'
            '<svg width="26" height="26" viewBox="0 0 24 24" aria-label="North">'
            '<polygon points="12,2 17,20 12,16 7,20" fill="#0f172a"/>'
            '<text x="12" y="13" text-anchor="middle" font-size="6" fill="#fff" font-weight="bold">N</text>'
            "</svg></div>"
        )

    if legend_items:
        rows = []
        for item in legend_items:
            col = _safe_css_color(item.get("color", "#3388ff"))
            lbl = html_lib.escape(str(item.get("label", "")))
            rows.append(
                f'<div style="display:flex;align-items:center;gap:8px;margin:3px 0;">'
                f'<span style="width:16px;height:12px;background:{col};display:inline-block;'
                f'border:1px solid rgba(0,0,0,0.2);border-radius:2px;"></span>'
                f"<span>{lbl}</span></div>"
            )
        lt = (
            f'<div style="font-weight:700;margin-bottom:6px;color:#0f172a;">{html_lib.escape(legend_title)}</div>'
            if legend_title
            else ""
        )
        overlays.append(
            f'<div class="anymap-print-legend" style="position:fixed;bottom:24px;right:16px;z-index:9999;'
            f"background:rgba(255,255,255,0.94);padding:10px 14px;border-radius:8px;font-size:12px;"
            f'color:#1e293b;box-shadow:0 2px 10px rgba(0,0,0,0.18);font-family:system-ui,sans-serif;">'
            f'{lt}{"".join(rows)}</div>'
        )

    if scale_bar:
        overlays.append(
            '<div class="anymap-print-scale" style="position:fixed;bottom:24px;left:16px;z-index:9999;'
            "background:rgba(255,255,255,0.92);padding:5px 10px;border-radius:4px;font-size:11px;"
            'color:#0f172a;font-family:system-ui,sans-serif;box-shadow:0 1px 6px rgba(0,0,0,0.15);">'
            '<div style="width:100px;height:6px;border:1.5px solid #0f172a;border-top:0;margin-bottom:2px;"></div>'
            "<span>Scale</span></div>"
        )

    if attribution:
        overlays.append(
            f'<div class="anymap-print-attr" style="position:fixed;bottom:4px;left:50%;'
            f"transform:translateX(-50%);z-index:9999;background:rgba(255,255,255,0.85);"
            f'padding:2px 8px;border-radius:4px;font-size:10px;color:#475569;font-family:system-ui,sans-serif;">'
            f"{html_lib.escape(attribution)}</div>"
        )

    if not overlays:
        return map_html

    injection = "\n" + "\n".join(overlays) + "\n</body>"
    if "</body>" in map_html:
        before, after = map_html.rsplit("</body>", 1)
        return f"{before}{injection}{after}"
    return map_html + "\n".join(overlays)


def _validate_positive_dimensions(width: int, height: int) -> tuple[int, int]:
    """Validate that width and height are positive non-boolean integers."""
    if isinstance(width, bool) or isinstance(height, bool):
        raise ValueError("width and height must be positive integers")
    w = int(width)
    h = int(height)
    if w <= 0 or h <= 0:
        raise ValueError(
            f"width and height must be positive integers, got ({width}, {height})"
        )
    return w, h


def _validate_viewport_dimensions(
    width: int,
    height: int,
    *,
    min_size: int = _MIN_VIEWPORT_DIM,
    max_size: int = _MAX_VIEWPORT_DIM,
) -> tuple[int, int]:
    """Validate and clamp headless browser viewport dimensions."""
    w, h = _validate_positive_dimensions(width, height)
    clamped_w = max(min_size, min(max_size, w))
    clamped_h = max(min_size, min(max_size, h))
    return clamped_w, clamped_h


def _is_non_public_ip(addr: str) -> bool:
    """Return True if an IP address string is loopback, private, shared (CGNAT), or non-public."""
    try:
        ip = ipaddress.ip_address(addr.split("%", 1)[0])
    except ValueError:
        return False
    return not _is_public_ip(ip)


def _is_blocked_private_network_url(
    url: str,
    *,
    allowed_file_uri: str | None = None,
    host_cache: dict[str, bool] | None = None,
) -> bool:
    """Return True if a browser request URL targets a disallowed scheme or non-public host.

    Permits ``data:``, ``blob:``, and ``about:blank`` URLs, permits ``file:``
    ONLY when it matches ``allowed_file_uri`` (the top-level temp HTML document),
    and validates ``http(s)`` / ``ws(s)`` targets against
    :func:`anymap_ts._http_security.validate_public_http_url` (which blocks
    loopback, RFC-1918, CGNAT ``100.64.0.0/10`` including Alibaba Cloud metadata
    ``100.100.100.200``, link-local, metadata hostnames, and DNS resolution
    failures).

    Known limitations of Playwright route filtering: Chromium resolves hostnames
    independently when opening sockets after ``route.continue_()`` (DNS-rebinding
    TOCTOU window) and does not invoke ``route`` handlers again for server-side
    HTTP redirect hops.
    """
    raw = str(url or "").strip()
    if not raw:
        return True
    try:
        parsed = urllib.parse.urlsplit(raw)
        _ = parsed.port
    except ValueError:
        return True
    scheme = (parsed.scheme or "").lower()
    if scheme in {"data", "blob"}:
        return False
    if scheme == "about":
        return raw.lower() != "about:blank"
    if scheme == "file":
        if not allowed_file_uri:
            return True
        base_uri = raw.split("#", 1)[0].split("?", 1)[0]
        return base_uri != allowed_file_uri
    if scheme not in {"http", "https", "ws", "wss"}:
        return True

    host = (parsed.hostname or "").strip().lower()
    if not host:
        return True
    if host_cache is not None:
        cached = host_cache.get(host)
        if cached is not None:
            return cached

    check_url = raw
    if scheme == "ws":
        check_url = "http" + raw[2:]
    elif scheme == "wss":
        check_url = "https" + raw[3:]

    try:
        validate_public_http_url(check_url, require_dns=True)
        blocked = False
    except ValueError:
        blocked = True

    if host_cache is not None:
        host_cache[host] = blocked
    return blocked


def _has_running_asyncio_loop() -> bool:
    """Return True if the current thread has a running asyncio event loop."""
    try:
        asyncio.get_running_loop()
        return True
    except RuntimeError:
        return False


@dataclass
class _WorkerState:
    """Per-executor Playwright state so a closed worker can never touch a reopened one."""

    executor: ThreadPoolExecutor
    pw_cm: Any = None
    pw: Any = None
    browser: Any = None
    worker_thread_id: int | None = None


class HeadlessRenderer:
    """Thread-safe Playwright Chromium pool reusing one browser across captures.

    Safe to use inside running asyncio event loops (such as Jupyter notebooks)
    and across multiple threads because all Playwright sync API calls execute
    serially on a dedicated background worker thread that owns the Chromium
    instance for the lifetime of the context manager.

    Args:
        block_private_network: When ``True``, installs Playwright route filters
            that block remote HTTP(S)/WS requests targeting loopback, private,
            CGNAT (``100.64.0.0/10``), link-local, or internal metadata
            addresses, and restricts ``file://`` exclusively to the temporary
            top-level HTML document being rendered.
        launch_args: Optional Chromium CLI arguments (defaults to WebGL SwiftShader
            flags suitable for headless map rendering).
        timeout_ms: Navigation timeout in milliseconds (default 60000).
        network_idle_timeout_ms: Best-effort network idle wait timeout in ms.
        task_timeout_s: Maximum wall-clock seconds to wait for a single render
            task on the worker thread before detaching and raising ``TimeoutError``.
        max_device_scale_factor: Optional upper bound on ``device_scale_factor``;
            when exceeded, raises ``ValueError`` instead of silently clamping.
    """

    def __init__(
        self,
        *,
        block_private_network: bool = False,
        launch_args: Sequence[str] | None = None,
        timeout_ms: int = 60000,
        network_idle_timeout_ms: int = 10000,
        task_timeout_s: float | None = None,
        max_device_scale_factor: float | None = None,
    ) -> None:
        self.block_private_network = bool(block_private_network)
        self.launch_args = tuple(
            launch_args if launch_args is not None else _DEFAULT_CHROMIUM_ARGS
        )
        self.timeout_ms = max(1000, int(timeout_ms))
        self.network_idle_timeout_ms = max(0, int(network_idle_timeout_ms))
        self.task_timeout_s = (
            max(1.0, float(task_timeout_s))
            if task_timeout_s is not None
            else max(30.0, self.timeout_ms / 1000.0 + 30.0)
        )
        self.max_device_scale_factor = (
            float(max_device_scale_factor)
            if max_device_scale_factor is not None
            else None
        )

        self._lock = threading.RLock()
        self._state: _WorkerState | None = None
        self._closed = False
        self._closing = False

    def _new_worker_state(self) -> _WorkerState:
        return _WorkerState(
            executor=ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="anymap-playwright"
            )
        )

    def __enter__(self) -> HeadlessRenderer:
        with self._lock:
            if self._closing:
                raise RuntimeError("HeadlessRenderer is currently closing")
            self._closed = False
            if self._state is None:
                self._state = self._new_worker_state()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def _run_on_worker(
        self,
        fn: Callable[[_WorkerState, threading.Event, threading.Lock], _T],
    ) -> _T:
        """Execute ``fn`` serially on this renderer's dedicated worker thread."""
        cancelled = threading.Event()
        publish_lock = threading.Lock()
        with self._lock:
            if self._closing:
                raise RuntimeError("HeadlessRenderer is currently closing")
            if self._closed:
                raise RuntimeError("HeadlessRenderer has already been closed")
            if self._state is None:
                self._state = self._new_worker_state()
            state = self._state
            future = state.executor.submit(fn, state, cancelled, publish_lock)
        try:
            return future.result(timeout=self.task_timeout_s)
        except FuturesTimeoutError as exc:
            with publish_lock:
                cancelled.set()
            with self._lock:
                if self._state is state:
                    self._state = None

            def _cleanup_after_timeout(_done_fut: Any) -> None:
                try:
                    teardown_fut = state.executor.submit(
                        self._teardown_state_on_worker, state
                    )
                    teardown_fut.add_done_callback(
                        lambda _f: state.executor.shutdown(wait=False)
                    )
                except Exception:
                    state.executor.shutdown(wait=False)

            future.add_done_callback(_cleanup_after_timeout)
            raise TimeoutError(
                f"HeadlessRenderer task timed out after {self.task_timeout_s:.1f}s"
            ) from exc

    @staticmethod
    def _teardown_state_on_worker(state: _WorkerState) -> None:
        """Close browser and Playwright driver bound to ``state`` on its worker thread."""
        browser = state.browser
        pw = state.pw
        state.browser = None
        state.pw = None
        state.pw_cm = None
        if browser is not None:
            try:
                browser.close()
            except Exception:
                pass
        if pw is not None:
            try:
                pw.stop()
            except Exception:
                pass

    def _ensure_browser_on_worker(self, state: _WorkerState) -> Any:
        """Start Playwright and launch Chromium once on ``state``'s worker thread.

        Detects a crashed or disconnected browser via ``is_connected()`` and
        relaunches cleanly when necessary.
        """
        state.worker_thread_id = threading.get_ident()
        if state.browser is not None:
            is_conn = getattr(state.browser, "is_connected", None)
            if not callable(is_conn) or is_conn():
                return state.browser
            self._teardown_state_on_worker(state)

        from playwright.sync_api import sync_playwright

        pw_cm = sync_playwright()
        pw = pw_cm.start()
        try:
            browser = pw.chromium.launch(
                headless=True,
                args=list(self.launch_args),
            )
        except Exception:
            try:
                pw.stop()
            except Exception:
                pass
            raise
        state.pw_cm = pw_cm
        state.pw = pw
        state.browser = browser
        return browser

    def _install_route_filter(self, context: Any, allowed_file_uri: str | None) -> None:
        """Install private-network blocking route filters when configured.

        When loaded via ``page.set_content()`` (the default for protected
        renders), the document runs on an opaque ``about:blank`` origin so
        Chromium's own security boundary blocks all ``file://`` subresources
        and ``allowed_file_uri`` is ``None``. When falling back to ``page.goto()``,
        ``file://`` is restricted exclusively to ``allowed_file_uri``. HTTP(S)
        requests are filtered via ``context.route()``, and WebSocket connections
        are filtered via ``context.route_web_socket()`` (Playwright 1.48+) or a
        fail-closed init script fallback on older Playwright versions.

        Known limitation: Playwright's ``route.continue_()`` lets Chromium
        resolve DNS and follow server-side HTTP redirects independently, so a
        DNS-rebinding TOCTOU window and redirect-hop bypass remain unless an
        egress proxy or OS firewall enforces IP policy.
        """
        if not self.block_private_network:
            return

        host_cache: dict[str, bool] = {}

        def _handle_route(route: Any) -> None:
            url = getattr(getattr(route, "request", None), "url", "")
            if _is_blocked_private_network_url(
                str(url),
                allowed_file_uri=allowed_file_uri,
                host_cache=host_cache,
            ):
                route.abort("blockedbyclient")
            else:
                route.continue_()

        context.route("**/*", _handle_route)

        route_ws = getattr(context, "route_web_socket", None)
        if callable(route_ws):

            def _handle_ws(ws: Any) -> None:
                ws_url = str(getattr(ws, "url", "") or "")
                if _is_blocked_private_network_url(
                    ws_url, allowed_file_uri=None, host_cache=host_cache
                ):
                    ws.close()
                else:
                    ws.connect_to_server()

            route_ws("**/*", _handle_ws)
        else:
            add_init_script = getattr(context, "add_init_script", None)
            if callable(add_init_script):
                add_init_script(_BLOCK_WS_INIT_SCRIPT)

    @staticmethod
    def _prepare_html_path(html_or_path: str | Path, tmpdir: str) -> Path:
        """Accept either raw HTML text or an existing file path."""
        if isinstance(html_or_path, Path):
            return html_or_path
        text = str(html_or_path)
        if "<" not in text and "\n" not in text:
            candidate = Path(text)
            if candidate.exists() and candidate.is_file():
                return candidate
        html_path = Path(tmpdir) / "render.html"
        html_path.write_text(text, encoding="utf-8")
        return html_path

    def _validate_scale(self, device_scale_factor: float) -> float:
        """Validate ``device_scale_factor`` without silently clamping requested DPI."""
        if isinstance(device_scale_factor, bool):
            raise ValueError("device_scale_factor must be a positive number")
        scale = float(device_scale_factor)
        if not math.isfinite(scale) or scale <= 0.0:
            raise ValueError(
                f"device_scale_factor must be a positive finite number, got {device_scale_factor!r}"
            )
        if (
            self.max_device_scale_factor is not None
            and scale > self.max_device_scale_factor
        ):
            raise ValueError(
                f"Requested device_scale_factor {scale} exceeds configured limit "
                f"{self.max_device_scale_factor}"
            )
        return scale

    def _open_page_and_load(
        self,
        state: _WorkerState,
        html_path: Path,
        width: int,
        height: int,
        device_scale_factor: float,
        wait_ms: int,
    ) -> tuple[Any, Any]:
        """Create an isolated browser context + page, apply route guard, and load HTML."""
        browser = self._ensure_browser_on_worker(state)
        scale = self._validate_scale(device_scale_factor)
        allowed_uri = html_path.resolve().as_uri()
        try:
            context = browser.new_context(
                viewport={"width": width, "height": height},
                device_scale_factor=scale,
            )
        except Exception:
            is_conn = getattr(browser, "is_connected", None)
            if callable(is_conn) and not is_conn():
                self._teardown_state_on_worker(state)
            raise
        try:
            page = context.new_page()
            set_content = getattr(page, "set_content", None)
            if self.block_private_network and callable(set_content):
                # Load HTML on an opaque about:blank origin so Chromium itself
                # blocks all file:// subresource loads regardless of route hooks.
                self._install_route_filter(context, None)
                html_text = html_path.read_text(encoding="utf-8")
                set_content(
                    html_text,
                    wait_until="load",
                    timeout=self.timeout_ms,
                )
            else:
                self._install_route_filter(context, allowed_uri)
                page.goto(
                    allowed_uri,
                    wait_until="load",
                    timeout=self.timeout_ms,
                )
            if self.network_idle_timeout_ms > 0:
                try:
                    page.wait_for_load_state(
                        "networkidle", timeout=self.network_idle_timeout_ms
                    )
                except Exception:
                    pass
            if wait_ms > 0:
                page.wait_for_timeout(int(wait_ms))
            return context, page
        except Exception:
            try:
                context.close()
            except Exception:
                pass
            is_conn = getattr(browser, "is_connected", None)
            if callable(is_conn) and not is_conn():
                self._teardown_state_on_worker(state)
            raise

    def render_image(
        self,
        html_or_path: str | Path,
        output_path: str | Path,
        *,
        width: int = 1280,
        height: int = 720,
        device_scale_factor: float = 1.0,
        wait_ms: int = 1000,
        image_type: str | None = None,
        clamp_viewport: bool = True,
    ) -> Path:
        """Render standalone HTML (or an HTML file path) to a PNG/JPEG image."""
        w, h = (
            _validate_viewport_dimensions(width, height)
            if clamp_viewport
            else _validate_positive_dimensions(width, height)
        )
        scale = self._validate_scale(device_scale_factor)
        wait = max(0, int(wait_ms))
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        raw_type = (
            image_type.lower()
            if image_type
            else ("jpeg" if out.suffix.lower() in {".jpg", ".jpeg"} else "png")
        )
        if raw_type == "jpg":
            raw_type = "jpeg"
        if raw_type not in {"png", "jpeg"}:
            raise ValueError(
                f"Unsupported image_type {image_type!r}; expected 'png' or 'jpeg'."
            )
        resolved_type: Literal["jpeg", "png"] = "jpeg" if raw_type == "jpeg" else "png"

        def _task(
            state: _WorkerState,
            cancelled: threading.Event,
            publish_lock: threading.Lock,
        ) -> Path:
            with tempfile.TemporaryDirectory(prefix="anymap_render_") as tmpdir:
                html_path = self._prepare_html_path(html_or_path, tmpdir)
                staged_out = Path(tmpdir) / f"staged.{resolved_type}"
                context, page = self._open_page_and_load(
                    state, html_path, w, h, scale, wait
                )
                try:
                    page.screenshot(
                        path=str(staged_out), type=resolved_type, full_page=False
                    )
                finally:
                    context.close()
                with publish_lock:
                    if not cancelled.is_set() and staged_out.exists():
                        shutil.copyfile(staged_out, out)
            return out

        return self._run_on_worker(_task)

    def render_pdf(
        self,
        html_or_path: str | Path,
        output_path: str | Path,
        *,
        width: int = 1280,
        height: int = 720,
        device_scale_factor: float = 1.0,
        wait_ms: int = 1000,
    ) -> Path:
        """Render standalone HTML (or an HTML file path) to a PDF document."""
        paper_w, paper_h = _validate_positive_dimensions(width, height)
        vp_w, vp_h = _validate_viewport_dimensions(paper_w, paper_h)
        scale = self._validate_scale(device_scale_factor)
        wait = max(0, int(wait_ms))
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)

        def _task(
            state: _WorkerState,
            cancelled: threading.Event,
            publish_lock: threading.Lock,
        ) -> Path:
            with tempfile.TemporaryDirectory(prefix="anymap_render_") as tmpdir:
                html_path = self._prepare_html_path(html_or_path, tmpdir)
                staged_out = Path(tmpdir) / "staged.pdf"
                context, page = self._open_page_and_load(
                    state, html_path, vp_w, vp_h, scale, wait
                )
                try:
                    page.pdf(
                        path=str(staged_out),
                        width=f"{paper_w}px",
                        height=f"{paper_h}px",
                        print_background=True,
                    )
                finally:
                    context.close()
                with publish_lock:
                    if not cancelled.is_set() and staged_out.exists():
                        shutil.copyfile(staged_out, out)
            return out

        return self._run_on_worker(_task)

    def render_svg(
        self,
        html_or_path: str | Path,
        *,
        width: int = 1280,
        height: int = 720,
        wait_ms: int = 500,
        selector: str = "svg",
    ) -> str:
        """Render standalone HTML and return the outerHTML of the first matching SVG."""
        w, h = _validate_viewport_dimensions(width, height)
        wait = max(0, int(wait_ms))

        def _task(
            state: _WorkerState,
            _cancelled: threading.Event,
            _publish_lock: threading.Lock,
        ) -> str:
            with tempfile.TemporaryDirectory(prefix="anymap_render_") as tmpdir:
                html_path = self._prepare_html_path(html_or_path, tmpdir)
                context, page = self._open_page_and_load(
                    state, html_path, w, h, 1.0, wait
                )
                try:
                    page.wait_for_selector(selector, timeout=15000)
                    svg_html = page.locator(selector).first.evaluate(
                        "el => el.outerHTML"
                    )
                    return str(svg_html or "")
                finally:
                    context.close()

        return self._run_on_worker(_task)

    def close(self, *, timeout: float = 30.0) -> None:
        """Close the shared Chromium browser and shut down the worker thread.

        Bounds both cleanup and executor shutdown by ``timeout`` seconds while
        keeping teardown queued if a task is still active so browser cleanup
        still runs once the active task finishes.
        """
        with self._lock:
            if self._closed and self._state is None:
                return
            self._closed = True
            self._closing = True
            state = self._state
            self._state = None

        try:
            if state is not None:
                completed = False
                try:
                    state.executor.submit(self._teardown_state_on_worker, state).result(
                        timeout=max(0.1, float(timeout))
                    )
                    completed = True
                except Exception:
                    completed = False
                finally:
                    if completed:
                        state.executor.shutdown(wait=True)
                    else:
                        # Keep queued teardown scheduled on the retiring worker
                        state.executor.shutdown(wait=False)
        finally:
            with self._lock:
                self._closing = False


def _render_via_playwright_python(
    html_path: Path,
    out_path: Path,
    width: int,
    height: int,
    device_scale_factor: float,
    wait_ms: int,
    as_pdf: bool,
    *,
    block_private_network: bool = False,
) -> tuple[bool, str]:
    """Attempt headless rendering via Python ``playwright.sync_api``.

    Uses :class:`HeadlessRenderer` so rendering works safely inside active
    asyncio event loops (such as Jupyter notebooks) and returns ``(False, err)``
    on runtime failures so callers can fall back cleanly.
    """
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except ImportError:
        return False, "python playwright package not installed"

    try:
        with HeadlessRenderer(block_private_network=block_private_network) as renderer:
            if as_pdf:
                renderer.render_pdf(
                    html_path,
                    out_path,
                    width=width,
                    height=height,
                    device_scale_factor=device_scale_factor,
                    wait_ms=wait_ms,
                )
            else:
                renderer.render_image(
                    html_path,
                    out_path,
                    width=width,
                    height=height,
                    device_scale_factor=device_scale_factor,
                    wait_ms=wait_ms,
                    clamp_viewport=False,
                )
        return True, ""
    except Exception as exc:
        return False, f"python playwright failed: {exc}"


def _render_via_playwright_cli(
    html_path: Path,
    out_path: Path,
    width: int,
    height: int,
    wait_ms: int,
    as_pdf: bool,
) -> tuple[bool, str]:
    """Fallback headless rendering via system ``playwright`` CLI.

    Returns:
        Tuple of ``(success, error_detail)``.
    """
    pw_bin = shutil.which("playwright")
    if not pw_bin:
        return False, "playwright CLI not found on PATH"

    cmd = [
        pw_bin,
        "pdf" if as_pdf else "screenshot",
        "--viewport-size",
        f"{width},{height}",
        "--wait-for-timeout",
        str(max(500, wait_ms)),
        html_path.resolve().as_uri(),
        str(out_path.resolve()),
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    except subprocess.TimeoutExpired:
        return False, "playwright CLI timed out after 90s"
    if res.returncode == 0 and out_path.exists():
        return True, ""
    detail = (res.stderr or res.stdout or f"exit code {res.returncode}").strip()
    return False, detail


def _render_html_for_capture(
    widget: MapWidget,
    title: str,
    use_cdn: bool | None,
    cdn_url: str | None,
) -> str:
    """Render temporary HTML for headless image/PDF capture.

    Backends such as ``GoogleMapsMap`` redact API keys from user-facing
    ``to_html()`` files by default, so they can expose ``_to_html_for_capture``
    to include their key only in the short-lived temporary file rendered by
    Playwright.
    """
    capture_fn = getattr(widget, "_to_html_for_capture", None)
    if callable(capture_fn):
        return str(capture_fn(title=title, use_cdn=use_cdn, cdn_url=cdn_url) or "")
    return str(widget.to_html(title=title, use_cdn=use_cdn, cdn_url=cdn_url) or "")


def export_map_image(
    widget: MapWidget,
    filepath: str | Path,
    width: int = 1280,
    height: int = 720,
    dpi: int = 150,
    title: str | None = None,
    subtitle: str | None = None,
    legend_items: list[dict[str, str]] | None = None,
    legend_title: str | None = None,
    north_arrow: bool = False,
    scale_bar: bool = False,
    attribution: str | None = None,
    wait_ms: int = 2500,
    use_cdn: bool | None = False,
    cdn_url: str | None = None,
) -> Path:
    """Render a map widget to a high-DPI PNG/JPEG/WEBP image via headless Chromium."""
    out = Path(filepath)
    out.parent.mkdir(parents=True, exist_ok=True)
    raw_html = _render_html_for_capture(
        widget, title=title or "Map Export", use_cdn=use_cdn, cdn_url=cdn_url
    )
    html_doc = build_cartographic_html(
        raw_html,
        title=title,
        subtitle=subtitle,
        legend_items=legend_items,
        legend_title=legend_title,
        north_arrow=north_arrow,
        scale_bar=scale_bar,
        attribution=attribution,
    )
    scale = max(1.0, float(dpi) / 96.0)

    is_webp = out.suffix.lower() == ".webp"
    with tempfile.TemporaryDirectory(prefix="anymap_export_") as tmpdir:
        html_path = Path(tmpdir) / "export.html"
        html_path.write_text(html_doc, encoding="utf-8")
        capture_path = (Path(tmpdir) / "capture.png") if is_webp else out
        ok, py_err = _render_via_playwright_python(
            html_path, capture_path, width, height, scale, wait_ms, as_pdf=False
        )
        cli_err = ""
        if not ok:
            ok, cli_err = _render_via_playwright_cli(
                html_path, capture_path, width, height, wait_ms, as_pdf=False
            )
        if not ok:
            details = "; ".join(d for d in (py_err, cli_err) if d)
            raise RuntimeError(
                "Static image export requires Playwright (Python `pip install playwright && "
                f"playwright install chromium` or system `playwright` CLI). Details: {details}"
            )
        if is_webp:
            try:
                from PIL import Image
            except ImportError as exc:
                raise ImportError(
                    "Exporting to .webp requires Pillow (`pip install Pillow`)."
                ) from exc
            with Image.open(capture_path) as img:
                img.save(out, format="WEBP")
    return out


def export_map_pdf(
    widget: MapWidget,
    filepath: str | Path,
    width: int = 1280,
    height: int = 720,
    dpi: int = 150,
    title: str | None = None,
    subtitle: str | None = None,
    legend_items: list[dict[str, str]] | None = None,
    legend_title: str | None = None,
    north_arrow: bool = True,
    scale_bar: bool = True,
    attribution: str | None = None,
    wait_ms: int = 2500,
    use_cdn: bool | None = False,
    cdn_url: str | None = None,
) -> Path:
    """Render a map widget to a publication-ready PDF document."""
    out = Path(filepath)
    out.parent.mkdir(parents=True, exist_ok=True)
    raw_html = _render_html_for_capture(
        widget, title=title or "Map Export", use_cdn=use_cdn, cdn_url=cdn_url
    )
    html_doc = build_cartographic_html(
        raw_html,
        title=title,
        subtitle=subtitle,
        legend_items=legend_items,
        legend_title=legend_title,
        north_arrow=north_arrow,
        scale_bar=scale_bar,
        attribution=attribution,
    )
    scale = max(1.0, float(dpi) / 96.0)

    with tempfile.TemporaryDirectory(prefix="anymap_export_") as tmpdir:
        html_path = Path(tmpdir) / "export.html"
        html_path.write_text(html_doc, encoding="utf-8")
        ok, py_err = _render_via_playwright_python(
            html_path, out, width, height, scale, wait_ms, as_pdf=True
        )
        pdf_err = ""
        if not ok:
            ok, pdf_err = _render_via_playwright_cli(
                html_path, out, width, height, wait_ms, as_pdf=True
            )
        if not ok:
            # Explicit fallback: capture PNG via CLI and wrap in PDF via Pillow
            png_path = Path(tmpdir) / "fallback.png"
            png_ok, png_err = _render_via_playwright_cli(
                html_path, png_path, width, height, wait_ms, as_pdf=False
            )
            if not png_ok:
                raise RuntimeError(
                    "PDF export failed via Playwright "
                    f"(python error: {py_err}; pdf error: {pdf_err}; "
                    f"screenshot fallback error: {png_err})"
                )
            from PIL import Image

            with Image.open(png_path) as img:
                img.convert("RGB").save(out, format="PDF", resolution=float(dpi))
    return out


__all__ = [
    "HeadlessRenderer",
    "build_cartographic_html",
    "export_map_image",
    "export_map_pdf",
]
