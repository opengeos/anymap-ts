"""Base MapWidget class for all map implementations."""

from __future__ import annotations

import asyncio
import base64
import html as html_lib
import json
import math
import re
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import anywidget
import traitlets

from .cdn import (
    build_cdn_esm,
    extract_static_filename,
    resolve_cdn_settings,
)
from .handles import LayerHandle
from .typing import ControlPosition, ViewState


def _is_coord_pair(value: Any) -> bool:
    if isinstance(value, (str, bytes, dict)):
        return False
    try:
        return len(value) == 2
    except TypeError:
        return False


def _normalize_bounds(bounds: Sequence[Any]) -> list[Any]:
    """Normalize bounds from ``[[w, s], [e, n]]`` or ``[w, s, e, n]`` to flat ``[w, s, e, n]``."""
    seq = list(bounds)
    if len(seq) == 2 and _is_coord_pair(seq[0]) and _is_coord_pair(seq[1]):
        return [
            float(seq[0][0]),
            float(seq[0][1]),
            float(seq[1][0]),
            float(seq[1][1]),
        ]
    return [float(v) if not isinstance(v, (list, tuple)) else v for v in seq]


# Characters that must not appear literally inside an inline <script> block.
# "<" stops "</script>" and "<!--" from ending or altering the script element,
# ">" and "&" are escaped for symmetry with HTML parsers, and U+2028/U+2029 are
# line terminators in older JavaScript engines. "{{" is escaped so data cannot
# contain the "{{title}}" placeholder that to_html() fills in afterwards.
_SCRIPT_JSON_ESCAPES = {
    "<": "\\u003c",
    ">": "\\u003e",
    "&": "\\u0026",
    "\u2028": "\\u2028",
    "\u2029": "\\u2029",
}


def json_for_script(value: Any, indent: int | None = 2) -> str:
    """Serialize a value as JSON that is safe to embed in an inline script.

    The output is valid JSON and a valid JavaScript expression that evaluates to
    the same value, but it never contains ``</script>``, ``<!--`` or the
    ``{{`` placeholder prefix used by the HTML export templates.

    Args:
        value: The JSON-serializable value to encode.
        indent: Indentation passed to :func:`json.dumps`.

    Returns:
        The escaped JSON text.
    """
    text = json.dumps(value, indent=indent)
    for char, escaped in _SCRIPT_JSON_ESCAPES.items():
        text = text.replace(char, escaped)
    # "{{" can only occur inside a JSON string, never as structure, because an
    # object key must be a string. Escaping the second brace keeps the value.
    return text.replace("{{", "{\\u007b")


_SENSITIVE_QUERY_RE = re.compile(
    r"([?&](?:key|api_key|apikey|access_token|token|subscription[-_]key)=)[^&#\s]+",
    flags=re.IGNORECASE,
)


def _redact_url_secrets(value: Any) -> Any:
    """Redact API keys and tokens embedded in URL query parameters."""
    if isinstance(value, str):
        return _SENSITIVE_QUERY_RE.sub(r"\1REDACTED", value)
    if isinstance(value, list):
        return [_redact_url_secrets(v) for v in value]
    if isinstance(value, tuple):
        return tuple(_redact_url_secrets(v) for v in value)
    if isinstance(value, dict):
        return {k: _redact_url_secrets(v) for k, v in value.items()}
    return value


_SENSITIVE_KEY_RE = re.compile(
    r"(?:^|[_-])(?:api[_-]?keys?|access[_-]?token|mapbox[_-]?token|cesium[_-]?token|"
    r"google[_-]?(?:maps[_-]?)?api[_-]?key|subscription[_-]?key|azure[_-]?key|"
    r"token|secret|password)(?:$|[_-])|"
    r"(?:ApiKey|ApiKeys|AccessToken|SubscriptionKey|AzureKey|Secret|Password)$",
    re.IGNORECASE,
)


def _is_sensitive_key(key: str) -> bool:
    """Return True if a dict key name holds an API key, token, or secret."""
    return bool(_SENSITIVE_KEY_RE.search(key))


def _redact_sensitive_value(value: Any) -> Any:
    """Recursively redact sensitive dict keys and URL secrets across containers."""
    if isinstance(value, dict):
        return _redact_sensitive_mapping(value)
    if isinstance(value, list):
        return [_redact_sensitive_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_redact_sensitive_value(item) for item in value)
    return _redact_url_secrets(value)


