"""Lightweight zero-dependency JSON-RPC 2.0 MCP server for anymap-ts."""

from __future__ import annotations

import json
import sys
from typing import Any

from .ai_control import ACTION_SCHEMAS, apply_action, describe_state


class MapMcpServer:
    """Model Context Protocol (MCP) JSON-RPC 2.0 server managing live map widgets."""

    PROTOCOL_VERSION = "2024-11-05"

    def __init__(self, initial_maps: dict[str, Any] | None = None) -> None:
        self.maps: dict[str, Any] = dict(initial_maps or {})

    def list_tools(self) -> list[dict[str, Any]]:
        """Return MCP tool definitions exposed by this server."""
        return [
            {
                "name": "create_map",
                "description": "Create a new named map widget (maplibre, deckgl, leaflet, openlayers, cesium).",
                "inputSchema": {
                    "type": "object",
                    "required": ["map_id"],
                    "properties": {
                        "map_id": {"type": "string"},
                        "backend": {"type": "string", "default": "maplibre"},
                        "center": {"type": "array", "items": {"type": "number"}},
                        "zoom": {"type": "number"},
                    },
                },
            },
            {
                "name": "describe_map_state",
                "description": "Inspect sanitized camera, layer, control, and selection state of a map.",
                "inputSchema": {
                    "type": "object",
                    "required": ["map_id"],
                    "properties": {"map_id": {"type": "string"}},
                },
            },
            {
                "name": "list_map_actions",
                "description": "Return the formal JSON schemas for all supported typed map actions.",
                "inputSchema": {"type": "object", "properties": {}},
            },
            {
                "name": "apply_map_action",
                "description": "Validate and apply a typed map action (fly_to, add_basemap, add_geojson, set_opacity, etc.).",
                "inputSchema": {
                    "type": "object",
                    "required": ["map_id", "action"],
                    "properties": {
                        "map_id": {"type": "string"},
                        "action": {"type": "object"},
                    },
                },
            },
            {
                "name": "export_map_html",
                "description": "Export a named map to standalone HTML.",
                "inputSchema": {
                    "type": "object",
                    "required": ["map_id"],
                    "properties": {
                        "map_id": {"type": "string"},
                        "title": {"type": "string"},
                    },
                },
            },
        ]

    def _create_backend(
        self,
        backend: str,
        center: list[float] | None = None,
        zoom: float | None = None,
    ) -> Any:
        from . import CesiumMap, DeckGLMap, LeafletMap, MapLibreMap, OpenLayersMap

        registry: dict[str, type[Any]] = {
            "maplibre": MapLibreMap,
            "deckgl": DeckGLMap,
            "leaflet": LeafletMap,
            "openlayers": OpenLayersMap,
            "cesium": CesiumMap,
        }
        cls = registry.get(backend.strip().lower())
        if cls is None:
            raise ValueError(
                f"Unknown backend {backend!r}. Choose from {sorted(registry)}"
            )
        kwargs: dict[str, Any] = {}
        if center is not None:
            kwargs["center"] = list(center)
        if zoom is not None:
            kwargs["zoom"] = float(zoom)
        return cls(**kwargs)

    def call_tool(
        self, name: str, arguments: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Dispatch a named MCP tool call and return a JSON-serializable result."""
        args = dict(arguments or {})
        if name == "list_map_actions":
            return {"actions": ACTION_SCHEMAS}

        if name == "create_map":
            map_id = str(args["map_id"])
            widget = self._create_backend(
                backend=str(args.get("backend", "maplibre")),
                center=args.get("center"),
                zoom=args.get("zoom"),
            )
            self.maps[map_id] = widget
            return {"map_id": map_id, "state": describe_state(widget)}

        map_id = str(args.get("map_id", ""))
        if map_id not in self.maps:
            raise ValueError(
                f"Map {map_id!r} not found. Active maps: {sorted(self.maps)}"
            )
        widget = self.maps[map_id]

        if name == "describe_map_state":
            return describe_state(widget)
        if name == "apply_map_action":
            return apply_action(widget, args["action"])
        if name == "export_map_html":
            html_text = widget.to_html(title=str(args.get("title", map_id))) or ""
            return {"map_id": map_id, "html_length": len(html_text), "html": html_text}

        raise ValueError(f"Unknown MCP tool: {name!r}")

    def handle_request(self, message: Any) -> dict[str, Any] | None:
        """Process a single JSON-RPC 2.0 MCP request and return the response dict."""
        if not isinstance(message, dict):
            return {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32600, "message": "Invalid Request"},
            }
        has_id = "id" in message
        req_id = message.get("id")
        method = message.get("method")
        params = message.get("params") or {}

        # JSON-RPC 2.0 notifications (requests omitting "id") must not receive a response
        if not has_id or (
            req_id is None and str(method or "").startswith("notifications/")
        ):
            return None

        try:
            if method == "initialize":
                result: Any = {
                    "protocolVersion": self.PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "anymap-ts-mcp", "version": "1.0.0"},
                }
            elif method == "tools/list":
                result = {"tools": self.list_tools()}
            elif method == "tools/call":
                tool_name = str(params.get("name", ""))
                tool_args = params.get("arguments") or {}
                payload = self.call_tool(tool_name, tool_args)
                if tool_name == "export_map_html" and "html" in payload:
                    result = {
                        "content": [{"type": "text", "text": str(payload["html"])}],
                        "structuredContent": {
                            "map_id": payload["map_id"],
                            "html_length": payload["html_length"],
                        },
                    }
                else:
                    result = {
                        "content": [{"type": "text", "text": json.dumps(payload)}],
                        "structuredContent": payload,
                    }
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32000, "message": str(exc)},
            }

    def serve_stdio(self) -> None:
        """Run a line-delimited JSON-RPC 2.0 loop on stdin/stdout."""
        for line in sys.stdin:
            stripped = line.strip()
            if not stripped:
                continue
            try:
                msg = json.loads(stripped)
            except json.JSONDecodeError as exc:
                err = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                }
                sys.stdout.write(json.dumps(err) + "\n")
                sys.stdout.flush()
                continue
            resp = self.handle_request(msg)
            if resp is not None:
                sys.stdout.write(json.dumps(resp) + "\n")
                sys.stdout.flush()


__all__ = ["MapMcpServer"]
