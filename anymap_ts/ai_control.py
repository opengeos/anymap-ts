"""Typed, schema-validated AI and automation control surface for anymap-ts widgets."""

from __future__ import annotations

import inspect
import math
from typing import Any

from .utils import get_choropleth_colors

ACTION_SCHEMAS: dict[str, dict[str, Any]] = {
    "fly_to": {
        "description": "Animate map camera to target longitude, latitude, and optional zoom/pitch/bearing.",
        "required": ["lng", "lat"],
        "properties": {
            "lng": {"type": "number", "minimum": -180, "maximum": 180},
            "lat": {"type": "number", "minimum": -90, "maximum": 90},
            "zoom": {"type": "number", "minimum": 0, "maximum": 24},
            "pitch": {"type": "number", "minimum": 0, "maximum": 85},
            "bearing": {"type": "number", "minimum": -360, "maximum": 360},
        },
    },
    "fit_bounds": {
        "description": "Fit viewport to [west, south, east, north] WGS84 bounding box.",
        "required": ["bounds"],
        "properties": {
            "bounds": {"type": "array", "minItems": 4, "maxItems": 4},
            "padding": {"type": "number", "minimum": 0},
        },
    },
    "add_basemap": {
        "description": "Add a named xyzservices/Carto/OSM basemap layer.",
        "required": ["basemap"],
        "properties": {
            "basemap": {"type": "string"},
        },
    },
    "add_geojson": {
        "description": "Add a GeoJSON FeatureCollection or Feature layer.",
        "required": ["data"],
        "properties": {
            "data": {"type": "object"},
            "name": {"type": "string"},
            "layer_type": {"type": "string"},
            "paint": {"type": "object"},
            "fit_bounds": {"type": "boolean"},
        },
    },
    "set_visibility": {
        "description": "Toggle layer visibility by layer ID.",
        "required": ["layer_id", "visible"],
        "properties": {
            "layer_id": {"type": "string"},
            "visible": {"type": "boolean"},
        },
    },
    "set_opacity": {
        "description": "Set scalar layer opacity in [0.0, 1.0].",
        "required": ["layer_id", "opacity"],
        "properties": {
            "layer_id": {"type": "string"},
            "opacity": {"type": "number", "minimum": 0.0, "maximum": 1.0},
        },
    },
    "set_paint_property": {
        "description": "Update a GL paint property on an existing layer.",
        "required": ["layer_id", "property_name", "value"],
        "properties": {
            "layer_id": {"type": "string"},
            "property_name": {"type": "string"},
            "value": {},
        },
    },
    "remove_layer": {
        "description": "Remove an existing layer by ID.",
        "required": ["layer_id"],
        "properties": {
            "layer_id": {"type": "string"},
        },
    },
    "add_marker": {
        "description": "Drop a marker at longitude and latitude with optional popup text.",
        "required": ["lng", "lat"],
        "properties": {
            "lng": {"type": "number", "minimum": -180, "maximum": 180},
            "lat": {"type": "number", "minimum": -90, "maximum": 90},
            "popup": {"type": "string"},
            "color": {"type": "string"},
        },
    },
    "add_legend": {
        "description": "Display a cartographic legend with labels and colors.",
        "required": ["title", "labels", "colors"],
        "properties": {
            "title": {"type": "string"},
            "labels": {"type": "array"},
            "colors": {"type": "array"},
        },
    },
    "set_selected_features": {
        "description": "Update the reactive selected_features brushing state.",
        "required": ["features"],
        "properties": {
            "features": {"type": "array"},
        },
    },
    "add_tile_layer": {
        "description": "Add a custom XYZ raster tile layer URL.",
        "required": ["url"],
        "properties": {
            "url": {"type": "string"},
            "name": {"type": "string"},
            "opacity": {"type": "number", "minimum": 0.0, "maximum": 1.0},
            "attribution": {"type": "string"},
        },
    },
    "add_layer_control": {
        "description": "Add a layer visibility control overlay.",
        "required": [],
        "properties": {
            "position": {"type": "string"},
        },
    },
    "add_choropleth": {
        "description": "Add a thematic choropleth layer colored by a numeric attribute column.",
        "required": ["data", "column"],
        "properties": {
            "data": {"type": "object"},
            "column": {"type": "string"},
            "name": {"type": "string"},
            "cmap": {"type": "string"},
        },
    },
    "add_heatmap": {
        "description": "Add a point density heatmap layer.",
        "required": ["data"],
        "properties": {
            "data": {"type": ["array", "object"]},
            "name": {"type": "string"},
            "radius": {"type": "number", "minimum": 1},
        },
    },
}


