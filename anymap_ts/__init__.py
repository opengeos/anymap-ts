"""anymap-ts: Interactive maps with anywidget and TypeScript."""

from anymap_ts._version import __version__
from anymap_ts.ai_control import (
    ACTION_SCHEMAS,
    apply_action,
    describe_state,
    validate_action,
)
from anymap_ts.arcgis import ArcGISMap
from anymap_ts.azuremaps import AzureMapsMap
from anymap_ts.base import MapWidget
from anymap_ts.brushing import BrushLink, link_brushing
from anymap_ts.cdn import (
    DEFAULT_CDN_BASE_URL,
    get_cdn_base_url,
    get_cdn_config,
    is_cdn_enabled,
    set_cdn,
)
from anymap_ts.cesium import CesiumMap
from anymap_ts.d3geo import D3GeoMap
from anymap_ts.deckgl import DeckGLMap
from anymap_ts.echarts import EChartsMap
from anymap_ts.explore import Encoding, Layer, MapSpec, explore
from anymap_ts.export import HeadlessRenderer
from anymap_ts.geoarrow import (
    pack_geoarrow,
    pack_geoarrow_lines,
    pack_geoarrow_points,
    pack_geoarrow_polygons,
)
from anymap_ts.geolibre import GeoLibreMap
from anymap_ts.globegl import GlobeGLMap
from anymap_ts.googlemaps import GoogleMapsMap
from anymap_ts.handles import (
    AnimationHandle,
    GeoPhotoControlHandle,
    LayerHandle,
    VideoLayerHandle,
)
from anymap_ts.keplergl import KeplerGLMap
from anymap_ts.leaflet import LeafletMap
from anymap_ts.linked import GridMap, MapLink, link_maps
from anymap_ts.mapbox import MapboxMap
from anymap_ts.maplibre import MapLibreMap
from anymap_ts.mcp_server import MapMcpServer
from anymap_ts.namespaces import (
    AnimationNamespace,
    ArcGISControlsNamespace,
    AzureControlsNamespace,
    BaseControlsNamespace,
    ControlsNamespace,
    DeckGLControlsNamespace,
    DeckGLNamespace,
    DeckNamespace,
    DrawNamespace,
    EChartsControlsNamespace,
    LeafletControlsNamespace,
    LeafletDrawNamespace,
    LegendControlsNamespace,
    LidarNamespace,
    MapboxControlsNamespace,
    OpenLayersControlsNamespace,
    OpenLayersDrawNamespace,
    SimpleControlsNamespace,
)
from anymap_ts.openlayers import OpenLayersMap
from anymap_ts.options import ControlGridOptions, RasterRenderOptions
from anymap_ts.potree import PotreeViewer
from anymap_ts.print_composer import PrintLayout, compute_scale_bar
from anymap_ts.protocols import (
    BACKEND_CAPABILITIES,
    LayerableMapProtocol,
    MapProtocol,
    VectorMapProtocol,
    get_backend_capabilities,
    recommend_backend,
)
from anymap_ts.raster_math import (
    BAND_MATH_PRESETS,
    compute_band_math,
    compute_hillshade,
    compute_slope,
)
from anymap_ts.rustgis import RustGISMap
from anymap_ts.solar import (
    compute_viewshed,
    estimate_cut_fill_volume,
    measure_3d_distance,
    solar_position,
)
from anymap_ts.stac import search_stac_catalog
from anymap_ts.storymap import StoryChapter, StoryMap
from anymap_ts.streaming import StreamLayerHandle
from anymap_ts.timeline import export_timeline_gif
from anymap_ts.typing import SerializedMapSpec
from anymap_ts.vector_tiles import (
    register_local_vector_layer,
    start_vector_tile_server,
    stop_vector_tile_server,
)

# Default Map class is MapLibreMap
Map = MapLibreMap

__all__ = [
    "__version__",
    "DEFAULT_CDN_BASE_URL",
    "BACKEND_CAPABILITIES",
    "AnimationHandle",
    "AnimationNamespace",
    "ArcGISControlsNamespace",
    "AzureControlsNamespace",
    "BaseControlsNamespace",
    "ControlGridOptions",
    "ControlsNamespace",
    "DeckGLControlsNamespace",
    "DeckGLNamespace",
    "DeckNamespace",
    "DrawNamespace",
    "EChartsControlsNamespace",
    "GeoPhotoControlHandle",
    "GridMap",
    "LayerHandle",
    "LayerableMapProtocol",
    "LeafletControlsNamespace",
    "LeafletDrawNamespace",
    "LegendControlsNamespace",
    "LidarNamespace",
    "MapboxControlsNamespace",
    "OpenLayersControlsNamespace",
    "OpenLayersDrawNamespace",
    "SimpleControlsNamespace",
    "VideoLayerHandle",
    "MapLink",
    "MapProtocol",
    "MapWidget",
    "RasterRenderOptions",
    "SerializedMapSpec",
    "VectorMapProtocol",
    "ACTION_SCHEMAS",
    "BrushLink",
    "Encoding",
    "HeadlessRenderer",
    "Layer",
    "MapMcpServer",
    "MapSpec",
    "PrintLayout",
    "StoryChapter",
    "StoryMap",
    "apply_action",
    "compute_scale_bar",
    "describe_state",
    "explore",
    "export_timeline_gif",
    "link_brushing",
    "validate_action",
    "link_maps",
    "compute_viewshed",
    "solar_position",
    "measure_3d_distance",
    "estimate_cut_fill_volume",
    "set_cdn",
    "is_cdn_enabled",
    "get_cdn_base_url",
    "get_cdn_config",
    "get_backend_capabilities",
    "recommend_backend",
    "BAND_MATH_PRESETS",
    "StreamLayerHandle",
    "compute_band_math",
    "compute_hillshade",
    "compute_slope",
    "search_stac_catalog",
    "pack_geoarrow",
    "pack_geoarrow_points",
    "pack_geoarrow_lines",
    "pack_geoarrow_polygons",
    "register_local_vector_layer",
    "start_vector_tile_server",
    "stop_vector_tile_server",
    "Map",
    "MapLibreMap",
    "MapboxMap",
    "LeafletMap",
    "DeckGLMap",
    "OpenLayersMap",
    "CesiumMap",
    "KeplerGLMap",
    "PotreeViewer",
    "GeoLibreMap",
    "GoogleMapsMap",
    "RustGISMap",
    "ArcGISMap",
    "D3GeoMap",
    "GlobeGLMap",
    "AzureMapsMap",
    "EChartsMap",
]
