"""Pythonic data-driven cartographic styling and thematic mapping helpers."""

from __future__ import annotations

import math
import random
from typing import Any

from .utils import (
    build_step_expression,
    compute_breaks,
    get_choropleth_colors,
    to_geojson,
)

# Built-in 3x3 bivariate color palettes (row-major: y_class * 3 + x_class)
BIVARIATE_PALETTES: dict[str, list[str]] = {
    "teal_rose": [
        "#e8e8e8",
        "#ace4e4",
        "#5ac8c8",
        "#dfb0d6",
        "#a5add3",
        "#5698b9",
        "#be64ac",
        "#8c62aa",
        "#3b4994",
    ],
    "orange_blue": [
        "#e8e8e8",
        "#e4acac",
        "#c85a5a",
        "#b0d5df",
        "#ad9ea5",
        "#985356",
        "#64acbe",
        "#627f8c",
        "#574249",
    ],
    "green_purple": [
        "#e8e8e8",
        "#b8d6be",
        "#73ae80",
        "#b5c0da",
        "#90b2b3",
        "#5a9178",
        "#6c83b5",
        "#567994",
        "#2a5a5b",
    ],
}


def _extract_numeric_values(geojson: dict[str, Any], column: str) -> list[float]:
    values: list[float] = []
    for feat in geojson.get("features", []):
        props = feat.get("properties") or {}
        val = props.get(column)
        if val is not None:
            try:
                f = float(val)
                if math.isfinite(f):
                    values.append(f)
            except (TypeError, ValueError):
                pass
    if not values:
        raise ValueError(f"No valid numeric values found for column {column!r}")
    return values


