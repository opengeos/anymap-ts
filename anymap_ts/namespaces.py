"""Bound accessor namespaces for specialized subsystems on :class:`MapLibreMap`.

These namespaces group specialized deck.gl, control, drawing, LiDAR, and
animation APIs into discoverable sub-objects (``m.deck``, ``m.controls``,
``m.draw``, ``m.lidar``, ``m.animation``) while keeping all existing flat
methods on :class:`~anymap_ts.maplibre.MapLibreMap` as backwards-compatible
aliases.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .handles import AnimationHandle, GeoPhotoControlHandle, LayerHandle

if TYPE_CHECKING:
    from .maplibre import MapLibreMap


class DeckNamespace:
    """Bound accessor for deck.gl overlay layers on a :class:`MapLibreMap`.

    Disambiguates deck.gl overlay methods from native MapLibre methods
    (for example ``m.deck.add_geojson(...)`` vs ``m.add_geojson(...)``, and
    ``m.deck.add_heatmap(...)`` vs ``m.add_heatmap(...)``).
    """

    def __init__(self, map_widget: MapLibreMap) -> None:
        self._map = map_widget

    @property
    def layers(self) -> list[LayerHandle]:
        """Return :class:`LayerHandle` objects for all registered deck.gl layers."""
        return [
            self._map.layer(lid)
            for lid, meta in self._map._layers.items()
            if isinstance(meta, dict) and "deck_type" in meta
        ]

    def add_layer(
        self,
        layer_type: str,
        data: Any,
        name: str | None = None,
        **kwargs: Any,
    ) -> LayerHandle:
        """Add a generic deck.gl layer by class name."""
        return self._map.add_deckgl_layer(layer_type, data, name=name, **kwargs)

    def add_scatterplot(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl ScatterplotLayer."""
        return self._map.add_scatterplot_layer(*args, **kwargs)

    def add_arc(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl ArcLayer."""
        return self._map.add_arc_layer(*args, **kwargs)

    def add_geojson(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl GeoJsonLayer."""
        return self._map.add_geojson_layer(*args, **kwargs)

    def add_heatmap(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl HeatmapLayer."""
        return self._map.add_deck_heatmap_layer(*args, **kwargs)

    def add_hexagon(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl HexagonLayer."""
        return self._map.add_hexagon_layer(*args, **kwargs)

    def add_grid(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl GridLayer."""
        return self._map.add_grid_layer(*args, **kwargs)

    def add_grid_cell(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl GridCellLayer."""
        return self._map.add_grid_cell_layer(*args, **kwargs)

    def add_column(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl ColumnLayer."""
        return self._map.add_column_layer(*args, **kwargs)

    def add_path(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl PathLayer."""
        return self._map.add_path_layer(*args, **kwargs)

    def add_polygon(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl PolygonLayer."""
        return self._map.add_polygon_layer(*args, **kwargs)

    def add_solid_polygon(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl SolidPolygonLayer."""
        return self._map.add_solid_polygon_layer(*args, **kwargs)

    def add_line(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl LineLayer."""
        return self._map.add_line_layer(*args, **kwargs)

    def add_icon(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl IconLayer."""
        return self._map.add_icon_layer(*args, **kwargs)

    def add_text(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl TextLayer."""
        return self._map.add_text_layer(*args, **kwargs)

    def add_contour(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl ContourLayer."""
        return self._map.add_contour_layer(*args, **kwargs)

    def add_screen_grid(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl ScreenGridLayer."""
        return self._map.add_screen_grid_layer(*args, **kwargs)

    def add_trips(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl TripsLayer."""
        return self._map.add_trips_layer(*args, **kwargs)

    def add_point_cloud(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl PointCloudLayer."""
        return self._map.add_point_cloud_layer(*args, **kwargs)

    def add_bitmap(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl BitmapLayer."""
        return self._map.add_bitmap_layer(*args, **kwargs)

    def remove(self, layer_id: str) -> None:
        """Remove a deck.gl overlay layer."""
        self._map.remove_deck_layer(str(layer_id))

    def __repr__(self) -> str:
        return f"DeckNamespace(layers={len(self.layers)})"


class ControlsNamespace:
    """Bound accessor for map controls, toolbars, legends, and UI panels."""

    def __init__(self, map_widget: MapLibreMap) -> None:
        self._map = map_widget

    @property
    def active(self) -> dict[str, Any]:
        """Return a shallow copy of active control configurations."""
        return dict(self._map._controls)

    @property
    def names(self) -> list[str]:
        """Return registered control keys."""
        return list(self._map._controls.keys())

    def __contains__(self, control_name: object) -> bool:
        return control_name in self._map._controls

    def __len__(self) -> int:
        return len(self._map._controls)

    def __iter__(self) -> Iterator[str]:
        return iter(self._map._controls)

    # Core controls
    def add(self, *args: Any, **kwargs: Any) -> None:
        """Add a standard MapLibre control (navigation, scale, fullscreen, etc.)."""
        self._map.add_control(*args, **kwargs)

    def remove(self, control_type: str) -> None:
        """Remove a registered control by key."""
        self._map.remove_control(control_type)

    def add_layer_control(self, *args: Any, **kwargs: Any) -> None:
        """Add a layer visibility/opacity control panel."""
        self._map.add_layer_control(*args, **kwargs)

    def add_grid(self, *args: Any, **kwargs: Any) -> None:
        """Add a collapsible ControlGrid toolbar."""
        self._map.add_control_grid(*args, **kwargs)

    # Legends & Colorbars
    def add_legend(self, *args: Any, **kwargs: Any) -> None:
        """Add a map legend."""
        self._map.add_legend(*args, **kwargs)

    def update_legend(self, *args: Any, **kwargs: Any) -> None:
        """Update an existing legend."""
        self._map.update_legend(*args, **kwargs)

    def remove_legend(self, *args: Any, **kwargs: Any) -> None:
        """Remove a legend."""
        self._map.remove_legend(*args, **kwargs)

    def add_colorbar(self, *args: Any, **kwargs: Any) -> None:
        """Add a continuous colorbar control."""
        self._map.add_colorbar(*args, **kwargs)

    def update_colorbar(self, *args: Any, **kwargs: Any) -> None:
        """Update an existing colorbar."""
        self._map.update_colorbar(*args, **kwargs)

    def remove_colorbar(self, *args: Any, **kwargs: Any) -> None:
        """Remove a colorbar control."""
        self._map.remove_colorbar(*args, **kwargs)

    # Interactive UI controls
    def add_search(self, *args: Any, **kwargs: Any) -> None:
        """Add a geocoder / search control."""
        self._map.add_search_control(*args, **kwargs)

    def remove_search(self) -> None:
        """Remove the search control."""
        self._map.remove_search_control()

    def add_measure(self, *args: Any, **kwargs: Any) -> None:
        """Add a distance/area measurement control."""
        self._map.add_measure_control(*args, **kwargs)

    def remove_measure(self) -> None:
        """Remove the measurement control."""
        self._map.remove_measure_control()

    def add_print(self, *args: Any, **kwargs: Any) -> None:
        """Add a print/export control."""
        self._map.add_print_control(*args, **kwargs)

    def remove_print(self) -> None:
        """Remove the print control."""
        self._map.remove_print_control()

    def add_coordinates(self, *args: Any, **kwargs: Any) -> None:
        """Add a mouse coordinates readout control."""
        self._map.add_coordinates_control(*args, **kwargs)

    def remove_coordinates(self) -> None:
        """Remove the mouse coordinates control."""
        self._map.remove_coordinates_control()

    def add_style_switcher(self, *args: Any, **kwargs: Any) -> None:
        """Add a basemap style switcher control."""
        self._map.add_style_switcher(*args, **kwargs)

    def remove_style_switcher(self) -> None:
        """Remove the style switcher control."""
        self._map.remove_style_switcher()

    def add_opacity_slider(self, *args: Any, **kwargs: Any) -> None:
        """Add an opacity slider bound to a layer."""
        self._map.add_opacity_slider(*args, **kwargs)

    def remove_opacity_slider(self, *args: Any, **kwargs: Any) -> None:
        """Remove an opacity slider."""
        self._map.remove_opacity_slider(*args, **kwargs)

    def add_time_slider(self, *args: Any, **kwargs: Any) -> None:
        """Add a temporal filter slider control."""
        self._map.add_time_slider(*args, **kwargs)

    def remove_time_slider(self) -> None:
        """Remove the time slider control."""
        self._map.remove_time_slider()

    def add_split_map(self, *args: Any, **kwargs: Any) -> None:
        """Add a side-by-side split-map comparison control."""
        self._map.add_split_map(*args, **kwargs)

    def remove_split_map(self) -> None:
        """Remove the split-map comparison control."""
        self._map.remove_split_map()

    def add_swipe_map(self, *args: Any, **kwargs: Any) -> None:
        """Add a swipe comparison control between two layers."""
        self._map.add_swipe_map(*args, **kwargs)

    def remove_swipe_map(self) -> None:
        """Remove the swipe comparison control."""
        self._map.remove_swipe_map()

    # Data & plugin controls
    def add_cog(self, *args: Any, **kwargs: Any) -> None:
        """Add an interactive COG loader control."""
        self._map.add_cog_control(*args, **kwargs)

    def add_zarr(self, *args: Any, **kwargs: Any) -> None:
        """Add an interactive Zarr loader control."""
        self._map.add_zarr_control(*args, **kwargs)

    def add_pmtiles(self, *args: Any, **kwargs: Any) -> None:
        """Add an interactive PMTiles loader control."""
        self._map.add_pmtiles_control(*args, **kwargs)

    def add_vector(self, *args: Any, **kwargs: Any) -> None:
        """Add an interactive vector dataset loader control."""
        self._map.add_vector_control(*args, **kwargs)

    def add_geoagent(self, *args: Any, **kwargs: Any) -> None:
        """Add the GeoAgent AI assistant control."""
        self._map.add_geoagent_control(*args, **kwargs)

    def remove_geoagent(self) -> None:
        """Remove the GeoAgent control."""
        self._map.remove_geoagent_control()

    @property
    def geoagent_state(self) -> dict[str, Any]:
        """Current GeoAgent control state."""
        return self._map.geoagent_state

    def set_geoagent_state(self, *args: Any, **kwargs: Any) -> None:
        """Update GeoAgent control state."""
        self._map.set_geoagent_state(*args, **kwargs)

    def add_geophoto(self, *args: Any, **kwargs: Any) -> GeoPhotoControlHandle:
        """Add a GeoPhoto street-level imagery control and return its handle."""
        return self._map.add_geophoto_control(*args, **kwargs)

    def remove_geophoto(self) -> None:
        """Remove the GeoPhoto control."""
        self._map.remove_geophoto_control()

    def add_attribute_table(self, *args: Any, **kwargs: Any) -> None:
        """Add an interactive attribute table panel."""
        self._map.add_attribute_table(*args, **kwargs)

    def remove_attribute_table(self) -> None:
        """Remove an attribute table panel."""
        self._map.remove_attribute_table()

    def add_sql_console(self, *args: Any, **kwargs: Any) -> None:
        """Add an interactive SQL console panel."""
        self._map.add_sql_console(*args, **kwargs)

    def remove_sql_console(self) -> None:
        """Remove the SQL console panel."""
        self._map.remove_sql_console()

    def add_stac_search(self, *args: Any, **kwargs: Any) -> None:
        """Add an interactive STAC search panel."""
        self._map.add_stac_search(*args, **kwargs)

    def remove_stac_search(self) -> None:
        """Remove the STAC search panel."""
        self._map.remove_stac_search()

    def add_zarr_scrubber(self, *args: Any, **kwargs: Any) -> None:
        """Add a temporal scrubber for a Zarr layer."""
        self._map.add_zarr_scrubber(*args, **kwargs)

    def remove_zarr_scrubber(self) -> None:
        """Remove a Zarr temporal scrubber."""
        self._map.remove_zarr_scrubber()

    def __repr__(self) -> str:
        return f"ControlsNamespace(active={self.names!r})"


class DrawNamespace:
    """Bound accessor for vector drawing tools and drawn feature data."""

    def __init__(self, map_widget: MapLibreMap) -> None:
        self._map = map_widget

    def enable(self, *args: Any, **kwargs: Any) -> None:
        """Add and enable the interactive drawing toolbar."""
        self._map.add_draw_control(*args, **kwargs)

    @property
    def data(self) -> dict[str, Any]:
        """Cached GeoJSON FeatureCollection of drawn features (non-blocking)."""
        return self._map.draw_data

    async def get_data_async(self, timeout: float = 15.0) -> dict[str, Any]:
        """Asynchronously fetch fresh drawn features from the frontend via RPC."""
        return await self._map.get_draw_data_async(timeout=timeout)

    def load(self, geojson: dict[str, Any]) -> None:
        """Load GeoJSON features into the drawing layer."""
        self._map.load_draw_data(geojson)

    def clear(self) -> None:
        """Clear all drawn features."""
        self._map.clear_draw_data()

    def save(self, filepath: str | Path, driver: str | None = None) -> None:
        """Save drawn features to disk via GeoPandas."""
        self._map.save_draw_data(filepath, driver=driver)

    def __repr__(self) -> str:
        count = len(self.data.get("features", []))
        return f"DrawNamespace(features={count})"


class LidarNamespace:
    """Bound accessor for LiDAR point cloud layers and controls."""

    def __init__(self, map_widget: MapLibreMap) -> None:
        self._map = map_widget

    def add(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a LiDAR point cloud layer."""
        return self._map.add_lidar_layer(*args, **kwargs)

    def remove(self, layer_id: str | None = None) -> None:
        """Remove a LiDAR point cloud layer (or all LiDAR layers if omitted)."""
        self._map.remove_lidar_layer(str(layer_id) if layer_id is not None else None)

    def add_control(self, *args: Any, **kwargs: Any) -> None:
        """Add the interactive LiDAR control panel."""
        self._map.add_lidar_control(*args, **kwargs)

    def set_color_scheme(self, color_scheme: str) -> None:
        """Set the point coloring scheme for LiDAR layers."""
        self._map.set_lidar_color_scheme(color_scheme)

    def set_point_size(self, point_size: float) -> None:
        """Set the rendered point size for LiDAR layers."""
        self._map.set_lidar_point_size(point_size)

    def set_opacity(self, opacity: float) -> None:
        """Set opacity for LiDAR layers."""
        self._map.set_lidar_opacity(opacity)

    def __repr__(self) -> str:
        lidar_layers = [
            lid
            for lid, meta in self._map._layers.items()
            if isinstance(meta, dict) and meta.get("type") == "lidar"
        ]
        return f"LidarNamespace(layers={len(lidar_layers)})"


class AnimationNamespace:
    """Bound accessor for route animations on a :class:`MapLibreMap`."""

    def __init__(self, map_widget: MapLibreMap) -> None:
        self._map = map_widget

    def along_route(self, *args: Any, **kwargs: Any) -> AnimationHandle:
        """Animate a marker along a route and return its :class:`AnimationHandle`."""
        return self._map.animate_along_route(*args, **kwargs)

    def pause(self, animation_id: str) -> None:
        """Pause a running route animation."""
        self._map.pause_animation(str(animation_id))

    def resume(self, animation_id: str) -> None:
        """Resume a paused route animation."""
        self._map.resume_animation(str(animation_id))

    def set_speed(self, animation_id: str, speed: float) -> None:
        """Change playback speed multiplier for a route animation."""
        self._map.set_animation_speed(str(animation_id), speed)

    def stop(self, animation_id: str) -> None:
        """Stop and remove a route animation."""
        self._map.stop_animation(str(animation_id))

    def __repr__(self) -> str:
        return f"AnimationNamespace(widget={type(self._map).__name__})"


__all__ = [
    "AnimationNamespace",
    "ControlsNamespace",
    "DeckNamespace",
    "DrawNamespace",
    "LidarNamespace",
]
