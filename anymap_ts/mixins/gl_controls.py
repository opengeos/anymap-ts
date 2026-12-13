"""Shared GL UI controls mixin for MapLibre and Mapbox map widgets."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..typing import ColormapName, ControlPosition


class GLControlsMixin:
    """Mixin providing shared UI controls (colorbar, search, measure, print, split, etc.)."""

    if TYPE_CHECKING:
        _controls: dict[str, Any]
        _layers: dict[str, Any]

        def call_js_method(self, method: str, *args: Any, **kwargs: Any) -> None: ...
        def _validate_position(self, position: str) -> str: ...
        def _next_id(self, prefix: str, sep: str = "-") -> str: ...

    def add_control(
        self,
        control_type: str,
        position: ControlPosition = "top-right",
        **kwargs: Any,
    ) -> None:
        """Add a map control.

        Args:
            control_type: Type of control ('navigation', 'scale', 'fullscreen', etc.)
            position: Control position
            **kwargs: Control-specific options
        """
        self.call_js_method("addControl", control_type, position=position, **kwargs)
        self._controls = {
            **self._controls,
            control_type: {"type": control_type, "position": position, **kwargs},
        }

    def remove_control(self, control_type: str) -> None:
        """Remove a map control.

        Args:
            control_type: Type of control to remove
        """
        self.call_js_method("removeControl", control_type)
        if control_type in self._controls:
            controls = dict(self._controls)
            del controls[control_type]
            self._controls = controls

    def add_layer_control(
        self,
        layers: list[str] | None = None,
        position: ControlPosition = "top-right",
        collapsed: bool = True,
    ) -> None:
        """Add a layer visibility control.

        Uses maplibre-gl-layer-control for layer toggling and opacity.

        Args:
            layers: List of layer IDs to include (None = all layers)
            position: Control position
            collapsed: Whether control starts collapsed
        """
        if layers is None:
            layers = list(self._layers.keys())

        self.call_js_method(
            "addLayerControl",
            layers=layers,
            position=position,
            collapsed=collapsed,
        )
        self._controls = {
            **self._controls,
            "layer-control": {
                "layers": layers,
                "position": position,
                "collapsed": collapsed,
            },
        }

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
        ticks: dict | None = None,
        opacity: float | None = None,
        colorbar_id: str | None = None,
        *,
        name: str | None = None,
        **kwargs,
    ) -> None:
        """Add a continuous gradient colorbar to the map.

        Displays a color gradient legend with customizable colormaps,
        tick marks, labels, and positioning using maplibre-gl-components.

        Args:
            colormap: Colormap name (e.g., 'viridis', 'plasma', 'inferno',
                'magma', 'cividis', 'coolwarm', 'jet', 'terrain', etc.).
            vmin: Minimum value for the colorbar scale.
            vmax: Maximum value for the colorbar scale.
            label: Title/label displayed above or beside the colorbar.
            units: Unit string displayed after values (e.g., '°C', 'm').
            orientation: Orientation of the colorbar ('horizontal' or 'vertical').
            position: Control position ('top-left', 'top-right',
                'bottom-left', 'bottom-right').
            bar_thickness: Width/height of the gradient bar in pixels.
            bar_length: Length of the colorbar in pixels.
            ticks: Tick configuration dict (e.g., {'count': 5, 'precision': 2}).
            opacity: Opacity of the colorbar container (0-1).
            colorbar_id: Unique identifier. If None, auto-generated.
            **kwargs: Additional Colorbar options.

        Example:
            >>> m = Map()
            >>> m.add_cog_layer("https://example.com/dem.tif")
            >>> m.add_colorbar(
            ...     colormap="terrain",
            ...     vmin=0,
            ...     vmax=4000,
            ...     label="Elevation",
            ...     units="m",
            ... )
        """
        self._validate_position(position)

        if name is not None and colorbar_id is not None and name != colorbar_id:
            raise ValueError("Provide either 'name' or 'colorbar_id', not both")
        cbar_id = name or colorbar_id or self._next_id("colorbar")

        js_kwargs: dict[str, Any] = {
            "colormap": colormap,
            "vmin": vmin,
            "vmax": vmax,
            "label": label,
            "units": units,
            "orientation": orientation,
            "position": position,
            "colorbarId": cbar_id,
            **kwargs,
        }
        if bar_thickness is not None:
            js_kwargs["barThickness"] = bar_thickness
        if bar_length is not None:
            js_kwargs["barLength"] = bar_length
        if ticks is not None:
            js_kwargs["ticks"] = ticks
        if opacity is not None:
            js_kwargs["opacity"] = opacity

        self.call_js_method("addColorbar", **js_kwargs)

        self._controls = {
            **self._controls,
            cbar_id: {
                "type": "colorbar",
                "colormap": colormap,
                "vmin": vmin,
                "vmax": vmax,
                "label": label,
                "units": units,
                "orientation": orientation,
                "position": position,
            },
        }

    def remove_colorbar(self, colorbar_id: str | None = None) -> None:
        """Remove a colorbar from the map.

        Args:
            colorbar_id: Colorbar identifier to remove. If None, removes
                all colorbars.
        """
        if colorbar_id is None:
            cbar_keys = [
                k
                for k, v in self._controls.items()
                if (isinstance(v, dict) and v.get("type") == "colorbar")
                or k.startswith("colorbar")
            ]
            for key in cbar_keys:
                self.call_js_method("removeColorbar", colorbarId=key)
            cbar_key_set = set(cbar_keys)
            self._controls = {
                k: v for k, v in self._controls.items() if k not in cbar_key_set
            }
        else:
            self.call_js_method("removeColorbar", colorbarId=colorbar_id)
            if colorbar_id in self._controls:
                controls = dict(self._controls)
                del controls[colorbar_id]
                self._controls = controls

    def remove_legend(self, legend_id: str | None = None) -> None:
        """Remove a legend control from the map.

        Args:
            legend_id: Legend identifier to remove. If None, removes all legends.
        """
        if legend_id is None:
            # Remove all legends - create a copy of keys before iterating
            legend_keys = [
                k
                for k, v in self._controls.items()
                if (isinstance(v, dict) and v.get("type") == "legend")
                or k.startswith("legend")
            ]
            for key in legend_keys:
                self.call_js_method("removeLegend", key)
            # Rebuild controls dict without legend keys
            legend_key_set = set(legend_keys)
            self._controls = {
                k: v for k, v in self._controls.items() if k not in legend_key_set
            }
        else:
            self.call_js_method("removeLegend", legend_id)
            if legend_id in self._controls:
                controls = dict(self._controls)
                del controls[legend_id]
                self._controls = controls

    def add_search_control(
        self,
        position: ControlPosition = "top-left",
        placeholder: str = "Search places...",
        collapsed: bool = True,
        fly_to_zoom: int = 14,
        show_marker: bool = True,
        marker_color: str = "#4264fb",
        **kwargs,
    ) -> None:
        """Add a search/geocoder control using Nominatim.

        Provides place search functionality with autocomplete results.
        Results are geocoded via OpenStreetMap Nominatim service.

        Args:
            position: Control position ('top-left', 'top-right',
                'bottom-left', 'bottom-right').
            placeholder: Placeholder text for the search input.
            collapsed: Whether the control starts collapsed (icon only).
            fly_to_zoom: Zoom level to fly to when selecting a result.
            show_marker: Whether to add a marker at the selected location.
            marker_color: Color of the result marker.
            **kwargs: Additional SearchControl options.

        Example:
            >>> m = Map()
            >>> m.add_search_control(position="top-left", fly_to_zoom=12)
        """
        self._validate_position(position)
        self.call_js_method(
            "addSearchControl",
            position=position,
            placeholder=placeholder,
            collapsed=collapsed,
            flyToZoom=fly_to_zoom,
            showMarker=show_marker,
            markerColor=marker_color,
            **kwargs,
        )
        self._controls = {
            **self._controls,
            "search-control": {
                "type": "search-control",
                "position": position,
                "collapsed": collapsed,
            },
        }

    def remove_search_control(self) -> None:
        """Remove the search/geocoder control from the map."""
        self.call_js_method("removeSearchControl")
        if "search-control" in self._controls:
            controls = dict(self._controls)
            del controls["search-control"]
            self._controls = controls

    def add_measure_control(
        self,
        position: ControlPosition = "top-right",
        collapsed: bool = True,
        default_mode: str = "distance",
        distance_unit: str = "kilometers",
        area_unit: str = "square-kilometers",
        line_color: str = "#3b82f6",
        fill_color: str = "rgba(59, 130, 246, 0.2)",
        **kwargs,
    ) -> None:
        """Add a measurement control for distances and areas.

        Provides tools for measuring distances (polylines) and areas
        (polygons) interactively on the map.

        Args:
            position: Control position ('top-left', 'top-right',
                'bottom-left', 'bottom-right').
            collapsed: Whether the control starts collapsed.
            default_mode: Default measurement mode ('distance' or 'area').
            distance_unit: Distance unit ('kilometers', 'miles', 'meters',
                'feet', 'nautical-miles').
            area_unit: Area unit ('square-kilometers', 'square-miles',
                'square-meters', 'hectares', 'acres').
            line_color: Line color for distance measurements.
            fill_color: Fill color for area measurements.
            **kwargs: Additional MeasureControl options.

        Example:
            >>> m = Map()
            >>> m.add_measure_control(
            ...     default_mode="distance",
            ...     distance_unit="miles",
            ... )
        """
        self._validate_position(position)
        self.call_js_method(
            "addMeasureControl",
            position=position,
            collapsed=collapsed,
            defaultMode=default_mode,
            distanceUnit=distance_unit,
            areaUnit=area_unit,
            lineColor=line_color,
            fillColor=fill_color,
            **kwargs,
        )
        self._controls = {
            **self._controls,
            "measure-control": {
                "type": "measure-control",
                "position": position,
                "collapsed": collapsed,
            },
        }

    def remove_measure_control(self) -> None:
        """Remove the measurement control from the map."""
        self.call_js_method("removeMeasureControl")
        if "measure-control" in self._controls:
            controls = dict(self._controls)
            del controls["measure-control"]
            self._controls = controls

    def add_print_control(
        self,
        position: ControlPosition = "top-right",
        collapsed: bool = True,
        format: str = "png",
        filename: str = "map-export",
        include_north_arrow: bool = False,
        include_scale_bar: bool = False,
        **kwargs,
    ) -> None:
        """Add a print/export control for saving the map as an image.

        Provides an interactive panel for exporting the current map view
        as PNG, JPEG, or PDF files.

        Args:
            position: Control position ('top-left', 'top-right',
                'bottom-left', 'bottom-right').
            collapsed: Whether the control starts collapsed.
            format: Default image format ('png', 'jpeg', 'pdf').
            filename: Default filename (without extension).
            include_north_arrow: Whether to include a north arrow by default.
            include_scale_bar: Whether to include a scale bar by default.
            **kwargs: Additional PrintControl options.

        Example:
            >>> m = Map()
            >>> m.add_print_control(
            ...     format="png",
            ...     filename="my-map",
            ...     include_scale_bar=True,
            ... )
        """
        self._validate_position(position)
        self.call_js_method(
            "addPrintControl",
            position=position,
            collapsed=collapsed,
            format=format,
            filename=filename,
            includeNorthArrow=include_north_arrow,
            includeScaleBar=include_scale_bar,
            **kwargs,
        )
        self._controls = {
            **self._controls,
            "print-control": {
                "type": "print-control",
                "position": position,
                "collapsed": collapsed,
            },
        }

    def remove_print_control(self) -> None:
        """Remove the print/export control from the map."""
        self.call_js_method("removePrintControl")
        if "print-control" in self._controls:
            controls = dict(self._controls)
            del controls["print-control"]
            self._controls = controls

    def add_coordinates_control(
        self,
        position: ControlPosition = "bottom-left",
        precision: int = 4,
    ) -> None:
        """Add a coordinates display showing cursor lat/lng.

        Args:
            position: Control position ('top-left', 'top-right',
                'bottom-left', 'bottom-right').
            precision: Number of decimal places for coordinates.

        Example:
            >>> m = MapLibreMap()
            >>> m.add_coordinates_control(position="bottom-left", precision=6)
        """
        self.call_js_method(
            "addCoordinatesControl",
            position=position,
            precision=precision,
        )

    def remove_coordinates_control(self) -> None:
        """Remove the coordinates display control."""
        self.call_js_method("removeCoordinatesControl")

    def add_style_switcher(
        self,
        styles: dict[str, str],
        position: ControlPosition = "top-right",
    ) -> None:
        """Add a dropdown to switch between map styles.

        Args:
            styles: Dict mapping style names to style URLs.
            position: Control position.

        Example:
            >>> m = MapLibreMap()
            >>> m.add_style_switcher({
            ...     "Light": "https://basemaps.cartocdn.com/gl/positron-gl-style/style.json",
            ...     "Dark": "https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json",
            ...     "Voyager": "https://basemaps.cartocdn.com/gl/voyager-gl-style/style.json",
            ... })
        """
        self.call_js_method(
            "addStyleSwitcher",
            styles=styles,
            position=position,
        )

    def remove_style_switcher(self) -> None:
        """Remove the style switcher control."""
        self.call_js_method("removeStyleSwitcher")

    def add_opacity_slider(
        self,
        layer_id: str,
        position: ControlPosition = "top-right",
        label: str | None = None,
    ) -> None:
        """Add a UI slider to control layer opacity.

        Args:
            layer_id: Layer ID to control opacity for.
            position: Control position.
            label: Label text. Defaults to layer_id.

        Example:
            >>> m = MapLibreMap()
            >>> m.add_tile_layer("...", name="satellite")
            >>> m.add_opacity_slider("satellite")
        """
        self.call_js_method(
            "addOpacitySlider",
            layerId=layer_id,
            position=position,
            label=label or layer_id,
        )

    def remove_opacity_slider(self, layer_id: str) -> None:
        """Remove the opacity slider for a layer.

        Args:
            layer_id: Layer identifier.
        """
        self.call_js_method("removeOpacitySlider", layerId=layer_id)

    def add_time_slider(
        self,
        layer_id: str,
        property: str,
        min_value: float = 0,
        max_value: float = 100,
        step: float = 1,
        position: ControlPosition = "bottom-left",
        label: str = "Time",
        auto_play: bool = False,
        interval: int = 500,
    ) -> None:
        """Add a time slider to filter data by a temporal property.

        Creates a slider control that filters layer features based on a
        numeric/temporal property, with optional auto-animation.

        Args:
            layer_id: Layer ID to filter.
            property: Property name to filter on.
            min_value: Minimum slider value.
            max_value: Maximum slider value.
            step: Step increment.
            position: Control position.
            label: Label text for the slider.
            auto_play: Whether to auto-animate through values.
            interval: Animation interval in milliseconds.

        Example:
            >>> m = MapLibreMap()
            >>> m.add_geojson("events.geojson", name="events")
            >>> m.add_time_slider("events", "year", min_value=2000, max_value=2024)
        """
        self.call_js_method(
            "addTimeSlider",
            layerId=layer_id,
            property=property,
            min=min_value,
            max=max_value,
            step=step,
            position=position,
            label=label,
            autoPlay=auto_play,
            interval=interval,
        )

    def remove_time_slider(self) -> None:
        """Remove the time slider control."""
        self.call_js_method("removeTimeSlider")

    def add_split_map(
        self,
        left_layer: str,
        right_layer: str,
        position: int = 50,
    ) -> None:
        """Add a split map comparison view with a draggable divider.

        Creates a side-by-side comparison of two layers. The left side shows
        the left layer and the right side shows the right layer, with a
        draggable slider to adjust the split position.

        Args:
            left_layer: Layer ID for the left side.
            right_layer: Layer ID for the right side.
            position: Initial slider position as percentage (0-100).
                Default is 50 (middle).

        Note:
            Both layers must exist on the map before calling this method.
            Best suited for raster tile layers (e.g., satellite vs streets).

        Example:
            >>> m.add_tile_layer(
            ...     "https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}",
            ...     name="satellite",
            ... )
            >>> m.add_tile_layer(
            ...     "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
            ...     name="osm",
            ... )
            >>> m.add_split_map("satellite", "osm")
        """
        if not 0 <= position <= 100:
            raise ValueError(f"position must be between 0 and 100, got {position}")

        self.call_js_method(
            "addSplitMap",
            leftLayer=left_layer,
            rightLayer=right_layer,
            position=position,
        )

    def remove_split_map(self) -> None:
        """Remove the split map comparison view.

        Restores the map to normal single-view mode with all layers visible.
        """
        self.call_js_method("removeSplitMap")

    def add_swipe_map(self, left_layer: str, right_layer: str) -> None:
        """Add a drag-to-compare swipe control for two layers.

        Unlike split map which is side-by-side, swipe map overlays both
        layers and uses a draggable divider for before/after comparison.

        Args:
            left_layer: Layer ID for the left side.
            right_layer: Layer ID for the right side.

        Example:
            >>> m = MapLibreMap()
            >>> m.add_tile_layer("...", name="before")
            >>> m.add_tile_layer("...", name="after")
            >>> m.add_swipe_map("before", "after")
        """
        self.call_js_method(
            "addSwipeMap",
            leftLayer=left_layer,
            rightLayer=right_layer,
        )

    def remove_swipe_map(self) -> None:
        """Remove the swipe map comparison control."""
        self.call_js_method("removeSwipeMap")

    def add_cog_control(
        self,
        position: ControlPosition = "top-right",
        collapsed: bool = True,
        default_url: str | None = None,
        load_default_url: bool = False,
        default_opacity: float = 1.0,
        default_colormap: ColormapName | str = "viridis",
        default_bands: str = "1",
        default_rescale_min: float = 0,
        default_rescale_max: float = 255,
        **kwargs,
    ) -> None:
        """Add a COG layer control for loading Cloud Optimized GeoTIFFs via UI.

        This provides an interactive panel for users to enter COG URLs
        and configure visualization parameters like colormap and rescaling.

        Args:
            position: Control position ('top-left', 'top-right', 'bottom-left', 'bottom-right').
            collapsed: Whether the panel starts collapsed.
            default_url: Default COG URL to pre-fill.
            load_default_url: Whether to auto-load the default URL.
            default_opacity: Default layer opacity (0-1).
            default_colormap: Default colormap name.
            default_bands: Default bands (e.g., '1' or '1,2,3').
            default_rescale_min: Default minimum value for rescaling.
            default_rescale_max: Default maximum value for rescaling.
            **kwargs: Additional control options.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> m = MapLibreMap()
            >>> m.add_cog_control(
            ...     default_url="https://example.com/cog.tif",
            ...     default_colormap="terrain"
            ... )
        """
        self.call_js_method(
            "addCogControl",
            position=position,
            collapsed=collapsed,
            defaultUrl=default_url or "",
            loadDefaultUrl=load_default_url,
            defaultOpacity=default_opacity,
            defaultColormap=default_colormap,
            defaultBands=default_bands,
            defaultRescaleMin=default_rescale_min,
            defaultRescaleMax=default_rescale_max,
            **kwargs,
        )
        self._controls = {
            **self._controls,
            "cog-control": {"position": position, "collapsed": collapsed},
        }

    def add_zarr_control(
        self,
        position: ControlPosition = "top-right",
        collapsed: bool = True,
        default_url: str | None = None,
        load_default_url: bool = False,
        default_opacity: float = 1.0,
        default_variable: str = "",
        default_clim: tuple[float, float] | None = None,
        **kwargs,
    ) -> None:
        """Add a Zarr layer control for loading Zarr datasets via UI.

        This provides an interactive panel for users to enter Zarr URLs
        and configure visualization parameters.

        Args:
            position: Control position ('top-left', 'top-right', 'bottom-left', 'bottom-right').
            collapsed: Whether the panel starts collapsed.
            default_url: Default Zarr URL to pre-fill.
            load_default_url: Whether to auto-load the default URL.
            default_opacity: Default layer opacity (0-1).
            default_variable: Default variable name.
            default_clim: Default color limits (min, max).
            **kwargs: Additional control options.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> m = MapLibreMap()
            >>> m.add_zarr_control(
            ...     default_url="https://example.com/data.zarr",
            ...     default_variable="temperature"
            ... )
        """
        self.call_js_method(
            "addZarrControl",
            position=position,
            collapsed=collapsed,
            defaultUrl=default_url or "",
            loadDefaultUrl=load_default_url,
            defaultOpacity=default_opacity,
            defaultVariable=default_variable,
            defaultClim=list(default_clim) if default_clim else [0, 1],
            **kwargs,
        )
        self._controls = {
            **self._controls,
            "zarr-control": {"position": position, "collapsed": collapsed},
        }

    def add_pmtiles_control(
        self,
        position: ControlPosition = "top-right",
        collapsed: bool = True,
        default_url: str | None = None,
        load_default_url: bool = False,
        default_opacity: float = 1.0,
        default_fill_color: str = "steelblue",
        default_line_color: str = "#333",
        default_pickable: bool = True,
        **kwargs,
    ) -> None:
        """Add a PMTiles layer control for loading PMTiles files via UI.

        This provides an interactive panel for users to enter PMTiles URLs
        and visualize vector or raster tile data.

        Args:
            position: Control position ('top-left', 'top-right', 'bottom-left', 'bottom-right').
            collapsed: Whether the panel starts collapsed.
            default_url: Default PMTiles URL to pre-fill.
            load_default_url: Whether to auto-load the default URL.
            default_opacity: Default layer opacity (0-1).
            default_fill_color: Default fill color for vector polygons.
            default_line_color: Default line color for vector lines.
            default_pickable: Whether features are clickable by default.
            **kwargs: Additional control options.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> m = MapLibreMap()
            >>> m.add_pmtiles_control(
            ...     default_url="https://pmtiles.io/protomaps(vector)ODbL_firenze.pmtiles",
            ...     load_default_url=True
            ... )
        """
        self.call_js_method(
            "addPMTilesControl",
            position=position,
            collapsed=collapsed,
            defaultUrl=default_url or "",
            loadDefaultUrl=load_default_url,
            defaultOpacity=default_opacity,
            defaultFillColor=default_fill_color,
            defaultLineColor=default_line_color,
            defaultPickable=default_pickable,
            **kwargs,
        )
        self._controls = {
            **self._controls,
            "pmtiles-control": {"position": position, "collapsed": collapsed},
        }

    def add_vector_control(
        self,
        position: ControlPosition = "top-right",
        collapsed: bool = True,
        default_url: str | None = None,
        load_default_url: bool = False,
        default_opacity: float = 1.0,
        default_fill_color: str = "#3388ff",
        default_stroke_color: str = "#3388ff",
        fit_bounds: bool = True,
        **kwargs,
    ) -> None:
        """Add a vector layer control for loading vector datasets from URLs.

        This provides an interactive panel for users to enter URLs to
        GeoJSON, GeoParquet, or FlatGeobuf datasets.

        Args:
            position: Control position ('top-left', 'top-right', 'bottom-left', 'bottom-right').
            collapsed: Whether the panel starts collapsed.
            default_url: Default vector URL to pre-fill.
            load_default_url: Whether to auto-load the default URL.
            default_opacity: Default layer opacity (0-1).
            default_fill_color: Default fill color for polygons.
            default_stroke_color: Default stroke color for lines/outlines.
            fit_bounds: Whether to fit map to loaded data bounds.
            **kwargs: Additional control options.

        Example:
            >>> from anymap_ts import MapLibreMap
            >>> m = MapLibreMap()
            >>> m.add_vector_control(
            ...     default_url="https://example.com/data.geojson",
            ...     default_fill_color="#ff0000"
            ... )
        """
        self.call_js_method(
            "addVectorControl",
            position=position,
            collapsed=collapsed,
            defaultUrl=default_url or "",
            loadDefaultUrl=load_default_url,
            defaultOpacity=default_opacity,
            defaultFillColor=default_fill_color,
            defaultStrokeColor=default_stroke_color,
            fitBounds=fit_bounds,
            **kwargs,
        )
        self._controls = {
            **self._controls,
            "vector-control": {"position": position, "collapsed": collapsed},
        }