def describe_state(widget: Any) -> dict[str, Any]:
    """Return a clean, JSON-serializable state snapshot for AI agents.

    Copies only an allowlisted subset of safe map state fields (backend,
    camera, layer summaries, control names, selection counts, and supported
    action names) without exposing token or secret attributes.
    """
    layers_raw = getattr(widget, "_layers", {}) or {}
    layer_summaries: list[dict[str, Any]] = []
    for lid, cfg in layers_raw.items():
        if isinstance(cfg, dict):
            layer_summaries.append(
                {
                    "id": lid,
                    "type": cfg.get("type", "unknown"),
                    "visible": cfg.get("visible", True),
                }
            )
        else:
            layer_summaries.append({"id": str(lid), "type": "unknown", "visible": True})

    controls_raw = getattr(widget, "_controls", {}) or {}
    center = list(
        getattr(widget, "current_center", None) or getattr(widget, "center", [0.0, 0.0])
    )
    cur_zoom = getattr(widget, "current_zoom", None)
    zoom = (
        float(cur_zoom)
        if (getattr(widget, "current_center", None) and cur_zoom is not None)
        else float(getattr(widget, "zoom", 2.0))
    )
    bounds = list(getattr(widget, "current_bounds", None) or [])
    selected = list(getattr(widget, "selected_features", None) or [])

    return {
        "backend": type(widget).__name__,
        "center": (
            [float(center[0]), float(center[1])] if len(center) >= 2 else [0.0, 0.0]
        ),
        "zoom": zoom,
        "bounds": bounds if len(bounds) == 4 else None,
        "layer_count": len(layer_summaries),
        "layers": layer_summaries,
        "controls": sorted(str(k) for k in controls_raw.keys()),
        "selected_count": len(selected),
        "available_actions": sorted(ACTION_SCHEMAS.keys()),
    }


