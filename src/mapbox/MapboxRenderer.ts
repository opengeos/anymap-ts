/**
 * Mapbox GL JS renderer implementation.
 * Nearly identical to MapLibre since they share the same API.
 */

import type mapboxgl from 'mapbox-gl';
import type { Map as MapboxMap, Marker, Popup } from 'mapbox-gl';
import { loadMapboxGl, type MapboxGl } from './mapboxGlLoader';
import type MapboxDraw from '@mapbox/mapbox-gl-draw';
import type { MapboxOverlay } from '@deck.gl/mapbox';
import type { COGSource } from '../core/cogLayer';
import type { ZarrLayer } from '@carbonplan/zarr-layer';
import { BaseGLRenderer } from '../gl/BaseGLRenderer';
import { defaultOpacityPropertyForLayerType } from '../gl/layerHelpers';
import { loadPMTiles, loadTurfRouteHelpers } from '../gl/lazyPlugins';
import { StateManager } from '../core/StateManager';
import {
  AnymapLayerControl,
  type LayerControlEntry,
  type LayerSymbolKind,
} from '../core/LayerControl';
import { unpackGeoArrow, binaryToGeoJSON } from '../core/geoarrow';
import { queryRemoteGeoParquet, executeDuckDBSpatialSql } from '../core/duckdbGeoParquet';
import { StreamLayerInstance } from '../core/streamLayer';
import { pointInPolygon, type ScreenSelectionGeometry } from '../core/selectionControl';
import { wrapWithContrastStyle } from '../gl/popupHelpers';
import { escapeHtml, sanitizeHtml } from '../utils/html';
import type { MapWidgetModel } from '../types/anywidget';
import type {
  ControlPosition,
  LayerConfig,
  SourceConfig,
} from '../types/mapbox';
import type { Feature, FeatureCollection } from 'geojson';
import type { LidarControl } from 'maplibre-gl-lidar';
import type { LidarControlOptions, LidarColorScheme } from '../types/lidar';
import type {
  PMTilesLayerControl,
  CogLayerControl,
  ZarrLayerControl,
  AddVectorControl,
  Colorbar,
  SearchControl,
  MeasureControl,
  PrintControl,
  ControlGrid,
} from 'maplibre-gl-components';

/**
 * Mapbox GL JS map renderer.
 */
export class MapboxRenderer extends BaseGLRenderer<MapboxMap> {
  private stateManager: StateManager;
  private markersMap: globalThis.Map<string, Marker> = new globalThis.Map();
  private popupsMap: globalThis.Map<string, Popup> = new globalThis.Map();
  private controlsMap: globalThis.Map<string, mapboxgl.IControl> = new globalThis.Map();
  private legendsMap: globalThis.Map<string, HTMLElement> = new globalThis.Map();
  private layerControl: AnymapLayerControl | null = null;
  private layerControlStyleHandler: (() => void) | null = null;
  private layerControlRefreshTimer: number | null = null;
  private layerControlFilter: string[] | undefined = undefined;
  private resizeObserver: ResizeObserver | null = null;
  private resizeDebounceTimer: number | null = null;

  // Deck.gl overlay for COG layers
  protected deckOverlay: MapboxOverlay | null = null;
  private deckOverlayInitPromise: Promise<void> | null = null;
  protected deckLayers: globalThis.Map<string, unknown> = new globalThis.Map();

  // Sentinel layer ID used as ordering anchor for deck.gl layers in interleaved mode.
  private static readonly DECK_SENTINEL_ID = '__deck-overlay-anchor';
  private userOverlayLayerIds: string[] = [];

  // Zarr layers
  protected zarrLayers: globalThis.Map<string, ZarrLayer> = new globalThis.Map();

  // Draw control (Mapbox Draw)
  private mapboxDraw: MapboxDraw | null = null;

  // PMTiles sub-layer tracking for auto-discovery removal
  private pmtilesSubLayers: globalThis.Map<string, string[]> = new globalThis.Map();
  private pmtilesPopupHandlers: globalThis.Map<
    string,
    Array<{ event: string; layer?: string; handler: (...args: unknown[]) => void }>
  > = new globalThis.Map();
  private streamLayers: globalThis.Map<string, StreamLayerInstance> = new globalThis.Map();
  private streamLayerConfigs: globalThis.Map<
    string,
    {
      id: string;
      trailId: string;
      color: string;
      radius: number;
      opacity: number;
      trailLength: number;
      trailColor: string;
      trailWidth: number;
      visible: boolean;
    }
  > = new globalThis.Map();

  // maplibre-gl-components controls
  protected pmtilesLayerControl: PMTilesLayerControl | null = null;
  protected cogLayerUiControl: CogLayerControl | null = null;
  protected zarrLayerUiControl: ZarrLayerControl | null = null;
  protected addVectorControl: AddVectorControl | null = null;
  protected controlGrid: ControlGrid | null = null;

  // Colorbar, Search, Measure, Print controls
  protected colorbarsMap: globalThis.Map<string, Colorbar> = new globalThis.Map();
  protected searchControl: SearchControl | null = null;
  protected measureControl: MeasureControl | null = null;
  protected printControl: PrintControl | null = null;

  // Route animations
  protected animations: globalThis.Map<string, {
    animationId: number;
    marker: Marker;
    isPaused: boolean;
    speed: number;
    startTime: number;
    pausedAt: number;
    duration: number;
    coordinates: [number, number][];
    loop: boolean;
    trailSourceId?: string;
    trailLayerId?: string;
  }> = new globalThis.Map();

  // Feature hover state tracking
  protected hoveredFeatureId: string | number | null = null;
  protected hoveredLayerId: string | null = null;
  protected hoveredSourceId: string | null = null;

  // Marker groups, monotonic fallback ID, async cancellation, popup handlers, style preservation
  private markerGroupsMap: globalThis.Map<string, Marker[]> = new globalThis.Map();
  private fallbackIdCounter: number = 0;
  private asyncOpSeq: number = 0;
  private pendingAsyncOps: globalThis.Map<string, number> = new globalThis.Map();
  private popupLayerHandlers: globalThis.Map<string, {
    click: (e: mapboxgl.MapMouseEvent & { features?: GeoJSON.Feature[] }) => void;
    mouseenter: () => void;
    mouseleave: () => void;
  }> = new globalThis.Map();
  private styleChangeToken: number = 0;
  private currentTerrainConfig: { sourceId: string; exaggeration: number } | null = null;
  private currentFogSpec: mapboxgl.FogSpecification | null = null;
  private currentProjection: string | null = null;

  // Video sources tracking
  protected videoSources: globalThis.Map<string, string> = new globalThis.Map();

  // Split map state
  private splitMapRight: MapboxMap | null = null;
  private splitMapContainer: HTMLDivElement | null = null;
  private splitSlider: HTMLDivElement | null = null;
  private splitActive: boolean = false;

  // Tooltip and coordinates
  private tooltipLayerHandlers: Map<
    string,
    {
      mousemove: (e: mapboxgl.MapMouseEvent & { features?: GeoJSON.Feature[] }) => void;
      mouseleave: () => void;
      popup: Popup;
    }
  > = new Map();
  private coordinatesControl: HTMLDivElement | null = null;
  private coordinatesHandler: ((e: mapboxgl.MapMouseEvent) => void) | null = null;

  // Time slider, opacity slider, style switcher
  private timeSliderContainer: HTMLDivElement | null = null;
  private opacitySliderContainer: Map<string, HTMLDivElement> = new Map();
  private styleSwitcherContainer: HTMLDivElement | null = null;

  // Swipe map
  private swipeContainer: HTMLDivElement | null = null;
  private swipeHandler: (() => void) | null = null;

  // LiDAR control
  protected lidarControl: LidarControl | null = null;
  protected lidarLayers: globalThis.Map<string, string> = new globalThis.Map();

  // Mapbox GL JS namespace, set once it has loaded from the CDN
  private gl!: MapboxGl;
  private destroyed = false;

  constructor(model: MapWidgetModel, el: HTMLElement) {
    super(model, el);
    this.stateManager = new StateManager(model);
    this.registerMethods();
  }

  /**
   * Initialize the Mapbox map.
   */
  async initialize(): Promise<void> {
    try {
      this.gl = await loadMapboxGl();
    } catch (error) {
      if (!this.destroyed) {
        this.el.textContent = `Failed to load Mapbox GL JS: ${(error as Error).message}. Mapbox maps need access to api.mapbox.com.`;
      }
      throw error;
    }
    // The widget may have been removed while the library was loading
    if (this.destroyed) return;

    // Set Mapbox access token
    const accessToken = this.model.get('access_token') as string;
    if (accessToken) {
      this.gl.accessToken = accessToken;
    }

    // Create container
    this.createMapContainer();

    // Create map
    this.map = this.createMap();

    // Set up listeners
    this.setupModelListeners();
    this.setupMapEvents();

    // Set up resize observer
    this.setupResizeObserver();

    // Process any JS calls that were made before listeners were set up
    this.processJsCalls();

    // Wait for map to load
    await new Promise<void>((resolve) => {
      this.map!.on('load', () => {
        this.isMapReady = true;
        this.restoreState();
        const initProjection = this.model.get('projection') as string;
        if (initProjection && initProjection !== 'mercator') {
          try {
            this.map!.setProjection({ type: initProjection } as unknown as mapboxgl.ProjectionSpecification);
          } catch {
            // Ignore projection errors
          }
        }
        this.processPendingCalls();
        setTimeout(() => {
          if (this.map) {
            this.map.resize();
          }
        }, 100);
        resolve();
      });
    });
  }

  /**
   * Set up resize observer.
   */
  private setupResizeObserver(): void {
    if (!this.mapContainer || !this.map) return;

    this.resizeObserver = new ResizeObserver(() => {
      if (this.map) {
        // Debounce resize to prevent flickering during window resize
        if (this.resizeDebounceTimer !== null) {
          window.clearTimeout(this.resizeDebounceTimer);
        }
        this.resizeDebounceTimer = window.setTimeout(() => {
          if (this.map) {
            this.map.resize();
          }
          this.resizeDebounceTimer = null;
        }, 100);
      }
    });

    this.resizeObserver.observe(this.mapContainer);
    this.resizeObserver.observe(this.el);
  }

  /**
   * Create the Mapbox map instance.
   */
  protected createMap(): MapboxMap {
    const style = this.model.get('style');
    const center = this.model.get('center');
    const zoom = this.model.get('zoom');
    const bearing = this.model.get('bearing') || 0;
    const pitch = this.model.get('pitch') || 0;
    const maxPitchValue = this.model.get('max_pitch');
    const maxPitch = typeof maxPitchValue === 'number' ? maxPitchValue : 85;

    return new this.gl.Map({
      container: this.mapContainer!,
      style: typeof style === 'string' ? style : (style as mapboxgl.StyleSpecification),
      center: center as [number, number],
      zoom,
      bearing,
      pitch,
      maxPitch,
      attributionControl: false,
    });
  }

  /**
   * Set up map event listeners.
   */
  private setupMapEvents(): void {
    if (!this.map) return;

    // Click event
    this.map.on('click', (e) => {
      this.model.set('clicked', {
        lng: e.lngLat.lng,
        lat: e.lngLat.lat,
        point: [e.point.x, e.point.y],
      });
      this.sendEvent('click', {
        lngLat: [e.lngLat.lng, e.lngLat.lat],
        point: [e.point.x, e.point.y],
      });
      this.model.save_changes();
    });

    // Move end event
    this.map.on('moveend', () => {
      const state = this.syncGLCameraToModel();
      if (state?.bounds) {
        this.sendEvent('moveend', {
          center: state.center,
          zoom: state.zoom,
          bounds: state.bounds,
        });
      }
    });

    // Zoom end event
    this.map.on('zoomend', () => {
      if (!this.map) return;
      this.sendEvent('zoomend', { zoom: this.map.getZoom() });
    });
  }

  /**
   * Register all method handlers.
   */
  private registerMethods(): void {
    // Map navigation
    this.registerMethod('setCenter', this.handleSetCenter.bind(this));
    this.registerMethod('setZoom', this.handleSetZoom.bind(this));
    this.registerMethod('flyTo', this.handleFlyTo.bind(this));
    this.registerMethod('fitBounds', this.handleFitBounds.bind(this));

    // Sources
    this.registerMethod('addSource', this.handleAddSource.bind(this));
    this.registerMethod('removeSource', this.handleRemoveSource.bind(this));

    // Layers
    this.registerMethod('addLayer', this.handleAddLayer.bind(this));
    this.registerMethod('removeLayer', this.handleRemoveLayer.bind(this));
    this.registerMethod('setVisibility', this.handleSetVisibility.bind(this));
    this.registerMethod('setOpacity', this.handleSetOpacity.bind(this));
    this.registerMethod('setPaintProperty', this.handleSetPaintProperty.bind(this));
    this.registerMethod('setLayoutProperty', this.handleSetLayoutProperty.bind(this));

    // Basemaps
    this.registerMethod('addBasemap', this.handleAddBasemap.bind(this));

    // Vector data
    this.registerMethod('addGeoJSON', this.handleAddGeoJSON.bind(this));
    this.registerMethod('addGeoArrowLayer', this.handleAddGeoArrowLayer.bind(this));
    this.registerMethod('removeGeoArrowLayer', this.handleRemoveLayer.bind(this));
    this.registerMethod('addGeoParquetLayer', this.handleAddGeoParquetLayer.bind(this));
    this.registerMethod('removeGeoParquetLayer', this.handleRemoveLayer.bind(this));
    this.registerMethod('querySql', this.handleQuerySql.bind(this));
    this.registerMethod('addStreamLayer', this.handleAddStreamLayer.bind(this));
    this.registerMethod('pushStreamFeatures', this.handlePushStreamFeatures.bind(this));
    this.registerMethod('clearStreamLayer', this.handleClearStreamLayer.bind(this));
    this.registerMethod('removeStreamLayer', this.handleRemoveStreamLayer.bind(this));

    // Raster data
    this.registerMethod('addTileLayer', this.handleAddTileLayer.bind(this));
    this.registerMethod('addImageLayer', this.handleAddImageLayer.bind(this));

    // Controls
    this.registerMethod('addControl', this.handleAddControl.bind(this));
    this.registerMethod('removeControl', this.handleRemoveControl.bind(this));
    this.registerMethod('addLayerControl', this.handleAddLayerControl.bind(this));
    this.registerMethod('removeLayerControl', this.handleRemoveLayerControl.bind(this));

    // Draw control
    this.registerMethod('addDrawControl', this.handleAddDrawControl.bind(this));
    this.registerMethod('getDrawData', this.handleGetDrawData.bind(this));
    this.registerMethod('loadDrawData', this.handleLoadDrawData.bind(this));
    this.registerMethod('clearDrawData', this.handleClearDrawData.bind(this));

    // Markers and popups
    this.registerMethod('addMarker', this.handleAddMarker.bind(this));
    this.registerMethod('addMarkers', this.handleAddMarkers.bind(this));
    this.registerMethod('removeMarker', this.handleRemoveMarker.bind(this));
    this.registerMethod('addPopup', this.handleAddPopup.bind(this));
    this.registerMethod('removePopup', this.handleRemovePopup.bind(this));

    // Legend
    this.registerMethod('addLegend', this.handleAddLegend.bind(this));
    this.registerMethod('removeLegend', this.handleRemoveLegend.bind(this));
    this.registerMethod('updateLegend', this.handleUpdateLegend.bind(this));

    // Terrain (Mapbox-specific)
    this.registerMethod('addTerrain', this.handleAddTerrain.bind(this));
    this.registerMethod('removeTerrain', this.handleRemoveTerrain.bind(this));

    // Layer management
    this.registerMethod('moveLayer', this.handleMoveLayer.bind(this));

    // COG layers (deck.gl)
    this.registerMethod('addCOGLayer', this.handleAddCOGLayer.bind(this));
    this.registerMethod('removeCOGLayer', this.handleRemoveCOGLayer.bind(this));

    // Zarr layers
    this.registerMethod('addZarrLayer', this.handleAddZarrLayer.bind(this));
    this.registerMethod('removeZarrLayer', this.handleRemoveZarrLayer.bind(this));
    this.registerMethod('updateZarrLayer', this.handleUpdateZarrLayer.bind(this));

    // Arc layers (deck.gl)
    this.registerMethod('addArcLayer', this.handleAddArcLayer.bind(this));
    this.registerMethod('removeArcLayer', this.handleRemoveArcLayer.bind(this));

    // PointCloud layers (deck.gl)
    this.registerMethod('addPointCloudLayer', this.handleAddPointCloudLayer.bind(this));
    this.registerMethod('removePointCloudLayer', this.handleRemovePointCloudLayer.bind(this));

    // Additional deck.gl layers
    this.registerMethod('addScatterplotLayer', this.handleAddScatterplotLayer.bind(this));
    this.registerMethod('addPathLayer', this.handleAddPathLayer.bind(this));
    this.registerMethod('addPolygonLayer', this.handleAddPolygonLayer.bind(this));
    this.registerMethod('addHexagonLayer', this.handleAddHexagonLayer.bind(this));
    this.registerMethod('addHeatmapLayer', this.handleAddHeatmapLayer.bind(this));
    this.registerMethod('addGridLayer', this.handleAddGridLayer.bind(this));
    this.registerMethod('addIconLayer', this.handleAddIconLayer.bind(this));
    this.registerMethod('addTextLayer', this.handleAddTextLayer.bind(this));
    this.registerMethod('addGeoJsonLayer', this.handleAddGeoJsonLayer.bind(this));
    this.registerMethod('addContourLayer', this.handleAddContourLayer.bind(this));
    this.registerMethod('addScreenGridLayer', this.handleAddScreenGridLayer.bind(this));
    this.registerMethod('addTripsLayer', this.handleAddTripsLayer.bind(this));
    this.registerMethod('addLineLayer', this.handleAddLineLayer.bind(this));
    this.registerMethod('addDeckGLLayer', this.handleAddDeckGLLayer.bind(this));
    this.registerMethod('removeDeckLayer', this.handleRemoveDeckLayer.bind(this));
    this.registerMethod('setDeckLayerVisibility', this.handleSetDeckLayerVisibility.bind(this));
    this.registerMethod('addBitmapLayer', this.handleAddBitmapLayer.bind(this));
    this.registerMethod('addColumnLayer', this.handleAddColumnLayer.bind(this));
    this.registerMethod('addGridCellLayer', this.handleAddGridCellLayer.bind(this));
    this.registerMethod('addSolidPolygonLayer', this.handleAddSolidPolygonLayer.bind(this));

    // Native Mapbox features
    this.registerMethod('setProjection', this.handleSetProjection.bind(this));
    this.registerMethod('updateGeoJSONSource', this.handleUpdateGeoJSONSource.bind(this));
    this.registerMethod('addMapImage', this.handleAddMapImage.bind(this));
    this.registerMethod('addTooltip', this.handleAddTooltip.bind(this));
    this.registerMethod('removeTooltip', this.handleRemoveTooltip.bind(this));
    this.registerMethod('addCoordinatesControl', this.handleAddCoordinatesControl.bind(this));
    this.registerMethod('removeCoordinatesControl', this.handleRemoveCoordinatesControl.bind(this));
    this.registerMethod('addTimeSlider', this.handleAddTimeSlider.bind(this));
    this.registerMethod('removeTimeSlider', this.handleRemoveTimeSlider.bind(this));
    this.registerMethod('addSwipeMap', this.handleAddSwipeMap.bind(this));
    this.registerMethod('removeSwipeMap', this.handleRemoveSwipeMap.bind(this));
    this.registerMethod('addOpacitySlider', this.handleAddOpacitySlider.bind(this));
    this.registerMethod('removeOpacitySlider', this.handleRemoveOpacitySlider.bind(this));
    this.registerMethod('addStyleSwitcher', this.handleAddStyleSwitcher.bind(this));
    this.registerMethod('removeStyleSwitcher', this.handleRemoveStyleSwitcher.bind(this));
    this.registerMethod('getVisibleFeatures', this.handleGetVisibleFeatures.bind(this));
    this.registerMethod('getLayerData', this.handleGetLayerData.bind(this));

    // LiDAR layers (maplibre-gl-lidar)
    this.registerMethod('addLidarControl', this.handleAddLidarControl.bind(this));
    this.registerMethod('addLidarLayer', this.handleAddLidarLayer.bind(this));
    this.registerMethod('removeLidarLayer', this.handleRemoveLidarLayer.bind(this));
    this.registerMethod('setLidarColorScheme', this.handleSetLidarColorScheme.bind(this));
    this.registerMethod('setLidarPointSize', this.handleSetLidarPointSize.bind(this));
    this.registerMethod('setLidarOpacity', this.handleSetLidarOpacity.bind(this));

    // PMTiles
    this.registerMethod('addPMTilesLayer', (args, kwargs) => {
      this.runDetached('addPMTilesLayer', this.handleAddPMTilesLayer(args, kwargs));
    });
    this.registerMethod('removePMTilesLayer', this.handleRemovePMTilesLayer.bind(this));
    this.registerMethod('addPMTilesControl', this.handleAddPMTilesControl.bind(this));
    this.registerMethod('addCogControl', this.handleAddCogControl.bind(this));
    this.registerMethod('addZarrControl', this.handleAddZarrControl.bind(this));
    this.registerMethod('addVectorControl', this.handleAddVectorControl.bind(this));
    this.registerMethod('addControlGrid', this.handleAddControlGrid.bind(this));

    // Clustering, Choropleth, 3D Buildings
    this.registerMethod('addClusterLayer', this.handleAddClusterLayer.bind(this));
    this.registerMethod('removeClusterLayer', this.handleRemoveClusterLayer.bind(this));
    this.registerMethod('addChoropleth', this.handleAddChoropleth.bind(this));
    this.registerMethod('add3DBuildings', this.handleAdd3DBuildings.bind(this));

    // Route Animation
    this.registerMethod('animateAlongRoute', this.handleAnimateAlongRoute.bind(this));
    this.registerMethod('stopAnimation', this.handleStopAnimation.bind(this));
    this.registerMethod('pauseAnimation', this.handlePauseAnimation.bind(this));
    this.registerMethod('resumeAnimation', this.handleResumeAnimation.bind(this));
    this.registerMethod('setAnimationSpeed', this.handleSetAnimationSpeed.bind(this));

    // Feature Hover
    this.registerMethod('addHoverEffect', this.handleAddHoverEffect.bind(this));

    // Fog (Mapbox uses setFog, not setSky)
    this.registerMethod('setFog', this.handleSetFog.bind(this));
    this.registerMethod('removeFog', this.handleRemoveFog.bind(this));

    // Feature Query/Filter
    this.registerMethod('setFilter', this.handleSetFilter.bind(this));
    this.registerMethod('queryRenderedFeatures', this.handleQueryRenderedFeatures.bind(this));
    this.registerMethod('querySourceFeatures', this.handleQuerySourceFeatures.bind(this));

    // Video Layer
    this.registerMethod('addVideoLayer', this.handleAddVideoLayer.bind(this));
    this.registerMethod('removeVideoLayer', this.handleRemoveVideoLayer.bind(this));
    this.registerMethod('playVideo', this.handlePlayVideo.bind(this));
    this.registerMethod('pauseVideo', this.handlePauseVideo.bind(this));
    this.registerMethod('seekVideo', this.handleSeekVideo.bind(this));

    // Split Map
    this.registerMethod('addSplitMap', this.handleAddSplitMap.bind(this));
    this.registerMethod('removeSplitMap', this.handleRemoveSplitMap.bind(this));

    // Colorbar, Search, Measure, Print
    this.registerMethod('addColorbar', this.handleAddColorbar.bind(this));
    this.registerMethod('removeColorbar', this.handleRemoveColorbar.bind(this));
    this.registerMethod('updateColorbar', this.handleUpdateColorbar.bind(this));
    this.registerMethod('addSearchControl', this.handleAddSearchControl.bind(this));
    this.registerMethod('removeSearchControl', this.handleRemoveSearchControl.bind(this));
    this.registerMethod('addMeasureControl', this.handleAddMeasureControl.bind(this));
    this.registerMethod('removeMeasureControl', this.handleRemoveMeasureControl.bind(this));
    this.registerMethod('addPrintControl', this.handleAddPrintControl.bind(this));
    this.registerMethod('removePrintControl', this.handleRemovePrintControl.bind(this));

    // FlatGeobuf
    this.registerMethod('addFlatGeobuf', (args, kwargs) => {
      this.runDetached('addFlatGeobuf', this.handleAddFlatGeobuf(args, kwargs));
    });
    this.registerMethod('removeFlatGeobuf', this.handleRemoveFlatGeobuf.bind(this));

    // Async RPC handlers
    this.registerRpc('rpcQueryRenderedFeatures', (_args, kwargs) => {
      if (!this.map) return [];
      const geometry = kwargs.geometry as
        | mapboxgl.PointLike
        | [mapboxgl.PointLike, mapboxgl.PointLike]
        | undefined;
      const options: { layers?: string[]; filter?: mapboxgl.FilterSpecification } = {};
      if (Array.isArray(kwargs.layers)) options.layers = kwargs.layers as string[];
      if (kwargs.filter) {
        options.filter = kwargs.filter as mapboxgl.FilterSpecification;
      }
      const canvas = this.map.getCanvas();
      const bbox: [mapboxgl.PointLike, mapboxgl.PointLike] = canvas
        ? [[0, 0], [canvas.width, canvas.height]]
        : [[0, 0], [256, 256]];
      const features = geometry
        ? this.map.queryRenderedFeatures(geometry, options)
        : this.map.queryRenderedFeatures(bbox, options);
      return features.map((f) => ({
        type: 'Feature',
        geometry: f.geometry,
        properties: f.properties,
        id: f.id,
      }));
    });

    this.registerRpc('rpcQuerySourceFeatures', (_args, kwargs) => {
      if (!this.map) return [];
      const sourceId = kwargs.sourceId as string;
      if (!sourceId) return [];
      type QuerySourceOptions = NonNullable<
        Parameters<mapboxgl.Map['querySourceFeatures']>[1]
      >;
      const options: QuerySourceOptions = {};
      if (typeof kwargs.sourceLayer === 'string' && kwargs.sourceLayer) {
        options.sourceLayer = kwargs.sourceLayer;
      }
      if (kwargs.filter) {
        options.filter = kwargs.filter as QuerySourceOptions['filter'];
      }
      const resolvedSourceId = this.resolveSourceId(sourceId);
      if (!resolvedSourceId) return [];
      let features: GeoJSON.Feature[] = [];
      try {
        features = this.map.querySourceFeatures(resolvedSourceId, options);
      } catch {
        features = [];
      }
      return features.map((f) => ({
        type: 'Feature',
        geometry: f.geometry,
        properties: f.properties,
        id: f.id,
      }));
    });

    this.registerRpc('rpcGetDrawData', () => {
      if (this.mapboxDraw) {
        const data = this.mapboxDraw.getAll();
        this.model.set('_draw_data', data);
        this.model.save_changes();
        return data;
      }
      return this.model.get('_draw_data') || { type: 'FeatureCollection', features: [] };
    });

    this.registerRpc('rpcGetVisibleFeatures', (_args, kwargs) => {
      const layers = kwargs.layers as string[] | undefined;
      return this.getVisibleFeaturesCollection(layers);
    });

    this.registerRpc('rpcGetLayerData', (_args, kwargs) => {
      const sourceId = (kwargs.sourceId ?? kwargs.layerId) as string;
      if (!sourceId) {
        return { type: 'FeatureCollection', features: [] };
      }
      return this.getLayerDataCollection(sourceId);
    });
  }

