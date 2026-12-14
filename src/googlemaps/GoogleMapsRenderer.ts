/**
 * Google Maps JavaScript API renderer implementation for anymap-ts.
 *
 * Note: anymap-ts uses [lng, lat] coordinate order across all backends; this
 * renderer converts to Google Maps' { lat, lng } format internally.
 */

import { BaseMapRenderer } from '../core/BaseMapRenderer';
import {
  AnymapLayerControl,
  type LayerControlEntry,
  type LayerSymbolKind,
} from '../core/LayerControl';
import {
  createErrorBanner,
  createLegendPanel,
  normalizeCornerPosition,
} from '../core/overlayUi';
import { pointInPolygon, type ScreenSelectionGeometry } from '../core/selectionControl';
import { escapeHtml, renderSafeHtml } from '../utils/html';
import type { MapWidgetModel } from '../types/anywidget';
import type {
  GoogleDataLayer,
  GoogleImageMapType,
  GoogleInfoWindowInstance,
  GoogleLatLng,
  GoogleLatLngLiteral,
  GoogleMapInstance,
  GoogleMapTypeId,
  GoogleMapsEventListener,
  GoogleMapsNamespace,
  GoogleMarkerInstance,
  GoogleOverlayInstance,
  GoogleOverlayViewInstance,
} from '../types/googlemaps';
import { loadGoogleMaps } from './googleMapsLoader';

interface TrackedLayer {
  id: string;
  kind: 'geojson' | 'tile' | 'shape' | 'image' | 'heatmap';
  visible: boolean;
  opacity: number;
  dataLayer?: GoogleDataLayer;
  tileLayer?: GoogleImageMapType;
  overlay?: GoogleOverlayInstance;
  style?: Record<string, unknown>;
}

const POSITION_STYLES: Record<string, string> = {
  'top-left': 'top:60px;left:10px;',
  'top-right': 'top:60px;right:10px;',
  'bottom-left': 'bottom:32px;left:10px;',
  'bottom-right': 'bottom:26px;right:60px;',
};

function buildHeatmapPalette(): Uint8ClampedArray {
  const paletteCanvas = document.createElement('canvas');
  paletteCanvas.width = 256;
  paletteCanvas.height = 1;
  const pCtx = paletteCanvas.getContext('2d');
  if (!pCtx) return new Uint8ClampedArray(256 * 4);
  const grad = pCtx.createLinearGradient(0, 0, 256, 0);
  grad.addColorStop(0.0, 'rgba(0, 255, 255, 0)');
  grad.addColorStop(0.25, 'rgba(0, 229, 255, 0.75)');
  grad.addColorStop(0.5, 'rgba(34, 197, 94, 0.85)');
  grad.addColorStop(0.75, 'rgba(250, 204, 21, 0.92)');
  grad.addColorStop(1.0, 'rgba(239, 68, 68, 1.0)');
  pCtx.fillStyle = grad;
  pCtx.fillRect(0, 0, 256, 1);
  return pCtx.getImageData(0, 0, 256, 1).data;
}

/**
 * Google Maps JS API renderer extending BaseMapRenderer.
 */
export class GoogleMapsRenderer extends BaseMapRenderer<GoogleMapInstance> {
  private gmaps: GoogleMapsNamespace | null = null;
  private trackedLayers: globalThis.Map<string, TrackedLayer> = new globalThis.Map();
  private markersMap: globalThis.Map<string, GoogleMarkerInstance> = new globalThis.Map();
  private listeners: GoogleMapsEventListener[] = [];
  private activeInfoWindow: GoogleInfoWindowInstance | null = null;
  private trafficLayer: GoogleOverlayInstance | null = null;
  private transitLayer: GoogleOverlayInstance | null = null;
  private bicyclingLayer: GoogleOverlayInstance | null = null;
  private layerControl: AnymapLayerControl | null = null;
  private layerControlEl: HTMLElement | null = null;
  private legendElements: globalThis.Map<string, HTMLElement> = new globalThis.Map();
  private projectionOverlay: GoogleOverlayViewInstance | null = null;
  private pendingHeatmapTokens: globalThis.Map<string, number> = new globalThis.Map();
  private pendingHeatmapState: globalThis.Map<string, { visible?: boolean; opacity?: number }> =
    new globalThis.Map();
  private heatmapTokenSeq = 0;
  private isSyncingFromMap = false;
  private isDestroyed = false;

  constructor(model: MapWidgetModel, el: HTMLElement) {
    super(model, el);
    this.registerMethods();
  }

  async initialize(): Promise<void> {
    this.createMapContainer();
    if (this.mapContainer) {
      this.mapContainer.classList.add('anymap-googlemaps-container');
    }

    const apiKey = String(this.model.get('api_key') || '').trim();
    try {
      this.gmaps = await loadGoogleMaps({ apiKey });
    } catch (err) {
      if (this.isDestroyed) return;
      const msg = err instanceof Error ? err.message : String(err);
      this.renderErrorBanner(msg);
      this.sendEvent('error', { message: msg });
      return;
    }

    if (this.isDestroyed || !this.mapContainer) return;

    this.map = this.createMap();
    if (this.gmaps?.OverlayView) {
      const OverlayBase = this.gmaps.OverlayView;
      class ProjectionHelperOverlay extends OverlayBase {
        override onAdd(): void {}
        override draw(): void {}
        override onRemove(): void {}
      }
      this.projectionOverlay = new ProjectionHelperOverlay();
      this.projectionOverlay.setMap(this.map);
    }
    this.setupMapEvents();
    this.setupModelListeners();
    this.isMapReady = true;

    // Apply initial Google-specific layer toggles if set on traits
    if (this.model.get('traffic_enabled')) {
      this.handleSetTrafficLayer([], { visible: true });
    }
    if (this.model.get('transit_enabled')) {
      this.handleSetTransitLayer([], { visible: true });
    }
    if (this.model.get('bicycling_enabled')) {
      this.handleSetBicyclingLayer([], { visible: true });
    }

    this.processJsCalls();
    this.processPendingCalls();
    await this.flushCallQueue();
    if (this.isDestroyed || !this.map) return;
    this.syncCameraToModel();
    this.sendEvent('load', {});
  }

  protected createMap(): GoogleMapInstance {
    if (!this.gmaps || !this.mapContainer) {
      throw new Error('Google Maps API or container not initialized');
    }
    const center = (this.model.get('center') as [number, number]) || [0, 0];
    const zoom = Number(this.model.get('zoom') ?? 2);
    const mapTypeId = (String(this.model.get('map_type') || 'roadmap') as GoogleMapTypeId);
    const tilt = Number(this.model.get('tilt') ?? 0);
    const heading = Number(this.model.get('heading') ?? 0);
    const mapId = String(this.model.get('map_id') || '').trim();
    const styles = this.model.get('map_styles');

    const mapOptions: Record<string, unknown> = {
      center: { lat: Number(center[1]), lng: Number(center[0]) },
      zoom,
      mapTypeId,
      tilt,
      heading,
    };
    if (mapId) {
      mapOptions.mapId = mapId;
    }
    if (Array.isArray(styles) && styles.length > 0 && !mapId) {
      mapOptions.styles = styles;
    }

    return new this.gmaps.Map(this.mapContainer, mapOptions);
  }