def graduated_style(
    data: Any,
    column: str,
    k: int = 5,
    classification: str = "quantile",
    cmap: str = "viridis",
    geometry_type: str = "circle",
    radius_range: tuple[float, float] = (4.0, 20.0),
    opacity: float = 0.85,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Build a graduated color/size MapLibre paint dict and legend items.

    Returns:
        Tuple of ``(paint_dict, legend_items)``.
    """
    geojson = to_geojson(data)
    values = _extract_numeric_values(geojson, column)
    breaks = compute_breaks(values, classification, k)
    if len(breaks) < 2:
        raise ValueError(f"Expected at least 2 break boundaries, got {len(breaks)}")
    n_classes = len(breaks) - 1
    colors = get_choropleth_colors(cmap, n_classes)
    color_expr = build_step_expression(column, breaks, colors)

    legend_items = [
        {"label": f"{breaks[i]:.2g} to {breaks[i + 1]:.2g}", "color": colors[i]}
        for i in range(n_classes)
    ]

    if geometry_type == "circle":
        lo_r, hi_r = radius_range
        min_v, max_v = min(values), max(values)
        if max_v == min_v:
            radius_expr: Any = (lo_r + hi_r) / 2.0
        else:
            radius_expr = [
                "interpolate",
                ["linear"],
                ["get", column],
                min_v,
                lo_r,
                max_v,
                hi_r,
            ]
        paint: dict[str, Any] = {
            "circle-color": color_expr,
            "circle-radius": radius_expr,
            "circle-opacity": opacity,
            "circle-stroke-width": 1,
            "circle-stroke-color": "#ffffff",
        }
    elif geometry_type == "line":
        paint = {
            "line-color": color_expr,
            "line-width": 3,
            "line-opacity": opacity,
        }
    else:
        paint = {
            "fill-color": color_expr,
            "fill-opacity": opacity,
            "fill-outline-color": "#333333",
        }
    return paint, legend_items


def categorical_style(
    data: Any,
    column: str,
    palette: str = "tab10",
    geometry_type: str = "fill",
    fallback_color: str = "#999999",
    opacity: float = 0.8,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Build a categorical MapLibre ``match`` expression paint dict and legend."""
    geojson = to_geojson(data)
    categories: list[str] = []
    seen: set[str] = set()
    for feat in geojson.get("features", []):
        props = feat.get("properties") or {}
        raw = props.get(column)
        if raw is not None:
            s = str(raw)
            if s not in seen:
                seen.add(s)
                categories.append(s)
    if not categories:
        raise ValueError(f"No categorical values found for column {column!r}")

    colors = get_choropleth_colors(palette, max(1, len(categories)))
    match_expr: list[Any] = ["match", ["to-string", ["get", column]]]
    legend_items: list[dict[str, str]] = []
    for cat, col in zip(categories, colors):
        match_expr.extend([cat, col])
        legend_items.append({"label": cat, "color": col})
    match_expr.append(fallback_color)

    if geometry_type == "circle":
        paint: dict[str, Any] = {
            "circle-color": match_expr,
            "circle-radius": 6,
            "circle-opacity": opacity,
            "circle-stroke-width": 1,
            "circle-stroke-color": "#ffffff",
        }
    elif geometry_type == "line":
        paint = {
            "line-color": match_expr,
            "line-width": 2.5,
            "line-opacity": opacity,
        }
    else:
        paint = {
            "fill-color": match_expr,
            "fill-opacity": opacity,
            "fill-outline-color": "#ffffff",
        }
    return paint, legend_items


def bivariate_choropleth(
    data: Any,
    col_x: str,
    col_y: str,
    n: int = 3,
    palette: str = "teal_rose",
    classification: str = "quantile",
    opacity: float = 0.85,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, str]]]:
    """Compute a bivariate choropleth (default 3x3) and return styled GeoJSON, paint, and legend."""
    if n < 1 or n > 3:
        raise ValueError(
            f"bivariate_choropleth supports n between 1 and 3 (3x3 palettes), got n={n}"
        )
    geojson = to_geojson(data)
    xs = _extract_numeric_values(geojson, col_x)
    ys = _extract_numeric_values(geojson, col_y)
    breaks_x = compute_breaks(xs, classification, n)
    breaks_y = compute_breaks(ys, classification, n)
    pal = BIVARIATE_PALETTES.get(palette, BIVARIATE_PALETTES["teal_rose"])

    def _bin(val: float, breaks: list[float]) -> int:
        for i in range(len(breaks) - 1):
            if val <= breaks[i + 1]:
                return min(i, n - 1)
        return n - 1

    out_features: list[dict[str, Any]] = []
    for feat in geojson.get("features", []):
        props = dict(feat.get("properties") or {})
        vx, vy = props.get(col_x), props.get(col_y)
        fx: float | None = None
        fy: float | None = None
        if (
            vx is not None
            and not isinstance(vx, bool)
            and vy is not None
            and not isinstance(vy, bool)
        ):
            try:
                cand_x = float(vx)
                cand_y = float(vy)
                if math.isfinite(cand_x) and math.isfinite(cand_y):
                    fx, fy = cand_x, cand_y
            except (TypeError, ValueError):
                fx = fy = None
        if fx is not None and fy is not None:
            bx = _bin(fx, breaks_x)
            by = _bin(fy, breaks_y)
            cls_idx = by * n + bx
            props["_bivar_class"] = f"{bx}-{by}"
            props["_bivar_color"] = pal[cls_idx % len(pal)]
        else:
            props["_bivar_class"] = "none"
            props["_bivar_color"] = "#cccccc"
        out_features.append(
            {
                "type": "Feature",
                "geometry": feat.get("geometry"),
                "properties": props,
            }
        )

    styled_fc = {"type": "FeatureCollection", "features": out_features}
    paint = {
        "fill-color": ["coalesce", ["get", "_bivar_color"], "#cccccc"],
        "fill-opacity": opacity,
        "fill-outline-color": "#ffffff",
    }
    legend_items: list[dict[str, str]] = []
    for by in range(n):
        for bx in range(n):
            idx = by * n + bx
            legend_items.append(
                {
                    "label": f"{col_x} Q{bx + 1} / {col_y} Q{by + 1}",
                    "color": pal[idx % len(pal)],
                }
            )
    return styled_fc, paint, legend_items


