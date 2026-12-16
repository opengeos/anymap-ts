/**
 * Standalone DeckGL map renderer powered directly by @deck.gl/core.
 *
 * Renders GPU-accelerated visualizations, native TileLayer basemaps, 3D views,
 * lighting effects, picking/tooltips, and interactive controls with zero
 * MapLibre or Mapbox dependencies.
 */

import {
  AmbientLight,
  Deck,
  DirectionalLight,
  FirstPersonView,
  FlyToInterpolator,
  LightingEffect,
  LinearInterpolator,
  MapView,
  OrbitView,
  OrthographicView,
  WebMercatorViewport,
  _GlobeView as GlobeView,
  type Layer,
  type PickingInfo,
  type View,
} from '@deck.gl/core';
import { ScatterplotLayer } from '@deck.gl/layers';
import { TripsLayer } from '@deck.gl/geo-layers';

import { BaseMapRenderer } from '../core/BaseMapRenderer';
import type { COGSource } from '../core/cogLayer';
import { unpackGeoArrow } from '../core/geoarrow';
import { createGeoArrowDeckLayer } from '../core/geoarrowDeck';
import { queryRemoteGeoParquet, executeDuckDBSpatialSql } from '../core/duckdbGeoParquet';
import { pointInPolygon, type ScreenSelectionGeometry } from '../core/selectionControl';
import type { MapWidgetModel } from '../types/anywidget';
import type {
  ControlPosition,
  DeckLayerMeta,
  DeckLightingConfig,
  DeckMarkerItem,
  DeckTooltipConfig,
  DeckViewState,
  DeckViewType,
} from '../types/deckgl';
import {
  createBasemapTileLayer,
  createDeckLayer,
  makeAccessor,
  makeColorAccessor,
  parseColorToRgba,
} from './DeckGLLayerFactory';
import { DeckGLUI } from './DeckGLUI';

interface LayerEntry {
  id: string;
  type: string;
  label: string;
  kwargs: Record<string, unknown>;
  layer: Layer;
  visible: boolean;
  opacity: number;
  isBasemap: boolean;
  attribution?: string;
  dataLoadToken: number;
}

interface TripsAnimationState {
  frameId: number;
  lastTime: number;
  speed: number;
  loopLength: number;
  currentTime: number;
  paused: boolean;
}

interface TripsLayerConfig {
  id: string;
  data: unknown[];
  pickable: boolean;
  opacity: number;
  widthMinPixels: number;
  trailLength: number;
  currentTime: number;
  fadeTrail: boolean;
  jointRounded: boolean;
  capRounded: boolean;
  getPath: unknown;
  getTimestamps: unknown;
  getColor: unknown;
}

const MARKERS_LAYER_ID = '__anymap_deckgl_markers__';

/**
 * Compute `[west, south, east, north]` bounding box from a GeoJSON object.
 */
function computeGeoJsonBounds(geojson: unknown): [number, number, number, number] | null {
  let west = Infinity;
  let south = Infinity;
  let east = -Infinity;
  let north = -Infinity;

  const visitCoords = (coords: unknown): void => {
    if (!Array.isArray(coords) || coords.length === 0) return;
    if (typeof coords[0] === 'number' && typeof coords[1] === 'number') {
      const lng = coords[0];
      const lat = coords[1];
      if (Number.isFinite(lng) && Number.isFinite(lat)) {
        if (lng < west) west = lng;
        if (lng > east) east = lng;
        if (lat < south) south = lat;
        if (lat > north) north = lat;
      }
      return;
    }
    for (const item of coords) {
      visitCoords(item);
    }
  };

  const visit = (obj: unknown): void => {
    if (!obj || typeof obj !== 'object') return;
    const rec = obj as Record<string, unknown>;
    if (rec.type === 'FeatureCollection' && Array.isArray(rec.features)) {
      for (const f of rec.features) visit(f);
    } else if (rec.type === 'Feature') {
      visit(rec.geometry);
    } else if (rec.type === 'GeometryCollection' && Array.isArray(rec.geometries)) {
      for (const g of rec.geometries) visit(g);
    } else if ('coordinates' in rec) {
      visitCoords(rec.coordinates);
    }
  };

  visit(geojson);
  if (!Number.isFinite(west) || !Number.isFinite(south)) return null;
  return [west, south, east, north];
}

/**
 * Extract a JSON-safe summary of a picked object to send to Python.
 */
function sanitizePickedObject(obj: unknown): Record<string, unknown> | null {
  if (!obj || typeof obj !== 'object') return null;
  const rec = obj as Record<string, unknown>;
  const source =
    rec.properties && typeof rec.properties === 'object'
      ? (rec.properties as Record<string, unknown>)
      : rec;
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(source)) {
    if (
      v === null ||
      typeof v === 'string' ||
      typeof v === 'number' ||
      typeof v === 'boolean'
    ) {
      out[k] = v;
    }
  }
  return out;
}

/**
 * Pure standalone DeckGL renderer extending BaseMapRenderer<Deck<View>>.
 */
export class DeckGLRenderer extends BaseMapRenderer<Deck<View>> {
  private canvasHost: HTMLDivElement | null = null;
  private ui: DeckGLUI | null = null;
  private basemapEntries: globalThis.Map<string, LayerEntry> = new globalThis.Map();
  private layerEntries: globalThis.Map<string, LayerEntry> = new globalThis.Map();
  private markers: globalThis.Map<string, DeckMarkerItem> = new globalThis.Map();
  private markersLayer: Layer | null = null;
  private activePopupMarkerId: string | null = null;
  private tripsConfigs: globalThis.Map<string, TripsLayerConfig> = new globalThis.Map();
  private tripsAnimations: globalThis.Map<string, TripsAnimationState> = new globalThis.Map();
  private viewState: DeckViewState;
  private initialViewState: DeckViewState;
  private viewType: DeckViewType = 'map';
  private tooltipConfig: boolean | string | DeckTooltipConfig = true;
  private lightingEffect: LightingEffect | null = null;
  private resizeObserver: ResizeObserver | null = null;
  private resizeTimer: ReturnType<typeof setTimeout> | null = null;
  private syncTimer: ReturnType<typeof setTimeout> | null = null;
  private isSyncingFromView: boolean = false;
  private isDestroyed: boolean = false;
  private isHoveringPickable: boolean = false;
  private nextDataLoadToken: number = 0;

  constructor(model: MapWidgetModel, el: HTMLElement) {
    super(model, el);

    const center = (model.get('center') as [number, number] | undefined) || [0, 0];
    const zoom = (model.get('zoom') as number | null | undefined) ?? 2;
    const pitch = (model.get('pitch') as number | null | undefined) ?? 0;
    const bearing = (model.get('bearing') as number | null | undefined) ?? 0;
    const minZoom = (model.get('min_zoom') as number | null | undefined) ?? 0;
    const maxZoom = (model.get('max_zoom') as number | null | undefined) ?? 20;
    const minPitch = (model.get('min_pitch') as number | null | undefined) ?? 0;
    const maxPitch = (model.get('max_pitch') as number | null | undefined) ?? 85;

    this.viewState = {
      longitude: center[0] ?? 0,
      latitude: center[1] ?? 0,
      zoom,
      pitch,
      bearing,
      minZoom,
      maxZoom,
      minPitch,
      maxPitch,
    };
    const savedInitial = model.get('initial_view_state') as Partial<DeckViewState> | undefined;
    this.initialViewState =
      savedInitial && typeof savedInitial === 'object'
        ? { ...this.viewState, ...savedInitial }
        : { ...this.viewState };

    const rawViewType = model.get('view_type') as string | undefined;
    if (rawViewType) {
      this.viewType = this.normalizeViewType(rawViewType);
    }

    const rawTooltip = model.get('hover_tooltip') as boolean | string | DeckTooltipConfig | undefined;
    if (rawTooltip !== undefined) {
      this.tooltipConfig = rawTooltip;
    }

    this.lightingEffect = this.createDefaultLighting();
    this.registerMethods();
  }

  private normalizeViewType(raw: string): DeckViewType {
    const v = raw.toLowerCase().trim();
    if (v === 'globe' || v === 'orbit' || v === 'orthographic' || v === 'first-person') {
      return v;
    }
    return 'map';
  }

  private createDefaultLighting(): LightingEffect {
    const ambientLight = new AmbientLight({
      color: [255, 255, 255],
      intensity: 1.0,
    });
    const directionalLight = new DirectionalLight({
      color: [255, 255, 255],
      intensity: 1.5,
      direction: [-1, -3, -1],
    });
    return new LightingEffect({ ambientLight, directionalLight });
  }

  private createViewInstance(viewType: DeckViewType): View {
    switch (viewType) {
      case 'globe':
        return new GlobeView({ id: 'globe', resolution: 10 });
      case 'orbit':
        return new OrbitView({ id: 'orbit' });
      case 'orthographic':
        return new OrthographicView({ id: 'orthographic' });
      case 'first-person':
        return new FirstPersonView({ id: 'first-person' });
      case 'map':
      default:
        return new MapView({ id: 'map', repeat: true });
    }
  }

