"""anymap-ts: Interactive maps with anywidget and TypeScript."""

from anymap_ts._version import __version__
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
from anymap_ts.deckgl import DeckGLMap
from anymap_ts.geolibre import GeoLibreMap
from anymap_ts.handles import LayerHandle
from anymap_ts.keplergl import KeplerGLMap
from anymap_ts.leaflet import LeafletMap
from anymap_ts.linked import GridMap, MapLink, link_maps
from anymap_ts.mapbox import MapboxMap
from anymap_ts.maplibre import MapLibreMap
from anymap_ts.openlayers import OpenLayersMap
from anymap_ts.potree import PotreeViewer
from anymap_ts.protocols import (
    BACKEND_CAPABILITIES,
    MapProtocol,
    get_backend_capabilities,
    recommend_backend,
)
from anymap_ts.solar import (
    estimate_cut_fill_volume,
    measure_3d_distance,
    solar_position,
)

# Default Map class is MapLibreMap
Map = MapLibreMap

__all__ = [
    "__version__",
    "DEFAULT_CDN_BASE_URL",
    "BACKEND_CAPABILITIES",
    "GridMap",
    "LayerHandle",
    "MapLink",
    "MapProtocol",
    "MapWidget",
    "BrushLink",
    "link_brushing",
    "link_maps",
    "solar_position",
    "measure_3d_distance",
    "estimate_cut_fill_volume",
    "set_cdn",
    "is_cdn_enabled",
    "get_cdn_base_url",
    "get_cdn_config",
    "get_backend_capabilities",
    "recommend_backend",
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
]
