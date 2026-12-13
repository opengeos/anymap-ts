"""Shared Python mixin for GeoArrow, GeoParquet, DuckDB SQL, and xarray raster layers."""

from __future__ import annotations

import inspect
import uuid
import warnings
from pathlib import Path
from typing import Any

from ..adapters import geoparquet_to_geojson, xarray_to_image_overlay
from ..geoarrow import pack_geoarrow
from ..raster_math import band_math_to_image_overlay, compute_band_math
from ..stac import build_zarr_scrubber_config, search_stac_catalog
from ..streaming import StreamLayerHandle
from ..utils import to_geojson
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

    def add_stream_layer(
        self,
        name: str | None = None,
        url: str | None = None,
        protocol: str = "push",
        max_features: int = 1000,
        trail_length: int = 0,
        id_field: str | None = None,
        color: str = "#22d3ee",
        radius: float = 6.0,
        opacity: float = 0.9,
        initial_features: Any = None,
        **kwargs: Any,
    ) -> StreamLayerHandle:
        """Create a real-time streaming geospatial layer (push, async, WebSocket, or SSE).

        Returns a :class:`~anymap_ts.streaming.StreamLayerHandle` with ``.push()``,
        ``.stream_async()``, ``.clear()``, and ``.remove()``.
        """
        layer_id: str = name or self._next_id("stream")  # type: ignore[attr-defined]
        handle = StreamLayerHandle(
            widget=self,
            layer_id=layer_id,
            max_features=max_features,
            trail_length=trail_length,
            id_field=id_field,
        )
        self.call_js_method(  # type: ignore[attr-defined]
            "addStreamLayer",
            id=layer_id,
            url=url,
            protocol=protocol,
            maxFeatures=max_features,
            trailLength=trail_length,
            idField=id_field,
            color=color,
            radius=radius,
            opacity=opacity,
            **kwargs,
        )
        if initial_features is not None:
            handle.push(initial_features)
        layers = getattr(self, "_layers", {})
        self._layers = {  # type: ignore[attr-defined]
            **layers,
            layer_id: {
                "id": layer_id,
                "type": "stream",
                "protocol": protocol,
                "max_features": max_features,
                "trail_length": trail_length,
            },
        }
        return handle

    def push_stream_features(self, name: str, features: Any) -> None:
        """Push a batch of features directly to an existing streaming layer by ID."""
        call_fn: Any = getattr(
            self, "_call_js_method_ephemeral", self.call_js_method  # type: ignore[attr-defined]
        )
        call_fn("pushStreamFeatures", id=name, features=features)

    def remove_stream_layer(self, name: str) -> None:
        """Remove a streaming layer by ID."""
        layers = getattr(self, "_layers", None)
        if isinstance(layers, dict) and name in layers:
            updated = dict(layers)
            del updated[name]
            self._layers = updated  # type: ignore[attr-defined]
        remove_dict_fn = getattr(self, "_remove_from_layer_dict", None)
        if callable(remove_dict_fn):
            remove_dict_fn(name)
        self.call_js_method("removeStreamLayer", id=name)  # type: ignore[attr-defined]

    def add_attribute_table(
        self,
        data: Any,
        name: str | None = None,
        columns: list[str] | None = None,
        title: str = "Attribute Table",
        collapsed: bool = False,
        max_visible_rows: int = 200,
    ) -> None:
        """Attach an interactive sortable, filterable Attribute Table drawer with CSV export."""
        payload = data
        if not isinstance(data, (list, dict)):
            payload = to_geojson(data)
        elif isinstance(data, dict) and data.get("type") == "Feature":
            payload = {"type": "FeatureCollection", "features": [data]}
        self.call_js_method(  # type: ignore[attr-defined]
            "addAttributeTable",
            name=name or title,
            title=title,
            data=payload,
            columns=columns,
            collapsed=collapsed,
            maxVisibleRows=max_visible_rows,
        )

    def remove_attribute_table(self) -> None:
        """Remove the dockable Attribute Table drawer."""
        self.call_js_method("removeAttributeTable")  # type: ignore[attr-defined]

    def add_sql_console(
        self,
        default_sql: str = "SELECT 'San Francisco' AS city, -122.4194 AS lng, 37.7749 AS lat",
        presets: list[dict[str, str]] | None = None,
        title: str = "DuckDB Spatial SQL",
        layer_id: str = "sql-console-result",
        collapsed: bool = False,
    ) -> None:
        """Attach an interactive browser-side DuckDB Spatial SQL Console drawer."""
        self.call_js_method(  # type: ignore[attr-defined]
            "addSqlConsole",
            title=title,
            defaultSql=default_sql,
            presets=presets,
            layerId=layer_id,
            collapsed=collapsed,
        )

    def remove_sql_console(self) -> None:
        """Remove the SQL Console drawer."""
        self.call_js_method("removeSqlConsole")  # type: ignore[attr-defined]

    def add_band_math_layer(
        self,
        bands: dict[str, Any],
        bounds: list[float] | tuple[float, float, float, float],
        expression: str | None = None,
        preset: str | None = None,
        name: str | None = None,
        colormap: str = "rdylgn",
        vmin: float | None = None,
        vmax: float | None = None,
        nodata: float | None = None,
        opacity: float = 0.85,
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
            computed, bounds=bounds, colormap=colormap, vmin=vmin, vmax=vmax
        )
        west, south, east, north = norm_bounds
        if hasattr(self, "add_image_layer"):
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
                bounds=norm_bounds,
                name=layer_id,
                opacity=opacity,
                **kwargs,
            )
        elif hasattr(self, "add_image_overlay"):
            self.add_image_overlay(  # type: ignore[attr-defined]
                url=data_url,
                bounds=norm_bounds,
                name=layer_id,
                opacity=opacity,
                **kwargs,
            )
        if fit_bounds and hasattr(self, "fit_bounds"):
            self.fit_bounds(norm_bounds)  # type: ignore[attr-defined]
        return layer_id

    def add_gpu_band_math(
        self,
        bands: dict[str, Any],
        bounds: list[float] | tuple[float, float, float, float],
        *,
        preset: str | None = None,
        expression: str | None = None,
        name: str | None = None,
        colormap: str = "rdylgn",
        vmin: float | None = None,
        vmax: float | None = None,
        nodata: float | None = None,
        opacity: float = 0.85,
        azimuth: float = 315.0,
        altitude: float = 45.0,
        cell_size: float = 1.0,
        fit_bounds: bool = True,
    ) -> str:
        """Send float32 raster band buffers to the browser for WebGL GPU band-math evaluation.

        Args:
            bands: Mapping of band names (e.g. ``{"nir": arr1, "red": arr2}`` or
                ``{"b0": ..., "b1": ...}``) to 2D numeric arrays of identical shape.
            bounds: Geographic ``[west, south, east, north]`` bounding box.
            preset: Optional GPU preset (``ndvi``, ``ndwi``, ``evi``, ``savi``,
                ``nbr``, ``hillshade``, ``slope``).
            expression: Optional arithmetic expression referencing ``b0``/``b1``/``b2``
                or aliases (``nir``, ``red``, ``green``, ``blue``, ``swir``, ``dem``).
            name: Optional layer identifier.
            colormap: Color ramp name (``rdylgn``, ``viridis``, ``plasma``,
                ``coolwarm``, ``grayscale``).
            vmin: Optional lower value clamp.
            vmax: Optional upper value clamp.
            nodata: Optional nodata sentinel value.
            opacity: Layer opacity (0-1).
            azimuth: Sun azimuth for ``hillshade`` preset.
            altitude: Sun altitude for ``hillshade`` preset.
            cell_size: Cell size in ground units for ``hillshade``/``slope``.
            fit_bounds: Fit the map viewport to ``bounds``.

        Returns:
            Layer identifier string.
        """
        import numpy as np

        if not bands:
            raise ValueError("bands must contain at least one 2D array")
        if len(bounds) != 4:
            raise ValueError("bounds must be [west, south, east, north]")

        # Preserve explicit slot indices (0: b0/nir/dem, 1: b1/red/green/swir, 2: b2/blue)
        lower_map = {
            k.lower(): np.asarray(v, dtype=np.float32) for k, v in bands.items()
        }
        slot_groups = (
            ("b0", "nir", "dem", "elevation"),
            ("b1", "red", "green", "swir"),
            ("b2", "blue"),
        )
        slot_map: dict[int, str] = {}
        used_keys: set[str] = set()
        for slot_idx, group in enumerate(slot_groups):
            match = next(
                (g for g in group if g in lower_map and g not in used_keys), None
            )
            if match is not None:
                slot_map[slot_idx] = match
                used_keys.add(match)
        for k in lower_map:
            if k in used_keys:
                continue
            free_slot = next((s for s in (0, 1, 2) if s not in slot_map), None)
            if free_slot is not None:
                slot_map[free_slot] = k
                used_keys.add(k)

        band_slots = sorted(slot_map.keys())
        arrays = [
            np.ascontiguousarray(lower_map[slot_map[s]], dtype="<f4")
            for s in band_slots
        ]
        if arrays[0].ndim != 2:
            raise ValueError(f"Expected 2D band arrays, got shape {arrays[0].shape}")
        height, width = arrays[0].shape
        for arr in arrays[1:]:
            if arr.shape != (height, width):
                raise ValueError(
                    f"All band arrays must share shape {(height, width)}, got {arr.shape}"
                )

        buffers = [arr.tobytes() for arr in arrays]
        layer_id: str = name or self._next_id("gpu-band-math")  # type: ignore[attr-defined]
        norm_bounds = [float(b) for b in bounds]
        self.call_js_method_binary(  # type: ignore[attr-defined]
            "addGpuBandMathLayer",
            buffers,
            id=layer_id,
            name=layer_id,
            width=int(width),
            height=int(height),
            bounds=norm_bounds,
            bandSlots=band_slots,
            preset=preset,
            expression=expression,
            colormap=colormap,
            vmin=vmin,
            vmax=vmax,
            nodata=nodata,
            opacity=float(opacity),
            azimuth=float(azimuth),
            altitude=float(altitude),
            cellSize=float(cell_size),
        )
        backend_fn = getattr(self, "_backend_name", None)
        backend_name = backend_fn() if callable(backend_fn) else ""
        if backend_name == "maplibre":
            layers = getattr(self, "_layers", {})
            if isinstance(layers, dict):
                self._layers = {  # type: ignore[attr-defined]
                    **layers,
                    layer_id: {
                        "id": layer_id,
                        "type": "raster",
                        "source": f"{layer_id}-source",
                        "bounds": norm_bounds,
                    },
                }
            add_dict_fn = getattr(self, "_add_to_layer_dict", None)
            if callable(add_dict_fn):
                add_dict_fn(layer_id, "Raster")
        if fit_bounds and hasattr(self, "fit_bounds"):
            self.fit_bounds(norm_bounds)  # type: ignore[attr-defined]
        return layer_id

    def add_zarr_scrubber(
        self,
        layer_id: str,
        dimensions: dict[str, list[Any]],
        initial: dict[str, Any] | None = None,
        title: str = "Zarr Dimensions",
        position: str = "bottom-left",
    ) -> None:
        """Attach an interactive multi-axis 4D Zarr dimension scrubber control."""
        cfg = build_zarr_scrubber_config(
            layer_id=layer_id,
            dimensions=dimensions,
            initial=initial,
            title=title,
            position=position,
        )
        self.call_js_method("addZarrScrubber", **cfg)  # type: ignore[attr-defined]

    def remove_zarr_scrubber(self) -> None:
        """Remove the Zarr dimension scrubber control."""
        self.call_js_method("removeZarrScrubber")  # type: ignore[attr-defined]

    def add_stac_search(
        self,
        catalog_url: str = "https://earth-search.aws.element84.com/v1",
        collections: list[str] | None = None,
        datetime: str | None = None,
        limit: int = 15,
        layer_id: str = "stac-search-results",
        position: str = "top-right",
    ) -> None:
        """Attach an interactive STAC API catalog search panel to the map."""
        self.call_js_method(  # type: ignore[attr-defined]
            "addStacSearch",
            catalogUrl=catalog_url,
            collections=collections,
            datetime=datetime,
            limit=limit,
            layerId=layer_id,
            position=position,
        )

    def remove_stac_search(self) -> None:
        """Remove the STAC search panel."""
        self.call_js_method("removeStacSearch")  # type: ignore[attr-defined]

    def search_stac(
        self,
        catalog_url: str,
        bbox: list[float] | tuple[float, float, float, float] | None = None,
        collections: list[str] | None = None,
        datetime: str | None = None,
        query: dict[str, Any] | None = None,
        limit: int = 20,
        name: str = "stac-results",
        fit_bounds: bool = True,
    ) -> dict[str, Any]:
        """Query a STAC API in Python, add matched footprints to the map, and return GeoJSON."""
        fc = search_stac_catalog(
            catalog_url=catalog_url,
            bbox=bbox,
            collections=collections,
            datetime=datetime,
            query=query,
            limit=limit,
        )
        add_fn = getattr(self, "add_geojson", None)
        if callable(add_fn) and fc.get("features"):
            params = inspect.signature(add_fn).parameters
            supports_fit_bounds = "fit_bounds" in params or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
            )
            if supports_fit_bounds:
                add_fn(fc, name=name, fit_bounds=fit_bounds)
            else:
                add_fn(fc, name=name)
        return fc
