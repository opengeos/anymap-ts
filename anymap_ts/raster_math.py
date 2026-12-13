"""Safe raster band math and terrain shading helpers for in-memory arrays."""

from __future__ import annotations

import ast
import base64
import io
import math
import struct
import zlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import numpy as np


BAND_MATH_PRESETS: dict[str, str] = {
    "ndvi": "(nir - red) / (nir + red + 1e-6)",
    "ndwi": "(green - nir) / (green + nir + 1e-6)",
    "ndbi": "(swir - nir) / (swir + nir + 1e-6)",
    "evi": "2.5 * (nir - red) / (nir + 6.0 * red - 7.5 * blue + 1.0 + 1e-6)",
    "savi": "1.5 * (nir - red) / (nir + red + 0.5 + 1e-6)",
    "nbr": "(nir - swir2) / (nir + swir2 + 1e-6)",
}


def _build_safe_ops() -> tuple[
    dict[str, Any],
    dict[type[ast.operator], Any],
    dict[type[ast.unaryop], Any],
    dict[type[ast.cmpop], Any],
]:
    import numpy as np

    safe_funcs: dict[str, Any] = {
        "abs": np.abs,
        "sqrt": lambda x: np.sqrt(np.maximum(x, 0.0)),
        "clip": np.clip,
        "log": lambda x: np.log(np.maximum(x, 1e-12)),
        "log10": lambda x: np.log10(np.maximum(x, 1e-12)),
        "exp": np.exp,
        "minimum": np.minimum,
        "maximum": np.maximum,
        "where": np.where,
        "sin": np.sin,
        "cos": np.cos,
    }
    safe_binops: dict[type[ast.operator], Any] = {
        ast.Add: np.add,
        ast.Sub: np.subtract,
        ast.Mult: np.multiply,
        ast.Div: np.true_divide,
        ast.Pow: np.power,
    }
    safe_unaryops: dict[type[ast.unaryop], Any] = {
        ast.UAdd: lambda x: x,
        ast.USub: np.negative,
    }
    safe_cmpops: dict[type[ast.cmpop], Any] = {
        ast.Gt: np.greater,
        ast.GtE: np.greater_equal,
        ast.Lt: np.less,
        ast.LtE: np.less_equal,
        ast.Eq: np.equal,
        ast.NotEq: np.not_equal,
    }
    return safe_funcs, safe_binops, safe_unaryops, safe_cmpops