  /**
   * Register all Python -> JS method handlers.
   */
  private registerMethods(): void {
    // Basemap
    this.registerMethod('addBasemap', this.handleAddBasemap.bind(this));
    this.registerMethod('removeBasemap', this.handleRemoveBasemap.bind(this));

    // Core DeckGL layers
    this.registerMethod('addScatterplotLayer', this.makeLayerHandler('ScatterplotLayer'));
    this.registerMethod('addArcLayer', this.makeLayerHandler('ArcLayer'));
    this.registerMethod('addLineLayer', this.makeLayerHandler('LineLayer'));
    this.registerMethod('addPathLayer', this.makeLayerHandler('PathLayer'));
    this.registerMethod('addPolygonLayer', this.makeLayerHandler('PolygonLayer'));
    this.registerMethod('addSolidPolygonLayer', this.makeLayerHandler('SolidPolygonLayer'));
    this.registerMethod('addIconLayer', this.makeLayerHandler('IconLayer'));
    this.registerMethod('addTextLayer', this.makeLayerHandler('TextLayer'));
    this.registerMethod('addPointCloudLayer', this.makeLayerHandler('PointCloudLayer'));
    this.registerMethod('addBitmapLayer', this.makeLayerHandler('BitmapLayer'));
    this.registerMethod('addColumnLayer', this.makeLayerHandler('ColumnLayer'));
    this.registerMethod('addGridCellLayer', this.makeLayerHandler('GridCellLayer'));
    this.registerMethod('addGeoJsonLayer', this.handleAddGeoJsonLayer.bind(this));
    this.registerMethod('addGeoJSON', this.handleAddGeoJsonLayer.bind(this));
    this.registerMethod('addGeoArrowLayer', this.handleAddGeoArrowLayer.bind(this));
    this.registerMethod('removeGeoArrowLayer', this.handleRemoveLayer.bind(this));
    this.registerMethod('addGeoParquetLayer', this.handleAddGeoParquetLayer.bind(this));
    this.registerMethod('removeGeoParquetLayer', this.handleRemoveLayer.bind(this));
    this.registerMethod('querySql', this.handleQuerySql.bind(this));

    // Aggregation layers
    this.registerMethod('addHexagonLayer', this.makeLayerHandler('HexagonLayer'));
    this.registerMethod('addHeatmapLayer', this.makeLayerHandler('HeatmapLayer'));
    this.registerMethod('addGridLayer', this.makeLayerHandler('GridLayer'));
    this.registerMethod('addContourLayer', this.makeLayerHandler('ContourLayer'));
    this.registerMethod('addScreenGridLayer', this.makeLayerHandler('ScreenGridLayer'));

    // Geo layers
    this.registerMethod('addTripsLayer', this.handleAddTripsLayer.bind(this));
    this.registerMethod('addTileLayer', this.makeLayerHandler('TileLayer'));
    this.registerMethod('addMVTLayer', this.makeLayerHandler('MVTLayer'));
    this.registerMethod('addTile3DLayer', this.makeLayerHandler('Tile3DLayer'));
    this.registerMethod('addTerrainLayer', this.makeLayerHandler('TerrainLayer'));
    this.registerMethod('addGreatCircleLayer', this.makeLayerHandler('GreatCircleLayer'));
    this.registerMethod('addH3HexagonLayer', this.makeLayerHandler('H3HexagonLayer'));
    this.registerMethod('addH3ClusterLayer', this.makeLayerHandler('H3ClusterLayer'));
    this.registerMethod('addS2Layer', this.makeLayerHandler('S2Layer'));
    this.registerMethod('addQuadkeyLayer', this.makeLayerHandler('QuadkeyLayer'));
    this.registerMethod('addGeohashLayer', this.makeLayerHandler('GeohashLayer'));
    this.registerMethod('addWMSLayer', this.makeLayerHandler('WMSLayer'));

    // Mesh layers
    this.registerMethod('addSimpleMeshLayer', this.makeLayerHandler('SimpleMeshLayer'));
    this.registerMethod('addScenegraphLayer', this.makeLayerHandler('ScenegraphLayer'));

    // Raster / COG layer
    this.registerMethod('addCOGLayer', this.handleAddCOGLayer.bind(this));

    // Generic layer router
    this.registerMethod('addDeckGLLayer', this.handleAddDeckGLLayer.bind(this));

    // Layer management
    this.registerMethod('removeDeckLayer', this.handleRemoveLayer.bind(this));
    this.registerMethod('removeLayer', this.handleRemoveLayer.bind(this));
    this.registerMethod('removeArcLayer', this.handleRemoveLayer.bind(this));
    this.registerMethod('removePointCloudLayer', this.handleRemoveLayer.bind(this));
    this.registerMethod('updateDeckLayer', this.handleUpdateDeckLayer.bind(this));
    this.registerMethod('setDeckLayerVisibility', this.handleSetLayerVisibility.bind(this));
    this.registerMethod('setVisibility', this.handleSetLayerVisibility.bind(this));
    this.registerMethod('setDeckLayerOpacity', this.handleSetLayerOpacity.bind(this));
    this.registerMethod('setOpacity', this.handleSetLayerOpacity.bind(this));
    this.registerMethod('clearLayers', this.handleClearLayers.bind(this));

    // Trips animation controls
    this.registerMethod('setTripsTime', this.handleSetTripsTime.bind(this));
    this.registerMethod('pauseTrips', this.handlePauseTrips.bind(this));
    this.registerMethod('playTrips', this.handlePlayTrips.bind(this));

    // Markers
    this.registerMethod('addMarker', this.handleAddMarker.bind(this));
    this.registerMethod('removeMarker', this.handleRemoveMarker.bind(this));
    this.registerMethod('clearMarkers', this.handleClearMarkers.bind(this));

    // Camera / View / Navigation
    this.registerMethod('setCenter', this.handleSetCenter.bind(this));
    this.registerMethod('setZoom', this.handleSetZoom.bind(this));
    this.registerMethod('setPitch', this.handleSetPitch.bind(this));
    this.registerMethod('setBearing', this.handleSetBearing.bind(this));
    this.registerMethod('setViewState', this.handleSetViewState.bind(this));
    this.registerMethod('flyTo', this.handleFlyTo.bind(this));
    this.registerMethod('easeTo', this.handleEaseTo.bind(this));
    this.registerMethod('fitBounds', this.handleFitBounds.bind(this));
    this.registerMethod('resetView', this.handleResetView.bind(this));
    this.registerMethod('setView', this.handleSetView.bind(this));

    // Lighting, background, tooltip
    this.registerMethod('setLighting', this.handleSetLighting.bind(this));
    this.registerMethod('setBackgroundColor', this.handleSetBackgroundColor.bind(this));
    this.registerMethod('setTooltip', this.handleSetTooltip.bind(this));

    // Controls & UI
    this.registerMethod('addControl', this.handleAddControl.bind(this));
    this.registerMethod('removeControl', this.handleRemoveControl.bind(this));
    this.registerMethod('addLayerControl', this.handleAddLayerControl.bind(this));
    this.registerMethod('removeLayerControl', this.handleRemoveLayerControl.bind(this));
    this.registerMethod('addLegend', this.handleAddLegend.bind(this));
    this.registerMethod('removeLegend', this.handleRemoveControl.bind(this));
    this.registerMethod('addColorbar', this.handleAddColorbar.bind(this));
    this.registerMethod('removeColorbar', this.handleRemoveControl.bind(this));
  }

  // =========================================================================
  // Lifecycle
  // =========================================================================

  async initialize(): Promise<void> {
    const container = this.createMapContainer();
    container.classList.add('anymap-deckgl-root');
    const bgColor = (this.model.get('background_color') as string | undefined) || '#0d1117';
    container.style.backgroundColor = bgColor;

    // Dedicated host div for DeckGL canvas
    this.canvasHost = document.createElement('div');
    this.canvasHost.className = 'anymap-deckgl-canvas-host';
    container.appendChild(this.canvasHost);

    // Interactive UI overlay
    this.ui = new DeckGLUI(container, {
      zoomIn: () => this.stepZoom(1),
      zoomOut: () => this.stepZoom(-1),
      resetNorth: () => this.animateTo({ bearing: 0 }, 300),
      togglePitch: () => this.animateTo({ pitch: this.viewState.pitch > 10 ? 0 : 45 }, 400),
      resetView: () => this.handleResetView([], {}),
      toggleLayerVisibility: (id, visible) => this.handleSetLayerVisibility([id, visible], {}),
      setLayerOpacity: (id, opacity) => this.handleSetLayerOpacity([id, opacity], {}),
      removeLayer: (id) => this.handleRemoveLayer([id], {}),
      reorderLayers: (orderedIds) => this.reorderDataLayers(orderedIds),
    });

    // Create pure DeckGL instance
    this.map = this.createMap();
    this.ui.updateViewState(this.viewState);

    this.setupModelListeners();
    this.setupExtraTraitListeners();
    this.setupResizeObserver();

    // Process queued calls from standalone HTML export or pre-render state
    this.processJsCalls();
    this.isMapReady = true;
    this.processPendingCalls();
    this.syncBoundsToModel();
  }

