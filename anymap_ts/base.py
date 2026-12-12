"""Base MapWidget class for all map implementations."""

from __future__ import annotations

import html as html_lib
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import anywidget
import traitlets

from .cdn import (
    build_cdn_esm,
    extract_static_filename,
    resolve_cdn_settings,
)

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


class MapWidget(anywidget.AnyWidget):
    """Base class for interactive map widgets.

    This class provides the core functionality for Python-JavaScript communication
    using anywidget's traitlet synchronization system.
    """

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

        super().__init__(**kwargs)
        self._event_handlers: dict[str, list[Callable]] = {}
        self._id_counter: int = 0
        self.observe(self._handle_js_events, names=["_js_events"])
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
            pending = [call for call in self._js_calls if call.get("id", 0) > after_id]
            # Views buffering live commands need an end-of-replay signal
            # even when the Python log is empty.
            if pending or content.get("reply_if_empty"):
                self.send({"type": "js_calls_replay", "calls": pending})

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
        json.dumps(call)
        self._js_method_counter = next_id
        return call

    def call_js_method(self, method: str, *args, **kwargs) -> None:
        """Queue and send a JavaScript method call.

        Args:
            method: Name of the JavaScript method to call
            *args: Positional arguments for the method
            **kwargs: Keyword arguments for the method
        """
        call = self._build_js_call(method, args, kwargs)
        self._js_calls.append(call)
        self.send({"type": "js_call", "call": call})

    def _call_js_method_ephemeral(self, method: str, *args, **kwargs) -> None:
        """Send a one-shot JavaScript call without adding it to the replay log.

        Used for interactive query methods (such as ``getDrawData``) that
        should not replay when the widget is redisplayed or exported.
        """
        call = self._build_js_call(method, args, kwargs)
        self.send({"type": "js_call", "call": call})

    def on_map_event(self, event_type: str, handler: Callable) -> None:
        """Register an event handler.

        Args:
            event_type: Type of event (e.g., 'click', 'moveend')
            handler: Callback function to handle the event
        """
        if event_type not in self._event_handlers:
            self._event_handlers[event_type] = []
        self._event_handlers[event_type].append(handler)

    def off_map_event(
        self, event_type: str, handler: Callable | None = None
    ) -> None:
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
            bounds: [west, south, east, north] bounds
            padding: Padding in pixels
            duration: Animation duration in milliseconds
        """
        self.call_js_method("fitBounds", bounds, padding=padding, duration=duration)

    @property
    def viewstate(self) -> dict[str, Any]:
        """Get current view state."""
        return {
            "center": self.current_center or self.center,
            "zoom": self.current_zoom or self.zoom,
            "bounds": self.current_bounds,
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
