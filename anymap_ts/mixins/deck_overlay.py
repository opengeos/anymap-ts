# mypy: disable-error-code="attr-defined,has-type"
"""Shared Deck.gl overlay layer mixin for MapLibreMap and MapboxMap."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..utils import gdf_to_geojson


class GLDeckOverlayMixin:
    """Deck.gl overlay layer methods shared by MapLibreMap and MapboxMap."""

    def add_arc_layer(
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
        **kwargs,
    ) -> None:
        """Add an arc layer for origin-destination visualization using deck.gl.

        Arc layers are ideal for visualizing connections between locations,
        such as flight routes, migration patterns, or network flows.

        Args:
            data: Array of data objects with source/target coordinates.
                Each object should have source and target positions.
            name: Layer ID. If None, auto-generated.
            get_source_position: Accessor for source position [lng, lat].
                Can be a string (property name) or a value.
            get_target_position: Accessor for target position [lng, lat].
                Can be a string (property name) or a value.
            get_source_color: Source end color as [r, g, b, a].
                Default: [51, 136, 255, 255] (blue).
            get_target_color: Target end color as [r, g, b, a].
                Default: [255, 136, 51, 255] (orange).
            get_width: Arc width in pixels. Can be a number or accessor.
            get_height: Arc height multiplier. Higher values create more curved arcs.
            great_circle: Whether to draw arcs along great circles.
            pickable: Whether layer responds to hover/click events.
            opacity: Layer opacity (0-1).
            **kwargs: Additional ArcLayer props.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> m = MapLibreMap()
            >>> arcs = [
            ...     {"source": [-122.4, 37.8], "target": [-73.9, 40.7]},
            ...     {"source": [-122.4, 37.8], "target": [-0.1, 51.5]},
            ... ]
            >>> m.add_arc_layer(arcs, name="flights")
        """
        layer_id = name or self._next_id("arc")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addArcLayer",
            id=layer_id,
            data=processed_data,
            getSourcePosition=get_source_position,
            getTargetPosition=get_target_position,
            getSourceColor=get_source_color or [51, 136, 255, 255],
            getTargetColor=get_target_color or [255, 136, 51, 255],
            getWidth=get_width,
            getHeight=get_height,
            greatCircle=great_circle,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "arc",
            },
        }
        self._add_to_layer_dict(layer_id, "Deck.gl")

    def remove_arc_layer(self, layer_id: str) -> None:
        """Remove an arc layer.

        Args:
            layer_id: Layer identifier to remove.
        """
        self._remove_layer_internal(layer_id, "removeArcLayer")

    def add_point_cloud_layer(
        self,
        data: Any,
        name: str | None = None,
        get_position: str | Any = "position",
        get_color: list[int] | str | None = None,
        get_normal: str | Any | None = None,
        point_size: float = 2,
        size_units: str = "pixels",
        pickable: bool = True,
        opacity: float = 1.0,
        material: bool = True,
        coordinate_system: int | None = None,
        coordinate_origin: list[float] | None = None,
        **kwargs,
    ) -> None:
        """Add a point cloud layer for 3D point visualization using deck.gl.

        Point cloud layers render large collections of 3D points, ideal for
        LiDAR data, photogrammetry outputs, or any 3D point dataset.

        Args:
            data: Array of point data with positions. Each point should have
                x, y, z coordinates (or position array).
            name: Layer ID. If None, auto-generated.
            get_position: Accessor for point position [x, y, z].
                Can be a string (property name) or a value.
            get_color: Accessor or value for point color [r, g, b, a].
                Default: [255, 255, 255, 255] (white).
            get_normal: Accessor for point normal [nx, ny, nz] for lighting.
                Default: [0, 0, 1] (pointing up).
            point_size: Point size in pixels or meters (depends on size_units).
            size_units: Size units: 'pixels', 'meters', or 'common'.
            pickable: Whether layer responds to hover/click events.
            opacity: Layer opacity (0-1).
            material: Whether to enable lighting effects.
            coordinate_system: Coordinate system for positions.
            coordinate_origin: Origin for coordinate system [x, y, z].
            **kwargs: Additional PointCloudLayer props.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> import numpy as np
            >>> m = MapLibreMap(pitch=45)
            >>> points = [
            ...     {"position": [-122.4, 37.8, 100], "color": [255, 0, 0, 255]},
            ...     {"position": [-122.3, 37.7, 200], "color": [0, 255, 0, 255]},
            ... ]
            >>> m.add_point_cloud_layer(points, point_size=5)
        """
        layer_id = name or self._next_id("pointcloud")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addPointCloudLayer",
            id=layer_id,
            data=processed_data,
            getPosition=get_position,
            getColor=get_color or [255, 255, 255, 255],
            getNormal=get_normal,
            pointSize=point_size,
            sizeUnits=size_units,
            pickable=pickable,
            opacity=opacity,
            material=material,
            coordinateSystem=coordinate_system,
            coordinateOrigin=coordinate_origin,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "pointcloud",
            },
        }
        self._add_to_layer_dict(layer_id, "Deck.gl")

    def remove_point_cloud_layer(self, layer_id: str) -> None:
        """Remove a point cloud layer.

        Args:
            layer_id: Layer identifier to remove.
        """
        self._remove_layer_internal(layer_id, "removePointCloudLayer")

    def add_scatterplot_layer(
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
        **kwargs,
    ) -> None:
        """Add a scatterplot layer for sized/colored point visualization using deck.gl.

        Scatterplot layers render circles at given coordinates with configurable
        radius and color, ideal for point datasets where size and color encode data.

        Args:
            data: Array of data objects or GeoJSON with point coordinates.
            name: Layer ID. If None, auto-generated.
            get_position: Accessor for point position [lng, lat].
                Can be a string (property name) or a value.
            get_radius: Accessor for point radius in meters.
            get_fill_color: Accessor for fill color [r, g, b, a].
                Default: [51, 136, 255, 200] (blue).
            get_line_color: Accessor for stroke color [r, g, b, a].
                Default: [255, 255, 255, 255] (white).
            radius_scale: Global radius multiplier.
            radius_min_pixels: Minimum radius in pixels.
            radius_max_pixels: Maximum radius in pixels.
            line_width_min_pixels: Minimum stroke width in pixels.
            stroked: Whether to draw stroke around points.
            filled: Whether to fill points.
            pickable: Whether layer responds to hover/click events.
            opacity: Layer opacity (0-1).
            **kwargs: Additional ScatterplotLayer props.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> m = MapLibreMap()
            >>> points = [
            ...     {"coordinates": [-122.4, 37.8], "size": 100},
            ...     {"coordinates": [-122.5, 37.7], "size": 200},
            ... ]
            >>> m.add_scatterplot_layer(points, get_radius="size")
        """
        layer_id = name or self._next_id("scatterplot")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addScatterplotLayer",
            id=layer_id,
            data=processed_data,
            getPosition=get_position,
            getRadius=get_radius,
            getFillColor=get_fill_color or [51, 136, 255, 200],
            getLineColor=get_line_color or [255, 255, 255, 255],
            radiusScale=radius_scale,
            radiusMinPixels=radius_min_pixels,
            radiusMaxPixels=radius_max_pixels,
            lineWidthMinPixels=line_width_min_pixels,
            stroked=stroked,
            filled=filled,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "scatterplot",
            },
        }
        self._add_to_layer_dict(layer_id, "Deck.gl")

    def add_path_layer(
        self,
        data: Any,
        name: str | None = None,
        get_path: str | Any = "path",
        get_color: list[int] | str | None = None,
        get_width: float | str = 1,
        width_scale: float = 1,
        width_min_pixels: float = 1,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add a path layer for route/trajectory rendering using deck.gl.

        Path layers render polylines defined by arrays of coordinates,
        ideal for visualizing routes, trajectories, or any line-based data.

        Args:
            data: Array of data objects with path coordinates.
            name: Layer ID. If None, auto-generated.
            get_path: Accessor for path coordinates [[lng, lat], ...].
                Can be a string (property name) or a value.
            get_color: Accessor for path color [r, g, b, a].
                Default: [51, 136, 255, 200] (blue).
            get_width: Accessor for path width in meters.
            width_scale: Global width multiplier.
            width_min_pixels: Minimum width in pixels.
            pickable: Whether layer responds to hover/click events.
            opacity: Layer opacity (0-1).
            **kwargs: Additional PathLayer props.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> m = MapLibreMap()
            >>> routes = [
            ...     {"path": [[-122.4, 37.8], [-122.5, 37.7], [-122.6, 37.8]]},
            ... ]
            >>> m.add_path_layer(routes, get_color=[255, 0, 0], get_width=3)
        """
        layer_id = name or self._next_id("path")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addPathLayer",
            id=layer_id,
            data=processed_data,
            getPath=get_path,
            getColor=get_color or [51, 136, 255, 200],
            getWidth=get_width,
            widthScale=width_scale,
            widthMinPixels=width_min_pixels,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "path",
            },
        }
        self._add_to_layer_dict(layer_id, "Deck.gl")

    def add_polygon_layer(
        self,
        data: Any,
        name: str | None = None,
        get_polygon: str | Any = "polygon",
        get_fill_color: list[int] | str | None = None,
        get_line_color: list[int] | str | None = None,
        get_line_width: float | str = 1,
        get_elevation: float | str = 0,
        extruded: bool = False,
        wireframe: bool = False,
        filled: bool = True,
        stroked: bool = True,
        line_width_min_pixels: float = 1,
        pickable: bool = True,
        opacity: float = 0.5,
        **kwargs,
    ) -> None:
        """Add a polygon layer for filled polygon visualization using deck.gl.

        Polygon layers render filled and/or stroked polygons with optional
        3D extrusion, ideal for choropleth maps and area visualizations.

        Args:
            data: Array of data objects with polygon coordinates.
            name: Layer ID. If None, auto-generated.
            get_polygon: Accessor for polygon coordinates.
                Can be a string (property name) or a value.
            get_fill_color: Accessor for fill color [r, g, b, a].
                Default: [51, 136, 255, 128].
            get_line_color: Accessor for stroke color [r, g, b, a].
                Default: [0, 0, 255, 255].
            get_line_width: Accessor for stroke width.
            get_elevation: Accessor for 3D extrusion height.
            extruded: Whether to render as 3D polygons.
            wireframe: Whether to render wireframe (extruded only).
            filled: Whether to fill polygons.
            stroked: Whether to draw stroke.
            line_width_min_pixels: Minimum stroke width in pixels.
            pickable: Whether layer responds to hover/click events.
            opacity: Layer opacity (0-1).
            **kwargs: Additional PolygonLayer props.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> m = MapLibreMap(pitch=45)
            >>> polygons = [
            ...     {"polygon": [[-122.4, 37.8], [-122.5, 37.7], [-122.3, 37.7]], "height": 1000},
            ... ]
            >>> m.add_polygon_layer(polygons, extruded=True, get_elevation="height")
        """
        layer_id = name or self._next_id("polygon")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addPolygonLayer",
            id=layer_id,
            data=processed_data,
            getPolygon=get_polygon,
            getFillColor=get_fill_color or [51, 136, 255, 128],
            getLineColor=get_line_color or [0, 0, 255, 255],
            getLineWidth=get_line_width,
            getElevation=get_elevation,
            extruded=extruded,
            wireframe=wireframe,
            filled=filled,
            stroked=stroked,
            lineWidthMinPixels=line_width_min_pixels,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "polygon",
            },
        }
        self._add_to_layer_dict(layer_id, "Deck.gl")

    def add_hexagon_layer(
        self,
        data: Any,
        name: str | None = None,
        get_position: str | Any = "coordinates",
        radius: float = 1000,
        elevation_scale: float = 4,
        extruded: bool = True,
        color_range: list[list[int]] | None = None,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add a hexagon layer for hexagonal binning/aggregation using deck.gl.

        Hexagon layers aggregate points into hexagonal bins and render them
        with height and color based on point density.

        Args:
            data: Array of data objects with position coordinates.
            name: Layer ID. If None, auto-generated.
            get_position: Accessor for point position [lng, lat].
            radius: Hexagon radius in meters.
            elevation_scale: Elevation multiplier for 3D hexagons.
            extruded: Whether to render as 3D hexagons.
            color_range: Color gradient for aggregation [[r, g, b], ...].
            pickable: Whether layer responds to hover/click events.
            opacity: Layer opacity (0-1).
            **kwargs: Additional HexagonLayer props.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> m = MapLibreMap(pitch=45)
            >>> points = [
            ...     {"coordinates": [-122.4, 37.8]},
            ...     {"coordinates": [-122.41, 37.81]},
            ... ]
            >>> m.add_hexagon_layer(points, radius=500, elevation_scale=10)
        """
        layer_id = name or self._next_id("hexagon")
        processed_data = self._process_deck_data(data)

        default_color_range = [
            [1, 152, 189],
            [73, 227, 206],
            [216, 254, 181],
            [254, 237, 177],
            [254, 173, 84],
            [209, 55, 78],
        ]

        self.call_js_method(
            "addHexagonLayer",
            id=layer_id,
            data=processed_data,
            getPosition=get_position,
            radius=radius,
            elevationScale=elevation_scale,
            extruded=extruded,
            colorRange=color_range or default_color_range,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "hexagon",
            },
        }
        self._add_to_layer_dict(layer_id, "Deck.gl")

    def add_deck_heatmap_layer(
        self,
        data: Any,
        name: str | None = None,
        get_position: str | Any = "coordinates",
        get_weight: float | str = 1,
        radius_pixels: float = 30,
        intensity: float = 1,
        threshold: float = 0.05,
        color_range: list[list[int]] | None = None,
        opacity: float = 1,
        **kwargs,
    ) -> None:
        """Add a GPU-accelerated heatmap layer using deck.gl.

        This is an alternative to the native MapLibre heatmap layer, using
        deck.gl's GPU-based rendering for better performance with large datasets.

        Args:
            data: Array of data objects with position coordinates.
            name: Layer ID. If None, auto-generated.
            get_position: Accessor for point position [lng, lat].
            get_weight: Accessor for point weight value.
            radius_pixels: Influence radius in pixels.
            intensity: Intensity multiplier.
            threshold: Minimum density threshold (0-1).
            color_range: Color gradient [[r, g, b, a], ...].
            opacity: Layer opacity (0-1).
            **kwargs: Additional HeatmapLayer props.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> m = MapLibreMap()
            >>> points = [
            ...     {"coordinates": [-122.4, 37.8], "weight": 5},
            ...     {"coordinates": [-122.5, 37.7], "weight": 10},
            ... ]
            >>> m.add_deck_heatmap_layer(points, get_weight="weight")
        """
        layer_id = name or self._next_id("deck-heatmap")
        processed_data = self._process_deck_data(data)

        default_color_range = [
            [255, 255, 178, 25],
            [254, 217, 118, 85],
            [254, 178, 76, 127],
            [253, 141, 60, 170],
            [240, 59, 32, 212],
            [189, 0, 38, 255],
        ]

        self.call_js_method(
            "addHeatmapLayer",
            id=layer_id,
            data=processed_data,
            getPosition=get_position,
            getWeight=get_weight,
            radiusPixels=radius_pixels,
            intensity=intensity,
            threshold=threshold,
            colorRange=color_range or default_color_range,
            opacity=opacity,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "deck-heatmap",
            },
        }
        self._add_to_layer_dict(layer_id, "Deck.gl")

    def add_grid_layer(
        self,
        data: Any,
        name: str | None = None,
        get_position: str | Any = "coordinates",
        cell_size: float = 200,
        elevation_scale: float = 4,
        extruded: bool = True,
        color_range: list[list[int]] | None = None,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add a grid layer for square grid aggregation using deck.gl.

        Grid layers aggregate points into square grid cells and render them
        with height and color based on point density.

        Args:
            data: Array of data objects with position coordinates.
            name: Layer ID. If None, auto-generated.
            get_position: Accessor for point position [lng, lat].
            cell_size: Grid cell size in meters.
            elevation_scale: Elevation multiplier for 3D cells.
            extruded: Whether to render as 3D cells.
            color_range: Color gradient [[r, g, b], ...].
            pickable: Whether layer responds to hover/click events.
            opacity: Layer opacity (0-1).
            **kwargs: Additional GridLayer props.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> m = MapLibreMap(pitch=45)
            >>> points = [
            ...     {"coordinates": [-122.4, 37.8]},
            ...     {"coordinates": [-122.41, 37.81]},
            ... ]
            >>> m.add_grid_layer(points, cell_size=500)
        """
        layer_id = name or self._next_id("grid")
        processed_data = self._process_deck_data(data)

        default_color_range = [
            [1, 152, 189],
            [73, 227, 206],
            [216, 254, 181],
            [254, 237, 177],
            [254, 173, 84],
            [209, 55, 78],
        ]

        self.call_js_method(
            "addGridLayer",
            id=layer_id,
            data=processed_data,
            getPosition=get_position,
            cellSize=cell_size,
            elevationScale=elevation_scale,
            extruded=extruded,
            colorRange=color_range or default_color_range,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "grid",
            },
        }
        self._add_to_layer_dict(layer_id, "Deck.gl")

    def add_icon_layer(
        self,
        data: Any,
        name: str | None = None,
        get_position: str | Any = "coordinates",
        get_icon: str | Any = "icon",
        get_size: float | str = 20,
        get_color: list[int] | str | None = None,
        icon_atlas: str | None = None,
        icon_mapping: dict | None = None,
        pickable: bool = True,
        opacity: float = 1,
        **kwargs,
    ) -> None:
        """Add an icon layer for custom icon markers at scale using deck.gl.

        Icon layers render icons/images at specified positions, ideal for
        rendering large numbers of custom markers efficiently.

        Args:
            data: Array of data objects with position coordinates.
            name: Layer ID. If None, auto-generated.
            get_position: Accessor for icon position [lng, lat].
            get_icon: Accessor for icon name in icon_mapping.
            get_size: Accessor for icon size in pixels.
            get_color: Accessor for icon tint color [r, g, b, a].
                Default: [255, 255, 255, 255] (white, no tint).
            icon_atlas: URL to icon atlas image.
            icon_mapping: Dict mapping icon names to atlas coordinates.
            pickable: Whether layer responds to hover/click events.
            opacity: Layer opacity (0-1).
            **kwargs: Additional IconLayer props.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> m = MapLibreMap()
            >>> markers = [
            ...     {"coordinates": [-122.4, 37.8], "icon": "marker", "size": 30},
            ... ]
            >>> m.add_icon_layer(markers, get_size="size")
        """
        layer_id = name or self._next_id("icon")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addIconLayer",
            id=layer_id,
            data=processed_data,
            getPosition=get_position,
            getIcon=get_icon,
            getSize=get_size,
            getColor=get_color or [255, 255, 255, 255],
            iconAtlas=icon_atlas,
            iconMapping=icon_mapping,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "icon",
            },
        }
        self._add_to_layer_dict(layer_id, "Deck.gl")

    def add_text_layer(
        self,
        data: Any,
        name: str | None = None,
        get_position: str | Any = "coordinates",
        get_text: str | Any = "text",
        get_size: float | str = 12,
        get_color: list[int] | str | None = None,
        get_angle: float | str = 0,
        text_anchor: str = "middle",
        alignment_baseline: str = "center",
        pickable: bool = True,
        opacity: float = 1,
        **kwargs,
    ) -> None:
        """Add a text layer for label placement using deck.gl.

        Text layers render text labels at specified positions, ideal for
        annotating map features or creating label layers.

        Args:
            data: Array of data objects with position and text.
            name: Layer ID. If None, auto-generated.
            get_position: Accessor for text position [lng, lat].
            get_text: Accessor for text content string.
            get_size: Accessor for text size in pixels.
            get_color: Accessor for text color [r, g, b, a].
                Default: [0, 0, 0, 255] (black).
            get_angle: Accessor for text rotation in degrees.
            text_anchor: Horizontal alignment ('start', 'middle', 'end').
            alignment_baseline: Vertical alignment ('top', 'center', 'bottom').
            pickable: Whether layer responds to hover/click events.
            opacity: Layer opacity (0-1).
            **kwargs: Additional TextLayer props.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> m = MapLibreMap()
            >>> labels = [
            ...     {"coordinates": [-122.4, 37.8], "text": "San Francisco"},
            ...     {"coordinates": [-118.2, 34.1], "text": "Los Angeles"},
            ... ]
            >>> m.add_text_layer(labels, get_size=16)
        """
        layer_id = name or self._next_id("text")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addTextLayer",
            id=layer_id,
            data=processed_data,
            getPosition=get_position,
            getText=get_text,
            getSize=get_size,
            getColor=get_color or [0, 0, 0, 255],
            getAngle=get_angle,
            getTextAnchor=text_anchor,
            getAlignmentBaseline=alignment_baseline,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "text",
            },
        }
        self._add_to_layer_dict(layer_id, "Deck.gl")

    def add_geojson_layer(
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
        **kwargs,
    ) -> None:
        """Add a GeoJSON layer with auto-styling using deck.gl.

        GeoJSON layers render GeoJSON features with automatic geometry type
        detection and styling, supporting points, lines, and polygons.

        Args:
            data: GeoJSON object, URL, or file path.
            name: Layer ID. If None, auto-generated.
            get_fill_color: Accessor for fill color [r, g, b, a].
                Default: [51, 136, 255, 128].
            get_line_color: Accessor for stroke color [r, g, b, a].
                Default: [0, 0, 0, 255].
            get_line_width: Accessor for stroke width.
            get_point_radius: Accessor for point radius.
            get_elevation: Accessor for 3D extrusion height.
            extruded: Whether to render as 3D features.
            wireframe: Whether to render wireframe (extruded only).
            filled: Whether to fill features.
            stroked: Whether to draw stroke.
            line_width_min_pixels: Minimum stroke width in pixels.
            point_radius_min_pixels: Minimum point radius in pixels.
            pickable: Whether layer responds to hover/click events.
            opacity: Layer opacity (0-1).
            **kwargs: Additional GeoJsonLayer props.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> m = MapLibreMap()
            >>> m.add_geojson_layer(
            ...     "https://example.com/data.geojson",
            ...     get_fill_color=[255, 0, 0, 128],
            ... )
        """
        layer_id = name or self._next_id("geojson-deck")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addGeoJsonLayer",
            id=layer_id,
            data=processed_data,
            getFillColor=get_fill_color or [51, 136, 255, 128],
            getLineColor=get_line_color or [0, 0, 0, 255],
            getLineWidth=get_line_width,
            getPointRadius=get_point_radius,
            getElevation=get_elevation,
            extruded=extruded,
            wireframe=wireframe,
            filled=filled,
            stroked=stroked,
            lineWidthMinPixels=line_width_min_pixels,
            pointRadiusMinPixels=point_radius_min_pixels,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "geojson-deck",
            },
        }
        self._add_to_layer_dict(layer_id, "Deck.gl")

    def add_contour_layer(
        self,
        data: Any,
        name: str | None = None,
        get_position: str | Any = "coordinates",
        get_weight: float | str = 1,
        cell_size: float = 200,
        contours: list[dict] | None = None,
        pickable: bool = True,
        opacity: float = 1,
        **kwargs,
    ) -> None:
        """Add a contour layer for isoline/isoband generation using deck.gl.

        Contour layers aggregate point data and generate isolines or isobands,
        ideal for density visualization and topographic-style maps.

        Args:
            data: Array of data objects with position coordinates.
            name: Layer ID. If None, auto-generated.
            get_position: Accessor for point position [lng, lat].
            get_weight: Accessor for point weight value.
            cell_size: Grid cell size for aggregation in meters.
            contours: Contour definitions [{threshold, color, strokeWidth}, ...].
            pickable: Whether layer responds to hover/click events.
            opacity: Layer opacity (0-1).
            **kwargs: Additional ContourLayer props.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> m = MapLibreMap()
            >>> points = [
            ...     {"coordinates": [-122.4, 37.8], "weight": 5},
            ...     {"coordinates": [-122.41, 37.81], "weight": 10},
            ... ]
            >>> m.add_contour_layer(points, contours=[
            ...     {"threshold": 1, "color": [255, 255, 178], "strokeWidth": 1},
            ...     {"threshold": 5, "color": [253, 141, 60], "strokeWidth": 2},
            ... ])
        """
        layer_id = name or self._next_id("contour")
        processed_data = self._process_deck_data(data)

        default_contours = [
            {"threshold": 1, "color": [255, 255, 255], "strokeWidth": 1},
            {"threshold": 5, "color": [51, 136, 255], "strokeWidth": 2},
            {"threshold": 10, "color": [0, 0, 255], "strokeWidth": 3},
        ]

        self.call_js_method(
            "addContourLayer",
            id=layer_id,
            data=processed_data,
            getPosition=get_position,
            getWeight=get_weight,
            cellSize=cell_size,
            contours=contours or default_contours,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "contour",
            },
        }
        self._add_to_layer_dict(layer_id, "Deck.gl")

    def add_screen_grid_layer(
        self,
        data: Any,
        name: str | None = None,
        get_position: str | Any = "coordinates",
        get_weight: float | str = 1,
        cell_size_pixels: float = 50,
        color_range: list[list[int]] | None = None,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add a screen grid layer for screen-space grid aggregation using deck.gl.

        Screen grid layers aggregate points into a grid in screen space,
        providing a fast overview of point density that updates on zoom/pan.

        Args:
            data: Array of data objects with position coordinates.
            name: Layer ID. If None, auto-generated.
            get_position: Accessor for point position [lng, lat].
            get_weight: Accessor for point weight value.
            cell_size_pixels: Grid cell size in screen pixels.
            color_range: Color gradient [[r, g, b, a], ...].
            pickable: Whether layer responds to hover/click events.
            opacity: Layer opacity (0-1).
            **kwargs: Additional ScreenGridLayer props.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> m = MapLibreMap()
            >>> points = [
            ...     {"coordinates": [-122.4, 37.8]},
            ...     {"coordinates": [-122.41, 37.81]},
            ... ]
            >>> m.add_screen_grid_layer(points, cell_size_pixels=30)
        """
        layer_id = name or self._next_id("screengrid")
        processed_data = self._process_deck_data(data)

        default_color_range = [
            [255, 255, 178, 25],
            [254, 217, 118, 85],
            [254, 178, 76, 127],
            [253, 141, 60, 170],
            [240, 59, 32, 212],
            [189, 0, 38, 255],
        ]

        self.call_js_method(
            "addScreenGridLayer",
            id=layer_id,
            data=processed_data,
            getPosition=get_position,
            getWeight=get_weight,
            cellSizePixels=cell_size_pixels,
            colorRange=color_range or default_color_range,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "screengrid",
            },
        }
        self._add_to_layer_dict(layer_id, "Deck.gl")

    def add_trips_layer(
        self,
        data: Any,
        name: str | None = None,
        get_path: str | Any = "waypoints",
        get_timestamps: str | Any = "timestamps",
        get_color: list[int] | str | None = None,
        width_min_pixels: float = 2,
        trail_length: float = 180,
        current_time: float = 0,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add a trips layer for animated trip/trajectory playback using deck.gl.

        Trips layers render animated paths showing movement over time, ideal
        for visualizing vehicle routes, migration patterns, or time-based data.

        Args:
            data: Array of trip objects with waypoints and timestamps.
            name: Layer ID. If None, auto-generated.
            get_path: Accessor for waypoint coordinates [[lng, lat], ...].
            get_timestamps: Accessor for timestamps at each waypoint.
            get_color: Accessor for trip color [r, g, b] or [r, g, b, a].
                Default: [253, 128, 93].
            width_min_pixels: Minimum trail width in pixels.
            trail_length: Trail length in timestamp units.
            current_time: Current animation time.
            pickable: Whether layer responds to hover/click events.
            opacity: Layer opacity (0-1).
            **kwargs: Additional TripsLayer props.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> m = MapLibreMap()
            >>> trips = [
            ...     {
            ...         "waypoints": [[-122.4, 37.8], [-122.5, 37.7]],
            ...         "timestamps": [0, 100]
            ...     }
            ... ]
            >>> m.add_trips_layer(trips, trail_length=200, current_time=50)
        """
        layer_id = name or self._next_id("trips")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addTripsLayer",
            id=layer_id,
            data=processed_data,
            getPath=get_path,
            getTimestamps=get_timestamps,
            getColor=get_color or [253, 128, 93],
            widthMinPixels=width_min_pixels,
            trailLength=trail_length,
            currentTime=current_time,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "trips",
            },
        }
        self._add_to_layer_dict(layer_id, "Deck.gl")

    def add_line_layer(
        self,
        data: Any,
        name: str | None = None,
        get_source_position: str | Any = "sourcePosition",
        get_target_position: str | Any = "targetPosition",
        get_color: list[int] | str | None = None,
        get_width: float | str = 1,
        width_min_pixels: float = 1,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add a line layer for origin-destination line visualization using deck.gl.

        Line layers render straight line segments between source and target
        positions. Unlike arc layers, lines are drawn without curvature.

        Args:
            data: Array of line objects with source/target positions.
            name: Layer ID. If None, auto-generated.
            get_source_position: Accessor for source position [lng, lat].
            get_target_position: Accessor for target position [lng, lat].
            get_color: Accessor for line color [r, g, b] or [r, g, b, a].
                Default: [51, 136, 255, 200] (blue).
            get_width: Accessor for line width.
            width_min_pixels: Minimum line width in pixels.
            pickable: Whether layer responds to hover/click events.
            opacity: Layer opacity (0-1).
            **kwargs: Additional LineLayer props.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> m = MapLibreMap()
            >>> lines = [
            ...     {"sourcePosition": [-122.4, 37.8], "targetPosition": [-73.9, 40.7]},
            ... ]
            >>> m.add_line_layer(lines, get_color=[0, 128, 255], get_width=2)
        """
        layer_id = name or self._next_id("line")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addLineLayer",
            id=layer_id,
            data=processed_data,
            getSourcePosition=get_source_position,
            getTargetPosition=get_target_position,
            getColor=get_color or [51, 136, 255, 200],
            getWidth=get_width,
            widthMinPixels=width_min_pixels,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": "line",
            },
        }
        self._add_to_layer_dict(layer_id, "Deck.gl")

    def add_deckgl_layer(
        self,
        layer_type: str,
        data: Any,
        name: str | None = None,
        **kwargs,
    ) -> None:
        """Add a generic deck.gl layer to the map.

        This method provides a flexible way to add any supported deck.gl layer
        type using a single interface. For commonly used layers, prefer the
        specific methods (e.g., add_scatterplot_layer) for better IDE support.

        Args:
            layer_type: The deck.gl layer type (e.g., 'ScatterplotLayer',
                'ArcLayer', 'HexagonLayer').
            data: Array of data objects or GeoJSON.
            name: Layer ID. If None, auto-generated from layer_type.
            **kwargs: Layer-specific properties passed directly to deck.gl.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> m = MapLibreMap()
            >>> m.add_deckgl_layer(
            ...     "TripsLayer",
            ...     data=trips_data,
            ...     getPath="waypoints",
            ...     getTimestamps="timestamps",
            ...     trailLength=180,
            ... )
        """
        layer_type_clean = layer_type.replace("Layer", "")
        prefix = layer_type_clean.lower()
        layer_id = name or self._next_id(prefix)
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addDeckGLLayer",
            layerType=layer_type,
            id=layer_id,
            data=processed_data,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {
                "id": layer_id,
                "type": layer_type,
            },
        }
        self._add_to_layer_dict(layer_id, "Deck.gl")

    def remove_deck_layer(self, layer_id: str) -> None:
        """Remove a deck.gl layer from the map.

        Args:
            layer_id: Layer identifier to remove.
        """
        self._remove_layer_internal(layer_id, "removeDeckLayer")

    def add_column_layer(
        self,
        data: Any,
        name: str | None = None,
        get_position: str | Any = "coordinates",
        get_fill_color: list[int] | str | None = None,
        get_line_color: list[int] | str | None = None,
        get_elevation: float | str = 1000,
        radius: float = 1000,
        disk_resolution: int = 20,
        elevation_scale: float = 1,
        coverage: float = 1,
        extruded: bool = True,
        filled: bool = True,
        stroked: bool = False,
        wireframe: bool = False,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add a column layer for 3D bar chart visualization using deck.gl.

        Column layers render cylindrical columns at specified positions,
        ideal for 3D bar charts on a map.

        Args:
            data: Array of data objects with position coordinates.
            name: Layer ID. If None, auto-generated.
            get_position: Accessor for column position [lng, lat].
            get_fill_color: Accessor for fill color [r, g, b, a].
            get_line_color: Accessor for stroke color [r, g, b, a].
            get_elevation: Accessor for column height.
            radius: Column radius in meters.
            disk_resolution: Number of sides for column polygon.
            elevation_scale: Elevation multiplier.
            coverage: Column coverage (0-1).
            extruded: Whether to extrude columns.
            filled: Whether to fill columns.
            stroked: Whether to stroke columns.
            wireframe: Whether to render as wireframe.
            pickable: Whether layer responds to hover/click events.
            opacity: Layer opacity (0-1).
            **kwargs: Additional ColumnLayer props.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> m = MapLibreMap(pitch=45)
            >>> data = [
            ...     {"coordinates": [-122.4, 37.8], "value": 500},
            ...     {"coordinates": [-122.5, 37.7], "value": 1000},
            ... ]
            >>> m.add_column_layer(data, get_elevation="value", radius=500)
        """
        layer_id = name or self._next_id("column")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addColumnLayer",
            id=layer_id,
            data=processed_data,
            getPosition=get_position,
            getFillColor=get_fill_color or [255, 140, 0, 200],
            getLineColor=get_line_color or [0, 0, 0, 255],
            getElevation=get_elevation,
            radius=radius,
            diskResolution=disk_resolution,
            elevationScale=elevation_scale,
            coverage=coverage,
            extruded=extruded,
            filled=filled,
            stroked=stroked,
            wireframe=wireframe,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {"id": layer_id, "type": "column"},
        }
        self._add_to_layer_dict(layer_id, "Deck.gl")

    def add_bitmap_layer(
        self,
        image: str,
        bounds: list[float],
        name: str | None = None,
        opacity: float = 1.0,
        visible: bool = True,
        pickable: bool = False,
        desaturate: float = 0,
        transparent_color: list[int] | None = None,
        tint_color: list[int] | None = None,
        **kwargs,
    ) -> None:
        """Add a bitmap layer for image overlay with GPU rendering using deck.gl.

        Args:
            image: URL or data URI of the image.
            bounds: Bounding box [west, south, east, north].
            name: Layer ID. If None, auto-generated.
            opacity: Layer opacity (0-1).
            visible: Whether layer is visible.
            pickable: Whether layer responds to hover/click events.
            desaturate: Desaturation amount (0-1).
            transparent_color: Color to make transparent [r, g, b, a].
            tint_color: Color to tint the image [r, g, b].
            **kwargs: Additional BitmapLayer props.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> m = MapLibreMap()
            >>> m.add_bitmap_layer(
            ...     "https://example.com/overlay.png",
            ...     bounds=[-122.5, 37.7, -122.3, 37.9],
            ... )
        """
        layer_id = name or self._next_id("bitmap")

        self.call_js_method(
            "addBitmapLayer",
            id=layer_id,
            image=image,
            bounds=bounds,
            opacity=opacity,
            visible=visible,
            pickable=pickable,
            desaturate=desaturate,
            transparentColor=transparent_color or [0, 0, 0, 0],
            tintColor=tint_color or [255, 255, 255],
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {"id": layer_id, "type": "bitmap"},
        }
        self._add_to_layer_dict(layer_id, "Deck.gl")

    def add_solid_polygon_layer(
        self,
        data: Any,
        name: str | None = None,
        get_polygon: str | Any = "polygon",
        get_fill_color: list[int] | str | None = None,
        get_line_color: list[int] | str | None = None,
        get_elevation: float | str = 0,
        filled: bool = True,
        extruded: bool = False,
        wireframe: bool = False,
        elevation_scale: float = 1,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add a solid polygon layer for extruded 3D polygon visualization using deck.gl.

        Args:
            data: Array of data objects with polygon coordinates.
            name: Layer ID. If None, auto-generated.
            get_polygon: Accessor for polygon coordinates.
            get_fill_color: Accessor for fill color [r, g, b, a].
            get_line_color: Accessor for stroke color [r, g, b, a].
            get_elevation: Accessor for 3D extrusion height.
            filled: Whether to fill polygons.
            extruded: Whether to render as 3D polygons.
            wireframe: Whether to render wireframe.
            elevation_scale: Elevation multiplier.
            pickable: Whether layer responds to hover/click events.
            opacity: Layer opacity (0-1).
            **kwargs: Additional SolidPolygonLayer props.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> m = MapLibreMap(pitch=45)
            >>> data = [
            ...     {"polygon": [[-122.4, 37.8], [-122.5, 37.7], [-122.3, 37.7]], "height": 500},
            ... ]
            >>> m.add_solid_polygon_layer(data, extruded=True, get_elevation="height")
        """
        layer_id = name or self._next_id("solidpolygon")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addSolidPolygonLayer",
            id=layer_id,
            data=processed_data,
            getPolygon=get_polygon,
            getFillColor=get_fill_color or [51, 136, 255, 128],
            getLineColor=get_line_color or [0, 0, 0, 255],
            getElevation=get_elevation,
            filled=filled,
            extruded=extruded,
            wireframe=wireframe,
            elevationScale=elevation_scale,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {"id": layer_id, "type": "solidpolygon"},
        }
        self._add_to_layer_dict(layer_id, "Deck.gl")

    def add_grid_cell_layer(
        self,
        data: Any,
        name: str | None = None,
        get_position: str | Any = "coordinates",
        get_color: list[int] | str | None = None,
        get_elevation: float | str = 1000,
        cell_size: float = 200,
        coverage: float = 1,
        elevation_scale: float = 1,
        extruded: bool = True,
        pickable: bool = True,
        opacity: float = 0.8,
        **kwargs,
    ) -> None:
        """Add a grid cell layer for pre-aggregated grid visualization using deck.gl.

        Args:
            data: Array of data objects with position coordinates.
            name: Layer ID. If None, auto-generated.
            get_position: Accessor for cell position [lng, lat].
            get_color: Accessor for cell color [r, g, b, a].
            get_elevation: Accessor for cell height.
            cell_size: Cell size in meters.
            coverage: Cell coverage (0-1).
            elevation_scale: Elevation multiplier.
            extruded: Whether to extrude cells.
            pickable: Whether layer responds to hover/click events.
            opacity: Layer opacity (0-1).
            **kwargs: Additional GridCellLayer props.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> m = MapLibreMap(pitch=45)
            >>> data = [
            ...     {"coordinates": [-122.4, 37.8], "value": 500},
            ... ]
            >>> m.add_grid_cell_layer(data, get_elevation="value")
        """
        layer_id = name or self._next_id("gridcell")
        processed_data = self._process_deck_data(data)

        self.call_js_method(
            "addGridCellLayer",
            id=layer_id,
            data=processed_data,
            getPosition=get_position,
            getColor=get_color or [255, 140, 0, 200],
            getElevation=get_elevation,
            cellSize=cell_size,
            coverage=coverage,
            elevationScale=elevation_scale,
            extruded=extruded,
            pickable=pickable,
            opacity=opacity,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            layer_id: {"id": layer_id, "type": "gridcell"},
        }
        self._add_to_layer_dict(layer_id, "Deck.gl")

    def _process_deck_data(self, data: Any) -> Any:
        """Process data for deck.gl layers.

        Handles GeoDataFrame, file paths, GeoJSON, and list of dicts.

        Args:
            data: Input data in various formats.

        Returns:
            Processed data suitable for deck.gl layers.
        """
        # Handle GeoDataFrame (reprojected to EPSG:4326)
        if hasattr(data, "to_crs") and hasattr(data, "to_json"):
            return gdf_to_geojson(data)
        # Handle other objects with a geo interface (e.g. shapely geometries)
        if hasattr(data, "__geo_interface__"):
            return data.__geo_interface__

        # Handle file paths
        if isinstance(data, (str, Path)):
            path = Path(data)
            try:
                path_exists = path.exists()
            except OSError:
                path_exists = False
            if path_exists:
                try:
                    import geopandas as gpd

                    gdf = gpd.read_file(path)
                    return gdf_to_geojson(gdf)
                except ImportError:
                    pass

        # Return as-is for lists, dicts, etc.
        return data