def dot_density_data(
    data: Any,
    column: str,
    value_per_dot: float = 100.0,
    seed: int = 42,
    max_dots_per_feature: int = 500,
) -> dict[str, Any]:
    """Generate a dot-density Point FeatureCollection inside polygon features."""
    import shapely.geometry
    import shapely.prepared

    if value_per_dot <= 0:
        raise ValueError("value_per_dot must be positive")
    geojson = to_geojson(data)
    rng = random.Random(seed)
    dots: list[dict[str, Any]] = []

    for feat in geojson.get("features", []):
        props = feat.get("properties") or {}
        val = props.get(column)
        geom_dict = feat.get("geometry")
        if val is None or not geom_dict:
            continue
        try:
            count = min(int(float(val) // value_per_dot), max_dots_per_feature)
        except (TypeError, ValueError):
            continue
        if count <= 0:
            continue
        poly = shapely.geometry.shape(geom_dict)
        if poly.is_empty:
            continue
        prepared = shapely.prepared.prep(poly)
        minx, miny, maxx, maxy = poly.bounds
        placed = 0
        attempts = 0
        max_attempts = max(count * 25, 100)
        while placed < count and attempts < max_attempts:
            attempts += 1
            px = rng.uniform(minx, maxx)
            py = rng.uniform(miny, maxy)
            pt = shapely.geometry.Point(px, py)
            if prepared.contains(pt):
                dots.append(
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [px, py]},
                        "properties": {column: val},
                    }
                )
                placed += 1

    return {"type": "FeatureCollection", "features": dots}


def flow_map_style(
    width_column: str,
    min_value: float = 0.0,
    max_value: float = 100.0,
    min_width: float = 1.0,
    max_width: float = 12.0,
    color: str = "#2563eb",
    opacity: float = 0.85,
) -> dict[str, Any]:
    """Return a MapLibre line paint dictionary scaling stroke width by flow magnitude."""
    if not (
        math.isfinite(float(min_value)) and math.isfinite(float(max_value))
    ) or float(min_value) >= float(max_value):
        raise ValueError(
            f"min_value ({min_value}) must be strictly less than max_value ({max_value})"
        )
    return {
        "line-color": color,
        "line-opacity": opacity,
        "line-width": [
            "interpolate",
            ["linear"],
            ["get", width_column],
            min_value,
            min_width,
            max_value,
            max_width,
        ],
    }


def normalize_colormap_colors(
    colormap: str | list[str] | None,
    n: int = 8,
    default: list[str] | None = None,
) -> list[str]:
    """Normalize a palette name or explicit hex list into a list of hex colors."""
    if colormap is None:
        return list(default) if default is not None else ["#000000", "#ffffff"]
    if isinstance(colormap, str):
        if n < 1:
            raise ValueError(f"n must be >= 1, got {n}")
        if n == 1:
            return [get_choropleth_colors(colormap, 2)[0]]
        return get_choropleth_colors(colormap, n)
    colors = list(colormap)
    if not colors:
        raise ValueError("colormap must be a non-empty list of colors")
    return colors


def normalize_colormap_stops(
    colormap: str | list[Any] | None,
    n: int = 5,
    default: list[list[Any]] | None = None,
) -> list[list[Any]]:
    """Normalize a palette name, color list, or ``[[stop, color], ...]`` into heatmap stops."""
    if colormap is None:
        if default is not None:
            return [list(item) for item in default]
        return [
            [0, "rgba(33,102,172,0)"],
            [0.2, "rgb(103,169,207)"],
            [0.4, "rgb(209,229,240)"],
            [0.6, "rgb(253,219,199)"],
            [0.8, "rgb(239,138,98)"],
            [1, "rgb(178,24,43)"],
        ]
    if isinstance(colormap, str):
        colors = normalize_colormap_colors(colormap, n=n)
        stops: list[list[Any]] = [[0.0, "rgba(0,0,0,0)"]]
        count = len(colors)
        for idx, col in enumerate(colors):
            stop = round((idx + 1) / count, 4)
            stops.append([stop, col])
        return stops
    if not colormap:
        raise ValueError("colormap must be a non-empty list of colors or stops")
    if all(isinstance(item, str) for item in colormap):
        count = len(colormap)
        if count == 1:
            return [[1.0, colormap[0]]]
        return [[round(idx / (count - 1), 4), col] for idx, col in enumerate(colormap)]
    return [list(item) for item in colormap]


def _has_feature_property(geojson: dict[str, Any], name: str) -> bool:
    for feat in geojson.get("features") or []:
        if not isinstance(feat, dict):
            continue
        props = feat.get("properties")
        if isinstance(props, dict) and name in props:
            return True
    return False


def _is_numeric_property(geojson: dict[str, Any], name: str) -> bool:
    found = False
    for feat in geojson.get("features") or []:
        if not isinstance(feat, dict):
            continue
        props = feat.get("properties") or {}
        val = props.get(name)
        if val is None:
            continue
        if isinstance(val, bool):
            return False
        try:
            f = float(val)
        except (TypeError, ValueError):
            return False
        if not math.isfinite(f):
            return False
        found = True
    return found


