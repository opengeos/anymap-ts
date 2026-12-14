"""Typed option dataclasses for high-arity map and control configuration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, TypeVar

from .typing import ColormapName

_T = TypeVar("_T")


class _UnsetType:
    """Sentinel type distinguishing an omitted argument from explicit ``None``."""

    def __repr__(self) -> str:
        return "UNSET"


_UNSET = _UnsetType()


def resolve_alias(
    primary: _T | None,
    legacy: _T | None,
    primary_name: str,
    legacy_name: str,
    default: _T | None = None,
) -> _T | None:
    """Resolve a canonical parameter and its legacy alias with consistent conflict checks.

    Raises:
        ValueError: If both ``primary`` and ``legacy`` are supplied.
    """
    if primary is not None and legacy is not None:
        raise ValueError(f"Pass either '{primary_name}' or '{legacy_name}', not both")
    if primary is not None:
        return primary
    if legacy is not None:
        return legacy
    return default


@dataclass
class RasterRenderOptions:
    """Reusable rendering options for raster, COG, and WASM-COG layers."""

    indexes: list[int] | None = None
    colormap: ColormapName | str | None = None
    vmin: float | None = None
    vmax: float | None = None
    rescale: list[float] | list[list[float]] | None = None
    nodata: float | None = None
    opacity: float = 1.0
    stretch: str | None = None
    gamma: float | None = None
    reversed: bool = False
    visible: bool = True
    fit_bounds: bool = True
    before_id: str | None = None
    attribution: str = ""
    cog_tiler_url: str | None = None
    debug: bool = False
    debug_opacity: float = 0.25
    max_error: float = 0.125


@dataclass
class ControlGridOptions:
    """Reusable configuration options for :meth:`MapLibreMap.add_control_grid`."""

    default_controls: list[str] | None = None
    exclude: list[str] | None = None
    rows: int | None = None
    columns: int | None = None
    collapsed: bool = True
    collapsible: bool = True
    title: str = ""
    show_row_column_controls: bool = True
    gap: int = 2
    basemap_style_url: str | None = None
    exclude_layers: list[str] | None = None
    bookmark_options: dict[str, Any] | None = None


__all__ = ["ControlGridOptions", "RasterRenderOptions"]