  private resolveSourceId(sourceOrLayerId: string): string | null {
    if (!this.map || !sourceOrLayerId) return null;
    if (this.map.getSource(sourceOrLayerId)) {
      return sourceOrLayerId;
    }
    const layer = this.map.getLayer(sourceOrLayerId) as { source?: string } | undefined;
    if (layer?.source && this.map.getSource(layer.source)) {
      return layer.source;
    }
    const suffixed = `${sourceOrLayerId}-source`;
    if (this.map.getSource(suffixed)) {
      return suffixed;
    }
    return null;
  }

  private resolveBeforeId(beforeId: unknown): string | undefined {
    if (typeof beforeId === 'string' && beforeId) {
      if (this.map?.getLayer(beforeId)) {
        return beforeId;
      }
      console.warn(
        `Layer '${beforeId}' does not exist on the map; appending layer on top.`
      );
    }
    return undefined;
  }

  // -------------------------------------------------------------------------
  // Map navigation handlers
  // -------------------------------------------------------------------------

  private handleSetCenter(args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [lng, lat] = args as [number, number];
    this.map.setCenter([lng, lat]);
  }

  private handleSetZoom(args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [zoom] = args as [number];
    this.map.setZoom(zoom);
  }

  private handleFlyTo(args: unknown[], kwargs: Record<string, unknown>): void {
    this.applyGLFlyTo(args, {
      ...kwargs,
      duration: (kwargs.duration as number | null | undefined) ?? 2000,
    });
  }

  private handleFitBounds(args: unknown[], kwargs: Record<string, unknown>): void {
    this.applyGLFitBounds(args, {
      ...kwargs,
      duration: (kwargs.duration as number | null | undefined) ?? 1000,
    });
  }

  // -------------------------------------------------------------------------
  // Source handlers
  // -------------------------------------------------------------------------

  private handleAddSource(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [sourceId] = args as [string];

    if (this.map.getSource(sourceId)) {
      console.warn(`Source ${sourceId} already exists`);
      return;
    }

    this.map.addSource(sourceId, kwargs as unknown as mapboxgl.AnySourceData);
    this.stateManager.addSource(sourceId, kwargs as any);
  }

  private handleRemoveSource(args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [sourceId] = args as [string];

    if (!this.map.getSource(sourceId)) {
      return;
    }

    this.map.removeSource(sourceId);
    this.stateManager.removeSource(sourceId);
  }

  // -------------------------------------------------------------------------
  // Layer handlers
  // -------------------------------------------------------------------------

  private handleAddLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const config = kwargs as any;

    if (this.map.getLayer(config.id)) {
      console.warn(`Layer ${config.id} already exists`);
      return;
    }

    // Skip if the referenced source doesn't exist yet (it will be created
    // when the original addGeoJSON / addFlatGeobuf call is replayed)
    const sourceId = config.source as string | undefined;
    if (sourceId && typeof sourceId === 'string' && !this.map.getSource(sourceId)) {
      return;
    }

