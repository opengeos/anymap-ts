"""Universal pure-Python mixin for xarray, band-math, and STAC raster overlays."""

from __future__ import annotations

import inspect
from typing import Any

from ..adapters import xarray_to_image_overlay
from ..raster_math import band_math_to_image_overlay, compute_band_math
from ..stac import search_stac_catalog


def _filter_supported_kwargs(fn: Any, extra_kwargs: dict[str, Any]) -> dict[str, Any]:
    """Filter keyword arguments to those accepted by ``fn``."""
    if not extra_kwargs:
        return {}
    params = inspect.signature(fn).parameters
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return dict(extra_kwargs)
    return {k: v for k, v in extra_kwargs.items() if k in params}


class RasterOverlayMixin:
    """Zero-JS-dependency mixin adding raster overlays and STAC search to map widgets.

    Dispatches georeferenced PNG data URLs automatically to whichever image
    overlay API the host widget implements:

    - ``add_image_layer(url, coordinates=...)`` (MapLibreMap, MapboxMap)
    - ``add_image_layer(url, bounds=...)`` (OpenLayersMap)
    - ``add_bitmap_layer(image, bounds=...)`` (DeckGLMap)
    - ``add_image_overlay(url, bounds=...)`` (LeafletMap, GoogleMapsMap, CesiumMap)
    """

    def _dispatch_raster_overlay(
        self,
        data_url: str,
        bounds: list[float],
        layer_id: str,
        opacity: float = 1.0,
        **kwargs: Any,
    ) -> None:
        """Route a PNG data URL + WGS84 ``[west, south, east, north]`` bounds to the backend."""
        norm_bounds = [float(b) for b in bounds]
        west, south, east, north = norm_bounds

        if hasattr(self, "add_image_layer"):
            add_img = self.add_image_layer  # type: ignore[attr-defined]
            params = inspect.signature(add_img).parameters
            extra = _filter_supported_kwargs(add_img, kwargs)
            if "coordinates" in params:
                coordinates = [
                    [west, north],
                    [east, north],
                    [east, south],
                    [west, south],
                ]
                add_img(
                    url=data_url,
                    coordinates=coordinates,
                    name=layer_id,
                    opacity=opacity,
                    **extra,
                )
            else:
                add_img(
                    url=data_url,
                    bounds=norm_bounds,
                    name=layer_id,
                    opacity=opacity,
                    **extra,
                )
        elif hasattr(self, "add_bitmap_layer"):
            add_bmp = self.add_bitmap_layer  # type: ignore[attr-defined]
            extra = _filter_supported_kwargs(add_bmp, kwargs)
            add_bmp(
                image=data_url,
                bounds=norm_bounds,
                name=layer_id,
                opacity=opacity,
                **extra,
            )
        elif hasattr(self, "add_image_overlay"):
            add_ov = self.add_image_overlay  # type: ignore[attr-defined]
            extra = _filter_supported_kwargs(add_ov, kwargs)
            add_ov(
                url=data_url,
                bounds=norm_bounds,
                name=layer_id,
                opacity=opacity,
                **extra,
            )
        else:
            raise NotImplementedError(
                f"{type(self).__name__} does not implement add_image_layer, "
                "add_bitmap_layer, or add_image_overlay."
            )

        existing_layers = getattr(self, "_layers", None)
        if isinstance(existing_layers, dict):
            meta = dict(
                existing_layers.get(layer_id, {"id": layer_id, "type": "image"})
            )
            meta["bounds"] = norm_bounds
            self._layers = {**existing_layers, layer_id: meta}  # type: ignore[attr-defined]

    def add_xarray(
        self,
        data: Any,
        name: str | None = None,
        colormap: str = "viridis",
        vmin: float | None = None,
        vmax: float | None = None,
        opacity: float = 1.0,
        nodata: float | None = None,
        indexes: list[int] | int | None = None,
        fit_bounds: bool = True,
        **kwargs: Any,
    ) -> str:
        """Render an in-memory ``xarray.DataArray`` directly as a georeferenced overlay.

        Requires no external tile server. Converts the DataArray to a base64
        PNG image overlay with WGS84 coordinates and dispatches it to the
        backend's native image overlay method.
        """
        layer_id: str = name or self._next_id("xarray")  # type: ignore[attr-defined]
        data_url, bounds = xarray_to_image_overlay(
            data,
            colormap=colormap,
            vmin=vmin,
            vmax=vmax,
            nodata=nodata,
            indexes=indexes,
        )
        self._dispatch_raster_overlay(
            data_url,
            bounds,
            layer_id,
            opacity=opacity,
            **kwargs,
        )
        if fit_bounds and hasattr(self, "fit_bounds"):
            self.fit_bounds(bounds)  # type: ignore[attr-defined]
        return layer_id

    def add_band_math_layer(
        self,
        bands: dict[str, Any],
        bounds: list[float] | tuple[float, float, float, float],
        preset: str | None = None,
        expression: str | None = None,
        name: str | None = None,
        colormap: str = "viridis",
        vmin: float | None = None,
        vmax: float | None = None,
        opacity: float = 1.0,
        nodata: float | None = None,
        fit_bounds: bool = True,
        **kwargs: Any,
    ) -> str:
        """Evaluate a safe raster band math expression or preset and render as a map overlay."""
        layer_id: str = name or self._next_id("band-math")  # type: ignore[attr-defined]
        computed = compute_band_math(
            bands,
            expression=expression,
            preset=preset,
            nodata=nodata,
        )
        data_url, norm_bounds = band_math_to_image_overlay(
            computed,
            bounds=bounds,
            colormap=colormap,
            vmin=vmin,
            vmax=vmax,
        )
        self._dispatch_raster_overlay(
            data_url,
            norm_bounds,
            layer_id,
            opacity=opacity,
            **kwargs,
        )
        if fit_bounds and hasattr(self, "fit_bounds"):
            self.fit_bounds(norm_bounds)  # type: ignore[attr-defined]
        return layer_id

    def search_stac(
        self,
        catalog_url: str,
        bbox: list[float] | tuple[float, float, float, float] | None = None,
        datetime: str | None = None,
        collections: list[str] | None = None,
        limit: int = 10,
        add_footprints: bool = False,
        name: str | None = None,
        query: dict[str, Any] | None = None,
        fit_bounds: bool = True,
        timeout: float = 15.0,
    ) -> dict[str, Any]:
        """Query a STAC API in Python, optionally add matched footprints, and return GeoJSON."""
        fc = search_stac_catalog(
            catalog_url=catalog_url,
            bbox=bbox,
            collections=collections,
            datetime=datetime,
            query=query,
            limit=limit,
            timeout=timeout,
        )
        if add_footprints and fc.get("features"):
            add_fn = getattr(self, "add_geojson", None)
            if callable(add_fn):
                layer_name = name or self._next_id("stac")  # type: ignore[attr-defined]
                params = inspect.signature(add_fn).parameters
                supports_fit_bounds = "fit_bounds" in params or any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
                )
                if supports_fit_bounds:
                    add_fn(fc, name=layer_name, fit_bounds=fit_bounds)
                else:
                    add_fn(fc, name=layer_name)
        return fc


__all__ = ["RasterOverlayMixin"]