  protected createMap(): Deck<View> {
    const view = this.createViewInstance(this.viewType);

    return new Deck({
      parent: this.canvasHost!,
      width: '100%',
      height: '100%',
      views: view,
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      viewState: this.buildDeckViewState() as any,
      controller: true,
      layers: [],
      effects: this.lightingEffect ? [this.lightingEffect] : [],
      onViewStateChange: ({ viewState }) => {
        if (this.isDestroyed) return;
        const {
          transitionDuration: _td,
          transitionInterpolator: _ti,
          transitionEasing: _te,
          transitionInterruption: _tint,
          ...cleanNext
        } = viewState as Partial<DeckViewState> & Record<string, unknown>;
        this.viewState = {
          ...this.viewState,
          ...(cleanNext as Partial<DeckViewState>),
        };
        delete this.viewState.transitionDuration;
        delete this.viewState.transitionInterpolator;
        if (this.map) {
          // eslint-disable-next-line @typescript-eslint/no-explicit-any
          this.map.setProps({ viewState: this.buildDeckViewState() as any });
        }
        this.ui?.updateViewState(this.viewState);
        this.scheduleViewStateSync();
      },
      onHover: (info: PickingInfo) => {
        if (this.isDestroyed) return;
        this.isHoveringPickable = Boolean(info.picked);
        if (info.picked && info.layer?.id === MARKERS_LAYER_ID && info.object) {
          const tooltipsEnabled =
            this.tooltipConfig !== false &&
            !(
              typeof this.tooltipConfig === 'object' &&
              this.tooltipConfig !== null &&
              this.tooltipConfig.enabled === false
            );
          const marker = info.object as DeckMarkerItem;
          if (tooltipsEnabled && marker.tooltip) {
            this.ui?.showTextTooltip(marker.tooltip, info.x, info.y);
          } else {
            this.ui?.hideTooltip();
          }
          return;
        }
        this.ui?.updateTooltip(info, this.tooltipConfig);
      },
      onClick: (info: PickingInfo) => {
        if (this.isDestroyed) return;
        this.handleDeckClick(info);
      },
      getCursor: ({ isDragging }) => {
        if (isDragging) return 'grabbing';
        if (this.isHoveringPickable) return 'pointer';
        return 'grab';
      },
      onError: (error: Error, layer?: Layer) => {
        console.error(
          `DeckGL error${layer ? ` in layer "${layer.id}"` : ''}:`,
          error,
        );
      },
    });
  }

  private buildDeckViewState(): Record<string, unknown> {
    if (this.viewType === 'orbit') {
      return {
        target: this.viewState.target ?? [0, 0, 0],
        zoom: this.viewState.zoom,
        rotationX: this.viewState.rotationX ?? this.viewState.pitch ?? 30,
        rotationOrbit: this.viewState.rotationOrbit ?? this.viewState.bearing ?? 0,
        minZoom: this.viewState.minZoom,
        maxZoom: this.viewState.maxZoom,
      };
    }
    if (this.viewType === 'orthographic') {
      return {
        target: this.viewState.target ?? [0, 0, 0],
        zoom: this.viewState.zoom,
        minZoom: this.viewState.minZoom,
        maxZoom: this.viewState.maxZoom,
      };
    }
    if (this.viewType === 'first-person') {
      const fpState: Record<string, unknown> = {
        longitude: this.viewState.longitude,
        latitude: this.viewState.latitude,
        position: this.viewState.position ?? [0, 0, 0],
        pitch: this.viewState.pitch,
        bearing: this.viewState.bearing,
        minPitch: this.viewState.minPitch,
        maxPitch: this.viewState.maxPitch,
      };
      if (this.viewState.fovy !== undefined) {
        fpState.fovy = this.viewState.fovy;
      }
      if (this.viewState.focalDistance !== undefined) {
        fpState.focalDistance = this.viewState.focalDistance;
      }
      return fpState;
    }
    if (this.viewType === 'globe') {
      return {
        longitude: this.viewState.longitude,
        latitude: this.viewState.latitude,
        zoom: this.viewState.zoom,
        minZoom: this.viewState.minZoom,
        maxZoom: this.viewState.maxZoom,
      };
    }
    return {
      longitude: this.viewState.longitude,
      latitude: this.viewState.latitude,
      zoom: this.viewState.zoom,
      pitch: this.viewState.pitch,
      bearing: this.viewState.bearing,
      minZoom: this.viewState.minZoom,
      maxZoom: this.viewState.maxZoom,
      minPitch: this.viewState.minPitch,
      maxPitch: this.viewState.maxPitch,
    };
  }

  private setupExtraTraitListeners(): void {
    const onBearingChange = () => {
      if (this.isSyncingFromView) return;
      const bearing = (this.model.get('bearing') as number | undefined) ?? 0;
      if (bearing === this.viewState.bearing) return;
      this.applyViewState({ bearing }, undefined, false);
    };
    const onPitchChange = () => {
      if (this.isSyncingFromView) return;
      const pitch = (this.model.get('pitch') as number | undefined) ?? 0;
      if (pitch === this.viewState.pitch) return;
      this.applyViewState({ pitch }, undefined, false);
    };
    const onViewTypeChange = () => {
      const vt = this.model.get('view_type') as string | undefined;
      if (vt) this.handleSetView([vt], {});
    };
    const onBgColorChange = () => {
      const color = this.model.get('background_color') as string | undefined;
      if (color) this.handleSetBackgroundColor([color], {});
    };
    const onTooltipChange = () => {
      const tip = this.model.get('hover_tooltip') as boolean | string | DeckTooltipConfig | undefined;
      if (tip !== undefined) {
        this.tooltipConfig = tip;
        if (!tip) this.ui?.hideTooltip();
      }
    };

    this.model.on('change:bearing', onBearingChange);
    this.model.on('change:pitch', onPitchChange);
    this.model.on('change:view_type', onViewTypeChange);
    this.model.on('change:background_color', onBgColorChange);
    this.model.on('change:hover_tooltip', onTooltipChange);

    this.modelListeners.push(
      () => this.model.off('change:bearing', onBearingChange),
      () => this.model.off('change:pitch', onPitchChange),
      () => this.model.off('change:view_type', onViewTypeChange),
      () => this.model.off('change:background_color', onBgColorChange),
      () => this.model.off('change:hover_tooltip', onTooltipChange),
    );
  }

  private setupResizeObserver(): void {
    if (!this.mapContainer || typeof ResizeObserver === 'undefined') return;
    this.resizeObserver = new ResizeObserver(() => {
      if (this.resizeTimer !== null) clearTimeout(this.resizeTimer);
      this.resizeTimer = setTimeout(() => {
        if (this.isDestroyed || !this.map) return;
        this.map.setProps({ width: '100%', height: '100%' });
        this.ui?.updateViewState(this.viewState);
        this.syncBoundsToModel();
        this.resizeTimer = null;
      }, 60);
    });
    this.resizeObserver.observe(this.mapContainer);
    this.resizeObserver.observe(this.el);
  }

  // =========================================================================
  // Trait Change Handlers
  // =========================================================================

  protected onCenterChange(): void {
    if (this.isSyncingFromView) return;
    const center = this.model.get('center') as [number, number] | undefined;
    if (Array.isArray(center) && center.length >= 2) {
      this.applyViewState({ longitude: center[0], latitude: center[1] }, undefined, false);
    }
  }

  protected onZoomChange(): void {
    if (this.isSyncingFromView) return;
    const zoom = this.model.get('zoom') as number | undefined;
    if (typeof zoom === 'number' && Number.isFinite(zoom)) {
      this.applyViewState({ zoom }, undefined, false);
    }
  }

  protected onStyleChange(): void {
    // Pure DeckGL does not use MapLibre style objects; basemaps are managed via addBasemap.
  }

  // =========================================================================
  // View State & Camera Helpers
  // =========================================================================

  private applyViewState(
    patch: Partial<DeckViewState>,
    options?: { duration?: number; interpolator?: 'fly' | 'linear' },
    syncCanonical: boolean = true,
  ): void {
    const clampedPitch =
      patch.pitch !== undefined
        ? Math.max(
            this.viewState.minPitch ?? 0,
            Math.min(this.viewState.maxPitch ?? 85, patch.pitch),
          )
        : this.viewState.pitch;
    const clampedZoom =
      patch.zoom !== undefined
        ? Math.max(
            this.viewState.minZoom ?? 0,
            Math.min(this.viewState.maxZoom ?? 24, patch.zoom),
          )
        : this.viewState.zoom;

    const next: DeckViewState = {
      ...this.viewState,
      ...patch,
      zoom: clampedZoom,
      pitch: clampedPitch,
    };
    delete next.transitionDuration;
    delete next.transitionInterpolator;

    this.viewState = next;
    if (this.map) {
      const deckViewState = this.buildDeckViewState();
      if (
        options?.duration &&
        options.duration > 0 &&
        (this.viewType === 'map' || this.viewType === 'globe')
      ) {
        deckViewState.transitionDuration = options.duration;
        deckViewState.transitionInterpolator =
          options.interpolator === 'fly'
            ? new FlyToInterpolator()
            : new LinearInterpolator(
                this.viewType === 'globe'
                  ? ['longitude', 'latitude', 'zoom']
                  : ['longitude', 'latitude', 'zoom', 'pitch', 'bearing'],
              );
      }
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      this.map.setProps({ viewState: deckViewState as any });
    }
    this.ui?.updateViewState(this.viewState);
    this.syncBoundsToModel();
    if (syncCanonical) {
      this.scheduleViewStateSync();
    }
  }