    const beforeId = kwargs.beforeId as string | undefined;
    const layerSpec = this.sanitizeStyleLayerSpec(kwargs);
    this.map.addLayer(layerSpec as unknown as mapboxgl.AnyLayer, beforeId);
    const stateSpec =
      typeof kwargs.opacity === 'number'
        ? { ...layerSpec, opacity: kwargs.opacity }
        : layerSpec;
    this.stateManager.addLayer(config.id, stateSpec as unknown as LayerConfig);
  }

  private beginAsyncLayerOp(id: string): number {
    const token = ++this.asyncOpSeq;
    this.pendingAsyncOps.set(id, token);
    return token;
  }

  private isAsyncLayerOpActive(id: string, token: number): boolean {
    return !this.destroyed && this.map !== null && this.pendingAsyncOps.get(id) === token;
  }

  private cancelAsyncLayerOp(id: string): void {
    this.pendingAsyncOps.delete(id);
  }

  private removeLayerPopupHandlers(layerId: string): void {
    const existing = this.popupLayerHandlers.get(layerId);
    if (existing && this.map) {
      this.map.off('click', layerId, existing.click);
      this.map.off('mouseenter', layerId, existing.mouseenter);
      this.map.off('mouseleave', layerId, existing.mouseleave);
    }
    this.popupLayerHandlers.delete(layerId);
  }

  private removeSourceIfUnused(sourceId: string | undefined): void {
    if (!this.map || !sourceId) return;
    if (!this.map.getSource(sourceId)) return;
    const styleLayers = this.map.getStyle()?.layers || [];
    const stillUsed = styleLayers.some(
      (l) => (l as { source?: string }).source === sourceId,
    );
    if (!stillUsed && this.stateManager.getSource(sourceId)) {
      this.map.removeSource(sourceId);
      this.stateManager.removeSource(sourceId);
    }
  }

  private handleRemoveLayer(args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [layerId] = args as [string];

    this.cancelAsyncLayerOp(layerId);
    this.removeLayerPopupHandlers(layerId);

    if (this.streamLayers.has(layerId)) {
      this.handleRemoveStreamLayer([], { id: layerId });
      return;
    }

    if (this.deckLayers.has(layerId)) {
      this.deckLayers.delete(layerId);
      this.updateDeckOverlay();
      this.stateManager.removeLayer(layerId);
      this.refreshLayerControl();
      return;
    }

    const layer = this.map.getLayer(layerId);
    if (!layer) {
      return;
    }

    const sourceId = (layer as { source?: string }).source;
    this.map.removeLayer(layerId);
    this.stateManager.removeLayer(layerId);

    if (this.zarrLayers.has(layerId)) {
      this.zarrLayers.delete(layerId);
    }
    const overlayIdx = this.userOverlayLayerIds.indexOf(layerId);
    if (overlayIdx >= 0) {
      this.userOverlayLayerIds.splice(overlayIdx, 1);
    }

    this.removeSourceIfUnused(sourceId);
    this.refreshLayerControl();
  }

  private handleSetVisibility(args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [layerId, visible] = args as [string, boolean];

    if (this.deckLayers.has(layerId)) {
      const deckLayer = this.deckLayers.get(layerId) as { clone?: (props: Record<string, unknown>) => unknown } | undefined;
      if (deckLayer && typeof deckLayer.clone === 'function') {
        this.deckLayers.set(layerId, deckLayer.clone({ visible }));
        this.updateDeckOverlay();
        this.map.triggerRepaint();
      }
      this.stateManager.setLayerVisibility(layerId, visible);
      this.refreshLayerControl();
      return;
    }

    if (this.applyGLSetVisibility(layerId, visible)) {
      this.stateManager.setLayerVisibility(layerId, visible);
    }
    const streamCfg = this.streamLayerConfigs.get(layerId);
    if (streamCfg) {
      streamCfg.visible = visible;
      if (streamCfg.trailLength > 1 && this.map.getLayer(streamCfg.trailId)) {
        this.applyGLSetVisibility(streamCfg.trailId, visible);
      }
    }
    this.refreshLayerControl();
  }

  private handleSetOpacity(args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [layerId, opacity] = args as [string, number];

    if (this.deckLayers.has(layerId)) {
      const deckLayer = this.deckLayers.get(layerId) as { clone?: (props: Record<string, unknown>) => unknown } | undefined;
      if (deckLayer && typeof deckLayer.clone === 'function') {
        this.deckLayers.set(layerId, deckLayer.clone({ opacity }));
        this.updateDeckOverlay();
        this.map.triggerRepaint();
      }
      this.stateManager.setLayerOpacity(layerId, opacity);
      this.refreshLayerControl();
      return;
    }

    const zarrLayer = this.zarrLayers.get(layerId) as { setOpacity?: (o: number) => void } | undefined;
    if (zarrLayer && typeof zarrLayer.setOpacity === 'function') {
      zarrLayer.setOpacity(opacity);
      this.map.triggerRepaint();
      this.stateManager.setLayerOpacity(layerId, opacity);
      this.refreshLayerControl();
      return;
    }

    if (this.applyGLSetOpacity(layerId, opacity)) {
      this.stateManager.setLayerOpacity(layerId, opacity);
    } else if (this.map.getLayer(layerId)) {
      this.stateManager.setLayerOpacity(layerId, opacity);
    }
    this.refreshLayerControl();
  }

  private getOpacityProperty(layerType: string): string | null {
    return defaultOpacityPropertyForLayerType(layerType);
  }

  private handleSetPaintProperty(args: unknown[], _kwargs: Record<string, unknown>): void {
    const [layerId, property, value] = args as [string, string, unknown];
    this.applyGLPaintProperty(layerId, property, value);
  }

  private handleSetLayoutProperty(args: unknown[], _kwargs: Record<string, unknown>): void {
    const [layerId, property, value] = args as [string, string, unknown];
    this.applyGLLayoutProperty(layerId, property, value);
  }

  // -------------------------------------------------------------------------
  // Basemap handlers
  // -------------------------------------------------------------------------

  private handleAddBasemap(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [url] = args as [string];
    const name = (kwargs.name as string) || 'basemap';
    const attribution = (kwargs.attribution as string) || '';

    const sourceId = `basemap-${name}`;
    const layerId = `basemap-${name}`;

    const basemapSourceConfig = {
      type: 'raster' as const,
      tiles: [url],
      tileSize: 256,
      attribution,
    };
    if (!this.map.getSource(sourceId)) {
      this.map.addSource(sourceId, basemapSourceConfig);
      this.stateManager.addSource(sourceId, basemapSourceConfig as unknown as SourceConfig);
    }

    if (!this.map.getLayer(layerId)) {
      // Insert basemap above background layers but below the deck sentinel
      // and user overlay layers.
      let effectiveBeforeId: string | undefined;
      const sentinel = MapboxRenderer.DECK_SENTINEL_ID;
      if (this.map.getLayer(sentinel)) {
        const styleLayers = this.map.getStyle()?.layers || [];
        const sentinelIdx = styleLayers.findIndex((l: { id: string }) => l.id === sentinel);
        let insertIdx = sentinelIdx;
        for (let i = sentinelIdx - 1; i >= 0; i--) {
          if ((styleLayers[i] as { id: string }).id.startsWith('@@deck.gl')) {
            insertIdx = i;
          } else {
            break;
          }
        }
        effectiveBeforeId = (styleLayers[insertIdx] as { id: string })?.id;
      }

      const basemapLayerConfig = {
        id: layerId,
        type: 'raster' as const,
        source: sourceId,
      };
      this.map.addLayer(basemapLayerConfig, effectiveBeforeId);
      this.stateManager.addLayer(layerId, basemapLayerConfig as unknown as LayerConfig);
    }
  }

  // -------------------------------------------------------------------------
  // Vector data handlers
  // -------------------------------------------------------------------------

  private handleAddGeoJSON(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;

    const geojson = kwargs.data as FeatureCollection | Feature;
    const name = kwargs.name as string;
    const layerType = kwargs.layerType as string;
    const paint = kwargs.paint as Record<string, unknown> | undefined;
    const fitBounds = kwargs.fitBounds !== false;

    const sourceId = `${name}-source`;
    const layerId = name;

    const geojsonSourceConfig = {
      type: 'geojson' as const,
      data: geojson as GeoJSON.GeoJSON,
    };
    const existingSource = this.map.getSource(sourceId) as mapboxgl.GeoJSONSource | undefined;
    if (existingSource && typeof existingSource.setData === 'function') {
      existingSource.setData(geojson as GeoJSON.GeoJSON);
      this.stateManager.addSource(sourceId, geojsonSourceConfig as unknown as SourceConfig);
    } else if (!existingSource) {
      this.map.addSource(sourceId, geojsonSourceConfig);
      this.stateManager.addSource(sourceId, geojsonSourceConfig as unknown as SourceConfig);
    }

    let type = layerType;
    if (!type && geojson.type === 'FeatureCollection' && geojson.features.length > 0) {
      const geometry = geojson.features[0].geometry;
      type = this.inferLayerType(geometry.type);
    } else if (!type && geojson.type === 'Feature') {
      type = this.inferLayerType(geojson.geometry.type);
    }
    type = type || 'circle';

    const defaultPaint = this.getDefaultPaint(type);
    const layerPaint = paint || defaultPaint;

    if (this.map.getLayer(layerId)) {
      this.map.removeLayer(layerId);
      const idx = this.userOverlayLayerIds.indexOf(layerId);
      if (idx >= 0) this.userOverlayLayerIds.splice(idx, 1);
    }
    const geojsonLayerConfig = {
      id: layerId,
      type: type as any,
      source: sourceId,
      paint: layerPaint,
    };
    const beforeId = this.resolveBeforeId(kwargs.beforeId);
    this.map.addLayer(geojsonLayerConfig, beforeId);
    this.stateManager.addLayer(layerId, geojsonLayerConfig as unknown as LayerConfig, beforeId);
    this.userOverlayLayerIds.push(layerId);

    if (fitBounds && kwargs.bounds) {
      const bounds = kwargs.bounds as [number, number, number, number];
      this.map.fitBounds(
        [
          [bounds[0], bounds[1]],
          [bounds[2], bounds[3]],
        ],
        { padding: 50 }
      );
    }
  }

  private inferLayerType(geometryType: string): string {
    switch (geometryType) {
      case 'Point':
      case 'MultiPoint':
        return 'circle';
      case 'LineString':
      case 'MultiLineString':
        return 'line';
      case 'Polygon':
      case 'MultiPolygon':
        return 'fill';
      default:
        return 'circle';
    }
  }

  private getDefaultPaint(layerType: string): Record<string, unknown> {
    const defaults: Record<string, Record<string, unknown>> = {
      circle: {
        'circle-radius': 5,
        'circle-color': '#3388ff',
        'circle-opacity': 0.8,
        'circle-stroke-width': 1,
        'circle-stroke-color': '#ffffff',
      },
      line: {
        'line-color': '#3388ff',
        'line-width': 2,
        'line-opacity': 0.8,
      },
      fill: {
        'fill-color': '#3388ff',
        'fill-opacity': 0.5,
        'fill-outline-color': '#0000ff',
      },
      raster: {
        'raster-opacity': 1,
      },
    };
    return defaults[layerType] || {};
  }

  // -------------------------------------------------------------------------
  // Raster data handlers
  // -------------------------------------------------------------------------

  private handleAddTileLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [url] = args as [string];
    const name = (kwargs.name as string) || `tiles-${Date.now()}`;
    const attribution = (kwargs.attribution as string) || '';
    const minZoom = (kwargs.minZoom as number) || 0;
    const maxZoom = (kwargs.maxZoom as number) || 22;

    const sourceId = `${name}-source`;
    const layerId = name;

    const tileSourceConfig = {
      type: 'raster' as const,
      tiles: [url],
      tileSize: 256,
      attribution,
      minzoom: minZoom,
      maxzoom: maxZoom,
    };
    if (!this.map.getSource(sourceId)) {
      this.map.addSource(sourceId, tileSourceConfig);
      this.stateManager.addSource(sourceId, tileSourceConfig as unknown as SourceConfig);
    }

    if (!this.map.getLayer(layerId)) {
      const rawOpacity = kwargs.opacity;
      const opacity =
        typeof rawOpacity === 'number' &&
        Number.isFinite(rawOpacity) &&
        rawOpacity >= 0 &&
        rawOpacity <= 1
          ? rawOpacity
          : undefined;
      const tileLayerConfig = {
        id: layerId,
        type: 'raster' as const,
        source: sourceId,
        minzoom: minZoom,
        maxzoom: maxZoom,
        ...(opacity !== undefined ? { paint: { 'raster-opacity': opacity } } : {}),
      };
      const beforeId = this.resolveBeforeId(kwargs.beforeId);
      this.map.addLayer(tileLayerConfig, beforeId);
      this.stateManager.addLayer(layerId, tileLayerConfig as unknown as LayerConfig, beforeId);
    }
  }

  private handleAddImageLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const id = (kwargs.id as string) || `image-${++this.fallbackIdCounter}`;
    const url = kwargs.url as string;
    const coordinates = kwargs.coordinates as number[][];
    const opacity = (kwargs.opacity as number) ?? 1.0;

    if (!url || !coordinates || coordinates.length !== 4) {
      console.error('addImageLayer requires url and 4 corner coordinates');
      return;
    }

    const sourceId = `${id}-source`;

    const imageSourceConfig = {
      type: 'image' as const,
      url,
      coordinates: coordinates as [[number, number], [number, number], [number, number], [number, number]],
    };
    if (!this.map.getSource(sourceId)) {
      this.map.addSource(sourceId, imageSourceConfig);
      this.stateManager.addSource(sourceId, imageSourceConfig as unknown as SourceConfig);
    }

    if (!this.map.getLayer(id)) {
      const imageLayerConfig = {
        id,
        type: 'raster' as const,
        source: sourceId,
        paint: { 'raster-opacity': opacity },
      };
      const beforeId = this.resolveBeforeId(kwargs.beforeId);
      this.map.addLayer(imageLayerConfig, beforeId);
      this.stateManager.addLayer(id, imageLayerConfig as unknown as LayerConfig, beforeId);
    }
  }

  // -------------------------------------------------------------------------
  // Control handlers
  // -------------------------------------------------------------------------

  private handleAddControl(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [controlType] = args as [string];
    const position = (kwargs.position as ControlPosition) || 'top-right';

    let control: mapboxgl.IControl | null = null;

    switch (controlType) {
      case 'navigation':
        control = new this.gl.NavigationControl({
          showCompass: kwargs.showCompass !== false,
          showZoom: kwargs.showZoom !== false,
          visualizePitch: kwargs.visualizePitch !== false,
        });
        break;
      case 'scale':
        control = new this.gl.ScaleControl({
          maxWidth: (kwargs.maxWidth as number) || 100,
          unit: (kwargs.unit as 'imperial' | 'metric' | 'nautical') || 'metric',
        });
        break;
      case 'fullscreen':
        control = new this.gl.FullscreenControl();
        break;
      case 'geolocate':
        control = new this.gl.GeolocateControl({
          positionOptions: { enableHighAccuracy: true },
          trackUserLocation: kwargs.trackUserLocation !== false,
        });
        break;
      case 'attribution':
        control = new this.gl.AttributionControl({
          compact: kwargs.compact !== false,
        });
        break;
    }

    if (control) {
      this.map.addControl(control, position);
      this.controlsMap.set(controlType, control);
      this.stateManager.addControl(controlType, controlType, position, kwargs);
    }
  }

  private handleRemoveControl(args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [controlType] = args as [string];

    if (controlType === 'layer-control') {
      this.handleRemoveLayerControl([], {});
      return;
    }

    const control = this.controlsMap.get(controlType);
    if (control) {
      this.map.removeControl(control);
      this.controlsMap.delete(controlType);
      this.stateManager.removeControl(controlType);
    }
  }

  private normalizeCornerPosition(
    pos: unknown,
    fallback: ControlPosition = 'top-right',
  ): ControlPosition {
    const valid: ReadonlySet<string> = new Set([
      'top-left',
      'top-right',
      'bottom-left',
      'bottom-right',
    ]);
    return typeof pos === 'string' && valid.has(pos) ? (pos as ControlPosition) : fallback;
  }

  private handleAddLayerControl(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    this.handleRemoveLayerControl([], {});

    let layers = kwargs.layers as string[] | undefined;
    if (!layers || layers.length === 0) {
      layers = undefined;
    }
    this.layerControlFilter = layers;
    const position = this.normalizeCornerPosition(kwargs.position, 'top-right');
    const collapsed = kwargs.collapsed !== undefined ? Boolean(kwargs.collapsed) : true;

    const lc = new AnymapLayerControl({
      title: 'Layers',
      position,
      collapsed,
      theme: 'light',
      positioned: false,
      className: 'mapboxgl-ctrl anymap-layer-control anymap-mapbox-layer-control',
      filterLayers: layers,
      onToggle: (id, visible) => {
        this.handleSetVisibility([id, visible], {});
      },
      onOpacityChange: (id, opacity) => {
        this.handleSetOpacity([id, opacity], {});
      },
      onRemove: (id) => {
        this.handleRemoveLayer([id], {});
      },
      onReorder: (orderedIds) => {
        if (!this.map) return;
        // orderedIds[0] is topmost in UI -> last in Mapbox style render stack
        const reversed = [...orderedIds].reverse();
        for (let i = 0; i < reversed.length; i++) {
          const curId = reversed[i];
          const aboveId = reversed[i + 1];
          if (this.map.getLayer(curId) && aboveId && this.map.getLayer(aboveId)) {
            try {
              this.map.moveLayer(curId, aboveId);
            } catch {
              // ignore moveLayer errors for custom/virtual layers
            }
          }
        }
        this.refreshLayerControl();
      },
    });
    this.layerControl = lc;

    const icontrol: mapboxgl.IControl = {
      onAdd: () => lc.getElement(),
      onRemove: () => {
        lc.destroy();
      },
    };
    this.map.addControl(icontrol, position);
    this.controlsMap.set('layer-control', icontrol);
    this.stateManager.addControl('layer-control', 'layer-control', position, kwargs);

    this.layerControlStyleHandler = () => {
      if (this.layerControlRefreshTimer !== null) {
        window.clearTimeout(this.layerControlRefreshTimer);
      }
      this.layerControlRefreshTimer = window.setTimeout(() => {
        this.layerControlRefreshTimer = null;
        this.refreshLayerControl();
      }, 50);
    };
    this.map.on('styledata', this.layerControlStyleHandler);
    this.refreshLayerControl();
  }

  private handleRemoveLayerControl(_args: unknown[], _kwargs: Record<string, unknown>): void {
    if (this.layerControlRefreshTimer !== null) {
      window.clearTimeout(this.layerControlRefreshTimer);
      this.layerControlRefreshTimer = null;
    }
    if (this.layerControlStyleHandler && this.map) {
      this.map.off('styledata', this.layerControlStyleHandler);
      this.layerControlStyleHandler = null;
    }
    const existing = this.controlsMap.get('layer-control');
    if (existing && this.map) {
      this.map.removeControl(existing);
      this.controlsMap.delete('layer-control');
      this.stateManager.removeControl('layer-control');
    } else if (this.layerControl) {
      this.layerControl.destroy();
    }
    this.layerControl = null;
    this.layerControlFilter = undefined;
  }

  private mapboxLayerSymbol(layerType: string): LayerSymbolKind {
    switch (layerType) {
      case 'circle':
        return 'point';
      case 'line':
        return 'line';
      case 'fill':
        return 'polygon';
      case 'fill-extrusion':
        return '3d';
      case 'raster':
        return 'raster';
      case 'heatmap':
        return 'heatmap';
      case 'symbol':
        return 'marker';
      default:
        return 'layer';
    }
  }

  private mapboxLayerColor(layer: { type?: string; paint?: Record<string, unknown> }): string | undefined {
    const paint = layer.paint;
    if (!paint) return undefined;
    const candidates = [
      paint['fill-color'],
      paint['line-color'],
      paint['circle-color'],
      paint['fill-extrusion-color'],
      paint['icon-color'],
      paint['text-color'],
    ];
    for (const c of candidates) {
      if (typeof c === 'string') return c;
    }
    return undefined;
  }

  private refreshLayerControl(): void {
    if (!this.layerControl || !this.map) return;

    const entries: LayerControlEntry[] = [];
    const seen = new Set<string>();
    const modelLayers = (this.model.get('_layers') as Record<string, unknown>) || {};
    const trackedIds = new Set<string>([
      ...Object.keys(modelLayers),
      ...this.userOverlayLayerIds,
      ...Array.from(this.deckLayers.keys()),
      ...Array.from(this.zarrLayers.keys()),
    ]);

    // Show user-added & custom layers in top-to-bottom UI order
    const style = this.map.getStyle();
    const styleLayers = style?.layers || [];
    for (let i = styleLayers.length - 1; i >= 0; i--) {
      const layer = styleLayers[i] as {
        id: string;
        type: string;
        layout?: Record<string, unknown>;
        paint?: Record<string, unknown>;
      };
      if (
        layer.id === MapboxRenderer.DECK_SENTINEL_ID ||
        layer.id.startsWith('gl-draw-') ||
        layer.id.startsWith('mapbox-gl-draw-')
      ) {
        continue;
      }
      if (this.layerControlFilter) {
        if (!this.layerControlFilter.includes(layer.id)) {
          continue;
        }
      } else if (!trackedIds.has(layer.id) && !layer.id.startsWith('basemap-')) {
        continue;
      }
      if (seen.has(layer.id)) continue;
      seen.add(layer.id);

      const visible = layer.layout?.['visibility'] !== 'none';
      const opacityProp = this.getOpacityProperty(layer.type);
      let opacity = 1;
      if (opacityProp && layer.paint && typeof layer.paint[opacityProp] === 'number') {
        opacity = layer.paint[opacityProp] as number;
      } else {
        const st = this.stateManager.getLayer(layer.id);
        if (st && typeof st.opacity === 'number') {
          opacity = st.opacity;
        }
      }

      entries.push({
        id: layer.id,
        label: layer.id.startsWith('basemap-') ? layer.id.replace('basemap-', '') : layer.id,
        visible,
        opacity,
        hasOpacity: opacityProp !== null || this.zarrLayers.has(layer.id),
        badge: layer.type,
        symbol: layer.id.startsWith('basemap-') ? 'basemap' : this.mapboxLayerSymbol(layer.type),
        color: this.mapboxLayerColor(layer),
        group: layer.id.startsWith('basemap-') ? 'basemap' : 'layer',
        removable: !layer.id.startsWith('basemap-'),
      });
    }

    // Also include deck.gl overlay layers
    for (const [id, rawLayer] of this.deckLayers.entries()) {
      if (seen.has(id)) continue;
      if (this.layerControlFilter && !this.layerControlFilter.includes(id)) continue;
      seen.add(id);
      const props = (rawLayer as { props?: Record<string, unknown> })?.props || {};
      entries.unshift({
        id,
        label: id,
        visible: props.visible !== false,
        opacity: typeof props.opacity === 'number' ? props.opacity : 1,
        hasOpacity: true,
        badge: 'Deck',
        symbol: '3d',
        group: 'layer',
        removable: true,
      });
    }

    this.layerControl.update(entries);
  }

  private async handleAddDrawControl(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const { default: MapboxDrawCtor } = await import('@mapbox/mapbox-gl-draw');
    if (this.destroyed || !this.map) return;
    const position = (kwargs.position as ControlPosition) || 'top-right';

    if (this.mapboxDraw) {
      this.map.removeControl(this.mapboxDraw as unknown as mapboxgl.IControl);
    }

    this.mapboxDraw = new MapboxDrawCtor({
      displayControlsDefault: false,
      controls: {
        point: true,
        line_string: true,
        polygon: true,
        trash: true,
      },
    });
    this.map.addControl(this.mapboxDraw as unknown as mapboxgl.IControl, position);

    this.map.on('draw.create', () => this.syncDrawData());
    this.map.on('draw.update', () => this.syncDrawData());
    this.map.on('draw.delete', () => this.syncDrawData());

    // Restore any previously drawn features stored in _draw_data
    const existingDrawData = this.model.get('_draw_data') as FeatureCollection | null | undefined;
    if (
      existingDrawData &&
      existingDrawData.type === 'FeatureCollection' &&
      Array.isArray(existingDrawData.features) &&
      existingDrawData.features.length > 0
    ) {
      this.mapboxDraw.set(existingDrawData);
    }
  }

  private syncDrawData(): void {
    if (!this.mapboxDraw) return;
    const data = this.mapboxDraw.getAll();
    this.model.set('_draw_data', data);
    this.model.save_changes();
  }

  private handleGetDrawData(_args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.mapboxDraw) {
      return;
    }
    const data = this.mapboxDraw.getAll();
    this.model.set('_draw_data', data);
    this.model.save_changes();
  }

  private handleLoadDrawData(args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.mapboxDraw) {
      console.warn('Draw control not initialized');
      return;
    }
    const geojson = args[0] as FeatureCollection;
    this.mapboxDraw.set(geojson);
  }

  private handleClearDrawData(_args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.mapboxDraw) return;
    this.mapboxDraw.deleteAll();
    this.model.set('_draw_data', { type: 'FeatureCollection', features: [] });
    this.model.save_changes();
  }

  // -------------------------------------------------------------------------
  // Terrain handlers (Mapbox-specific)
  // -------------------------------------------------------------------------

  private handleAddTerrain(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;

    const sourceId = (kwargs.source as string) || 'mapbox-dem';
    const exaggeration = (kwargs.exaggeration as number) || 1;

    // Add terrain source if not exists
    if (!this.map.getSource(sourceId)) {
      this.map.addSource(sourceId, {
        type: 'raster-dem',
        url: 'mapbox://mapbox.mapbox-terrain-dem-v1',
        tileSize: 512,
        maxzoom: 14,
      });
    }

    // Set terrain
    this.map.setTerrain({ source: sourceId, exaggeration });
    this.currentTerrainConfig = { sourceId, exaggeration };
  }

  private handleRemoveTerrain(_args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    this.map.setTerrain(null);
    this.currentTerrainConfig = null;
  }

  // -------------------------------------------------------------------------
  // Marker handlers
  // -------------------------------------------------------------------------

  private attachMarkerTooltip(
    marker: Marker,
    lngLat: [number, number],
    tooltip: string,
    scale: number,
    tooltipMaxWidth: string,
    allowHtml: boolean = false,
  ): void {
    if (!this.map) return;
    const tooltipPopup = new this.gl.Popup({
      closeButton: false,
      closeOnClick: false,
      maxWidth: tooltipMaxWidth,
      offset: [0, -30 * scale],
      anchor: 'bottom',
    }).setHTML(wrapWithContrastStyle(tooltip, allowHtml));

    const markerElement = marker.getElement();
    markerElement.addEventListener('mouseenter', () => {
      if (this.map) tooltipPopup.setLngLat(lngLat).addTo(this.map);
    });
    markerElement.addEventListener('mouseleave', (e: MouseEvent) => {
      const relatedTarget = e.relatedTarget as HTMLElement | null;
      if (relatedTarget?.closest('.mapboxgl-popup')) return;
      tooltipPopup.remove();
    });
  }

  private handleAddMarker(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [lng, lat] = args as [number, number];
    const id = (kwargs.id as string) || `marker-${++this.fallbackIdCounter}`;
    const color = (kwargs.color as string) || '#3388ff';
    const popup = kwargs.popup as string | undefined;
    const tooltip = kwargs.tooltip as string | undefined;
    const scale = (kwargs.scale as number) ?? 1.0;
    const popupMaxWidth = (kwargs.popupMaxWidth as string) || '240px';
    const tooltipMaxWidth = (kwargs.tooltipMaxWidth as string) || '240px';
    const draggable = (kwargs.draggable as boolean) || false;
    const allowHtml = Boolean(kwargs.allowHtml);

    if (this.markersMap.has(id) || this.markerGroupsMap.has(id)) {
      this.handleRemoveMarker([id], {});
    }

    const marker = new this.gl.Marker({ color, scale, draggable }).setLngLat([lng, lat]);

    if (popup) {
      marker.setPopup(
        new this.gl.Popup({ maxWidth: popupMaxWidth }).setHTML(
          wrapWithContrastStyle(popup, allowHtml),
        ),
      );
    }
    if (tooltip) {
      this.attachMarkerTooltip(marker, [lng, lat], tooltip, scale, tooltipMaxWidth, allowHtml);
    }

    marker.addTo(this.map);
    this.markersMap.set(id, marker);
    this.markerGroupsMap.set(id, [marker]);
  }

  private handleAddMarkers(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const id = (kwargs.id as string) || `markers-${++this.fallbackIdCounter}`;
    const markers = kwargs.markers as Array<{
      lngLat: [number, number];
      popup?: string;
      tooltip?: string;
      scale?: number;
      popupMaxWidth?: string;
      tooltipMaxWidth?: string;
      allowHtml?: boolean;
    }>;
    const color = (kwargs.color as string) || '#3388ff';
    const defaultScale = (kwargs.scale as number) ?? 1.0;
    const defaultPopupMaxWidth = (kwargs.popupMaxWidth as string) || '240px';
    const defaultTooltipMaxWidth = (kwargs.tooltipMaxWidth as string) || '240px';
    const draggable = (kwargs.draggable as boolean) || false;
    const defaultAllowHtml = Boolean(kwargs.allowHtml);
    if (!markers || !Array.isArray(markers)) return;

    if (this.markersMap.has(id) || this.markerGroupsMap.has(id)) {
      this.handleRemoveMarker([id], {});
    }

    const groupMarkers: Marker[] = [];
    for (let i = 0; i < markers.length; i++) {
      const m = markers[i];
      const markerId = `${id}-${i}`;
      const scale = m.scale ?? defaultScale;
      const popupMaxWidth = m.popupMaxWidth || defaultPopupMaxWidth;
      const tooltipMaxWidth = m.tooltipMaxWidth || defaultTooltipMaxWidth;
      const markerAllowHtml = m.allowHtml !== undefined ? Boolean(m.allowHtml) : defaultAllowHtml;

      const marker = new this.gl.Marker({ color, scale, draggable }).setLngLat(m.lngLat);
      if (m.popup) {
        marker.setPopup(
          new this.gl.Popup({ maxWidth: popupMaxWidth }).setHTML(
            wrapWithContrastStyle(m.popup, markerAllowHtml),
          ),
        );
      }
      if (m.tooltip) {
        this.attachMarkerTooltip(
          marker,
          m.lngLat,
          m.tooltip,
          scale,
          tooltipMaxWidth,
          markerAllowHtml,
        );
      }
      marker.addTo(this.map);
      this.markersMap.set(markerId, marker);
      groupMarkers.push(marker);
    }
    this.markerGroupsMap.set(id, groupMarkers);
  }

  private handleRemoveMarker(args: unknown[], _kwargs: Record<string, unknown>): void {
    const [id] = args as [string];
    const group = this.markerGroupsMap.get(id);
    if (group) {
      for (const m of group) {
        m.remove();
      }
      this.markerGroupsMap.delete(id);
      if (this.markersMap.has(id)) {
        this.markersMap.delete(id);
      } else {
        const prefix = `${id}-`;
        const toDelete: string[] = [];
        this.markersMap.forEach((_, key) => {
          if (key.startsWith(prefix)) toDelete.push(key);
        });
        toDelete.forEach((key) => this.markersMap.delete(key));
      }
      return;
    }

    const marker = this.markersMap.get(id);
    if (marker) {
      marker.remove();
      this.markersMap.delete(id);
    }
  }

  private handleRemovePopup(args: unknown[], kwargs: Record<string, unknown>): void {
    const layerId = (kwargs.layerId as string) || (args[0] as string);
    if (!layerId) return;
    this.removeLayerPopupHandlers(layerId);
  }

  private handleAddPopup(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const layerId = kwargs.layerId as string;
    const properties = kwargs.properties as string[] | undefined;
    const template = kwargs.template as string | undefined;
    if (!layerId) return;

    this.removeLayerPopupHandlers?.(layerId);

    const clickHandler = (e: mapboxgl.MapMouseEvent & { features?: GeoJSON.Feature[] }) => {
      if (!e.features || e.features.length === 0) return;
      const feature = e.features[0];
      const props = feature.properties || {};
      let content: string;
      if (template) {
        content = sanitizeHtml(
          template.replace(/\{(\w+)\}/g, (_, key) =>
            props[key] !== undefined ? escapeHtml(props[key]) : '',
          ),
          { allowSafeStyle: true },
        );
      } else if (properties) {
        content = properties
          .filter((k) => props[k] !== undefined)
          .map((k) => `${escapeHtml(k)}: ${escapeHtml(props[k])}`)
          .join('<br>');
      } else {
        content = Object.entries(props).map(([k, v]) => `${escapeHtml(k)}: ${escapeHtml(v)}`).join('<br>');
      }
      new this.gl.Popup().setLngLat(e.lngLat).setHTML(content).addTo(this.map!);
    };
    const mouseenterHandler = () => {
      if (this.map) this.map.getCanvas().style.cursor = 'pointer';
    };
    const mouseleaveHandler = () => {
      if (this.map) this.map.getCanvas().style.cursor = '';
    };

    this.map.on('click', layerId, clickHandler);
    this.map.on('mouseenter', layerId, mouseenterHandler);
    this.map.on('mouseleave', layerId, mouseleaveHandler);
    this.popupLayerHandlers?.set(layerId, {
      click: clickHandler,
      mouseenter: mouseenterHandler,
      mouseleave: mouseleaveHandler,
    });
  }

  private handleAddLegend(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const legendId = (kwargs.id as string) || `legend-${Date.now()}`;
    const title = (kwargs.title as string) || 'Legend';
    const items = (kwargs.items as Array<{ label: string; color: string }>) || [];
    const position = this.normalizeCornerPosition(kwargs.position, 'bottom-right');
    if (this.legendsMap.has(legendId)) {
      const old = this.legendsMap.get(legendId);
      if (old?.parentNode) old.parentNode.removeChild(old);
      this.legendsMap.delete(legendId);
    }
    const legendDiv = document.createElement('div');
    legendDiv.id = legendId;
    legendDiv.className = 'mapboxgl-ctrl legend-control';
    legendDiv.style.cssText = 'padding:10px 14px;border-radius:4px;box-shadow:0 1px 4px rgba(0,0,0,0.3);font-size:12px;max-width:200px;background:rgba(255,255,255,0.95);';
    const titleEl = document.createElement('div');
    titleEl.style.cssText = 'font-weight:bold;margin-bottom:8px;';
    titleEl.textContent = title;
    legendDiv.appendChild(titleEl);
    for (const item of items) {
      const row = document.createElement('div');
      row.style.cssText = 'display:flex;align-items:center;margin-bottom:4px;';
      const colorBox = document.createElement('span');
      colorBox.style.cssText = `width:16px;height:16px;background:${item.color};margin-right:8px;border-radius:2px;`;
      row.appendChild(colorBox);
      const label = document.createElement('span');
      label.textContent = item.label;
      row.appendChild(label);
      legendDiv.appendChild(row);
    }
    this.map.getContainer().querySelector(`.mapboxgl-ctrl-${position}`)?.appendChild(legendDiv);
    this.legendsMap.set(legendId, legendDiv);
  }

  private handleRemoveLegend(args: unknown[], _kwargs: Record<string, unknown>): void {
    const legendId = args[0] as string | undefined;
    if (legendId) {
      const legendDiv = this.legendsMap.get(legendId);
      if (legendDiv?.parentNode) legendDiv.parentNode.removeChild(legendDiv);
      this.legendsMap.delete(legendId);
    } else {
      for (const [, div] of this.legendsMap) {
        if (div.parentNode) div.parentNode.removeChild(div);
      }
      this.legendsMap.clear();
    }
  }

  private handleUpdateLegend(args: unknown[], kwargs: Record<string, unknown>): void {
    const legendId = (kwargs.id as string) || (args[0] as string);
    if (!legendId) return;
    const legendDiv = this.legendsMap.get(legendId);
    if (!legendDiv) return;
    const title = kwargs.title as string | undefined;
    const items = kwargs.items as Array<{ label: string; color: string }> | undefined;
    if (title) {
      const titleEl = legendDiv.querySelector('div');
      if (titleEl) titleEl.textContent = title;
    }
    if (items && items.length > 0) {
      legendDiv.querySelectorAll('div:not(:first-child)').forEach((r) => r.remove());
      for (const item of items) {
        const row = document.createElement('div');
        row.style.cssText = 'display:flex;align-items:center;margin-bottom:4px;';
        const colorBox = document.createElement('span');
        colorBox.style.cssText = `width:16px;height:16px;background:${item.color};margin-right:8px;border-radius:2px;`;
        row.appendChild(colorBox);
        const label = document.createElement('span');
        label.textContent = item.label;
        row.appendChild(label);
        legendDiv.appendChild(row);
      }
    }
  }

  private handleMoveLayer(args: unknown[], _kwargs: Record<string, unknown>): void {
    const [layerId, beforeId] = args as [string, string | undefined];
    if (layerId) {
      this.applyGLMoveLayer(layerId, beforeId);
    }
  }

  // -------------------------------------------------------------------------
  // COG layer handlers (deck.gl)
  // -------------------------------------------------------------------------

  /**
   * Initialize deck.gl overlay if not already created (lazy-loading @deck.gl/mapbox).
   */
  private async initializeDeckOverlay(): Promise<void> {
    if (this.deckOverlay || !this.map) return;
    if (!this.deckOverlayInitPromise) {
      this.deckOverlayInitPromise = import('@deck.gl/mapbox')
        .then(({ MapboxOverlay }) => {
          if (this.destroyed || !this.map || this.deckOverlay) return;
          const overlay = new MapboxOverlay({
            interleaved: true,
            layers: [],
          });
          this.map.addControl(overlay as unknown as mapboxgl.IControl);

          try {
            // Add an invisible sentinel layer as an ordering anchor.
            if (!this.map.getLayer(MapboxRenderer.DECK_SENTINEL_ID)) {
              const sentinelSourceId = `${MapboxRenderer.DECK_SENTINEL_ID}-source`;
              if (!this.map.getSource(sentinelSourceId)) {
                this.map.addSource(sentinelSourceId, {
                  type: 'geojson',
                  data: { type: 'FeatureCollection', features: [] },
                });
              }
              const insertBefore = this.userOverlayLayerIds.find(
                (id) => this.map?.getLayer(id)
              );
              this.map.addLayer({
                id: MapboxRenderer.DECK_SENTINEL_ID,
                type: 'fill',
                source: sentinelSourceId,
                paint: { 'fill-opacity': 0 },
              } as mapboxgl.AnyLayer, insertBefore);
            }
            this.deckOverlay = overlay;
          } catch (error) {
            try {
              this.map.removeControl(overlay as unknown as mapboxgl.IControl);
            } catch {
              // Ignore cleanup errors if the map/style is tearing down.
            }
            throw error;
          }
        })
        .finally(() => {
          this.deckOverlayInitPromise = null;
        });
    }
    await this.deckOverlayInitPromise;
  }

  /**
   * Update deck.gl overlay with current layers.
   */
  private updateDeckOverlay(): void {
    if (!this.deckOverlay) return;

    const sentinelId = MapboxRenderer.DECK_SENTINEL_ID;
    const hasSentinel = this.map?.getLayer(sentinelId);

    if (hasSentinel) {
      for (const [id, layer] of this.deckLayers) {
        const typedLayer = layer as { clone?: (props: Record<string, unknown>) => unknown; props?: { beforeId?: string } };
        if (typedLayer.clone && !typedLayer.props?.beforeId) {
          this.deckLayers.set(id, typedLayer.clone({ beforeId: sentinelId }));
        }
      }
    }

    const layers = Array.from(this.deckLayers.values()) as (false | null | undefined)[];
    this.deckOverlay.setProps({ layers });
  }

  private async handleAddCOGLayer(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;

    const [, { COGLayer }, { cogDecoderPool }] = await Promise.all([
      this.initializeDeckOverlay(),
      import('../core/cogLayer'),
      import('../core/cogDecoderPool'),
    ]);
    if (this.destroyed || !this.map) return;

    const id = kwargs.id as string || `cog-${Date.now()}`;
    const geotiff = kwargs.geotiff as string;
    const fitBounds = kwargs.fitBounds !== false;

    const layer = new COGLayer({
      id,
      source: geotiff,
      pool: cogDecoderPool(),
      opacity: kwargs.opacity as number ?? 1,
      visible: kwargs.visible !== false,
      debug: kwargs.debug as boolean ?? false,
      debugOpacity: kwargs.debugOpacity as number ?? 0.25,
      maxError: kwargs.maxError as number ?? 0.125,
      ...(kwargs.beforeId ? { beforeId: kwargs.beforeId as string } : {}),
      onSourceLoad: (source: COGSource) => {
        if (fitBounds && !this.destroyed && this.map && this.deckLayers.has(id)) {
          const { west, south, east, north } = source.geographicBounds;
          this.map.fitBounds(
            [[west, south], [east, north]],
            { padding: 40, duration: 1000 }
          );
        }
      },
    } as unknown as Record<string, unknown>);

    this.deckLayers.set(id, layer);
    this.updateDeckOverlay();
  }

  private handleRemoveCOGLayer(args: unknown[], _kwargs: Record<string, unknown>): void {
    const [id] = args as [string];
    this.deckLayers.delete(id);
    this.updateDeckOverlay();
  }

  // -------------------------------------------------------------------------
  // Zarr layer handlers
  // -------------------------------------------------------------------------

  private async handleAddZarrLayer(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const { ZarrLayer } = await import('@carbonplan/zarr-layer');
    if (this.destroyed || !this.map) return;
    const id = (kwargs.id as string) || `zarr-${Date.now()}`;
    const source = kwargs.source as string;
    const variable = kwargs.variable as string;
    const clim = (kwargs.clim as [number, number]) || [0, 100];
    const colormap = (kwargs.colormap as string[]) || ['#000000', '#ffffff'];
    const opacity = (kwargs.opacity as number) ?? 1;
    const layer = new ZarrLayer({
      id,
      source,
      variable,
      clim,
      colormap,
      selector: (kwargs.selector as Record<string, number>) || {},
      opacity,
      minzoom: kwargs.minzoom as number,
      maxzoom: kwargs.maxzoom as number,
      fillValue: kwargs.fillValue as number,
      spatialDimensions: kwargs.spatialDimensions as { lat?: string; lon?: string },
      zarrVersion: kwargs.zarrVersion as 2 | 3 | undefined,
      bounds: kwargs.bounds as [number, number, number, number] | undefined,
    });
    const beforeId = this.resolveBeforeId(kwargs.beforeId);
    this.map.addLayer(layer as unknown as mapboxgl.CustomLayerInterface, beforeId);
    this.zarrLayers.set(id, layer);
  }

  private handleRemoveZarrLayer(args: unknown[], _kwargs: Record<string, unknown>): void {
    const [id] = args as [string];
    if (this.map?.getLayer(id)) this.map.removeLayer(id);
    this.zarrLayers.delete(id);
  }

  private handleUpdateZarrLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = kwargs.id as string;
    const layer = this.zarrLayers.get(id);
    if (!layer) return;
    if (kwargs.selector) layer.setSelector(kwargs.selector as Record<string, number>);
    if (kwargs.clim) layer.setClim(kwargs.clim as [number, number]);
    if (kwargs.colormap) layer.setColormap(kwargs.colormap as string[]);
    if (kwargs.opacity !== undefined) layer.setOpacity(kwargs.opacity as number);
  }

  // -------------------------------------------------------------------------
  // Arc layer handlers (deck.gl)
  // -------------------------------------------------------------------------

  private async handleAddArcLayer(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;

    const [, { ArcLayer }] = await Promise.all([
      this.initializeDeckOverlay(),
      import('@deck.gl/layers'),
    ]);
    if (this.destroyed || !this.map) return;

    const id = (kwargs.id as string) || `arc-${++this.fallbackIdCounter}`;
    const data = kwargs.data as unknown[];

    const layer = new ArcLayer({
      id,
      data,
      pickable: kwargs.pickable !== false,
      opacity: (kwargs.opacity as number) ?? 0.8,
      getWidth: this.makeDeckAccessor(kwargs.getWidth ?? kwargs.width, 'width', () => 1),
      getSourcePosition: this.makeDeckAccessor(
        kwargs.getSourcePosition,
        'source',
        (d: Record<string, unknown>) => d.source || d.from || d.sourcePosition,
      ),
      getTargetPosition: this.makeDeckAccessor(
        kwargs.getTargetPosition,
        'target',
        (d: Record<string, unknown>) => d.target || d.to || d.targetPosition,
      ),
      getSourceColor: this.makeDeckAccessor(kwargs.getSourceColor ?? kwargs.sourceColor, 'sourceColor', () => [51, 136, 255, 255]),
      getTargetColor: this.makeDeckAccessor(kwargs.getTargetColor ?? kwargs.targetColor, 'targetColor', () => [255, 136, 51, 255]),
      getHeight: this.makeDeckAccessor(kwargs.getHeight ?? kwargs.height, 'height', () => 1),
      greatCircle: (kwargs.greatCircle as boolean) ?? false,
    } as unknown as Record<string, unknown>);

    this.deckLayers.set(id, layer);
    this.updateDeckOverlay();
  }

  private handleRemoveArcLayer(args: unknown[], _kwargs: Record<string, unknown>): void {
    const [id] = args as [string];
    this.deckLayers.delete(id);
    this.updateDeckOverlay();
  }

  // -------------------------------------------------------------------------
  // PointCloud layer handlers (deck.gl)
  // -------------------------------------------------------------------------

  private async handleAddPointCloudLayer(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;

    const [, { PointCloudLayer }] = await Promise.all([
      this.initializeDeckOverlay(),
      import('@deck.gl/layers'),
    ]);
    if (this.destroyed || !this.map) return;

    const id = (kwargs.id as string) || `pointcloud-${++this.fallbackIdCounter}`;
    const data = kwargs.data as unknown[];

    const layerProps: Record<string, unknown> = {
      id,
      data,
      pickable: kwargs.pickable !== false,
      opacity: (kwargs.opacity as number) ?? 1,
      pointSize: (kwargs.pointSize as number) ?? 2,
      getPosition: this.makeDeckAccessor(
        kwargs.getPosition,
        'position',
        (d: Record<string, unknown>) => d.position || d.coordinates || [d.x, d.y, d.z],
      ),
      getNormal: this.makeDeckAccessor(kwargs.getNormal, 'normal', () => [0, 0, 1]),
      getColor: this.makeDeckAccessor(kwargs.getColor ?? kwargs.color, 'color', () => [255, 255, 255, 255]),
      sizeUnits: (kwargs.sizeUnits as 'pixels' | 'meters' | 'common') ?? 'pixels',
    };

    if (kwargs.coordinateSystem !== undefined && kwargs.coordinateSystem !== null) {
      layerProps.coordinateSystem = kwargs.coordinateSystem as number;
    }
    if (kwargs.coordinateOrigin !== undefined && kwargs.coordinateOrigin !== null) {
      layerProps.coordinateOrigin = kwargs.coordinateOrigin as [number, number, number];
    }

    const layer = new PointCloudLayer(layerProps as unknown as Record<string, unknown>);

    this.deckLayers.set(id, layer);
    this.updateDeckOverlay();
  }

  private handleRemovePointCloudLayer(args: unknown[], _kwargs: Record<string, unknown>): void {
    const [id] = args as [string];
    this.deckLayers.delete(id);
    this.updateDeckOverlay();
  }

  // -------------------------------------------------------------------------
  // Additional deck.gl layer handlers
  // -------------------------------------------------------------------------

  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  private makeDeckAccessor(value: unknown, defaultProp: string, fallbackFn?: (d: any) => any): any {
    if (typeof value === 'string') return (d: any) => d[value];
    if (typeof value === 'function') return value;
    if (value !== undefined && value !== null) return value;
    return fallbackFn || ((d: any) => d[defaultProp]);
  }

  private async handleAddScatterplotLayer(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const [, { ScatterplotLayer }] = await Promise.all([
      this.initializeDeckOverlay(),
      import('@deck.gl/layers'),
    ]);
    if (this.destroyed || !this.map) return;
    const id = (kwargs.id as string) || `scatterplot-${++this.fallbackIdCounter}`;
    const data = kwargs.data as unknown[];
    const layer = new ScatterplotLayer({
      id,
      data,
      pickable: kwargs.pickable !== false,
      opacity: (kwargs.opacity as number) ?? 0.8,
      stroked: (kwargs.stroked as boolean) ?? true,
      filled: kwargs.filled !== false,
      radiusScale: (kwargs.radiusScale as number) ?? 1,
      radiusMinPixels: (kwargs.radiusMinPixels as number) ?? 1,
      radiusMaxPixels: (kwargs.radiusMaxPixels as number) ?? 100,
      lineWidthMinPixels: (kwargs.lineWidthMinPixels as number) ?? 1,
      getPosition: this.makeDeckAccessor(
        kwargs.getPosition,
        'coordinates',
        (d: any) => d.coordinates || d.position || [d.lng || d.longitude, d.lat || d.latitude],
      ),
      getRadius: this.makeDeckAccessor(kwargs.getRadius ?? kwargs.radius, 'radius', () => 5),
      getFillColor: this.makeDeckAccessor(kwargs.getFillColor ?? kwargs.fillColor, 'fillColor', () => [51, 136, 255, 200]),
      getLineColor: this.makeDeckAccessor(kwargs.getLineColor ?? kwargs.lineColor, 'lineColor', () => [255, 255, 255, 255]),
    } as any);
    this.deckLayers.set(id, layer);
    this.updateDeckOverlay();
  }

  private async handleAddPathLayer(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const [, { PathLayer }] = await Promise.all([
      this.initializeDeckOverlay(),
      import('@deck.gl/layers'),
    ]);
    if (this.destroyed || !this.map) return;
    const id = (kwargs.id as string) || `path-${++this.fallbackIdCounter}`;
    const data = kwargs.data as unknown[];
    const layer = new PathLayer({
      id,
      data,
      pickable: kwargs.pickable !== false,
      opacity: (kwargs.opacity as number) ?? 0.8,
      widthScale: (kwargs.widthScale as number) ?? 1,
      widthMinPixels: (kwargs.widthMinPixels as number) ?? 1,
      getPath: this.makeDeckAccessor(kwargs.getPath, 'path', (d: any) => d.path || d.coordinates),
      getColor: this.makeDeckAccessor(kwargs.getColor ?? kwargs.color, 'color', () => [51, 136, 255, 200]),
      getWidth: this.makeDeckAccessor(kwargs.getWidth ?? kwargs.width, 'width', () => 1),
    } as any);
    this.deckLayers.set(id, layer);
    this.updateDeckOverlay();
  }

  private async handleAddPolygonLayer(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const [, { PolygonLayer }] = await Promise.all([
      this.initializeDeckOverlay(),
      import('@deck.gl/layers'),
    ]);
    if (this.destroyed || !this.map) return;
    const id = (kwargs.id as string) || `polygon-${++this.fallbackIdCounter}`;
    const data = kwargs.data as unknown[];
    const layer = new PolygonLayer({
      id,
      data,
      pickable: kwargs.pickable !== false,
      opacity: (kwargs.opacity as number) ?? 0.8,
      stroked: (kwargs.stroked as boolean) ?? true,
      filled: kwargs.filled !== false,
      extruded: (kwargs.extruded as boolean) ?? false,
      wireframe: (kwargs.wireframe as boolean) ?? false,
      lineWidthMinPixels: (kwargs.lineWidthMinPixels as number) ?? 1,
      getPolygon: this.makeDeckAccessor(kwargs.getPolygon, 'polygon', (d: any) => d.polygon || d.coordinates),
      getFillColor: this.makeDeckAccessor(kwargs.getFillColor ?? kwargs.fillColor, 'fillColor', () => [51, 136, 255, 128]),
      getLineColor: this.makeDeckAccessor(kwargs.getLineColor ?? kwargs.lineColor, 'lineColor', () => [0, 0, 255, 255]),
      getLineWidth: this.makeDeckAccessor(kwargs.getLineWidth ?? kwargs.lineWidth, 'lineWidth', () => 1),
      getElevation: this.makeDeckAccessor(kwargs.getElevation ?? kwargs.elevation, 'elevation', () => 0),
    } as any);
    this.deckLayers.set(id, layer);
    this.updateDeckOverlay();
  }

  private async handleAddHexagonLayer(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const [, { HexagonLayer }] = await Promise.all([
      this.initializeDeckOverlay(),
      import('@deck.gl/aggregation-layers'),
    ]);
    if (this.destroyed || !this.map) return;
    const id = (kwargs.id as string) || `hexagon-${++this.fallbackIdCounter}`;
    const data = kwargs.data as unknown[];
    const layerProps: Record<string, unknown> = {
      id,
      data,
      pickable: kwargs.pickable !== false,
      opacity: (kwargs.opacity as number) ?? 0.8,
      extruded: kwargs.extruded !== false,
      radius: (kwargs.radius as number) ?? 1000,
      elevationScale: (kwargs.elevationScale as number) ?? 4,
      getPosition: this.makeDeckAccessor(
        kwargs.getPosition,
        'coordinates',
        (d: any) => d.coordinates || d.position || [d.lng || d.longitude, d.lat || d.latitude],
      ),
    };
    if (kwargs.colorRange) layerProps.colorRange = kwargs.colorRange;
    const layer = new HexagonLayer(layerProps as any);
    this.deckLayers.set(id, layer);
    this.updateDeckOverlay();
  }

  private async handleAddHeatmapLayer(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const [, { HeatmapLayer }] = await Promise.all([
      this.initializeDeckOverlay(),
      import('@deck.gl/aggregation-layers'),
    ]);
    if (this.destroyed || !this.map) return;
    const id = (kwargs.id as string) || `heatmap-${++this.fallbackIdCounter}`;
    const data = kwargs.data as unknown[];
    const layerProps: Record<string, unknown> = {
      id,
      data,
      opacity: (kwargs.opacity as number) ?? 0.8,
      radiusPixels: (kwargs.radiusPixels as number) ?? 30,
      intensity: (kwargs.intensity as number) ?? 1,
      threshold: (kwargs.threshold as number) ?? 0.05,
      getPosition: this.makeDeckAccessor(
        kwargs.getPosition,
        'coordinates',
        (d: any) => d.coordinates || d.position || [d.lng || d.longitude, d.lat || d.latitude],
      ),
      getWeight: this.makeDeckAccessor(kwargs.getWeight, 'weight', () => 1),
    };
    if (kwargs.colorRange) layerProps.colorRange = kwargs.colorRange;
    const layer = new HeatmapLayer(layerProps as any);
    this.deckLayers.set(id, layer);
    this.updateDeckOverlay();
  }

  private async handleAddGridLayer(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const [, { GridLayer }] = await Promise.all([
      this.initializeDeckOverlay(),
      import('@deck.gl/aggregation-layers'),
    ]);
    if (this.destroyed || !this.map) return;
    const id = (kwargs.id as string) || `grid-${++this.fallbackIdCounter}`;
    const data = kwargs.data as unknown[];
    const layerProps: Record<string, unknown> = {
      id,
      data,
      pickable: kwargs.pickable !== false,
      opacity: (kwargs.opacity as number) ?? 0.8,
      extruded: kwargs.extruded !== false,
      cellSize: (kwargs.cellSize as number) ?? 200,
      elevationScale: (kwargs.elevationScale as number) ?? 4,
      getPosition: this.makeDeckAccessor(
        kwargs.getPosition,
        'coordinates',
        (d: any) => d.coordinates || d.position || [d.lng || d.longitude, d.lat || d.latitude],
      ),
    };
    if (kwargs.colorRange) layerProps.colorRange = kwargs.colorRange;
    const layer = new GridLayer(layerProps as any);
    this.deckLayers.set(id, layer);
    this.updateDeckOverlay();
  }

  private async handleAddIconLayer(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const [, { IconLayer }] = await Promise.all([
      this.initializeDeckOverlay(),
      import('@deck.gl/layers'),
    ]);
    if (this.destroyed || !this.map) return;
    const id = (kwargs.id as string) || `icon-${++this.fallbackIdCounter}`;
    const data = kwargs.data as unknown[];
    const layer = new IconLayer({
      id,
      data,
      pickable: kwargs.pickable !== false,
      opacity: (kwargs.opacity as number) ?? 1,
      iconAtlas: kwargs.iconAtlas as string,
      iconMapping: kwargs.iconMapping as Record<string, unknown>,
      getPosition: this.makeDeckAccessor(
        kwargs.getPosition,
        'coordinates',
        (d: any) => d.coordinates || d.position || [d.lng || d.longitude, d.lat || d.latitude],
      ),
      getIcon: this.makeDeckAccessor(kwargs.getIcon, 'icon', () => 'marker'),
      getSize: this.makeDeckAccessor(kwargs.getSize ?? kwargs.size, 'size', () => 20),
      getColor: this.makeDeckAccessor(kwargs.getColor ?? kwargs.color, 'color', () => [51, 136, 255, 255]),
    } as any);
    this.deckLayers.set(id, layer);
    this.updateDeckOverlay();
  }

  private async handleAddTextLayer(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const [, { TextLayer }] = await Promise.all([
      this.initializeDeckOverlay(),
      import('@deck.gl/layers'),
    ]);
    if (this.destroyed || !this.map) return;
    const id = (kwargs.id as string) || `text-${++this.fallbackIdCounter}`;
    const data = kwargs.data as unknown[];
    const layer = new TextLayer({
      id,
      data,
      pickable: kwargs.pickable !== false,
      opacity: (kwargs.opacity as number) ?? 1,
      getPosition: this.makeDeckAccessor(
        kwargs.getPosition,
        'coordinates',
        (d: any) => d.coordinates || d.position || [d.lng || d.longitude, d.lat || d.latitude],
      ),
      getText: this.makeDeckAccessor(kwargs.getText, 'text', (d: any) => d.text || d.label || ''),
      getSize: this.makeDeckAccessor(kwargs.getSize ?? kwargs.size, 'size', () => 16),
      getColor: this.makeDeckAccessor(kwargs.getColor ?? kwargs.color, 'color', () => [0, 0, 0, 255]),
      getAngle: this.makeDeckAccessor(kwargs.getAngle, 'angle', () => 0),
      getTextAnchor: (kwargs.getTextAnchor as string) ?? 'middle',
      getAlignmentBaseline: (kwargs.getAlignmentBaseline as string) ?? 'center',
    } as any);
    this.deckLayers.set(id, layer);
    this.updateDeckOverlay();
  }

  private async handleAddGeoJsonLayer(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const [, { GeoJsonLayer }] = await Promise.all([
      this.initializeDeckOverlay(),
      import('@deck.gl/layers'),
    ]);
    if (this.destroyed || !this.map) return;
    const id = (kwargs.id as string) || `geojson-${++this.fallbackIdCounter}`;
    const data = kwargs.data as unknown;
    const layer = new GeoJsonLayer({
      id,
      data,
      pickable: kwargs.pickable !== false,
      opacity: (kwargs.opacity as number) ?? 0.8,
      stroked: kwargs.stroked !== false,
      filled: kwargs.filled !== false,
      extruded: (kwargs.extruded as boolean) ?? false,
      wireframe: (kwargs.wireframe as boolean) ?? false,
      lineWidthMinPixels: (kwargs.lineWidthMinPixels as number) ?? 1,
      pointRadiusMinPixels: (kwargs.pointRadiusMinPixels as number) ?? 2,
      getFillColor: this.makeDeckAccessor(kwargs.getFillColor ?? kwargs.fillColor, 'fillColor', () => [51, 136, 255, 128]),
      getLineColor: this.makeDeckAccessor(kwargs.getLineColor ?? kwargs.lineColor, 'lineColor', () => [0, 0, 255, 255]),
      getLineWidth: this.makeDeckAccessor(kwargs.getLineWidth ?? kwargs.lineWidth, 'lineWidth', () => 1),
      getPointRadius: this.makeDeckAccessor(kwargs.getPointRadius ?? kwargs.pointRadius, 'pointRadius', () => 100),
      getElevation: this.makeDeckAccessor(kwargs.getElevation ?? kwargs.elevation, 'elevation', () => 0),
    } as any);
    this.deckLayers.set(id, layer);
    this.updateDeckOverlay();
  }

  private async handleAddContourLayer(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const [, { ContourLayer }] = await Promise.all([
      this.initializeDeckOverlay(),
      import('@deck.gl/aggregation-layers'),
    ]);
    if (this.destroyed || !this.map) return;
    const id = (kwargs.id as string) || `contour-${++this.fallbackIdCounter}`;
    const data = kwargs.data as unknown[];
    const layerProps: Record<string, unknown> = {
      id,
      data,
      pickable: kwargs.pickable !== false,
      opacity: (kwargs.opacity as number) ?? 0.8,
      cellSize: (kwargs.cellSize as number) ?? 200,
      getPosition: this.makeDeckAccessor(
        kwargs.getPosition,
        'coordinates',
        (d: any) => d.coordinates || d.position || [d.lng || d.longitude, d.lat || d.latitude],
      ),
      getWeight: this.makeDeckAccessor(kwargs.getWeight, 'weight', () => 1),
    };
    if (kwargs.contours) layerProps.contours = kwargs.contours;
    const layer = new ContourLayer(layerProps as any);
    this.deckLayers.set(id, layer);
    this.updateDeckOverlay();
  }

  private async handleAddScreenGridLayer(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const [, { ScreenGridLayer }] = await Promise.all([
      this.initializeDeckOverlay(),
      import('@deck.gl/aggregation-layers'),
    ]);
    if (this.destroyed || !this.map) return;
    const id = (kwargs.id as string) || `screengrid-${++this.fallbackIdCounter}`;
    const data = kwargs.data as unknown[];
    const layerProps: Record<string, unknown> = {
      id,
      data,
      pickable: kwargs.pickable !== false,
      opacity: (kwargs.opacity as number) ?? 0.8,
      cellSizePixels: (kwargs.cellSizePixels as number) ?? 50,
      getPosition: this.makeDeckAccessor(
        kwargs.getPosition,
        'coordinates',
        (d: any) => d.coordinates || d.position || [d.lng || d.longitude, d.lat || d.latitude],
      ),
      getWeight: this.makeDeckAccessor(kwargs.getWeight, 'weight', () => 1),
    };
    if (kwargs.colorRange) layerProps.colorRange = kwargs.colorRange;
    const layer = new ScreenGridLayer(layerProps as any);
    this.deckLayers.set(id, layer);
    this.updateDeckOverlay();
  }

  private async handleAddTripsLayer(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const [, { TripsLayer }] = await Promise.all([
      this.initializeDeckOverlay(),
      import('@deck.gl/geo-layers'),
    ]);
    if (this.destroyed || !this.map) return;
    const id = (kwargs.id as string) || `trips-${++this.fallbackIdCounter}`;
    const data = kwargs.data as unknown[];
    const layer = new TripsLayer({
      id,
      data,
      pickable: kwargs.pickable !== false,
      opacity: (kwargs.opacity as number) ?? 0.8,
      widthMinPixels: (kwargs.widthMinPixels as number) ?? 2,
      trailLength: (kwargs.trailLength as number) ?? 180,
      currentTime: (kwargs.currentTime as number) ?? 0,
      fadeTrail: kwargs.fadeTrail !== false,
      jointRounded: (kwargs.jointRounded as boolean) ?? true,
      capRounded: (kwargs.capRounded as boolean) ?? true,
      getPath: this.makeDeckAccessor(kwargs.getPath, 'waypoints', (d: any) => d.waypoints || d.path),
      getTimestamps: this.makeDeckAccessor(kwargs.getTimestamps, 'timestamps', (d: any) => d.timestamps),
      getColor: this.makeDeckAccessor(kwargs.getColor ?? kwargs.color, 'color', () => [253, 128, 93]),
    } as any);
    this.deckLayers.set(id, layer);
    this.updateDeckOverlay();
  }

  private async handleAddLineLayer(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const [, { LineLayer }] = await Promise.all([
      this.initializeDeckOverlay(),
      import('@deck.gl/layers'),
    ]);
    if (this.destroyed || !this.map) return;
    const id = (kwargs.id as string) || `line-${++this.fallbackIdCounter}`;
    const data = kwargs.data as unknown[];
    const layer = new LineLayer({
      id,
      data,
      pickable: kwargs.pickable !== false,
      opacity: (kwargs.opacity as number) ?? 0.8,
      widthMinPixels: (kwargs.widthMinPixels as number) ?? 1,
      getSourcePosition: this.makeDeckAccessor(kwargs.getSourcePosition, 'source', (d: any) => d.source || d.from),
      getTargetPosition: this.makeDeckAccessor(kwargs.getTargetPosition, 'target', (d: any) => d.target || d.to),
      getColor: this.makeDeckAccessor(kwargs.getColor ?? kwargs.color, 'color', () => [51, 136, 255, 200]),
      getWidth: this.makeDeckAccessor(kwargs.getWidth ?? kwargs.width, 'width', () => 1),
    } as any);
    this.deckLayers.set(id, layer);
    this.updateDeckOverlay();
  }

  private handleAddDeckGLLayer(args: unknown[], kwargs: Record<string, unknown>): void | Promise<void> {
    const layerType = kwargs.layerType as string;
    const handlerMap: Record<string, (a: unknown[], k: Record<string, unknown>) => void | Promise<void>> = {
      ScatterplotLayer: this.handleAddScatterplotLayer.bind(this),
      ArcLayer: this.handleAddArcLayer.bind(this),
      PathLayer: this.handleAddPathLayer.bind(this),
      PolygonLayer: this.handleAddPolygonLayer.bind(this),
      HexagonLayer: this.handleAddHexagonLayer.bind(this),
      HeatmapLayer: this.handleAddHeatmapLayer.bind(this),
      GridLayer: this.handleAddGridLayer.bind(this),
      IconLayer: this.handleAddIconLayer.bind(this),
      TextLayer: this.handleAddTextLayer.bind(this),
      GeoJsonLayer: this.handleAddGeoJsonLayer.bind(this),
      ContourLayer: this.handleAddContourLayer.bind(this),
      ScreenGridLayer: this.handleAddScreenGridLayer.bind(this),
      PointCloudLayer: this.handleAddPointCloudLayer.bind(this),
      TripsLayer: this.handleAddTripsLayer.bind(this),
      LineLayer: this.handleAddLineLayer.bind(this),
      BitmapLayer: this.handleAddBitmapLayer.bind(this),
      ColumnLayer: this.handleAddColumnLayer.bind(this),
      GridCellLayer: this.handleAddGridCellLayer.bind(this),
      SolidPolygonLayer: this.handleAddSolidPolygonLayer.bind(this),
    };
    const handler = handlerMap[layerType];
    if (handler) return handler(args, kwargs);
  }

  private handleRemoveDeckLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = (args[0] as string) || (kwargs.id as string);
    if (id) {
      this.deckLayers.delete(id);
      this.updateDeckOverlay();
    }
  }

  private handleSetDeckLayerVisibility(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = (args[0] as string) || (kwargs.id as string);
    const visible = (args[1] as boolean) ?? (kwargs.visible as boolean) ?? true;
    if (!id) return;
    const layer = this.deckLayers.get(id) as { clone?: (p: Record<string, unknown>) => unknown } | undefined;
    if (layer?.clone) {
      this.deckLayers.set(id, layer.clone({ visible }));
      this.updateDeckOverlay();
    }
  }

  private async handleAddBitmapLayer(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const [, { BitmapLayer }] = await Promise.all([
      this.initializeDeckOverlay(),
      import('@deck.gl/layers'),
    ]);
    if (this.destroyed || !this.map) return;
    const id = (kwargs.id as string) || `bitmap-${++this.fallbackIdCounter}`;
    const layer = new BitmapLayer({
      id,
      image: kwargs.image as string,
      bounds: kwargs.bounds as [number, number, number, number],
      opacity: (kwargs.opacity as number) ?? 1,
      visible: kwargs.visible !== false,
      pickable: (kwargs.pickable as boolean) ?? false,
      desaturate: (kwargs.desaturate as number) ?? 0,
      transparentColor: (kwargs.transparentColor as [number, number, number, number]) ?? [0, 0, 0, 0],
      tintColor: (kwargs.tintColor as [number, number, number]) ?? [255, 255, 255],
    });
    this.deckLayers.set(id, layer);
    this.updateDeckOverlay();
  }

  private async handleAddColumnLayer(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const [, { ColumnLayer }] = await Promise.all([
      this.initializeDeckOverlay(),
      import('@deck.gl/layers'),
    ]);
    if (this.destroyed || !this.map) return;
    const id = (kwargs.id as string) || `column-${++this.fallbackIdCounter}`;
    const data = kwargs.data as unknown[];
    const layer = new ColumnLayer({
      id,
      data,
      pickable: kwargs.pickable !== false,
      opacity: (kwargs.opacity as number) ?? 0.8,
      radius: (kwargs.radius as number) ?? 1000,
      diskResolution: (kwargs.diskResolution as number) ?? 20,
      elevationScale: (kwargs.elevationScale as number) ?? 1,
      coverage: (kwargs.coverage as number) ?? 1,
      extruded: kwargs.extruded !== false,
      filled: kwargs.filled !== false,
      stroked: (kwargs.stroked as boolean) ?? false,
      wireframe: (kwargs.wireframe as boolean) ?? false,
      getPosition: this.makeDeckAccessor(
        kwargs.getPosition,
        'coordinates',
        (d: any) => d.coordinates || d.position || [d.lng || d.longitude, d.lat || d.latitude],
      ),
      getElevation: this.makeDeckAccessor(kwargs.getElevation ?? kwargs.elevation, 'elevation', () => 1000),
      getFillColor: this.makeDeckAccessor(kwargs.getFillColor ?? kwargs.fillColor, 'fillColor', () => [51, 136, 255, 200]),
      getLineColor: this.makeDeckAccessor(kwargs.getLineColor ?? kwargs.lineColor, 'lineColor', () => [0, 0, 0, 255]),
    } as any);
    this.deckLayers.set(id, layer);
    this.updateDeckOverlay();
  }

  private async handleAddGridCellLayer(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const [, { GridCellLayer }] = await Promise.all([
      this.initializeDeckOverlay(),
      import('@deck.gl/layers'),
    ]);
    if (this.destroyed || !this.map) return;
    const id = (kwargs.id as string) || `gridcell-${++this.fallbackIdCounter}`;
    const data = kwargs.data as unknown[];
    const layer = new GridCellLayer({
      id,
      data,
      pickable: kwargs.pickable !== false,
      opacity: (kwargs.opacity as number) ?? 0.8,
      cellSize: (kwargs.cellSize as number) ?? 200,
      coverage: (kwargs.coverage as number) ?? 1,
      elevationScale: (kwargs.elevationScale as number) ?? 1,
      extruded: kwargs.extruded !== false,
      getPosition: this.makeDeckAccessor(
        kwargs.getPosition,
        'coordinates',
        (d: any) => d.coordinates || d.position || [d.lng || d.longitude, d.lat || d.latitude],
      ),
      getElevation: this.makeDeckAccessor(kwargs.getElevation ?? kwargs.elevation, 'elevation', () => 1000),
      getFillColor: this.makeDeckAccessor(kwargs.getFillColor ?? kwargs.getColor ?? kwargs.color, 'color', () => [51, 136, 255, 200]),
    } as any);
    this.deckLayers.set(id, layer);
    this.updateDeckOverlay();
  }

  private async handleAddSolidPolygonLayer(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const [, { SolidPolygonLayer }] = await Promise.all([
      this.initializeDeckOverlay(),
      import('@deck.gl/layers'),
    ]);
    if (this.destroyed || !this.map) return;
    const id = (kwargs.id as string) || `solidpolygon-${++this.fallbackIdCounter}`;
    const data = kwargs.data as unknown[];
    const layer = new SolidPolygonLayer({
      id,
      data,
      pickable: kwargs.pickable !== false,
      opacity: (kwargs.opacity as number) ?? 0.8,
      filled: kwargs.filled !== false,
      extruded: (kwargs.extruded as boolean) ?? false,
      wireframe: (kwargs.wireframe as boolean) ?? false,
      elevationScale: (kwargs.elevationScale as number) ?? 1,
      getPolygon: this.makeDeckAccessor(kwargs.getPolygon, 'polygon', (d: any) => d.polygon || d.coordinates),
      getFillColor: this.makeDeckAccessor(kwargs.getFillColor ?? kwargs.fillColor, 'fillColor', () => [51, 136, 255, 180]),
      getLineColor: this.makeDeckAccessor(kwargs.getLineColor ?? kwargs.lineColor, 'lineColor', () => [0, 0, 0, 255]),
      getElevation: this.makeDeckAccessor(kwargs.getElevation ?? kwargs.elevation, 'elevation', () => 0),
    } as any);
    this.deckLayers.set(id, layer);
    this.updateDeckOverlay();
  }

  // -------------------------------------------------------------------------
  // Native Mapbox feature handlers
  // -------------------------------------------------------------------------

  private handleSetProjection(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const projection = (kwargs.projection as string) || (args[0] as string) || 'mercator';
    try {
      this.map.setProjection({ type: projection } as unknown as mapboxgl.ProjectionSpecification);
      this.currentProjection = projection;
    } catch {
      // Ignore
    }
  }

  private handleUpdateGeoJSONSource(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const sourceId = (kwargs.sourceId as string) || (args[0] as string);
    const data = kwargs.data;
    if (!sourceId) return;
    let source = this.map.getSource(sourceId) as mapboxgl.GeoJSONSource;
    if (!source && !sourceId.endsWith('-source')) {
      source = this.map.getSource(sourceId + '-source') as mapboxgl.GeoJSONSource;
    }
    if (source?.setData) source.setData(data as GeoJSON.GeoJSON);
  }

  private handleAddMapImage(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const name = (kwargs.name as string) || (args[0] as string);
    const url = (kwargs.url as string) || (args[1] as string);
    if (!name || !url) return;
    this.map.loadImage(url, (err, image) => {
      if (err) {
        console.warn('Failed to load image:', err);
        return;
      }
      if (image && !this.map!.hasImage(name)) {
        this.map!.addImage(name, image);
      }
    });
  }

  private handleAddTooltip(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const layerId = kwargs.layerId as string;
    const template = (kwargs.template as string) || '';
    const properties = kwargs.properties as string[] | undefined;
    if (!layerId) return;

    const old = this.tooltipLayerHandlers.get(layerId);
    if (old) {
      this.map.off('mousemove', layerId, old.mousemove);
      this.map.off('mouseleave', layerId, old.mouseleave);
      old.popup.remove();
      this.tooltipLayerHandlers.delete(layerId);
    }

    const popup = new this.gl.Popup({ closeButton: false, closeOnClick: false });
    const handler = (e: mapboxgl.MapMouseEvent & { features?: GeoJSON.Feature[] }) => {
      if (!e.features?.length) {
        popup.remove();
        return;
      }
      const props = e.features[0].properties || {};
      let html: string;
      if (template) {
        html = sanitizeHtml(
          template.replace(/\{(\w+)\}/g, (_, k) =>
            props[k] !== undefined ? escapeHtml(props[k]) : '',
          ),
          { allowSafeStyle: true },
        );
      } else if (properties && properties.length > 0) {
        html = properties
          .map((p) => `<b>${escapeHtml(p)}:</b> ${props[p] !== undefined ? escapeHtml(props[p]) : 'N/A'}`)
          .join('<br>');
      } else {
        html = Object.entries(props)
          .map(([k, v]) => `<b>${escapeHtml(k)}:</b> ${escapeHtml(v)}`)
          .join('<br>');
      }
      popup.setLngLat(e.lngLat).setHTML(`<div style="font-size:12px">${html}</div>`).addTo(this.map!);
    };
    const leaveHandler = () => {
      popup.remove();
    };
    this.map.on('mousemove', layerId, handler);
    this.map.on('mouseleave', layerId, leaveHandler);
    this.tooltipLayerHandlers.set(layerId, { mousemove: handler, mouseleave: leaveHandler, popup });
  }

  private handleRemoveTooltip(args: unknown[], kwargs: Record<string, unknown>): void {
    const layerId = kwargs.layerId as string;
    if (layerId && this.tooltipLayerHandlers.has(layerId)) {
      const entry = this.tooltipLayerHandlers.get(layerId)!;
      this.map?.off('mousemove', layerId, entry.mousemove);
      this.map?.off('mouseleave', layerId, entry.mouseleave);
      entry.popup.remove();
      this.tooltipLayerHandlers.delete(layerId);
    }
  }

  private handleAddCoordinatesControl(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const position = this.normalizeCornerPosition(kwargs.position, 'bottom-left');
    if (this.coordinatesControl) {
      this.coordinatesControl.remove();
      if (this.coordinatesHandler) this.map.off('mousemove', this.coordinatesHandler);
    }
    const div = document.createElement('div');
    div.className = 'mapboxgl-ctrl mapboxgl-ctrl-group anymap-coordinates';
    div.style.cssText = 'padding:4px 8px;font-size:11px;font-family:monospace;background:rgba(255,255,255,0.9);';
    div.textContent = 'Lng: 0.0000, Lat: 0.0000';
    const precision = (kwargs.precision as number) ?? 4;
    const handler = (e: mapboxgl.MapMouseEvent) => {
      div.textContent = `Lng: ${e.lngLat.lng.toFixed(precision)}, Lat: ${e.lngLat.lat.toFixed(precision)}`;
    };
    this.map.on('mousemove', handler);
    this.coordinatesHandler = handler;
    this.map.getContainer().querySelector(`.mapboxgl-ctrl-${position}`)?.appendChild(div);
    this.coordinatesControl = div;
  }

  private handleRemoveCoordinatesControl(_args: unknown[], _kwargs: Record<string, unknown>): void {
    if (this.coordinatesControl) {
      this.coordinatesControl.remove();
      this.coordinatesControl = null;
    }
    if (this.coordinatesHandler) {
      this.map?.off('mousemove', this.coordinatesHandler);
      this.coordinatesHandler = null;
    }
  }

  private handleAddTimeSlider(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const layerId = kwargs.layerId as string;
    const property = kwargs.property as string;
    const min = (kwargs.min as number) ?? 0;
    const max = (kwargs.max as number) ?? 100;
    const _step = (kwargs.step as number) ?? 1;
    const position = this.normalizeCornerPosition(kwargs.position, 'bottom-left');

    this.handleRemoveTimeSlider([], {});

    const container = document.createElement('div');
    container.className = 'mapboxgl-ctrl anymap-time-slider';
    container.style.cssText = 'padding:10px;background:rgba(255,255,255,0.95);min-width:250px;';

    const label = document.createElement('div');
    label.textContent = `${kwargs.label || 'Time'}: ${min}`;

    const slider = document.createElement('input');
    slider.type = 'range';
    slider.min = String(min);
    slider.max = String(max);
    slider.value = String(min);
    slider.addEventListener('input', () => {
      const val = Number(slider.value);
      label.textContent = `${kwargs.label || 'Time'}: ${val}`;
      if (layerId && property) this.map?.setFilter(layerId, ['<=', property, val]);
    });

    container.appendChild(label);
    container.appendChild(slider);
    this.map.getContainer().querySelector(`.mapboxgl-ctrl-${position}`)?.appendChild(container);
    this.timeSliderContainer = container;
  }

  private handleRemoveTimeSlider(_args: unknown[], _kwargs: Record<string, unknown>): void {
    if (this.timeSliderContainer) {
      this.timeSliderContainer.remove();
      this.timeSliderContainer = null;
    }
  }

  private handleAddSwipeMap(args: unknown[], kwargs: Record<string, unknown>): void {
    this.handleAddSplitMap(args, kwargs);
  }

  private handleRemoveSwipeMap(args: unknown[], kwargs: Record<string, unknown>): void {
    this.handleRemoveSplitMap(args, kwargs);
  }

  private handleAddOpacitySlider(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const layerId = kwargs.layerId as string;
    const position = this.normalizeCornerPosition(kwargs.position, 'top-right');
    if (!layerId) return;

    this.handleRemoveOpacitySlider([], { layerId });

    const container = document.createElement('div');
    container.className = 'mapboxgl-ctrl anymap-opacity-slider';
    container.style.cssText = 'padding:8px;background:rgba(255,255,255,0.95);min-width:150px;';

    let initialPct = 100;
    const existingLayer = this.map.getLayer(layerId);
    if (existingLayer) {
      const ltype = (existingLayer as { type?: string })?.type;
      const lprop =
        ltype === 'raster'
          ? 'raster-opacity'
          : ltype === 'fill'
            ? 'fill-opacity'
            : ltype === 'line'
              ? 'line-opacity'
              : ltype === 'circle'
                ? 'circle-opacity'
                : null;
      const currentVal =
        lprop && typeof this.map.getPaintProperty === 'function'
          ? this.map.getPaintProperty(layerId, lprop)
          : undefined;
      if (typeof currentVal === 'number' && Number.isFinite(currentVal)) {
        initialPct = Math.round(Math.max(0, Math.min(1, currentVal)) * 100);
      }
    }

    const label = document.createElement('div');
    label.textContent = `${kwargs.label || layerId}: ${initialPct}%`;

    const slider = document.createElement('input');
    slider.type = 'range';
    slider.min = '0';
    slider.max = '100';
    slider.value = String(initialPct);
    slider.addEventListener('input', () => {
      const opacity = Number(slider.value) / 100;
      label.textContent = `${kwargs.label || layerId}: ${slider.value}%`;
      if (this.map?.getLayer(layerId)) {
        const layer = this.map.getLayer(layerId);
        const type = (layer as { type?: string })?.type;
        const prop = type === 'raster' ? 'raster-opacity' : type === 'fill' ? 'fill-opacity' : type === 'line' ? 'line-opacity' : type === 'circle' ? 'circle-opacity' : null;
        if (prop) this.map.setPaintProperty(layerId, prop, opacity);
      }
    });

    container.appendChild(label);
    container.appendChild(slider);
    this.map.getContainer().querySelector(`.mapboxgl-ctrl-${position}`)?.appendChild(container);
    this.opacitySliderContainer.set(layerId, container);
  }

  private handleRemoveOpacitySlider(args: unknown[], kwargs: Record<string, unknown>): void {
    const layerId = kwargs.layerId as string;
    const el = this.opacitySliderContainer.get(layerId);
    if (el) {
      el.remove();
      this.opacitySliderContainer.delete(layerId);
    }
  }

  private handleAddStyleSwitcher(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const styles = kwargs.styles as Record<string, string>;
    const position = this.normalizeCornerPosition(kwargs.position, 'top-right');
    if (!styles || !Object.keys(styles).length) return;
    this.handleRemoveStyleSwitcher([], {});

    const container = document.createElement('div');
    container.className = 'mapboxgl-ctrl anymap-style-switcher';
    const select = document.createElement('select');
    for (const [name, url] of Object.entries(styles)) {
      const opt = document.createElement('option');
      opt.value = url;
      opt.textContent = name;
      select.appendChild(opt);
    }
    select.addEventListener('change', () => {
      this.applyStyleChange(select.value);
      this.model.set('style', select.value);
      this.model.save_changes();
    });
    container.appendChild(select);
    this.map.getContainer().querySelector(`.mapboxgl-ctrl-${position}`)?.appendChild(container);
    this.styleSwitcherContainer = container;
  }

  private handleRemoveStyleSwitcher(_args: unknown[], _kwargs: Record<string, unknown>): void {
    if (this.styleSwitcherContainer) {
      this.styleSwitcherContainer.remove();
      this.styleSwitcherContainer = null;
    }
  }

  private getVisibleFeaturesCollection(layers?: string[]): FeatureCollection {
    if (!this.map) {
      return { type: 'FeatureCollection', features: [] };
    }
    const canvas = this.map.getCanvas();
    const bbox: [mapboxgl.PointLike, mapboxgl.PointLike] = canvas
      ? [[0, 0], [canvas.width, canvas.height]]
      : [[0, 0], [256, 256]];
    const features = layers
      ? this.map.queryRenderedFeatures(bbox, { layers })
      : this.map.queryRenderedFeatures(bbox);
    return {
      type: 'FeatureCollection',
      features: features.map((f) => ({
        type: 'Feature' as const,
        geometry: f.geometry,
        properties: f.properties,
      })),
    };
  }

  private getLayerDataCollection(sourceId: string): FeatureCollection {
    if (!this.map) {
      return { type: 'FeatureCollection', features: [] };
    }
    const resolvedSourceId = this.resolveSourceId(sourceId);
    if (!resolvedSourceId) {
      return { type: 'FeatureCollection', features: [] };
    }
    const layer = this.map.getLayer(sourceId) as
      | ({ 'source-layer'?: string; sourceLayer?: string } & Record<string, unknown>)
      | undefined;
    const sourceLayer =
      (typeof layer?.['source-layer'] === 'string' && layer['source-layer']) ||
      (typeof layer?.sourceLayer === 'string' && layer.sourceLayer) ||
      undefined;
    let features: GeoJSON.Feature[] = [];
    try {
      features = sourceLayer
        ? this.map.querySourceFeatures(resolvedSourceId, { sourceLayer })
        : this.map.querySourceFeatures(resolvedSourceId);
    } catch {
      features = [];
    }
    return {
      type: 'FeatureCollection',
      features: features.map((f) => ({
        type: 'Feature' as const,
        geometry: f.geometry,
        properties: f.properties,
      })),
    };
  }

  private handleGetVisibleFeatures(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const layers = kwargs.layers as string[] | undefined;
    const geojson = this.getVisibleFeaturesCollection(layers);
    this.model.set('_queried_features', { type: 'visible_features', data: geojson });
    this.model.save_changes();
  }

  private handleGetLayerData(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const sourceId = kwargs.sourceId as string;
    if (!sourceId) return;
    const geojson = this.getLayerDataCollection(sourceId);
    this.model.set('_queried_features', { type: 'layer_data', sourceId, data: geojson });
    this.model.save_changes();
  }

  // -------------------------------------------------------------------------
  // LiDAR layer handlers (maplibre-gl-lidar)
  // -------------------------------------------------------------------------

  private async handleAddLidarControl(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;

    if (this.lidarControl) {
      console.warn('LiDAR control already exists');
      return;
    }

    const { LidarControl } = await import('maplibre-gl-lidar');
    if (this.destroyed || !this.map || this.lidarControl) return;

    const options = {
      position: (kwargs.position as string) || 'top-right',
      collapsed: kwargs.collapsed !== false,
      title: (kwargs.title as string) || 'LiDAR Viewer',
      panelWidth: (kwargs.panelWidth as number) || 365,
      panelMaxHeight: (kwargs.panelMaxHeight as number) || 600,
      pointSize: (kwargs.pointSize as number) || 2,
      opacity: (kwargs.opacity as number | null | undefined) ?? 1.0,
      colorScheme: (kwargs.colorScheme as string) || 'elevation',
      usePercentile: kwargs.usePercentile !== false,
      pointBudget: (kwargs.pointBudget as number) || 1000000,
      pickable: kwargs.pickable === true,
      autoZoom: kwargs.autoZoom !== false,
      copcLoadingMode: kwargs.copcLoadingMode as 'full' | 'dynamic' | undefined,
      streamingPointBudget: (kwargs.streamingPointBudget as number) || 5000000,
    };

    // LidarControl works with both MapLibre and Mapbox GL JS
    this.lidarControl = new LidarControl(options as LidarControlOptions);
    this.map.addControl(
      this.lidarControl as unknown as mapboxgl.IControl,
      options.position as ControlPosition
    );

    this.lidarControl.on('load', (event) => {
      const info = event.pointCloud as { id: string; name: string; pointCount: number; source?: string } | undefined;
      if (info && 'name' in info) {
        this.lidarLayers.set(info.id, info.source || '');
        this.sendEvent('lidar:load', { id: info.id, name: info.name, pointCount: info.pointCount });
      }
    });

    this.lidarControl.on('unload', (event) => {
      const pointCloud = event.pointCloud as { id: string } | undefined;
      if (pointCloud) {
        this.lidarLayers.delete(pointCloud.id);
        this.sendEvent('lidar:unload', { id: pointCloud.id });
      }
    });
  }

  private async handleAddLidarLayer(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;

    const source = kwargs.source as string;
    const name = (kwargs.name as string) || `lidar-${Date.now()}`;
    const isBase64 = kwargs.isBase64 === true;

    if (!source) {
      console.error('LiDAR layer requires a source URL or base64 data');
      return;
    }

    if (!this.lidarControl) {
      const { LidarControl } = await import('maplibre-gl-lidar');
      if (this.destroyed || !this.map) return;
      if (!this.lidarControl) {
        this.lidarControl = new LidarControl({
          collapsed: true,
          position: 'top-right',
          pointSize: (kwargs.pointSize as number) || 2,
          opacity: (kwargs.opacity as number | null | undefined) ?? 1.0,
          colorScheme: (kwargs.colorScheme as string) || 'elevation',
          usePercentile: kwargs.usePercentile !== false,
          pointBudget: (kwargs.pointBudget as number) || 1000000,
          pickable: kwargs.pickable !== false,
          autoZoom: kwargs.autoZoom !== false,
        } as LidarControlOptions);

        this.map.addControl(this.lidarControl as unknown as mapboxgl.IControl, 'top-right');

        this.lidarControl.on('load', (event) => {
          const info = event.pointCloud as { id: string; name: string; pointCount: number; source?: string } | undefined;
          if (info && 'name' in info) {
            this.lidarLayers.set(info.id, info.source || '');
            this.sendEvent('lidar:load', { id: info.id, name: info.name, pointCount: info.pointCount });
          }
        });

        this.lidarControl.on('unload', (event) => {
          const pointCloud = event.pointCloud as { id: string } | undefined;
          if (pointCloud) {
            this.lidarLayers.delete(pointCloud.id);
            this.sendEvent('lidar:unload', { id: pointCloud.id });
          }
        });
      }
    }

    if (kwargs.colorScheme) {
      this.lidarControl.setColorScheme(kwargs.colorScheme as LidarColorScheme);
    }
    if (kwargs.pointSize !== undefined) {
      this.lidarControl.setPointSize(kwargs.pointSize as number);
    }
    if (kwargs.opacity !== undefined) {
      this.lidarControl.setOpacity(kwargs.opacity as number);
    }
    if (kwargs.pickable !== undefined) {
      this.lidarControl.setPickable(kwargs.pickable as boolean);
    }

    const loadOptions = {
      id: name,
      name: (kwargs.filename as string) || name,
    };

    if (isBase64) {
      const binaryString = atob(source);
      const bytes = new Uint8Array(binaryString.length);
      for (let i = 0; i < binaryString.length; i++) {
        bytes[i] = binaryString.charCodeAt(i);
      }
      const arrayBuffer = bytes.buffer;

      const streamingMode = kwargs.streamingMode !== false;
      if (streamingMode) {
        this.lidarControl.loadPointCloudStreaming(arrayBuffer, loadOptions as any);
      } else {
        this.lidarControl.loadPointCloud(arrayBuffer, loadOptions as any);
      }
    } else {
      const streamingMode = kwargs.streamingMode !== false;
      if (streamingMode) {
        this.lidarControl.loadPointCloudStreaming(source, loadOptions as any);
      } else {
        this.lidarControl.loadPointCloud(source, loadOptions as any);
      }
    }

    this.lidarLayers.set(name, source);
  }

  private handleRemoveLidarLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.lidarControl) return;

    const id = kwargs.id as string;
    if (id) {
      this.lidarControl.unloadPointCloud(id);
      this.lidarLayers.delete(id);
    } else {
      this.lidarControl.unloadPointCloud();
      this.lidarLayers.clear();
    }
  }

  private handleSetLidarColorScheme(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.lidarControl) return;
    const colorScheme = kwargs.colorScheme as string;
    if (colorScheme) {
      this.lidarControl.setColorScheme(colorScheme as LidarColorScheme);
    }
  }

  private handleSetLidarPointSize(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.lidarControl) return;
    const pointSize = kwargs.pointSize as number;
    if (pointSize !== undefined) {
      this.lidarControl.setPointSize(pointSize);
    }
  }

  private handleSetLidarOpacity(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.lidarControl) return;
    const opacity = kwargs.opacity as number;
    if (opacity !== undefined) {
      this.lidarControl.setOpacity(opacity);
    }
  }

  // -------------------------------------------------------------------------
  // PMTiles, maplibre-gl-components, clustering, choropleth, 3D buildings
  // -------------------------------------------------------------------------

  /**
   * Generate visually distinct colors using evenly spaced HSL hues.
   */
  private generateDistinctColors(count: number): string[] {
    const colors: string[] = [];
    for (let i = 0; i < count; i++) {
      const hue = (i * 360 / count) % 360;
      const saturation = 65 + (i % 3) * 10;
      const lightness = 45 + (i % 2) * 10;
      colors.push(`hsl(${hue}, ${saturation}%, ${lightness}%)`);
    }
    return colors;
  }

  /**
   * Map geometry type string to Mapbox layer type.
   */
  private geometryToLayerType(geometryType: string): 'fill' | 'line' | 'circle' | 'symbol' {
    const lower = geometryType.toLowerCase();
    if (lower.includes('polygon')) return 'fill';
    if (lower.includes('line')) return 'line';
    if (lower.includes('point')) return 'circle';
    return 'fill';
  }

  /**
   * Infer layer type from a source layer name when geometry_type is missing.
   */
  private inferLayerTypeFromName(layerName: string): 'fill' | 'line' | 'circle' | 'symbol' {
    const lower = layerName.toLowerCase();
    const linePatterns = [
      'road', 'street', 'highway', 'path', 'route', 'rail',
      'transit', 'boundary', 'boundaries', 'border',
      'river', 'stream', 'canal', 'waterway',
      'line', 'edge', 'track', 'ferry', 'bridge', 'tunnel',
      'physical_line', 'transportation',
    ];
    const pointPatterns = [
      'poi', 'pois', 'point', 'place', 'places', 'marker',
      'stop', 'station', 'node', 'peak', 'city', 'town',
      'village', 'label', 'symbol', 'icon', 'address',
      'physical_point', 'mountain_peak',
    ];
    for (const pattern of linePatterns) {
      if (lower === pattern || lower.includes(pattern)) return 'line';
    }
    for (const pattern of pointPatterns) {
      if (lower === pattern || lower.includes(pattern)) return 'circle';
    }
    return 'fill';
  }

  private async handleAddPMTilesLayer(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const url = kwargs.url as string;
    const layerId = (kwargs.id as string) || `pmtiles-${Date.now()}`;
    const sourceType = (kwargs.sourceType as string) || 'vector';
    const opacity = (kwargs.opacity as number) ?? 1;
    const visible = kwargs.visible !== false;
    const style = (kwargs.style as Record<string, unknown>) || {};
    const fitBounds = kwargs.fitBounds === true;
    const pmtilesUrl = url.startsWith('pmtiles://') ? url : `pmtiles://${url}`;
    const sourceId = `${layerId}-source`;

    try {
      if (!this.map.getSource(sourceId)) {
        const pmtilesSourceConfig = { type: sourceType as 'vector' | 'raster', url: pmtilesUrl };
        this.map.addSource(sourceId, pmtilesSourceConfig);
        this.stateManager.addSource(sourceId, pmtilesSourceConfig as unknown as SourceConfig);
      }

      const hasUserStyle = Object.keys(style).length > 0;
      const popupConfig = kwargs.popup as Record<string, unknown> | null;

      if (sourceType === 'vector' && !hasUserStyle) {
        // Auto-discovery mode
        const prefix = (kwargs.prefix as string) ?? '';
        const opToken = this.beginAsyncLayerOp(layerId);
        await this.autoDiscoverPMTilesLayers(
          url,
          layerId,
          sourceId,
          opacity,
          visible,
          fitBounds,
          prefix,
          popupConfig,
          opToken,
          kwargs.beforeId,
        );
      } else if (!this.map.getLayer(layerId)) {
        const layerType = sourceType === 'vector' ? ((style.type as string) || 'fill') : 'raster';
        const { paint: extractedPaint, layout: extractedLayout } = this.extractPaintAndLayoutFromStyle(style, layerType);

        const defaultLayout: Record<string, unknown> = {
          visibility: visible ? 'visible' : 'none',
        };
        if (layerType === 'symbol') {
          if (!extractedLayout['text-field'] && !extractedLayout['icon-image']) {
            defaultLayout['text-field'] = ['get', 'name'];
          }
          if (!extractedLayout['text-size']) {
            defaultLayout['text-size'] = 12;
          }
        }

        let defaultPaint: Record<string, unknown> = {};
        if (sourceType === 'vector') {
          if (layerType === 'symbol') {
            defaultPaint = { 'text-color': '#3388ff', 'text-opacity': opacity, 'text-halo-color': '#ffffff', 'text-halo-width': 1 };
          } else {
            defaultPaint = { 'fill-color': '#3388ff', 'fill-opacity': opacity };
          }
        } else {
          defaultPaint = { 'raster-opacity': opacity };
        }

        const layerConfig: Record<string, unknown> = {
          id: layerId,
          type: layerType,
          source: sourceId,
          layout: { ...defaultLayout, ...extractedLayout },
          paint: { ...defaultPaint, ...extractedPaint },
        };
        if (style['source-layer']) {
          layerConfig['source-layer'] = style['source-layer'];
        }
        const beforeId = this.resolveBeforeId(kwargs.beforeId);
        this.map.addLayer(layerConfig as mapboxgl.AnyLayer, beforeId);
        this.stateManager.addLayer(layerId, layerConfig as unknown as LayerConfig, beforeId);

        if (popupConfig?.enabled && sourceType === 'vector') {
          this.registerPMTilesPopup(layerId, layerId, popupConfig);
        }

        if (fitBounds) {
          loadPMTiles()
            .then(({ PMTiles }) => new PMTiles(url).getHeader())
            .then(header => {
              if (this.map) {
                this.map.fitBounds(
                  [[header.minLon, header.minLat], [header.maxLon, header.maxLat]],
                  { padding: 50, duration: 1000 },
                );
              }
            }).catch(err => {
              console.warn(`[anymap-ts] Could not fetch PMTiles header for fitBounds:`, err);
            });
        }
      }
    } catch (error) {
      console.error(`[anymap-ts] Error adding PMTiles layer "${layerId}":`, error);
    }
  }

  private extractPaintFromStyle(style: Record<string, unknown>): Record<string, unknown> {
    const paint: Record<string, unknown> = {};
    for (const [key, value] of Object.entries(style)) {
      if (key !== 'type' && key !== 'source-layer') {
        paint[key] = value;
      }
    }
    return paint;
  }

  private extractPaintAndLayoutFromStyle(
    style: Record<string, unknown>,
    layerType: string,
  ): { paint: Record<string, unknown>; layout: Record<string, unknown> } {
    const paint: Record<string, unknown> = {};
    const layout: Record<string, unknown> = {};
    const layoutKeys = [
      'text-field', 'text-size', 'text-font', 'text-anchor',
      'text-offset', 'text-rotate', 'text-max-width',
      'text-allow-overlap', 'text-ignore-placement',
      'text-justify', 'text-letter-spacing', 'text-line-height',
      'text-transform', 'text-padding',
      'icon-image', 'icon-size', 'icon-anchor', 'icon-offset',
      'icon-rotate', 'icon-allow-overlap', 'icon-ignore-placement',
      'icon-padding', 'symbol-placement', 'symbol-spacing',
      'symbol-sort-key',
    ];
    for (const [key, value] of Object.entries(style)) {
      if (key === 'type' || key === 'source-layer') continue;
      if (layerType === 'symbol' && layoutKeys.includes(key)) {
        layout[key] = value;
      } else {
        paint[key] = value;
      }
    }
    return { paint, layout };
  }

  /**
   * Build paint properties for a given layer type.
   */
  private buildPMTilesPaint(
    layerType: 'fill' | 'line' | 'circle' | 'symbol',
    color: string,
    opacity: number,
  ): Record<string, unknown> {
    if (layerType === 'fill') {
      return { 'fill-color': color, 'fill-opacity': opacity * 0.6, 'fill-outline-color': color };
    } else if (layerType === 'line') {
      return { 'line-color': color, 'line-width': 2, 'line-opacity': opacity };
    } else if (layerType === 'symbol') {
      return { 'text-color': color, 'text-opacity': opacity, 'text-halo-color': '#ffffff', 'text-halo-width': 1 };
    }
    return {
      'circle-color': color, 'circle-radius': 2, 'circle-opacity': opacity,
      'circle-stroke-color': color, 'circle-stroke-width': 0.5,
    };
  }

  /**
   * Build layout properties for symbol layers.
   */
  private buildPMTilesSymbolLayout(
    sourceLayerFields: string[],
    visible: boolean,
  ): Record<string, unknown> {
    const layout: Record<string, unknown> = {
      visibility: visible ? 'visible' : 'none',
      'text-size': 12,
      'text-anchor': 'center',
      'text-allow-overlap': false,
    };
    const textFieldCandidates = ['name', 'label', 'text', 'title', 'description'];
    let textField = 'name';
    for (const candidate of textFieldCandidates) {
      if (sourceLayerFields.some(f => f.toLowerCase() === candidate)) {
        textField = sourceLayerFields.find(f => f.toLowerCase() === candidate)!;
        break;
      }
    }
    layout['text-field'] = ['get', textField];
    return layout;
  }

  /**
   * Auto-discover source layers from PMTiles metadata and add a layer
   * for each one with a distinct color. When geometry_type is unknown,
   * adds fill + line + circle sub-layers so all geometries render.
   */
  private async autoDiscoverPMTilesLayers(
    url: string,
    layerId: string,
    sourceId: string,
    opacity: number,
    visible: boolean,
    fitBounds: boolean,
    prefix: string,
    popupConfig?: Record<string, unknown> | null,
    opToken?: number,
    rawBeforeId?: unknown,
  ): Promise<void> {
    if (!this.map) return;

    const { PMTiles } = await loadPMTiles();
    const pmtiles = new PMTiles(url);
    const header = await pmtiles.getHeader();
    if (opToken !== undefined && !this.isAsyncLayerOpActive(layerId, opToken)) return;
    const metadata = await pmtiles.getMetadata() as Record<string, unknown>;
    if (opToken !== undefined && !this.isAsyncLayerOpActive(layerId, opToken)) return;
    if (!this.map || !this.map.getSource(sourceId)) return;

    const tilestats = metadata.tilestats as Record<string, unknown> | undefined;
    const vectorLayers = (
      metadata.vector_layers ||
      (tilestats && tilestats.layers) ||
      []
    ) as Array<{ id: string; geometry_type?: string }>;

    if (vectorLayers.length === 0) {
      console.warn(`[anymap-ts] No vector_layers found in PMTiles metadata for "${layerId}"`);
      return;
    }

    const colors = this.generateDistinctColors(vectorLayers.length);

    // Determine layer type for each source layer. When geometry_type is
    // known, use it; otherwise infer from the layer name.
    const layerEntries = vectorLayers.map((vl, i) => ({
      vl,
      color: colors[i],
      mlType: vl.geometry_type
        ? this.geometryToLayerType(vl.geometry_type)
        : this.inferLayerTypeFromName(vl.id),
    }));

    // Sort so fill renders first, then line, then circle, then symbol (labels on top)
    const renderOrder: Record<string, number> = { fill: 0, line: 1, circle: 2, symbol: 3 };
    layerEntries.sort((a, b) => (renderOrder[a.mlType] ?? 0) - (renderOrder[b.mlType] ?? 0));

    const subLayerIds: string[] = [];
    const beforeId = this.resolveBeforeId(rawBeforeId);

    for (const { vl, color, mlType } of layerEntries) {
      const subLayerId = prefix ? `${prefix}-${vl.id}` : vl.id;

      // For symbol layers, extract field names from metadata to pick a text-field
      const vlFields = (vl as Record<string, unknown>).fields as Record<string, string> | undefined;
      const fieldNames = vlFields ? Object.keys(vlFields) : [];

      const existingSub = this.map.getLayer(subLayerId);
      if (!existingSub) {
        const subLayerConfig = {
          id: subLayerId,
          type: mlType,
          source: sourceId,
          'source-layer': vl.id,
          layout: mlType === 'symbol'
            ? this.buildPMTilesSymbolLayout(fieldNames, visible)
            : { visibility: visible ? 'visible' : 'none' },
          paint: this.buildPMTilesPaint(mlType, color, opacity),
        };
        this.map.addLayer(subLayerConfig as mapboxgl.AnyLayer, beforeId);
        this.stateManager.addLayer(subLayerId, subLayerConfig as unknown as LayerConfig, beforeId);
        subLayerIds.push(subLayerId);
      } else if ((existingSub as { source?: string }).source === sourceId) {
        subLayerIds.push(subLayerId);
      }
    }

    this.pmtilesSubLayers.set(layerId, subLayerIds);

    // Register a single grouped popup for all sub-layers
    if (popupConfig?.enabled) {
      this.registerPMTilesGroupPopup(layerId, subLayerIds, popupConfig);
    }

    if (fitBounds && this.map) {
      this.map.fitBounds(
        [[header.minLon, header.minLat], [header.maxLon, header.maxLat]],
        { padding: 50, duration: 1000 },
      );
    }

    this.sendEvent('pmtiles_layers_discovered', {
      layerId,
      subLayers: layerEntries.map(({ vl, color, mlType }) => {
        const idBase = prefix ? `${prefix}-${vl.id}` : vl.id;
        return {
          id: idBase,
          sourceLayer: vl.id,
          geometryType: vl.geometry_type || 'unknown',
          color,
          type: mlType,
          paint: this.buildPMTilesPaint(mlType, color, opacity),
        };
      }),
    });
  }

  private removePMTilesPopupHandlers(layerId: string): void {
    const popupHandlers = this.pmtilesPopupHandlers.get(layerId);
    if (!popupHandlers) return;
    if (this.map) {
      for (const { event, layer, handler } of popupHandlers) {
        if (layer) {
          this.map.off(
            event as 'click' | 'mouseenter' | 'mouseleave',
            layer,
            handler as (e: mapboxgl.MapLayerMouseEvent) => void,
          );
        } else {
          this.map.off(
            event as 'click',
            handler as (e: mapboxgl.MapMouseEvent) => void,
          );
        }
      }
    }
    this.pmtilesPopupHandlers.delete(layerId);
  }

  private handleRemovePMTilesLayer(args: unknown[], _kwargs: Record<string, unknown>): void {
    const [layerId] = args as [string];
    this.cancelAsyncLayerOp(layerId);
    this.removePMTilesPopupHandlers(layerId);
    if (!this.map) return;
    const sourceId = `${layerId}-source`;

    const subLayerIds = this.pmtilesSubLayers.get(layerId);
    if (subLayerIds) {
      for (const subId of subLayerIds) {
        if (this.map.getLayer(subId)) {
          this.map.removeLayer(subId);
          this.stateManager.removeLayer(subId);
        }
      }
      this.pmtilesSubLayers.delete(layerId);
    } else {
      if (this.map.getLayer(layerId)) {
        this.map.removeLayer(layerId);
        this.stateManager.removeLayer(layerId);
      }
    }

    if (this.map.getSource(sourceId)) {
      this.map.removeSource(sourceId);
      this.stateManager.removeSource(sourceId);
    }
  }

  /**
   * Register a click popup for a PMTiles layer.
   */
  private buildPMTilesPopupHTML(
    props: Record<string, unknown>,
    config: Record<string, unknown>,
  ): string {
    const properties = config.properties as string[] | undefined;
    const template = config.template as string | undefined;

    const popupStyles = `
      <style>
        .anymap-pmtiles-popup table { border-collapse: collapse; font-size: 13px; color: #333; width: 100%; table-layout: fixed; background: #fff !important; border: none !important; margin: 0 !important; }
        .anymap-pmtiles-popup tr { background: #fff !important; }
        .anymap-pmtiles-popup td { padding: 4px 8px !important; border: none !important; border-bottom: 1px solid #eee !important; color: #333 !important; word-break: break-word; overflow-wrap: break-word; background: #fff !important; }
        .anymap-pmtiles-popup tr:last-child td { border-bottom: none !important; }
        .anymap-pmtiles-popup td:first-child { font-weight: 600; color: #222 !important; white-space: nowrap; width: 40%; }
        .anymap-pmtiles-popup td:last-child { color: #444 !important; width: 60%; }
        .anymap-pmtiles-popup .section-header { font-weight: 700; font-size: 13px; color: #111; padding: 6px 8px 4px 8px; text-transform: capitalize; background: #f0f0f0 !important; border-bottom: 1px solid #ddd; }
        .anymap-popup h1, .anymap-popup h2, .anymap-popup h3, .anymap-popup h4 { color: #222; margin: 0 0 8px 0; }
        .anymap-popup p { color: #444; margin: 4px 0; }
      </style>
    `;

    const containerStyle = 'font-size: 13px; color: #333; line-height: 1.4; word-break: break-word; overflow-wrap: break-word;';

    if (template) {
      const replaced = sanitizeHtml(
        template.replace(/\{(\w+)\}/g, (match, key) => {
          return props[key] !== undefined ? escapeHtml(props[key]) : match;
        }),
        { allowSafeStyle: true },
      );
      return `${popupStyles}<div class="anymap-popup" style="${containerStyle}">${replaced}</div>`;
    } else if (properties) {
      const rows = properties
        .filter((key) => props[key] !== undefined)
        .map((key) => `<tr><td>${escapeHtml(key)}</td><td>${escapeHtml(props[key])}</td></tr>`)
        .join('');
      return `${popupStyles}<div class="anymap-pmtiles-popup"><table>${rows}</table></div>`;
    } else {
      const rows = Object.entries(props)
        .map(([key, value]) => `<tr><td>${escapeHtml(key)}</td><td>${escapeHtml(value)}</td></tr>`)
        .join('');
      return `${popupStyles}<div class="anymap-pmtiles-popup"><table>${rows}</table></div>`;
    }
  }

  /**
   * Register a click popup for a single PMTiles layer (non-auto-discovery).
   */
  private registerPMTilesPopup(
    parentLayerId: string,
    targetLayerId: string,
    config: Record<string, unknown>,
  ): void {
    if (!this.map) return;
    this.removePMTilesPopupHandlers(parentLayerId);

    const handlers: Array<{ event: string; layer?: string; handler: (...args: unknown[]) => void }> = [];

    const clickHandler = ((e: mapboxgl.MapLayerMouseEvent) => {
      if (!e.features || e.features.length === 0) return;
      const feature = e.features[0];
      const props = feature.properties || {};
      const content = this.buildPMTilesPopupHTML(props, config);

      new this.gl.Popup({ maxWidth: '320px' })
        .setLngLat(e.lngLat)
        .setHTML(content)
        .addTo(this.map!);
    }) as (...args: unknown[]) => void;
    this.map.on('click', targetLayerId, clickHandler as (e: mapboxgl.MapLayerMouseEvent) => void);
    handlers.push({ event: 'click', layer: targetLayerId, handler: clickHandler });

    const enterHandler = (() => {
      if (this.map) this.map.getCanvas().style.cursor = 'pointer';
    }) as (...args: unknown[]) => void;
    this.map.on('mouseenter', targetLayerId, enterHandler as (e: mapboxgl.MapLayerMouseEvent) => void);
    handlers.push({ event: 'mouseenter', layer: targetLayerId, handler: enterHandler });

    const leaveHandler = (() => {
      if (this.map) this.map.getCanvas().style.cursor = '';
    }) as (...args: unknown[]) => void;
    this.map.on('mouseleave', targetLayerId, leaveHandler as (e: mapboxgl.MapLayerMouseEvent) => void);
    handlers.push({ event: 'mouseleave', layer: targetLayerId, handler: leaveHandler });

    this.pmtilesPopupHandlers.set(parentLayerId, handlers);
  }

  /**
   * Register a single click handler for a group of PMTiles sub-layers.
   * Queries all sub-layers at the click point and combines results into
   * one popup, avoiding stacked popups when layers overlap.
   */
  private registerPMTilesGroupPopup(
    parentLayerId: string,
    subLayerIds: string[],
    config: Record<string, unknown>,
  ): void {
    if (!this.map) return;
    this.removePMTilesPopupHandlers(parentLayerId);

    const handlers: Array<{ event: string; layer?: string; handler: (...args: unknown[]) => void }> = [];

    const clickHandler = ((e: mapboxgl.MapMouseEvent) => {
      if (!this.map) return;

      const allFeatures: Array<{ layer: string; props: Record<string, unknown> }> = [];
      for (const subId of subLayerIds) {
        if (!this.map.getLayer(subId)) continue;
        const features = this.map.queryRenderedFeatures(e.point, { layers: [subId] });
        if (features.length > 0) {
          allFeatures.push({
            layer: (features[0] as any).sourceLayer || subId,
            props: features[0].properties || {},
          });
        }
      }

      if (allFeatures.length === 0) return;

      const sections: string[] = [];

      for (const { layer, props } of allFeatures) {
        const friendlyName = escapeHtml(layer.replace(/[-_]/g, ' '));
        if (allFeatures.length > 1) {
          sections.push(`<div class="section-header">${friendlyName}</div>`);
        }
        sections.push(this.buildPMTilesPopupHTML(props, config));
      }

      const wrapperStyle = 'max-height: 300px; overflow-y: auto;';
      const content = `<div class="anymap-pmtiles-popup" style="${wrapperStyle}">${sections.join('')}</div>`;

      new this.gl.Popup({ maxWidth: '320px' })
        .setLngLat(e.lngLat)
        .setHTML(content)
        .addTo(this.map!);
    }) as (...args: unknown[]) => void;

    this.map.on('click', clickHandler as (e: mapboxgl.MapMouseEvent) => void);
    handlers.push({ event: 'click', handler: clickHandler });

    for (const subId of subLayerIds) {
      const enterHandler = (() => {
        if (this.map) this.map.getCanvas().style.cursor = 'pointer';
      }) as (...args: unknown[]) => void;
      this.map.on('mouseenter', subId, enterHandler as (e: mapboxgl.MapLayerMouseEvent) => void);
      handlers.push({ event: 'mouseenter', layer: subId, handler: enterHandler });

      const leaveHandler = (() => {
        if (this.map) this.map.getCanvas().style.cursor = '';
      }) as (...args: unknown[]) => void;
      this.map.on('mouseleave', subId, leaveHandler as (e: mapboxgl.MapLayerMouseEvent) => void);
      handlers.push({ event: 'mouseleave', layer: subId, handler: leaveHandler });
    }

    this.pmtilesPopupHandlers.set(parentLayerId, handlers);
  }

  /**
   * Lazy-load maplibre-gl-components together with MapLibre's inlined worker.
   */
  private async loadMaplibreComponents(): Promise<typeof import('maplibre-gl-components')> {
    await import('../core/maplibreWorker');
    return import('maplibre-gl-components');
  }

  private async handleAddPMTilesControl(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const { PMTilesLayerControl } = await this.loadMaplibreComponents();
    if (this.destroyed || !this.map) return;
    const position = (kwargs.position as ControlPosition) || 'top-right';
    this.pmtilesLayerControl = new PMTilesLayerControl({ collapsed: kwargs.collapsed !== false } as any);
    this.map.addControl(this.pmtilesLayerControl as unknown as mapboxgl.IControl, position);
    this.controlsMap.set('pmtiles-control', this.pmtilesLayerControl as unknown as mapboxgl.IControl);
  }

  private async handleAddCogControl(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const { CogLayerControl } = await this.loadMaplibreComponents();
    if (this.destroyed || !this.map) return;
    const position = (kwargs.position as ControlPosition) || 'top-right';
    this.cogLayerUiControl = new CogLayerControl({ collapsed: kwargs.collapsed !== false } as any);
    this.map.addControl(this.cogLayerUiControl as unknown as mapboxgl.IControl, position);
    this.controlsMap.set('cog-control', this.cogLayerUiControl as unknown as mapboxgl.IControl);
  }

  private async handleAddZarrControl(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const { ZarrLayerControl } = await this.loadMaplibreComponents();
    if (this.destroyed || !this.map) return;
    const position = (kwargs.position as ControlPosition) || 'top-right';
    this.zarrLayerUiControl = new ZarrLayerControl({ collapsed: kwargs.collapsed !== false } as any);
    this.map.addControl(this.zarrLayerUiControl as unknown as mapboxgl.IControl, position);
    this.controlsMap.set('zarr-control', this.zarrLayerUiControl as unknown as mapboxgl.IControl);
  }

  private async handleAddVectorControl(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const { AddVectorControl } = await this.loadMaplibreComponents();
    if (this.destroyed || !this.map) return;
    const position = (kwargs.position as ControlPosition) || 'top-right';
    this.addVectorControl = new AddVectorControl({ collapsed: kwargs.collapsed !== false } as any);
    this.map.addControl(this.addVectorControl as unknown as mapboxgl.IControl, position);
    this.controlsMap.set('vector-control', this.addVectorControl as unknown as mapboxgl.IControl);
  }

  private async handleAddControlGrid(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const { addControlGrid } = await this.loadMaplibreComponents();
    if (this.destroyed || !this.map) return;

    if (this.controlGrid) {
      this.map.removeControl(this.controlGrid as unknown as mapboxgl.IControl);
      this.controlsMap.delete('control-grid');
      this.controlGrid = null;
    }

    const position = (kwargs.position as string) || 'top-right';
    const options: Record<string, unknown> = { position };
    if (kwargs.defaultControls !== undefined && kwargs.defaultControls !== null) {
      options.defaultControls = kwargs.defaultControls;
    }
    if (kwargs.exclude !== undefined && kwargs.exclude !== null) {
      options.exclude = kwargs.exclude;
    }
    if (kwargs.rows !== undefined && kwargs.rows !== null) {
      options.rows = kwargs.rows;
    }
    if (kwargs.columns !== undefined && kwargs.columns !== null) {
      options.columns = kwargs.columns;
    }
    if (kwargs.collapsed !== undefined) {
      options.collapsed = kwargs.collapsed;
    }
    if (kwargs.collapsible !== undefined) {
      options.collapsible = kwargs.collapsible;
    }
    if (kwargs.title !== undefined) {
      options.title = kwargs.title;
    }
    if (kwargs.showRowColumnControls !== undefined) {
      options.showRowColumnControls = kwargs.showRowColumnControls;
    }
    if (kwargs.gap !== undefined && kwargs.gap !== null) {
      options.gap = kwargs.gap;
    }
    if (kwargs.basemapStyleUrl !== undefined) {
      options.basemapStyleUrl = kwargs.basemapStyleUrl;
    }
    if (kwargs.excludeLayers !== undefined && kwargs.excludeLayers !== null) {
      options.excludeLayers = kwargs.excludeLayers;
    }

    this.controlGrid = addControlGrid(this.map as any, options as any);
    this.controlsMap.set('control-grid', this.controlGrid as unknown as mapboxgl.IControl);
  }

  private handleAddClusterLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const geojson = kwargs.data as GeoJSON.FeatureCollection;
    const name = (kwargs.name as string) || `cluster-${++this.fallbackIdCounter}`;
    const clusterRadius = (kwargs.clusterRadius as number) ?? 50;
    const clusterMaxZoom = (kwargs.clusterMaxZoom as number) ?? 14;
    const clusterColors = (kwargs.clusterColors as string[]) || ['#51bbd6', '#f1f075', '#f28cb1'];
    const clusterSteps = (kwargs.clusterSteps as number[]) || [100, 750];
    const clusterMinRadius = (kwargs.clusterMinRadius as number) ?? 15;
    const clusterMaxRadius = (kwargs.clusterMaxRadius as number) ?? 30;
    const unclusteredColor = (kwargs.unclusteredColor as string) || '#11b4da';
    const unclusteredRadius = (kwargs.unclusteredRadius as number) ?? 8;
    const showClusterCount = kwargs.showClusterCount !== false;
    const zoomOnClick = kwargs.zoomOnClick !== false;
    const fitBounds = kwargs.fitBounds !== false;

    const sourceId = `${name}-source`;
    const clusterLayerId = `${name}-clusters`;
    const countLayerId = `${name}-cluster-count`;
    const unclusteredId = `${name}-unclustered`;

    const sourceConfig = {
      type: 'geojson' as const,
      data: geojson,
      cluster: true,
      clusterMaxZoom,
      clusterRadius,
    };
    const existingSource = this.map.getSource(sourceId) as mapboxgl.GeoJSONSource | undefined;
    if (existingSource && typeof existingSource.setData === 'function') {
      existingSource.setData(geojson);
      this.stateManager.addSource(sourceId, sourceConfig as unknown as SourceConfig);
    } else if (!existingSource) {
      this.map.addSource(sourceId, sourceConfig);
      this.stateManager.addSource(sourceId, sourceConfig as unknown as SourceConfig);
    }

    const colorExpr: unknown[] = ['step', ['get', 'point_count'], clusterColors[0] || '#51bbd6'];
    const radiusStep = (clusterMaxRadius - clusterMinRadius) / Math.max(clusterSteps.length, 1);
    const radiusExpr: unknown[] = ['step', ['get', 'point_count'], clusterMinRadius];
    for (let i = 0; i < clusterSteps.length; i++) {
      colorExpr.push(clusterSteps[i], clusterColors[i + 1] || clusterColors[clusterColors.length - 1]);
      radiusExpr.push(clusterSteps[i], Math.round(clusterMinRadius + (i + 1) * radiusStep));
    }

    if (!this.map.getLayer(clusterLayerId)) {
      const clusterConfig = {
        id: clusterLayerId,
        type: 'circle' as const,
        source: sourceId,
        filter: ['has', 'point_count'],
        paint: {
          'circle-color': colorExpr as mapboxgl.ExpressionSpecification,
          'circle-radius': radiusExpr as mapboxgl.ExpressionSpecification,
        },
      };
      this.map.addLayer(clusterConfig as mapboxgl.AnyLayer);
      this.stateManager.addLayer(clusterLayerId, clusterConfig as unknown as LayerConfig);
    }

    if (showClusterCount && !this.map.getLayer(countLayerId)) {
      const countConfig = {
        id: countLayerId,
        type: 'symbol' as const,
        source: sourceId,
        filter: ['has', 'point_count'],
        layout: {
          'text-field': '{point_count_abbreviated}',
          'text-size': 12,
        },
        paint: {
          'text-color': '#ffffff',
        },
      };
      this.map.addLayer(countConfig as mapboxgl.AnyLayer);
      this.stateManager.addLayer(countLayerId, countConfig as unknown as LayerConfig);
    }

    if (!this.map.getLayer(unclusteredId)) {
      const unclusteredConfig = {
        id: unclusteredId,
        type: 'circle' as const,
        source: sourceId,
        filter: ['!', ['has', 'point_count']],
        paint: {
          'circle-color': unclusteredColor,
          'circle-radius': unclusteredRadius,
          'circle-stroke-width': 1,
          'circle-stroke-color': '#fff',
        },
      };
      this.map.addLayer(unclusteredConfig as mapboxgl.AnyLayer);
      this.stateManager.addLayer(unclusteredId, unclusteredConfig as unknown as LayerConfig);
    }

    if (zoomOnClick) {
      this.map.on('click', clusterLayerId, (e) => {
        if (!this.map || !e.features?.length) return;
        const clusterId = e.features[0].properties?.cluster_id;
        const source = this.map.getSource(sourceId) as mapboxgl.GeoJSONSource | undefined;
        if (source && typeof source.getClusterExpansionZoom === 'function') {
          source.getClusterExpansionZoom(clusterId, (err, zoom) => {
            if (err || zoom == null || !this.map) return;
            const geom = e.features![0].geometry as GeoJSON.Point;
            this.map.easeTo({
              center: geom.coordinates as [number, number],
              zoom,
            });
          });
        }
      });
      this.map.on('mouseenter', clusterLayerId, () => {
        if (this.map) this.map.getCanvas().style.cursor = 'pointer';
      });
      this.map.on('mouseleave', clusterLayerId, () => {
        if (this.map) this.map.getCanvas().style.cursor = '';
      });
    }

    if (fitBounds && kwargs.bounds) {
      const bounds = kwargs.bounds as [number, number, number, number];
      this.map.fitBounds(
        [
          [bounds[0], bounds[1]],
          [bounds[2], bounds[3]],
        ],
        { padding: 50 },
      );
    }
  }

  private handleRemoveClusterLayer(args: unknown[], _kwargs: Record<string, unknown>): void {
    const [layerId] = args as [string];
    const sourceId = `${layerId}-source`;
    for (const id of [`${layerId}-clusters`, `${layerId}-cluster-count`, `${layerId}-unclustered`]) {
      if (this.map?.getLayer(id)) {
        this.map.removeLayer(id);
        this.stateManager.removeLayer(id);
      }
    }
    if (this.map?.getSource(sourceId)) {
      this.map.removeSource(sourceId);
      this.stateManager.removeSource(sourceId);
    }
  }

  private clearPreviousHoverState(): void {
    if (!this.map) return;
    if (this.hoveredFeatureId !== null && this.hoveredSourceId) {
      if (this.map.getSource(this.hoveredSourceId)) {
        this.map.setFeatureState(
          { source: this.hoveredSourceId, id: this.hoveredFeatureId },
          { hover: false },
        );
      }
    }
    this.hoveredFeatureId = null;
    this.hoveredLayerId = null;
    this.hoveredSourceId = null;
  }

  private setupHoverEffect(layerId: string, sourceId: string): void {
    if (!this.map) return;
    this.map.on('mousemove', layerId, (e) => {
      if (!this.map || !e.features?.length) return;
      this.clearPreviousHoverState();
      const f = e.features[0];
      this.hoveredFeatureId = (f as GeoJSON.Feature).id ?? null;
      this.hoveredLayerId = layerId;
      this.hoveredSourceId = sourceId;
      if (this.hoveredFeatureId !== null && this.map.getSource(sourceId)) {
        this.map.setFeatureState({ source: sourceId, id: this.hoveredFeatureId }, { hover: true });
      }
      this.map.getCanvas().style.cursor = 'pointer';
    });
    this.map.on('mouseleave', layerId, () => {
      if (!this.map) return;
      this.clearPreviousHoverState();
      this.map.getCanvas().style.cursor = '';
    });
  }

  private handleAddChoropleth(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const geojson = kwargs.data as GeoJSON.FeatureCollection;
    const name = (kwargs.name as string) || `choropleth-${++this.fallbackIdCounter}`;
    const sourceId = `${name}-source`;
    const stepExpression = kwargs.stepExpression as unknown[];
    const fillOpacity = (kwargs.fillOpacity as number) ?? 0.7;
    const lineColor = (kwargs.lineColor as string) || '#ffffff';
    const lineWidth = (kwargs.lineWidth as number) ?? 1;
    const hover = kwargs.hover !== false;
    const fitBounds = kwargs.fitBounds !== false;

    const sourceConfig = { type: 'geojson' as const, data: geojson, generateId: true };
    const existingSource = this.map.getSource(sourceId) as mapboxgl.GeoJSONSource | undefined;
    if (existingSource && typeof existingSource.setData === 'function') {
      existingSource.setData(geojson);
      this.stateManager.addSource(sourceId, sourceConfig as unknown as SourceConfig);
    } else if (!existingSource) {
      this.map.addSource(sourceId, sourceConfig);
      this.stateManager.addSource(sourceId, sourceConfig as unknown as SourceConfig);
    }

    const beforeId = this.resolveBeforeId(kwargs.beforeId);

    if (!this.map.getLayer(name)) {
      const fillConfig = {
        id: name,
        type: 'fill' as const,
        source: sourceId,
        paint: {
          'fill-color': (stepExpression as mapboxgl.ExpressionSpecification) || '#3388ff',
          'fill-opacity': hover
            ? ['case', ['boolean', ['feature-state', 'hover'], false], Math.min(fillOpacity + 0.2, 1.0), fillOpacity]
            : fillOpacity,
        },
      };
      this.map.addLayer(fillConfig as mapboxgl.AnyLayer, beforeId);
      this.stateManager.addLayer(name, fillConfig as unknown as LayerConfig, beforeId);
    }

    const outlineId = `${name}-outline`;
    if (!this.map.getLayer(outlineId)) {
      const outlineConfig = {
        id: outlineId,
        type: 'line' as const,
        source: sourceId,
        paint: {
          'line-color': lineColor,
          'line-width': hover
            ? ['case', ['boolean', ['feature-state', 'hover'], false], lineWidth * 2, lineWidth]
            : lineWidth,
        },
      };
      this.map.addLayer(outlineConfig as mapboxgl.AnyLayer, beforeId);
      this.stateManager.addLayer(outlineId, outlineConfig as unknown as LayerConfig, beforeId);
    }

    if (hover) {
      this.setupHoverEffect(name, sourceId);
    }

    if (fitBounds && kwargs.bounds) {
      const bounds = kwargs.bounds as [number, number, number, number];
      this.map.fitBounds(
        [
          [bounds[0], bounds[1]],
          [bounds[2], bounds[3]],
        ],
        { padding: 50 },
      );
    }
  }

  private handleAdd3DBuildings(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const layerId = (kwargs.layerId as string) || '3d-buildings';
    const explicitSource = kwargs.source as string | undefined;
    const heightProperty = (kwargs.heightProperty as string) || 'render_height';
    const baseProperty = (kwargs.baseProperty as string) || 'render_min_height';

    let sourceId: string | null = explicitSource || null;
    if (!sourceId) {
      const style = this.map.getStyle();
      for (const [id, src] of Object.entries(style?.sources || {})) {
        if ((src as { type?: string }).type === 'vector') {
          sourceId = id;
          break;
        }
      }
    }
    if (!sourceId) {
      sourceId = 'buildings-source';
      if (!this.map.getSource(sourceId)) {
        const bldgSrc = { type: 'vector' as const, url: 'https://tiles.openfreemap.org/planet' };
        this.map.addSource(sourceId, bldgSrc);
        this.stateManager.addSource(sourceId, bldgSrc as unknown as SourceConfig);
      }
    }
    if (!this.map.getLayer(layerId)) {
      const bldgLayer = {
        id: layerId,
        source: sourceId,
        'source-layer': 'building',
        type: 'fill-extrusion' as const,
        minzoom: (kwargs.minZoom as number) ?? 14,
        paint: {
          'fill-extrusion-color': (kwargs.fillExtrusionColor as string) || '#aaa',
          'fill-extrusion-height': ['coalesce', ['get', heightProperty], ['get', 'height'], 10],
          'fill-extrusion-base': ['coalesce', ['get', baseProperty], ['get', 'min_height'], 0],
          'fill-extrusion-opacity': (kwargs.fillExtrusionOpacity as number) ?? 0.6,
        },
      };
      const beforeId = this.resolveBeforeId(kwargs.beforeId);
      this.map.addLayer(bldgLayer as mapboxgl.AnyLayer, beforeId);
      this.stateManager.addLayer(layerId, bldgLayer as unknown as LayerConfig, beforeId);
    }
  }

  // -------------------------------------------------------------------------
  // Route Animation
  // -------------------------------------------------------------------------

  private handleAnimateAlongRoute(args: unknown[], kwargs: Record<string, unknown>): void | Promise<void> {
    if (!this.map) return;
    return (async () => {
      let along: Awaited<ReturnType<typeof loadTurfRouteHelpers>>['along'];
      let length: Awaited<ReturnType<typeof loadTurfRouteHelpers>>['length'];
      let lineString: Awaited<ReturnType<typeof loadTurfRouteHelpers>>['lineString'];
      try {
        ({ along, length, lineString } = await loadTurfRouteHelpers());
      } catch (err) {
        console.warn('[anymap-ts] Failed to load Turf route animation helpers:', err);
        return;
      }
      if (this.destroyed || !this.map) return;

      const id = kwargs.id as string;
      const coordinates = kwargs.coordinates as [number, number][];
      const duration = (kwargs.duration as number) || 10000;
      const loop = kwargs.loop !== false;
      const showTrail = kwargs.showTrail === true;

      const line = lineString(coordinates);
      const routeLength = length(line, { units: 'kilometers' });
      const marker = new this.gl.Marker({ color: (kwargs.markerColor as string) || '#3388ff' })
        .setLngLat(coordinates[0])
        .addTo(this.map);

      let trailSourceId: string | undefined;
      let trailLayerId: string | undefined;
      if (showTrail) {
        trailSourceId = `${id}-trail-source`;
        trailLayerId = `${id}-trail`;
        this.map.addSource(trailSourceId, {
          type: 'geojson',
          data: { type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: [] } },
        });
        this.map.addLayer({
          id: trailLayerId,
          type: 'line',
          source: trailSourceId,
          paint: { 'line-color': '#3388ff', 'line-width': 3 },
        });
      }

      const startTime = performance.now();
      const trailCoords: [number, number][] = [coordinates[0]];

      const animate = (currentTime: number) => {
        const anim = this.animations.get(id);
        if (!anim || !this.map) return;
        if (anim.isPaused) {
          anim.animationId = requestAnimationFrame(animate);
          return;
        }
        const elapsed = (currentTime - anim.startTime) * anim.speed;
        const progress = (elapsed % anim.duration) / anim.duration;
        const distance = progress * routeLength;
        const point = along(line, distance, { units: 'kilometers' });
        const pos = point.geometry.coordinates as [number, number];
        anim.marker.setLngLat(pos);
        if (showTrail && trailSourceId) {
          trailCoords.push(pos);
          (this.map.getSource(trailSourceId) as mapboxgl.GeoJSONSource)?.setData({
            type: 'Feature',
            properties: {},
            geometry: { type: 'LineString', coordinates: trailCoords },
          });
        }
        if (elapsed >= anim.duration && !loop) {
          this.handleStopAnimation([id], {});
          return;
        }
        anim.animationId = requestAnimationFrame(animate);
      };

      this.animations.set(id, {
        animationId: requestAnimationFrame(animate),
        marker,
        isPaused: false,
        speed: 1,
        startTime,
        pausedAt: 0,
        duration,
        coordinates,
        loop,
        trailSourceId,
        trailLayerId,
      });
    })();
  }

  private handleStopAnimation(args: unknown[], _kwargs: Record<string, unknown>): void {
    const [id] = args as [string];
    const anim = this.animations.get(id);
    if (!anim) return;
    cancelAnimationFrame(anim.animationId);
    anim.marker.remove();
    if (anim.trailLayerId && this.map?.getLayer(anim.trailLayerId)) this.map.removeLayer(anim.trailLayerId);
    if (anim.trailSourceId && this.map?.getSource(anim.trailSourceId)) this.map.removeSource(anim.trailSourceId);
    this.animations.delete(id);
  }

  private handlePauseAnimation(args: unknown[], _kwargs: Record<string, unknown>): void {
    const [id] = args as [string];
    const anim = this.animations.get(id);
    if (anim) {
      anim.isPaused = true;
      anim.pausedAt = performance.now();
    }
  }

  private handleResumeAnimation(args: unknown[], _kwargs: Record<string, unknown>): void {
    const [id] = args as [string];
    const anim = this.animations.get(id);
    if (anim?.isPaused) {
      anim.startTime += performance.now() - anim.pausedAt;
      anim.isPaused = false;
      anim.pausedAt = 0;
    }
  }

  private handleSetAnimationSpeed(args: unknown[], _kwargs: Record<string, unknown>): void {
    const [id, speed] = args as [string, number];
    const anim = this.animations.get(id);
    if (anim) anim.speed = speed;
  }

  // -------------------------------------------------------------------------
  // Feature Hover, Fog, Filter, Query
  // -------------------------------------------------------------------------

  private handleAddHoverEffect(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const layerId = kwargs.layerId as string;
    const highlightColor = kwargs.highlightColor as string | undefined;
    const highlightOpacity = kwargs.highlightOpacity as number | undefined;
    const highlightOutlineWidth = (kwargs.highlightOutlineWidth as number) || 2;
    const layer = this.map.getLayer(layerId);
    if (!layer) return;
    const sourceId = (layer as { source?: string }).source;
    if (!sourceId) return;

    this.setupHoverEffect(layerId, sourceId);

    const layerType = (layer as unknown as { type: string }).type;
    const map = this.map;
    const setHover = (property: string, hoverValue: unknown, fallback: unknown): void => {
      const current = map.getPaintProperty(layerId, property as any);
      const base =
        current === undefined || current === null || current === '' || current === 0 || (typeof current === 'object' && !Array.isArray(current))
          ? fallback
          : current;
      map.setPaintProperty(
        layerId,
        property as any,
        ['case', ['boolean', ['feature-state', 'hover'], false], hoverValue, base] as any,
      );
    };

    if (layerType === 'fill') {
      if (highlightOpacity !== undefined) setHover('fill-opacity', highlightOpacity, 0.5);
      if (highlightColor) setHover('fill-color', highlightColor, '#3388ff');
    } else if (layerType === 'line') {
      setHover('line-width', highlightOutlineWidth, 2);
      if (highlightColor) setHover('line-color', highlightColor, '#3388ff');
    } else if (layerType === 'circle') {
      if (highlightOpacity !== undefined) setHover('circle-opacity', highlightOpacity, 0.8);
      if (highlightColor) setHover('circle-color', highlightColor, '#3388ff');
    }
  }

  private handleSetFog(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const fog: mapboxgl.FogSpecification = {
      range: (kwargs.range as [number, number]) || [0.5, 10],
      color: (kwargs.color as string) || (kwargs.lowColor as string) || 'white',
      'high-color': (kwargs.highColor as string) || '#245cdf',
      'space-color': (kwargs.spaceColor as string) || '#000000',
      ...(kwargs.horizonBlend !== undefined ? { 'horizon-blend': kwargs.horizonBlend as number } : {}),
      ...(kwargs.starIntensity !== undefined ? { 'star-intensity': kwargs.starIntensity as number } : {}),
    };
    this.map.setFog(fog);
    this.currentFogSpec = fog;
  }

  private handleRemoveFog(_args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    this.map.setFog(null);
    this.currentFogSpec = null;
  }

  private handleSetFilter(args: unknown[], kwargs: Record<string, unknown>): void {
    const layerId = kwargs.layerId as string;
    const filter = kwargs.filter as unknown[] | null;
    if (layerId && this.applyGLFilter(layerId, filter)) {
      this.stateManager.setLayerFilter(layerId, filter);
    }
  }

  private handleQueryRenderedFeatures(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const geometry = kwargs.geometry as mapboxgl.PointLike | [mapboxgl.PointLike, mapboxgl.PointLike] | undefined;
    const layers = kwargs.layers as string[] | undefined;
    const canvas = this.map.getCanvas();
    const bbox: [mapboxgl.PointLike, mapboxgl.PointLike] = canvas
      ? [[0, 0], [canvas.width, canvas.height]]
      : [[0, 0], [256, 256]];
    const features = geometry
      ? this.map.queryRenderedFeatures(geometry, { layers })
      : this.map.queryRenderedFeatures(bbox, { layers });
    this.model.set('_queried_features', {
      type: 'FeatureCollection',
      features: features.map((f) => ({ type: 'Feature' as const, geometry: f.geometry, properties: f.properties, id: f.id })),
    });
    this.model.save_changes();
  }

  private handleQuerySourceFeatures(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const sourceId = kwargs.sourceId as string;
    if (!sourceId) return;
    const features = this.map.querySourceFeatures(sourceId);
    this.model.set('_queried_features', {
      type: 'FeatureCollection',
      features: features.map((f) => ({ type: 'Feature' as const, geometry: f.geometry, properties: f.properties, id: f.id })),
    });
    this.model.save_changes();
  }

  // -------------------------------------------------------------------------
  // Video Layer
  // -------------------------------------------------------------------------

  private handleAddVideoLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const id = (kwargs.id as string) || `video-${Date.now()}`;
    const urls = kwargs.urls as string[];
    const coordinates = kwargs.coordinates as number[][];
    if (!urls?.length || !coordinates || coordinates.length !== 4) return;

    const sourceId = `${id}-source`;
    this.map.addSource(sourceId, {
      type: 'video',
      urls,
      coordinates: coordinates as [[number, number], [number, number], [number, number], [number, number]],
    });
    this.map.addLayer({
      id,
      type: 'raster',
      source: sourceId,
      paint: { 'raster-opacity': (kwargs.opacity as number) ?? 1 },
    });
    this.videoSources.set(id, sourceId);
  }

  private handleRemoveVideoLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = kwargs.id as string;
    if (!id) return;
    const sourceId = this.videoSources.get(id) || `${id}-source`;
    if (this.map?.getLayer(id)) this.map.removeLayer(id);
    if (this.map?.getSource(sourceId)) this.map.removeSource(sourceId);
    this.videoSources.delete(id);
  }

  private handlePlayVideo(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = kwargs.id as string;
    const sourceId = this.videoSources.get(id) || `${id}-source`;
    const source = this.map?.getSource(sourceId) as { play?: () => void };
    if (source?.play) source.play();
  }

  private handlePauseVideo(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = kwargs.id as string;
    const sourceId = this.videoSources.get(id) || `${id}-source`;
    const source = this.map?.getSource(sourceId) as { pause?: () => void };
    if (source?.pause) source.pause();
  }

  private handleSeekVideo(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = kwargs.id as string;
    const time = kwargs.time as number;
    const sourceId = this.videoSources.get(id) || `${id}-source`;
    const source = this.map?.getSource(sourceId) as { getVideo?: () => HTMLVideoElement };
    const video = source?.getVideo?.();
    if (video) video.currentTime = time;
  }

  // -------------------------------------------------------------------------
  // Split Map
  // -------------------------------------------------------------------------

  private handleAddSplitMap(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map || !this.mapContainer) return;
    const leftLayer = kwargs.leftLayer as string;
    const rightLayer = kwargs.rightLayer as string;
    if (!leftLayer || !rightLayer) return;
    if (this.splitActive) this.handleRemoveSplitMap([], {});

    this.splitActive = true;
    if (this.map.getLayer(rightLayer)) {
      this.map.setLayoutProperty(rightLayer, 'visibility', 'none');
    }

    const rightContainer = document.createElement('div');
    rightContainer.style.cssText = 'position:absolute;top:0;left:0;width:100%;height:100%;clip-path:inset(0 0 0 50%);pointer-events:none;';
    this.mapContainer.appendChild(rightContainer);
    this.splitMapContainer = rightContainer;

    const style = this.model.get('style');
    this.splitMapRight = new this.gl.Map({
      container: rightContainer,
      style: typeof style === 'string' ? style : (style as mapboxgl.StyleSpecification),
      center: this.map.getCenter(),
      zoom: this.map.getZoom(),
      bearing: this.map.getBearing(),
      pitch: this.map.getPitch(),
      interactive: false,
      attributionControl: false,
    });

    const syncMaps = () => {
      if (this.map && this.splitMapRight) {
        this.splitMapRight.jumpTo({
          center: this.map.getCenter(),
          zoom: this.map.getZoom(),
          bearing: this.map.getBearing(),
          pitch: this.map.getPitch(),
        });
      }
    };
    this.map.on('move', syncMaps);

    const slider = document.createElement('div');
    slider.style.cssText = 'position:absolute;top:0;left:50%;width:4px;height:100%;background:#333;cursor:ew-resize;z-index:10;';
    this.mapContainer.appendChild(slider);
    this.splitSlider = slider;

    let isDragging = false;
    const onPointerDown = () => { isDragging = true; };
    const onPointerMove = (e: PointerEvent) => {
      if (!isDragging || !this.mapContainer || !this.splitMapContainer) return;
      const rect = this.mapContainer.getBoundingClientRect();
      const pct = Math.max(0, Math.min(100, ((e.clientX - rect.left) / rect.width) * 100));
      slider.style.left = `${pct}%`;
      this.splitMapContainer.style.clipPath = `inset(0 0 0 ${pct}%)`;
    };
    const onPointerUp = () => { isDragging = false; };
    slider.addEventListener('pointerdown', onPointerDown);
    window.addEventListener('pointermove', onPointerMove);
    window.addEventListener('pointerup', onPointerUp);
    (slider as any)._cleanup = () => {
      slider.removeEventListener('pointerdown', onPointerDown);
      window.removeEventListener('pointermove', onPointerMove);
      window.removeEventListener('pointerup', onPointerUp);
      this.map?.off('move', syncMaps);
    };
  }

  private handleRemoveSplitMap(_args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.splitActive) return;
    if (this.splitSlider) {
      (this.splitSlider as any)?._cleanup?.();
      this.splitSlider.remove();
      this.splitSlider = null;
    }
    if (this.splitMapRight) {
      this.splitMapRight.remove();
      this.splitMapRight = null;
    }
    if (this.splitMapContainer) {
      this.splitMapContainer.remove();
      this.splitMapContainer = null;
    }
    this.splitActive = false;
  }

  // -------------------------------------------------------------------------
  // Colorbar, Search, Measure, Print
  // -------------------------------------------------------------------------

  private async handleAddColorbar(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const { Colorbar } = await this.loadMaplibreComponents();
    if (this.destroyed || !this.map) return;
    const colorbarId = (kwargs.colorbarId as string) || `colorbar-${Date.now()}`;
    const position = (kwargs.position as ControlPosition) || 'bottom-right';
    const colorbar = new Colorbar({
      colormap: kwargs.colormap as string[],
      vmin: kwargs.vmin as number,
      vmax: kwargs.vmax as number,
      label: kwargs.label as string,
    } as any);
    this.map.addControl(colorbar as unknown as mapboxgl.IControl, position);
    this.colorbarsMap.set(colorbarId, colorbar);
    this.controlsMap.set(colorbarId, colorbar as unknown as mapboxgl.IControl);
  }

  private handleRemoveColorbar(args: unknown[], kwargs: Record<string, unknown>): void {
    const colorbarId = (kwargs.colorbarId as string) || (args[0] as string);
    if (colorbarId) {
      const cb = this.colorbarsMap.get(colorbarId);
      if (cb && this.map) {
        this.map.removeControl(cb as unknown as mapboxgl.IControl);
        this.colorbarsMap.delete(colorbarId);
        this.controlsMap.delete(colorbarId);
      }
    } else {
      this.colorbarsMap.forEach((cb) => {
        if (this.map) this.map.removeControl(cb as unknown as mapboxgl.IControl);
      });
      this.colorbarsMap.clear();
    }
  }

  private handleUpdateColorbar(args: unknown[], kwargs: Record<string, unknown>): void {
    const colorbarId = (kwargs.colorbarId as string) || 'colorbar-0';
    const colorbar = this.colorbarsMap.get(colorbarId);
    if (colorbar?.update) colorbar.update(kwargs as any);
  }

  private async handleAddSearchControl(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const { SearchControl } = await this.loadMaplibreComponents();
    if (this.destroyed || !this.map) return;
    const position = (kwargs.position as ControlPosition) || 'top-left';
    if (this.searchControl) {
      this.map.removeControl(this.searchControl as unknown as mapboxgl.IControl);
      this.controlsMap.delete('search-control');
    }
    this.searchControl = new SearchControl(kwargs as any);
    this.map.addControl(this.searchControl as unknown as mapboxgl.IControl, position);
    this.controlsMap.set('search-control', this.searchControl as unknown as mapboxgl.IControl);
  }

  private handleRemoveSearchControl(_args: unknown[], _kwargs: Record<string, unknown>): void {
    if (this.searchControl && this.map) {
      this.map.removeControl(this.searchControl as unknown as mapboxgl.IControl);
      this.controlsMap.delete('search-control');
      this.searchControl = null;
    }
  }

  private async handleAddMeasureControl(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const { MeasureControl } = await this.loadMaplibreComponents();
    if (this.destroyed || !this.map) return;
    const position = (kwargs.position as ControlPosition) || 'top-right';
    if (this.measureControl) {
      this.map.removeControl(this.measureControl as unknown as mapboxgl.IControl);
      this.controlsMap.delete('measure-control');
    }
    this.measureControl = new MeasureControl(kwargs as any);
    this.map.addControl(this.measureControl as unknown as mapboxgl.IControl, position);
    this.controlsMap.set('measure-control', this.measureControl as unknown as mapboxgl.IControl);
  }

  private handleRemoveMeasureControl(_args: unknown[], _kwargs: Record<string, unknown>): void {
    if (this.measureControl && this.map) {
      this.map.removeControl(this.measureControl as unknown as mapboxgl.IControl);
      this.controlsMap.delete('measure-control');
      this.measureControl = null;
    }
  }

  private async handleAddPrintControl(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const { PrintControl } = await this.loadMaplibreComponents();
    if (this.destroyed || !this.map) return;
    const position = (kwargs.position as ControlPosition) || 'top-right';
    if (this.printControl) {
      this.map.removeControl(this.printControl as unknown as mapboxgl.IControl);
      this.controlsMap.delete('print-control');
    }
    this.printControl = new PrintControl(kwargs as any);
    this.map.addControl(this.printControl as unknown as mapboxgl.IControl, position);
    this.controlsMap.set('print-control', this.printControl as unknown as mapboxgl.IControl);
  }

  private handleRemovePrintControl(_args: unknown[], _kwargs: Record<string, unknown>): void {
    if (this.printControl && this.map) {
      this.map.removeControl(this.printControl as unknown as mapboxgl.IControl);
      this.controlsMap.delete('print-control');
      this.printControl = null;
    }
  }

  // -------------------------------------------------------------------------
  // FlatGeobuf
  // -------------------------------------------------------------------------

  private async handleAddFlatGeobuf(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.map) return;
    const url = kwargs.url as string;
    const name = (kwargs.name as string) || `flatgeobuf-${Date.now()}`;
    const layerType = kwargs.layerType as string | undefined;
    const paint = kwargs.paint as Record<string, unknown> | undefined;
    const fitBounds = kwargs.fitBounds !== false;

    const sourceId = `${name}-source`;
    const layerId = name;
    const opToken = this.beginAsyncLayerOp(layerId);

    try {
      const response = await fetch(url);
      if (!this.isAsyncLayerOpActive(layerId, opToken)) return;
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const { geojson: flatgeobuf } = await import('flatgeobuf');
      if (!this.isAsyncLayerOpActive(layerId, opToken)) return;
      const features: Feature[] = [];
      for await (const f of flatgeobuf.deserialize(response.body as ReadableStream)) {
        if (!this.isAsyncLayerOpActive(layerId, opToken)) return;
        features.push(f as Feature);
      }
      if (!this.isAsyncLayerOpActive(layerId, opToken) || !this.map) return;

      const fc: FeatureCollection = { type: 'FeatureCollection', features };

      let type = layerType;
      if (!type && features.length > 0) type = this.inferLayerType(features[0].geometry.type);
      type = type || 'circle';
      const layerPaint: Record<string, unknown> = { ...(paint || this.getDefaultPaint(type)) };
      if (typeof kwargs.opacity === 'number' && Number.isFinite(kwargs.opacity)) {
        const opacityProp = this.getOpacityProperty(type);
        if (opacityProp) {
          layerPaint[opacityProp] = kwargs.opacity;
        }
      }
      const visible = kwargs.visible !== false;

      const srcConfig = { type: 'geojson' as const, data: fc };
      const existingSrc = this.map.getSource(sourceId) as mapboxgl.GeoJSONSource | undefined;
      if (existingSrc && typeof existingSrc.setData === 'function') {
        existingSrc.setData(fc);
        this.stateManager.addSource(sourceId, srcConfig as unknown as SourceConfig);
      } else if (!existingSrc) {
        this.map.addSource(sourceId, srcConfig);
        this.stateManager.addSource(sourceId, srcConfig as unknown as SourceConfig);
      }
      if (this.map.getLayer(layerId)) {
        this.map.removeLayer(layerId);
      }
      const fgbLayer: Record<string, unknown> = {
        id: layerId,
        type: type as any,
        source: sourceId,
        paint: layerPaint,
      };
      if (!visible) {
        fgbLayer.layout = { visibility: 'none' };
      }
      const beforeId = this.resolveBeforeId(kwargs.beforeId);
      this.map.addLayer(fgbLayer as mapboxgl.AnyLayer, beforeId);
      this.stateManager.addLayer(layerId, fgbLayer as unknown as LayerConfig, beforeId);

      if (fitBounds && features.length > 0) {
        const b = new this.gl.LngLatBounds();
        for (const f of features) {
          const g = f.geometry;
          if (g.type === 'Point') b.extend(g.coordinates as [number, number]);
          else if (g.type === 'LineString' || g.type === 'MultiPoint') {
            for (const c of g.coordinates) b.extend(c as [number, number]);
          } else if (g.type === 'Polygon' || g.type === 'MultiLineString') {
            for (const ring of g.coordinates) {
              for (const c of ring) b.extend(c as [number, number]);
            }
          } else if (g.type === 'MultiPolygon') {
            for (const poly of g.coordinates) {
              for (const ring of poly) {
                for (const c of ring) b.extend(c as [number, number]);
              }
            }
          }
        }
        if (!b.isEmpty()) this.map.fitBounds(b, { padding: 50 });
      }
    } catch (err) {
      console.error('Error loading FlatGeobuf:', err);
    }
  }

  private handleRemoveFlatGeobuf(args: unknown[], kwargs: Record<string, unknown>): void {
    const name = (kwargs.name as string) || (args[0] as string);
    if (!name) return;
    this.cancelAsyncLayerOp(name);
    const layerId = name;
    const sourceId = `${name}-source`;
    if (this.map?.getLayer(layerId)) {
      this.map.removeLayer(layerId);
      this.stateManager.removeLayer(layerId);
    }
    if (this.map?.getSource(sourceId)) {
      this.map.removeSource(sourceId);
      this.stateManager.removeSource(sourceId);
    }
  }

  // -------------------------------------------------------------------------
  // Trait change handlers
  // -------------------------------------------------------------------------

  protected onCenterChange(): void {
    if (this.map && this.isMapReady) {
      const center = this.model.get('center');
      this.map.setCenter(center as [number, number]);
    }
  }

  protected onZoomChange(): void {
    if (this.map && this.isMapReady) {
      const zoom = this.model.get('zoom');
      this.map.setZoom(zoom);
    }
  }

  protected onStyleChange(): void {
    if (this.map && this.isMapReady) {
      const style = this.model.get('style');
      this.applyStyleChange(style);
    }
  }

  private applyStyleChange(style: string | Record<string, unknown>): void {
    if (!this.map) return;
    const token = ++this.styleChangeToken;
    const map = this.map;
    map.once('style.load', () => {
      if (this.destroyed || this.map !== map || this.styleChangeToken !== token) return;
      this.restoreUserLayersAfterStyleChange();
    });
    map.setStyle(typeof style === 'string' ? style : (style as mapboxgl.StyleSpecification));
  }

  private restoreUserLayersAfterStyleChange(): void {
    if (!this.map) return;

    const sources = this.stateManager.getSources();
    for (const [sourceId, sourceConfig] of Object.entries(sources)) {
      if (!this.map.getSource(sourceId)) {
        try {
          this.map.addSource(sourceId, sourceConfig as unknown as mapboxgl.AnySourceData);
        } catch (err) {
          console.warn(`Failed to restore source '${sourceId}' after style change:`, err);
        }
      }
    }

    const layers = this.stateManager.getLayers();
    for (const [layerId, layerState] of Object.entries(layers)) {
      if (this.deckLayers.has(layerId) || this.zarrLayers.has(layerId)) continue;
      if (this.map.getLayer(layerId)) continue;
      if (layerState.source && typeof layerState.source === 'string' && !this.map.getSource(layerState.source)) {
        continue;
      }
      const { visible, opacity, beforeId: savedBeforeId, ...spec } = layerState as unknown as Record<string, unknown>;
      const layout = {
        ...((spec.layout as Record<string, unknown>) || {}),
        ...(visible === false ? { visibility: 'none' } : {}),
      };
      const layerSpec: Record<string, unknown> = { ...spec, id: layerId };
      if (Object.keys(layout).length > 0) layerSpec.layout = layout;
      const restoreBeforeId =
        typeof savedBeforeId === 'string' && this.map.getLayer(savedBeforeId)
          ? savedBeforeId
          : undefined;
      try {
        this.map.addLayer(layerSpec as unknown as mapboxgl.AnyLayer, restoreBeforeId);
        if (typeof opacity === 'number' && opacity !== 1) {
          const opacityProp = this.getOpacityProperty(String(layerState.type));
          if (opacityProp) {
            this.map.setPaintProperty(layerId, opacityProp as any, opacity);
          }
        }
        if (layerState.filter) {
          this.map.setFilter(layerId, layerState.filter as mapboxgl.FilterSpecification);
        }
      } catch (err) {
        console.warn(`Failed to restore layer '${layerId}' after style change:`, err);
      }
    }

    for (const [id, zarrLayer] of this.zarrLayers.entries()) {
      if (!this.map.getLayer(id)) {
        try {
          this.map.addLayer(zarrLayer as unknown as mapboxgl.CustomLayerInterface);
        } catch (err) {
          console.warn(`Failed to restore Zarr layer '${id}' after style change:`, err);
        }
      }
    }

    for (const [id, instance] of this.streamLayers.entries()) {
      const cfg = this.streamLayerConfigs.get(id);
      if (!cfg) continue;
      try {
        this.ensureStreamMapLayers(
          cfg,
          instance.getFeatureCollection(),
          instance.getTrailsCollection(),
        );
      } catch (err) {
        console.warn(`Failed to restore stream layer '${id}' after style change:`, err);
      }
    }

    if (this.deckOverlay && this.deckLayers.size > 0) {
      this.updateDeckOverlay();
    }

    if (this.currentTerrainConfig) {
      const { sourceId, exaggeration } = this.currentTerrainConfig;
      if (!this.map.getSource(sourceId)) {
        this.map.addSource(sourceId, {
          type: 'raster-dem',
          url: 'mapbox://mapbox.mapbox-terrain-dem-v1',
          tileSize: 512,
          maxzoom: 14,
        });
      }
      this.map.setTerrain({ source: sourceId, exaggeration });
    }
    if (this.currentFogSpec) {
      this.map.setFog(this.currentFogSpec);
    }
    if (this.currentProjection) {
      try {
        this.map.setProjection({ type: this.currentProjection } as unknown as mapboxgl.ProjectionSpecification);
      } catch {
        // Ignore
      }
    }
  }

  // -------------------------------------------------------------------------
  // Cleanup
  // -------------------------------------------------------------------------

  private handleAddGeoArrowLayer(
    _args: unknown[],
    kwargs: Record<string, unknown>,
    buffers?: DataView[],
  ): void {
    if (!this.map) return;
    const id = (kwargs.id as string) || `geoarrow-${Date.now()}`;
    const payload = unpackGeoArrow(kwargs, buffers);
    const geojson = binaryToGeoJSON(payload);
    const defaultColor = (kwargs.defaultColor as number[] | undefined) || [51, 136, 255, 220];
    const hexColor =
      `#${defaultColor.slice(0, 3).map((c) => Math.max(0, Math.min(255, c)).toString(16).padStart(2, '0')).join('')}`;
    const opacity = typeof kwargs.opacity === 'number' ? kwargs.opacity : 0.85;

    let layerType: string = 'circle';
    let defaultPaint: Record<string, unknown>;
    if (payload.geometryType === 'LineString') {
      layerType = 'line';
      defaultPaint = {
        'line-color': ['coalesce', ['get', '_color'], hexColor],
        'line-width': ['coalesce', ['get', '_width'], Number(kwargs.defaultWidth || 2)],
        'line-opacity': opacity,
      };
    } else if (payload.geometryType === 'Polygon') {
      if (payload.extruded) {
        layerType = 'fill-extrusion';
        defaultPaint = {
          'fill-extrusion-color': ['coalesce', ['get', '_color'], hexColor],
          'fill-extrusion-height': ['coalesce', ['get', '_elevation'], 0],
          'fill-extrusion-opacity': opacity,
        };
      } else {
        layerType = 'fill';
        defaultPaint = {
          'fill-color': ['coalesce', ['get', '_color'], hexColor],
          'fill-opacity': opacity,
        };
      }
    } else {
      defaultPaint = {
        'circle-color': ['coalesce', ['get', '_color'], hexColor],
        'circle-radius': ['coalesce', ['get', '_radius'], Number(kwargs.defaultRadius || 5)],
        'circle-opacity': opacity,
        'circle-stroke-width': 1,
        'circle-stroke-color': '#ffffff',
      };
    }

    const paint =
      payload.geometryType === 'Point' && kwargs.paint
        ? (kwargs.paint as Record<string, unknown>)
        : defaultPaint;
    this.handleAddGeoJSON([], {
      name: id,
      data: geojson,
      layerType,
      paint,
      fitBounds: Boolean(kwargs.fitBounds),
      bounds: payload.bounds || undefined,
    });
  }

  private handleAddGeoParquetLayer(
    _args: unknown[],
    kwargs: Record<string, unknown>,
  ): void {
    if (!this.map) return;
    const id = (kwargs.id as string) || `geoparquet-${Date.now()}`;
    const url = kwargs.url as string | undefined;
    if (!url) return;

    this.runDetached(
      'addGeoParquetLayer',
      queryRemoteGeoParquet({
        url,
        sql: kwargs.sql as string | undefined,
        where: kwargs.where as string | undefined,
        limit: typeof kwargs.limit === 'number' ? kwargs.limit : undefined,
        geometryColumn: kwargs.geometryColumn as string | undefined,
      }).then((geojson) => {
        if (!this.map) return;
        this.handleAddGeoJSON([], {
          name: id,
          data: geojson,
          layerType: kwargs.layerType as string | undefined,
          paint: kwargs.paint as Record<string, unknown> | undefined,
          fitBounds: Boolean(kwargs.fitBounds),
        });
      }),
    );
  }

  private handleQuerySql(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const id = (kwargs.id as string) || `sql-${Date.now()}`;
    const sql = kwargs.sql as string | undefined;
    if (!sql) return;

    this.runDetached(
      'querySql',
      executeDuckDBSpatialSql(sql).then((geojson) => {
        if (!this.map) return;
        this.handleAddGeoJSON([], {
          name: id,
          data: geojson,
          layerType: kwargs.layerType as string | undefined,
          paint: kwargs.paint as Record<string, unknown> | undefined,
          fitBounds: Boolean(kwargs.fitBounds),
        });
      }),
    );
  }

  protected override onSpatialSelection(
    geom: ScreenSelectionGeometry,
    targetLayers?: string[],
  ): void {
    if (!this.map) return;
    const [minX, minY, maxX, maxY] = geom.bbox;
    const hasExplicitTargets = Boolean(targetLayers && targetLayers.length > 0);
    const activeLayers = (targetLayers || []).filter((id) => Boolean(this.map?.getLayer(id)));
    if (hasExplicitTargets && activeLayers.length === 0) {
      this.setSelectedFeatures([]);
      return;
    }
    const features = this.map.queryRenderedFeatures(
      [
        [minX, minY],
        [maxX, maxY],
      ],
      activeLayers.length > 0 ? { layers: activeLayers } : undefined,
    );

    const collectCoords = (node: unknown, out: Array<[number, number]>): void => {
      if (!Array.isArray(node) || node.length === 0) return;
      if (typeof node[0] === 'number' && typeof node[1] === 'number') {
        out.push([node[0], node[1]]);
      } else {
        for (const child of node) collectCoords(child, out);
      }
    };

    const matched: Array<Record<string, unknown>> = [];
    for (const feat of features) {
      if (geom.mode === 'lasso' && geom.polygon.length >= 3 && feat.geometry) {
        const coords: Array<[number, number]> = [];
        if ('coordinates' in feat.geometry) {
          collectCoords(feat.geometry.coordinates, coords);
        }
        if (coords.length > 0) {
          const anyInside = coords.some((c) => {
            const pt = this.map!.project(c);
            return pointInPolygon(pt.x, pt.y, geom.polygon);
          });
          if (!anyInside) continue;
        }
      }
      matched.push({
        type: 'Feature',
        id: feat.id,
        layer: feat.layer?.id,
        geometry: feat.geometry,
        properties: { ...(feat.properties || {}) },
      });
    }
    this.setSelectedFeatures(matched);
  }

  protected override executeWorkbenchSql(sql: string): Promise<FeatureCollection> {
    return executeDuckDBSpatialSql(sql);
  }

  protected override onWorkbenchResultLayer(layerId: string, fc: FeatureCollection): void {
    if (!this.map) return;
    let minLng = Infinity;
    let minLat = Infinity;
    let maxLng = -Infinity;
    let maxLat = -Infinity;
    const visit = (coords: unknown): void => {
      if (!Array.isArray(coords) || coords.length === 0) return;
      if (typeof coords[0] === 'number' && typeof coords[1] === 'number') {
        if (Number.isFinite(coords[0]) && Number.isFinite(coords[1])) {
          if (coords[0] < minLng) minLng = coords[0];
          if (coords[0] > maxLng) maxLng = coords[0];
          if (coords[1] < minLat) minLat = coords[1];
          if (coords[1] > maxLat) maxLat = coords[1];
        }
      } else {
        for (const child of coords) visit(child);
      }
    };
    for (const feat of fc.features) {
      if (feat.geometry && 'coordinates' in feat.geometry) {
        visit(feat.geometry.coordinates);
      }
    }
    const bounds =
      Number.isFinite(minLng) && Number.isFinite(minLat)
        ? ([minLng, minLat, maxLng, maxLat] as [number, number, number, number])
        : undefined;
    this.handleAddGeoJSON([], {
      name: layerId,
      data: fc,
      fitBounds: Boolean(bounds),
      ...(bounds ? { bounds } : {}),
    });
  }

  private ensureStreamMapLayers(
    cfg: {
      id: string;
      trailId: string;
      color: string;
      radius: number;
      opacity: number;
      trailLength: number;
      trailColor: string;
      trailWidth: number;
      visible: boolean;
    },
    featuresFc: FeatureCollection,
    trailsFc: FeatureCollection,
  ): void {
    if (!this.map) return;
    const visibility = cfg.visible ? 'visible' : 'none';
    if (!this.map.getSource(cfg.id)) {
      this.map.addSource(cfg.id, { type: 'geojson', data: featuresFc });
    } else {
      const src = this.map.getSource(cfg.id) as mapboxgl.GeoJSONSource | undefined;
      src?.setData(featuresFc);
    }
    if (!this.map.getLayer(cfg.id)) {
      this.map.addLayer({
        id: cfg.id,
        type: 'circle',
        source: cfg.id,
        layout: { visibility },
        paint: {
          'circle-color': cfg.color,
          'circle-radius': cfg.radius,
          'circle-stroke-width': 1.5,
          'circle-stroke-color': '#ffffff',
          'circle-opacity': cfg.opacity,
        },
      });
    }
    if (cfg.trailLength > 1) {
      if (!this.map.getSource(cfg.trailId)) {
        this.map.addSource(cfg.trailId, { type: 'geojson', data: trailsFc });
      } else {
        const tSrc = this.map.getSource(cfg.trailId) as mapboxgl.GeoJSONSource | undefined;
        tSrc?.setData(trailsFc);
      }
      if (!this.map.getLayer(cfg.trailId)) {
        this.map.addLayer(
          {
            id: cfg.trailId,
            type: 'line',
            source: cfg.trailId,
            layout: { visibility },
            paint: {
              'line-color': cfg.trailColor,
              'line-width': cfg.trailWidth,
              'line-opacity': 0.65,
            },
          },
          cfg.id,
        );
      }
    }
  }

  private handleAddStreamLayer(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const id = (kwargs.id as string) || `stream-${++this.fallbackIdCounter}`;

    const trailId = `${id}-trails`;
    const color = (kwargs.color as string) || '#22d3ee';
    const radius = typeof kwargs.radius === 'number' ? kwargs.radius : 6;
    const opacity = typeof kwargs.opacity === 'number' ? kwargs.opacity : 0.9;
    const trailLength = typeof kwargs.trailLength === 'number' ? kwargs.trailLength : 0;
    const trailColor = (kwargs.trailColor as string) || color;
    const trailWidth = typeof kwargs.trailWidth === 'number' ? kwargs.trailWidth : 2.5;

    if (
      !Number.isFinite(radius) ||
      radius < 0 ||
      !Number.isFinite(opacity) ||
      opacity < 0 ||
      opacity > 1 ||
      !Number.isFinite(trailWidth) ||
      trailWidth < 0
    ) {
      return;
    }

    if (this.streamLayers.has(id)) {
      this.handleRemoveStreamLayer([], { id });
    }

    const cfg = {
      id,
      trailId,
      color,
      radius,
      opacity,
      trailLength,
      trailColor,
      trailWidth,
      visible: true,
    };

    const emptyFc: FeatureCollection = { type: 'FeatureCollection', features: [] };
    this.ensureStreamMapLayers(cfg, emptyFc, emptyFc);
    if (!this.map.getLayer(id)) {
      return;
    }

    const instance = new StreamLayerInstance({
      id,
      url: kwargs.url as string | undefined,
      protocol: kwargs.protocol as 'push' | 'websocket' | 'sse' | undefined,
      maxFeatures: typeof kwargs.maxFeatures === 'number' ? kwargs.maxFeatures : 1000,
      trailLength,
      idField: kwargs.idField as string | undefined,
      onUpdate: (fc, trails) => {
        if (!this.map) return;
        const src = this.map.getSource(id) as mapboxgl.GeoJSONSource | undefined;
        src?.setData(fc);
        if (trailLength > 1) {
          const tSrc = this.map.getSource(trailId) as mapboxgl.GeoJSONSource | undefined;
          tSrc?.setData(trails);
        }
      },
    });
    this.streamLayers.set(id, instance);
    this.streamLayerConfigs.set(id, cfg);

    if (kwargs.initialFeatures) {
      instance.push(kwargs.initialFeatures);
    }
  }

  private handlePushStreamFeatures(_args: unknown[], kwargs: Record<string, unknown>): void {
    const id = kwargs.id as string;
    const inst = this.streamLayers.get(id);
    if (!inst) return;
    inst.push(kwargs.features);
  }

  private handleClearStreamLayer(_args: unknown[], kwargs: Record<string, unknown>): void {
    const id = kwargs.id as string;
    this.streamLayers.get(id)?.clear();
  }

  private handleRemoveStreamLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = (kwargs.id as string) || (args[0] as string);
    if (!id) return;
    const cfg = this.streamLayerConfigs.get(id);
    const inst = this.streamLayers.get(id);
    if (inst) {
      inst.dispose();
      this.streamLayers.delete(id);
    }
    this.streamLayerConfigs.delete(id);
    if (this.map) {
      if (cfg && cfg.trailLength > 1) {
        if (this.map.getLayer(cfg.trailId)) this.map.removeLayer(cfg.trailId);
        if (this.map.getSource(cfg.trailId)) this.map.removeSource(cfg.trailId);
      }
      if (this.map.getLayer(id)) this.map.removeLayer(id);
      if (this.map.getSource(id)) this.map.removeSource(id);
    }
  }

  destroy(): void {
    this.destroyed = true;
    this.pendingAsyncOps.clear();
    this.styleChangeToken++;
    for (const stream of this.streamLayers.values()) {
      stream.dispose();
    }
    this.streamLayers.clear();
    this.streamLayerConfigs.clear();
    for (const layerId of Array.from(this.popupLayerHandlers.keys())) {
      this.removeLayerPopupHandlers(layerId);
    }
    for (const layerId of Array.from(this.tooltipLayerHandlers.keys())) {
      this.handleRemoveTooltip([], { layerId });
    }
    for (const layerId of Array.from(this.pmtilesPopupHandlers.keys())) {
      this.removePMTilesPopupHandlers(layerId);
    }
    if (this.splitActive) this.handleRemoveSplitMap([], {});
    this.removeModelListeners();

    if (this.resizeDebounceTimer !== null) {
      window.clearTimeout(this.resizeDebounceTimer);
      this.resizeDebounceTimer = null;
    }
    if (this.resizeObserver) {
      this.resizeObserver.disconnect();
      this.resizeObserver = null;
    }

    if (this.mapboxDraw && this.map) {
      this.map.removeControl(this.mapboxDraw as unknown as mapboxgl.IControl);
      this.mapboxDraw = null;
    }

    for (const [, div] of this.legendsMap) {
      if (div.parentNode) div.parentNode.removeChild(div);
    }
    this.legendsMap.clear();

    if (this.timeSliderContainer) {
      this.timeSliderContainer.remove();
      this.timeSliderContainer = null;
    }
    this.opacitySliderContainer.forEach((el) => el.remove());
    this.opacitySliderContainer.clear();
    if (this.styleSwitcherContainer) {
      this.styleSwitcherContainer.remove();
      this.styleSwitcherContainer = null;
    }
    if (this.swipeContainer) {
      this.swipeContainer.remove();
      this.swipeContainer = null;
    }
    if (this.coordinatesControl) {
      this.coordinatesControl.remove();
      this.coordinatesControl = null;
    }
    if (this.coordinatesHandler) {
      this.map?.off('mousemove', this.coordinatesHandler);
      this.coordinatesHandler = null;
    }

    this.colorbarsMap.forEach((cb) => {
      if (this.map) this.map.removeControl(cb as unknown as mapboxgl.IControl);
    });
    this.colorbarsMap.clear();
    if (this.searchControl && this.map) {
      this.map.removeControl(this.searchControl as unknown as mapboxgl.IControl);
      this.searchControl = null;
    }
    if (this.measureControl && this.map) {
      this.map.removeControl(this.measureControl as unknown as mapboxgl.IControl);
      this.measureControl = null;
    }
    if (this.printControl && this.map) {
      this.map.removeControl(this.printControl as unknown as mapboxgl.IControl);
      this.printControl = null;
    }
    if (this.controlGrid && this.map) {
      this.map.removeControl(this.controlGrid as unknown as mapboxgl.IControl);
      this.controlGrid = null;
    }

    if (this.deckOverlay && this.map) {
      this.map.removeControl(this.deckOverlay as unknown as mapboxgl.IControl);
      this.deckOverlay = null;
    }
    this.deckLayers.clear();

    this.animations.forEach((anim, _id) => {
      cancelAnimationFrame(anim.animationId);
      anim.marker.remove();
      if (anim.trailLayerId && this.map?.getLayer(anim.trailLayerId)) this.map.removeLayer(anim.trailLayerId);
      if (anim.trailSourceId && this.map?.getSource(anim.trailSourceId)) this.map.removeSource(anim.trailSourceId);
    });
    this.animations.clear();

    this.zarrLayers.forEach((_, id) => {
      if (this.map?.getLayer(id)) this.map.removeLayer(id);
    });
    this.zarrLayers.clear();
    this.videoSources.clear();

    if (this.lidarControl && this.map) {
      this.map.removeControl(this.lidarControl as unknown as mapboxgl.IControl);
      this.lidarControl = null;
    }
    this.lidarLayers.clear();

    this.markersMap.forEach((marker) => marker.remove());
    this.markersMap.clear();
    this.markerGroupsMap.clear();
    this.popupsMap.forEach((popup) => popup.remove());
    this.popupsMap.clear();

    if (this.layerControlRefreshTimer !== null) {
      window.clearTimeout(this.layerControlRefreshTimer);
      this.layerControlRefreshTimer = null;
    }
    if (this.layerControlStyleHandler && this.map) {
      this.map.off('styledata', this.layerControlStyleHandler);
      this.layerControlStyleHandler = null;
    }
    this.layerControl = null;

    this.controlsMap.forEach((control) => {
      if (this.map) this.map.removeControl(control);
    });
    this.controlsMap.clear();

    if (this.map) {
      this.map.remove();
      this.map = null;
    }
    if (this.mapContainer) {
      this.mapContainer.remove();
      this.mapContainer = null;
    }
  }
}
