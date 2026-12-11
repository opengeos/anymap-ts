"""Base MapWidget class for all map implementations."""

from __future__ import annotations

import html as html_lib
import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

import anywidget
import traitlets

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


def json_for_script(value: Any, indent: Optional[int] = 2) -> str:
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
    _js_calls = traitlets.List([])
    _js_method_counter = traitlets.Int(0)

    # Events from JavaScript
    _js_events = traitlets.List([]).tag(sync=True)

    # State persistence for layers, sources, and controls (Python-owned)
    _layers = traitlets.Dict({}).tag(sync=True)
    _sources = traitlets.Dict({}).tag(sync=True)
    _controls = traitlets.Dict({}).tag(sync=True)

    # Interaction state
    clicked = traitlets.Dict({}).tag(sync=True)
    current_bounds = traitlets.List([]).tag(sync=True)
    current_center = traitlets.List([]).tag(sync=True)
    current_zoom = traitlets.Float(0.0).tag(sync=True)

    # Plugin registry: {name: {name, js_url, js_code, css_url, css_code, module, init_function, config}}
    _plugins = traitlets.Dict({}).tag(sync=True)

    # Drawing data
    _draw_data = traitlets.Dict({}).tag(sync=True)

    # Queried features (set by JS query methods)
    _queried_features = traitlets.Dict({}).tag(sync=True)

    def __init__(self, **kwargs):
        """Initialize the MapWidget.

        Args:
            **kwargs: Additional widget arguments
        """
        super().__init__(**kwargs)
        self._event_handlers: Dict[str, List[Callable]] = {}
        self._id_counter: int = 0
        self.observe(self._handle_js_events, names=["_js_events"])
        self.on_msg(self._handle_custom_msg)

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

    def _handle_custom_msg(
        self, widget: Any, content: Any, buffers: Any = None
    ) -> None:
        """Handle custom messages sent from a mounted frontend view."""
        if not isinstance(content, dict):
            return
        msg_type = content.get("type")
        if msg_type == "request_replay":
            after_id = content.get("after_id", 0)
            if not isinstance(after_id, (int, float)):
                after_id = 0
            pending = [call for call in self._js_calls if call.get("id", 0) > after_id]
            if pending:
                self.send({"type": "js_calls_replay", "calls": pending})

    def _handle_js_events(self, change: Dict[str, Any]) -> None:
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
        self, method: str, args: Tuple[Any, ...], kwargs: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Validate and construct a JSON-serializable JS call envelope."""
        call = {
            "id": self._js_method_counter + 1,
            "method": method,
            "args": list(args),
            "kwargs": kwargs,
        }
        # Validate JSON serializability upfront so one unserializable argument
        # raises immediately instead of poisoning the replay log or comm sync.
        json.dumps(call)
        self._js_method_counter = call["id"]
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
        self, event_type: str, handler: Optional[Callable] = None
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
        zoom: Optional[float] = None,
        duration: int = 2000,
    ) -> None:
        """Fly to a location with animation.

        Args:
            lng: Longitude
            lat: Latitude
            zoom: Optional zoom level. When omitted, the current zoom is kept.
            duration: Animation duration in milliseconds
        """
        kwargs: Dict[str, Any] = {"duration": duration}
        if zoom is not None:
            kwargs["zoom"] = zoom
        self.call_js_method("flyTo", lng, lat, **kwargs)

    def fit_bounds(
        self,
        bounds: List[float],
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
    def viewstate(self) -> Dict[str, Any]:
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

    def _generate_bundle_html(self, state: Dict[str, Any]) -> str:
        """Build a standalone HTML page powered by this widget's built bundle.

        Embeds the widget's real ESM JavaScript and CSS bundles together with a
        lightweight mock anywidget model initialized from ``state``, so exported
        pages support every method and feature the live widget supports.

        Args:
            state: Serialized widget state dictionary (exposed as ``const state``).

        Returns:
            Complete HTML document string with ``{{title}}`` placeholder.
        """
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
        filepath: Optional[Union[str, Path]] = None,
        title: str = "Interactive Map",
    ) -> Optional[str]:
        """Export map to standalone HTML file.

        Args:
            filepath: Path to save the HTML file. If None, returns HTML string.
            title: Title for the HTML page.

        Returns:
            HTML string if filepath is None, otherwise None.
        """
        html = self._generate_html_template()
        html = html.replace("{{title}}", html_lib.escape(title), 1)

        if filepath:
            Path(filepath).write_text(html, encoding="utf-8")
            return None
        return html