  private renderErrorBanner(message: string): void {
    if (!this.mapContainer) return;
    this.mapContainer.textContent = '';
    const box = createErrorBanner({
      title: 'Google Maps could not be initialized',
      message,
      className: 'anymap-googlemaps-error',
    });
    this.mapContainer.appendChild(box);
  }

  private setupMapEvents(): void {
    if (!this.map) return;

    this.listeners.push(
      this.map.addListener('click', (e) => {
        if (!e.latLng) return;
        const lng = e.latLng.lng();
        const lat = e.latLng.lat();
        this.model.set('clicked', { lng, lat });
        this.sendEvent('click', { lngLat: [lng, lat] });
        this.model.save_changes();
      }),
    );

    this.listeners.push(
      this.map.addListener('idle', () => {
        this.syncCameraToModel(true);
      }),
    );

    this.listeners.push(
      this.map.addListener('zoom_changed', () => {
        if (!this.map) return;
        const zoom = this.map.getZoom();
        if (typeof zoom === 'number') {
          this.sendEvent('zoomend', { zoom });
        }
      }),
    );
  }

  private syncCameraToModel(emitMoveEnd = false): void {
    if (!this.map || this.isDestroyed) return;
    const center = this.map.getCenter();
    const zoom = this.map.getZoom();
    const boundsObj = this.map.getBounds();

    this.isSyncingFromMap = true;
    try {
      if (center) {
        const c: [number, number] = [center.lng(), center.lat()];
        this.model.set('current_center', c);
      }
      if (typeof zoom === 'number') {
        this.model.set('current_zoom', zoom);
      }
      if (emitMoveEnd) {
        const hasMapId = Boolean(String(this.model.get('map_id') || '').trim());
        const tilt = typeof this.map.getTilt === 'function' ? this.map.getTilt() : undefined;
        if (
          typeof tilt === 'number' &&
          Number.isFinite(tilt) &&
          tilt !== Number(this.model.get('tilt') ?? 0) &&
          (tilt > 0 || hasMapId)
        ) {
          this.model.set('tilt', tilt);
        }
        const heading = typeof this.map.getHeading === 'function' ? this.map.getHeading() : undefined;
        if (
          typeof heading === 'number' &&
          Number.isFinite(heading) &&
          heading !== Number(this.model.get('heading') ?? 0) &&
          (heading > 0 || hasMapId)
        ) {
          this.model.set('heading', heading);
        }
      }
      let boundsArr: [number, number, number, number] | undefined;
      if (boundsObj) {
        const sw = boundsObj.getSouthWest();
        const ne = boundsObj.getNorthEast();
        boundsArr = [sw.lng(), sw.lat(), ne.lng(), ne.lat()];
        this.model.set('current_bounds', boundsArr);
        this.model.set('viewport_bounds', boundsArr);
      }
      this.model.save_changes();

      if (emitMoveEnd && center) {
        this.sendEvent('moveend', {
          center: [center.lng(), center.lat()],
          zoom,
          bounds: boundsArr,
        });
      }
    } finally {
      this.isSyncingFromMap = false;
    }
  }

  protected override setupModelListeners(): void {
    super.setupModelListeners();

    const onMapType = (): void => {
      if (!this.map) return;
      const mt = String(this.model.get('map_type') || 'roadmap');
      this.map.setMapTypeId(mt);
    };
    const onTilt = (): void => {
      if (!this.map || this.isSyncingFromMap) return;
      this.map.setTilt(Number(this.model.get('tilt') ?? 0));
    };
    const onHeading = (): void => {
      if (!this.map || this.isSyncingFromMap) return;
      this.map.setHeading(Number(this.model.get('heading') ?? 0));
    };

    this.model.on('change:map_type', onMapType);
    this.model.on('change:tilt', onTilt);
    this.model.on('change:heading', onHeading);
    this.modelListeners.push(
      () => this.model.off('change:map_type', onMapType),
      () => this.model.off('change:tilt', onTilt),
      () => this.model.off('change:heading', onHeading),
    );
  }

  protected onCenterChange(): void {
    if (!this.map || this.isSyncingFromMap) return;
    const center = this.model.get('center') as [number, number];
    if (Array.isArray(center) && center.length >= 2) {
      this.map.setCenter({ lat: Number(center[1]), lng: Number(center[0]) });
    }
  }

  protected onZoomChange(): void {
    if (!this.map || this.isSyncingFromMap) return;
    const zoom = Number(this.model.get('zoom'));
    if (Number.isFinite(zoom)) {
      this.map.setZoom(zoom);
    }
  }

  protected onStyleChange(): void {
    if (!this.map) return;
    const style = this.model.get('style');
    if (typeof style === 'string') {
      const lower = style.toLowerCase();
      if (['roadmap', 'satellite', 'hybrid', 'terrain'].includes(lower)) {
        this.map.setMapTypeId(lower as GoogleMapTypeId);
      }
    }
  }

  private registerMethods(): void {
    this.registerMethod('setCenter', this.handleSetCenter.bind(this));
    this.registerMethod('setZoom', this.handleSetZoom.bind(this));
    this.registerMethod('flyTo', this.handleFlyTo.bind(this));
    this.registerMethod('fitBounds', this.handleFitBounds.bind(this));
    this.registerMethod('setMapType', this.handleSetMapType.bind(this));
    this.registerMethod('setTilt', this.handleSetTilt.bind(this));
    this.registerMethod('setHeading', this.handleSetHeading.bind(this));
    this.registerMethod('setMapStyles', this.handleSetMapStyles.bind(this));

    // Tile layers
    this.registerMethod('addTileLayer', this.handleAddTileLayer.bind(this));
    this.registerMethod('removeTileLayer', this.handleRemoveLayer.bind(this));

    // GeoJSON / Vector layers
    this.registerMethod('addGeoJSON', this.handleAddGeoJSON.bind(this));
    this.registerMethod('removeLayer', this.handleRemoveLayer.bind(this));
    this.registerMethod('setVisibility', this.handleSetVisibility.bind(this));
    this.registerMethod('setOpacity', this.handleSetOpacity.bind(this));

    // Markers & InfoWindow
    this.registerMethod('addMarker', this.handleAddMarker.bind(this));
    this.registerMethod('removeMarker', this.handleRemoveMarker.bind(this));
    this.registerMethod('showPopup', this.handleShowPopup.bind(this));

    // Shapes & Image overlay & Heatmap
    this.registerMethod('addPolyline', this.handleAddPolyline.bind(this));
    this.registerMethod('addPolygon', this.handleAddPolygon.bind(this));
    this.registerMethod('addCircle', this.handleAddCircle.bind(this));
    this.registerMethod('addRectangle', this.handleAddRectangle.bind(this));
    this.registerMethod('addImageOverlay', this.handleAddImageOverlay.bind(this));
    this.registerMethod('addHeatmap', this.handleAddHeatmap.bind(this));

    // Google Maps native layers & Street View
    this.registerMethod('setTrafficLayer', this.handleSetTrafficLayer.bind(this));
    this.registerMethod('setTransitLayer', this.handleSetTransitLayer.bind(this));
    this.registerMethod('setBicyclingLayer', this.handleSetBicyclingLayer.bind(this));
    this.registerMethod('setStreetView', this.handleSetStreetView.bind(this));

    // UI Controls
    this.registerMethod('addLayerControl', this.handleAddLayerControl.bind(this));
    this.registerMethod('removeLayerControl', this.handleRemoveLayerControl.bind(this));
    this.registerMethod('addLegend', this.handleAddLegend.bind(this));
    this.registerMethod('removeLegend', this.handleRemoveLegend.bind(this));
  }

