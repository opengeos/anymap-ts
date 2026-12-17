"""Bound accessor namespaces for specialized subsystems across mapping backends.

These namespaces group specialized deck.gl, control, drawing, LiDAR, and
animation APIs into discoverable sub-objects (``m.deck``, ``m.controls``,
``m.draw``, ``m.lidar``, ``m.animation``) while keeping all existing flat
methods on each map widget as backwards-compatible aliases.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, TypeVar

from .handles import AnimationHandle, GeoPhotoControlHandle, LayerHandle
from .mixins.data_pipeline import DataPipelineMixin
from .mixins.deck_overlay import GLDeckOverlayMixin
from .mixins.gl_controls import GLControlsMixin
from .options import ControlGridOptions
from .typing import ColormapName, ControlPosition

if TYPE_CHECKING:
    from .arcgis import ArcGISMap
    from .azuremaps import AzureMapsMap
    from .deckgl import DeckGLMap
    from .echarts import EChartsMap
    from .leaflet import LeafletMap
    from .mapbox import MapboxMap
    from .maplibre import MapLibreMap
    from .openlayers import OpenLayersMap


class _LayerControlWidget(Protocol):
    _controls: Any

    def add_layer_control(self, *args: Any, **kwargs: Any) -> Any: ...


class _LegendControlWidget(_LayerControlWidget, Protocol):
    def add_legend(self, *args: Any, **kwargs: Any) -> Any: ...


class _SimpleControlWidget(_LegendControlWidget, Protocol):
    def remove_legend(self, *args: Any, **kwargs: Any) -> Any: ...


_F = TypeVar("_F", bound=Callable[..., Any])


def _mirror_signature(target: Callable[..., Any]) -> Callable[[_F], _F]:
    """Copy runtime ``__signature__`` from ``target`` so introspection shows real params."""

    def decorator(fn: _F) -> _F:
        try:
            fn.__signature__ = inspect.signature(target)  # type: ignore[attr-defined]
        except (TypeError, ValueError):
            pass
        return fn

    return decorator


class DeckNamespace:
    """Bound accessor for deck.gl overlay layers on deck-capable map widgets.

    Disambiguates deck.gl overlay methods from native map methods
    (for example ``m.deck.add_geojson(...)`` vs ``m.add_geojson(...)``, and
    ``m.deck.add_heatmap(...)`` vs ``m.add_heatmap(...)``).
    """

    def __init__(self, map_widget: MapLibreMap | MapboxMap | DeckGLMap) -> None:
        self._map: MapLibreMap | MapboxMap | DeckGLMap = map_widget

    @property
    def layers(self) -> list[LayerHandle]:
        """Return :class:`LayerHandle` objects for all registered deck.gl layers."""
        seen: list[str] = []
        deck_layers = getattr(self._map, "_deck_layers", None)
        if isinstance(deck_layers, dict):
            for lid in deck_layers:
                if lid not in seen:
                    seen.append(lid)
        for lid, meta in self._map._layers.items():
            if isinstance(meta, dict) and "deck_type" in meta and lid not in seen:
                seen.append(lid)
        return [self._map.layer(lid) for lid in seen]

    def add_layer(
        self,
        layer_type: str,
        data: Any,
        name: str | None = None,
        **kwargs: Any,
    ) -> LayerHandle:
        """Add a generic deck.gl layer by class name."""
        return self._map.add_deckgl_layer(layer_type, data, name=name, **kwargs)

    def add_scatterplot(
        self,
        data: Any,
        name: str | None = None,
        get_position: str | Any = "coordinates",
        get_radius: float | str = 5,
        get_fill_color: list[int] | str | None = None,
        get_line_color: list[int] | str | None = None,
        radius_scale: float = 1,
        radius_min_pixels: float = 1,
        radius_max_pixels: float = 100,
        line_width_min_pixels: float = 1,
        stroked: bool = True,
        filled: bool = True,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs: Any,
    ) -> LayerHandle:
        """Add a deck.gl ScatterplotLayer."""
        return self._map.add_scatterplot_layer(
            data,
            name=name,
            get_position=get_position,
            get_radius=get_radius,
            get_fill_color=get_fill_color,
            get_line_color=get_line_color,
            radius_scale=radius_scale,
            radius_min_pixels=radius_min_pixels,
            radius_max_pixels=radius_max_pixels,
            line_width_min_pixels=line_width_min_pixels,
            stroked=stroked,
            filled=filled,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

    def add_arc(
        self,
        data: Any,
        name: str | None = None,
        get_source_position: str | Any = "source",
        get_target_position: str | Any = "target",
        get_source_color: list[int] | None = None,
        get_target_color: list[int] | None = None,
        get_width: float | str = 1,
        get_height: float = 1,
        great_circle: bool = False,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs: Any,
    ) -> LayerHandle:
        """Add a deck.gl ArcLayer."""
        return self._map.add_arc_layer(
            data,
            name=name,
            get_source_position=get_source_position,
            get_target_position=get_target_position,
            get_source_color=get_source_color,
            get_target_color=get_target_color,
            get_width=get_width,
            get_height=get_height,
            great_circle=great_circle,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

    def add_geojson(
        self,
        data: Any,
        name: str | None = None,
        get_fill_color: list[int] | str | None = None,
        get_line_color: list[int] | str | None = None,
        get_line_width: float | str = 1,
        get_point_radius: float | str = 5,
        get_elevation: float | str = 0,
        extruded: bool = False,
        wireframe: bool = False,
        filled: bool = True,
        stroked: bool = True,
        line_width_min_pixels: float = 1,
        point_radius_min_pixels: float = 2,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs: Any,
    ) -> LayerHandle:
        """Add a deck.gl GeoJsonLayer."""
        return self._map.add_geojson_layer(
            data,
            name=name,
            get_fill_color=get_fill_color,
            get_line_color=get_line_color,
            get_line_width=get_line_width,
            get_point_radius=get_point_radius,
            get_elevation=get_elevation,
            extruded=extruded,
            wireframe=wireframe,
            filled=filled,
            stroked=stroked,
            line_width_min_pixels=line_width_min_pixels,
            point_radius_min_pixels=point_radius_min_pixels,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

    def add_heatmap(
        self,
        data: Any,
        name: str | None = None,
        get_position: str | Any = "coordinates",
        get_weight: float | str | Any = 1,
        radius_pixels: float = 30,
        intensity: float = 1,
        threshold: float = 0.05,
        color_range: list[list[int]] | None = None,
        opacity: float = 1,
        **kwargs: Any,
    ) -> LayerHandle:
        """Add a deck.gl HeatmapLayer."""
        return self._map.add_deck_heatmap_layer(
            data,
            name=name,
            get_position=get_position,
            get_weight=get_weight,
            radius_pixels=radius_pixels,
            intensity=intensity,
            threshold=threshold,
            color_range=color_range,
            opacity=opacity,
            **kwargs,
        )

    @_mirror_signature(GLDeckOverlayMixin.add_hexagon_layer)
    def add_hexagon(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl HexagonLayer."""
        return self._map.add_hexagon_layer(*args, **kwargs)

    @_mirror_signature(GLDeckOverlayMixin.add_grid_layer)
    def add_grid(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl GridLayer."""
        return self._map.add_grid_layer(*args, **kwargs)

    @_mirror_signature(GLDeckOverlayMixin.add_grid_cell_layer)
    def add_grid_cell(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl GridCellLayer."""
        return self._map.add_grid_cell_layer(*args, **kwargs)

    @_mirror_signature(GLDeckOverlayMixin.add_column_layer)
    def add_column(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl ColumnLayer."""
        return self._map.add_column_layer(*args, **kwargs)

    @_mirror_signature(GLDeckOverlayMixin.add_path_layer)
    def add_path(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl PathLayer."""
        return self._map.add_path_layer(*args, **kwargs)

    @_mirror_signature(GLDeckOverlayMixin.add_polygon_layer)
    def add_polygon(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl PolygonLayer."""
        return self._map.add_polygon_layer(*args, **kwargs)

    @_mirror_signature(GLDeckOverlayMixin.add_solid_polygon_layer)
    def add_solid_polygon(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl SolidPolygonLayer."""
        return self._map.add_solid_polygon_layer(*args, **kwargs)

    @_mirror_signature(GLDeckOverlayMixin.add_line_layer)
    def add_line(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl LineLayer."""
        return self._map.add_line_layer(*args, **kwargs)

    @_mirror_signature(GLDeckOverlayMixin.add_icon_layer)
    def add_icon(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl IconLayer."""
        return self._map.add_icon_layer(*args, **kwargs)

    @_mirror_signature(GLDeckOverlayMixin.add_text_layer)
    def add_text(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl TextLayer."""
        return self._map.add_text_layer(*args, **kwargs)

    @_mirror_signature(GLDeckOverlayMixin.add_contour_layer)
    def add_contour(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl ContourLayer."""
        return self._map.add_contour_layer(*args, **kwargs)

    @_mirror_signature(GLDeckOverlayMixin.add_screen_grid_layer)
    def add_screen_grid(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl ScreenGridLayer."""
        return self._map.add_screen_grid_layer(*args, **kwargs)

    @_mirror_signature(GLDeckOverlayMixin.add_trips_layer)
    def add_trips(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl TripsLayer."""
        return self._map.add_trips_layer(*args, **kwargs)

    @_mirror_signature(GLDeckOverlayMixin.add_point_cloud_layer)
    def add_point_cloud(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl PointCloudLayer."""
        return self._map.add_point_cloud_layer(*args, **kwargs)

    @_mirror_signature(GLDeckOverlayMixin.add_bitmap_layer)
    def add_bitmap(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl BitmapLayer."""
        return self._map.add_bitmap_layer(*args, **kwargs)

    def remove(self, layer_id: str) -> None:
        """Remove a deck.gl overlay layer."""
        if not layer_id:
            raise ValueError("layer_id must be a non-empty string")
        self._map.remove_deck_layer(str(layer_id))

    def __repr__(self) -> str:
        return f"{type(self).__name__}(layers={len(self.layers)})"


class DeckGLNamespace(DeckNamespace):
    """Extended deck.gl layer accessor for standalone :class:`DeckGLMap`."""

    _map: DeckGLMap

    def __init__(self, map_widget: DeckGLMap) -> None:
        super().__init__(map_widget)

    def add_heatmap(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl HeatmapLayer with colormap support."""
        return self._map.add_heatmap_layer(*args, **kwargs)

    def add_tile(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl TileLayer."""
        return self._map.add_tile_layer(*args, **kwargs)

    def add_mvt(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl MVTLayer."""
        return self._map.add_mvt_layer(*args, **kwargs)

    def add_tile3d(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl Tile3DLayer."""
        return self._map.add_tile3d_layer(*args, **kwargs)

    def add_terrain(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl TerrainLayer."""
        return self._map.add_terrain_layer(*args, **kwargs)

    def add_great_circle(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl GreatCircleLayer."""
        return self._map.add_great_circle_layer(*args, **kwargs)

    def add_h3_hexagon(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl H3HexagonLayer."""
        return self._map.add_h3_hexagon_layer(*args, **kwargs)

    def add_h3_cluster(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl H3ClusterLayer."""
        return self._map.add_h3_cluster_layer(*args, **kwargs)

    def add_s2(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl S2Layer."""
        return self._map.add_s2_layer(*args, **kwargs)

    def add_quadkey(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl QuadkeyLayer."""
        return self._map.add_quadkey_layer(*args, **kwargs)

    def add_geohash(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl GeohashLayer."""
        return self._map.add_geohash_layer(*args, **kwargs)

    def add_wms(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl WMSLayer."""
        return self._map.add_wms_layer(*args, **kwargs)

    def add_simple_mesh(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl SimpleMeshLayer."""
        return self._map.add_simple_mesh_layer(*args, **kwargs)

    def add_scenegraph(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl ScenegraphLayer."""
        return self._map.add_scenegraph_layer(*args, **kwargs)

    def add_cog(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a deck.gl-geotiff COGLayer."""
        return self._map.add_cog_layer(*args, **kwargs)

    def add_stac(self, *args: Any, **kwargs: Any) -> LayerHandle:
        """Add a STAC raster TileLayer."""
        return self._map.add_stac_layer(*args, **kwargs)

    def update(self, layer_id: str, **kwargs: Any) -> None:
        """Update properties on an existing deck.gl layer."""
        self._map.update_deck_layer(str(layer_id), **kwargs)

    def set_visibility(self, layer_id: str, visible: bool) -> None:
        """Set visibility of a deck.gl layer."""
        self._map.set_deck_layer_visibility(str(layer_id), visible)

    def set_opacity(self, layer_id: str, opacity: float) -> None:
        """Set opacity of a deck.gl layer."""
        self._map.set_deck_layer_opacity(str(layer_id), opacity)

    def clear(self) -> None:
        """Remove all deck.gl data layers (keeping basemaps)."""
        self._map.clear_layers()


class BaseControlsNamespace:
    """Shared base accessor for map controls, layer panels, and legends."""

    def __init__(self, map_widget: _LayerControlWidget) -> None:
        self._map: _LayerControlWidget = map_widget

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

    def __bool__(self) -> bool:
        return True

    def __iter__(self) -> Iterator[str]:
        controls: dict[str, Any] = self._map._controls
        return iter(controls)

    def add_layer_control(self, *args: Any, **kwargs: Any) -> None:
        """Add a layer visibility/opacity control panel."""
        self._map.add_layer_control(*args, **kwargs)

    def remove_layer_control(self) -> None:
        """Remove the layer control panel."""
        remove_fn = getattr(self._map, "remove_layer_control", None)
        if callable(remove_fn):
            remove_fn()
        else:
            getattr(self._map, "remove_control")("layer-control")

    def __repr__(self) -> str:
        return f"{type(self).__name__}(active={self.names!r})"


class LegendControlsNamespace(BaseControlsNamespace):
    """Controls accessor for backends supporting layer control and legends."""

    _map: _LegendControlWidget

    def __init__(self, map_widget: _LegendControlWidget) -> None:
        super().__init__(map_widget)

    def add_legend(self, *args: Any, **kwargs: Any) -> Any:
        """Add a map legend."""
        return self._map.add_legend(*args, **kwargs)


class SimpleControlsNamespace(LegendControlsNamespace):
    """Controls accessor for backends supporting layer control and legend CRUD."""

    _map: _SimpleControlWidget

    def __init__(self, map_widget: _SimpleControlWidget) -> None:
        super().__init__(map_widget)

    def remove_legend(self, *args: Any, **kwargs: Any) -> None:
        """Remove a legend overlay."""
        self._map.remove_legend(*args, **kwargs)


class DeckGLControlsNamespace(SimpleControlsNamespace):
    """Bound controls accessor for :class:`DeckGLMap`."""

    _map: DeckGLMap

    def __init__(self, map_widget: DeckGLMap) -> None:
        super().__init__(map_widget)

    def add(
        self,
        control_type: str,
        position: ControlPosition | None = None,
        **kwargs: Any,
    ) -> None:
        """Add a DeckGL UI control."""
        self._map.add_control(control_type, position=position, **kwargs)

    def remove(self, control_id: str) -> None:
        """Remove a registered control by key."""
        self._map.remove_control(control_id)

    def add_colorbar(self, *args: Any, **kwargs: Any) -> str:
        """Add a continuous colorbar overlay."""
        return self._map.add_colorbar(*args, **kwargs)

    def remove_colorbar(self, colorbar_id: str) -> None:
        """Remove a colorbar overlay by ID."""
        self._map.remove_colorbar(colorbar_id)


class LeafletControlsNamespace(SimpleControlsNamespace):
    """Bound controls accessor for :class:`LeafletMap`."""

    _map: LeafletMap

    def __init__(self, map_widget: LeafletMap) -> None:
        super().__init__(map_widget)

    def add(
        self,
        control_type: str,
        position: str = "topright",
        **kwargs: Any,
    ) -> None:
        """Add a Leaflet map control."""
        self._map.add_control(control_type, position=position, **kwargs)

    def remove(self, control_type: str) -> None:
        """Remove a Leaflet map control."""
        self._map.remove_control(control_type)

    def add_measure(self, position: str = "topleft", unit: str = "metric") -> None:
        """Add an interactive distance measurement tool."""
        self._map.add_measure_control(position=position, unit=unit)

    def add_fullscreen(self, position: str = "topleft") -> None:
        """Add a fullscreen toggle control."""
        self._map.add_fullscreen_control(position=position)

    def add_locate(self, position: str = "topleft") -> None:
        """Add a geolocation button control."""
        self._map.add_locate_control(position=position)

    def add_minimap(
        self,
        position: str = "bottomright",
        width: int = 150,
        height: int = 150,
        zoom_offset: int = -5,
    ) -> None:
        """Add an overview minimap control."""
        self._map.add_minimap_control(
            position=position, width=width, height=height, zoom_offset=zoom_offset
        )


class OpenLayersControlsNamespace(BaseControlsNamespace):
    """Bound controls accessor for :class:`OpenLayersMap`."""

    _map: OpenLayersMap

    def __init__(self, map_widget: OpenLayersMap) -> None:
        super().__init__(map_widget)

    def add(
        self,
        control_type: str,
        position: str = "top-right",
        **kwargs: Any,
    ) -> None:
        """Add an OpenLayers map control."""
        self._map.add_control(control_type, position=position, **kwargs)

    def remove(self, control_type: str) -> None:
        """Remove an OpenLayers map control."""
        self._map.remove_control(control_type)

    def add_measure(self, measure_type: str = "LineString", **kwargs: Any) -> None:
        """Add a distance or area measurement tool."""
        self._map.add_measure_control(measure_type=measure_type, **kwargs)

    def remove_measure(self) -> None:
        """Remove the measurement tool."""
        self._map.remove_measure_control()

    def add_graticule(
        self,
        stroke_color: str = "rgba(0, 0, 0, 0.2)",
        stroke_width: float = 1,
        show_labels: bool = True,
    ) -> None:
        """Add a coordinate graticule overlay."""
        self._map.add_graticule(
            stroke_color=stroke_color,
            stroke_width=stroke_width,
            show_labels=show_labels,
        )

    def remove_graticule(self) -> None:
        """Remove the coordinate graticule overlay."""
        self._map.remove_graticule()


class ArcGISControlsNamespace(LegendControlsNamespace):
    """Bound controls accessor for :class:`ArcGISMap`."""

    _map: ArcGISMap

    def __init__(self, map_widget: ArcGISMap) -> None:
        super().__init__(map_widget)

    def add_basemap_gallery(
        self, position: ControlPosition = "top-right", collapsed: bool = True
    ) -> None:
        """Add the Esri BasemapGallery widget."""
        self._map.add_basemap_gallery(position=position, collapsed=collapsed)

    def add_search(self, position: ControlPosition = "top-right") -> None:
        """Add the Esri Search geocoding widget."""
        self._map.add_search_control(position=position)


class AzureControlsNamespace(LegendControlsNamespace):
    """Bound controls accessor for :class:`AzureMapsMap`."""

    _map: AzureMapsMap

    def __init__(self, map_widget: AzureMapsMap) -> None:
        super().__init__(map_widget)

    def add(
        self,
        control_type: str = "zoom",
        position: ControlPosition = "top-right",
        **kwargs: Any,
    ) -> None:
        """Add a native Azure Maps control."""
        self._map.add_control(control_type, position=position, **kwargs)


class EChartsControlsNamespace(LegendControlsNamespace):
    """Bound controls accessor for :class:`EChartsMap`."""

    _map: EChartsMap

    def __init__(self, map_widget: EChartsMap) -> None:
        super().__init__(map_widget)

    def add_toolbox(self, save_as_image: bool = True, restore: bool = True) -> None:
        """Add ECharts' built-in Save-as-Image / Restore toolbox."""
        self._map.add_toolbox(save_as_image=save_as_image, restore=restore)


class MapboxControlsNamespace(SimpleControlsNamespace):
    """Bound accessor for GL map controls, toolbars, legends, and UI panels."""

    _map: MapLibreMap | MapboxMap

    def __init__(self, map_widget: MapLibreMap | MapboxMap) -> None:
        super().__init__(map_widget)

    def add(
        self,
        control_type: str,
        position: ControlPosition = "top-right",
        **kwargs: Any,
    ) -> None:
        """Add a standard GL map control (navigation, scale, fullscreen, etc.)."""
        self._map.add_control(control_type, position=position, **kwargs)

    def remove(self, control_type: str) -> None:
        """Remove a registered control by key."""
        self._map.remove_control(control_type)

    def add_layer_control(
        self,
        layers: list[str] | None = None,
        position: ControlPosition = "top-right",
        collapsed: bool = True,
    ) -> None:
        """Add a layer visibility/opacity control panel."""
        self._map.add_layer_control(
            layers=layers, position=position, collapsed=collapsed
        )

    def add_grid(
        self,
        position: ControlPosition = "top-right",
        default_controls: list[str] | None = None,
        exclude: list[str] | None = None,
        rows: int | None = None,
        columns: int | None = None,
        collapsed: bool | None = None,
        collapsible: bool | None = None,
        title: str | None = None,
        show_row_column_controls: bool | None = None,
        gap: int | None = None,
        basemap_style_url: str | None = None,
        exclude_layers: list[str] | None = None,
        bookmark_options: dict[str, Any] | None = None,
        *,
        options: ControlGridOptions | None = None,
        **kwargs: Any,
    ) -> None:
        """Add a collapsible ControlGrid toolbar."""
        self._map.add_control_grid(
            position=position,
            default_controls=default_controls,
            exclude=exclude,
            rows=rows,
            columns=columns,
            collapsed=collapsed,
            collapsible=collapsible,
            title=title,
            show_row_column_controls=show_row_column_controls,
            gap=gap,
            basemap_style_url=basemap_style_url,
            exclude_layers=exclude_layers,
            bookmark_options=bookmark_options,
            options=options,
            **kwargs,
        )

    # Legends & Colorbars
    def add_legend(
        self,
        title: str,
        labels: list[str],
        colors: list[str],
        position: ControlPosition = "bottom-right",
        opacity: float = 1.0,
        legend_id: str | None = None,
        *,
        name: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Add a map legend."""
        self._map.add_legend(
            title=title,
            labels=labels,
            colors=colors,
            position=position,
            opacity=opacity,
            legend_id=legend_id,
            name=name,
            **kwargs,
        )

    def update_legend(self, *args: Any, **kwargs: Any) -> None:
        """Update an existing legend."""
        self._map.update_legend(*args, **kwargs)

    @_mirror_signature(GLControlsMixin.remove_legend)
    def remove_legend(self, *args: Any, **kwargs: Any) -> None:
        """Remove a legend."""
        self._map.remove_legend(*args, **kwargs)

    def add_colorbar(
        self,
        colormap: ColormapName | str = "viridis",
        vmin: float = 0,
        vmax: float = 1,
        label: str = "",
        units: str = "",
        orientation: str = "horizontal",
        position: ControlPosition = "bottom-right",
        bar_thickness: int | None = None,
        bar_length: int | None = None,
        ticks: dict[str, Any] | None = None,
        opacity: float | None = None,
        colorbar_id: str | None = None,
        *,
        name: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Add a continuous colorbar control."""
        self._map.add_colorbar(
            colormap=colormap,
            vmin=vmin,
            vmax=vmax,
            label=label,
            units=units,
            orientation=orientation,
            position=position,
            bar_thickness=bar_thickness,
            bar_length=bar_length,
            ticks=ticks,
            opacity=opacity,
            colorbar_id=colorbar_id,
            name=name,
            **kwargs,
        )

    def update_colorbar(self, *args: Any, **kwargs: Any) -> None:
        """Update an existing colorbar."""
        self._map.update_colorbar(*args, **kwargs)

    @_mirror_signature(GLControlsMixin.remove_colorbar)
    def remove_colorbar(self, *args: Any, **kwargs: Any) -> None:
        """Remove a colorbar control."""
        self._map.remove_colorbar(*args, **kwargs)

    # Interactive UI controls
    @_mirror_signature(GLControlsMixin.add_search_control)
    def add_search(self, *args: Any, **kwargs: Any) -> None:
        """Add a geocoder / search control."""
        self._map.add_search_control(*args, **kwargs)

    def remove_search(self) -> None:
        """Remove the search control."""
        self._map.remove_search_control()

    @_mirror_signature(GLControlsMixin.add_measure_control)
    def add_measure(self, *args: Any, **kwargs: Any) -> None:
        """Add a distance/area measurement control."""
        self._map.add_measure_control(*args, **kwargs)

    def remove_measure(self) -> None:
        """Remove the measurement control."""
        self._map.remove_measure_control()

    @_mirror_signature(GLControlsMixin.add_print_control)
    def add_print(self, *args: Any, **kwargs: Any) -> None:
        """Add a print/export control."""
        self._map.add_print_control(*args, **kwargs)

    def remove_print(self) -> None:
        """Remove the print control."""
        self._map.remove_print_control()

    @_mirror_signature(GLControlsMixin.add_coordinates_control)
    def add_coordinates(self, *args: Any, **kwargs: Any) -> None:
        """Add a mouse coordinates readout control."""
        self._map.add_coordinates_control(*args, **kwargs)

    def remove_coordinates(self) -> None:
        """Remove the mouse coordinates control."""
        self._map.remove_coordinates_control()

    @_mirror_signature(GLControlsMixin.add_style_switcher)
    def add_style_switcher(self, *args: Any, **kwargs: Any) -> None:
        """Add a basemap style switcher control."""
        self._map.add_style_switcher(*args, **kwargs)

    def remove_style_switcher(self) -> None:
        """Remove the style switcher control."""
        self._map.remove_style_switcher()

    @_mirror_signature(GLControlsMixin.add_opacity_slider)
    def add_opacity_slider(self, *args: Any, **kwargs: Any) -> None:
        """Add an opacity slider bound to a layer."""
        self._map.add_opacity_slider(*args, **kwargs)

    @_mirror_signature(GLControlsMixin.remove_opacity_slider)
    def remove_opacity_slider(self, *args: Any, **kwargs: Any) -> None:
        """Remove an opacity slider."""
        self._map.remove_opacity_slider(*args, **kwargs)

    @_mirror_signature(GLControlsMixin.add_time_slider)
    def add_time_slider(self, *args: Any, **kwargs: Any) -> None:
        """Add a temporal filter slider control."""
        self._map.add_time_slider(*args, **kwargs)

    def remove_time_slider(self) -> None:
        """Remove the time slider control."""
        self._map.remove_time_slider()

    @_mirror_signature(GLControlsMixin.add_split_map)
    def add_split_map(self, *args: Any, **kwargs: Any) -> None:
        """Add a side-by-side split-map comparison control."""
        self._map.add_split_map(*args, **kwargs)

    def remove_split_map(self) -> None:
        """Remove the split-map comparison control."""
        self._map.remove_split_map()

    @_mirror_signature(GLControlsMixin.add_swipe_map)
    def add_swipe_map(self, *args: Any, **kwargs: Any) -> None:
        """Add a swipe comparison control between two layers."""
        self._map.add_swipe_map(*args, **kwargs)

    def remove_swipe_map(self) -> None:
        """Remove the swipe comparison control."""
        self._map.remove_swipe_map()

    # Data & plugin controls
    @_mirror_signature(GLControlsMixin.add_cog_control)
    def add_cog(self, *args: Any, **kwargs: Any) -> None:
        """Add an interactive COG loader control."""
        self._map.add_cog_control(*args, **kwargs)

    @_mirror_signature(GLControlsMixin.add_zarr_control)
    def add_zarr(self, *args: Any, **kwargs: Any) -> None:
        """Add an interactive Zarr loader control."""
        self._map.add_zarr_control(*args, **kwargs)

    @_mirror_signature(GLControlsMixin.add_pmtiles_control)
    def add_pmtiles(self, *args: Any, **kwargs: Any) -> None:
        """Add an interactive PMTiles loader control."""
        self._map.add_pmtiles_control(*args, **kwargs)

    @_mirror_signature(GLControlsMixin.add_vector_control)
    def add_vector(self, *args: Any, **kwargs: Any) -> None:
        """Add an interactive vector dataset loader control."""
        self._map.add_vector_control(*args, **kwargs)

    @_mirror_signature(DataPipelineMixin.add_attribute_table)
    def add_attribute_table(self, *args: Any, **kwargs: Any) -> None:
        """Add an interactive attribute table panel."""
        self._map.add_attribute_table(*args, **kwargs)

    def remove_attribute_table(self) -> None:
        """Remove an attribute table panel."""
        self._map.remove_attribute_table()

    @_mirror_signature(DataPipelineMixin.add_sql_console)
    def add_sql_console(self, *args: Any, **kwargs: Any) -> None:
        """Add an interactive SQL console panel."""
        self._map.add_sql_console(*args, **kwargs)

    def remove_sql_console(self) -> None:
        """Remove the SQL console panel."""
        self._map.remove_sql_console()

    @_mirror_signature(DataPipelineMixin.add_stac_search)
    def add_stac_search(self, *args: Any, **kwargs: Any) -> None:
        """Add an interactive STAC search panel."""
        self._map.add_stac_search(*args, **kwargs)

    def remove_stac_search(self) -> None:
        """Remove the STAC search panel."""
        self._map.remove_stac_search()

    @_mirror_signature(DataPipelineMixin.add_zarr_scrubber)
    def add_zarr_scrubber(self, *args: Any, **kwargs: Any) -> None:
        """Add a temporal scrubber for a Zarr layer."""
        self._map.add_zarr_scrubber(*args, **kwargs)

    def remove_zarr_scrubber(self) -> None:
        """Remove a Zarr temporal scrubber."""
        self._map.remove_zarr_scrubber()


class ControlsNamespace(MapboxControlsNamespace):
    """Bound accessor for MapLibre controls, including GeoAgent and GeoPhoto."""

    _map: MapLibreMap

    def __init__(self, map_widget: MapLibreMap) -> None:
        super().__init__(map_widget)

    def add_geoagent(self, *args: Any, **kwargs: Any) -> None:
        """Add the GeoAgent AI assistant control."""
        self._map.add_geoagent_control(*args, **kwargs)

    def remove_geoagent(self) -> None:
        """Remove the GeoAgent control."""
        self._map.remove_geoagent_control()

    @property
    def geoagent_state(self) -> dict[str, Any]:
        """Current GeoAgent control state."""
        return dict(self._map.geoagent_state)

    def set_geoagent_state(self, *args: Any, **kwargs: Any) -> None:
        """Update GeoAgent control state."""
        self._map.set_geoagent_state(*args, **kwargs)

    def add_geophoto(
        self,
        position: ControlPosition = "top-right",
        collapsed: bool = True,
        title: str = "GeoPhoto",
        panel_width: int = 360,
        max_height: int = 500,
        show_path: bool = True,
        show_path_direction_arrows: bool = False,
        path_direction_arrow_spacing: int = 48,
        path_direction_arrow_size: int = 11,
        path_direction_arrow_color: str | None = None,
        preload_url: str | None = None,
        fit_bounds_on_load: bool = True,
        fit_bounds_padding: int = 50,
        show_objects: bool = True,
        path_color: str = "#4a90d9",
        point_color: str = "#4a90d9",
        selected_point_color: str = "#f97316",
        **kwargs: Any,
    ) -> GeoPhotoControlHandle:
        """Add a GeoPhoto street-level imagery control and return its handle."""
        return self._map.add_geophoto_control(
            position=position,
            collapsed=collapsed,
            title=title,
            panel_width=panel_width,
            max_height=max_height,
            show_path=show_path,
            show_path_direction_arrows=show_path_direction_arrows,
            path_direction_arrow_spacing=path_direction_arrow_spacing,
            path_direction_arrow_size=path_direction_arrow_size,
            path_direction_arrow_color=path_direction_arrow_color,
            preload_url=preload_url,
            fit_bounds_on_load=fit_bounds_on_load,
            fit_bounds_padding=fit_bounds_padding,
            show_objects=show_objects,
            path_color=path_color,
            point_color=point_color,
            selected_point_color=selected_point_color,
            **kwargs,
        )

    def remove_geophoto(self) -> None:
        """Remove the GeoPhoto control."""
        self._map.remove_geophoto_control()


class DrawNamespace:
    """Bound accessor for vector drawing tools and drawn feature data."""

    def __init__(self, map_widget: MapLibreMap | MapboxMap) -> None:
        self._map: MapLibreMap | MapboxMap = map_widget

    def enable(
        self,
        position: ControlPosition = "top-right",
        draw_modes: list[str] | None = None,
        edit_modes: list[str] | None = None,
        collapsed: bool = False,
        **kwargs: Any,
    ) -> None:
        """Add and enable the interactive drawing toolbar."""
        self._map.add_draw_control(
            position=position,
            draw_modes=draw_modes,
            edit_modes=edit_modes,
            collapsed=collapsed,
            **kwargs,
        )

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
        return f"{type(self).__name__}(features={count})"


class LeafletDrawNamespace:
    """Bound drawing accessor for :class:`LeafletMap`."""

    def __init__(self, map_widget: LeafletMap) -> None:
        self._map: LeafletMap = map_widget

    def enable(
        self,
        position: str = "topleft",
        modes: list[str] | None = None,
    ) -> None:
        """Add and enable the Leaflet drawing toolbar."""
        self._map.add_draw_control(position=position, modes=modes)

    @property
    def data(self) -> dict[str, Any]:
        """Cached GeoJSON FeatureCollection of drawn features."""
        return self._map.draw_data

    def clear(self) -> None:
        """Clear all drawn features."""
        self._map.clear_draw_data()

    def __repr__(self) -> str:
        count = len(self.data.get("features", []))
        return f"LeafletDrawNamespace(features={count})"


class OpenLayersDrawNamespace:
    """Bound drawing accessor for :class:`OpenLayersMap`."""

    def __init__(self, map_widget: OpenLayersMap) -> None:
        self._map: OpenLayersMap = map_widget

    def enable(self, draw_type: str = "Polygon", **kwargs: Any) -> None:
        """Add and enable the OpenLayers drawing interaction."""
        self._map.add_draw_control(draw_type=draw_type, **kwargs)

    def disable(self) -> None:
        """Remove the OpenLayers drawing interaction."""
        self._map.remove_draw_control()

    @property
    def data(self) -> dict[str, Any]:
        """Cached GeoJSON FeatureCollection of drawn features."""
        return self._map.draw_data

    def clear(self) -> None:
        """Clear all drawn features."""
        self._map.clear_draw_data()

    def __repr__(self) -> str:
        count = len(self.data.get("features", []))
        return f"OpenLayersDrawNamespace(features={count})"


class LidarNamespace:
    """Bound accessor for LiDAR point cloud layers and controls."""

    def __init__(self, map_widget: MapLibreMap | MapboxMap) -> None:
        self._map: MapLibreMap | MapboxMap = map_widget

    def add(
        self,
        source: str | Path,
        name: str | None = None,
        color_scheme: str = "elevation",
        point_size: float = 2,
        opacity: float = 1.0,
        pickable: bool = True,
        auto_zoom: bool = True,
        streaming_mode: bool = True,
        point_budget: int = 1000000,
        **kwargs: Any,
    ) -> LayerHandle:
        """Add a LiDAR point cloud layer."""
        return self._map.add_lidar_layer(
            source,
            name=name,
            color_scheme=color_scheme,
            point_size=point_size,
            opacity=opacity,
            pickable=pickable,
            auto_zoom=auto_zoom,
            streaming_mode=streaming_mode,
            point_budget=point_budget,
            **kwargs,
        )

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
    """Bound accessor for route animations on GL map widgets."""

    def __init__(self, map_widget: MapLibreMap | MapboxMap) -> None:
        self._map: MapLibreMap | MapboxMap = map_widget

    def along_route(
        self,
        route: Any,
        duration: int = 10000,
        loop: bool = True,
        marker_color: str = "#3388ff",
        marker_size: float = 1.0,
        show_trail: bool = False,
        trail_color: str = "#3388ff",
        trail_width: float = 3,
        animation_id: str | None = None,
        **kwargs: Any,
    ) -> AnimationHandle:
        """Animate a marker along a route and return its :class:`AnimationHandle`."""
        return self._map.animate_along_route(
            route,
            duration=duration,
            loop=loop,
            marker_color=marker_color,
            marker_size=marker_size,
            show_trail=show_trail,
            trail_color=trail_color,
            trail_width=trail_width,
            animation_id=animation_id,
            **kwargs,
        )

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
    "ArcGISControlsNamespace",
    "AzureControlsNamespace",
    "BaseControlsNamespace",
    "ControlsNamespace",
    "DeckGLControlsNamespace",
    "DeckGLNamespace",
    "DeckNamespace",
    "DrawNamespace",
    "EChartsControlsNamespace",
    "LeafletControlsNamespace",
    "LeafletDrawNamespace",
    "LegendControlsNamespace",
    "LidarNamespace",
    "MapboxControlsNamespace",
    "OpenLayersControlsNamespace",
    "OpenLayersDrawNamespace",
    "SimpleControlsNamespace",
]
