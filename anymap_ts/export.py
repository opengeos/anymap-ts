"""Programmatic static cartographic image and PDF export for anymap-ts."""

from __future__ import annotations

import html as html_lib
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from .base import MapWidget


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


def _render_via_playwright_python(
    html_path: Path,
    out_path: Path,
    width: int,
    height: int,
    device_scale_factor: float,
    wait_ms: int,
    as_pdf: bool,
) -> tuple[bool, str]:
    """Attempt headless rendering via Python ``playwright.sync_api``.

    Runs inside a dedicated worker thread when an asyncio event loop is already
    active (such as inside a Jupyter notebook cell), and returns ``(False, err)``
    on runtime failures so the caller can fall back to the Playwright CLI while
    preserving diagnostic details.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False, "python playwright package not installed"

    def _run_sync() -> bool:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                headless=True,
                args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-webgl"],
            )
            try:
                context = browser.new_context(
                    viewport={"width": width, "height": height},
                    device_scale_factor=device_scale_factor,
                )
                page = context.new_page()
                page.goto(
                    html_path.resolve().as_uri(), wait_until="load", timeout=60000
                )
                try:
                    page.wait_for_load_state("networkidle", timeout=10000)
                except Exception:
                    pass
                if wait_ms > 0:
                    page.wait_for_timeout(wait_ms)
                if as_pdf:
                    page.pdf(
                        path=str(out_path),
                        width=f"{width}px",
                        height=f"{height}px",
                        print_background=True,
                    )
                else:
                    img_type: Literal["jpeg", "png"] = (
                        "jpeg"
                        if out_path.suffix.lower() in {".jpg", ".jpeg"}
                        else "png"
                    )
                    page.screenshot(path=str(out_path), type=img_type, full_page=False)
            finally:
                browser.close()
        return True

    import asyncio
    from concurrent.futures import ThreadPoolExecutor

    has_running_loop = False
    try:
        asyncio.get_running_loop()
        has_running_loop = True
    except RuntimeError:
        has_running_loop = False

    try:
        if has_running_loop:
            with ThreadPoolExecutor(max_workers=1) as pool:
                return pool.submit(_run_sync).result(), ""
        return _run_sync(), ""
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
    "build_cartographic_html",
    "export_map_image",
    "export_map_pdf",
]