  // -------------------------------------------------------------------------
  // Navigation & View Handlers
  // -------------------------------------------------------------------------

  private handleSetCenter(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const lng = Number(args[0] ?? kwargs.lng ?? 0);
    const lat = Number(args[1] ?? kwargs.lat ?? 0);
    this.map.setCenter({ lat, lng });
  }

  private handleSetZoom(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const zoom = Number(args[0] ?? kwargs.zoom ?? 2);
    this.map.setZoom(zoom);
  }

  private handleFlyTo(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const lng = Number(args[0] ?? kwargs.lng ?? 0);
    const lat = Number(args[1] ?? kwargs.lat ?? 0);
    this.map.panTo({ lat, lng });
    if (kwargs.zoom !== undefined && kwargs.zoom !== null) {
      this.map.setZoom(Number(kwargs.zoom));
    }
    if (kwargs.tilt !== undefined && kwargs.tilt !== null) {
      this.map.setTilt(Number(kwargs.tilt));
    }
    if (kwargs.heading !== undefined && kwargs.heading !== null) {
      this.map.setHeading(Number(kwargs.heading));
    }
  }

  private handleFitBounds(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const bounds = (args[0] || kwargs.bounds) as [number, number, number, number] | undefined;
    if (!Array.isArray(bounds) || bounds.length < 4) return;
    const [west, south, east, north] = bounds.map(Number);
    const padding = kwargs.padding !== undefined ? Number(kwargs.padding) : 50;
    this.map.fitBounds({ south, west, north, east }, padding);
  }

  private handleSetMapType(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const mapType = String(args[0] || kwargs.mapType || 'roadmap') as GoogleMapTypeId;
    this.map.setMapTypeId(mapType);
  }

  private handleSetTilt(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    this.map.setTilt(Number(args[0] ?? kwargs.tilt ?? 0));
  }

  private handleSetHeading(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    this.map.setHeading(Number(args[0] ?? kwargs.heading ?? 0));
  }

  private handleSetMapStyles(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const styles = args[0] ?? kwargs.styles ?? null;
    this.map.setOptions({ styles });
  }

  // -------------------------------------------------------------------------
  // Tile Layers
  // -------------------------------------------------------------------------