def validate_action(action: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Validate an AI action dictionary against ``ACTION_SCHEMAS``.

    Raises:
        ValueError: If action type is unknown, required fields are missing,
            unknown fields are present, or numeric bounds are violated.
    """
    if not isinstance(action, dict):
        raise ValueError(
            "Action must be a dictionary with 'type' and 'params' (or top-level args)"
        )

    action_type = action.get("type")
    if not isinstance(action_type, str) or action_type not in ACTION_SCHEMAS:
        raise ValueError(
            f"Unsupported action type {action_type!r}. Supported: {sorted(ACTION_SCHEMAS.keys())}"
        )

    schema = ACTION_SCHEMAS[action_type]
    if "params" in action and isinstance(action["params"], dict):
        params = dict(action["params"])
    else:
        params = {k: v for k, v in action.items() if k != "type"}

    allowed = set(schema["properties"].keys())
    unknown = set(params.keys()) - allowed
    if unknown:
        raise ValueError(f"Unknown parameter(s) for {action_type!r}: {sorted(unknown)}")

    for req in schema["required"]:
        if req not in params or params[req] is None:
            raise ValueError(
                f"Missing required parameter {req!r} for action {action_type!r}"
            )

    # Enforce type & range checks
    for key, val in params.items():
        prop = schema["properties"][key]
        ptype = prop.get("type")
        if isinstance(ptype, list):
            matched = False
            for alt in ptype:
                if alt == "array" and isinstance(val, (list, tuple)):
                    matched = True
                    break
                if alt == "object" and isinstance(val, dict):
                    matched = True
                    break
                if alt == "string" and isinstance(val, str):
                    matched = True
                    break
                if (
                    alt == "number"
                    and not isinstance(val, bool)
                    and isinstance(val, (int, float))
                    and math.isfinite(val)
                ):
                    matched = True
                    break
                if alt == "boolean" and isinstance(val, bool):
                    matched = True
                    break
            if not matched:
                raise ValueError(f"Parameter {key!r} must match one of types {ptype}")
        elif ptype == "number":
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                raise ValueError(f"Parameter {key!r} must be a number")
            if not math.isfinite(val):
                raise ValueError(f"Parameter {key!r} must be finite")
            if "minimum" in prop and val < prop["minimum"]:
                raise ValueError(f"Parameter {key!r} must be >= {prop['minimum']}")
            if "maximum" in prop and val > prop["maximum"]:
                raise ValueError(f"Parameter {key!r} must be <= {prop['maximum']}")
        elif ptype == "string" and not isinstance(val, str):
            raise ValueError(f"Parameter {key!r} must be a string")
        elif ptype == "boolean" and not isinstance(val, bool):
            raise ValueError(f"Parameter {key!r} must be a boolean")
        elif ptype == "array":
            if not isinstance(val, (list, tuple)):
                raise ValueError(f"Parameter {key!r} must be a list")
            if "minItems" in prop and len(val) < prop["minItems"]:
                raise ValueError(
                    f"Parameter {key!r} requires at least {prop['minItems']} items"
                )
            if "maxItems" in prop and len(val) > prop["maxItems"]:
                raise ValueError(
                    f"Parameter {key!r} allows at most {prop['maxItems']} items"
                )
        elif ptype == "object" and not isinstance(val, dict):
            raise ValueError(f"Parameter {key!r} must be a dict")

    return action_type, params


def dispatch_choropleth(
    widget: Any,
    data: Any,
    column: str,
    **extra: Any,
) -> Any:
    """Dispatch ``add_choropleth`` across backends with differing parameter names.

    Adapts ``column`` vs ``value_column`` (ECharts, Leaflet), ``name`` vs
    ``layer_id`` (MapLibre, Mapbox), and translates ``cmap`` into ``colors``
    for backends such as Leaflet that accept an explicit color list instead of
    a colormap name.
    """
    params = dict(extra)
    ch_sig = inspect.signature(widget.add_choropleth)
    has_var_kw = any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in ch_sig.parameters.values()
    )
    if (
        "name" in params
        and "layer_id" in ch_sig.parameters
        and "name" not in ch_sig.parameters
    ):
        params.setdefault("layer_id", params.pop("name"))
    if "cmap" in params and "cmap" not in ch_sig.parameters and not has_var_kw:
        cmap_val = str(params.pop("cmap"))
        if "colors" in ch_sig.parameters and "colors" not in params:
            raw_n = params.get("n_classes", 7)
            if (
                isinstance(raw_n, bool)
                or not isinstance(raw_n, int)
                or not (1 <= raw_n <= 256)
            ):
                raise ValueError(
                    f"n_classes must be an integer between 1 and 256, got {raw_n!r}"
                )
            params["colors"] = get_choropleth_colors(cmap_val, raw_n)
    if "value_column" in ch_sig.parameters:
        return widget.add_choropleth(data, value_column=column, **params)
    return widget.add_choropleth(data, column=column, **params)


def apply_action(widget: Any, action: dict[str, Any]) -> dict[str, Any]:
    """Validate and safely apply a typed action to a map widget, returning updated state."""
    action_type, params = validate_action(action)

    if action_type == "fly_to":
        extra = {k: v for k, v in params.items() if k not in ("lng", "lat")}
        if "pitch" in extra or "bearing" in extra:
            widget.call_js_method("flyTo", params["lng"], params["lat"], **extra)
        else:
            widget.fly_to(params["lng"], params["lat"], **extra)
    elif action_type == "fit_bounds":
        widget.fit_bounds(params["bounds"], padding=params.get("padding", 50))
    elif action_type == "add_basemap":
        widget.add_basemap(params["basemap"])
    elif action_type == "add_geojson":
        widget.add_geojson(
            params["data"],
            **{k: v for k, v in params.items() if k != "data"},
        )
    elif action_type == "set_visibility":
        widget.set_visibility(params["layer_id"], params["visible"])
    elif action_type == "set_opacity":
        widget.set_opacity(params["layer_id"], params["opacity"])
    elif action_type == "set_paint_property":
        widget.set_paint_property(
            params["layer_id"], params["property_name"], params["value"]
        )
    elif action_type == "remove_layer":
        widget.remove_layer(params["layer_id"])
    elif action_type == "add_marker":
        widget.add_marker(
            params["lng"],
            params["lat"],
            **{k: v for k, v in params.items() if k not in ("lng", "lat")},
        )
    elif action_type == "add_legend":
        widget.add_legend(
            title=params["title"],
            labels=params["labels"],
            colors=params["colors"],
        )
    elif action_type == "set_selected_features":
        widget.set_selected_features(params["features"])
    elif action_type == "add_tile_layer":
        widget.add_tile_layer(
            params["url"],
            **{k: v for k, v in params.items() if k != "url"},
        )
    elif action_type == "add_layer_control":
        lc_sig = inspect.signature(widget.add_layer_control)
        has_var_kw = any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in lc_sig.parameters.values()
        )
        if "position" in params:
            if "position" in lc_sig.parameters or has_var_kw:
                widget.add_layer_control(position=params["position"])
            else:
                raise ValueError(
                    f"{type(widget).__name__}.add_layer_control() does not accept a 'position' argument."
                )
        else:
            widget.add_layer_control()
    elif action_type == "add_choropleth":
        extra = {k: v for k, v in params.items() if k not in ("data", "column")}
        dispatch_choropleth(widget, params["data"], params["column"], **extra)
    elif action_type == "add_heatmap":
        hm_data = params["data"]
        if isinstance(hm_data, (list, tuple)) and type(widget).__name__ in {
            "MapLibreMap",
            "OpenLayersMap",
        }:
            features = []
            for item in hm_data:
                if isinstance(item, (list, tuple)) and len(item) >= 2:
                    props = {"weight": float(item[2])} if len(item) >= 3 else {}
                    features.append(
                        {
                            "type": "Feature",
                            "properties": props,
                            "geometry": {
                                "type": "Point",
                                "coordinates": [float(item[0]), float(item[1])],
                            },
                        }
                    )
                elif isinstance(item, dict) and "lng" in item and "lat" in item:
                    props = {k: v for k, v in item.items() if k not in ("lng", "lat")}
                    features.append(
                        {
                            "type": "Feature",
                            "properties": props,
                            "geometry": {
                                "type": "Point",
                                "coordinates": [float(item["lng"]), float(item["lat"])],
                            },
                        }
                    )
            hm_data = {"type": "FeatureCollection", "features": features}
        widget.add_heatmap(
            hm_data,
            **{k: v for k, v in params.items() if k != "data"},
        )

    return {"ok": True, "action": action_type, "state": describe_state(widget)}


__all__ = [
    "ACTION_SCHEMAS",
    "apply_action",
    "describe_state",
    "dispatch_choropleth",
    "validate_action",
]