def _redact_sensitive_mapping(mapping: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of a kwargs/control dict without credentials or URL keys.

    Preserves user data attributes inside GeoJSON Feature ``properties`` dicts
    (scrubbing only URL query secrets from string values) while strictly
    removing credential keys from config, control, and top-level mappings.
    """
    is_geojson_feature = (
        mapping.get("type") == "Feature"
        and "geometry" in mapping
        and isinstance(mapping.get("properties"), dict)
    )
    redacted: dict[str, Any] = {}
    for k, v in mapping.items():
        if is_geojson_feature and k == "properties" and isinstance(v, dict):
            redacted[k] = _redact_url_secrets(v)
            continue
        if _is_sensitive_key(str(k)):
            continue
        if k == "earthEngine" and isinstance(v, dict):
            redacted[k] = {
                ek: _redact_sensitive_value(ev)
                for ek, ev in v.items()
                if ek not in ("accessToken", "tokenType", "tokenExpiresIn")
                and not _is_sensitive_key(str(ek))
            }
        else:
            redacted[k] = _redact_sensitive_value(v)
    return redacted


def _redact_calls(calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Strip secrets from serialized JS call logs before persisting to disk."""
    out: list[dict[str, Any]] = []
    for call in calls:
        item = dict(call)
        if isinstance(item.get("args"), list):
            item["args"] = _redact_sensitive_value(item["args"])
        if isinstance(item.get("kwargs"), dict):
            item["kwargs"] = _redact_sensitive_mapping(item["kwargs"])
        out.append(item)
    return out


_JSON_EXACT_SCALARS: frozenset[type] = frozenset({str, int, float, bool, type(None)})
_EXIT_SENTINEL = object()


def _validate_json_serializable(value: Any, *, allow_nan: bool = True) -> None:
    """Validate JSON serializability without allocating a serialized JSON string.

    Raises:
        TypeError: If any value or dict key is not JSON-serializable.
        ValueError: If a circular reference is encountered, or if
            ``allow_nan=False`` and a non-finite float (``NaN`` / ``Inf``) is found.
    """
    _type = type
    _str = str
    _dict = dict
    _list = list
    _tuple = tuple
    _float = float
    scalars = _JSON_EXACT_SCALARS

    t = _type(value)
    if t in scalars:
        if not allow_nan and t is _float and not math.isfinite(value):
            raise ValueError(
                f"Out of range float values are not JSON compliant: {value!r}"
            )
        return

    exit_sentinel = _EXIT_SENTINEL
    isfinite = math.isfinite
    stack: list[Any] = [value]
    pop = stack.pop
    append = stack.append
    active: set[int] = set()
    _id = id

    if allow_nan:
        while stack:
            item = pop()
            if item is exit_sentinel:
                active.discard(pop())
                continue
            it = _type(item)
            if it is _dict:
                has_nested = False
                for k, v in item.items():
                    kt = _type(k)
                    if (
                        kt is not _str
                        and kt not in scalars
                        and not isinstance(k, (str, int, float, bool))
                    ):
                        raise TypeError(
                            f"keys must be str, int, float, bool or None, not {kt.__name__}"
                        )
                    if _type(v) in scalars:
                        continue
                    if not has_nested:
                        cid = _id(item)
                        if cid in active:
                            raise ValueError("Circular reference detected")
                        active.add(cid)
                        append(cid)
                        append(exit_sentinel)
                        has_nested = True
                    append(v)
            elif it is _list or it is _tuple:
                has_nested = False
                for v in item:
                    if _type(v) in scalars:
                        continue
                    if not has_nested:
                        cid = _id(item)
                        if cid in active:
                            raise ValueError("Circular reference detected")
                        active.add(cid)
                        append(cid)
                        append(exit_sentinel)
                        has_nested = True
                    append(v)
            elif item is None or isinstance(item, (str, int, float, bool)):
                continue
            elif isinstance(item, dict):
                cid = _id(item)
                if cid in active:
                    raise ValueError("Circular reference detected")
                active.add(cid)
                append(cid)
                append(exit_sentinel)
                for k, v in item.items():
                    if k is not None and not isinstance(k, (str, int, float, bool)):
                        raise TypeError(
                            f"keys must be str, int, float, bool or None, not {_type(k).__name__}"
                        )
                    append(v)
            elif isinstance(item, (list, tuple)):
                cid = _id(item)
                if cid in active:
                    raise ValueError("Circular reference detected")
                active.add(cid)
                append(cid)
                append(exit_sentinel)
                stack.extend(item)
            else:
                raise TypeError(
                    f"Object of type {it.__name__} is not JSON serializable"
                )
        return

    while stack:
        item = pop()
        if item is exit_sentinel:
            active.discard(pop())
            continue
        it = _type(item)
        if it is _dict:
            has_nested = False
            for k, v in item.items():
                kt = _type(k)
                if kt is not _str:
                    if kt not in scalars and not isinstance(k, (str, int, float, bool)):
                        raise TypeError(
                            f"keys must be str, int, float, bool or None, not {kt.__name__}"
                        )
                    if isinstance(k, _float) and not isfinite(k):
                        raise ValueError(
                            f"Out of range float values are not JSON compliant: {k!r}"
                        )
                vt = _type(v)
                if vt in scalars:
                    if vt is _float and not isfinite(v):
                        raise ValueError(
                            f"Out of range float values are not JSON compliant: {v!r}"
                        )
                    continue
                if not has_nested:
                    cid = _id(item)
                    if cid in active:
                        raise ValueError("Circular reference detected")
                    active.add(cid)
                    append(cid)
                    append(exit_sentinel)
                    has_nested = True
                append(v)
        elif it is _list or it is _tuple:
            has_nested = False
            for v in item:
                vt = _type(v)
                if vt in scalars:
                    if vt is _float and not isfinite(v):
                        raise ValueError(
                            f"Out of range float values are not JSON compliant: {v!r}"
                        )
                    continue
                if not has_nested:
                    cid = _id(item)
                    if cid in active:
                        raise ValueError("Circular reference detected")
                    active.add(cid)
                    append(cid)
                    append(exit_sentinel)
                    has_nested = True
                append(v)
        elif isinstance(item, _float):
            if not isfinite(item):
                raise ValueError(
                    f"Out of range float values are not JSON compliant: {item!r}"
                )
        elif item is None or isinstance(item, (str, int, bool)):
            continue
        elif isinstance(item, dict):
            cid = _id(item)
            if cid in active:
                raise ValueError("Circular reference detected")
            active.add(cid)
            append(cid)
            append(exit_sentinel)
            for k, v in item.items():
                if k is not None and not isinstance(k, (str, int, float, bool)):
                    raise TypeError(
                        f"keys must be str, int, float, bool or None, not {_type(k).__name__}"
                    )
                if isinstance(k, _float) and not isfinite(k):
                    raise ValueError(
                        f"Out of range float values are not JSON compliant: {k!r}"
                    )
                append(v)
        elif isinstance(item, (list, tuple)):
            cid = _id(item)
            if cid in active:
                raise ValueError("Circular reference detected")
            active.add(cid)
            append(cid)
            append(exit_sentinel)
            stack.extend(item)
        else:
            raise TypeError(f"Object of type {it.__name__} is not JSON serializable")


class MapWidget(anywidget.AnyWidget):
    """Base class for interactive map widgets.

    This class provides the core functionality for Python-JavaScript communication
    using anywidget's traitlet synchronization system.
    """

    # Declarative project serialization metadata (overridden by subclasses)
    _serialized_traits: tuple[str, ...] = ()
    _url_traits: tuple[str, ...] = ()
    _secret_traits: tuple[str, ...] = ()
    _from_dict_disable_default_controls: bool = False

    # Synchronized traits for map state
    center = traitlets.List([0.0, 0.0]).tag(sync=True)
    zoom = traitlets.Float(2.0).tag(sync=True)
    width = traitlets.Unicode("100%").tag(sync=True)
    height = traitlets.Unicode("400px").tag(sync=True)
    style = traitlets.Union([traitlets.Unicode(), traitlets.Dict()]).tag(sync=True)
    max_pitch = traitlets.Float(85.0).tag(sync=True)
    max_zoom = traitlets.Float(25.5).tag(sync=True)

    # JavaScript method call replay log (Python-only; live calls go over custom
    # comm messages so large payloads are not re-serialized on every update)
    _js_calls: traitlets.List[Any] = traitlets.List([])
    _js_method_counter = traitlets.Int(0)

    # Events from JavaScript
    _js_events: traitlets.List[Any] = traitlets.List([]).tag(sync=True)

    # State persistence for layers, sources, and controls (Python-owned)
    _layers = traitlets.Dict({}).tag(sync=True)
    _sources = traitlets.Dict({}).tag(sync=True)
    _controls = traitlets.Dict({}).tag(sync=True)

    # Interaction state
    clicked = traitlets.Dict({}).tag(sync=True)
    hovered_feature = traitlets.Dict({}).tag(sync=True)
    selected_features: traitlets.List[Any] = traitlets.List([]).tag(sync=True)
    viewport_bounds: traitlets.List[Any] = traitlets.List([]).tag(sync=True)
    current_bounds: traitlets.List[Any] = traitlets.List([]).tag(sync=True)
    current_center: traitlets.List[Any] = traitlets.List([]).tag(sync=True)
    current_zoom = traitlets.Float(0.0).tag(sync=True)

    # Plugin registry: {name: {name, js_url, js_code, css_url, css_code, module, init_function, config}}
    _plugins = traitlets.Dict({}).tag(sync=True)

    # Drawing data
    _draw_data = traitlets.Dict({}).tag(sync=True)

    # Queried features (set by JS query methods)
    _queried_features = traitlets.Dict({}).tag(sync=True)

    def __init__(
        self,
        use_cdn: bool | None = None,
        cdn_url: str | None = None,
        auto_compact: bool = False,
        **kwargs,
    ):
        """Initialize the MapWidget.

        Args:
            use_cdn: If ``True``, load the frontend JS/CSS bundle from a CDN
                instead of inlining the local static files in ``_esm``/``_css``.
                Keeps the WebSocket payload under ~1 KB for Panel, JupyterHub,
                and other size-constrained hosts. Defaults to the global setting
                (``anymap_ts.set_cdn`` / ``ANYMAP_USE_CDN`` env var, off by
                default).
            cdn_url: Optional base URL hosting the built static assets
                (defaults to jsDelivr for the installed ``anymap-ts`` version).
                Providing ``cdn_url`` enables CDN loading unless
                ``use_cdn=False`` is explicitly passed.
            **kwargs: Additional widget arguments.
        """
        cdn_enabled, resolved_cdn_url = resolve_cdn_settings(
            use_cdn=use_cdn, cdn_url=cdn_url
        )
        self._use_cdn: bool = False
        self._cdn_url: str = resolved_cdn_url
        self._html_export_cdn: bool | None = None
        self._html_export_cdn_url: str | None = None

        if cdn_enabled:
            cdn_esm = self._build_cdn_loader(resolved_cdn_url)
            if cdn_esm is not None:
                self._use_cdn = True
                # Register _esm/_css traits before AnyWidget.__init__ so
                # anywidget does not read the multi-megabyte local files.
                self.add_traits(
                    _esm=traitlets.Unicode(cdn_esm).tag(sync=True),
                    _css=traitlets.Unicode("").tag(sync=True),
                )

        object.__setattr__(self, "_has_current_zoom", False)
        super().__init__(**kwargs)
        self._auto_compact: bool = auto_compact
        self._event_handlers: dict[str, list[Callable]] = {}
        self._id_counter: int = 0
        self._pending_rpcs: dict[str, asyncio.Future[Any]] = {}
        self._binary_replay_buffers: dict[int, list[bytes | memoryview]] = {}
        self._no_html_fallback_call_ids: set[int] = set()
        self._lazy_bounds_sources: dict[str, Any] = {}
        self._pending_lazy_bounds_id: str | None = None
        self.observe(self._handle_js_events, names=["_js_events"])
        self.observe(self._prune_lazy_bounds, names=["_layers"])
        self.on_msg(self._on_custom_msg)

    @classmethod
    def _get_declared_asset(cls, attr: str) -> Any:
        """Return the class-declared ``_esm``/``_css`` asset before traitlets wraps it.

        ``HasTraits.add_traits()`` creates a dynamic per-instance subclass whose
        ``_esm``/``_css`` attributes are ``traitlets.Unicode`` descriptors.
        Walking ``__mro__`` recovers the original ``Path`` / ``FileContents`` /
        string declaration on the widget class.
        """
        for base in cls.__mro__:
            if attr in base.__dict__:
                val = base.__dict__[attr]
                if not isinstance(val, traitlets.TraitType):
                    return val
        return None

    @classmethod
    def _cdn_asset_paths(cls) -> tuple[str | None, str | None, str | None]:
        """Return relative ``(js_path, css_path, fallback_js_path)`` under CDN base URL.

        Subclasses can override this (for example, to point CDN mode at a
        code-split entry point while keeping local mode single-file and falling
        back to the flat bundle if the split entry is absent).
        """
        js_name = extract_static_filename(cls._get_declared_asset("_esm"))
        css_name = extract_static_filename(cls._get_declared_asset("_css"))
        return js_name, css_name, None

    @classmethod
    def _build_cdn_loader(cls, base_url: str) -> str | None:
        """Build the tiny CDN ESM loader for this widget class, if file-backed."""
        js_path, css_path, fallback_js_path = cls._cdn_asset_paths()
        if not js_path:
            return None
        base = base_url.rstrip("/")
        js_url = f"{base}/{js_path.lstrip('/')}"
        css_url = f"{base}/{css_path.lstrip('/')}" if css_path else None
        fallback_url = (
            f"{base}/{fallback_js_path.lstrip('/')}" if fallback_js_path else None
        )
        return build_cdn_esm(js_url, css_url, fallback_js_url=fallback_url)

    def _next_id(self, prefix: str, sep: str = "-") -> str:
        """Return a unique per-instance identifier with the given prefix.

        Uses a monotonic counter so removing a layer or control never causes a
        subsequent auto-generated ID to collide with an existing one.

        Args:
            prefix: Prefix for the generated ID (e.g. ``"vector"``).
            sep: Separator between prefix and counter (default ``"-"``).

        Returns:
            Unique string identifier such as ``"vector-0"``.
        """
        generated = f"{prefix}{sep}{self._id_counter}"
        self._id_counter += 1
        return generated

    def _on_custom_msg(self, widget: Any, content: Any, buffers: Any = None) -> None:
        """Handle custom messages sent from a mounted frontend view.

        Note: Must NOT be named ``_handle_custom_msg``, which is an internal
        ``ipywidgets.Widget`` method with signature ``(content, buffers)`` that
        dispatches to callbacks registered via ``on_msg()``.
        """
        if not isinstance(content, dict):
            return
        msg_type = content.get("type")
        if msg_type == "request_replay":
            after_id = content.get("after_id", 0)
            if not isinstance(after_id, (int, float)):
                after_id = 0
            source_calls = (
                self._get_compacted_js_calls() if after_id == 0 else self._js_calls
            )
            pending = [call for call in source_calls if call.get("id", 0) > after_id]
            # Views buffering live commands need an end-of-replay signal
            # even when the Python log is empty.
            if pending or content.get("reply_if_empty"):
                # Split binary calls so each carries its own binary buffers
                plain_batch: list[dict[str, Any]] = []
                for call in pending:
                    cid = call.get("id")
                    if isinstance(cid, int) and cid in self._binary_replay_buffers:
                        if plain_batch:
                            self.send({"type": "js_calls_replay", "calls": plain_batch})
                            plain_batch = []
                        self.send(
                            {"type": "js_call", "call": call},
                            buffers=self._binary_replay_buffers[cid],
                        )
                    else:
                        plain_batch.append(call)
                if plain_batch or (not pending and content.get("reply_if_empty")):
                    self.send({"type": "js_calls_replay", "calls": plain_batch})
                elif pending:
                    # Send an empty replay sentinel after binary-only batches so
                    # views buffering live calls flush cleanly.
                    self.send({"type": "js_calls_replay", "calls": []})
        elif msg_type == "js_rpc_response":
            request_id = content.get("request_id")
            if isinstance(request_id, str) and request_id in self._pending_rpcs:
                fut = self._pending_rpcs.pop(request_id)
                if not fut.done():
                    if content.get("error"):
                        fut.set_exception(RuntimeError(str(content["error"])))
                    else:
                        fut.set_result(content.get("result"))

    def _handle_js_events(self, change: dict[str, Any]) -> None:
        """Process events received from JavaScript.

        Args:
            change: Traitlet change dict
        """
        events = change.get("new", [])
        for event in events:
            event_type = event.get("type")
            if event_type in self._event_handlers:
                for handler in self._event_handlers[event_type]:
                    try:
                        handler(event.get("data"))
                    except Exception as e:
                        print(f"Error in event handler for {event_type}: {e}")
        # Clear processed events
        self._js_events = []

    def _build_js_call(
        self, method: str, args: tuple[Any, ...], kwargs: dict[str, Any]
    ) -> dict[str, Any]:
        """Validate and construct a JSON-serializable JS call envelope."""
        next_id = self._js_method_counter + 1
        call: dict[str, Any] = {
            "id": next_id,
            "method": method,
            "args": list(args),
            "kwargs": kwargs,
        }
        # Validate JSON serializability upfront so one unserializable argument
        # raises immediately instead of poisoning the replay log or comm sync.
        _validate_json_serializable(call)
        self._js_method_counter = next_id
        return call

    @staticmethod
    def _extract_call_target(call: dict[str, Any]) -> str | None:
        """Extract the primary layer/source/control ID targeted by a JS call."""
        args = call.get("args") or []
        kwargs = call.get("kwargs") or {}
        for key in ("id", "layerId", "sourceId", "name", "legendId", "controlId"):
            val = kwargs.get(key)
            if isinstance(val, str) and val:
                return val
        if args and isinstance(args[0], str) and args[0]:
            return args[0]
        return None

    # Map each removal method to the namespace of methods it supersedes so
    # removing a layer never prunes an unrelated marker or control that
    # happens to share the same identifier.
    _REMOVE_METHOD_NAMESPACES: dict[str, str] = {
        "removeLayer": "layer",
        "removeSource": "source",
        "removeMarker": "marker",
        "removeDeckLayer": "layer",
        "removeArcLayer": "layer",
        "removePointCloudLayer": "layer",
        "removeCOGLayer": "layer",
        "removeCogWasmLayer": "layer",
        "removeZarrLayer": "layer",
        "removePMTilesLayer": "layer",
        "removeFlatGeobuf": "layer",
        "removeLidarLayer": "layer",
        "removeLegend": "legend",
        "removeColorbar": "colorbar",
        "removeGeoArrowLayer": "layer",
        "removeGeoParquetLayer": "layer",
        "removeStreamLayer": "layer",
        "removeClusterLayer": "layer",
        "removeGaussianSplat": "layer",
        "removeVideoLayer": "layer",
        "stopAnimation": "layer",
    }

    @classmethod
    def _method_namespace(cls, method: str) -> str:
        """Classify a JS method into its object namespace for compaction."""
        if method in cls._REMOVE_METHOD_NAMESPACES:
            return cls._REMOVE_METHOD_NAMESPACES[method]
        lower = method.lower()
        if method == "registerMap" or "registermap" in lower:
            return "map_registration"
        if "marker" in lower:
            return "marker"
        if "legend" in lower:
            return "legend"
        if "colorbar" in lower:
            return "colorbar"
        if "control" in lower:
            return "control"
        if "source" in lower and "layer" not in lower:
            return "source"
        return "layer"

    _REMOVE_METHODS: frozenset[str] = frozenset(_REMOVE_METHOD_NAMESPACES.keys())

    _COALESCE_SINGLE_KEY_METHODS: frozenset[str] = frozenset(
        {
            "setVisibility",
            "setOpacity",
            "setFilter",
            "updateGeoJSONSource",
            "setDeckLayerVisibility",
            "setDeckLayerOpacity",
            "setTimeControlStep",
        }
    )

    _COALESCE_PROP_METHODS: frozenset[str] = frozenset(
        {
            "setPaintProperty",
            "setLayoutProperty",
        }
    )

    def _compact_for_incoming_call(self, call: dict[str, Any]) -> None:
        """Prune superseded replay calls to keep memory and HTML exports lean."""
        method = call.get("method", "")
        target = self._extract_call_target(call)
        if not target and method != "setTimeControlStep":
            return

        if method in self._REMOVE_METHODS and target:
            ns = self._method_namespace(method)
            referenced_sources: set[str] = set()
            for prev in self._js_calls:
                prev_target = self._extract_call_target(prev)
                prev_method = prev.get("method", "")
                if (
                    prev_target == target
                    and prev_method != method
                    and self._method_namespace(prev_method) == ns
                ):
                    continue
                kw = prev.get("kwargs") or {}
                src_ref = kw.get("source") or kw.get("sourceId")
                if isinstance(src_ref, str) and src_ref:
                    referenced_sources.add(src_ref)

            kept: list[dict[str, Any]] = []
            for prev in self._js_calls:
                prev_target = self._extract_call_target(prev)
                prev_method = prev.get("method", "")
                if (
                    prev_target == target
                    and prev_method != method
                    and self._method_namespace(prev_method) == ns
                ):
                    if prev_method in ("addGeoJSON", "addVector") and (
                        target in referenced_sources
                        or f"{target}-source" in referenced_sources
                    ):
                        kept.append(prev)
                        continue
                    prev_id = prev.get("id")
                    if isinstance(prev_id, int):
                        self._binary_replay_buffers.pop(prev_id, None)
                        self._no_html_fallback_call_ids.discard(prev_id)
                    continue
                kept.append(prev)
            self._js_calls = kept
        elif method in self._COALESCE_SINGLE_KEY_METHODS:
            kept = []
            for prev in self._js_calls:
                if (
                    prev.get("method") == method
                    and self._extract_call_target(prev) == target
                ):
                    prev_id = prev.get("id")
                    if isinstance(prev_id, int):
                        self._binary_replay_buffers.pop(prev_id, None)
                        self._no_html_fallback_call_ids.discard(prev_id)
                    continue
                kept.append(prev)
            self._js_calls = kept
        elif method in self._COALESCE_PROP_METHODS and target:
            args = call.get("args") or []
            prop_name = args[1] if len(args) > 1 else call.get("kwargs", {}).get("name")
            if isinstance(prop_name, str):
                kept = []
                for prev in self._js_calls:
                    if (
                        prev.get("method") == method
                        and self._extract_call_target(prev) == target
                        and (
                            (
                                len(prev.get("args") or []) > 1
                                and (prev.get("args") or [])[1] == prop_name
                            )
                            or (prev.get("kwargs") or {}).get("name") == prop_name
                        )
                    ):
                        prev_id = prev.get("id")
                        if isinstance(prev_id, int):
                            self._binary_replay_buffers.pop(prev_id, None)
                            self._no_html_fallback_call_ids.discard(prev_id)
                        continue
                    kept.append(prev)
                self._js_calls = kept

    def _get_compacted_js_calls(self) -> list[dict[str, Any]]:
        """Return a compacted copy of ``_js_calls`` in O(n) without mutating it."""
        removed_targets: set[tuple[str, str]] = set()
        referenced_sources: set[str] = set()
        seen_single: set[tuple[str, str]] = set()
        seen_prop: set[tuple[str, str, str]] = set()
        kept_rev: list[dict[str, Any]] = []

        for call in reversed(self._js_calls):
            method = call.get("method", "")
            target = self._extract_call_target(call)
            if target:
                ns = self._method_namespace(method)
                if method in self._REMOVE_METHODS:
                    removed_targets.add((ns, target))
                    kept_rev.append(call)
                    continue
                if (ns, target) in removed_targets:
                    # Keep source-producing calls (addGeoJSON/addVector) when a
                    # surviving layer still references their generated source.
                    if not (
                        method in ("addGeoJSON", "addVector")
                        and (
                            target in referenced_sources
                            or f"{target}-source" in referenced_sources
                        )
                    ):
                        continue
                if method in self._COALESCE_SINGLE_KEY_METHODS:
                    key = (method, target)
                    if key in seen_single:
                        continue
                    seen_single.add(key)
                elif method in self._COALESCE_PROP_METHODS:
                    args = call.get("args") or []
                    prop_name = (
                        args[1] if len(args) > 1 else call.get("kwargs", {}).get("name")
                    )
                    if isinstance(prop_name, str):
                        pkey = (method, target, prop_name)
                        if pkey in seen_prop:
                            continue
                        seen_prop.add(pkey)
            elif method == "setTimeControlStep":
                key = (method, "")
                if key in seen_single:
                    continue
                seen_single.add(key)
            # Record any source referenced by a surviving call
            kw = call.get("kwargs") or {}
            src_ref = kw.get("source") or kw.get("sourceId")
            if isinstance(src_ref, str) and src_ref:
                referenced_sources.add(src_ref)
            kept_rev.append(call)

        kept_rev.reverse()
        return kept_rev

    def compact_js_calls(self) -> int:
        """Compact the ``_js_calls`` replay log in place.

        Removes creation/update calls for layers that were subsequently removed
        and coalesces repeated idempotent setter calls.

        Returns:
            Number of redundant calls pruned from the replay log.
        """
        before = len(self._js_calls)
        compacted = self._get_compacted_js_calls()
        kept_ids = {
            call.get("id") for call in compacted if isinstance(call.get("id"), int)
        }
        for cid in list(self._binary_replay_buffers):
            if cid not in kept_ids:
                self._binary_replay_buffers.pop(cid, None)
        self._no_html_fallback_call_ids.intersection_update(kept_ids)
        self._js_calls = compacted
        return before - len(self._js_calls)

    def call_js_method(self, method: str, *args, **kwargs) -> None:
        """Queue and send a JavaScript method call.

        Args:
            method: Name of the JavaScript method to call
            *args: Positional arguments for the method
            **kwargs: Keyword arguments for the method
        """
        call = self._build_js_call(method, args, kwargs)
        if self._auto_compact:
            self._compact_for_incoming_call(call)
        elif method in self._REMOVE_METHODS and self._binary_replay_buffers:
            # Release superseded binary buffers immediately on removal even when
            # auto_compact is False so removed binary layers do not leak memory.
            target = self._extract_call_target(call)
            if target:
                ns = self._method_namespace(method)
                for prev in self._js_calls:
                    prev_id = prev.get("id")
                    if (
                        isinstance(prev_id, int)
                        and prev_id in self._binary_replay_buffers
                        and self._extract_call_target(prev) == target
                        and self._method_namespace(prev.get("method", "")) == ns
                    ):
                        self._binary_replay_buffers.pop(prev_id, None)
                        self._no_html_fallback_call_ids.discard(prev_id)
        self._js_calls.append(call)
        self.send({"type": "js_call", "call": call})

    def call_js_method_binary(
        self,
        method: str,
        buffers: Sequence[bytes | bytearray | memoryview],
        *args,
        **kwargs,
    ) -> None:
        """Queue and send a JS method call with zero-copy binary comm buffers.

        Args:
            method: Name of the JavaScript method to call.
            buffers: List of binary buffers (for example Arrow IPC bytes) sent
                alongside the JSON call envelope via Jupyter comm binary frames.
            *args: Positional JSON-serializable arguments.
            **kwargs: Keyword JSON-serializable arguments.
        """
        raw_buffers = [
            b if isinstance(b, (bytes, memoryview)) else bytes(b) for b in buffers
        ]
        call = self._build_js_call(method, args, kwargs)
        if self._auto_compact:
            self._compact_for_incoming_call(call)
        self._binary_replay_buffers[call["id"]] = raw_buffers
        self._js_calls.append(call)
        self.send({"type": "js_call", "call": call}, buffers=raw_buffers)

    def _get_export_js_calls(
        self, include_binary_base64: bool = True
    ) -> list[dict[str, Any]]:
        """Return compacted calls with lazy base64 fallbacks for binary payloads.

        Avoids storing base64 duplicates inside ``_js_calls`` during live
        notebook usage while still enabling standalone ``to_html()`` and
        ``to_dict()`` / ``save()`` round-trips.
        """
        calls = self._get_compacted_js_calls()
        if not include_binary_base64 or not self._binary_replay_buffers:
            return calls
        exported: list[dict[str, Any]] = []
        for call in calls:
            cid = call.get("id")
            if (
                isinstance(cid, int)
                and cid in self._binary_replay_buffers
                and cid not in self._no_html_fallback_call_ids
            ):
                call_kwargs = dict(call.get("kwargs") or {})
                if "buffersBase64" not in call_kwargs:
                    call_kwargs["buffersBase64"] = [
                        base64.b64encode(bytes(b)).decode("ascii")
                        for b in self._binary_replay_buffers[cid]
                    ]
                exported.append({**call, "kwargs": call_kwargs})
            else:
                exported.append(call)
        return exported

    def _call_js_method_ephemeral(self, method: str, *args, **kwargs) -> None:
        """Send a one-shot JavaScript call without adding it to the replay log.

        Used for interactive query methods (such as ``getDrawData``) that
        should not replay when the widget is redisplayed or exported.
        """
        call = self._build_js_call(method, args, kwargs)
        self.send({"type": "js_call", "call": call})

    async def _call_js_rpc_async(
        self,
        method: str,
        *args: Any,
        timeout: float = 15.0,
        **kwargs: Any,
    ) -> Any:
        """Invoke a frontend RPC method and await its correlated response.

        Args:
            method: Name of the JS RPC method.
            *args: Positional JSON-serializable arguments.
            timeout: Timeout in seconds before raising ``TimeoutError``.
            **kwargs: Keyword JSON-serializable arguments.

        Returns:
            JSON-deserialized result returned by the frontend.
        """
        loop = asyncio.get_running_loop()
        request_id = f"rpc-{uuid.uuid4().hex}"
        fut: asyncio.Future[Any] = loop.create_future()
        self._pending_rpcs[request_id] = fut
        try:
            payload = {
                "type": "js_rpc",
                "request_id": request_id,
                "method": method,
                "args": list(args),
                "kwargs": kwargs,
            }
            _validate_json_serializable(payload)
            self.send(payload)
            return await asyncio.wait_for(fut, timeout=timeout)
        finally:
            self._pending_rpcs.pop(request_id, None)

    async def query_rendered_features_async(
        self,
        geometry: Any = None,
        layers: list[str] | None = None,
        filter_expr: list[Any] | None = None,
        timeout: float = 15.0,
        *,
        filter: list[Any] | None = None,
        as_feature_collection: bool = False,
    ) -> list[dict[str, Any]] | dict[str, Any]:
        """Asynchronously query rendered features from the frontend.

        Args:
            geometry: Optional screen point or bounding box.
            layers: Optional list of layer IDs to restrict the query.
            filter_expr: Optional MapLibre filter expression (alias: ``filter``).
            timeout: RPC timeout in seconds.
            filter: Canonical alias for ``filter_expr``.
            as_feature_collection: When ``True``, wrap results in a GeoJSON
                ``FeatureCollection`` dict instead of returning a raw list.
        """
        if filter_expr is not None and filter is not None and filter_expr != filter:
            raise ValueError(
                "Conflicting filter arguments: pass either 'filter_expr' or 'filter'."
            )
        effective_filter = filter if filter is not None else filter_expr
        result = await self._call_js_rpc_async(
            "rpcQueryRenderedFeatures",
            geometry=geometry,
            layers=layers,
            filter=effective_filter,
            timeout=timeout,
        )
        features = list(result) if isinstance(result, list) else []
        if as_feature_collection:
            return {"type": "FeatureCollection", "features": features}
        return features

    async def query_source_features_async(
        self,
        source_id: str,
        source_layer: str | None = None,
        filter_expr: list[Any] | None = None,
        timeout: float = 15.0,
        *,
        filter: list[Any] | None = None,
        as_feature_collection: bool = False,
    ) -> list[dict[str, Any]] | dict[str, Any]:
        """Asynchronously query source features from the frontend."""
        if filter_expr is not None and filter is not None and filter_expr != filter:
            raise ValueError(
                "Conflicting filter arguments: pass either 'filter_expr' or 'filter'."
            )
        effective_filter = filter if filter is not None else filter_expr
        result = await self._call_js_rpc_async(
            "rpcQuerySourceFeatures",
            sourceId=str(source_id),
            sourceLayer=source_layer,
            filter=effective_filter,
            timeout=timeout,
        )
        features = list(result) if isinstance(result, list) else []
        if as_feature_collection:
            return {"type": "FeatureCollection", "features": features}
        return features

    async def get_draw_data_async(self, timeout: float = 15.0) -> dict[str, Any]:
        """Asynchronously retrieve current drawn GeoJSON features."""
        result = await self._call_js_rpc_async("rpcGetDrawData", timeout=timeout)
        if isinstance(result, dict):
            return result
        return {"type": "FeatureCollection", "features": []}

    async def get_canvas_data_url_async(
        self, mime_type: str = "image/png", timeout: float = 15.0
    ) -> str:
        """Asynchronously capture the live map canvas as a data URL."""
        result = await self._call_js_rpc_async(
            "rpcGetCanvasDataUrl", mimeType=mime_type, timeout=timeout
        )
        return str(result or "")

    # -------------------------------------------------------------------------
    # LayerHandle & Reactive Brushing Helpers
    # -------------------------------------------------------------------------

    def _update_layer_meta(self, layer_id: str, **updates: Any) -> None:
        """Merge updated state fields into ``self._layers[layer_id]`` if changed."""
        lid = str(layer_id)
        existing = self._layers.get(lid)
        if not isinstance(existing, dict):
            return
        if all(k in existing and existing[k] == v for k, v in updates.items()):
            return
        self._layers = {**self._layers, lid: {**existing, **updates}}

    @staticmethod
    def _validate_opacity(opacity: float, param_name: str = "opacity") -> float:
        """Validate opacity value is between 0 and 1."""
        if not 0 <= opacity <= 1:
            raise ValueError(f"{param_name} must be between 0 and 1, got {opacity}")
        return opacity

    @staticmethod
    def _clamp_opacity(opacity: float) -> float:
        """Clamp an opacity value to ``[0.0, 1.0]``."""
        return max(0.0, min(1.0, float(opacity)))

    def _prune_lazy_bounds(self, change: Any = None) -> None:
        """Drop deferred bounds sources whose layers are removed or replaced."""
        pending_id = getattr(self, "_pending_lazy_bounds_id", None)
        self._pending_lazy_bounds_id = None
        if not self._lazy_bounds_sources:
            return
        deck_layers = getattr(self, "_deck_layers", None)
        active = set(self._layers) | (
            set(deck_layers) if isinstance(deck_layers, dict) else set()
        )
        old_layers = change.get("old") if isinstance(change, dict) else None
        new_layers = change.get("new") if isinstance(change, dict) else None
        for lid in list(self._lazy_bounds_sources):
            if lid not in active:
                self._lazy_bounds_sources.pop(lid, None)
                continue
            if (
                lid != pending_id
                and isinstance(old_layers, dict)
                and isinstance(new_layers, dict)
                and lid in old_layers
                and lid in new_layers
            ):
                old_meta = old_layers.get(lid)
                new_meta = new_layers.get(lid)
                if (
                    isinstance(old_meta, dict)
                    and isinstance(new_meta, dict)
                    and old_meta.get("type") != new_meta.get("type")
                ):
                    self._lazy_bounds_sources.pop(lid, None)

    def _register_lazy_bounds(self, layer_id: str, data: Any) -> None:
        """Store data reference for deferred bounds computation on ``handle.zoom_to()``."""
        lid = str(layer_id)
        self._lazy_bounds_sources[lid] = data
        self._pending_lazy_bounds_id = lid

    def _clear_lazy_bounds(self, layer_id: str) -> None:
        """Drop any deferred bounds source for ``layer_id``."""
        self._lazy_bounds_sources.pop(str(layer_id), None)

    def _resolve_layer_bounds(self, layer_id: str) -> list[float] | None:
        """Compute and cache bounds lazily for ``layer_id`` if a deferred source exists."""
        lid = str(layer_id)
        self._prune_lazy_bounds()
        data = self._lazy_bounds_sources.pop(lid, None)
        if data is None:
            return None
        from .utils import get_bounds

        bounds = get_bounds(data) if isinstance(data, dict) else None
        if bounds is not None:
            self._update_layer_meta(lid, bounds=bounds)
            deck_layers = getattr(self, "_deck_layers", None)
            if isinstance(deck_layers, dict) and lid in deck_layers:
                existing = deck_layers.get(lid)
                if isinstance(existing, dict) and "bounds" not in existing:
                    self._deck_layers = {
                        **deck_layers,
                        lid: {**existing, "bounds": bounds},
                    }
        return bounds

    def layer(self, layer_id: str) -> LayerHandle:
        """Return a fluent :class:`LayerHandle` for ``layer_id``."""
        return LayerHandle(self, layer_id)

    @property
    def layers(self) -> dict[str, LayerHandle]:
        """Mapping of known layer IDs to :class:`LayerHandle` instances."""
        ids: list[str] = list(self._layers.keys())
        for attr in ("_deck_layers", "point_clouds", "datasets"):
            extra = getattr(self, attr, None)
            if isinstance(extra, dict):
                for lid in extra:
                    if lid not in ids:
                        ids.append(lid)
        return {lid: LayerHandle(self, lid) for lid in ids}

    def on_hover(self, handler: Callable[[dict[str, Any]], None]) -> None:
        """Register a callback fired whenever ``hovered_feature`` changes."""
        self.observe(lambda change: handler(change["new"]), names=["hovered_feature"])

    def on_select(self, handler: Callable[[list[dict[str, Any]]], None]) -> None:
        """Register a callback fired whenever ``selected_features`` changes."""
        self.observe(lambda change: handler(change["new"]), names=["selected_features"])

    def set_selected_features(self, features: list[dict[str, Any]]) -> None:
        """Programmatically set selected features for cross-filtering.

        Uses the synchronized ``selected_features`` trait as the source of truth
        and notifies mounted views ephemerally without recording a stale replay
        command in ``_js_calls``.
        """
        self.selected_features = list(features)
        self._call_js_method_ephemeral("setSelectedFeatures", features=list(features))

    def add_indoor_control(
        self,
        floors: list[int | str],
        target_layers: list[str] | None = None,
        floor_property: str = "level",
        active_floor: int | str | None = None,
        title: str = "Floor",
        position: ControlPosition = "top-right",
    ) -> None:
        """Add an interactive indoor floor switcher filtering target layers by floor property."""
        self.call_js_method(
            "addIndoorControl",
            floors=list(floors),
            targetLayers=list(target_layers or []),
            floorProperty=floor_property,
            activeFloor=active_floor,
            title=title,
            position=position,
        )

    def remove_indoor_control(self) -> None:
        """Remove the indoor floor switcher control."""
        self.call_js_method("removeIndoorControl")

    def set_sun_position(
        self,
        dt: Any = None,
        azimuth: float | None = None,
        altitude: float | None = None,
        lat: float | None = None,
        lng: float | None = None,
    ) -> dict[str, float]:
        """Set 3D map sun lighting from a UTC datetime or explicit azimuth/altitude angles."""
        from .solar import solar_position

        if azimuth is None or altitude is None:
            use_lng = float(lng) if lng is not None else float(self.center[0])
            use_lat = float(lat) if lat is not None else float(self.center[1])
            pos = solar_position(use_lat, use_lng, dt=dt)
            az = float(pos["azimuth"]) if azimuth is None else float(azimuth)
            alt = float(pos["altitude"]) if altitude is None else float(altitude)
        else:
            az = float(azimuth)
            alt = float(altitude)
        self.call_js_method("setSunPosition", azimuth=az, altitude=alt)
        return {"azimuth": az, "altitude": alt}

    def add_sun_control(
        self,
        initial_hour: float = 14.0,
        day_of_year: int = 172,
        lat: float | None = None,
        lng: float | None = None,
        position: ControlPosition = "top-left",
    ) -> None:
        """Add an interactive solar lighting slider control to the map."""
        self.call_js_method(
            "addSunControl",
            initialHour=float(initial_hour),
            dayOfYear=int(day_of_year),
            lat=float(lat) if lat is not None else float(self.center[1]),
            lng=float(lng) if lng is not None else float(self.center[0]),
            position=position,
        )

    def remove_sun_control(self) -> None:
        """Remove the interactive solar lighting slider control."""
        self.call_js_method("removeSunControl")

    def add_selection_control(
        self,
        mode: str = "none",
        target_layers: list[str] | None = None,
        position: ControlPosition = "top-left",
    ) -> None:
        """Add an interactive Box/Lasso spatial selection toolbar for reactive brushing."""
        self.call_js_method(
            "addSelectionControl",
            mode=mode,
            targetLayers=list(target_layers) if target_layers else None,
            position=position,
        )

    def remove_selection_control(self) -> None:
        """Remove the Box/Lasso spatial selection toolbar."""
        self.call_js_method("removeSelectionControl")

    def add_time_control(
        self,
        steps: list[Any],
        labels: list[str] | None = None,
        target_layer: str | None = None,
        time_property: str | None = None,
        mode: str = "filter",
        interval_ms: int = 500,
        loop: bool = True,
        position: ControlPosition = "bottom-left",
        on_step: Callable[[int, Any], None] | None = None,
    ) -> Any:
        """Attach a unified spatiotemporal playback bar driving temporal map updates."""
        from .timeline import add_time_control as _add_time_control

        return _add_time_control(
            self,
            steps=steps,
            labels=labels,
            target_layer=target_layer,
            time_property=time_property,
            mode=mode,
            interval_ms=interval_ms,
            loop=loop,
            position=position,
            on_step=on_step,
        )

    def on_map_event(self, event_type: str, handler: Callable) -> None:
        """Register an event handler.

        Args:
            event_type: Type of event (e.g., 'click', 'moveend')
            handler: Callback function to handle the event
        """
        if event_type not in self._event_handlers:
            self._event_handlers[event_type] = []
        self._event_handlers[event_type].append(handler)

    def off_map_event(self, event_type: str, handler: Callable | None = None) -> None:
        """Unregister an event handler.

        Args:
            event_type: Type of event
            handler: Specific handler to remove. If None, removes all handlers.
        """
        if event_type in self._event_handlers:
            if handler is None:
                del self._event_handlers[event_type]
            else:
                self._event_handlers[event_type] = [
                    h for h in self._event_handlers[event_type] if h != handler
                ]

    def set_center(self, lng: float, lat: float) -> None:
        """Set the map center.

        Args:
            lng: Longitude
            lat: Latitude
        """
        self.center = [lng, lat]

    def set_zoom(self, zoom: float) -> None:
        """Set the map zoom level.

        Args:
            zoom: Zoom level
        """
        self.zoom = zoom

    def fly_to(
        self,
        lng: float,
        lat: float,
        zoom: float | None = None,
        duration: int = 2000,
    ) -> None:
        """Fly to a location with animation.

        Args:
            lng: Longitude
            lat: Latitude
            zoom: Optional zoom level. When omitted, the current zoom is kept.
            duration: Animation duration in milliseconds
        """
        kwargs: dict[str, Any] = {"duration": duration}
        if zoom is not None:
            kwargs["zoom"] = zoom
        self.call_js_method("flyTo", lng, lat, **kwargs)

    def fit_bounds(
        self,
        bounds: list[Any],
        padding: int = 50,
        duration: int = 1000,
    ) -> None:
        """Fit the map to the given bounds.

        Args:
            bounds: Bounds as ``[west, south, east, north]`` or
                ``[[west, south], [east, north]]``.
            padding: Padding in pixels
            duration: Animation duration in milliseconds
        """
        norm_bounds = _normalize_bounds(bounds)
        self.call_js_method(
            "fitBounds", norm_bounds, padding=padding, duration=duration
        )

    def set_state(self, sync_data: dict[str, Any]) -> None:
        if "current_zoom" in sync_data:
            prev_ready = getattr(self, "_has_current_zoom", False)
            object.__setattr__(self, "_has_current_zoom", True)
            try:
                super().set_state(sync_data)
            except Exception:
                object.__setattr__(self, "_has_current_zoom", prev_ready)
                raise
            return
        super().set_state(sync_data)

    def __setattr__(self, name: str, value: Any) -> None:
        if name == "current_zoom":
            prev_ready = getattr(self, "_has_current_zoom", False)
            object.__setattr__(self, "_has_current_zoom", True)
            try:
                super().__setattr__(name, value)
            except Exception:
                object.__setattr__(self, "_has_current_zoom", prev_ready)
                raise
            return
        super().__setattr__(name, value)

    def _resolved_zoom(self) -> float:
        """Return observed ``current_zoom`` once synced, else initial ``zoom``."""
        if getattr(self, "_has_current_zoom", False):
            return float(self.current_zoom)
        return float(self.zoom)

    @property
    def viewstate(self) -> ViewState:
        """Get current view state."""
        return {
            "center": list(self.current_center or self.center),
            "zoom": self._resolved_zoom(),
            "bounds": list(self.current_bounds),
        }

    def _generate_html_template(self) -> str:
        """Generate HTML template for standalone export.

        Override in subclasses for library-specific templates.
        """
        raise NotImplementedError("Subclasses must implement _generate_html_template")

    def _read_local_asset(self, attr: str) -> str:
        """Read the class-level local static asset for offline HTML export."""
        cls_val = self._get_declared_asset(attr)
        if cls_val is not None:
            if isinstance(cls_val, Path):
                return cls_val.read_text(encoding="utf-8")
            path = getattr(cls_val, "_path", None)
            if isinstance(path, Path):
                return path.read_text(encoding="utf-8")
            if isinstance(cls_val, str):
                return cls_val
        inst_val = getattr(self, attr, "") or ""
        if isinstance(inst_val, Path):
            return inst_val.read_text(encoding="utf-8")
        return str(inst_val)

    def _generate_bundle_html(self, state: dict[str, Any]) -> str:
        """Build a standalone HTML page powered by this widget's built bundle.

        Embeds the widget's real ESM JavaScript and CSS bundles together with a
        lightweight mock anywidget model initialized from ``state``, so exported
        pages support every method and feature the live widget supports.

        Args:
            state: Serialized widget state dictionary (exposed as ``const state``).

        Returns:
            Complete HTML document string with ``{{title}}`` placeholder.
        """
        export_use_cdn = self._html_export_cdn
        export_cdn_url = self._html_export_cdn_url
        if export_use_cdn is True:
            effective_url = (
                export_cdn_url if export_cdn_url is not None else self._cdn_url
            )
            cdn_enabled, base = resolve_cdn_settings(
                use_cdn=True,
                cdn_url=effective_url,
            )
            cdn_esm = self._build_cdn_loader(base) if cdn_enabled else None
            if cdn_esm is not None:
                esm_code = cdn_esm
                css_code = ""
            else:
                esm_code = self._read_local_asset("_esm")
                css_code = self._read_local_asset("_css")
        elif export_use_cdn is False:
            esm_code = self._read_local_asset("_esm")
            css_code = self._read_local_asset("_css")
        else:
            esm_code = getattr(self, "_esm", "") or ""
            if isinstance(esm_code, Path):
                esm_code = esm_code.read_text(encoding="utf-8")
            css_code = getattr(self, "_css", "") or ""
            if isinstance(css_code, Path):
                css_code = css_code.read_text(encoding="utf-8")

        safe_esm = re.sub(
            r"</script", r"<\\/script", str(esm_code), flags=re.IGNORECASE
        )
        safe_css = re.sub(r"</style", r"<\\/style", str(css_code), flags=re.IGNORECASE)
        state_json = json_for_script(state)

        style_block = f"\n    <style>{safe_css}</style>" if safe_css else ""

        return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{{{{title}}}}</title>
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        html, body {{ width: 100%; height: 100%; overflow: hidden; }}
        #map {{ position: absolute; top: 0; bottom: 0; left: 0; right: 0; width: 100%; height: 100%; }}
    </style>{style_block}
</head>
<body>
    <div id="map"></div>
    <script>
        const state = {state_json};

        function createStandaloneModel(initialState) {{
            const store = new Map();
            for (const [k, v] of Object.entries(initialState || {{}})) {{
                store.set(k, v);
            }}
            const aliasMap = {{
                _js_calls: 'js_calls',
                _layers: 'layers',
                _sources: 'sources',
                _controls: 'controls',
                _draw_data: 'draw_data',
                _plugins: 'plugins',
                _queried_features: 'queried_features',
                _deck_layers: 'deckLayers',
            }};
            for (const [traitKey, stateKey] of Object.entries(aliasMap)) {{
                if (!store.has(traitKey) && stateKey in initialState) {{
                    store.set(traitKey, initialState[stateKey]);
                }}
            }}
            store.set('width', '100%');
            store.set('height', '100%');
            if (!store.has('_js_events')) store.set('_js_events', []);

            const listeners = new Map();
            return {{
                get(key) {{
                    return store.get(key);
                }},
                set(key, value) {{
                    store.set(key, value);
                    const cbs = listeners.get('change:' + key);
                    if (cbs) {{
                        for (const cb of cbs.slice()) {{
                            try {{ cb(); }} catch (err) {{ console.error(err); }}
                        }}
                    }}
                }},
                save_changes() {{}},
                send() {{}},
                on(event, callback) {{
                    if (!listeners.has(event)) listeners.set(event, []);
                    listeners.get(event).push(callback);
                }},
                off(event, callback) {{
                    if (!callback) {{
                        listeners.delete(event);
                    }} else {{
                        const cbs = listeners.get(event);
                        if (cbs) listeners.set(event, cbs.filter((cb) => cb !== callback));
                    }}
                }},
            }};
        }}
    </script>
    <script id="anymap-bundle" type="text/plain">{safe_esm}</script>
    <script type="module">
        const model = createStandaloneModel(state);
        const bundleEl = document.getElementById('anymap-bundle');
        const bundleCode = bundleEl ? bundleEl.textContent : '';
        const blob = new Blob([bundleCode], {{ type: 'text/javascript' }});
        const blobUrl = URL.createObjectURL(blob);
        try {{
            const mod = await import(blobUrl);
            const widget = mod.default || mod;
            if (widget && typeof widget.render === 'function') {{
                await widget.render({{ model, el: document.getElementById('map') }});
            }}
        }} finally {{
            URL.revokeObjectURL(blobUrl);
        }}
    </script>
</body>
</html>"""

    def to_html(
        self,
        filepath: str | Path | None = None,
        title: str = "Interactive Map",
        use_cdn: bool | None = None,
        cdn_url: str | None = None,
    ) -> str | None:
        """Export map to standalone HTML file.

        Args:
            filepath: Path to save the HTML file. If None, returns HTML string.
            title: Title for the HTML page.
            use_cdn: Override whether the exported HTML loads the anymap-ts
                JS/CSS bundle from CDN (``True``, small file) or embeds the
                anymap-ts bundle inline (``False``). When ``None`` (default),
                inherits the widget's own CDN mode (including global
                ``set_cdn(True)`` or ``ANYMAP_USE_CDN``); pass ``use_cdn=False``
                to embed the anymap-ts bundle inline regardless of global CDN
                settings. Note that backend runtime dependencies (such as Mapbox
                GL JS) and remote map tiles or data may still require network
                access.
            cdn_url: Optional custom CDN base URL for the export. Providing
                ``cdn_url`` enables CDN export unless ``use_cdn=False``.

        Returns:
            HTML string if filepath is None, otherwise None.
        """
        cleaned_cdn_url: str | None = None
        if cdn_url is not None:
            stripped = cdn_url.strip()
            if stripped:
                cleaned_cdn_url = "/" if stripped == "/" else stripped.rstrip("/")
        if use_cdn is None and cleaned_cdn_url is not None:
            use_cdn = True
        elif use_cdn is None and cleaned_cdn_url is None:
            # Avoid baking an ephemeral localhost static server URL into saved HTML
            inherited_url = self._cdn_url or ""
            if re.match(
                r"^https?://(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?(?:/|$)",
                inherited_url,
                re.IGNORECASE,
            ):
                use_cdn = False
        prev_cdn = self._html_export_cdn
        prev_url = self._html_export_cdn_url
        self._html_export_cdn = use_cdn
        self._html_export_cdn_url = cleaned_cdn_url
        try:
            html = self._generate_html_template()
        finally:
            self._html_export_cdn = prev_cdn
            self._html_export_cdn_url = prev_url
        html = html.replace("{{title}}", html_lib.escape(title), 1)

        if filepath:
            Path(filepath).write_text(html, encoding="utf-8")
            return None
        return html

    def to_image(
        self,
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
        """Export this map to a static PNG/JPEG/WEBP image via headless Chromium."""
        from .export import export_map_image

        return export_map_image(
            self,
            filepath=filepath,
            width=width,
            height=height,
            dpi=dpi,
            title=title,
            subtitle=subtitle,
            legend_items=legend_items,
            legend_title=legend_title,
            north_arrow=north_arrow,
            scale_bar=scale_bar,
            attribution=attribution,
            wait_ms=wait_ms,
            use_cdn=use_cdn,
            cdn_url=cdn_url,
        )

    def to_pdf(
        self,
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
        """Export this map to a publication-ready PDF layout."""
        from .export import export_map_pdf

        return export_map_pdf(
            self,
            filepath=filepath,
            width=width,
            height=height,
            dpi=dpi,
            title=title,
            subtitle=subtitle,
            legend_items=legend_items,
            legend_title=legend_title,
            north_arrow=north_arrow,
            scale_bar=scale_bar,
            attribution=attribution,
            wait_ms=wait_ms,
            use_cdn=use_cdn,
            cdn_url=cdn_url,
        )

    # -------------------------------------------------------------------------
    # Declarative Project Serialization (to_dict / from_dict / save / load)
    # -------------------------------------------------------------------------

    @classmethod
    def _backend_name(cls) -> str:
        """Canonical lowercase backend name for project serialization."""
        name = cls.__name__.lower()
        for suffix in ("map", "viewer", "widget"):
            if name.endswith(suffix) and len(name) > len(suffix):
                name = name[: -len(suffix)]
                break
        return name

    def to_dict(self, include_calls: bool = True) -> dict[str, Any]:
        """Serialize the map widget to a versioned declarative specification.

        Credentials such as GeoAgent ``apiKeys``, Earth Engine tokens, and API
        keys embedded in tile URLs are redacted before serialization.

        Args:
            include_calls: Include compacted replay calls so backend-specific
                overlays and plugins round-trip faithfully.

        Returns:
            Dictionary conforming to ``schema_version == "1.0"``.
        """
        resolved_zoom = self._resolved_zoom()
        spec: dict[str, Any] = {
            "schema_version": "1.0",
            "backend": self._backend_name(),
            "center": list(self.current_center or self.center),
            "zoom": resolved_zoom,
            "width": str(self.width),
            "height": str(self.height),
            "layers": _redact_sensitive_mapping(dict(self._layers)),
            "sources": _redact_sensitive_mapping(dict(self._sources)),
            "controls": _redact_sensitive_mapping(dict(self._controls)),
        }
        if self.style:
            spec["style"] = (
                _redact_url_secrets(self.style)
                if isinstance(self.style, str)
                else _redact_sensitive_mapping(self.style)
            )
        if hasattr(self, "bearing"):
            spec["bearing"] = float(getattr(self, "bearing", 0.0))
        if hasattr(self, "pitch"):
            spec["pitch"] = float(getattr(self, "pitch", 0.0))

        # Persist declarative backend-specific traits while strictly skipping secrets
        secret_set = set(self._secret_traits)
        serialized_traits: dict[str, Any] = {}
        for trait_name in self._serialized_traits:
            if trait_name in secret_set or not hasattr(self, trait_name):
                continue
            val = getattr(self, trait_name)
            serialized_traits[trait_name] = _redact_sensitive_value(val)
        for trait_name in self._url_traits:
            if trait_name in secret_set or not hasattr(self, trait_name):
                continue
            val = getattr(self, trait_name)
            serialized_traits[trait_name] = _redact_url_secrets(val)
        if serialized_traits:
            spec["traits"] = serialized_traits

        if include_calls:
            spec["js_calls"] = _redact_calls(self._get_export_js_calls())
        return spec

    _DISALLOWED_REPLAY_METHODS: frozenset[str] = frozenset(
        {"loadPlugin", "addScript", "evalScript"}
    )

    @classmethod
    def from_dict(
        cls,
        spec: dict[str, Any],
        *,
        allow_plugins: bool = False,
    ) -> MapWidget:
        """Reconstruct a map widget from a specification produced by :meth:`to_dict`.

        Project files should be treated as trusted input. By default, arbitrary
        code-loading replay methods such as ``loadPlugin`` are refused unless
        ``allow_plugins=True`` is passed explicitly.

        When invoked directly on :class:`MapWidget`, resolves the target
        backend class from ``spec["backend"]``.
        """
        if not isinstance(spec, dict):
            raise ValueError("Map spec must be a dictionary")

        target_cls: type[MapWidget] = cls
        if cls is MapWidget:
            backend = str(spec.get("backend", "maplibre")).lower()
            from . import (
                ArcGISMap,
                AzureMapsMap,
                CesiumMap,
                D3GeoMap,
                DeckGLMap,
                EChartsMap,
                GeoLibreMap,
                GlobeGLMap,
                GoogleMapsMap,
                KeplerGLMap,
                LeafletMap,
                MapboxMap,
                MapLibreMap,
                OpenLayersMap,
                PotreeViewer,
                RustGISMap,
            )

            registry: dict[str, type[MapWidget]] = {
                "maplibre": MapLibreMap,
                "mapbox": MapboxMap,
                "leaflet": LeafletMap,
                "openlayers": OpenLayersMap,
                "deckgl": DeckGLMap,
                "cesium": CesiumMap,
                "keplergl": KeplerGLMap,
                "potree": PotreeViewer,
                "geolibre": GeoLibreMap,
                "googlemaps": GoogleMapsMap,
                "rustgis": RustGISMap,
                "arcgis": ArcGISMap,
                "d3geo": D3GeoMap,
                "globegl": GlobeGLMap,
                "azuremaps": AzureMapsMap,
                "echarts": EChartsMap,
            }
            if backend not in registry:
                raise ValueError(f"Unknown backend in spec: {backend!r}")
            target_cls = registry[backend]
            if target_cls.from_dict.__func__ is not MapWidget.from_dict.__func__:  # type: ignore[attr-defined]
                return target_cls.from_dict(spec, allow_plugins=allow_plugins)

        init_kwargs: dict[str, Any] = {}
        if "width" in spec:
            init_kwargs["width"] = spec["width"]
        if "height" in spec:
            init_kwargs["height"] = spec["height"]
        if target_cls.__name__ != "PotreeViewer":
            if "center" in spec and spec["center"]:
                init_kwargs["center"] = tuple(spec["center"][:2])
            if "zoom" in spec and spec["zoom"] is not None:
                init_kwargs["zoom"] = float(spec["zoom"])
            if "style" in spec and target_cls.__name__ in ("MapLibreMap", "MapboxMap"):
                init_kwargs["style"] = spec["style"]
            if "bearing" in spec and hasattr(target_cls, "bearing"):
                init_kwargs["bearing"] = float(spec["bearing"])
            if "pitch" in spec and hasattr(target_cls, "pitch"):
                init_kwargs["pitch"] = float(spec["pitch"])
        if target_cls._from_dict_disable_default_controls or target_cls.__name__ in (
            "MapLibreMap",
            "MapboxMap",
        ):
            init_kwargs["controls"] = {}

        widget = target_cls(**init_kwargs)
        secret_set = set(target_cls._secret_traits)
        raw_saved_traits = spec.get("traits")
        saved_traits: dict[str, Any] = (
            raw_saved_traits if isinstance(raw_saved_traits, dict) else {}
        )
        for trait_name in (*target_cls._serialized_traits, *target_cls._url_traits):
            if trait_name in secret_set or not hasattr(widget, trait_name):
                continue
            if trait_name in saved_traits:
                raw_val = saved_traits[trait_name]
            elif trait_name in spec:
                raw_val = spec[trait_name]
            else:
                continue
            if isinstance(raw_val, dict):
                setattr(widget, trait_name, dict(raw_val))
            elif isinstance(raw_val, list):
                setattr(widget, trait_name, list(raw_val))
            else:
                setattr(widget, trait_name, raw_val)
        if spec.get("sources"):
            widget._sources = dict(spec["sources"])
        if spec.get("layers"):
            widget._layers = dict(spec["layers"])
            # Advance _id_counter past any restored auto-generated suffixes so
            # subsequent unnamed layers never collide with restored layer IDs.
            for restored_id in widget._layers:
                m_suffix = re.search(r"[-_](\d+)$", str(restored_id))
                if m_suffix:
                    widget._id_counter = max(
                        widget._id_counter, int(m_suffix.group(1)) + 1
                    )
        if spec.get("controls"):
            widget._controls = dict(spec["controls"])
        for call in spec.get("js_calls") or []:
            if isinstance(call, dict) and "method" in call:
                method = str(call["method"])
                if not allow_plugins and method in cls._DISALLOWED_REPLAY_METHODS:
                    raise ValueError(
                        f"Refusing to replay code-loading method {method!r} from "
                        "project spec. Pass allow_plugins=True only for trusted specs."
                    )
                call_args = list(call.get("args") or [])
                call_kwargs = dict(call.get("kwargs") or {})
                # Advance _id_counter past restored marker IDs (which are not in _layers).
                if method == "addMarker" and "id" in call_kwargs:
                    m_marker = re.search(r"[-_](\d+)$", str(call_kwargs["id"]))
                    if m_marker:
                        widget._id_counter = max(
                            widget._id_counter, int(m_marker.group(1)) + 1
                        )
                b64_bufs = call_kwargs.pop("buffersBase64", None)
                if isinstance(b64_bufs, list) and b64_bufs:
                    decoded = [base64.b64decode(str(s)) for s in b64_bufs]
                    widget.call_js_method_binary(
                        method, decoded, *call_args, **call_kwargs
                    )
                else:
                    widget.call_js_method(method, *call_args, **call_kwargs)
        return widget

    def save(self, filepath: str | Path, include_calls: bool = True) -> Path:
        """Save this map's declarative specification to JSON or YAML.

        Args:
            filepath: Output file path (``.json``, ``.yaml``, or ``.yml``).
            include_calls: Whether to include compacted JS replay calls.

        Returns:
            Resolved output :class:`pathlib.Path`.
        """
        path = Path(filepath)
        spec = self.to_dict(include_calls=include_calls)
        suffix = path.suffix.lower()
        if suffix in (".yaml", ".yml"):
            try:
                import yaml
            except ImportError as exc:
                raise ImportError(
                    "PyYAML is required to save YAML specs: pip install pyyaml"
                ) from exc
            path.write_text(yaml.safe_dump(spec, sort_keys=False), encoding="utf-8")
        else:
            path.write_text(json.dumps(spec, indent=2), encoding="utf-8")
        return path

    @classmethod
    def load(
        cls,
        filepath: str | Path,
        *,
        allow_plugins: bool = False,
    ) -> MapWidget:
        """Load a map widget from a JSON or YAML project file.

        Project files should be treated as trusted input. Pass
        ``allow_plugins=True`` only when loading a trusted project that
        contains custom JS plugin calls.
        """
        path = Path(filepath)
        text = path.read_text(encoding="utf-8")
        suffix = path.suffix.lower()
        if suffix in (".yaml", ".yml"):
            try:
                import yaml
            except ImportError as exc:
                raise ImportError(
                    "PyYAML is required to load YAML specs: pip install pyyaml"
                ) from exc
            spec = yaml.safe_load(text)
        else:
            spec = json.loads(text)
        return cls.from_dict(spec, allow_plugins=allow_plugins)

    def to_geolibre_project(self, name: str = "anymap-ts project") -> dict[str, Any]:
        """Export map view and layers as a ``.geolibre.json`` project dictionary."""
        center = list(self.current_center or self.center)
        zoom = self._resolved_zoom()
        # Index inline GeoJSON payloads captured in replay calls by layer/source ID
        inline_geojson: dict[str, Any] = {}
        for call in self._get_compacted_js_calls():
            method = call.get("method", "")
            kw = call.get("kwargs") or {}
            if method in ("addGeoJSON", "addVector", "addSource") and "data" in kw:
                target = kw.get("name") or kw.get("id") or kw.get("sourceId")
                if isinstance(target, str) and target:
                    inline_geojson[target] = kw["data"]

        geolibre_layers: list[dict[str, Any]] = []
        for layer_id, cfg in self._layers.items():
            if not isinstance(cfg, dict):
                continue
            entry: dict[str, Any] = {
                "id": layer_id,
                "name": str(cfg.get("name") or layer_id),
                "type": str(cfg.get("type") or "geojson"),
                "visible": bool(cfg.get("visible", True)),
                "opacity": float(cfg.get("opacity", 1.0)),
            }
            src_name = cfg.get("source")
            if isinstance(src_name, str) and src_name in self._sources:
                src = self._sources[src_name]
                if isinstance(src, dict):
                    if "data" in src:
                        entry["data"] = _redact_sensitive_value(src["data"])
                    if "tiles" in src:
                        entry["tiles"] = _redact_url_secrets(src["tiles"])
            if "data" not in entry and layer_id in inline_geojson:
                entry["data"] = _redact_sensitive_value(inline_geojson[layer_id])
            elif (
                "data" not in entry
                and isinstance(src_name, str)
                and src_name in inline_geojson
            ):
                entry["data"] = _redact_sensitive_value(inline_geojson[src_name])
            if isinstance(cfg.get("paint"), dict):
                entry["style"] = _redact_sensitive_mapping(dict(cfg["paint"]))
            elif isinstance(cfg.get("style"), dict):
                entry["style"] = _redact_sensitive_mapping(dict(cfg["style"]))
            geolibre_layers.append(entry)

        view_state = {
            "center": center,
            "zoom": zoom,
            "bearing": float(getattr(self, "bearing", 0.0)),
            "pitch": float(getattr(self, "pitch", 0.0)),
        }
        basemap_name = getattr(self, "style", None)
        if not isinstance(basemap_name, str):
            basemap_name = "CartoDB.Positron"
        return {
            "version": "1.0",
            "name": name,
            "metadata": {
                "generator": "anymap-ts",
                "backend": type(self).__name__,
            },
            "renderer": "maplibre",
            "basemap": _redact_url_secrets(basemap_name),
            "view": view_state,
            "camera": dict(view_state),
            "layers": geolibre_layers,
        }
