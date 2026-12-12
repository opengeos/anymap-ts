"""Shared Python mixin for GeoArrow, GeoParquet, DuckDB SQL, and xarray raster layers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..adapters import geoparquet_to_geojson, xarray_to_image_overlay
from ..geoarrow import pack_geoarrow_points
from ..raster_math import band_math_to_image_overlay, compute_band_math
from ..stac import build_zarr_scrubber_config, search_stac_catalog
from ..streaming import StreamLayerHandle
from ..utils import to_geojson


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
        **kwargs: Any,
    ) -> str:
        """Add point/columnar data using zero-copy binary comm buffers.

        Avoids GeoJSON string serialization by packing coordinates, RGBA colors,
        and per-feature radii into typed binary arrays sent via anywidget's
        binary comm frames.

        Args:
            data: GeoDataFrame, PyArrow Table, Polars/pandas DataFrame, DuckDB
                relation, GeoJSON FeatureCollection, or list of dicts/coords.
            name: Optional layer name.
            lng_column: Explicit longitude column name.
            lat_column: Explicit latitude column name.
            color: Hex color string or RGB/RGBA tuple/list.
            radius: Default point radius in pixels.
            radius_column: Optional numeric column for per-point radii.
            opacity: Layer opacity (0-1).
            fit_bounds: Fit the viewport to the layer bounds.
            embed_html_fallback: Include base64 fallback so ``to_html()`` works
                standalone without a live Jupyter comm.
            **kwargs: Additional renderer options.

        Returns:
            Layer identifier string.
        """
        layer_id: str = name or self._next_id("geoarrow")  # type: ignore[attr-defined]
        meta, buffers = pack_geoarrow_points(
            data,
            lng_column=lng_column,
            lat_column=lat_column,
            color=color,
            radius=radius,
            radius_column=radius_column,
        )
        call_kwargs: dict[str, Any] = {
            **meta,
            "id": layer_id,
            "name": layer_id,
            "opacity": opacity,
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
                "length": meta["length"],
                "bounds": meta["bounds"],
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
        self.call_js_method("pushStreamFeatures", id=name, features=features)  # type: ignore[attr-defined]

    def remove_stream_layer(self, name: str) -> None:
        """Remove a streaming layer by ID."""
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
            try:
                add_fn(fc, name=name, fit_bounds=fit_bounds)
            except TypeError:
                add_fn(fc, name=name)
        return fc