_COLOR_PROP_BY_LAYER_TYPE: dict[str, str] = {
    "circle": "circle-color",
    "line": "line-color",
    "fill": "fill-color",
    "fill-extrusion": "fill-extrusion-color",
    "symbol": "text-color",
}

_OPACITY_PROP_BY_LAYER_TYPE: dict[str, str] = {
    "circle": "circle-opacity",
    "line": "line-opacity",
    "fill": "fill-opacity",
    "fill-extrusion": "fill-extrusion-opacity",
    "symbol": "text-opacity",
    "raster": "raster-opacity",
    "heatmap": "heatmap-opacity",
}


def resolve_vector_style(
    geojson: dict[str, Any],
    layer_type: str,
    *,
    paint: dict[str, Any] | None = None,
    color: str | None = None,
    colormap: str | None = None,
    classification: str = "quantile",
    k: int = 5,
    opacity: float | None = None,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Build a MapLibre paint dict and optional legend items from declarative options.

    When ``color`` matches a property name in ``geojson``, computes a graduated
    (for numeric columns) or categorical (for string columns) paint expression.
    Otherwise treats ``color`` as a flat CSS color value. Explicit ``paint``
    keys override generated defaults.
    """
    from .utils import get_default_paint

    resolved_paint: dict[str, Any] = get_default_paint(layer_type)
    legend_items: list[dict[str, str]] = []

    if color is not None:
        if layer_type not in _COLOR_PROP_BY_LAYER_TYPE:
            raise ValueError(
                f"Declarative 'color' is not supported for layer_type={layer_type!r}. "
                f"Supported types: {sorted(_COLOR_PROP_BY_LAYER_TYPE)}."
            )
        color_prop = _COLOR_PROP_BY_LAYER_TYPE[layer_type]
        if _has_feature_property(geojson, color):
            has_non_null = any(
                isinstance(f, dict)
                and isinstance(f.get("properties"), dict)
                and f["properties"].get(color) is not None
                for f in (geojson.get("features") or [])
            )
            if not has_non_null:
                raise ValueError(
                    f"Column {color!r} has only null values and cannot be styled."
                )
            eff_opacity = opacity if opacity is not None else 0.85
            geom_kind = (
                "circle"
                if layer_type == "circle"
                else ("line" if layer_type == "line" else "fill")
            )
            if _is_numeric_property(geojson, color):
                gen_paint, legend_items = graduated_style(
                    geojson,
                    column=color,
                    k=k,
                    classification=classification,
                    cmap=colormap or "viridis",
                    geometry_type=geom_kind,
                    opacity=eff_opacity,
                )
            else:
                gen_paint, legend_items = categorical_style(
                    geojson,
                    column=color,
                    palette=colormap or "tab10",
                    geometry_type=geom_kind,
                    opacity=eff_opacity,
                )
            if layer_type in ("fill-extrusion", "symbol"):
                remapped: dict[str, Any] = {}
                target_opacity = _OPACITY_PROP_BY_LAYER_TYPE[layer_type]
                for key, val in gen_paint.items():
                    if key == "fill-color":
                        remapped[color_prop] = val
                    elif key == "fill-opacity":
                        remapped[target_opacity] = val
                    elif key != "fill-outline-color":
                        remapped[key] = val
                gen_paint = remapped
            resolved_paint = gen_paint
        else:
            resolved_paint[color_prop] = color

    if opacity is not None:
        if layer_type not in _OPACITY_PROP_BY_LAYER_TYPE:
            raise ValueError(
                f"Declarative 'opacity' is not supported for layer_type={layer_type!r}. "
                f"Supported types: {sorted(_OPACITY_PROP_BY_LAYER_TYPE)}."
            )
        resolved_paint[_OPACITY_PROP_BY_LAYER_TYPE[layer_type]] = float(opacity)

    if paint is not None:
        resolved_paint = {**resolved_paint, **paint}

    return resolved_paint, legend_items


__all__ = [
    "BIVARIATE_PALETTES",
    "bivariate_choropleth",
    "categorical_style",
    "dot_density_data",
    "flow_map_style",
    "graduated_style",
    "normalize_colormap_colors",
    "normalize_colormap_stops",
    "resolve_vector_style",
]