  private animateTo(patch: Partial<DeckViewState>, duration: number = 400): void {
    this.applyViewState(patch, { duration, interpolator: 'linear' });
  }

  private stepZoom(delta: number): void {
    this.animateTo({ zoom: this.viewState.zoom + delta }, 250);
  }

  private getContainerSize(): { width: number; height: number } {
    const width = this.mapContainer?.clientWidth || 800;
    const height = this.mapContainer?.clientHeight || 600;
    return { width: Math.max(width, 1), height: Math.max(height, 1) };
  }

  /**
   * Compute `[west, south, east, north]` viewport bounds using WebMercatorViewport.
   * For non-map views (globe, orbit, orthographic, first-person) this provides a
   * WebMercator approximation around the current longitude, latitude, and zoom.
   */
  private computeCurrentBounds(): [number, number, number, number] {
    const { width, height } = this.getContainerSize();
    try {
      const vp = new WebMercatorViewport({
        width,
        height,
        longitude: this.viewState.longitude,
        latitude: this.viewState.latitude,
        zoom: this.viewState.zoom,
        pitch: this.viewState.pitch,
        bearing: this.viewState.bearing,
      });
      const bounds = vp.getBounds();
      return [bounds[0], bounds[1], bounds[2], bounds[3]];
    } catch {
      return [-180, -85, 180, 85];
    }
  }

  private scheduleViewStateSync(): void {
    if (this.syncTimer !== null) clearTimeout(this.syncTimer);
    this.syncTimer = setTimeout(() => {
      this.syncTimer = null;
      if (this.isDestroyed) return;
      this.syncBoundsToModel(true);
    }, 120);
  }

  private syncBoundsToModel(emitMoveEnd: boolean = false): void {
    if (this.isDestroyed) return;
    const center: [number, number] = [this.viewState.longitude, this.viewState.latitude];
    const bounds = this.computeCurrentBounds();

    this.isSyncingFromView = true;
    try {
      this.model.set('current_center', center);
      this.model.set('current_zoom', this.viewState.zoom);
      this.model.set('current_bounds', bounds);
      this.model.set('viewport_bounds', bounds);
      if (emitMoveEnd) {
        this.model.set('center', center);
        this.model.set('zoom', this.viewState.zoom);
        this.model.set('pitch', this.viewState.pitch);
        this.model.set('bearing', this.viewState.bearing);
        this.sendEvent('moveend', {
          center,
          zoom: this.viewState.zoom,
          pitch: this.viewState.pitch,
          bearing: this.viewState.bearing,
          bounds,
        });
      }
      this.model.save_changes();
    } finally {
      this.isSyncingFromView = false;
    }
  }

  private handleDeckClick(info: PickingInfo): void {
    const coord = info.coordinate || [this.viewState.longitude, this.viewState.latitude];
    const lng = coord[0] ?? 0;
    const lat = coord[1] ?? 0;

    // Marker popup handling
    if (info.picked && info.layer?.id === MARKERS_LAYER_ID && info.object) {
      const marker = info.object as DeckMarkerItem;
      if (marker.popup) {
        this.activePopupMarkerId = marker.id;
        this.ui?.showPopup(info.x, info.y, marker.popup);
      } else {
        this.activePopupMarkerId = null;
        this.ui?.hidePopup();
      }
    } else {
      this.activePopupMarkerId = null;
      this.ui?.hidePopup();
    }

    const pickedSummary = info.picked ? sanitizePickedObject(info.object) : null;
    const payload = {
      lng,
      lat,
      point: [info.x, info.y],
      layer: info.layer?.id ?? null,
      index: info.index ?? -1,
      object: pickedSummary,
    };

    this.model.set('clicked', payload);
    this.sendEvent('click', {
      lngLat: [lng, lat],
      point: [info.x, info.y],
      layer: info.layer?.id ?? null,
      object: pickedSummary,
    });
    this.model.save_changes();
  }

  // =========================================================================
  // Layer Stack Synchronization
  // =========================================================================

  private rebuildMarkersLayer(): void {
    const visibleMarkers = Array.from(this.markers.values()).filter(
      (m) => m.visible !== false
    );
    if (visibleMarkers.length === 0) {
      this.markersLayer = null;
      return;
    }
    this.markersLayer = new ScatterplotLayer<DeckMarkerItem>({
      id: MARKERS_LAYER_ID,
      data: visibleMarkers,
      pickable: true,
      stroked: true,
      filled: true,
      radiusUnits: 'pixels',
      getPosition: (d) => d.coordinates,
      getRadius: (d) => d.radius,
      getFillColor: (d) => {
        const op = d.opacity ?? 1;
        return [d.color[0], d.color[1], d.color[2], Math.round(d.color[3] * op)];
      },
      getLineColor: (d) => [255, 255, 255, Math.round(255 * (d.opacity ?? 1))],
      lineWidthMinPixels: 2,
    });
  }

  private renderLayers(notifyUI: boolean = true): void {
    if (!this.map || this.isDestroyed) return;

    const layers: Layer[] = [];
    for (const entry of this.basemapEntries.values()) {
      layers.push(entry.layer);
    }
    for (const entry of this.layerEntries.values()) {
      layers.push(entry.layer);
    }
    if (this.markersLayer) {
      layers.push(this.markersLayer);
    }

    this.map.setProps({ layers });
    if (notifyUI) {
      this.notifyUIOfLayers();
    }
  }

  private notifyUIOfLayers(): void {
    if (!this.ui) return;
    const metas: DeckLayerMeta[] = [];
    for (const entry of this.layerEntries.values()) {
      metas.push({
        id: entry.id,
        type: entry.type,
        label: entry.label,
        visible: entry.visible,
        opacity: entry.opacity,
        isBasemap: false,
        attribution: entry.attribution,
      });
    }
    for (const entry of this.basemapEntries.values()) {
      metas.push({
        id: entry.id,
        type: entry.type,
        label: entry.label,
        visible: entry.visible,
        opacity: entry.opacity,
        isBasemap: true,
        attribution: entry.attribution,
      });
    }
    this.ui.updateLayers(metas);
  }

  private addOrReplaceDataLayer(
    layerType: string,
    kwargs: Record<string, unknown>,
    layer: Layer,
    dataLoadToken?: number,
  ): void {
    const id = layer.id;
    if (layerType !== 'TripsLayer') {
      this.stopTripsAnimation(id);
      this.tripsConfigs.delete(id);
    }
    const entry: LayerEntry = {
      id,
      type: layerType,
      label: (kwargs.label as string) || id,
      kwargs: { ...kwargs, id },
      layer,
      visible: kwargs.visible !== false,
      opacity: (kwargs.opacity as number) ?? (layer.props?.opacity as number | undefined) ?? 1,
      isBasemap: false,
      attribution: kwargs.attribution as string | undefined,
      dataLoadToken: dataLoadToken ?? ++this.nextDataLoadToken,
    };
    this.layerEntries.set(id, entry);
    this.renderLayers();
  }

  private makeLayerHandler(
    layerType: string,
  ): (args: unknown[], kwargs: Record<string, unknown>) => void {
    return (_args: unknown[], kwargs: Record<string, unknown>) => {
      const layer = createDeckLayer(layerType, kwargs);
      if (layer) {
        this.addOrReplaceDataLayer(layerType, kwargs, layer);
      }
    };
  }

  // =========================================================================
  // Basemap Handlers (Native DeckGL TileLayer + BitmapLayer)
  // =========================================================================

  private handleAddBasemap(args: unknown[], kwargs: Record<string, unknown>): void {
    const url = (args[0] as string) || (kwargs.url as string);
    if (!url) return;

    const name = (kwargs.name as string) || 'basemap';
    const id = (kwargs.id as string) || `basemap-${name}`;
    const opacity = (kwargs.opacity as number) ?? 1;
    const visible = kwargs.visible !== false;
    const attribution = (kwargs.attribution as string) || '';

    const layer = createBasemapTileLayer(id, url, {
      opacity,
      visible,
      minZoom: (kwargs.minZoom as number) ?? 0,
      maxZoom: (kwargs.maxZoom as number) ?? 19,
      tileSize: (kwargs.tileSize as number) ?? 256,
      referrerPolicy: kwargs.referrerPolicy as ReferrerPolicy | undefined,
    });

    this.basemapEntries.set(id, {
      id,
      type: 'TileLayer',
      label: name,
      kwargs: { ...kwargs, id, url, name, opacity, visible, attribution },
      layer,
      visible,
      opacity,
      isBasemap: true,
      attribution,
      dataLoadToken: ++this.nextDataLoadToken,
    });
    this.renderLayers();
  }

