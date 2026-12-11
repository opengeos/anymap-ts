"""CDN configuration and lightweight ESM loader generation for anymap-ts.

When CDN loading is enabled, widgets transmit a tiny (~1 KB) ESM loader over
the Jupyter/Panel WebSocket instead of the full multi-megabyte bundled JS/CSS
assets. The browser then fetches the pre-built, Brotli-compressed bundle from
a CDN (jsDelivr by default) or a custom static asset URL, caching it across
widget instances.
"""

from __future__ import annotations

import json
import os
import warnings
from pathlib import Path
from typing import Any, Dict, Optional

from ._version import __version__

DEFAULT_CDN_BASE_URL = (
    f"https://cdn.jsdelivr.net/npm/anymap-ts@{__version__}/anymap_ts/static"
)

_TRUTHY = {"1", "true", "yes", "on"}
_FALSY = {"0", "false", "no", "off"}

# Process-wide overrides set via set_cdn(). None means fall back to env vars.
_global_use_cdn: Optional[bool] = None
_global_cdn_url: Optional[str] = None


def _is_dev_version(version: str) -> bool:
    """Return True if ``version`` looks like an unreleased development build."""
    lower = version.lower()
    return ".dev" in lower or "+" in lower


def _js_str(value: str) -> str:
    """JSON-encode ``value`` as a JS string literal safe inside ``<script>``."""
    return (
        json.dumps(value)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _parse_bool_env(value: Optional[str]) -> Optional[bool]:
    """Parse a boolean environment variable string."""
    if value is None:
        return None
    normalized = value.strip().lower()
    if normalized in _TRUTHY:
        return True
    if normalized in _FALSY:
        return False
    return None


def _normalize_base_url(url: str) -> Optional[str]:
    """Normalize a CDN base URL, preserving ``"/"`` while treating blanks as None."""
    stripped = url.strip()
    if not stripped:
        return None
    if stripped == "/":
        return "/"
    return stripped.rstrip("/")


def set_cdn(
    enabled: Optional[bool] = True,
    base_url: Optional[str] = None,
) -> None:
    """Configure process-wide CDN module loading for all new map widgets.

    Note that ``enabled`` defaults to ``True``, so calling
    ``set_cdn(base_url="https://...")`` both sets the custom base URL and
    enables CDN loading globally. Pass ``enabled=False`` (or ``enabled=None``)
    to configure a base URL without enabling CDN by default.

    Security note: ``base_url`` must point to a trusted host because widgets
    dynamically import JavaScript modules from that URL.

    Args:
        enabled: ``True`` to load widget bundles from CDN, ``False`` to embed
            local static files, or ``None`` to reset to environment variable /
            default behavior.
        base_url: Optional custom base URL hosting the built static assets
            (for example, an internal mirror or Panel ``--static-dirs`` route).
            Pass ``""`` to clear a previously configured custom URL.
    """
    global _global_use_cdn, _global_cdn_url
    _global_use_cdn = enabled
    if base_url is not None:
        _global_cdn_url = _normalize_base_url(base_url)


def is_cdn_enabled() -> bool:
    """Return whether CDN loading is enabled by default for new widgets."""
    if _global_use_cdn is not None:
        return _global_use_cdn
    env_val = _parse_bool_env(os.environ.get("ANYMAP_USE_CDN"))
    if env_val is not None:
        return env_val
    return False


def get_cdn_base_url(cdn_url: Optional[str] = None) -> str:
    """Resolve the base URL for CDN static assets.

    Precedence: explicit ``cdn_url`` argument > ``set_cdn(base_url=...)`` >
    ``ANYMAP_CDN_URL`` environment variable > ``DEFAULT_CDN_BASE_URL``.

    Args:
        cdn_url: Optional per-widget base URL override.

    Returns:
        Base URL without a trailing slash.
    """
    for candidate in (cdn_url, _global_cdn_url, os.environ.get("ANYMAP_CDN_URL")):
        if candidate is not None:
            normalized = _normalize_base_url(candidate)
            if normalized is not None:
                return normalized
    return DEFAULT_CDN_BASE_URL


def get_cdn_config() -> Dict[str, Any]:
    """Return the active CDN configuration."""
    return {
        "enabled": is_cdn_enabled(),
        "base_url": get_cdn_base_url(),
    }


def resolve_cdn_settings(
    use_cdn: Optional[bool] = None,
    cdn_url: Optional[str] = None,
) -> tuple[bool, str]:
    """Resolve effective ``(enabled, base_url)`` for a widget instance.

    Passing an explicit ``cdn_url`` enables CDN loading unless
    ``use_cdn=False`` is explicitly passed.

    Args:
        use_cdn: Per-widget boolean override, or ``None`` to use defaults.
        cdn_url: Per-widget CDN base URL override.

    Returns:
        Tuple of ``(enabled, base_url)``.
    """
    if use_cdn is None:
        enabled = True if (cdn_url and cdn_url.strip()) else is_cdn_enabled()
    else:
        enabled = bool(use_cdn)
    resolved_url = get_cdn_base_url(cdn_url)
    if (
        enabled
        and resolved_url == DEFAULT_CDN_BASE_URL
        and _is_dev_version(__version__)
    ):
        warnings.warn(
            f"anymap-ts {__version__} is a development build and is not "
            "published to npm/jsDelivr; falling back to the local bundle. "
            "Pass cdn_url=... explicitly to load from a custom static server.",
            UserWarning,
            stacklevel=3,
        )
        return False, resolved_url
    return enabled, resolved_url


def extract_static_filename(asset: Any) -> Optional[str]:
    """Extract the filename from a class-level ``_esm`` or ``_css`` asset.

    Handles ``pathlib.Path`` objects as well as ``anywidget``'s internal
    ``FileContents`` wrapper (which stores the file path on ``_path``).

    Args:
        asset: Class attribute value for ``_esm`` or ``_css``.

    Returns:
        The file's basename (e.g. ``"maplibre.js"``), or ``None`` if the asset
        is an inline string or missing.
    """
    if asset is None:
        return None
    if isinstance(asset, Path):
        return asset.name
    path = getattr(asset, "_path", None)
    if isinstance(path, Path):
        return path.name
    return None


def build_cdn_esm(
    js_url: str,
    css_url: Optional[str] = None,
    fallback_js_url: Optional[str] = None,
) -> str:
    """Build a lightweight (~1-2 KB) ESM loader for a remote widget bundle.

    The generated module:
    - Resolves both absolute (``https://...``) and root-relative (``/static/...``)
      URLs safely even when executed from a ``blob:`` URL.
    - Optionally falls back to a flat single-file bundle URL if a code-split
      entry point is unavailable (for example, on mirrors that only host flat
      bundles).
    - Injects and awaits the stylesheet (in Shadow DOM or ``document.head``)
      before invoking ``render()`` to prevent FOUC and support Panel/Bokeh.
    - Avoids top-level ``await`` for broad host compatibility.

    Args:
        js_url: Primary URL to the compiled ESM bundle.
        css_url: Optional URL to the companion stylesheet.
        fallback_js_url: Optional fallback ESM URL tried if ``js_url`` fails
            to load.

    Returns:
        ES module source string.
    """
    js_literal = _js_str(js_url)
    if fallback_js_url and fallback_js_url != js_url:
        fallback_literal = _js_str(fallback_js_url)
        load_mod_fn = (
            f"const _jsUrl = new URL({js_literal}, globalThis.location?.href).href;\n"
            f"const _fallbackJsUrl = new URL({fallback_literal}, globalThis.location?.href).href;\n"
            "async function _loadModule() {\n"
            "  try {\n"
            "    return await import(_jsUrl);\n"
            "  } catch (primaryErr) {\n"
            "    try {\n"
            "      return await import(_fallbackJsUrl);\n"
            "    } catch (fallbackErr) {\n"
            "      console.error('[anymap-ts] Primary CDN load failed:', _jsUrl, primaryErr);\n"
            "      throw new Error(`Failed to load ${_jsUrl} and fallback ${_fallbackJsUrl}`, { cause: fallbackErr });\n"
            "    }\n"
            "  }\n"
            "}\n"
        )
    else:
        load_mod_fn = (
            f"const _jsUrl = new URL({js_literal}, globalThis.location?.href).href;\n"
            "function _loadModule() {\n"
            "  return import(_jsUrl);\n"
            "}\n"
        )

    if css_url:
        css_literal = _js_str(css_url)
        return (
            load_mod_fn
            + f"const _cssUrl = new URL({css_literal}, globalThis.location?.href).href;\n"
            "const _cssKey = Symbol.for('anymap-ts.cdn-css');\n"
            "function _loadCss(el) {\n"
            "  const root = el && typeof el.getRootNode === 'function' ? el.getRootNode() : document;\n"
            "  const target = typeof ShadowRoot !== 'undefined' && root instanceof ShadowRoot ? root : document.head;\n"
            "  if (!target) return Promise.resolve();\n"
            "  const cache = (globalThis[_cssKey] ||= new WeakMap());\n"
            "  let map = cache.get(target);\n"
            "  if (!map) { map = new Map(); cache.set(target, map); }\n"
            "  if (map.has(_cssUrl)) return map.get(_cssUrl);\n"
            "  const existing = Array.from(target.querySelectorAll('link[data-anymap-css]'))\n"
            "    .some((l) => l.dataset.anymapCss === _cssUrl);\n"
            "  if (existing) return Promise.resolve();\n"
            "  const p = new Promise((resolve) => {\n"
            "    const link = document.createElement('link');\n"
            "    link.rel = 'stylesheet';\n"
            "    link.href = _cssUrl;\n"
            "    link.dataset.anymapCss = _cssUrl;\n"
            "    link.onload = () => resolve();\n"
            "    link.onerror = () => {\n"
            "      console.warn('[anymap-ts] Failed to load stylesheet from CDN:', _cssUrl);\n"
            "      link.remove();\n"
            "      map.delete(_cssUrl);\n"
            "      resolve();\n"
            "    };\n"
            "    target.appendChild(link);\n"
            "  });\n"
            "  map.set(_cssUrl, p);\n"
            "  return p;\n"
            "}\n"
            "export default {\n"
            "  async render(ctx) {\n"
            "    try {\n"
            "      const [mod] = await Promise.all([_loadModule(), _loadCss(ctx?.el)]);\n"
            "      return (mod.default || mod).render(ctx);\n"
            "    } catch (err) {\n"
            "      console.error('[anymap-ts] Failed to load bundle from CDN:', _jsUrl, err);\n"
            "      if (ctx?.el) {\n"
            "        const msg = document.createElement('div');\n"
            "        msg.style.cssText = 'padding:12px;color:#b91c1c;background:#fef2f2;border:1px solid #fecaca;border-radius:6px;font-family:sans-serif;font-size:13px;';\n"
            "        msg.textContent = `Failed to load anymap-ts bundle from ${_jsUrl}. Check network connectivity or set use_cdn=False for offline mode.`;\n"
            "        ctx.el.appendChild(msg);\n"
            "      }\n"
            "      throw err;\n"
            "    }\n"
            "  },\n"
            "};\n"
        )

    return (
        load_mod_fn + "export default {\n"
        "  async render(ctx) {\n"
        "    try {\n"
        "      const mod = await _loadModule();\n"
        "      return (mod.default || mod).render(ctx);\n"
        "    } catch (err) {\n"
        "      console.error('[anymap-ts] Failed to load bundle from CDN:', _jsUrl, err);\n"
        "      if (ctx?.el) {\n"
        "        const msg = document.createElement('div');\n"
        "        msg.style.cssText = 'padding:12px;color:#b91c1c;background:#fef2f2;border:1px solid #fecaca;border-radius:6px;font-family:sans-serif;font-size:13px;';\n"
        "        msg.textContent = `Failed to load anymap-ts bundle from ${_jsUrl}. Check network connectivity or set use_cdn=False for offline mode.`;\n"
        "        ctx.el.appendChild(msg);\n"
        "      }\n"
        "      throw err;\n"
        "    }\n"
        "  },\n"
        "};\n"
    )
