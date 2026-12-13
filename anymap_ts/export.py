"""Programmatic static cartographic image and PDF export for anymap-ts."""

from __future__ import annotations

import asyncio
import html as html_lib
import ipaddress
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import urllib.parse
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, TypeVar

if TYPE_CHECKING:
    from .base import MapWidget

_T = TypeVar("_T")

_MIN_VIEWPORT_DIM = 16
_MAX_VIEWPORT_DIM = 8192
_LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})
_DEFAULT_CHROMIUM_ARGS: tuple[str, ...] = (
    "--use-gl=angle",
    "--use-angle=swiftshader",
    "--enable-webgl",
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


def _validate_viewport_dimensions(
    width: int,
    height: int,
    *,
    min_size: int = _MIN_VIEWPORT_DIM,
    max_size: int = _MAX_VIEWPORT_DIM,
) -> tuple[int, int]:
    """Validate and clamp headless browser viewport dimensions."""
    if isinstance(width, bool) or isinstance(height, bool):
        raise ValueError("width and height must be positive integers")
    w = int(width)
    h = int(height)
    if w <= 0 or h <= 0:
        raise ValueError(
            f"width and height must be positive integers, got ({width}, {height})"
        )
    clamped_w = max(min_size, min(max_size, w))
    clamped_h = max(min_size, min(max_size, h))
    return clamped_w, clamped_h


def _is_non_public_ip(addr: str) -> bool:
    """Return True if an IP address string is loopback, private, or non-public."""
    try:
        ip = ipaddress.ip_address(addr.split("%")[0])
    except ValueError:
        return False
    return bool(
        ip.is_loopback
        or ip.is_private
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _is_blocked_private_network_url(url: str) -> bool:
    """Return True if a browser request URL targets a non-public or loopback host.

    Permits local ``file:``, ``data:``, ``blob:``, and ``about:`` URLs so
    standalone temp HTML pages and inlined bundles load cleanly while blocking
    SSRF to loopback, RFC-1918 private networks, link-local, and metadata hosts.
    """
    raw = str(url or "").strip()
    if not raw:
        return True
    try:
        parsed = urllib.parse.urlparse(raw)
    except ValueError:
        return True
    scheme = (parsed.scheme or "").lower()
    if scheme in {"file", "data", "blob", "about"}:
        return False
    if scheme not in {"http", "https", "ws", "wss"}:
        return True

    host = (parsed.hostname or "").strip().lower()
    if not host:
        return True
    if (
        host in _LOOPBACK_HOSTS
        or host == "metadata.google.internal"
        or host.endswith(".local")
        or host.endswith(".internal")
    ):
        return True

    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        return _is_non_public_ip(host)

    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        return False
    for info in infos:
        addr = str(info[4][0])
        if _is_non_public_ip(addr):
            return True
    return False


def _has_running_asyncio_loop() -> bool:
    """Return True if the current thread has a running asyncio event loop."""
    try:
        asyncio.get_running_loop()
        return True
    except RuntimeError:
        return False


class HeadlessRenderer:
    """Thread-safe Playwright Chromium pool reusing one browser across captures.

    Safe to use inside running asyncio event loops (such as Jupyter notebooks)
    and across multiple threads because all Playwright sync API calls execute
    serially on a dedicated background worker thread that owns the Chromium
    instance for the lifetime of the context manager.

    Args:
        block_private_network: When ``True``, installs a Playwright route filter
            that blocks remote HTTP(S)/WS requests targeting loopback, private,
            link-local, or internal metadata addresses while still permitting
            local ``file://`` temp HTML, ``data:``, and ``blob:`` URLs.
        launch_args: Optional Chromium CLI arguments (defaults to WebGL SwiftShader
            flags suitable for headless map rendering).
        timeout_ms: Navigation timeout in milliseconds (default 60000).
        network_idle_timeout_ms: Best-effort network idle wait timeout in ms.
    """

    def __init__(
        self,
        *,
        block_private_network: bool = False,
        launch_args: Sequence[str] | None = None,
        timeout_ms: int = 60000,
        network_idle_timeout_ms: int = 10000,
    ) -> None:
        self.block_private_network = bool(block_private_network)
        self.launch_args = tuple(
            launch_args if launch_args is not None else _DEFAULT_CHROMIUM_ARGS
        )
        self.timeout_ms = max(1000, int(timeout_ms))
        self.network_idle_timeout_ms = max(0, int(network_idle_timeout_ms))

        self._lock = threading.RLock()
        self._executor: ThreadPoolExecutor | None = None
        self._pw_cm: Any = None
        self._pw: Any = None
        self._browser: Any = None
        self._closed = False
        self._worker_thread_id: int | None = None

    def __enter__(self) -> HeadlessRenderer:
        with self._lock:
            self._closed = False
            if self._executor is None:
                self._executor = ThreadPoolExecutor(
                    max_workers=1, thread_name_prefix="anymap-playwright"
                )
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def _run_on_worker(self, fn: Callable[[], _T]) -> _T:
        """Execute ``fn`` serially on this renderer's dedicated worker thread."""
        with self._lock:
            if self._closed:
                raise RuntimeError("HeadlessRenderer has already been closed")
            if self._executor is None:
                self._executor = ThreadPoolExecutor(
                    max_workers=1, thread_name_prefix="anymap-playwright"
                )
            executor = self._executor
            future = executor.submit(fn)
            return future.result()

    def _ensure_browser_on_worker(self) -> Any:
        """Start Playwright and launch Chromium once on the dedicated worker thread."""
        self._worker_thread_id = threading.get_ident()
        if self._browser is not None:
            return self._browser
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
        self._pw_cm = pw_cm
        self._pw = pw
        self._browser = browser
        return browser

    def _install_route_filter(self, context: Any) -> None:
        """Install private-network blocking route handler when configured."""
        if not self.block_private_network:
            return

        def _handle_route(route: Any) -> None:
            url = getattr(getattr(route, "request", None), "url", "")
            if _is_blocked_private_network_url(str(url)):
                route.abort("blockedbyclient")
            else:
                route.continue_()

        context.route("**/*", _handle_route)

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

    def _open_page_and_load(
        self,
        html_path: Path,
        width: int,
        height: int,
        device_scale_factor: float,
        wait_ms: int,
    ) -> tuple[Any, Any]:
        """Create an isolated browser context + page, apply route guard, and load HTML."""
        browser = self._ensure_browser_on_worker()
        scale = max(0.5, min(4.0, float(device_scale_factor)))
        context = browser.new_context(
            viewport={"width": width, "height": height},
            device_scale_factor=scale,
        )
        try:
            self._install_route_filter(context)
            page = context.new_page()
            page.goto(
                html_path.resolve().as_uri(),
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
    ) -> Path:
        """Render standalone HTML (or an HTML file path) to a PNG/JPEG image."""
        w, h = _validate_viewport_dimensions(width, height)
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

        def _task() -> Path:
            with tempfile.TemporaryDirectory(prefix="anymap_render_") as tmpdir:
                html_path = self._prepare_html_path(html_or_path, tmpdir)
                context, page = self._open_page_and_load(
                    html_path, w, h, device_scale_factor, wait
                )
                try:
                    page.screenshot(path=str(out), type=resolved_type, full_page=False)
                finally:
                    context.close()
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
        w, h = _validate_viewport_dimensions(width, height)
        wait = max(0, int(wait_ms))
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)

        def _task() -> Path:
            with tempfile.TemporaryDirectory(prefix="anymap_render_") as tmpdir:
                html_path = self._prepare_html_path(html_or_path, tmpdir)
                context, page = self._open_page_and_load(
                    html_path, w, h, device_scale_factor, wait
                )
                try:
                    page.pdf(
                        path=str(out),
                        width=f"{w}px",
                        height=f"{h}px",
                        print_background=True,
                    )
                finally:
                    context.close()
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

        def _task() -> str:
            with tempfile.TemporaryDirectory(prefix="anymap_render_") as tmpdir:
                html_path = self._prepare_html_path(html_or_path, tmpdir)
                context, page = self._open_page_and_load(html_path, w, h, 1.0, wait)
                try:
                    page.wait_for_selector(selector, timeout=15000)
                    svg_html = page.locator(selector).first.evaluate(
                        "el => el.outerHTML"
                    )
                    return str(svg_html or "")
                finally:
                    context.close()

        return self._run_on_worker(_task)

    def close(self) -> None:
        """Close the shared Chromium browser and shut down the worker thread."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            executor = self._executor
            self._executor = None

        if executor is not None:

            def _shutdown() -> None:
                browser = self._browser
                pw = self._pw
                self._browser = None
                self._pw = None
                self._pw_cm = None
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

            try:
                executor.submit(_shutdown).result(timeout=30)
            except Exception:
                pass
            finally:
                executor.shutdown(wait=True)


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
