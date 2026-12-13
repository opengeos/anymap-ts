"""Typed MapProtocol and backend capability matrix for anymap-ts."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class MapProtocol(Protocol):
    """Common runtime-checkable protocol implemented by map widget backends."""

    center: Any
    zoom: Any
    width: Any
    height: Any

    def set_center(self, lng: float, lat: float) -> None: ...

    def set_zoom(self, zoom: float) -> None: ...

    def fly_to(
        self,
        lng: float,
        lat: float,
        zoom: float | None = None,
        duration: int = 2000,
    ) -> None: ...

    def fit_bounds(
        self,
        bounds: list[Any],
        padding: int = 50,
        duration: int = 1000,
    ) -> None: ...

    def to_html(
        self,
        filepath: Any = None,
        title: str = "Interactive Map",
        use_cdn: bool | None = None,
        cdn_url: str | None = None,
    ) -> str | None: ...

    @property
    def layers(self) -> dict[str, Any]: ...

    def layer(self, layer_id: str) -> Any: ...

    def to_dict(self, include_calls: bool = True) -> dict[str, Any]: ...

    def save(self, filepath: Any, include_calls: bool = True) -> Any: ...


@runtime_checkable
class VectorMapProtocol(MapProtocol, Protocol):
    """Protocol for map backends supporting GeoJSON/vector layers and visibility."""

    def add_geojson(self, data: Any, *args: Any, **kwargs: Any) -> Any: ...

    def add_vector(self, data: Any, *args: Any, **kwargs: Any) -> Any: ...

    def remove_layer(self, layer_id: str) -> None: ...

    def set_visibility(self, layer_id: str, visible: bool) -> None: ...


@runtime_checkable
class LayerableMapProtocol(VectorMapProtocol, Protocol):
    """Protocol for slippy-map backends supporting basemaps, vector layers, and opacity."""

    def add_basemap(
        self, basemap: str = "OpenStreetMap", *args: Any, **kwargs: Any
    ) -> Any: ...

    def set_opacity(self, layer_id: str, opacity: float) -> None: ...


BACKEND_CAPABILITIES: dict[str, dict[str, bool]] = {
    "maplibre": {
        "basemaps": True,
        "vector_geojson": True,
        "vector_tiles_pmtiles": True,
        "geoarrow_binary": True,
        "geoparquet_duckdb": True,
        "cog_raster": True,
        "zarr_multidim": True,
        "deckgl_layers": True,
        "lidar_point_clouds": True,
        "terrain_3d": True,
        "globe_3d": True,
        "gaussian_splatting": True,
        "drawing_editing": True,
        "spatial_analysis": True,
        "ogc_enterprise": True,
        "time_animation": True,
        "split_swipe": True,
        "layer_control": True,
        "legend_colorbar": True,
        "linked_maps": True,
        "html_export": True,
        "static_image_export": True,
        "project_spec_serde": True,
        "offline_bundle": True,
    },
    "mapbox": {
        "basemaps": True,
        "vector_geojson": True,
        "vector_tiles_pmtiles": True,
        "geoarrow_binary": True,
        "geoparquet_duckdb": True,
        "cog_raster": True,
        "zarr_multidim": True,
        "deckgl_layers": True,
        "lidar_point_clouds": True,
        "terrain_3d": True,
        "globe_3d": True,
        "gaussian_splatting": False,
        "drawing_editing": True,
        "spatial_analysis": True,
        "ogc_enterprise": True,
        "time_animation": True,
        "split_swipe": True,
        "layer_control": True,
        "legend_colorbar": True,
        "linked_maps": True,
        "html_export": True,
        "static_image_export": True,
        "project_spec_serde": True,
        "offline_bundle": False,
    },
    "deckgl": {
        "basemaps": True,
        "vector_geojson": True,
        "vector_tiles_pmtiles": True,
        "geoarrow_binary": True,
        "geoparquet_duckdb": True,
        "cog_raster": True,
        "zarr_multidim": False,
        "deckgl_layers": True,
        "lidar_point_clouds": True,
        "terrain_3d": True,
        "globe_3d": True,
        "gaussian_splatting": False,
        "drawing_editing": False,
        "spatial_analysis": True,
        "ogc_enterprise": True,
        "time_animation": True,
        "split_swipe": False,
        "layer_control": True,
        "legend_colorbar": True,
        "linked_maps": True,
        "html_export": True,
        "static_image_export": True,
        "project_spec_serde": True,
        "offline_bundle": True,
    },
    "cesium": {
        "basemaps": True,
        "vector_geojson": True,
        "vector_tiles_pmtiles": False,
        "geoarrow_binary": False,
        "geoparquet_duckdb": False,
        "cog_raster": False,
        "zarr_multidim": False,
        "deckgl_layers": False,
        "lidar_point_clouds": True,
        "terrain_3d": True,
        "globe_3d": True,
        "gaussian_splatting": False,
        "drawing_editing": False,
        "spatial_analysis": True,
        "ogc_enterprise": True,
        "time_animation": True,
        "split_swipe": False,
        "layer_control": True,
        "legend_colorbar": True,
        "linked_maps": True,
        "html_export": True,
        "static_image_export": True,
        "project_spec_serde": True,
        "offline_bundle": False,
    },
    "leaflet": {
        "basemaps": True,
        "vector_geojson": True,
        "vector_tiles_pmtiles": False,
        "geoarrow_binary": False,
        "geoparquet_duckdb": False,
        "cog_raster": False,
        "zarr_multidim": False,
        "deckgl_layers": False,
        "lidar_point_clouds": False,
        "terrain_3d": False,
        "globe_3d": False,
        "gaussian_splatting": False,
        "drawing_editing": True,
        "spatial_analysis": False,
        "ogc_enterprise": True,
        "time_animation": False,
        "split_swipe": False,
        "layer_control": True,
        "legend_colorbar": True,
        "linked_maps": True,
        "html_export": True,
        "static_image_export": True,
        "project_spec_serde": True,
        "offline_bundle": True,
    },
    "openlayers": {
        "basemaps": True,
        "vector_geojson": True,
        "vector_tiles_pmtiles": True,
        "geoarrow_binary": False,
        "geoparquet_duckdb": False,
        "cog_raster": False,
        "zarr_multidim": False,
        "deckgl_layers": False,
        "lidar_point_clouds": False,
        "terrain_3d": False,
        "globe_3d": False,
        "gaussian_splatting": False,
        "drawing_editing": True,
        "spatial_analysis": False,
        "ogc_enterprise": True,
        "time_animation": False,
        "split_swipe": False,
        "layer_control": True,
        "legend_colorbar": False,
        "linked_maps": True,
        "html_export": True,
        "static_image_export": True,
        "project_spec_serde": True,
        "offline_bundle": True,
    },
    "keplergl": {
        "basemaps": True,
        "vector_geojson": True,
        "vector_tiles_pmtiles": False,
        "geoarrow_binary": False,
        "geoparquet_duckdb": False,
        "cog_raster": False,
        "zarr_multidim": False,
        "deckgl_layers": True,
        "lidar_point_clouds": False,
        "terrain_3d": False,
        "globe_3d": False,
        "gaussian_splatting": False,
        "drawing_editing": False,
        "spatial_analysis": False,
        "ogc_enterprise": False,
        "time_animation": True,
        "split_swipe": False,
        "layer_control": True,
        "legend_colorbar": True,
        "linked_maps": True,
        "html_export": True,
        "static_image_export": True,
        "project_spec_serde": True,
        "offline_bundle": False,
    },
    "potree": {
        "basemaps": False,
        "vector_geojson": False,
        "vector_tiles_pmtiles": False,
        "geoarrow_binary": False,
        "geoparquet_duckdb": False,
        "cog_raster": False,
        "zarr_multidim": False,
        "deckgl_layers": False,
        "lidar_point_clouds": True,
        "terrain_3d": False,
        "globe_3d": False,
        "gaussian_splatting": False,
        "drawing_editing": False,
        "spatial_analysis": True,
        "ogc_enterprise": False,
        "time_animation": False,
        "split_swipe": False,
        "layer_control": True,
        "legend_colorbar": False,
        "linked_maps": False,
        "html_export": True,
        "static_image_export": True,
        "project_spec_serde": True,
        "offline_bundle": True,
    },
    "geolibre": {
        "basemaps": True,
        "vector_geojson": True,
        "vector_tiles_pmtiles": True,
        "geoarrow_binary": False,
        "geoparquet_duckdb": True,
        "cog_raster": True,
        "zarr_multidim": True,
        "deckgl_layers": True,
        "lidar_point_clouds": True,
        "terrain_3d": True,
        "globe_3d": True,
        "gaussian_splatting": False,
        "drawing_editing": True,
        "spatial_analysis": True,
        "ogc_enterprise": True,
        "time_animation": True,
        "split_swipe": True,
        "layer_control": True,
        "legend_colorbar": True,
        "linked_maps": True,
        "html_export": True,
        "static_image_export": True,
        "project_spec_serde": True,
        "offline_bundle": False,
    },
    "googlemaps": {
        "basemaps": True,
        "vector_geojson": True,
        "vector_tiles_pmtiles": False,
        "geoarrow_binary": False,
        "geoparquet_duckdb": False,
        "cog_raster": False,
        "zarr_multidim": False,
        "deckgl_layers": False,
        "lidar_point_clouds": False,
        "terrain_3d": True,
        "globe_3d": False,
        "gaussian_splatting": False,
        "drawing_editing": False,
        "spatial_analysis": False,
        "ogc_enterprise": False,
        "time_animation": False,
        "split_swipe": False,
        "layer_control": True,
        "legend_colorbar": True,
        "linked_maps": True,
        "html_export": True,
        "static_image_export": True,
        "project_spec_serde": True,
        "offline_bundle": False,
    },
    "rustgis": {
        "basemaps": True,
        "vector_geojson": True,
        "vector_tiles_pmtiles": True,
        "geoarrow_binary": False,
        "geoparquet_duckdb": False,
        "cog_raster": True,
        "zarr_multidim": True,
        "deckgl_layers": False,
        "lidar_point_clouds": False,
        "terrain_3d": True,
        "globe_3d": True,
        "gaussian_splatting": False,
        "drawing_editing": True,
        "spatial_analysis": True,
        "ogc_enterprise": True,
        "time_animation": True,
        "split_swipe": False,
        "layer_control": True,
        "legend_colorbar": True,
        "linked_maps": False,
        "html_export": True,
        "static_image_export": False,
        "project_spec_serde": True,
        "offline_bundle": False,
    },
    "arcgis": {
        "basemaps": True,
        "vector_geojson": True,
        "vector_tiles_pmtiles": False,
        "geoarrow_binary": False,
        "geoparquet_duckdb": False,
        "cog_raster": False,
        "zarr_multidim": False,
        "deckgl_layers": False,
        "lidar_point_clouds": False,
        "terrain_3d": True,
        "globe_3d": True,
        "gaussian_splatting": False,
        "drawing_editing": False,
        "spatial_analysis": False,
        "ogc_enterprise": True,
        "time_animation": False,
        "split_swipe": False,
        "layer_control": True,
        "legend_colorbar": True,
        "linked_maps": True,
        "html_export": True,
        "static_image_export": True,
        "project_spec_serde": True,
        "offline_bundle": False,
    },
    "d3geo": {
        "basemaps": False,
        "vector_geojson": True,
        "vector_tiles_pmtiles": False,
        "geoarrow_binary": False,
        "geoparquet_duckdb": False,
        "cog_raster": False,
        "zarr_multidim": False,
        "deckgl_layers": False,
        "lidar_point_clouds": False,
        "terrain_3d": False,
        "globe_3d": True,
        "gaussian_splatting": False,
        "drawing_editing": False,
        "spatial_analysis": False,
        "ogc_enterprise": False,
        "time_animation": False,
        "split_swipe": False,
        "layer_control": True,
        "legend_colorbar": True,
        "linked_maps": False,
        "html_export": True,
        "static_image_export": True,
        "project_spec_serde": True,
        "offline_bundle": True,
    },
    "globegl": {
        "basemaps": False,
        "vector_geojson": True,
        "vector_tiles_pmtiles": False,
        "geoarrow_binary": False,
        "geoparquet_duckdb": False,
        "cog_raster": False,
        "zarr_multidim": False,
        "deckgl_layers": False,
        "lidar_point_clouds": False,
        "terrain_3d": False,
        "globe_3d": True,
        "gaussian_splatting": False,
        "drawing_editing": False,
        "spatial_analysis": False,
        "ogc_enterprise": False,
        "time_animation": False,
        "split_swipe": False,
        "layer_control": True,
        "legend_colorbar": True,
        "linked_maps": False,
        "html_export": True,
        "static_image_export": True,
        "project_spec_serde": True,
        "offline_bundle": True,
    },
    "azuremaps": {
        "basemaps": True,
        "vector_geojson": True,
        "vector_tiles_pmtiles": False,
        "geoarrow_binary": False,
        "geoparquet_duckdb": False,
        "cog_raster": False,
        "zarr_multidim": False,
        "deckgl_layers": False,
        "lidar_point_clouds": False,
        "terrain_3d": False,
        "globe_3d": False,
        "gaussian_splatting": False,
        "drawing_editing": False,
        "spatial_analysis": False,
        "ogc_enterprise": False,
        "time_animation": False,
        "split_swipe": False,
        "layer_control": True,
        "legend_colorbar": True,
        "linked_maps": True,
        "html_export": True,
        "static_image_export": True,
        "project_spec_serde": True,
        "offline_bundle": False,
    },
    "echarts": {
        "basemaps": False,
        "vector_geojson": True,
        "vector_tiles_pmtiles": False,
        "geoarrow_binary": False,
        "geoparquet_duckdb": False,
        "cog_raster": False,
        "zarr_multidim": False,
        "deckgl_layers": False,
        "lidar_point_clouds": False,
        "terrain_3d": False,
        "globe_3d": False,
        "gaussian_splatting": False,
        "drawing_editing": False,
        "spatial_analysis": False,
        "ogc_enterprise": False,
        "time_animation": False,
        "split_swipe": False,
        "layer_control": True,
        "legend_colorbar": True,
        "linked_maps": False,
        "html_export": True,
        "static_image_export": True,
        "project_spec_serde": True,
        "offline_bundle": True,
    },
}


def get_backend_capabilities(backend: str | None = None) -> dict[str, Any]:
    """Return the capability matrix for all backends or a specific backend.

    Args:
        backend: Optional backend name (e.g. ``"maplibre"``, ``"cesium"``).
            When omitted, returns the full matrix mapping backend names to
            capability dicts.

    Returns:
        Dictionary of capabilities.

    Raises:
        ValueError: If ``backend`` is unknown.
    """
    if backend is None:
        return {k: dict(v) for k, v in BACKEND_CAPABILITIES.items()}
    key = backend.lower().strip()
    if key not in BACKEND_CAPABILITIES:
        valid = ", ".join(sorted(BACKEND_CAPABILITIES))
        raise ValueError(f"Unknown backend {backend!r}. Expected one of: {valid}")
    return dict(BACKEND_CAPABILITIES[key])


def recommend_backend(required_features: list[str]) -> list[str]:
    """Return backends that support all requested capability keys.

    Args:
        required_features: Capability names from ``BACKEND_CAPABILITIES``
            (for example ``["cog_raster", "globe_3d"]``).

    Returns:
        List of matching backend names, ordered by total capability richness.
    """
    matches: list[tuple[int, str]] = []
    for name, caps in BACKEND_CAPABILITIES.items():
        if all(caps.get(feat, False) for feat in required_features):
            score = sum(1 for v in caps.values() if v)
            matches.append((score, name))
    matches.sort(key=lambda item: (-item[0], item[1]))
    return [name for _, name in matches]


__all__ = [
    "BACKEND_CAPABILITIES",
    "LayerableMapProtocol",
    "MapProtocol",
    "VectorMapProtocol",
    "get_backend_capabilities",
    "recommend_backend",
]
