"""Shared Python mixin for GeoArrow, GeoParquet, DuckDB SQL, and xarray raster layers."""

from __future__ import annotations

import uuid
import warnings
from pathlib import Path
from typing import Any

from ..adapters import geoparquet_to_geojson, xarray_to_image_overlay
from ..geoarrow import pack_geoarrow
from ..vector_tiles import (
    register_local_vector_layer,
    unregister_local_vector_layer,
)


class DataPipelineMixin:
    """Mixin adding high-performance columnar and cloud-native data methods.

    Expected to be mixed into :class:`~anymap_ts.base.MapWidget` subclasses
    that implement ``add_geojson``, ``call_js_method``, ``call_js_method_binary``,
    and ``_next_id``.
    """

    def add_geoarrow(
        self,
        data: Any,
        name: str | None = None,
        lng_column: str | None = None,
        lat_column: str | None = None,
        color: list[int] | tuple[int, ...] | str | None = None,
        radius: float = 5.0,
        radius_column: str | None = None,
        opacity: float = 0.9,
        fit_bounds: bool = True,
        embed_html_fallback: bool = True,
        *,
        geometry_type: str = "auto",
        color_column: str | None = None,
        colormap: str = "viridis",
        width: float = 2.0,
        width_column: str | None = None,
        elevation: float = 0.0,
        elevation_column: str | None = None,
        extruded: bool | None = None,
        pickable: bool = True,
        tooltip_properties: list[str] | bool | None = None,
        **kwargs: Any,
    ) -> str:
        """Add Point, LineString, or Polygon columnar data via zero-copy binary comm buffers.

        Avoids GeoJSON string serialization by packing coordinates, ``startIndices``,
        per-feature RGBA colors, radii/widths/elevations, and compact columnar
        tooltip properties into typed binary arrays rendered directly on the GPU.

        Args:
            data: GeoDataFrame, PyArrow Table, Polars/pandas DataFrame, DuckDB
                relation, GeoJSON FeatureCollection, or list of dicts/coords.
            name: Optional layer name.
            geometry_type: ``"auto"``, ``"Point"``, ``"LineString"``, or ``"Polygon"``.
            lng_column: Explicit longitude column name (for point tables).
            lat_column: Explicit latitude column name (for point tables).
            color: Hex color string or RGB/RGBA tuple/list.
            color_column: Optional numeric or categorical column for per-feature colors.
            colormap: Continuous color ramp name (``viridis``, ``plasma``, ``magma``,
                ``coolwarm``, ``blues``, ``greens``, ``reds``).
            radius: Default point radius in pixels.
            radius_column: Optional numeric column for per-point radii.
            width: Default line width in pixels (for LineStrings).
            width_column: Optional numeric column for per-line widths.
            elevation: Default 3D extrusion height in meters (for Polygons).
            elevation_column: Optional numeric column for per-polygon elevations.
            extruded: Enable 3D polygon extrusion (defaults to ``True`` when
                ``elevation > 0`` or ``elevation_column`` is provided).
            pickable: Enable GPU hover and click picking.
            tooltip_properties: Column names to ship compactly for hover/click
                tooltips (``True`` includes all scalar columns, ``None``/``False``
                omits properties for maximum throughput).
            opacity: Layer opacity (0-1).
            fit_bounds: Fit the viewport to the layer bounds.
            embed_html_fallback: Include base64 fallback so ``to_html()`` works
                standalone without a live Jupyter comm.
            **kwargs: Additional renderer options (e.g., ``radiusScale``,
                ``widthScale``, ``elevationScale``, ``wireframe``).

        Returns:
            Layer identifier string.
        """
        layer_id: str = name or self._next_id("geoarrow")  # type: ignore[attr-defined]
        meta, buffers = pack_geoarrow(
            data,
            geometry_type=geometry_type,
            lng_column=lng_column,
            lat_column=lat_column,
            color=color,
            color_column=color_column,
            colormap=colormap,
            radius=radius,
            radius_column=radius_column,
            width=width,
            width_column=width_column,
            elevation=elevation,
            elevation_column=elevation_column,
            extruded=extruded,
            tooltip_properties=tooltip_properties,
        )
        call_kwargs: dict[str, Any] = {
            **meta,
            "id": layer_id,
            "name": layer_id,
            "opacity": opacity,
            "pickable": pickable,
            "fitBounds": fit_bounds,
            **kwargs,
        }
        # Note: buffersBase64 is computed lazily in MapWidget._get_export_js_calls()
        # during to_html()/to_dict() so live notebook sessions avoid duplicating
        # large binary payloads inside _js_calls. Keep _binary_replay_buffers
        # intact so live view reconnects still replay binary frames.
        self.call_js_method_binary("addGeoArrowLayer", buffers, **call_kwargs)  # type: ignore[attr-defined]
        if not embed_html_fallback:
            last_id = self._js_calls[-1].get("id")  # type: ignore[attr-defined]
            if isinstance(last_id, int) and hasattr(self, "_no_html_fallback_call_ids"):
                self._no_html_fallback_call_ids.add(last_id)  # type: ignore[attr-defined]
        layers = getattr(self, "_layers", {})
        self._layers = {  # type: ignore[attr-defined]
            **layers,
            layer_id: {
                "id": layer_id,
                "type": "geoarrow",
                "geometry_type": meta.get("geometryType", "Point"),
                "length": meta["length"],
                "bounds": meta["bounds"],
            },
        }
        return layer_id

    def add_local_vector_tiles(
        self,
        data: Any,
        name: str | None = None,
        max_features_per_tile: int = 5000,
        layer_type: str | None = None,
        paint: dict[str, Any] | None = None,
        fit_bounds: bool = True,
        host: str = "127.0.0.1",
        port: int = 0,
        **kwargs: Any,
    ) -> str:
        """Index a large local vector dataset behind the loopback spatial tile server.

        Registers ``data`` with an in-memory spatial grid index served on localhost
        (``/{token}/tiles/{id}/{z}/{x}/{y}.geojson`` and ``/{token}/bbox/{id}``) so
        the full dataset remains in the Python process rather than being serialized in
        full into notebook state.

        Note:
            The initial map layer fetches a capped preview from ``bbox_url`` (up to
            ``max_features_per_tile`` features, emitting a ``UserWarning`` when
            truncated) via ``add_geojson`` rather than streaming live per-tile requests
            on pan/zoom. The indexed ``tile_url`` template and ``bbox_url`` endpoint are
            stored on ``self._layers[layer_id]`` for viewport-driven bbox or tile queries.

        Args:
            data: GeoDataFrame, GeoJSON FeatureCollection, or feature list.
            name: Optional layer name.
            max_features_per_tile: Cap on features returned per tile/bbox request.
            layer_type: Optional MapLibre/Mapbox layer type.
            paint: Optional paint dictionary.
            fit_bounds: Fit the map viewport to the indexed layer bounds.
            host: Loopback bind host (default ``"127.0.0.1"``).
            port: Bind port (default ``0`` for an ephemeral port).
            **kwargs: Additional options forwarded to ``add_geojson`` when supported.

        Returns:
            Layer identifier string.
        """
        layer_id: str = name or self._next_id("local-vt")  # type: ignore[attr-defined]
        existing_layers = getattr(self, "_layers", {})
        prev_meta = existing_layers.get(layer_id)
        prev_server_key = (
            str(prev_meta["server_key"])
            if isinstance(prev_meta, dict) and prev_meta.get("server_key")
            else None
        )
        server_key = f"{uuid.uuid4().hex[:8]}-{layer_id}"
        info = register_local_vector_layer(
            layer_id=server_key,
            data=data,
            max_features_per_tile=max_features_per_tile,
            host=host,
            port=port,
        )
        if prev_server_key:
            unregister_local_vector_layer(prev_server_key)
        if info["feature_count"] > max_features_per_tile:
            warnings.warn(
                f"Layer {layer_id!r} has {info['feature_count']} features, exceeding "
                f"max_features_per_tile={max_features_per_tile}. The initial map layer "
                f"displays only the first {max_features_per_tile} features in insertion "
                f"order and does not auto-refetch on pan/zoom; query "
                f"m._layers[{layer_id!r}]['tile_url'] or ['bbox_url'] for viewport slicing.",
                UserWarning,
                stacklevel=2,
            )
        add_fn = getattr(self, "add_geojson", None)
        if callable(add_fn):
            add_kwargs: dict[str, Any] = {
                "name": layer_id,
                "fit_bounds": False,
            }
            if layer_type is not None:
                add_kwargs["layer_type"] = layer_type
            if paint is not None:
                add_kwargs["paint"] = paint
            add_kwargs.update(kwargs)
            add_fn(info["bbox_url"], **add_kwargs)
        if fit_bounds and info["bounds"] and hasattr(self, "fit_bounds"):
            self.fit_bounds(info["bounds"])  # type: ignore[attr-defined]
        layers = getattr(self, "_layers", {})
        self._layers = {  # type: ignore[attr-defined]
            **layers,
            layer_id: {
                "id": layer_id,
                "type": "local_vector_tiles",
                "server_key": server_key,
                "feature_count": info["feature_count"],
                "bounds": info["bounds"],
                "tile_url": info["tile_url"],
                "bbox_url": info["bbox_url"],
            },
        }
        return layer_id

    def add_geoparquet(
        self,
        source: str | Path,
        name: str | None = None,
        sql: str | None = None,
        where: str | None = None,
        limit: int | None = None,
        columns: list[str] | None = None,
        geometry_column: str | None = None,
        layer_type: str | None = None,
        paint: dict[str, Any] | None = None,
        fit_bounds: bool = True,
        **kwargs: Any,
    ) -> str:
        """Add a local or remote GeoParquet dataset to the map.

        - Remote ``http(s)://`` URLs are queried directly in the browser via
          lazy-loaded DuckDB-Wasm with HTTP range requests.
        - Local file paths are read in Python via DuckDB, GeoPandas, or PyArrow.

        Args:
            source: Remote URL or local path to a ``.parquet`` / ``.geoparquet`` file.
            name: Optional layer ID.
            sql: Optional full DuckDB SQL query.
            where: Optional SQL ``WHERE`` clause filter.
            limit: Optional maximum number of features to return.
            columns: Optional list of column names to project.
            geometry_column: Optional explicit geometry column name.
            layer_type: Optional MapLibre/Mapbox layer type.
            paint: Optional paint styling dictionary.
            fit_bounds: Whether to fit viewport to data bounds.
            **kwargs: Additional layer options.

        Returns:
            Layer identifier string.
        """
        layer_id: str = name or self._next_id("geoparquet")  # type: ignore[attr-defined]
        src_str = str(source)
        if src_str.startswith(("http://", "https://")):
            self.call_js_method(  # type: ignore[attr-defined]
                "addGeoParquetLayer",
                id=layer_id,
                url=src_str,
                sql=sql,
                where=where,
                limit=limit,
                columns=columns,
                geometryColumn=geometry_column,
                layerType=layer_type,
                paint=paint,
                fitBounds=fit_bounds,
                **kwargs,
            )
            layers = getattr(self, "_layers", {})
            self._layers = {  # type: ignore[attr-defined]
                **layers,
                layer_id: {"id": layer_id, "type": "geoparquet", "url": src_str},
            }
            return layer_id

        geojson = geoparquet_to_geojson(
            src_str,
            sql=sql,
            where=where,
            limit=limit,
            columns=columns,
            geometry_column=geometry_column,
        )
        add_fn = getattr(self, "add_geojson", None)
        if callable(add_fn):
            add_kwargs: dict[str, Any] = {"name": layer_id, "fit_bounds": fit_bounds}
            if layer_type is not None:
                add_kwargs["layer_type"] = layer_type
            if paint is not None:
                add_kwargs["paint"] = paint
            add_kwargs.update(kwargs)
            try:
                add_fn(geojson, **add_kwargs)
            except TypeError:
                add_fn(geojson, name=layer_id)
        return layer_id

    def query_sql(
        self,
        sql: str,
        name: str | None = None,
        local: bool = False,
        layer_type: str | None = None,
        paint: dict[str, Any] | None = None,
        fit_bounds: bool = True,
        **kwargs: Any,
    ) -> str:
        """Execute a trusted DuckDB spatial SQL query and visualize the resulting features.

        Warning:
            When ``local=True``, ``sql`` executes directly in an unrestricted
            local DuckDB session (which can read/write local files). Pass only
            trusted SQL strings, never untrusted user input.

        Args:
            sql: SQL query returning geometries (or ``lng``/``lat`` columns).
            name: Optional output layer name.
            local: If ``True``, execute in Python DuckDB instead of browser DuckDB-Wasm.
            layer_type: Optional MapLibre/Mapbox layer type.
            paint: Optional paint styling dict.
            fit_bounds: Fit map viewport to query results.
            **kwargs: Extra layer options.

        Returns:
            Layer identifier string.
        """
        layer_id: str = name or self._next_id("sql")  # type: ignore[attr-defined]
        if local:
            import duckdb

            from ..adapters import duckdb_to_geojson

            con = duckdb.connect()
            try:
                try:
                    con.execute("INSTALL spatial; LOAD spatial;")
                except Exception:
                    pass
                geojson = duckdb_to_geojson(con.execute(sql))
            finally:
                con.close()
            add_fn = getattr(self, "add_geojson", None)
            if callable(add_fn):
                try:
                    add_fn(
                        geojson,
                        name=layer_id,
                        layer_type=layer_type,
                        paint=paint,
                        fit_bounds=fit_bounds,
                        **kwargs,
                    )
                except TypeError:
                    add_fn(geojson, name=layer_id)
            return layer_id

        self.call_js_method(  # type: ignore[attr-defined]
            "querySql",
            id=layer_id,
            sql=sql,
            layerType=layer_type,
            paint=paint,
            fitBounds=fit_bounds,
            **kwargs,
        )
        layers = getattr(self, "_layers", {})
        self._layers = {  # type: ignore[attr-defined]
            **layers,
            layer_id: {"id": layer_id, "type": "sql", "sql": sql},
        }
        return layer_id

    def add_xarray(
        self,
        da: Any,
        name: str | None = None,
        colormap: str = "viridis",
        vmin: float | None = None,
        vmax: float | None = None,
        nodata: float | None = None,
        indexes: list[int] | int | None = None,
        opacity: float = 0.85,
        fit_bounds: bool = True,
        **kwargs: Any,
    ) -> str:
        """Render an in-memory ``xarray.DataArray`` directly as a georeferenced overlay.

        Requires no external tile server. Converts the DataArray to a base64
        PNG image overlay with WGS84 coordinates.
        """
        layer_id: str = name or self._next_id("xarray")  # type: ignore[attr-defined]
        data_url, bounds = xarray_to_image_overlay(
            da,
            colormap=colormap,
            vmin=vmin,
            vmax=vmax,
            nodata=nodata,
            indexes=indexes,
        )
        west, south, east, north = bounds
        if hasattr(self, "add_image_layer"):
            # MapLibre/Mapbox take 4 corners [TL, TR, BR, BL]
            coordinates = [
                [west, north],
                [east, north],
                [east, south],
                [west, south],
            ]
            self.add_image_layer(  # type: ignore[attr-defined]
                url=data_url,
                coordinates=coordinates,
                name=layer_id,
                opacity=opacity,
                **kwargs,
            )
        elif hasattr(self, "add_bitmap_layer"):
            self.add_bitmap_layer(  # type: ignore[attr-defined]
                image=data_url,
                bounds=bounds,
                name=layer_id,
                opacity=opacity,
                **kwargs,
            )
        elif hasattr(self, "add_image_overlay"):
            self.add_image_overlay(  # type: ignore[attr-defined]
                url=data_url,
                bounds=bounds,
                name=layer_id,
                opacity=opacity,
                **kwargs,
            )
        if fit_bounds and hasattr(self, "fit_bounds"):
            self.fit_bounds(bounds)  # type: ignore[attr-defined]
        return layer_id
