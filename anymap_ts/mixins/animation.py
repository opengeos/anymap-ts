"""Shared route animation mixin for MapLibreMap and MapboxMap."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..handles import AnimationHandle
from ..utils import fetch_geojson, to_geojson


class AnimationMixin:
    """Route animation methods shared by MapLibreMap and MapboxMap."""

    if TYPE_CHECKING:
        _layers: dict[str, Any]

        def _next_id(self, prefix: str, sep: str = "-") -> str: ...
        def call_js_method(self, method: str, *args: Any, **kwargs: Any) -> None: ...

    def animate_along_route(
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
        """Animate a marker along a route.

        Creates an animated marker that moves along the specified route line.

        Args:
            route: Route data - LineString GeoJSON, list of coordinates,
                GeoDataFrame, or file path.
            duration: Animation duration in milliseconds.
            loop: Whether to loop the animation.
            marker_color: Marker color.
            marker_size: Marker size multiplier.
            show_trail: Whether to show a trail behind the marker.
            trail_color: Trail line color.
            trail_width: Trail line width.
            animation_id: Animation identifier. If None, auto-generated.
            **kwargs: Additional animation options.

        Returns:
            The animation identifier.

        Example:
            >>> from anymap_ts import Map
            >>> m = Map()
            >>> coords = [[-122.4, 37.8], [-122.3, 37.7], [-122.2, 37.8]]
            >>> anim_id = m.animate_along_route(coords, duration=5000, loop=True)
        """
        anim_id = animation_id or self._next_id("animation")

        # Convert route to coordinates list
        if isinstance(route, list) and len(route) > 0:
            if isinstance(route[0], (list, tuple)):
                # Already a list of coordinates
                coordinates = route
            else:
                raise ValueError("Route list must contain coordinate pairs")
        elif isinstance(route, dict):
            # GeoJSON
            if route.get("type") == "LineString":
                coordinates = route.get("coordinates", [])
            elif route.get("type") == "Feature":
                geometry = route.get("geometry", {})
                if geometry.get("type") == "LineString":
                    coordinates = geometry.get("coordinates", [])
                else:
                    raise ValueError("Feature geometry must be LineString")
            elif route.get("type") == "FeatureCollection":
                features = route.get("features", [])
                if (
                    features
                    and features[0].get("geometry", {}).get("type") == "LineString"
                ):
                    coordinates = features[0]["geometry"]["coordinates"]
                else:
                    raise ValueError(
                        "FeatureCollection must contain LineString features"
                    )
            else:
                raise ValueError(
                    "GeoJSON must be LineString, Feature, or FeatureCollection"
                )
        else:
            # Try to convert using to_geojson
            geojson = to_geojson(route)
            if geojson.get("type") == "url":
                geojson = fetch_geojson(geojson["url"])
            # Extract coordinates from the converted geojson
            if geojson.get("type") == "FeatureCollection":
                features = geojson.get("features", [])
                if features:
                    coordinates = features[0].get("geometry", {}).get("coordinates", [])
                else:
                    raise ValueError("No features found in data")
            elif geojson.get("type") == "Feature":
                coordinates = geojson.get("geometry", {}).get("coordinates", [])
            else:
                coordinates = geojson.get("coordinates", [])

        if len(coordinates) < 2:
            raise ValueError("Route must have at least 2 points")

        self.call_js_method(
            "animateAlongRoute",
            id=anim_id,
            coordinates=coordinates,
            duration=duration,
            loop=loop,
            markerColor=marker_color,
            markerSize=marker_size,
            showTrail=show_trail,
            trailColor=trail_color,
            trailWidth=trail_width,
            **kwargs,
        )

        self._layers = {
            **self._layers,
            anim_id: {
                "id": anim_id,
                "type": "animation",
            },
        }
        return AnimationHandle(self, anim_id)  # type: ignore[arg-type]

    def stop_animation(self, animation_id: str) -> None:
        """Stop a running animation.

        Args:
            animation_id: Animation identifier to stop.
        """
        aid = str(animation_id)
        self.call_js_method("stopAnimation", aid)
        if aid in self._layers:
            layers = dict(self._layers)
            del layers[aid]
            self._layers = layers

    def pause_animation(self, animation_id: str) -> None:
        """Pause a running animation.

        Args:
            animation_id: Animation identifier to pause.
        """
        self.call_js_method("pauseAnimation", str(animation_id))

    def resume_animation(self, animation_id: str) -> None:
        """Resume a paused animation.

        Args:
            animation_id: Animation identifier to resume.
        """
        self.call_js_method("resumeAnimation", str(animation_id))

    def set_animation_speed(self, animation_id: str, speed: float) -> None:
        """Set animation speed multiplier.

        Args:
            animation_id: Animation identifier.
            speed: Speed multiplier (1.0 = normal, 2.0 = double speed, etc.).
        """
        self.call_js_method("setAnimationSpeed", str(animation_id), speed)