def _eval_ast_node(
    node: ast.AST,
    env: dict[str, np.ndarray],
    ops: tuple[
        dict[str, Any],
        dict[type[ast.operator], Any],
        dict[type[ast.unaryop], Any],
        dict[type[ast.cmpop], Any],
    ],
) -> Any:
    safe_funcs, safe_binops, safe_unaryops, safe_cmpops = ops
    if isinstance(node, ast.Expression):
        return _eval_ast_node(node.body, env, ops)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.Name):
        if node.id in env:
            return env[node.id]
        raise ValueError(f"Unknown band or identifier in expression: {node.id!r}")
    if isinstance(node, ast.BinOp) and type(node.op) in safe_binops:
        left = _eval_ast_node(node.left, env, ops)
        right = _eval_ast_node(node.right, env, ops)
        return safe_binops[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in safe_unaryops:
        return safe_unaryops[type(node.op)](_eval_ast_node(node.operand, env, ops))
    if (
        isinstance(node, ast.Compare)
        and len(node.ops) == 1
        and len(node.comparators) == 1
    ):
        op_type = type(node.ops[0])
        if op_type in safe_cmpops:
            return safe_cmpops[op_type](
                _eval_ast_node(node.left, env, ops),
                _eval_ast_node(node.comparators[0], env, ops),
            )
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        fn_name = node.func.id
        if fn_name in safe_funcs and not node.keywords:
            args = [_eval_ast_node(arg, env, ops) for arg in node.args]
            return safe_funcs[fn_name](*args)
        raise ValueError(f"Disallowed function in band math expression: {fn_name!r}")
    raise ValueError(
        f"Disallowed syntax in band math expression: {type(node).__name__}"
    )


def compute_hillshade(
    dem: np.ndarray,
    azimuth: float = 315.0,
    altitude: float = 45.0,
    z_factor: float = 1.0,
    cell_size: float = 30.0,
) -> np.ndarray:
    """Compute a 0..1 analytical hillshade raster from a 2D elevation array."""
    import numpy as np

    cell = float(cell_size)
    if not math.isfinite(cell) or cell <= 0.0:
        raise ValueError(
            f"cell_size must be a positive finite number, got {cell_size!r}"
        )
    arr = np.asarray(dem, dtype=np.float64)
    if arr.ndim != 2 or arr.shape[0] < 2 or arr.shape[1] < 2:
        raise ValueError(
            f"dem must be a 2D array with shape at least (2, 2), got {arr.shape}"
        )
    arr = arr * float(z_factor)
    dy, dx = np.gradient(arr, cell)
    slope = np.arctan(np.hypot(dx, dy))
    aspect = np.arctan2(-dx, dy)
    az_rad = math.radians(float(azimuth))
    alt_rad = math.radians(float(altitude))
    shaded = np.sin(alt_rad) * np.cos(slope) + np.cos(alt_rad) * np.sin(slope) * np.cos(
        az_rad - aspect
    )
    return np.asarray(np.clip(shaded, 0.0, 1.0), dtype=np.float64)


def compute_slope(
    dem: np.ndarray,
    z_factor: float = 1.0,
    cell_size: float = 30.0,
    degrees: bool = True,
) -> np.ndarray:
    """Compute terrain slope from a 2D elevation array (degrees or radians)."""
    import numpy as np

    cell = float(cell_size)
    if not math.isfinite(cell) or cell <= 0.0:
        raise ValueError(
            f"cell_size must be a positive finite number, got {cell_size!r}"
        )
    arr = np.asarray(dem, dtype=np.float64)
    if arr.ndim != 2 or arr.shape[0] < 2 or arr.shape[1] < 2:
        raise ValueError(
            f"dem must be a 2D array with shape at least (2, 2), got {arr.shape}"
        )
    arr = arr * float(z_factor)
    dy, dx = np.gradient(arr, cell)
    slope_rad = np.arctan(np.hypot(dx, dy))
    return np.asarray(np.degrees(slope_rad) if degrees else slope_rad, dtype=np.float64)


def compute_band_math(
    bands: dict[str, Any],
    expression: str | None = None,
    preset: str | None = None,
    nodata: float | None = None,
    **terrain_kwargs: Any,
) -> np.ndarray:
    """Evaluate a validated band math formula or preset across 2D NumPy band arrays.

    Args:
        bands: Mapping of band name (e.g. ``"red"``, ``"nir"``, ``"dem"``) to 2D arrays.
        expression: Arithmetic formula string using band names and safe math functions.
        preset: Optional named preset (``ndvi``, ``ndwi``, ``ndbi``, ``evi``, ``savi``,
            ``nbr``, ``hillshade``, ``slope``).
        nodata: Optional scalar nodata value masked to ``np.nan`` before evaluation.
        **terrain_kwargs: Optional parameters for ``hillshade`` or ``slope`` presets.

    Returns:
        2D ``float64`` NumPy array with the computed result.
    """
    if not bands:
        raise ValueError(
            "bands must be a non-empty mapping of band names to 2D arrays."
        )
    if not expression and not preset:
        raise ValueError("Provide either 'expression' or 'preset'.")

    import numpy as np

    env: dict[str, np.ndarray] = {}
    for key, raw in bands.items():
        arr = np.asarray(raw, dtype=np.float64)
        if nodata is not None:
            arr = np.where(arr == nodata, np.nan, arr)
        env[key] = arr

    if preset:
        preset_key = preset.strip().lower()
        if preset_key == "hillshade":
            dem = env.get("dem")
            if dem is None:
                dem = next(iter(env.values()))
            return compute_hillshade(dem, **terrain_kwargs)
        if preset_key == "slope":
            dem = env.get("dem")
            if dem is None:
                dem = next(iter(env.values()))
            return compute_slope(dem, **terrain_kwargs)
        if preset_key not in BAND_MATH_PRESETS:
            raise ValueError(
                f"Unknown band math preset {preset!r}. Choose from: "
                f"{sorted(list(BAND_MATH_PRESETS) + ['hillshade', 'slope'])}"
            )
        expression = BAND_MATH_PRESETS[preset_key]

    assert expression is not None
    tree = ast.parse(expression.strip(), mode="eval")
    ops = _build_safe_ops()
    with np.errstate(divide="ignore", invalid="ignore"):
        result = np.asarray(_eval_ast_node(tree, env, ops), dtype=np.float64)
    return result


_COLOR_RAMPS: dict[str, list[tuple[int, int, int]]] = {
    "viridis": [
        (68, 1, 84),
        (59, 82, 139),
        (33, 145, 140),
        (94, 201, 98),
        (253, 231, 37),
    ],
    "rdylgn": [
        (165, 0, 38),
        (244, 109, 67),
        (254, 224, 139),
        (102, 189, 99),
        (0, 104, 55),
    ],
    "terrain": [
        (51, 51, 153),
        (34, 139, 34),
        (238, 214, 175),
        (139, 90, 43),
        (255, 255, 255),
    ],
    "gray": [(0, 0, 0), (128, 128, 128), (255, 255, 255)],
}


def _encode_rgba_png(rgba: np.ndarray) -> bytes:
    """Encode an ``(H, W, 4)`` uint8 array to a PNG byte string using pure stdlib zlib."""
    height, width, _ = rgba.shape
    raw_rows = b"".join(b"\x00" + rgba[y].tobytes() for y in range(height))

    def _chunk(chunk_type: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    buf = io.BytesIO()
    buf.write(b"\x89PNG\r\n\x1a\n")
    buf.write(_chunk(b"IHDR", ihdr))
    buf.write(_chunk(b"IDAT", zlib.compress(raw_rows, level=6)))
    buf.write(_chunk(b"IEND", b""))
    return buf.getvalue()


def band_math_to_image_overlay(
    array: np.ndarray,
    bounds: list[float] | tuple[float, float, float, float],
    colormap: str = "rdylgn",
    vmin: float | None = None,
    vmax: float | None = None,
) -> tuple[str, list[float]]:
    """Colorize a 2D band-math array into a base64 PNG data URL and WGS84 bounds."""
    import numpy as np

    arr = np.asarray(array, dtype=np.float64)
    if arr.ndim != 2:
        raise ValueError(f"Expected a 2D array, got shape {arr.shape}")

    valid = np.isfinite(arr)
    if not np.any(valid):
        lo, hi = 0.0, 1.0
    else:
        finite = arr[valid]
        lo = float(finite.min()) if vmin is None else float(vmin)
        hi = float(finite.max()) if vmax is None else float(vmax)
    span = (hi - lo) if hi > lo else 1.0
    norm = np.clip((arr - lo) / span, 0.0, 1.0)

    ramp = _COLOR_RAMPS.get(colormap.lower(), _COLOR_RAMPS["rdylgn"])
    ramp_arr = np.asarray(ramp, dtype=np.float64)
    scaled = np.where(valid, norm * (len(ramp) - 1), 0.0)
    idx0 = np.floor(scaled).astype(np.int32)
    idx1 = np.minimum(idx0 + 1, len(ramp) - 1)
    frac = (scaled - idx0)[..., None]
    rgb = np.round(ramp_arr[idx0] * (1.0 - frac) + ramp_arr[idx1] * frac).astype(
        np.uint8
    )
    alpha = np.where(valid, 255, 0).astype(np.uint8)[..., None]
    rgba = np.concatenate([rgb, alpha], axis=-1)

    png_bytes = _encode_rgba_png(rgba)
    data_url = "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")
    return data_url, [float(b) for b in bounds]


__all__ = [
    "BAND_MATH_PRESETS",
    "band_math_to_image_overlay",
    "compute_band_math",
    "compute_hillshade",
    "compute_slope",
]