  private handleRemoveBasemap(args: unknown[], _kwargs: Record<string, unknown>): void {
    const [nameOrId] = args as [string];
    if (!nameOrId) return;
    if (this.basemapEntries.delete(nameOrId) || this.basemapEntries.delete(`basemap-${nameOrId}`)) {
      this.renderLayers();
    }
  }

  // =========================================================================
  // Specialized Layer Handlers
  // =========================================================================

  private buildCogCallbacks(id: string, fitBounds: boolean): { onSourceLoad: (source: COGSource) => void } {
    return {
      onSourceLoad: (source: COGSource) => {
        if (fitBounds && !this.isDestroyed && this.layerEntries.has(id)) {
          const { west, south, east, north } = source.geographicBounds;
          this.handleFitBounds([[west, south, east, north]], {
            padding: 40,
            duration: 1000,
          });
        }
      },
    };
  }

  private handleAddGeoJsonLayer(_args: unknown[], kwargs: Record<string, unknown>): void {
    const wantsFitBounds = kwargs.fitBounds === true;
    const isRemote = typeof kwargs.data === 'string';
    const loadToken = ++this.nextDataLoadToken;
    let layerId: string | null = null;
    const layer = createDeckLayer(
      'GeoJsonLayer',
      kwargs,
      wantsFitBounds && isRemote
        ? {
            onDataLoad: (loadedData: unknown) => {
              if (this.isDestroyed || !layerId) return;
              const current = this.layerEntries.get(layerId);
              if (!current || current.dataLoadToken !== loadToken) return;
              const bounds = computeGeoJsonBounds(loadedData);
              if (bounds) {
                this.handleFitBounds([bounds], { padding: 50, duration: 800 });
              }
            },
          }
        : undefined,
    );
    if (!layer) return;
    layerId = layer.id;
    this.addOrReplaceDataLayer('GeoJsonLayer', kwargs, layer, loadToken);

    if (wantsFitBounds && !isRemote && kwargs.data && typeof kwargs.data === 'object') {
      const bounds = computeGeoJsonBounds(kwargs.data);
      if (bounds) {
        this.handleFitBounds([bounds], { padding: 50, duration: 800 });
      }
    }
  }

  private handleAddCOGLayer(_args: unknown[], kwargs: Record<string, unknown>): void {
    const id = (kwargs.id as string) || `cog-${Date.now()}`;
    const fitBounds = kwargs.fitBounds !== false;

    const layer = createDeckLayer(
      'COGLayer',
      { ...kwargs, id },
      this.buildCogCallbacks(id, fitBounds),
    );
    if (layer) {
      this.addOrReplaceDataLayer('COGLayer', { ...kwargs, id }, layer);
    }
  }