  private handleAddTileLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map || !this.gmaps) return;
    const urlTemplate = String(args[0] || kwargs.url || '');
    const id = String(kwargs.name || kwargs.id || `tile-${Date.now()}`);
    const opacity = kwargs.opacity !== undefined ? Number(kwargs.opacity) : 1.0;
    if (!urlTemplate) return;

    this.handleRemoveLayer([id], {});

    const gmaps = this.gmaps;
    const imageMapType = new gmaps.ImageMapType({
      getTileUrl: (coord: { x: number; y: number }, zoom: number) => {
        const tilesPerGlobe = 1 << zoom;
        if (coord.y < 0 || coord.y >= tilesPerGlobe) return null;
        const x = ((coord.x % tilesPerGlobe) + tilesPerGlobe) % tilesPerGlobe;
        return urlTemplate
          .replace(/\{z\}/gi, String(zoom))
          .replace(/\{x\}/gi, String(x))
          .replace(/\{y\}/gi, String(coord.y))
          .replace(/\{s\}/gi, 'a');
      },
      tileSize: new gmaps.Size(256, 256),
      maxZoom: Number(kwargs.maxZoom ?? 20),
      minZoom: Number(kwargs.minZoom ?? 0),
      opacity,
      name: id,
    });

    this.map.overlayMapTypes.push(imageMapType);
    this.trackedLayers.set(id, {
      id,
      kind: 'tile',
      visible: true,
      opacity,
      tileLayer: imageMapType,
    });
    this.refreshLayerControl();
  }

  // -------------------------------------------------------------------------
  // GeoJSON Layer
  // -------------------------------------------------------------------------

  private handleAddGeoJSON(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map || !this.gmaps) return;
    const data = kwargs.data as Record<string, unknown> | undefined;
    const id = String(kwargs.name || kwargs.id || `geojson-${Date.now()}`);
    if (!data) return;

    this.handleRemoveLayer([id], {});

    const dataLayer = new this.gmaps.Data({ map: this.map });
    dataLayer.addGeoJson(data);

    const style = (kwargs.style as Record<string, unknown>) || {};
    const fillOpacity =
      typeof style.fillOpacity === 'number'
        ? style.fillOpacity
        : typeof style.opacity === 'number'
          ? style.opacity
          : 0.5;
    const strokeOpacity = typeof style.strokeOpacity === 'number' ? style.strokeOpacity : 0.9;

    const pointOpacity = typeof style.opacity === 'number' ? style.opacity : undefined;

    dataLayer.setStyle({
      fillColor: typeof style.fillColor === 'string' ? style.fillColor : '#3388ff',
      fillOpacity,
      ...(pointOpacity !== undefined ? { opacity: pointOpacity } : {}),
      strokeColor: typeof style.strokeColor === 'string' ? style.strokeColor : '#1d4ed8',
      strokeOpacity,
      strokeWeight: typeof style.strokeWeight === 'number' ? style.strokeWeight : 2,
      visible: true,
    });

    const popupProps = kwargs.popupProperties as string[] | boolean | undefined;
    if (popupProps !== false) {
      dataLayer.addListener('click', (e) => {
        if (!e.latLng || !this.map) return;
        const rows: string[] = [];
        const allowed = Array.isArray(popupProps) ? new Set(popupProps) : null;
        e.feature.forEachProperty((val, key) => {
          if (allowed && !allowed.has(key)) return;
          rows.push(`<strong>${escapeHtml(key)}:</strong> ${escapeHtml(String(val ?? ''))}`);
        });
        if (rows.length > 0) {
          this.openInfoWindow(
            { lat: e.latLng.lat(), lng: e.latLng.lng() },
            rows.join('<br>'),
            true,
          );
        }
      });
    }

    dataLayer.addListener('mouseover', (e) => {
      const props: Record<string, unknown> = {};
      e.feature.forEachProperty((val, key) => {
        props[key] = val;
      });
      this.setHoveredFeature({ layer: id, id: e.feature.getId(), properties: props });
    });

    dataLayer.addListener('mouseout', () => {
      this.setHoveredFeature(null);
    });

    this.trackedLayers.set(id, {
      id,
      kind: 'geojson',
      visible: true,
      opacity: fillOpacity,
      dataLayer,
      style,
    });

    if (kwargs.fitBounds && Array.isArray(kwargs.bounds) && kwargs.bounds.length === 4) {
      this.handleFitBounds([kwargs.bounds], {});
    }
    this.refreshLayerControl();
  }

  // -------------------------------------------------------------------------
  // Markers & Popups (XSS-safe)
  // -------------------------------------------------------------------------

  private openInfoWindow(
    position: GoogleLatLngLiteral,
    content: string,
    alreadySafeHtml: boolean,
    anchor?: GoogleMarkerInstance,
  ): void {
    if (!this.map || !this.gmaps) return;
    if (this.activeInfoWindow) {
      this.activeInfoWindow.close();
    }
    const iw = new this.gmaps.InfoWindow();
    const container = document.createElement('div');
    container.style.cssText = 'font-size:13px;color:#0f172a;max-width:280px;';
    if (alreadySafeHtml) {
      container.innerHTML = renderSafeHtml(content, true);
    } else {
      container.textContent = content;
    }
    iw.setContent(container);
    if (anchor) {
      iw.open({ map: this.map, anchor });
    } else {
      iw.setPosition(position);
      iw.open({ map: this.map });
    }
    this.activeInfoWindow = iw;
  }

  private handleAddMarker(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map || !this.gmaps) return;
    const lng = Number(args[0] ?? kwargs.lng ?? 0);
    const lat = Number(args[1] ?? kwargs.lat ?? 0);
    const id = String(kwargs.id || `marker-${Date.now()}-${this.markersMap.size}`);

    this.handleRemoveMarker([id], {});

    const markerOpts: Record<string, unknown> = {
      position: { lat, lng },
      map: this.map,
      draggable: Boolean(kwargs.draggable),
    };
    if (typeof kwargs.title === 'string' && kwargs.title) {
      markerOpts.title = kwargs.title;
    } else if (typeof kwargs.tooltip === 'string' && kwargs.tooltip) {
      markerOpts.title = kwargs.tooltip;
    }
    if (typeof kwargs.label === 'string' && kwargs.label) {
      markerOpts.label = kwargs.label;
    }

    const marker = new this.gmaps.Marker(markerOpts);
    const popup = kwargs.popup as string | undefined;
    const allowHtml = Boolean(kwargs.allowHtml);
    if (popup) {
      marker.addListener('click', () => {
        this.openInfoWindow({ lat, lng }, popup, allowHtml, marker);
      });
    }

    this.markersMap.set(id, marker);
  }

  private handleRemoveMarker(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(args[0] || kwargs.id || '');
    const marker = this.markersMap.get(id);
    if (marker) {
      marker.setMap(null);
      this.markersMap.delete(id);
    }
  }

  private handleShowPopup(args: unknown[], kwargs: Record<string, unknown>): void {
    const lng = Number(args[0] ?? kwargs.lng ?? 0);
    const lat = Number(args[1] ?? kwargs.lat ?? 0);
    const content = String(args[2] ?? kwargs.content ?? '');
    const allowHtml = Boolean(kwargs.allowHtml);
    if (!content) return;
    this.openInfoWindow({ lat, lng }, content, allowHtml);
  }

  // -------------------------------------------------------------------------
  // Shapes, GroundOverlay, Heatmap
  // -------------------------------------------------------------------------

  private handleAddPolyline(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map || !this.gmaps) return;
    const coords = (kwargs.coordinates as Array<[number, number]>) || [];
    const id = String(kwargs.name || kwargs.id || `polyline-${Date.now()}`);
    this.handleRemoveLayer([id], {});

    const path = coords.map(([lng, lat]) => ({ lat: Number(lat), lng: Number(lng) }));
    const opacity = kwargs.opacity !== undefined ? Number(kwargs.opacity) : 0.9;
    const overlay = new this.gmaps.Polyline({
      path,
      map: this.map,
      strokeColor: String(kwargs.color || '#2563eb'),
      strokeOpacity: opacity,
      strokeWeight: Number(kwargs.weight ?? 3),
    });
    this.trackedLayers.set(id, { id, kind: 'shape', visible: true, opacity, overlay });
    this.refreshLayerControl();
  }

  private handleAddPolygon(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map || !this.gmaps) return;
    const coords = (kwargs.coordinates as Array<[number, number]>) || [];
    const id = String(kwargs.name || kwargs.id || `polygon-${Date.now()}`);
    this.handleRemoveLayer([id], {});

    const paths = coords.map(([lng, lat]) => ({ lat: Number(lat), lng: Number(lng) }));
    const fillOpacity = kwargs.fillOpacity !== undefined ? Number(kwargs.fillOpacity) : 0.35;
    const overlay = new this.gmaps.Polygon({
      paths,
      map: this.map,
      strokeColor: String(kwargs.color || '#2563eb'),
      strokeOpacity: Number(kwargs.opacity ?? 0.9),
      strokeWeight: Number(kwargs.weight ?? 2),
      fillColor: String(kwargs.fillColor || kwargs.color || '#3b82f6'),
      fillOpacity,
    });
    this.trackedLayers.set(id, {
      id,
      kind: 'shape',
      visible: true,
      opacity: fillOpacity,
      overlay,
    });
    this.refreshLayerControl();
  }

  private handleAddCircle(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map || !this.gmaps) return;
    const lng = Number(kwargs.lng ?? 0);
    const lat = Number(kwargs.lat ?? 0);
    const radius = Number(kwargs.radius ?? 1000);
    const id = String(kwargs.name || kwargs.id || `circle-${Date.now()}`);
    this.handleRemoveLayer([id], {});

    const fillOpacity = kwargs.fillOpacity !== undefined ? Number(kwargs.fillOpacity) : 0.35;
    const overlay = new this.gmaps.Circle({
      center: { lat, lng },
      radius,
      map: this.map,
      strokeColor: String(kwargs.color || '#2563eb'),
      strokeOpacity: Number(kwargs.opacity ?? 0.9),
      strokeWeight: Number(kwargs.weight ?? 2),
      fillColor: String(kwargs.fillColor || kwargs.color || '#3b82f6'),
      fillOpacity,
    });
    this.trackedLayers.set(id, {
      id,
      kind: 'shape',
      visible: true,
      opacity: fillOpacity,
      overlay,
    });
    this.refreshLayerControl();
  }

  private handleAddRectangle(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map || !this.gmaps) return;
    const bounds = kwargs.bounds as [number, number, number, number] | undefined;
    if (!Array.isArray(bounds) || bounds.length !== 4) return;
    const [west, south, east, north] = bounds.map(Number);
    const id = String(kwargs.name || kwargs.id || `rectangle-${Date.now()}`);
    this.handleRemoveLayer([id], {});

    const fillOpacity = kwargs.fillOpacity !== undefined ? Number(kwargs.fillOpacity) : 0.3;
    const overlay = new this.gmaps.Rectangle({
      bounds: { north, south, east, west },
      map: this.map,
      strokeColor: String(kwargs.color || '#2563eb'),
      strokeOpacity: Number(kwargs.opacity ?? 0.9),
      strokeWeight: Number(kwargs.weight ?? 2),
      fillColor: String(kwargs.fillColor || kwargs.color || '#3b82f6'),
      fillOpacity,
    });
    this.trackedLayers.set(id, {
      id,
      kind: 'shape',
      visible: true,
      opacity: fillOpacity,
      overlay,
    });
    this.refreshLayerControl();
  }

  private handleAddImageOverlay(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map || !this.gmaps) return;
    const url = String(kwargs.url || '');
    const bounds = kwargs.bounds as [number, number, number, number] | undefined;
    if (!url || !Array.isArray(bounds) || bounds.length !== 4) return;
    const [west, south, east, north] = bounds.map(Number);
    const id = String(kwargs.name || kwargs.id || `image-${Date.now()}`);
    const opacity = kwargs.opacity !== undefined ? Number(kwargs.opacity) : 0.85;
    this.handleRemoveLayer([id], {});

    const overlay = new this.gmaps.GroundOverlay(
      url,
      { north, south, east, west },
      { opacity },
    );
    overlay.setMap(this.map);
    this.trackedLayers.set(id, { id, kind: 'image', visible: true, opacity, overlay });
    this.refreshLayerControl();
  }

  private handleAddHeatmap(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map || !this.gmaps) return;
    const points = (kwargs.data as Array<[number, number, number?]>) || [];
    const id = String(kwargs.name || kwargs.id || `heatmap-${Date.now()}`);
    this.handleRemoveLayer([id], {});

    const token = ++this.heatmapTokenSeq;
    this.pendingHeatmapTokens.set(id, token);
    this.pendingHeatmapState.delete(id);

    const initialOpacity = kwargs.opacity !== undefined ? Number(kwargs.opacity) : 0.7;
    const baseRadius = Math.max(4, Number(kwargs.radius ?? 20));
    const dissipating = kwargs.dissipating !== false;
    const maxIntensity =
      kwargs.maxIntensity !== undefined && kwargs.maxIntensity !== null
        ? Number(kwargs.maxIntensity)
        : undefined;

    const isStale = (): boolean =>
      this.isDestroyed || !this.map || !this.gmaps || this.pendingHeatmapTokens.get(id) !== token;

    const finalizeOverlay = (overlay: GoogleOverlayInstance): void => {
      if (isStale()) {
        overlay.setMap(null);
        return;
      }
      const pending = this.pendingHeatmapState.get(id);
      this.pendingHeatmapTokens.delete(id);
      this.pendingHeatmapState.delete(id);

      const finalOpacity = pending?.opacity !== undefined ? pending.opacity : initialOpacity;
      const finalVisible = pending?.visible !== undefined ? pending.visible : true;
      if (pending?.opacity !== undefined) {
        if (typeof overlay.setOpacity === 'function') {
          overlay.setOpacity(finalOpacity);
        } else if (typeof overlay.setOptions === 'function') {
          overlay.setOptions({ opacity: finalOpacity });
        }
      }
      if (!finalVisible) {
        overlay.setMap(null);
      }
      this.trackedLayers.set(id, {
        id,
        kind: 'heatmap',
        visible: finalVisible,
        opacity: finalOpacity,
        overlay,
      });
      this.refreshLayerControl();
    };

    const createCanvasFallback = (): void => {
      if (isStale() || !this.gmaps || !this.map) return;
      const gmaps = this.gmaps;
      const mapRef = this.map;
      const OverlayBase = gmaps.OverlayView;
      if (!OverlayBase) {
        this.pendingHeatmapTokens.delete(id);
        this.pendingHeatmapState.delete(id);
        return;
      }

      const parsedPoints: Array<{ latLng: GoogleLatLng; weight: number }> = [];
      let maxObserved = 1e-6;
      for (const pt of points) {
        const rawWeight = pt.length >= 3 && pt[2] !== undefined ? Number(pt[2]) : 1.0;
        if (!Number.isFinite(rawWeight) || rawWeight <= 0) continue;
        const weight = Math.max(0.05, rawWeight);
        parsedPoints.push({
          latLng: new gmaps.LatLng(Number(pt[1]), Number(pt[0])),
          weight,
        });
        if (weight > maxObserved) maxObserved = weight;
      }
      const maxWeight = maxIntensity && maxIntensity > 0 ? maxIntensity : maxObserved;

      let currentOpacity = initialOpacity;
      const palette = buildHeatmapPalette();

      class CanvasHeatmapOverlay extends OverlayBase {
        private canvas: HTMLCanvasElement | null = null;
        private shadowCanvas: HTMLCanvasElement | null = null;
        private brushCanvas: HTMLCanvasElement | null = null;
        private brushRadius = 0;

        private getBrush(r: number): HTMLCanvasElement {
          const rounded = Math.max(2, Math.round(r));
          if (this.brushCanvas && this.brushRadius === rounded) {
            return this.brushCanvas;
          }
          const size = rounded * 2;
          const brush = document.createElement('canvas');
          brush.width = size;
          brush.height = size;
          const bCtx = brush.getContext('2d');
          if (bCtx) {
            const grad = bCtx.createRadialGradient(rounded, rounded, 0, rounded, rounded, rounded);
            grad.addColorStop(0, 'rgba(0,0,0,1)');
            grad.addColorStop(1, 'rgba(0,0,0,0)');
            bCtx.fillStyle = grad;
            bCtx.fillRect(0, 0, size, size);
          }
          this.brushCanvas = brush;
          this.brushRadius = rounded;
          return brush;
        }

        override onAdd(): void {
          const panes = this.getPanes();
          if (!panes) return;
          const canvas = document.createElement('canvas');
          canvas.style.position = 'absolute';
          canvas.style.pointerEvents = 'none';
          canvas.style.opacity = String(currentOpacity);
          this.canvas = canvas;
          this.shadowCanvas = document.createElement('canvas');
          panes.overlayLayer.appendChild(canvas);
        }

        override draw(): void {
          if (!this.canvas || !this.shadowCanvas) return;
          const projection = this.getProjection();
          const bounds = mapRef.getBounds();
          if (!projection || !bounds) return;

          const sw = projection.fromLatLngToDivPixel(bounds.getSouthWest());
          const ne = projection.fromLatLngToDivPixel(bounds.getNorthEast());
          if (!sw || !ne) return;

          const zoom = mapRef.getZoom() ?? 0;
          const drawRadius = dissipating
            ? baseRadius
            : Math.max(2, baseRadius * Math.pow(2, zoom));

          // Keep the canvas buffer bounded to viewport + padding while allowing
          // non-dissipating gradients to exceed the brush bitmap limit.
          const pad = Math.min(512, Math.ceil(drawRadius));
          const left = Math.min(sw.x, ne.x) - pad;
          const top = Math.min(sw.y, ne.y) - pad;
          const width = Math.max(1, Math.ceil(Math.abs(ne.x - sw.x) + pad * 2));
          const height = Math.max(1, Math.ceil(Math.abs(sw.y - ne.y) + pad * 2));

          this.canvas.style.left = `${left}px`;
          this.canvas.style.top = `${top}px`;
          this.canvas.style.width = `${width}px`;
          this.canvas.style.height = `${height}px`;
          if (this.canvas.width !== width || this.canvas.height !== height) {
            this.canvas.width = width;
            this.canvas.height = height;
          }
          if (this.shadowCanvas.width !== width || this.shadowCanvas.height !== height) {
            this.shadowCanvas.width = width;
            this.shadowCanvas.height = height;
          }

          const ctx = this.canvas.getContext('2d');
          const sCtx = this.shadowCanvas.getContext('2d');
          if (!ctx || !sCtx) return;
          ctx.clearRect(0, 0, width, height);
          if (parsedPoints.length === 0) return;

          sCtx.clearRect(0, 0, width, height);
          const useBrush = drawRadius <= 512;
          const brush = useBrush ? this.getBrush(drawRadius) : null;
          const r = useBrush ? this.brushRadius : drawRadius;
          const diameter = r * 2;

          for (const pt of parsedPoints) {
            const px = projection.fromLatLngToDivPixel(pt.latLng);
            if (!px) continue;
            const x = px.x - left;
            const y = px.y - top;
            if (x < -r || x > width + r || y < -r || y > height + r) continue;
            const alpha = Math.min(1, Math.max(0.08, pt.weight / maxWeight));
            if (brush) {
              sCtx.globalAlpha = alpha;
              sCtx.drawImage(brush, x - r, y - r, diameter, diameter);
            } else {
              const grad = sCtx.createRadialGradient(x, y, 0, x, y, drawRadius);
              grad.addColorStop(0, `rgba(0,0,0,${alpha})`);
              grad.addColorStop(1, 'rgba(0,0,0,0)');
              sCtx.globalAlpha = 1;
              sCtx.fillStyle = grad;
              const bx = Math.max(0, Math.floor(x - drawRadius));
              const by = Math.max(0, Math.floor(y - drawRadius));
              const bw = Math.min(width, Math.ceil(x + drawRadius)) - bx;
              const bh = Math.min(height, Math.ceil(y + drawRadius)) - by;
              if (bw > 0 && bh > 0) {
                sCtx.fillRect(bx, by, bw, bh);
              }
            }
          }
          sCtx.globalAlpha = 1;

          const img = sCtx.getImageData(0, 0, width, height);
          const data = img.data;
          for (let i = 0; i < data.length; i += 4) {
            const a = data[i + 3];
            if (a === 0) continue;
            const idx = a * 4;
            data[i] = palette[idx];
            data[i + 1] = palette[idx + 1];
            data[i + 2] = palette[idx + 2];
            data[i + 3] = Math.min(255, Math.round((a / 255) * palette[idx + 3]));
          }
          ctx.putImageData(img, 0, 0);
        }

        override onRemove(): void {
          if (this.canvas) {
            this.canvas.remove();
            this.canvas = null;
          }
          this.shadowCanvas = null;
          this.brushCanvas = null;
        }

        override setOptions(opts: Record<string, unknown>): void {
          if (opts.opacity !== undefined) {
            currentOpacity = Number(opts.opacity);
            if (this.canvas) {
              this.canvas.style.opacity = String(currentOpacity);
            }
          }
        }
      }

      const overlay = new CanvasHeatmapOverlay();
      overlay.setMap(mapRef);
      finalizeOverlay(overlay);
    };

    const createHeatmap = (
      HeatmapCtor: new (options: Record<string, unknown>) => GoogleOverlayInstance,
    ): void => {
      if (isStale() || !this.gmaps || !this.map) return;
      const gmaps = this.gmaps;
      const data = points.map((pt) => {
        const loc = new gmaps.LatLng(Number(pt[1]), Number(pt[0]));
        return pt.length >= 3 && pt[2] !== undefined
          ? { location: loc, weight: Number(pt[2]) }
          : loc;
      });

      try {
        const overlay = new HeatmapCtor({
          data,
          map: this.map,
          radius: baseRadius,
          opacity: initialOpacity,
          dissipating,
          ...(maxIntensity !== undefined ? { maxIntensity } : {}),
        });
        finalizeOverlay(overlay);
      } catch {
        // Google Maps JS API v3.65+ removed visualization.HeatmapLayer; fall back to Canvas OverlayView.
        createCanvasFallback();
      }
    };

    const existingCtor = this.gmaps.visualization?.HeatmapLayer;
    if (existingCtor) {
      createHeatmap(existingCtor);
      return;
    }

    if (typeof this.gmaps.importLibrary === 'function') {
      const importLib = this.gmaps.importLibrary.bind(this.gmaps);
      this.runDetached(
        'addHeatmap',
        importLib('visualization')
          .then((viz) => {
            if (isStale()) return;
            const Ctor = viz.HeatmapLayer as
              | (new (options: Record<string, unknown>) => GoogleOverlayInstance)
              | undefined;
            if (Ctor) {
              createHeatmap(Ctor);
            } else {
              createCanvasFallback();
            }
          })
          .catch(() => {
            if (isStale()) return;
            createCanvasFallback();
          }),
      );
      return;
    }

    createCanvasFallback();
  }

  // -------------------------------------------------------------------------
  // Google Native Layers & Street View
  // -------------------------------------------------------------------------

  private handleSetTrafficLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map || !this.gmaps) return;
    const visible = Boolean(args[0] ?? kwargs.visible ?? true);
    if (!this.trafficLayer && visible) {
      this.trafficLayer = new this.gmaps.TrafficLayer();
    }
    this.trafficLayer?.setMap(visible ? this.map : null);
  }

  private handleSetTransitLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map || !this.gmaps) return;
    const visible = Boolean(args[0] ?? kwargs.visible ?? true);
    if (!this.transitLayer && visible) {
      this.transitLayer = new this.gmaps.TransitLayer();
    }
    this.transitLayer?.setMap(visible ? this.map : null);
  }

  private handleSetBicyclingLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map || !this.gmaps) return;
    const visible = Boolean(args[0] ?? kwargs.visible ?? true);
    if (!this.bicyclingLayer && visible) {
      this.bicyclingLayer = new this.gmaps.BicyclingLayer();
    }
    this.bicyclingLayer?.setMap(visible ? this.map : null);
  }

  private handleSetStreetView(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const sv = this.map.getStreetView();
    const visible = kwargs.visible !== false;
    if (visible && kwargs.lng !== undefined && kwargs.lat !== undefined) {
      sv.setPosition({ lat: Number(kwargs.lat), lng: Number(kwargs.lng) });
      sv.setPov({
        heading: Number(kwargs.heading ?? 0),
        pitch: Number(kwargs.pitch ?? 0),
      });
    }
    sv.setVisible(visible);
  }

  // -------------------------------------------------------------------------
  // Layer Visibility, Opacity & Removal
  // -------------------------------------------------------------------------

  private removeTileFromOverlayArray(tileLayer: GoogleImageMapType): void {
    if (!this.map) return;
    const arr = this.map.overlayMapTypes;
    for (let i = arr.getLength() - 1; i >= 0; i--) {
      if (arr.getAt(i) === tileLayer) {
        arr.removeAt(i);
      }
    }
  }

  private handleRemoveLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(args[0] || kwargs.id || kwargs.name || '');
    // Invalidate any in-flight async heatmap import for this layer ID.
    this.pendingHeatmapTokens.delete(id);
    this.pendingHeatmapState.delete(id);
    const entry = this.trackedLayers.get(id);
    if (!entry) return;
    if (entry.dataLayer) entry.dataLayer.setMap(null);
    if (entry.overlay) entry.overlay.setMap(null);
    if (entry.tileLayer) this.removeTileFromOverlayArray(entry.tileLayer);
    this.trackedLayers.delete(id);
    this.refreshLayerControl();
  }

  private handleSetVisibility(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const id = String(args[0] || kwargs.id || kwargs.name || '');
    const visible = Boolean(args[1] ?? kwargs.visible ?? true);
    const entry = this.trackedLayers.get(id);
    if (!entry) {
      if (this.pendingHeatmapTokens.has(id)) {
        const prev = this.pendingHeatmapState.get(id) || {};
        this.pendingHeatmapState.set(id, { ...prev, visible });
        return;
      }
      const marker = this.markersMap.get(id);
      if (marker) {
        marker.setMap(visible ? this.map : null);
      }
      return;
    }
    entry.visible = visible;
    if (entry.dataLayer) {
      entry.dataLayer.setMap(visible ? this.map : null);
    } else if (entry.overlay) {
      entry.overlay.setMap(visible ? this.map : null);
    } else if (entry.tileLayer) {
      this.removeTileFromOverlayArray(entry.tileLayer);
      if (visible) {
        this.map.overlayMapTypes.push(entry.tileLayer);
      }
    }
    this.refreshLayerControl();
  }

  private handleSetOpacity(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(args[0] || kwargs.id || kwargs.name || '');
    const opacity = Math.max(0, Math.min(1, Number(args[1] ?? kwargs.opacity ?? 1)));
    const entry = this.trackedLayers.get(id);
    if (!entry) {
      if (this.pendingHeatmapTokens.has(id)) {
        const prev = this.pendingHeatmapState.get(id) || {};
        this.pendingHeatmapState.set(id, { ...prev, opacity });
        return;
      }
      const marker = this.markersMap.get(id);
      if (marker) {
        marker.setOpacity?.(opacity);
      }
      return;
    }
    entry.opacity = opacity;
    if (entry.dataLayer) {
      const style = entry.style || {};
      entry.dataLayer.setStyle({
        fillColor: typeof style.fillColor === 'string' ? style.fillColor : '#3388ff',
        fillOpacity: opacity,
        opacity,
        strokeColor: typeof style.strokeColor === 'string' ? style.strokeColor : '#1d4ed8',
        strokeOpacity: opacity,
        strokeWeight: typeof style.strokeWeight === 'number' ? style.strokeWeight : 2,
      });
    } else if (entry.tileLayer && typeof entry.tileLayer.setOpacity === 'function') {
      entry.tileLayer.setOpacity(opacity);
    } else if (entry.overlay) {
      if (typeof entry.overlay.setOpacity === 'function') {
        entry.overlay.setOpacity(opacity);
      } else if (typeof entry.overlay.setOptions === 'function') {
        entry.overlay.setOptions({ opacity, fillOpacity: opacity, strokeOpacity: opacity });
      }
    }
    this.refreshLayerControl();
  }

  // -------------------------------------------------------------------------
  // UI Controls (Layer Control & Legend)
  // -------------------------------------------------------------------------

  private handleAddLayerControl(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.mapContainer) return;
    this.handleRemoveLayerControl([], {});
    const pos = normalizeCornerPosition(kwargs.position, 'top-right');
    const collapsed = kwargs.collapsed !== undefined ? Boolean(kwargs.collapsed) : false;

    const lc = new AnymapLayerControl({
      title: 'Layers',
      position: pos,
      collapsed,
      theme: 'light',
      positioned: true,
      className: 'anymap-googlemaps-layer-control',
      emptyText: 'No overlay layers',
      filterLayers: Array.isArray(kwargs.layers) ? (kwargs.layers as string[]) : undefined,
      onToggle: (id, visible) => {
        this.handleSetVisibility([id, visible], {});
      },
      onOpacityChange: (id, opacity) => {
        this.handleSetOpacity([id, opacity], {});
      },
      onRemove: (id) => {
        this.handleRemoveLayer([id], {});
      },
    });
    this.layerControl = lc;
    this.layerControlEl = lc.getElement();
    this.mapContainer.appendChild(this.layerControlEl);
    this.refreshLayerControl();
  }

  private googleLayerMeta(kind: TrackedLayer['kind']): { symbol: LayerSymbolKind; badge: string } {
    switch (kind) {
      case 'geojson':
        return { symbol: 'vector', badge: 'GeoJSON' };
      case 'tile':
        return { symbol: 'raster', badge: 'Tile' };
      case 'image':
        return { symbol: 'raster', badge: 'Image' };
      case 'heatmap':
        return { symbol: 'heatmap', badge: 'Heatmap' };
      default:
        return { symbol: 'polygon', badge: 'Shape' };
    }
  }

  private refreshLayerControl(): void {
    if (!this.layerControl) return;
    const entries: LayerControlEntry[] = Array.from(this.trackedLayers.entries()).map(
      ([id, entry]) => {
        const meta = this.googleLayerMeta(entry.kind);
        const color =
          typeof entry.style?.fillColor === 'string'
            ? entry.style.fillColor
            : typeof entry.style?.strokeColor === 'string'
              ? entry.style.strokeColor
              : undefined;
        return {
          id,
          label: id,
          visible: entry.visible,
          opacity: entry.opacity,
          hasOpacity: true,
          badge: meta.badge,
          symbol: meta.symbol,
          color,
          group: 'layer',
          removable: true,
        };
      },
    );
    this.layerControl.update(entries);
  }

  private handleRemoveLayerControl(_args: unknown[], _kwargs: Record<string, unknown>): void {
    if (this.layerControl) {
      this.layerControl.destroy();
      this.layerControl = null;
      this.layerControlEl = null;
    } else if (this.layerControlEl) {
      this.layerControlEl.remove();
      this.layerControlEl = null;
    }
  }

  private handleAddLegend(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.mapContainer) return;
    const id = String(kwargs.id || 'legend');
    this.handleRemoveLegend([], { id });

    const pos = normalizeCornerPosition(kwargs.position, 'bottom-right');
    const titleText = String(kwargs.title || 'Legend');
    const items = (kwargs.items as Array<{ label: string; color: string }>) || [];

    const el = createLegendPanel({
      title: titleText,
      items,
      className: 'anymap-legend anymap-googlemaps-legend',
      styleText: POSITION_STYLES[pos],
      titleClassName: 'anymap-googlemaps-legend-title',
      rowClassName: 'anymap-googlemaps-legend-item',
      swatchClassName: 'anymap-googlemaps-legend-swatch',
      defaultColor: '#3388ff',
    });

    this.mapContainer.appendChild(el);
    this.legendElements.set(id, el);
  }

  private handleRemoveLegend(_args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(kwargs.id || 'legend');
    const el = this.legendElements.get(id);
    if (el) {
      el.remove();
      this.legendElements.delete(id);
    }
  }

  // -------------------------------------------------------------------------
  // Spatial Box/Lasso Selection
  // -------------------------------------------------------------------------

  protected override onSpatialSelection(
    geom: ScreenSelectionGeometry,
    targetLayers?: string[],
  ): void {
    if (!this.map || !this.mapContainer) return;
    const bounds = this.map.getBounds();
    if (!bounds) return;

    const rect = this.mapContainer.getBoundingClientRect();
    const w = Math.max(1, rect.width);
    const h = Math.max(1, rect.height);
    const sw = bounds.getSouthWest();
    const ne = bounds.getNorthEast();
    const minLng = sw.lng();
    const maxLng = ne.lng();
    const minLat = sw.lat();
    const maxLat = ne.lat();

    const projection = this.projectionOverlay?.getProjection() ?? null;
    const mercatorY = (lat: number): number => {
      const clamped = Math.max(-85.05112878, Math.min(85.05112878, lat));
      const rad = (clamped * Math.PI) / 180;
      return Math.log(Math.tan(Math.PI / 4 + rad / 2));
    };
    const minMercY = mercatorY(minLat);
    const maxMercY = mercatorY(maxLat);

    const toPixel = (ll: GoogleLatLng): [number, number] => {
      if (projection && typeof projection.fromLatLngToContainerPixel === 'function') {
        const pt = projection.fromLatLngToContainerPixel(ll);
        if (pt) return [pt.x, pt.y];
      }
      const x = ((ll.lng() - minLng) / Math.max(1e-9, maxLng - minLng)) * w;
      const y = ((maxMercY - mercatorY(ll.lat())) / Math.max(1e-9, maxMercY - minMercY)) * h;
      return [x, y];
    };

    const [minX, minY, maxX, maxY] = geom.bbox;
    const allowed = targetLayers && targetLayers.length > 0 ? new Set(targetLayers) : null;
    const matched: Array<Record<string, unknown>> = [];

    for (const [id, entry] of this.trackedLayers.entries()) {
      if (allowed && !allowed.has(id)) continue;
      if (!entry.visible || !entry.dataLayer) continue;

      entry.dataLayer.forEach((feat) => {
        const g = feat.getGeometry();
        if (!g || typeof g.forEachLatLng !== 'function') return;
        let hit = false;
        g.forEachLatLng((ll) => {
          if (hit) return;
          const [px, py] = toPixel(ll);
          if (px < minX || px > maxX || py < minY || py > maxY) return;
          if (geom.mode === 'lasso' && geom.polygon.length >= 3) {
            if (!pointInPolygon(px, py, geom.polygon)) return;
          }
          hit = true;
        });
        if (hit) {
          const props: Record<string, unknown> = {};
          feat.forEachProperty((val, key) => {
            props[key] = val;
          });
          matched.push({ layer: id, id: feat.getId(), properties: props });
        }
      });
    }

    this.setSelectedFeatures(matched);
  }

  // -------------------------------------------------------------------------
  // Cleanup
  // -------------------------------------------------------------------------

  destroy(): void {
    this.isDestroyed = true;
    this.removeModelListeners();

    for (const listener of this.listeners) {
      try {
        listener.remove();
      } catch {
        // ignore teardown errors
      }
    }
    this.listeners = [];

    if (this.activeInfoWindow) {
      this.activeInfoWindow.close();
      this.activeInfoWindow = null;
    }

    for (const marker of this.markersMap.values()) {
      marker.setMap(null);
    }
    this.markersMap.clear();

    for (const id of Array.from(this.trackedLayers.keys())) {
      this.handleRemoveLayer([id], {});
    }
    this.trackedLayers.clear();

    this.pendingHeatmapTokens.clear();
    this.pendingHeatmapState.clear();
    this.projectionOverlay?.setMap(null);
    this.projectionOverlay = null;

    this.trafficLayer?.setMap(null);
    this.transitLayer?.setMap(null);
    this.bicyclingLayer?.setMap(null);
    this.trafficLayer = null;
    this.transitLayer = null;
    this.bicyclingLayer = null;

    this.handleRemoveLayerControl([], {});
    for (const el of this.legendElements.values()) {
      el.remove();
    }
    this.legendElements.clear();

    if (this.map && this.gmaps?.event) {
      this.gmaps.event.clearInstanceListeners(this.map);
    }
    this.map = null;

    if (this.mapContainer) {
      this.mapContainer.remove();
      this.mapContainer = null;
    }
  }
}
