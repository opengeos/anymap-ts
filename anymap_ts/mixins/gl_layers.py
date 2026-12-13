"""Shared GL layer management, styling, querying, and GeoJSON export mixin."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..typing import ProjectionType


class GLLayersMixin:
    """Mixin providing shared layer, styling, filter, query, and export methods for GL maps."""

    if TYPE_CHECKING:
        _layer_dict: dict[str, list[str]]
        _layers: dict[str, Any]
        _sources: dict[str, Any]
        _queried_features: dict[str, Any]

        def call_js_method(self, method: str, *args: Any, **kwargs: Any) -> None: ...
        def _call_js_method_ephemeral(
            self, method: str, *args: Any, **kwargs: Any
        ) -> None: ...
        async def _call_js_rpc_async(
            self, method: str, *args: Any, timeout: float = 15.0, **kwargs: Any
        ) -> Any: ...
        def _process_deck_data(self, data: Any) -> Any: ...

    def _add_to_layer_dict(self, layer_id: str, category: str = "Overlays") -> None:
        """Add a layer to the layer dictionary for UI tracking.

        Args:
            layer_id: The layer identifier.
            category: The category to add the layer to (e.g., "Overlays", "Raster").
        """
        layers = self._layer_dict.get(category, [])
        if layer_id not in layers:
            self._layer_dict = {
                **self._layer_dict,
                category: layers + [layer_id],
            }

    def _remove_from_layer_dict(self, layer_id: str) -> None:
        """Remove a layer from the layer dictionary.

        Args:
            layer_id: The layer identifier to remove.
        """
        new_dict = {}
        for category, layers in self._layer_dict.items():
            if layer_id in layers:
                new_layers = [lid for lid in layers if lid != layer_id]
                if new_layers:  # Only keep category if it still has layers
                    new_dict[category] = new_layers
            else:
                new_dict[category] = layers
        self._layer_dict = new_dict

    def _remove_layer_internal(self, layer_id: str, js_method: str) -> None:
        """Internal helper to remove a layer.

        Args:
            layer_id: The layer identifier to remove.
            js_method: The JavaScript method to call for removal.
        """
        if layer_id in self._layers:
            layers = dict(self._layers)
            del layers[layer_id]
            self._layers = layers
        self._remove_from_layer_dict(layer_id)
        self.call_js_method(js_method, layer_id)

    def _validate_opacity(self, opacity: float, param_name: str = "opacity") -> float:
        """Validate opacity value is between 0 and 1.

        Args:
            opacity: The opacity value to validate.
            param_name: Name of the parameter for error messages.

        Returns:
            The validated opacity value.

        Raises:
            ValueError: If opacity is not between 0 and 1.
        """
        if not 0 <= opacity <= 1:
            raise ValueError(f"{param_name} must be between 0 and 1, got {opacity}")
        return opacity

    def _validate_position(self, position: str) -> str:
        """Validate control position is valid.

        Args:
            position: The position string to validate.

        Returns:
            The validated position string.

        Raises:
            ValueError: If position is not valid.
        """
        valid_positions = ["top-left", "top-right", "bottom-left", "bottom-right"]
        if position not in valid_positions:
            raise ValueError(
                f"Position must be one of: {', '.join(valid_positions)}, got '{position}'"
            )
        return position

    _LAYER_TYPE_REMOVERS: dict[str, str] = {
        "marker": "remove_marker",
        "markers": "remove_marker",
        "cog": "remove_cog_layer",
        "zarr": "remove_zarr_layer",
        "pmtiles": "remove_pmtiles_layer",
        "cluster": "remove_cluster_layer",
        "flatgeobuf": "remove_flatgeobuf",
        "gaussian-splat": "remove_gaussian_splat",
        "video": "remove_video_layer",
        "lidar": "remove_lidar_layer",
        "stream": "remove_stream_layer",
        "animation": "stop_animation",
    }

    def _update_layer_meta(self, layer_id: str, **updates: Any) -> None:
        """Merge updated state fields into ``self._layers[layer_id]`` if changed."""
        lid = str(layer_id)
        existing = self._layers.get(lid)
        if not isinstance(existing, dict):
            return
        if all(k in existing and existing[k] == v for k, v in updates.items()):
            return
        self._layers = {**self._layers, lid: {**existing, **updates}}

    def set_visibility(self, layer_id: str, visible: bool) -> None:
        """Set layer visibility.

        Args:
            layer_id: Layer identifier
            visible: Whether layer should be visible
        """
        lid = str(layer_id)
        updates: dict[str, Any] = {"visible": bool(visible)}
        existing = self._layers.get(lid)
        if (
            isinstance(existing, dict)
            and isinstance(existing.get("layout"), dict)
            and "visibility" in existing["layout"]
        ):
            updates["layout"] = {
                **existing["layout"],
                "visibility": "visible" if visible else "none",
            }
        self._update_layer_meta(lid, **updates)
        self.call_js_method("setVisibility", lid, visible)

    def set_opacity(self, layer_id: str, opacity: float) -> None:
        """Set layer opacity.

        Args:
            layer_id: Layer identifier
            opacity: Opacity value between 0 and 1
        """
        lid = str(layer_id)
        self._validate_opacity(opacity)
        self._update_layer_meta(lid, opacity=float(opacity))
        self.call_js_method("setOpacity", lid, opacity)

    def set_paint_property(self, layer_id: str, property_name: str, value: Any) -> None:
        """Set a paint property for a layer.

        Args:
            layer_id: Layer identifier.
            property_name: Name of the paint property (e.g., 'fill-color').
            value: New value for the property.

        Example:
            >>> m.set_paint_property("my-layer", "fill-color", "#ff0000")
            >>> m.set_paint_property("my-layer", "fill-opacity", 0.5)
        """
        lid = str(layer_id)
        if lid in self._layers and isinstance(self._layers[lid], dict):
            existing_paint = self._layers[lid].get("paint")
            paint = dict(existing_paint) if isinstance(existing_paint, dict) else {}
            paint[property_name] = value
            self._update_layer_meta(lid, paint=paint)
        self.call_js_method("setPaintProperty", lid, property_name, value)

    def set_layout_property(
        self, layer_id: str, property_name: str, value: Any
    ) -> None:
        """Set a layout property for a layer.

        Args:
            layer_id: Layer identifier.
            property_name: Name of the layout property (e.g., 'visibility').
            value: New value for the property.

        Example:
            >>> m.set_layout_property("my-layer", "visibility", "none")
        """
        lid = str(layer_id)
        if lid in self._layers and isinstance(self._layers[lid], dict):
            existing_layout = self._layers[lid].get("layout")
            layout = dict(existing_layout) if isinstance(existing_layout, dict) else {}
            layout[property_name] = value
            updates: dict[str, Any] = {"layout": layout}
            if property_name == "visibility":
                updates["visible"] = value != "none"
            self._update_layer_meta(lid, **updates)
        self.call_js_method("setLayoutProperty", lid, property_name, value)

    def set_filter(
        self,
        layer_id: str,
        filter_expression: list | None = None,
        *,
        filter: list | None = None,
    ) -> None:
        """Set or clear a filter on a map layer.

        Uses MapLibre GL JS filter expressions to show/hide features.

        Args:
            layer_id: The layer to apply the filter to.
            filter_expression: A MapLibre filter expression (list).
                Pass None to clear the filter.
            filter: Canonical alias for ``filter_expression``.

        Example:
            >>> m.set_filter("states-layer", [">=", ["get", "density"], 100])
            >>> m.set_filter("states-layer", None)  # Clear filter
        """
        lid = str(layer_id)
        if (
            filter_expression is not None
            and filter is not None
            and filter_expression != filter
        ):
            raise ValueError(
                "Conflicting filter arguments: pass either 'filter_expression' or 'filter'."
            )
        effective = filter if filter is not None else filter_expression
        self._update_layer_meta(lid, filter=effective)
        self.call_js_method(
            "setFilter",
            layerId=lid,
            filter=effective,
        )

    def move_layer(self, layer_id: str, before_id: str | None = None) -> None:
        """Move a layer in the layer stack.

        Args:
            layer_id: Layer identifier to move.
            before_id: ID of layer to move before. If None, moves to top.

        Example:
            >>> m.move_layer("my-layer", "other-layer")  # Move before other-layer
            >>> m.move_layer("my-layer")  # Move to top
        """
        self.call_js_method("moveLayer", layer_id, before_id)

    def get_layer(self, layer_id: str) -> dict | None:
        """Get layer configuration by ID.

        Args:
            layer_id: Layer identifier.

        Returns:
            Layer configuration dict or None if not found.
        """
        return self._layers.get(layer_id)

    def get_layer_ids(self) -> list[str]:
        """Get list of all layer IDs.

        Returns:
            List of layer identifiers.
        """
        return list(self._layers.keys())

    def remove_layer(self, layer_id: str) -> None:
        """Remove a layer from the map.

        Automatically dispatches to the specialized removal handler when
        ``layer_id`` refers to a marker, COG, WASM COG, Zarr, PMTiles,
        cluster, FlatGeobuf, Gaussian Splat, video, LiDAR, stream, animation,
        or Deck.gl layer. For standard MapLibre/Mapbox layers, also removes
        its associated source from ``_sources`` if no other layer references it.

        Args:
            layer_id: Layer identifier to remove
        """
        lid = str(layer_id)
        meta = self._layers.get(lid)
        if isinstance(meta, dict):
            remover_name: str | None = None
            if meta.get("backend") == "cog-tiler-wasm":
                remover_name = "remove_cog_wasm_layer"
            elif meta.get("deck_type"):
                remover_name = "remove_deck_layer"
            else:
                layer_type = meta.get("type")
                if isinstance(layer_type, str):
                    remover_name = self._LAYER_TYPE_REMOVERS.get(layer_type)
            if remover_name is not None:
                remover = getattr(self, remover_name, None)
                if callable(remover):
                    remover(lid)
                    return

        source_id: str | None = None
        if lid in self._layers:
            layers = dict(self._layers)
            removed = layers.pop(lid)
            if isinstance(removed, dict):
                if isinstance(removed.get("source"), str):
                    source_id = removed["source"]
                if isinstance(removed.get("server_key"), str) and removed["server_key"]:
                    from ..vector_tiles import unregister_local_vector_layer

                    unregister_local_vector_layer(removed["server_key"])
            self._layers = layers
        if source_id is None:
            source_id = f"{lid}-source"
        if source_id in self._sources:
            still_used = any(
                isinstance(cfg, dict) and cfg.get("source") == source_id
                for cfg in self._layers.values()
            )
            if not still_used:
                sources = dict(self._sources)
                del sources[source_id]
                self._sources = sources
        self._remove_from_layer_dict(lid)
        self.call_js_method("removeLayer", lid)

    def add_hover_effect(
        self,
        layer_id: str,
        highlight_color: str | None = None,
        highlight_opacity: float | None = None,
        highlight_outline_width: float = 2,
        **kwargs,
    ) -> None:
        """Add hover highlight effect to an existing layer.

        When the mouse hovers over a feature, it will be highlighted with
        the specified styles.

        Args:
            layer_id: Layer identifier to add hover effect to.
            highlight_color: Override fill/line color on hover. If None,
                the original color is kept but opacity/outline changes.
            highlight_opacity: Override opacity on hover.
            highlight_outline_width: Outline width on hover.
            **kwargs: Additional hover effect options.

        Example:
            >>> from anymap_ts import Map
            >>> m = Map()
            >>> m.add_geojson("states.geojson", name="states")
            >>> m.add_hover_effect("states", highlight_opacity=0.9)
        """
        self.call_js_method(
            "addHoverEffect",
            layerId=layer_id,
            highlightColor=highlight_color,
            highlightOpacity=highlight_opacity,
            highlightOutlineWidth=highlight_outline_width,
            **kwargs,
        )

    def add_tooltip(
        self,
        layer_id: str,
        template: str | None = None,
        properties: list[str] | None = None,
        **kwargs: Any,
    ) -> None:
        """Add a tooltip that shows on feature hover.

        Shows formatted information when hovering over features in a layer.

        Args:
            layer_id: The ID of the layer to add tooltips to.
            template: HTML template with {property} placeholders.
                Example: "Name: {name}<br>Population: {pop}".
            properties: List of property names to display. If None and no
                template, all properties are shown.
            **kwargs: Additional tooltip options.

        Example:
            >>> m = MapLibreMap()
            >>> m.add_geojson("data.geojson", name="cities")
            >>> m.add_tooltip("cities", template="<b>{name}</b><br>Pop: {population}")
        """
        self.call_js_method(
            "addTooltip",
            layerId=str(layer_id),
            template=template or "",
            properties=properties,
            **kwargs,
        )

    def remove_tooltip(self, layer_id: str) -> None:
        """Remove tooltip from a layer.

        Args:
            layer_id: The layer identifier.
        """
        self.call_js_method("removeTooltip", layerId=str(layer_id))

    def add_popup(
        self,
        layer_id: str,
        properties: list[str] | None = None,
        template: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Add popup on click for a layer.

        Configures a layer to show a popup when features are clicked.

        Args:
            layer_id: Layer identifier to add popup to.
            properties: List of property names to display. If None, shows all.
            template: Custom HTML template for popup content. Use {property_name}
                placeholders for values. If None, auto-generates table.
            **kwargs: Additional popup options (maxWidth, closeButton, etc.).

        Example:
            >>> m.add_vector(geojson, name="cities")
            >>> m.add_popup("cities", properties=["name", "population"])
            >>> # Or with custom template:
            >>> m.add_popup("cities", template="<h3>{name}</h3><p>Pop: {population}</p>")
        """
        self.call_js_method(
            "addPopup",
            layerId=str(layer_id),
            properties=properties,
            template=template,
            **kwargs,
        )

    def remove_popup(self, layer_id: str) -> None:
        """Remove click popup handlers from a layer.

        Args:
            layer_id: The layer identifier.
        """
        self.call_js_method("removePopup", layerId=str(layer_id))

    def query_rendered_features(
        self,
        geometry: Any | None = None,
        layers: list[str] | None = None,
        filter_expression: list | None = None,
        *,
        filter: list | None = None,
    ) -> dict:
        """Query features currently rendered on the map.

        Results are stored in the `queried_features` property. For single-cell
        awaitable results in Jupyter, prefer :meth:`query_rendered_features_async`.

        Args:
            geometry: Optional point {x, y} or bounding box [[x1, y1], [x2, y2]]
                to limit the query area. If None, queries the entire viewport.
            layers: Optional list of layer IDs to query. If None, queries all
                layers.
            filter_expression: Optional MapLibre filter expression to further
                filter results.
            filter: Canonical alias for ``filter_expression``.

        Returns:
            The current queried features dict (may not yet reflect this query
            if called immediately; use the `queried_features` property).

        Example:
            >>> m.query_rendered_features(layers=["states-layer"])
            >>> features = m.queried_features
        """
        if (
            filter_expression is not None
            and filter is not None
            and filter_expression != filter
        ):
            raise ValueError(
                "Conflicting filter arguments: pass either 'filter_expression' or 'filter'."
            )
        effective_filter = filter if filter is not None else filter_expression
        kwargs: dict[str, Any] = {}
        if geometry is not None:
            kwargs["geometry"] = geometry
        if layers is not None:
            kwargs["layers"] = layers
        if effective_filter is not None:
            kwargs["filter"] = effective_filter

        self._call_js_method_ephemeral("queryRenderedFeatures", **kwargs)
        return self._queried_features

    def query_source_features(
        self,
        source_id: str,
        source_layer: str | None = None,
        filter_expression: list | None = None,
        *,
        filter: list | None = None,
    ) -> dict:
        """Query features from a source, including features not currently visible.

        Results are stored in the `queried_features` property. For single-cell
        awaitable results in Jupyter, prefer :meth:`query_source_features_async`.

        Args:
            source_id: The source to query.
            source_layer: Optional source layer for vector tile sources.
            filter_expression: Optional MapLibre filter expression.
            filter: Canonical alias for ``filter_expression``.

        Returns:
            The current queried features dict.

        Example:
            >>> m.query_source_features("states-source")
            >>> features = m.queried_features
        """
        if (
            filter_expression is not None
            and filter is not None
            and filter_expression != filter
        ):
            raise ValueError(
                "Conflicting filter arguments: pass either 'filter_expression' or 'filter'."
            )
        effective_filter = filter if filter is not None else filter_expression
        kwargs: dict[str, Any] = {"sourceId": str(source_id)}
        if source_layer is not None:
            kwargs["sourceLayer"] = source_layer
        if effective_filter is not None:
            kwargs["filter"] = effective_filter

        self._call_js_method_ephemeral("querySourceFeatures", **kwargs)
        return self._queried_features

    @property
    def queried_features(self) -> dict:
        """Get the most recent query results.

        Returns:
            A GeoJSON FeatureCollection dict with queried features.
        """
        return self._queried_features

    def get_visible_features(
        self,
        layers: list[str] | None = None,
    ) -> dict | None:
        """Get all features currently visible in the viewport.

        This triggers a query to the JavaScript side. The result is
        returned asynchronously via the ``_queried_features`` trait.

        On the first call, the query is sent and ``None`` is returned
        because the JavaScript side has not yet responded. Run this
        method in one notebook cell, then read the result in the next
        cell (the event loop processes the response between cells).

        Args:
            layers: Optional list of layer IDs to query. Pass a list of layer
                IDs to trigger a new JS query, or ``None`` to return previously
                cached results without sending a new query.

        Returns:
            GeoJSON FeatureCollection dict if results are available from
            a previous query, otherwise ``None``.

        Example:
            >>> # Cell 1 – trigger the query
            >>> m.get_visible_features(layers=["my-layer"])
            >>> # Cell 2 – read the result
            >>> m.get_visible_features()
        """
        if layers is not None:
            self._call_js_method_ephemeral("getVisibleFeatures", layers=layers)
        features = self._queried_features
        if features and "data" in features:
            result: dict[str, Any] = features["data"]
            return result
        return None

    def update_geojson_source(self, source_id: str, data: Any) -> None:
        """Update the data of an existing GeoJSON source in place.

        This enables real-time/streaming data updates without removing
        and re-adding layers. Critical for live dashboards.

        Args:
            source_id: The ID of the GeoJSON source to update.
            data: New GeoJSON data (dict, GeoDataFrame, or URL string).

        Example:
            >>> m = MapLibreMap()
            >>> m.add_geojson("initial.geojson", name="points")
            >>> # Later, update with new data
            >>> m.update_geojson_source("points", new_geojson_data)
        """
        processed_data = self._process_deck_data(data)
        lid = str(source_id)
        self.call_js_method(
            "updateGeoJSONSource",
            sourceId=lid,
            data=processed_data,
        )
        # Drop cached bounds on matching layers without traversing geometry so
        # streaming updates avoid geometry scans while zoom_to() falls back to live JS data.
        updated_layers: dict[str, Any] | None = None
        for key, cfg in self._layers.items():
            if not isinstance(cfg, dict) or "bounds" not in cfg:
                continue
            if key == lid or cfg.get("source") in (lid, f"{lid}-source"):
                new_cfg = {k: v for k, v in cfg.items() if k != "bounds"}
                if updated_layers is None:
                    updated_layers = dict(self._layers)
                updated_layers[key] = new_cfg
        if updated_layers is not None:
            self._layers = updated_layers

    def to_geojson(self, layer_id: str | None = None) -> dict | None:
        """Get layer data as GeoJSON.

        This triggers a query to the JavaScript side. The result is
        returned asynchronously via the ``_queried_features`` trait.

        On the first call with a ``layer_id``, the query is sent and
        ``None`` is returned. Run this method in one notebook cell,
        then call ``to_geojson()`` (without arguments) in the next cell
        to read the result.

        Args:
            layer_id: Source/layer ID to export. If ``None``, returns
                previously queried features.

        Returns:
            GeoJSON FeatureCollection dict, or ``None`` if not yet
            available.

        Example:
            >>> # Cell 1 - trigger the query
            >>> m.to_geojson("my-data")
            >>> # Cell 2 - read the result
            >>> result = m.to_geojson()
        """
        if layer_id:
            self._call_js_method_ephemeral("getLayerData", sourceId=str(layer_id))
        features = self._queried_features
        if features and "data" in features:
            result: dict[str, Any] = features["data"]
            return result
        return None

    def to_geopandas(self, layer_id: str | None = None) -> Any:
        """Get layer data as a GeoDataFrame.

        Requires geopandas to be installed. Works the same as
        :meth:`to_geojson`: trigger with a ``layer_id`` in one cell,
        then call ``to_geopandas()`` in the next cell.

        Args:
            layer_id: Source/layer ID to export. If ``None``, returns
                previously queried features.

        Returns:
            GeoDataFrame, or ``None`` if data not available.

        Example:
            >>> # Cell 1 - trigger the query
            >>> m.to_geojson("my-data")
            >>> # Cell 2 - read the result
            >>> gdf = m.to_geopandas()
        """
        geojson = self.to_geojson(layer_id)
        if geojson is None:
            return None
        try:
            import geopandas as gpd

            return gpd.GeoDataFrame.from_features(geojson.get("features", []))
        except ImportError:
            raise ImportError("geopandas is required for to_geopandas()")

    async def get_visible_features_async(
        self,
        layers: list[str] | None = None,
        timeout: float = 15.0,
    ) -> dict[str, Any]:
        """Asynchronously retrieve all rendered features visible in the viewport."""
        result = await self._call_js_rpc_async(
            "rpcGetVisibleFeatures",
            layers=layers,
            timeout=timeout,
        )
        if isinstance(result, dict) and result.get("type") == "FeatureCollection":
            return result
        if isinstance(result, list):
            return {"type": "FeatureCollection", "features": result}
        raise RuntimeError(
            f"Unexpected RPC response from rpcGetVisibleFeatures: {result!r}"
        )

    async def to_geojson_async(
        self,
        layer_id: str,
        timeout: float = 15.0,
    ) -> dict[str, Any]:
        """Asynchronously retrieve a layer/source's GeoJSON FeatureCollection via RPC."""
        result = await self._call_js_rpc_async(
            "rpcGetLayerData",
            sourceId=str(layer_id),
            timeout=timeout,
        )
        if isinstance(result, dict) and result.get("type") == "FeatureCollection":
            return result
        raise RuntimeError(
            f"Unexpected RPC response from rpcGetLayerData for {layer_id!r}: {result!r}"
        )

    async def to_geopandas_async(
        self,
        layer_id: str,
        timeout: float = 15.0,
    ) -> Any:
        """Asynchronously retrieve a layer/source's features as a GeoDataFrame."""
        geojson = await self.to_geojson_async(layer_id, timeout=timeout)
        try:
            import geopandas as gpd

            return gpd.GeoDataFrame.from_features(geojson.get("features", []))
        except ImportError as exc:
            raise ImportError("geopandas is required for to_geopandas_async()") from exc

    def set_projection(self, projection: ProjectionType = "mercator") -> None:
        """Set the map projection.

        MapLibre GL JS v4+ supports globe projection for a 3D globe view.

        Args:
            projection: Projection type. Supported values: 'mercator', 'globe'.

        Example:
            >>> m = MapLibreMap()
            >>> m.set_projection("globe")
        """
        self.call_js_method("setProjection", projection=projection)