  private handleAddDeckGLLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    const layerType = kwargs.layerType as string;
    if (!layerType) {
      console.warn('addDeckGLLayer called without layerType');
      return;
    }
    if (layerType === 'TripsLayer') {
      this.handleAddTripsLayer(args, kwargs);
      return;
    }
    if (layerType === 'COGLayer') {
      this.handleAddCOGLayer(args, kwargs);
      return;
    }
    if (layerType === 'GeoJsonLayer') {
      this.handleAddGeoJsonLayer(args, kwargs);
      return;
    }
    const layer = createDeckLayer(layerType, kwargs);
    if (layer) {
      this.addOrReplaceDataLayer(layerType, kwargs, layer);
    }
  }

  // =========================================================================
  // TripsLayer & Animation
  // =========================================================================

  private normalizeTimestampValues(value: unknown): number[] {
    if (typeof value === 'number' && Number.isFinite(value)) return [value];
    if (Array.isArray(value)) {
      return value.filter((v): v is number => typeof v === 'number' && Number.isFinite(v));
    }
    if (value && typeof value === 'object' && typeof (value as ArrayLike<number>).length === 'number') {
      return Array.from(value as ArrayLike<number>).filter(
        (v): v is number => typeof v === 'number' && Number.isFinite(v),
      );
    }
    return [];
  }

  private getMaxTimestamp(data: unknown[], accessor: unknown): number {
    let maxTs = 0;
    for (const row of data) {
      const value =
        typeof accessor === 'function' ? (accessor as (d: unknown) => unknown)(row) : accessor;
      for (const ts of this.normalizeTimestampValues(value)) {
        if (ts > maxTs) maxTs = ts;
      }
    }
    return maxTs;
  }

  private buildTripsLayer(
    cfg: TripsLayerConfig,
    opacity: number,
    visible: boolean,
    currentTime: number,
  ): Layer {
    return new TripsLayer({
      id: cfg.id,
      data: cfg.data,
      pickable: cfg.pickable,
      opacity,
      visible,
      widthMinPixels: cfg.widthMinPixels,
      trailLength: cfg.trailLength,
      currentTime,
      fadeTrail: cfg.fadeTrail,
      jointRounded: cfg.jointRounded,
      capRounded: cfg.capRounded,
      getPath: cfg.getPath,
      getTimestamps: cfg.getTimestamps,
      getColor: cfg.getColor,
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
    } as any);
  }

  private handleAddTripsLayer(_args: unknown[], kwargs: Record<string, unknown>): void {
    const id = (kwargs.id as string) || `trips-${Date.now()}`;
    const data = (kwargs.data as unknown[]) || [];

    const getTimestamps = makeAccessor(kwargs.getTimestamps, 'timestamps', (d) => d.timestamps);
    const getPath = makeAccessor(
      kwargs.getPath,
      'waypoints',
      (d) => d.waypoints || d.path || d.coordinates,
    );
    const getColor = makeColorAccessor(kwargs.getColor ?? kwargs.color, 'color', () => [253, 128, 93]);
    const fadeTrail = (kwargs.fadeTrail as boolean) ?? true;
    const jointRounded = (kwargs.jointRounded as boolean) ?? true;
    const capRounded = (kwargs.capRounded as boolean) ?? true;
    const pickable = kwargs.pickable !== false;
    const opacity = (kwargs.opacity as number) ?? 0.8;
    const widthMinPixels = (kwargs.widthMinPixels as number) ?? 2;
    const trailLength = (kwargs.trailLength as number) ?? 180;
    const currentTime = (kwargs.currentTime as number) ?? 0;
    const shouldAnimate = kwargs.animate !== false;

    const maxTimestamp = this.getMaxTimestamp(data, getTimestamps);
    const loopLength = Math.max(maxTimestamp + trailLength, trailLength * 2, 1);
    // Animated trips start at the normalized requested current_time so the initial
    // layer and first animation frame match; static layers keep the exact currentTime.
    const initialTime = shouldAnimate
      ? ((currentTime % loopLength) + loopLength) % loopLength
      : currentTime;

    const config: TripsLayerConfig = {
      id,
      data,
      pickable,
      opacity,
      widthMinPixels,
      trailLength,
      currentTime: initialTime,
      fadeTrail,
      jointRounded,
      capRounded,
      getPath,
      getTimestamps,
      getColor,
    };
    this.tripsConfigs.set(id, config);

    const layer = this.buildTripsLayer(config, opacity, kwargs.visible !== false, initialTime);

    this.addOrReplaceDataLayer('TripsLayer', { ...kwargs, id }, layer);

    if (shouldAnimate) {
      const speed = (kwargs.animationSpeed as number) ?? (kwargs.speed as number) ?? 30;
      this.startTripsAnimation(id, trailLength, initialTime, speed);
    } else {
      this.stopTripsAnimation(id);
    }
  }

  private startTripsAnimation(
    layerId: string,
    trailLength: number,
    startTime: number,
    speed: number,
  ): void {
    this.stopTripsAnimation(layerId);

    const config = this.tripsConfigs.get(layerId);
    if (!config || typeof requestAnimationFrame === 'undefined') return;

    const maxTimestamp = this.getMaxTimestamp(config.data, config.getTimestamps);
    const loopLength = Math.max(maxTimestamp + trailLength, trailLength * 2, 1);

    const state: TripsAnimationState = {
      frameId: 0,
      lastTime: 0,
      speed,
      loopLength,
      currentTime: ((startTime % loopLength) + loopLength) % loopLength,
      paused: false,
    };

    const tick = (now: number) => {
      if (this.isDestroyed) return;
      const current = this.tripsAnimations.get(layerId);
      const cfg = this.tripsConfigs.get(layerId);
      const entry = this.layerEntries.get(layerId);
      if (!current || !cfg || !entry || current.paused) return;

      if (!current.lastTime) current.lastTime = now;
      const dt = (now - current.lastTime) / 1000;
      current.lastTime = now;
      current.currentTime = (current.currentTime + dt * current.speed) % current.loopLength;
      cfg.currentTime = current.currentTime;

      entry.layer = this.buildTripsLayer(cfg, entry.opacity, entry.visible, current.currentTime);
      this.renderLayers(false);

      current.frameId = requestAnimationFrame(tick);
    };

    state.frameId = requestAnimationFrame(tick);
    this.tripsAnimations.set(layerId, state);
  }

  private stopTripsAnimation(layerId: string): void {
    const anim = this.tripsAnimations.get(layerId);
    if (!anim) return;
    if (anim.frameId && typeof cancelAnimationFrame !== 'undefined') {
      cancelAnimationFrame(anim.frameId);
    }
    this.tripsAnimations.delete(layerId);
  }

  private handleSetTripsTime(args: unknown[], kwargs: Record<string, unknown>): void {
    const layerId = (args[0] as string) || (kwargs.id as string);
    const currentTime = (args[1] as number) ?? (kwargs.currentTime as number) ?? 0;
    const cfg = this.tripsConfigs.get(layerId);
    const entry = this.layerEntries.get(layerId);
    if (!cfg || !entry) return;

    cfg.currentTime = currentTime;
    const anim = this.tripsAnimations.get(layerId);
    if (anim) anim.currentTime = currentTime;

    entry.layer = this.buildTripsLayer(cfg, entry.opacity, entry.visible, currentTime);
    this.renderLayers();
  }

  private handlePauseTrips(args: unknown[], kwargs: Record<string, unknown>): void {
    const layerId = (args[0] as string) || (kwargs.id as string);
    const anim = this.tripsAnimations.get(layerId);
    if (!anim) return;
    if (anim.frameId && typeof cancelAnimationFrame !== 'undefined') {
      cancelAnimationFrame(anim.frameId);
    }
    anim.frameId = 0;
    anim.paused = true;
    anim.lastTime = 0;
  }

  private handlePlayTrips(args: unknown[], kwargs: Record<string, unknown>): void {
    const layerId = (args[0] as string) || (kwargs.id as string);
    const explicitSpeed =
      typeof kwargs.speed === 'number' && Number.isFinite(kwargs.speed)
        ? kwargs.speed
        : undefined;
    const anim = this.tripsAnimations.get(layerId);
    const cfg = this.tripsConfigs.get(layerId);
    if (anim && cfg) {
      const nextSpeed = explicitSpeed ?? anim.speed;
      if (anim.paused || !anim.frameId) {
        this.startTripsAnimation(layerId, cfg.trailLength, anim.currentTime, nextSpeed);
      } else {
        anim.speed = nextSpeed;
      }
    } else if (cfg) {
      const speed = explicitSpeed ?? 30;
      this.startTripsAnimation(layerId, cfg.trailLength, cfg.currentTime, speed);
    }
  }

  // =========================================================================
  // Layer Management Handlers
  // =========================================================================

  private handleRemoveLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = (args[0] as string) || (kwargs.id as string);
    if (!id) return;
    if (this.layerEntries.delete(id)) {
      this.stopTripsAnimation(id);
      this.tripsConfigs.delete(id);
      this.renderLayers();
      return;
    }
    if (this.basemapEntries.delete(id)) {
      this.renderLayers();
    }
  }

  private reorderDataLayers(orderedIds: string[]): void {
    // UI lists topmost layer first; DeckGL renders bottom-to-top
    const renderOrder = [...orderedIds].reverse();
    const next = new globalThis.Map<string, LayerEntry>();
    for (const id of renderOrder) {
      const entry = this.layerEntries.get(id);
      if (entry) next.set(id, entry);
    }
    for (const [id, entry] of this.layerEntries.entries()) {
      if (!next.has(id)) next.set(id, entry);
    }
    this.layerEntries = next;
    this.renderLayers();
  }

  private handleUpdateDeckLayer(_args: unknown[], kwargs: Record<string, unknown>): void {
    const id = kwargs.id as string;
    if (!id) return;

    const entry = this.layerEntries.get(id);
    if (!entry) return;

    const mergedKwargs: Record<string, unknown> = { ...entry.kwargs, ...kwargs, id };
    const existingTripsCfg =
      entry.type === 'TripsLayer' ? this.tripsConfigs.get(id) : undefined;
    if (
      entry.type === 'TripsLayer' &&
      typeof kwargs.currentTime !== 'number' &&
      existingTripsCfg
    ) {
      mergedKwargs.currentTime = existingTripsCfg.currentTime;
    }
    const callbacks =
      entry.type === 'COGLayer'
        ? this.buildCogCallbacks(id, mergedKwargs.fitBounds !== false)
        : undefined;
    const updated = createDeckLayer(entry.type, mergedKwargs, callbacks);
    if (!updated) return;

    entry.kwargs = mergedKwargs;
    entry.layer = updated;
    if (kwargs.visible !== undefined) entry.visible = Boolean(kwargs.visible);
    if (typeof kwargs.opacity === 'number') entry.opacity = kwargs.opacity;

    if (entry.type === 'TripsLayer') {
      const existingCfg = existingTripsCfg;
      const data = (mergedKwargs.data as unknown[]) || existingCfg?.data || [];
      const getTimestamps = makeAccessor(
        mergedKwargs.getTimestamps,
        'timestamps',
        (d) => d.timestamps,
      );
      const getPath = makeAccessor(
        mergedKwargs.getPath,
        'waypoints',
        (d) => d.waypoints || d.path || d.coordinates,
      );
      const getColor = makeColorAccessor(
        mergedKwargs.getColor ?? mergedKwargs.color,
        'color',
        () => [253, 128, 93],
      );
      const trailLength = (mergedKwargs.trailLength as number) ?? existingCfg?.trailLength ?? 180;
      const currentTime =
        typeof kwargs.currentTime === 'number'
          ? kwargs.currentTime
          : (existingCfg?.currentTime ?? 0);

      this.tripsConfigs.set(id, {
        id,
        data,
        pickable: mergedKwargs.pickable !== false,
        opacity: entry.opacity,
        widthMinPixels: (mergedKwargs.widthMinPixels as number) ?? existingCfg?.widthMinPixels ?? 2,
        trailLength,
        currentTime,
        fadeTrail: (mergedKwargs.fadeTrail as boolean) ?? existingCfg?.fadeTrail ?? true,
        jointRounded: (mergedKwargs.jointRounded as boolean) ?? existingCfg?.jointRounded ?? true,
        capRounded: (mergedKwargs.capRounded as boolean) ?? existingCfg?.capRounded ?? true,
        getPath,
        getTimestamps,
        getColor,
      });

      const anim = this.tripsAnimations.get(id);
      if (anim) {
        const maxTs = this.getMaxTimestamp(data, getTimestamps);
        anim.loopLength = Math.max(maxTs + trailLength, trailLength * 2, 1);
        if (typeof kwargs.currentTime === 'number') {
          anim.currentTime = kwargs.currentTime;
        }
        if (typeof kwargs.animationSpeed === 'number') {
          anim.speed = kwargs.animationSpeed;
        } else if (typeof kwargs.speed === 'number') {
          anim.speed = kwargs.speed;
        }
      }
    }

    this.renderLayers();
  }

  private handleSetLayerVisibility(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = (args[0] as string) || (kwargs.id as string);
    const visible = (args[1] as boolean | undefined) ?? (kwargs.visible as boolean);
    if (!id) return;

    const entry =
      this.layerEntries.get(id) ||
      this.basemapEntries.get(id) ||
      this.basemapEntries.get(`basemap-${id}`);
    if (entry) {
      entry.visible = Boolean(visible);
      entry.kwargs = { ...entry.kwargs, visible: entry.visible };
      entry.layer = entry.layer.clone({ visible: entry.visible });
      this.renderLayers();
      return;
    }

    const marker = this.markers.get(id);
    if (marker) {
      marker.visible = Boolean(visible);
      if (!marker.visible && this.activePopupMarkerId === id) {
        this.activePopupMarkerId = null;
        this.ui?.hidePopup();
      }
      this.rebuildMarkersLayer();
      this.renderLayers();
    }
  }

  private handleSetLayerOpacity(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = (args[0] as string) || (kwargs.id as string);
    const opacity = Number((args[1] as number | undefined) ?? kwargs.opacity ?? 1);
    if (!id || !Number.isFinite(opacity)) return;

    const clamped = Math.max(0, Math.min(1, opacity));
    const entry =
      this.layerEntries.get(id) ||
      this.basemapEntries.get(id) ||
      this.basemapEntries.get(`basemap-${id}`);
    if (entry) {
      entry.opacity = clamped;
      entry.kwargs = { ...entry.kwargs, opacity: clamped };
      entry.layer = entry.layer.clone({ opacity: clamped });
      this.renderLayers();
      return;
    }

    const marker = this.markers.get(id);
    if (marker) {
      marker.opacity = clamped;
      this.rebuildMarkersLayer();
      this.renderLayers();
    }
  }

  private handleClearLayers(_args: unknown[], _kwargs: Record<string, unknown>): void {
    for (const id of Array.from(this.tripsAnimations.keys())) {
      this.stopTripsAnimation(id);
    }
    this.tripsConfigs.clear();
    this.layerEntries.clear();
    this.renderLayers();
  }

  // =========================================================================
  // Markers
  // =========================================================================

  private handleAddMarker(args: unknown[], kwargs: Record<string, unknown>): void {
    const lng = Number(args[0] ?? kwargs.lng ?? 0);
    const lat = Number(args[1] ?? kwargs.lat ?? 0);
    const id = (kwargs.id as string) || `marker-${Date.now()}-${this.markers.size}`;
    const color = parseColorToRgba(kwargs.color, [51, 136, 255, 240]);
    const radius = Number(kwargs.radius ?? 8);

    this.markers.set(id, {
      id,
      coordinates: [lng, lat],
      color,
      radius,
      popup: kwargs.popup as string | undefined,
      tooltip: kwargs.tooltip as string | undefined,
      visible: kwargs.visible !== false,
    });
    this.rebuildMarkersLayer();
    this.renderLayers();
  }

  private handleRemoveMarker(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = (args[0] as string) || (kwargs.id as string);
    if (id && this.markers.delete(id)) {
      if (this.activePopupMarkerId === id) {
        this.activePopupMarkerId = null;
        this.ui?.hidePopup();
      }
      this.rebuildMarkersLayer();
      this.renderLayers();
    }
  }

  private handleClearMarkers(_args: unknown[], _kwargs: Record<string, unknown>): void {
    this.markers.clear();
    this.markersLayer = null;
    this.activePopupMarkerId = null;
    this.ui?.hidePopup();
    this.renderLayers();
  }

  // =========================================================================
  // Camera & Navigation Handlers
  // =========================================================================

  private handleSetCenter(args: unknown[], kwargs: Record<string, unknown>): void {
    const lng = Number(args[0] ?? kwargs.lng ?? 0);
    const lat = Number(args[1] ?? kwargs.lat ?? 0);
    this.applyViewState({ longitude: lng, latitude: lat });
  }

  private handleSetZoom(args: unknown[], kwargs: Record<string, unknown>): void {
    const zoom = Number(args[0] ?? kwargs.zoom ?? this.viewState.zoom);
    this.applyViewState({ zoom });
  }

  private handleSetPitch(args: unknown[], kwargs: Record<string, unknown>): void {
    const pitch = Number(args[0] ?? kwargs.pitch ?? 0);
    if (pitch === this.viewState.pitch) return;
    this.applyViewState({ pitch });
  }

  private handleSetBearing(args: unknown[], kwargs: Record<string, unknown>): void {
    const bearing = Number(args[0] ?? kwargs.bearing ?? 0);
    if (bearing === this.viewState.bearing) return;
    this.applyViewState({ bearing });
  }

  private handleSetViewState(_args: unknown[], kwargs: Record<string, unknown>): void {
    const patch: Partial<DeckViewState> = {};
    if (typeof kwargs.longitude === 'number') patch.longitude = kwargs.longitude;
    if (typeof kwargs.latitude === 'number') patch.latitude = kwargs.latitude;
    if (typeof kwargs.zoom === 'number') patch.zoom = kwargs.zoom;
    if (typeof kwargs.pitch === 'number') patch.pitch = kwargs.pitch;
    if (typeof kwargs.bearing === 'number') patch.bearing = kwargs.bearing;
    if (Array.isArray(kwargs.target) && kwargs.target.length === 3) {
      patch.target = kwargs.target as [number, number, number];
    }
    if (Array.isArray(kwargs.position) && kwargs.position.length === 3) {
      patch.position = kwargs.position as [number, number, number];
    }
    if (typeof kwargs.rotationX === 'number') patch.rotationX = kwargs.rotationX;
    if (typeof kwargs.rotationOrbit === 'number') patch.rotationOrbit = kwargs.rotationOrbit;
    if (typeof kwargs.fovy === 'number') patch.fovy = kwargs.fovy;
    if (typeof kwargs.focalDistance === 'number') patch.focalDistance = kwargs.focalDistance;
    const duration = (kwargs.transitionDuration as number) ?? (kwargs.duration as number) ?? 0;
    this.applyViewState(
      patch,
      duration > 0 ? { duration, interpolator: 'fly' } : undefined,
    );
  }

  private handleFlyTo(args: unknown[], kwargs: Record<string, unknown>): void {
    const lng = Number(args[0] ?? kwargs.lng ?? kwargs.longitude ?? this.viewState.longitude);
    const lat = Number(args[1] ?? kwargs.lat ?? kwargs.latitude ?? this.viewState.latitude);
    const duration = (kwargs.duration as number) ?? 2000;
    const patch: Partial<DeckViewState> = { longitude: lng, latitude: lat };
    if (typeof kwargs.zoom === 'number') patch.zoom = kwargs.zoom;
    if (typeof kwargs.pitch === 'number') patch.pitch = kwargs.pitch;
    if (typeof kwargs.bearing === 'number') patch.bearing = kwargs.bearing;
    this.applyViewState(patch, { duration, interpolator: 'fly' });
  }

  private handleEaseTo(_args: unknown[], kwargs: Record<string, unknown>): void {
    const duration = (kwargs.duration as number) ?? 1000;
    const patch: Partial<DeckViewState> = {};
    if (Array.isArray(kwargs.center) && kwargs.center.length >= 2) {
      patch.longitude = Number(kwargs.center[0]);
      patch.latitude = Number(kwargs.center[1]);
    }
    if (typeof kwargs.longitude === 'number') patch.longitude = kwargs.longitude;
    if (typeof kwargs.latitude === 'number') patch.latitude = kwargs.latitude;
    if (typeof kwargs.zoom === 'number') patch.zoom = kwargs.zoom;
    if (typeof kwargs.pitch === 'number') patch.pitch = kwargs.pitch;
    if (typeof kwargs.bearing === 'number') patch.bearing = kwargs.bearing;
    this.applyViewState(patch, { duration, interpolator: 'linear' });
  }

  private handleFitBounds(args: unknown[], kwargs: Record<string, unknown>): void {
    const rawBounds = args[0] as unknown;
    let west: number;
    let south: number;
    let east: number;
    let north: number;

    if (
      Array.isArray(rawBounds) &&
      rawBounds.length === 2 &&
      Array.isArray(rawBounds[0]) &&
      Array.isArray(rawBounds[1])
    ) {
      [west, south] = rawBounds[0] as [number, number];
      [east, north] = rawBounds[1] as [number, number];
    } else if (Array.isArray(rawBounds) && rawBounds.length === 4) {
      [west, south, east, north] = rawBounds as [number, number, number, number];
    } else if (args.length === 4 && args.every((v) => typeof v === 'number')) {
      [west, south, east, north] = args as [number, number, number, number];
    } else {
      return;
    }

    if (
      !Number.isFinite(west) ||
      !Number.isFinite(south) ||
      !Number.isFinite(east) ||
      !Number.isFinite(north)
    ) {
      return;
    }

    const duration = (kwargs.duration as number) ?? 1000;
    const requestedPadding = (kwargs.padding as number) ?? 50;

    // Handle single-point bounds cleanly
    if (Math.abs(east - west) < 1e-7 && Math.abs(north - south) < 1e-7) {
      this.applyViewState(
        { longitude: west, latitude: south, zoom: Math.max(this.viewState.zoom, 12) },
        { duration, interpolator: 'fly' },
      );
      return;
    }

    const { width, height } = this.getContainerSize();
    const maxPad = Math.max(0, Math.floor(Math.min(width, height) / 2) - 10);
    const padding = Math.min(requestedPadding, maxPad);

    try {
      const vp = new WebMercatorViewport({ width, height });
      const { longitude, latitude, zoom } = vp.fitBounds(
        [
          [west, south],
          [east, north],
        ],
        { padding },
      );
      this.applyViewState({ longitude, latitude, zoom }, { duration, interpolator: 'fly' });
    } catch {
      this.applyViewState(
        { longitude: (west + east) / 2, latitude: (south + north) / 2 },
        { duration, interpolator: 'fly' },
      );
    }
  }

  private handleResetView(_args: unknown[], kwargs: Record<string, unknown>): void {
    const duration = (kwargs.duration as number) ?? 600;
    this.applyViewState(
      {
        ...this.initialViewState,
        target: this.initialViewState.target,
        position: this.initialViewState.position,
        rotationX: this.initialViewState.rotationX,
        rotationOrbit: this.initialViewState.rotationOrbit,
        fovy: this.initialViewState.fovy,
        focalDistance: this.initialViewState.focalDistance,
      },
      { duration, interpolator: 'fly' },
    );
  }

  private handleSetView(args: unknown[], kwargs: Record<string, unknown>): void {
    const rawType = (args[0] as string) || (kwargs.viewType as string) || 'map';
    const nextType = this.normalizeViewType(rawType);
    if (nextType === this.viewType) return;
    this.viewType = nextType;
    if (this.map) {
      this.map.setProps({
        views: this.createViewInstance(nextType),
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        viewState: this.buildDeckViewState() as any,
      });
    }
  }

  // =========================================================================
  // Lighting, Background & Tooltip Handlers
  // =========================================================================

  private handleSetLighting(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (kwargs.enabled === false) {
      this.lightingEffect = null;
      this.map?.setProps({ effects: [] });
      return;
    }

    const config = kwargs as DeckLightingConfig;
    const lights: Record<string, AmbientLight | DirectionalLight> = {};

    const ambient = config.ambient;
    lights.ambientLight = new AmbientLight({
      color: ambient?.color ?? [255, 255, 255],
      intensity: ambient?.intensity ?? 1.0,
    });

    const directionals =
      Array.isArray(config.directional) && config.directional.length > 0
        ? config.directional
        : [{ color: [255, 255, 255] as [number, number, number], intensity: 1.5, direction: [-1, -3, -1] as [number, number, number] }];

    directionals.forEach((d, idx) => {
      lights[`directionalLight_${idx}`] = new DirectionalLight({
        color: d.color ?? [255, 255, 255],
        intensity: d.intensity ?? 1.5,
        direction: d.direction ?? [-1, -3, -1],
      });
    });

    this.lightingEffect = new LightingEffect(lights);
    this.map?.setProps({ effects: [this.lightingEffect] });
  }

  private handleSetBackgroundColor(args: unknown[], kwargs: Record<string, unknown>): void {
    const color = (args[0] as string) || (kwargs.color as string) || '#0d1117';
    if (this.mapContainer) {
      this.mapContainer.style.backgroundColor = color;
    }
  }

  private handleSetTooltip(args: unknown[], kwargs: Record<string, unknown>): void {
    if (args.length > 0) {
      this.tooltipConfig = args[0] as boolean | string | DeckTooltipConfig;
    } else if (Object.keys(kwargs).length > 0) {
      this.tooltipConfig = kwargs as DeckTooltipConfig;
    }
    if (!this.tooltipConfig) {
      this.ui?.hideTooltip();
    }
  }

  // =========================================================================
  // Controls & UI Handlers
  // =========================================================================

  private handleAddControl(args: unknown[], kwargs: Record<string, unknown>): void {
    const controlType = (args[0] as string) || (kwargs.type as string);
    if (!controlType) return;
    this.ui?.addControl(controlType, kwargs.position as string | undefined, kwargs);
    this.ui?.updateViewState(this.viewState);
    this.notifyUIOfLayers();
  }

  private handleRemoveControl(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = (args[0] as string) || (kwargs.id as string);
    if (id) {
      this.ui?.removeControl(id);
    }
  }

  private handleAddLayerControl(_args: unknown[], kwargs: Record<string, unknown>): void {
    const position = (kwargs.position as ControlPosition | undefined) ?? 'top-right';
    const collapsed = (kwargs.collapsed as boolean | undefined) ?? true;
    const filterLayers = kwargs.layers as string[] | undefined;
    this.ui?.addLayerControl(position, collapsed, filterLayers);
    this.notifyUIOfLayers();
  }

  private handleRemoveLayerControl(_args: unknown[], _kwargs: Record<string, unknown>): void {
    this.ui?.removeControl('layer-control');
  }

  private handleAddLegend(_args: unknown[], kwargs: Record<string, unknown>): void {
    const id = (kwargs.id as string) || 'legend';
    const title = (kwargs.title as string) || '';
    const items = (kwargs.items as Array<{ label: string; color: string }>) || [];
    this.ui?.addLegend(id, title, items, kwargs.position as string | undefined);
  }

  private handleAddColorbar(_args: unknown[], kwargs: Record<string, unknown>): void {
    const id = (kwargs.id as string) || 'colorbar';
    const colors = (kwargs.colors as string[]) || [];
    const vmin = Number(kwargs.vmin ?? 0);
    const vmax = Number(kwargs.vmax ?? 1);
    const label = (kwargs.label as string) || '';
    this.ui?.addColorbar(id, colors, vmin, vmax, label, kwargs.position as string | undefined);
  }

  // =========================================================================
  // Inspection Helpers (for testing and programmatic access)
  // =========================================================================

  getViewState(): DeckViewState {
    return { ...this.viewState };
  }

  getViewType(): DeckViewType {
    return this.viewType;
  }

  getLayerIds(): string[] {
    return Array.from(this.layerEntries.keys());
  }

  getBasemapIds(): string[] {
    return Array.from(this.basemapEntries.keys());
  }

  // =========================================================================
  // Cleanup
  // =========================================================================

  /**
   * Render zero-copy binary GeoArrow buffers (Points, LineStrings, or Polygons)
   * directly on the GPU via Deck.gl ScatterplotLayer, PathLayer, or SolidPolygonLayer.
   */
  private handleAddGeoArrowLayer(
    _args: unknown[],
    kwargs: Record<string, unknown>,
    buffers?: DataView[],
  ): void {
    const id = (kwargs.id as string) || `geoarrow-${Date.now()}`;
    const payload = unpackGeoArrow(kwargs, buffers);
    const opacity = typeof kwargs.opacity === 'number' ? kwargs.opacity : 0.9;
    const visible = kwargs.visible !== false;

    const layer = createGeoArrowDeckLayer(id, payload, kwargs, {
      onHover: (feature) => {
        if (typeof this.setHoveredFeature === 'function' && this.model) {
          this.setHoveredFeature(feature);
        }
      },
      onClick: (feature) => {
        if (typeof this.setSelectedFeatures === 'function' && this.model) {
          this.setSelectedFeatures([feature]);
        }
        this.sendEvent('click', feature);
      },
    });

    const layerType =
      payload.geometryType === 'LineString'
        ? 'GeoArrowPathLayer'
        : payload.geometryType === 'Polygon'
          ? 'GeoArrowSolidPolygonLayer'
          : 'GeoArrowScatterplotLayer';

    this.layerEntries.set(id, {
      id,
      type: layerType,
      label: (kwargs.name as string) || id,
      kwargs,
      layer,
      visible,
      opacity,
      isBasemap: false,
      dataLoadToken: ++this.nextDataLoadToken,
    });
    this.renderLayers();

    if (kwargs.fitBounds && payload.bounds) {
      this.handleFitBounds([payload.bounds], { padding: 50 });
    }
  }

  /**
   * Load remote GeoParquet via lazy-loaded DuckDB-Wasm into a Deck.gl GeoJsonLayer.
   */
  private handleAddGeoParquetLayer(
    _args: unknown[],
    kwargs: Record<string, unknown>,
  ): void {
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
        if (this.isDestroyed) return;
        this.handleAddGeoJsonLayer([], { ...kwargs, id, data: geojson });
      }),
    );
  }

  /**
   * Execute spatial SQL via DuckDB-Wasm and render the GeoJSON result.
   */
  private handleQuerySql(_args: unknown[], kwargs: Record<string, unknown>): void {
    const id = (kwargs.id as string) || `sql-${Date.now()}`;
    const sql = kwargs.sql as string | undefined;
    if (!sql) return;

    this.runDetached(
      'querySql',
      executeDuckDBSpatialSql(sql).then((geojson) => {
        if (this.isDestroyed) return;
        this.handleAddGeoJsonLayer([], { ...kwargs, id, data: geojson });
      }),
    );
  }

  protected override onSpatialSelection(
    geom: ScreenSelectionGeometry,
    targetLayers?: string[],
  ): void {
    if (!this.map || typeof this.map.pickObjects !== 'function') return;
    const [minX, minY, maxX, maxY] = geom.bbox;
    const width = Math.max(1, Math.round(maxX - minX));
    const height = Math.max(1, Math.round(maxY - minY));
    const picks = this.map.pickObjects({
      x: Math.round(minX),
      y: Math.round(minY),
      width,
      height,
      layerIds: targetLayers && targetLayers.length > 0 ? targetLayers : undefined,
    });
    const viewports =
      typeof this.map.getViewports === 'function' ? this.map.getViewports() : [];
    const primaryViewport = viewports[0];
    const matched: Array<Record<string, unknown>> = [];
    for (const info of picks) {
      if (geom.mode === 'lasso' && geom.polygon.length >= 3) {
        if (info.coordinate && primaryViewport && typeof primaryViewport.project === 'function') {
          const projected = primaryViewport.project(info.coordinate);
          if (!pointInPolygon(projected[0], projected[1], geom.polygon)) continue;
        } else if (!pointInPolygon(info.x, info.y, geom.polygon)) {
          continue;
        }
      }
      if (info.object || (typeof info.index === 'number' && info.index >= 0)) {
        matched.push({
          layer: info.layer?.id,
          index: info.index,
          coordinate: info.coordinate,
          properties:
            info.object && typeof info.object === 'object'
              ? { ...(info.object as Record<string, unknown>) }
              : info.object !== undefined
                ? { value: info.object }
                : {},
        });
      }
    }
    this.setSelectedFeatures(matched);
  }

  destroy(): void {
    this.isDestroyed = true;
    this.removeModelListeners();

    if (this.resizeTimer !== null) {
      clearTimeout(this.resizeTimer);
      this.resizeTimer = null;
    }
    if (this.syncTimer !== null) {
      clearTimeout(this.syncTimer);
      this.syncTimer = null;
    }
    if (this.resizeObserver) {
      this.resizeObserver.disconnect();
      this.resizeObserver = null;
    }

    for (const id of Array.from(this.tripsAnimations.keys())) {
      this.stopTripsAnimation(id);
    }
    this.tripsConfigs.clear();
    this.layerEntries.clear();
    this.basemapEntries.clear();
    this.markers.clear();
    this.markersLayer = null;
    this.activePopupMarkerId = null;

    if (this.map) {
      this.map.finalize();
      this.map = null;
    }

    if (this.ui) {
      this.ui.destroy();
      this.ui = null;
    }

    if (this.canvasHost) {
      this.canvasHost.remove();
      this.canvasHost = null;
    }

    if (this.mapContainer) {
      this.mapContainer.remove();
      this.mapContainer = null;
    }
  }
}
