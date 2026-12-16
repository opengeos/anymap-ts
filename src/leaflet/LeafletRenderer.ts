/**
 * Leaflet renderer implementation.
 * Note: Leaflet uses [lat, lng] order (opposite of MapLibre/Mapbox).
 */

import { L } from './leaflet-setup';
import { HeatLayer, type HeatLatLng } from 'leaflet.heat';

type LeafletMap = L.Map;
type TileLayer = L.TileLayer;
type Marker = L.Marker;
type Popup = L.Popup;
type GeoJSON = L.GeoJSON;
type Control = L.Control;
import { BaseMapRenderer } from '../core/BaseMapRenderer';
import {
  AnymapLayerControl,
  type LayerControlEntry,
  type LayerSymbolKind,
} from '../core/LayerControl';
import type { CornerPosition } from '../core/overlayUi';
import { pointInPolygon, type ScreenSelectionGeometry } from '../core/selectionControl';
import { StateManager } from '../core/StateManager';
import { escapeHtml, renderSafeHtml, sanitizeCssColor } from '../utils/html';
import type { MapWidgetModel } from '../types/anywidget';
import type { ControlPosition } from '../types/leaflet';
import type { Feature, FeatureCollection } from 'geojson';

const DEFAULT_REFERRER_POLICY: L.ReferrerPolicy = 'strict-origin-when-cross-origin';

function resolveReferrerPolicy(value: unknown): L.ReferrerPolicy {
  return typeof value === 'string' && value.trim()
    ? (value.trim() as L.ReferrerPolicy)
    : DEFAULT_REFERRER_POLICY;
}

/**
 * Leaflet map renderer.
 */
export class LeafletRenderer extends BaseMapRenderer<LeafletMap> {
  private stateManager: StateManager;
  private layersMap: globalThis.Map<string, L.Layer> = new globalThis.Map();
  private markersMap: globalThis.Map<string, Marker> = new globalThis.Map();
  private popupsMap: globalThis.Map<string, Popup> = new globalThis.Map();
  private controlsMap: globalThis.Map<string, Control> = new globalThis.Map();
  private layerControl: AnymapLayerControl | null = null;
  private layerMeta: globalThis.Map<
    string,
    { symbol: LayerSymbolKind; badge: string; color?: string; opacity: number }
  > = new globalThis.Map();
  private resizeObserver: ResizeObserver | null = null;
  private resizeDebounceTimer: number | null = null;

  constructor(model: MapWidgetModel, el: HTMLElement) {
    super(model, el);
    this.stateManager = new StateManager(model);
    this.registerMethods();
  }

  async initialize(): Promise<void> {
    this.createMapContainer();
    this.map = this.createMap();
    this.setupModelListeners();
    this.setupMapEvents();
    this.setupResizeObserver();
    this.processJsCalls();
    this.isMapReady = true;
    this.processPendingCalls();
  }

  private setupResizeObserver(): void {
    if (!this.mapContainer || !this.map) return;

    this.resizeObserver = new ResizeObserver(() => {
      if (this.map) {
        if (this.resizeDebounceTimer !== null) {
          window.clearTimeout(this.resizeDebounceTimer);
        }
        this.resizeDebounceTimer = window.setTimeout(() => {
          if (this.map) {
            this.map.invalidateSize();
          }
          this.resizeDebounceTimer = null;
        }, 100);
      }
    });

    this.resizeObserver.observe(this.mapContainer);
    this.resizeObserver.observe(this.el);
  }

  protected createMap(): LeafletMap {
    const center = this.model.get('center') as [number, number];
    const zoom = this.model.get('zoom');

    const map = L.map(this.mapContainer!, {
      center: [center[1], center[0]],
      zoom,
      zoomControl: false,
      attributionControl: false,
    });

    return map;
  }

  private setupMapEvents(): void {
    if (!this.map) return;

    this.map.on('click', (e: L.LeafletMouseEvent) => {
      this.model.set('clicked', {
        lng: e.latlng.lng,
        lat: e.latlng.lat,
        point: [e.containerPoint.x, e.containerPoint.y],
      });
      this.sendEvent('click', {
        lngLat: [e.latlng.lng, e.latlng.lat],
        point: [e.containerPoint.x, e.containerPoint.y],
      });
      this.model.save_changes();
    });

    this.map.on('moveend', () => {
      if (!this.map) return;
      const center = this.map.getCenter();
      const bounds = this.map.getBounds();
      const zoom = this.map.getZoom();

      const boundsArr: [number, number, number, number] = [
        bounds.getWest(),
        bounds.getSouth(),
        bounds.getEast(),
        bounds.getNorth(),
      ];
      this.model.set('current_center', [center.lng, center.lat]);
      this.model.set('current_zoom', zoom);
      this.model.set('current_bounds', boundsArr);
      this.model.set('viewport_bounds', boundsArr);
      this.model.save_changes();

      this.sendEvent('moveend', {
        center: [center.lng, center.lat],
        zoom,
        bounds: boundsArr,
      });
    });

    this.map.on('zoomend', () => {
      if (!this.map) return;
      this.sendEvent('zoomend', { zoom: this.map.getZoom() });
    });
  }

  private registerMethods(): void {
    // Map navigation
    this.registerMethod('setCenter', this.handleSetCenter.bind(this));
    this.registerMethod('setZoom', this.handleSetZoom.bind(this));
    this.registerMethod('flyTo', this.handleFlyTo.bind(this));
    this.registerMethod('fitBounds', this.handleFitBounds.bind(this));

    // Tile layers
    this.registerMethod('addTileLayer', this.handleAddTileLayer.bind(this));
    this.registerMethod('removeTileLayer', this.handleRemoveTileLayer.bind(this));

    // WMS layers
    this.registerMethod('addWMSLayer', this.handleAddWMSLayer.bind(this));
    this.registerMethod('removeWMSLayer', this.handleRemoveWMSLayer.bind(this));

    // GeoJSON
    this.registerMethod('addGeoJSON', this.handleAddGeoJSON.bind(this));
    this.registerMethod('removeGeoJSON', this.handleRemoveGeoJSON.bind(this));

    // Layers
    this.registerMethod('removeLayer', this.handleRemoveLayer.bind(this));
    this.registerMethod('setVisibility', this.handleSetVisibility.bind(this));
    this.registerMethod('setOpacity', this.handleSetOpacity.bind(this));
    this.registerMethod('zoomToLayer', this.handleZoomToLayer.bind(this));

    // Basemaps
    this.registerMethod('addBasemap', this.handleAddBasemap.bind(this));

    // Controls
    this.registerMethod('addControl', this.handleAddControl.bind(this));
    this.registerMethod('removeControl', this.handleRemoveControl.bind(this));
    this.registerMethod('addLayerControl', this.handleAddLayerControl.bind(this));
    this.registerMethod('removeLayerControl', this.handleRemoveLayerControl.bind(this));

    // Markers
    this.registerMethod('addMarker', this.handleAddMarker.bind(this));
    this.registerMethod('addMarkers', this.handleAddMarkers.bind(this));
    this.registerMethod('removeMarker', this.handleRemoveMarker.bind(this));

    // Shapes
    this.registerMethod('addCircleMarker', this.handleAddCircleMarker.bind(this));
    this.registerMethod('addCircle', this.handleAddCircle.bind(this));
    this.registerMethod('addPolyline', this.handleAddPolyline.bind(this));
    this.registerMethod('addPolygon', this.handleAddPolygon.bind(this));
    this.registerMethod('addRectangle', this.handleAddRectangle.bind(this));

    // Overlays
    this.registerMethod('addImageOverlay', this.handleAddImageOverlay.bind(this));
    this.registerMethod('addVideoOverlay', this.handleAddVideoOverlay.bind(this));
    this.registerMethod('playVideo', this.handlePlayVideo.bind(this));
    this.registerMethod('pauseVideo', this.handlePauseVideo.bind(this));
    this.registerMethod('seekVideo', this.handleSeekVideo.bind(this));

    // Heatmap
    this.registerMethod('addHeatmap', this.handleAddHeatmap.bind(this));
    this.registerMethod('removeHeatmap', this.handleRemoveHeatmap.bind(this));

    // Choropleth
    this.registerMethod('addChoropleth', this.handleAddChoropleth.bind(this));

    // Popups & Tooltips
    this.registerMethod('addPopup', this.handleAddPopup.bind(this));
    this.registerMethod('removePopup', this.handleRemovePopup.bind(this));

    // Legend
    this.registerMethod('addLegend', this.handleAddLegend.bind(this));
    this.registerMethod('removeLegend', this.handleRemoveLegend.bind(this));
    this.registerMethod('addClusterLayer', this.handleAddClusterLayer.bind(this));
    this.registerMethod('addDrawControl', this.handleAddDrawControl.bind(this));
    this.registerMethod('clearDrawData', this.handleClearDrawData.bind(this));
    this.registerMethod('addMeasureControl', this.handleAddMeasureControl.bind(this));
    this.registerMethod('addFullscreenControl', this.handleAddFullscreenControl.bind(this));
    this.registerMethod('addLocateControl', this.handleAddLocateControl.bind(this));
    this.registerMethod('addMinimapControl', this.handleAddMinimapControl.bind(this));
    this.registerMethod('getVisibleFeatures', this.handleGetVisibleFeatures.bind(this));
  }

  // -------------------------------------------------------------------------
  // Map navigation handlers
  // -------------------------------------------------------------------------

  private handleSetCenter(args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [lng, lat] = args as [number, number];
    this.map.setView([lat, lng], this.map.getZoom());
  }

  private handleSetZoom(args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [zoom] = args as [number];
    this.map.setZoom(zoom);
  }

  private handleFlyTo(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [lng, lat] = args as [number, number];
    // A null or missing zoom keeps the current zoom.
    const zoom = (kwargs.zoom as number | null | undefined) ?? this.map.getZoom();
    const duration = (kwargs.duration as number | null | undefined) ?? 2000;

    this.map.flyTo([lat, lng], zoom, { duration: duration / 1000 });
  }

  private handleFitBounds(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [bounds] = args as [[number, number, number, number]];
    const padding = (kwargs.padding as number | null | undefined) ?? 50;
    const duration = (kwargs.duration as number | null | undefined) ?? 1000;

    const leafletBounds = L.latLngBounds(
      [bounds[1], bounds[0]],
      [bounds[3], bounds[2]]
    );

    this.map.fitBounds(leafletBounds, {
      padding: [padding, padding],
      animate: true,
      duration: duration / 1000,
    });
  }

  // -------------------------------------------------------------------------
  // Tile layer handlers
  // -------------------------------------------------------------------------

  private handleAddTileLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [url] = args as [string];
    const name = (kwargs.name as string) || `tiles-${Date.now()}`;
    const attribution = (kwargs.attribution as string) || '';
    const minZoom = (kwargs.minZoom as number) || 0;
    const maxZoom = (kwargs.maxZoom as number) || 22;
    const opacity = (kwargs.opacity as number) ?? 1;
    const referrerPolicy = resolveReferrerPolicy(kwargs.referrerPolicy);

    const tileLayer = L.tileLayer(url, {
      attribution,
      minZoom,
      maxZoom,
      opacity,
      referrerPolicy,
    });
    tileLayer.addTo(this.map);
    this.layersMap.set(name, tileLayer);
    this.registerLayerMeta(name, 'raster', 'Tile', undefined, opacity);
  }

  private handleRemoveTileLayer(args: unknown[], _kwargs: Record<string, unknown>): void {
    this.handleRemoveLayer(args, _kwargs);
  }

  // -------------------------------------------------------------------------
  // WMS layer handlers
  // -------------------------------------------------------------------------

  private handleAddWMSLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [url] = args as [string];
    const name = (kwargs.name as string) || `wms-${Date.now()}`;
    const layers = (kwargs.layers as string) || '';
    const format = (kwargs.format as string) || 'image/png';
    const transparent = kwargs.transparent !== false;
    const attribution = (kwargs.attribution as string) || '';
    const opacity = (kwargs.opacity as number) ?? 1;
    const crs = kwargs.crs as string | undefined;
    const styles = (kwargs.styles as string) || '';
    const version = (kwargs.version as string) || '1.1.1';
    const uppercase = kwargs.uppercase !== false;

    const wmsOptions: Record<string, unknown> = {
      layers,
      format,
      transparent,
      attribution,
      opacity,
      styles,
      version,
      uppercase,
      referrerPolicy: resolveReferrerPolicy(kwargs.referrerPolicy),
    };

    if (crs) {
      const crsMap: Record<string, L.CRS> = {
        'EPSG:3857': L.CRS.EPSG3857,
        'EPSG:4326': L.CRS.EPSG4326,
        'EPSG:3395': L.CRS.EPSG3395,
      };
      if (crsMap[crs]) {
        wmsOptions.crs = crsMap[crs];
      }
    }

    const wmsLayer = L.tileLayer.wms(url, wmsOptions as any);
    wmsLayer.addTo(this.map);
    this.layersMap.set(name, wmsLayer);
    this.registerLayerMeta(name, 'raster', 'WMS', undefined, opacity);
  }

  private handleRemoveWMSLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    this.handleRemoveLayer(args, kwargs);
  }

  // -------------------------------------------------------------------------
  // Basemap handlers
  // -------------------------------------------------------------------------

  private handleAddBasemap(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [url] = args as [string];
    const name = (kwargs.name as string) || 'basemap';
    const attribution = (kwargs.attribution as string) || '';

    const basemapId = `basemap-${name}`;
    // Keep previously added basemaps registered for radio switching, but show only the newest basemap
    this.layersMap.forEach((layer, id) => {
      if (id.startsWith('basemap-') && this.map!.hasLayer(layer)) {
        this.map!.removeLayer(layer);
      }
    });

    const referrerPolicy = resolveReferrerPolicy(kwargs.referrerPolicy);
    const rawMaxNativeZoom = kwargs.maxNativeZoom ?? kwargs.max_native_zoom;
    const maxNativeZoom =
      typeof rawMaxNativeZoom === 'number' && Number.isFinite(rawMaxNativeZoom)
        ? rawMaxNativeZoom
        : undefined;
    const tileLayer = L.tileLayer(url, {
      attribution,
      maxZoom: 22,
      ...(maxNativeZoom !== undefined ? { maxNativeZoom } : {}),
      referrerPolicy,
    });
    tileLayer.addTo(this.map);
    tileLayer.bringToBack();
    this.layersMap.set(basemapId, tileLayer);
    this.registerLayerMeta(basemapId, 'basemap', 'Basemap', undefined, 1);
  }

  // -------------------------------------------------------------------------
  // GeoJSON handlers
  // -------------------------------------------------------------------------

  private handleAddGeoJSON(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;

    const geojson = kwargs.data as FeatureCollection | Feature;
    const name = kwargs.name as string;
    const style = kwargs.style as Record<string, unknown> | undefined;
    const fitBounds = kwargs.fitBounds !== false;
    const popupProperties = kwargs.popupProperties as string[] | boolean | undefined;
    const tooltipProperty = kwargs.tooltipProperty as string | undefined;

    const geoJsonLayer = L.geoJSON(geojson as any, {
      style: (feature: GeoJSON.Feature | undefined) => {
        if (style) return style;
        const geomType = feature?.geometry?.type || 'Point';
        return this.getDefaultStyle(geomType);
      },
      pointToLayer: (feature: GeoJSON.Feature, latlng: L.LatLng) => {
        const s = style || this.getDefaultStyle('Point');
        return L.circleMarker(latlng, s as any);
      },
      onEachFeature: (feature: GeoJSON.Feature, layer: L.Layer) => {
        const props = feature.properties || {};

        if (popupProperties) {
          let html = '<div class="anymap-popup">';
          const keys = popupProperties === true ? Object.keys(props) : popupProperties;
          for (const key of keys) {
            if (props[key] !== undefined && props[key] !== null) {
              html += `<b>${escapeHtml(key)}:</b> ${escapeHtml(props[key])}<br>`;
            }
          }
          html += '</div>';
          layer.bindPopup(html);
        }

        if (tooltipProperty && props[tooltipProperty] !== undefined) {
          layer.bindTooltip(escapeHtml(props[tooltipProperty]), { sticky: true });
        }
      },
    });

    geoJsonLayer.addTo(this.map);
    this.layersMap.set(name, geoJsonLayer);
    const styleObj = kwargs.style as Record<string, unknown> | undefined;
    const accent =
      (typeof styleObj?.fillColor === 'string' && styleObj.fillColor) ||
      (typeof styleObj?.color === 'string' && styleObj.color) ||
      '#3388ff';
    this.registerLayerMeta?.(name, 'vector', 'GeoJSON', accent, 1);

    if (fitBounds && kwargs.bounds) {
      const bounds = kwargs.bounds as [number, number, number, number];
      const leafletBounds = L.latLngBounds(
        [bounds[1], bounds[0]],
        [bounds[3], bounds[2]]
      );
      this.map.fitBounds(leafletBounds, { padding: [50, 50] });
    } else if (fitBounds) {
      const layerBounds = geoJsonLayer.getBounds();
      if (layerBounds.isValid()) {
        this.map.fitBounds(layerBounds, { padding: [50, 50] });
      }
    }
  }

  private handleRemoveGeoJSON(args: unknown[], kwargs: Record<string, unknown>): void {
    this.handleRemoveLayer(args, kwargs);
  }

  private getDefaultStyle(geometryType: string): Record<string, unknown> {
    const defaults: Record<string, Record<string, unknown>> = {
      Point: { radius: 8, fillColor: '#3388ff', color: '#ffffff', weight: 2, opacity: 1, fillOpacity: 0.8 },
      MultiPoint: { radius: 8, fillColor: '#3388ff', color: '#ffffff', weight: 2, opacity: 1, fillOpacity: 0.8 },
      LineString: { color: '#3388ff', weight: 3, opacity: 0.8 },
      MultiLineString: { color: '#3388ff', weight: 3, opacity: 0.8 },
      Polygon: { fillColor: '#3388ff', color: '#0000ff', weight: 2, opacity: 1, fillOpacity: 0.5 },
      MultiPolygon: { fillColor: '#3388ff', color: '#0000ff', weight: 2, opacity: 1, fillOpacity: 0.5 },
    };
    return defaults[geometryType] || defaults.Point;
  }

  // -------------------------------------------------------------------------
  // Layer handlers
  // -------------------------------------------------------------------------

  private handleRemoveLayer(args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [layerId] = args as [string];

    const clusterOff = this.clusterHandlers.get(layerId);
    if (clusterOff) {
      clusterOff();
      this.clusterHandlers.delete(layerId);
    }

    const layer = this.layersMap.get(layerId);
    if (layer) {
      this.map.removeLayer(layer);
      this.layersMap.delete(layerId);
    }
    this.layerMeta.delete(layerId);
    this.stateManager.removeLayer(layerId);
    this.refreshLayerControl();
  }

  private handleSetVisibility(args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [layerId, visible] = args as [string, boolean];

    const layer = this.layersMap.get(layerId);
    if (layer) {
      if (visible) {
        this.map.addLayer(layer);
      } else {
        this.map.removeLayer(layer);
      }
    }
    this.refreshLayerControl();
  }

  private applyLeafletOpacity(layer: L.Layer, opacity: number): void {
    if ('setOpacity' in layer && typeof (layer as TileLayer).setOpacity === 'function') {
      (layer as TileLayer).setOpacity(opacity);
    } else if ('setStyle' in layer && typeof (layer as GeoJSON).setStyle === 'function') {
      (layer as GeoJSON).setStyle({ opacity, fillOpacity: opacity * 0.6 });
    } else if ('eachLayer' in layer && typeof (layer as L.LayerGroup).eachLayer === 'function') {
      (layer as L.LayerGroup).eachLayer((child) => {
        this.applyLeafletOpacity(child, opacity);
      });
    }
  }

  private handleSetOpacity(args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [layerId, opacity] = args as [string, number];
    const clamped = Math.max(0, Math.min(1, opacity));

    const layer = this.layersMap.get(layerId);
    if (layer) {
      this.applyLeafletOpacity(layer, clamped);
    }
    const meta = this.layerMeta.get(layerId);
    if (meta) {
      meta.opacity = clamped;
    }
    this.refreshLayerControl();
  }

  private registerLayerMeta(
    id: string,
    symbol: LayerSymbolKind,
    badge: string,
    color?: string,
    opacity: number = 1,
  ): void {
    this.layerMeta.set(id, { symbol, badge, color, opacity });
    this.refreshLayerControl();
  }

  private leafletPositionToCorner(pos: ControlPosition): CornerPosition {
    switch (pos) {
      case 'topleft':
        return 'top-left';
      case 'bottomleft':
        return 'bottom-left';
      case 'bottomright':
        return 'bottom-right';
      default:
        return 'top-right';
    }
  }

  private getLayerBounds(layer: L.Layer): L.LatLngBounds | null {
    if ('getBounds' in layer && typeof (layer as L.FeatureGroup).getBounds === 'function') {
      try {
        const b = (layer as L.FeatureGroup).getBounds();
        if (b && b.isValid()) return b;
      } catch {
        // ignore invalid bounds
      }
    }
    return null;
  }

  private refreshLayerControl(): void {
    if (!this.layerControl || !this.map) return;
    const entries: LayerControlEntry[] = [];

    const overlayEntries: LayerControlEntry[] = [];
    const basemapEntries: LayerControlEntry[] = [];

    this.layersMap.forEach((layer, id) => {
      const meta = this.layerMeta.get(id);
      const isBasemap = id.startsWith('basemap-');
      const visible = this.map!.hasLayer(layer);
      const canZoom =
        !isBasemap &&
        (this.getLayerBounds(layer) !== null ||
          ('getLatLng' in layer && typeof (layer as Marker).getLatLng === 'function'));

      const entry: LayerControlEntry = {
        id,
        label: isBasemap ? id.replace('basemap-', '') : id,
        visible,
        opacity: meta?.opacity ?? 1,
        hasOpacity: true,
        badge: meta?.badge ?? (isBasemap ? 'Basemap' : 'Layer'),
        symbol: meta?.symbol ?? (isBasemap ? 'basemap' : 'layer'),
        color: meta?.color,
        group: isBasemap ? 'basemap' : 'layer',
        exclusive: isBasemap,
        removable: !isBasemap,
        zoomable: canZoom,
      };
      if (isBasemap) {
        basemapEntries.push(entry);
      } else {
        overlayEntries.push(entry);
      }
    });

    entries.push(...overlayEntries.reverse(), ...basemapEntries);
    this.layerControl.update(entries);
  }

  private handleAddLayerControl(_args: unknown[], kwargs: Record<string, unknown>): void {
    this.handleAddControl(['layers'], kwargs);
  }

  private handleRemoveLayerControl(_args: unknown[], _kwargs: Record<string, unknown>): void {
    this.handleRemoveControl(['layers'], {});
  }

  // -------------------------------------------------------------------------
  // Control handlers
  // -------------------------------------------------------------------------

  private handleAddControl(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [controlType] = args as [string];
    const position = this.convertPosition(kwargs.position as string);

    let control: Control | null = null;

    switch (controlType) {
      case 'zoom':
      case 'navigation':
        control = L.control.zoom({ position });
        break;
      case 'scale':
        control = L.control.scale({ position, imperial: false });
        break;
      case 'attribution':
        control = L.control.attribution({ position });
        break;
      case 'layers': {
        this.handleRemoveControl(['layers'], {});
        const cornerPos = this.leafletPositionToCorner(position);
        const lc = new AnymapLayerControl({
          title: 'Layers',
          position: cornerPos,
          collapsed: kwargs.collapsed !== false,
          theme: 'light',
          positioned: false,
          className: 'leaflet-control anymap-leaflet-layer-control',
          filterLayers: Array.isArray(kwargs.layers) ? (kwargs.layers as string[]) : undefined,
          onToggle: (id, visible) => {
            this.handleSetVisibility([id, visible], {});
          },
          onSelectBasemap: (selectedId) => {
            if (!this.map) return;
            this.layersMap.forEach((layer, id) => {
              if (!id.startsWith('basemap-')) return;
              if (id === selectedId) {
                if (!this.map!.hasLayer(layer)) {
                  this.map!.addLayer(layer);
                }
                if ('bringToBack' in layer && typeof (layer as TileLayer).bringToBack === 'function') {
                  (layer as TileLayer).bringToBack();
                }
              } else if (this.map!.hasLayer(layer)) {
                this.map!.removeLayer(layer);
              }
            });
            this.refreshLayerControl();
          },
          onOpacityChange: (id, opacity) => {
            this.handleSetOpacity([id, opacity], {});
          },
          onZoomTo: (id) => {
            if (!this.map) return;
            const layer = this.layersMap.get(id);
            if (!layer) return;
            const bounds = this.getLayerBounds(layer);
            if (bounds) {
              this.map.fitBounds(bounds, { padding: [30, 30] });
            } else if ('getLatLng' in layer && typeof (layer as Marker).getLatLng === 'function') {
              this.map.panTo((layer as Marker).getLatLng());
            }
          },
          onRemove: (id) => {
            this.handleRemoveLayer([id], {});
          },
        });
        this.layerControl = lc;

        const CustomLayersControl = L.Control.extend({
          onAdd: () => {
            const el = lc.getElement();
            L.DomEvent.disableClickPropagation(el);
            L.DomEvent.disableScrollPropagation(el);
            return el;
          },
          onRemove: () => {
            lc.destroy();
          },
        });
        control = new CustomLayersControl({ position });
        break;
      }
    }

    if (control) {
      control.addTo(this.map);
      this.controlsMap.set(controlType, control);
      this.stateManager.addControl(controlType, controlType, position, kwargs);
      if (controlType === 'layers') {
        this.refreshLayerControl();
      }
    }
  }

  private handleRemoveControl(args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [controlType] = args as [string];

    const control = this.controlsMap.get(controlType);
    if (control) {
      this.map.removeControl(control);
      this.controlsMap.delete(controlType);
      this.stateManager.removeControl(controlType);
      if (controlType === 'layers') {
        this.layerControl = null;
      }
    }
  }

  private convertPosition(position?: string): ControlPosition {
    const positionMap: Record<string, ControlPosition> = {
      'top-left': 'topleft',
      'top-right': 'topright',
      'bottom-left': 'bottomleft',
      'bottom-right': 'bottomright',
      topleft: 'topleft',
      topright: 'topright',
      bottomleft: 'bottomleft',
      bottomright: 'bottomright',
    };
    return positionMap[position || 'top-right'] || 'topright';
  }

  // -------------------------------------------------------------------------
  // Marker handlers
  // -------------------------------------------------------------------------

  private handleAddMarker(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [lng, lat] = args as [number, number];
    const id = (kwargs.id as string) || `marker-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    const popup = kwargs.popup as string | undefined;
    const tooltip = kwargs.tooltip as string | undefined;
    const draggable = kwargs.draggable as boolean | undefined;
    const opacity = kwargs.opacity as number | undefined;
    const iconUrl = kwargs.iconUrl as string | undefined;
    const iconSize = kwargs.iconSize as [number, number] | undefined;
    const iconAnchor = kwargs.iconAnchor as [number, number] | undefined;

    const markerOptions: L.MarkerOptions = {};

    if (draggable) markerOptions.draggable = true;
    if (opacity !== undefined) markerOptions.opacity = opacity;

    if (iconUrl) {
      markerOptions.icon = L.icon({
        iconUrl,
        iconSize: iconSize || [25, 41],
        iconAnchor: iconAnchor || [12, 41],
        popupAnchor: [1, -34],
      });
    }

    const marker = L.marker([lat, lng], markerOptions);

    const allowHtml = Boolean(kwargs.allowHtml);
    if (popup) marker.bindPopup(renderSafeHtml(popup, allowHtml));
    if (tooltip) marker.bindTooltip(renderSafeHtml(tooltip, allowHtml));

    if (draggable) {
      marker.on('dragend', () => {
        const pos = marker.getLatLng();
        this.sendEvent('marker_dragend', { id, lngLat: [pos.lng, pos.lat] });
      });
    }

    marker.addTo(this.map);
    this.markersMap.set(id, marker);
  }

  private handleAddMarkers(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const data = kwargs.data as Array<Record<string, unknown>>;
    const name = (kwargs.name as string) || `markers-${Date.now()}`;

    const markerGroup = L.layerGroup();

    for (const item of data) {
      const lng = item.lng as number;
      const lat = item.lat as number;
      const popup = item.popup as string | undefined;
      const tooltip = item.tooltip as string | undefined;
      const iconUrl = item.iconUrl as string | undefined;
      const iconSize = item.iconSize as [number, number] | undefined;

      const opts: L.MarkerOptions = {};
      if (iconUrl) {
        opts.icon = L.icon({
          iconUrl,
          iconSize: iconSize || [25, 41],
          iconAnchor: [12, 41],
          popupAnchor: [1, -34],
        });
      }

      const marker = L.marker([lat, lng], opts);
      const allowHtml = Boolean(item.allowHtml ?? kwargs.allowHtml);
      if (popup) marker.bindPopup(renderSafeHtml(popup, allowHtml));
      if (tooltip) marker.bindTooltip(renderSafeHtml(tooltip, allowHtml));
      markerGroup.addLayer(marker);
    }

    markerGroup.addTo(this.map);
    this.layersMap.set(name, markerGroup);
    this.registerLayerMeta(name, 'marker', 'Markers', '#2563eb', 1);
  }

  private handleRemoveMarker(args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [id] = args as [string];

    const marker = this.markersMap.get(id);
    if (marker) {
      marker.remove();
      this.markersMap.delete(id);
    }
  }

  // -------------------------------------------------------------------------
  // Shape handlers (circles, polylines, polygons, rectangles)
  // -------------------------------------------------------------------------

  private handleAddCircleMarker(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [lng, lat] = args as [number, number];
    const name = (kwargs.name as string) || `circle-marker-${Date.now()}`;
    const radius = (kwargs.radius as number) || 10;
    const color = (kwargs.color as string) || '#3388ff';
    const fillColor = (kwargs.fillColor as string) || color;
    const fillOpacity = (kwargs.fillOpacity as number) ?? 0.5;
    const weight = (kwargs.weight as number) || 2;
    const opacity = (kwargs.opacity as number) ?? 1;
    const popup = kwargs.popup as string | undefined;
    const tooltip = kwargs.tooltip as string | undefined;

    const cm = L.circleMarker([lat, lng], {
      radius, color, fillColor, fillOpacity, weight, opacity,
    });

    const allowHtml = Boolean(kwargs.allowHtml);
    if (popup) cm.bindPopup(renderSafeHtml(popup, allowHtml));
    if (tooltip) cm.bindTooltip(renderSafeHtml(tooltip, allowHtml));

    cm.addTo(this.map);
    this.layersMap.set(name, cm);
    this.registerLayerMeta(name, 'point', 'Circle', (kwargs.fillColor as string) || (kwargs.color as string) || '#3388ff', 1);
  }

  private handleAddCircle(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [lng, lat] = args as [number, number];
    const name = (kwargs.name as string) || `circle-${Date.now()}`;
    const radius = (kwargs.radius as number) || 1000;
    const color = (kwargs.color as string) || '#3388ff';
    const fillColor = (kwargs.fillColor as string) || color;
    const fillOpacity = (kwargs.fillOpacity as number) ?? 0.2;
    const weight = (kwargs.weight as number) || 2;
    const opacity = (kwargs.opacity as number) ?? 1;
    const popup = kwargs.popup as string | undefined;
    const tooltip = kwargs.tooltip as string | undefined;

    const circle = L.circle([lat, lng], {
      radius, color, fillColor, fillOpacity, weight, opacity,
    });

    const allowHtml = Boolean(kwargs.allowHtml);
    if (popup) circle.bindPopup(renderSafeHtml(popup, allowHtml));
    if (tooltip) circle.bindTooltip(renderSafeHtml(tooltip, allowHtml));

    circle.addTo(this.map);
    this.layersMap.set(name, circle);
    this.registerLayerMeta(name, 'point', 'Circle', (kwargs.fillColor as string) || (kwargs.color as string) || '#3388ff', 1);
  }

  private handleAddPolyline(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const coords = kwargs.coordinates as number[][];
    const name = (kwargs.name as string) || `polyline-${Date.now()}`;
    const color = (kwargs.color as string) || '#3388ff';
    const weight = (kwargs.weight as number) || 3;
    const opacity = (kwargs.opacity as number) ?? 1;
    const dashArray = kwargs.dashArray as string | undefined;
    const popup = kwargs.popup as string | undefined;
    const tooltip = kwargs.tooltip as string | undefined;
    const fitBounds = kwargs.fitBounds as boolean | undefined;

    const latLngs = coords.map(([lng, lat]) => [lat, lng] as [number, number]);
    const opts: L.PolylineOptions = { color, weight, opacity };
    if (dashArray) opts.dashArray = dashArray;

    const polyline = L.polyline(latLngs, opts);

    const allowHtml = Boolean(kwargs.allowHtml);
    if (popup) polyline.bindPopup(renderSafeHtml(popup, allowHtml));
    if (tooltip) polyline.bindTooltip(renderSafeHtml(tooltip, allowHtml));

    polyline.addTo(this.map);
    this.layersMap.set(name, polyline);

    if (fitBounds) {
      this.map.fitBounds(polyline.getBounds(), { padding: [50, 50] });
    }

    this.registerLayerMeta(name, 'line', 'Line', (kwargs.color as string) || '#3388ff', 1);
  }

  private handleAddPolygon(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const coords = kwargs.coordinates as number[][];
    const name = (kwargs.name as string) || `polygon-${Date.now()}`;
    const color = (kwargs.color as string) || '#3388ff';
    const fillColor = (kwargs.fillColor as string) || color;
    const fillOpacity = (kwargs.fillOpacity as number) ?? 0.5;
    const weight = (kwargs.weight as number) || 2;
    const opacity = (kwargs.opacity as number) ?? 1;
    const popup = kwargs.popup as string | undefined;
    const tooltip = kwargs.tooltip as string | undefined;
    const fitBounds = kwargs.fitBounds as boolean | undefined;

    const latLngs = coords.map(([lng, lat]) => [lat, lng] as [number, number]);

    const polygon = L.polygon(latLngs, { color, fillColor, fillOpacity, weight, opacity });

    const allowHtml = Boolean(kwargs.allowHtml);
    if (popup) polygon.bindPopup(renderSafeHtml(popup, allowHtml));
    if (tooltip) polygon.bindTooltip(renderSafeHtml(tooltip, allowHtml));

    polygon.addTo(this.map);
    this.layersMap.set(name, polygon);

    if (fitBounds) {
      this.map.fitBounds(polygon.getBounds(), { padding: [50, 50] });
    }

    this.registerLayerMeta(name, 'polygon', 'Polygon', (kwargs.fillColor as string) || (kwargs.color as string) || '#3388ff', 1);
  }

  private handleAddRectangle(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const bounds = kwargs.bounds as [number, number, number, number];
    const name = (kwargs.name as string) || `rectangle-${Date.now()}`;
    const color = (kwargs.color as string) || '#3388ff';
    const fillColor = (kwargs.fillColor as string) || color;
    const fillOpacity = (kwargs.fillOpacity as number) ?? 0.2;
    const weight = (kwargs.weight as number) || 2;
    const opacity = (kwargs.opacity as number) ?? 1;
    const popup = kwargs.popup as string | undefined;
    const tooltip = kwargs.tooltip as string | undefined;

    const leafletBounds = L.latLngBounds(
      [bounds[1], bounds[0]],
      [bounds[3], bounds[2]]
    );

    const rect = L.rectangle(leafletBounds, { color, fillColor, fillOpacity, weight, opacity });

    const allowHtml = Boolean(kwargs.allowHtml);
    if (popup) rect.bindPopup(renderSafeHtml(popup, allowHtml));
    if (tooltip) rect.bindTooltip(renderSafeHtml(tooltip, allowHtml));

    rect.addTo(this.map);
    this.layersMap.set(name, rect);
    this.registerLayerMeta(name, 'polygon', 'Rect', (kwargs.fillColor as string) || (kwargs.color as string) || '#3388ff', 1);
  }

  // -------------------------------------------------------------------------
  // Image & Video overlay handlers
  // -------------------------------------------------------------------------

  private handleAddImageOverlay(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [url] = args as [string];
    const bounds = kwargs.bounds as [number, number, number, number];
    const name = (kwargs.name as string) || `image-${Date.now()}`;
    const opacity = (kwargs.opacity as number) ?? 1;
    const interactive = kwargs.interactive as boolean | undefined;

    const leafletBounds = L.latLngBounds(
      [bounds[1], bounds[0]],
      [bounds[3], bounds[2]]
    );

    const imageOverlay = L.imageOverlay(url, leafletBounds, {
      opacity,
      interactive: interactive || false,
    });

    imageOverlay.addTo(this.map);
    this.layersMap.set(name, imageOverlay);
    this.registerLayerMeta(name, 'raster', 'Image', undefined, (kwargs.opacity as number) ?? 1);
  }

  private handleAddVideoOverlay(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const urls = kwargs.url as string | string[];
    const bounds = kwargs.bounds as [number, number, number, number];
    const name = (kwargs.name as string) || `video-${Date.now()}`;
    const opacity = (kwargs.opacity as number) ?? 1;
    const autoplay = kwargs.autoplay !== false;
    const loop = kwargs.loop !== false;
    const muted = kwargs.muted !== false;

    const leafletBounds = L.latLngBounds(
      [bounds[1], bounds[0]],
      [bounds[3], bounds[2]]
    );

    const videoOverlay = L.videoOverlay(urls as string, leafletBounds, {
      opacity,
      autoplay,
      loop,
      muted,
    });

    videoOverlay.addTo(this.map);
    this.layersMap.set(name, videoOverlay);
    this.registerLayerMeta(name, 'raster', 'Video', undefined, (kwargs.opacity as number) ?? 1);
  }

  private getVideoElement(id: string): HTMLVideoElement | null {
    const layer = this.layersMap.get(id) as
      | (L.Layer & { getElement?: () => HTMLElement | undefined })
      | undefined;
    const el = layer?.getElement?.();
    return el && el.tagName === 'VIDEO' ? (el as HTMLVideoElement) : null;
  }

  private handlePlayVideo(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(args[0] ?? kwargs.id ?? '');
    const video = this.getVideoElement(id);
    if (video && typeof video.play === 'function') {
      void video.play().catch(() => {});
    }
  }

  private handlePauseVideo(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(args[0] ?? kwargs.id ?? '');
    const video = this.getVideoElement(id);
    if (video && typeof video.pause === 'function') {
      video.pause();
    }
  }

  private handleSeekVideo(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(args[0] ?? kwargs.id ?? '');
    const time = Number(args[1] ?? kwargs.time ?? 0);
    const video = this.getVideoElement(id);
    if (video && Number.isFinite(time)) {
      video.currentTime = Math.max(0, time);
    }
  }

  private handleZoomToLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const id = String(args[0] ?? kwargs.id ?? kwargs.name ?? '');
    const padding = Number(kwargs.padding ?? 50);
    const rawDuration = kwargs.duration;
    const duration =
      typeof rawDuration === 'number' && Number.isFinite(rawDuration)
        ? rawDuration / 1000
        : undefined;
    const layer = this.layersMap.get(id) as
      | (L.Layer & { getBounds?: () => L.LatLngBounds })
      | undefined;
    if (layer && typeof layer.getBounds === 'function') {
      const bounds = layer.getBounds();
      if (bounds && bounds.isValid()) {
        this.map.fitBounds(bounds, {
          padding: [padding, padding],
          ...(duration !== undefined ? { duration } : {}),
        });
      }
    }
  }

  // -------------------------------------------------------------------------
  // Heatmap handlers (via leaflet.heat)
  // -------------------------------------------------------------------------

  private handleAddHeatmap(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const data = kwargs.data as number[][];
    const name = (kwargs.name as string) || `heatmap-${Date.now()}`;
    const radius = (kwargs.radius as number) || 25;
    const blur = (kwargs.blur as number) || 15;
    const maxZoom = (kwargs.maxZoom as number) || 18;
    const max = (kwargs.max as number) || 1.0;
    const minOpacity = (kwargs.minOpacity as number | null | undefined) ?? 0.05;
    const gradient = kwargs.gradient as Record<string, string> | undefined;

    // leaflet.heat expects [lat, lng, intensity] arrays
    const heatData = data.map((point) => {
      if (point.length >= 3) {
        return [point[1], point[0], point[2]];
      }
      return [point[1], point[0]];
    });

    const options: Record<string, unknown> = {
      radius,
      blur,
      maxZoom,
      max,
      minOpacity,
    };
    if (gradient) options.gradient = gradient;

    // leaflet.heat types its class against Leaflet 2's generic Layer.
    const heatLayer = new HeatLayer(heatData as HeatLatLng[], options) as unknown as L.Layer;
    heatLayer.addTo(this.map);
    this.layersMap.set(name, heatLayer);
    this.registerLayerMeta(name, 'heatmap', 'Heatmap', '#f97316', 1);
  }

  private handleRemoveHeatmap(args: unknown[], kwargs: Record<string, unknown>): void {
    this.handleRemoveLayer(args, kwargs);
  }

  // -------------------------------------------------------------------------
  // Choropleth handler
  // -------------------------------------------------------------------------

  private handleAddChoropleth(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;

    const geojson = kwargs.data as FeatureCollection;
    const name = (kwargs.name as string) || `choropleth-${Date.now()}`;
    const valueProperty = kwargs.valueProperty as string;
    const colors = kwargs.colors as string[];
    const thresholds = kwargs.thresholds as number[];
    const fillOpacity = (kwargs.fillOpacity as number) ?? 0.7;
    const lineColor = (kwargs.lineColor as string) || '#ffffff';
    const lineWeight = (kwargs.lineWeight as number) || 2;
    const lineOpacity = (kwargs.lineOpacity as number) ?? 1;
    const popupProperties = kwargs.popupProperties as string[] | boolean | undefined;
    const tooltipProperty = kwargs.tooltipProperty as string | undefined;
    const fitBounds = kwargs.fitBounds !== false;
    const legendTitle = kwargs.legendTitle as string | undefined;
    const legendPosition = kwargs.legendPosition as string | undefined;

    const getColor = (value: number): string => {
      for (let i = thresholds.length - 1; i >= 0; i--) {
        if (value >= thresholds[i]) return colors[i + 1] || colors[colors.length - 1];
      }
      return colors[0];
    };

    const choroplethLayer = L.geoJSON(geojson as any, {
      style: (feature: any) => {
        const value = feature?.properties?.[valueProperty] ?? 0;
        return {
          fillColor: getColor(value),
          weight: lineWeight,
          opacity: lineOpacity,
          color: lineColor,
          fillOpacity,
        };
      },
      onEachFeature: (feature: any, layer: L.Layer) => {
        const props = feature.properties || {};

        if (popupProperties) {
          let html = '<div class="anymap-popup">';
          const keys = popupProperties === true ? Object.keys(props) : popupProperties;
          for (const key of keys) {
            if (props[key] !== undefined && props[key] !== null) {
              html += `<b>${escapeHtml(key)}:</b> ${escapeHtml(props[key])}<br>`;
            }
          }
          html += '</div>';
          layer.bindPopup(html);
        }

        if (tooltipProperty && props[tooltipProperty] !== undefined) {
          layer.bindTooltip(escapeHtml(props[tooltipProperty]), { sticky: true });
        }

        // Highlight on hover
        (layer as any).on({
          mouseover: (e: any) => {
            const target = e.target;
            target.setStyle({
              weight: lineWeight + 2,
              fillOpacity: Math.min(fillOpacity + 0.2, 1),
            });
            target.bringToFront();
          },
          mouseout: (e: any) => {
            choroplethLayer.resetStyle(e.target);
          },
        });
      },
    });

    choroplethLayer.addTo(this.map);
    this.layersMap.set(name, choroplethLayer);

    if (fitBounds) {
      const layerBounds = choroplethLayer.getBounds();
      if (layerBounds.isValid()) {
        this.map.fitBounds(layerBounds, { padding: [50, 50] });
      }
    }

    this.registerLayerMeta(name, 'polygon', 'Choropleth', colors?.[Math.floor(colors.length / 2)] || '#3388ff', 1);

    if (legendTitle && colors && thresholds) {
      this.createChoroplethLegend(name, legendTitle, colors, thresholds, legendPosition || 'bottomright');
    }
  }

  private createChoroplethLegend(
    name: string,
    title: string,
    colors: string[],
    thresholds: number[],
    position: string,
  ): void {
    if (!this.map) return;

    const LegendControl = L.Control.extend({
      options: { position: this.convertPosition(position) },
      onAdd: () => {
        const div = L.DomUtil.create('div', 'anymap-legend');

        let html = `<div style="font-weight:bold;margin-bottom:6px">${escapeHtml(title)}</div>`;
        const numBins = thresholds.length + 1;
        for (let i = 0; i < numBins; i++) {
          const color = sanitizeCssColor(colors[i] || colors[colors.length - 1]);
          const label = i === 0
            ? `&lt; ${escapeHtml(thresholds[0])}`
            : i < thresholds.length
              ? `${escapeHtml(thresholds[i - 1])} – ${escapeHtml(thresholds[i])}`
              : `&ge; ${escapeHtml(thresholds[thresholds.length - 1])}`;
          html += `<div style="display:flex;align-items:center;margin:2px 0"><span style="width:18px;height:12px;display:inline-block;background:${color};margin-right:6px;border-radius:2px"></span>${label}</div>`;
        }
        div.innerHTML = html;
        return div;
      },
    });

    const legend = new LegendControl();
    legend.addTo(this.map);
    this.controlsMap.set(`legend-${name}`, legend);
  }

  // -------------------------------------------------------------------------
  // Popup handlers
  // -------------------------------------------------------------------------

  private handleAddPopup(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [lng, lat] = args as [number, number];
    const content = kwargs.content as string;
    const id = (kwargs.id as string) || `popup-${Date.now()}`;
    const maxWidth = (kwargs.maxWidth as number) || 300;
    const closeButton = kwargs.closeButton !== false;

    const allowHtml = Boolean(kwargs.allowHtml);
    const popup = L.popup({
      maxWidth,
      closeButton,
    })
      .setLatLng([lat, lng])
      .setContent(renderSafeHtml(content, allowHtml))
      .openOn(this.map);

    this.popupsMap.set(id, popup);
  }

  private handleRemovePopup(args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [id] = args as [string];

    const popup = this.popupsMap.get(id);
    if (popup) {
      this.map.closePopup(popup);
      this.popupsMap.delete(id);
    }
  }

  // -------------------------------------------------------------------------
  // Legend handlers
  // -------------------------------------------------------------------------

  private handleAddLegend(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const name = (kwargs.name as string) || 'legend';
    const title = kwargs.title as string;
    const items = kwargs.items as Array<{ color: string; label: string }>;
    const position = (kwargs.position as string) || 'bottomright';

    const LegendControl = L.Control.extend({
      options: { position: this.convertPosition(position) },
      onAdd: () => {
        const div = L.DomUtil.create('div', 'anymap-legend');

        let html = title ? `<div style="font-weight:bold;margin-bottom:6px">${escapeHtml(title)}</div>` : '';
        for (const item of items) {
          const safeColor = sanitizeCssColor(item.color);
          html += `<div style="display:flex;align-items:center;margin:2px 0"><span style="width:18px;height:12px;display:inline-block;background:${safeColor};margin-right:6px;border-radius:2px"></span>${escapeHtml(item.label)}</div>`;
        }
        div.innerHTML = html;
        return div;
      },
    });

    const legend = new LegendControl();
    legend.addTo(this.map);
    this.controlsMap.set(`legend-${name}`, legend);
  }

  private handleRemoveLegend(args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const [name] = args as [string];
    const key = `legend-${name}`;

    const control = this.controlsMap.get(key);
    if (control) {
      this.map.removeControl(control);
      this.controlsMap.delete(key);
    }
  }

  // -------------------------------------------------------------------------
  // Trait change handlers
  // -------------------------------------------------------------------------

  protected onCenterChange(): void {
    if (this.map && this.isMapReady) {
      const center = this.model.get('center') as [number, number];
      this.map.setView([center[1], center[0]], this.map.getZoom());
    }
  }

  protected onZoomChange(): void {
    if (this.map && this.isMapReady) {
      const zoom = this.model.get('zoom');
      this.map.setZoom(zoom);
    }
  }

  protected onStyleChange(): void {
    // Leaflet doesn't have a style concept like MapLibre/Mapbox
  }

  private drawLayerGroup: L.LayerGroup | null = null;
  private drawnFeatures: Feature[] = [];
  private minimapInstance: LeafletMap | null = null;
  private clusterHandlers: Map<string, () => void> = new Map();
  private drawCleanup: (() => void) | null = null;
  private measureCleanup: (() => void) | null = null;

  private handleAddClusterLayer(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const name = (kwargs.name as string) || `cluster-${Date.now()}`;
    const data = kwargs.data as FeatureCollection;
    const clusterRadius = Number(kwargs.clusterRadius ?? 60);
    const color = sanitizeCssColor(kwargs.color || '#3388ff', '#3388ff');
    const features = (data?.features || []).filter(
      (f) => f.geometry && f.geometry.type === 'Point',
    );
    const group = L.layerGroup().addTo(this.map);
    this.layersMap.set(name, group);

    const renderClusters = () => {
      if (!this.map) return;
      group.clearLayers();
      const map = this.map;
      const buckets = new Map<string, { pts: Array<{ lat: number; lng: number; feature: Feature }> }>();

      for (const feat of features) {
        const coords = (feat.geometry as GeoJSON.Point).coordinates;
        const lng = coords[0];
        const lat = coords[1];
        const pt = map.latLngToLayerPoint([lat, lng]);
        const key = `${Math.floor(pt.x / clusterRadius)}:${Math.floor(pt.y / clusterRadius)}`;
        let bucket = buckets.get(key);
        if (!bucket) {
          bucket = { pts: [] };
          buckets.set(key, bucket);
        }
        bucket.pts.push({ lat, lng, feature: feat });
      }

      buckets.forEach((bucket) => {
        const count = bucket.pts.length;
        const avgLat = bucket.pts.reduce((s, p) => s + p.lat, 0) / count;
        const avgLng = bucket.pts.reduce((s, p) => s + p.lng, 0) / count;
        if (count === 1) {
          const m = L.circleMarker([avgLat, avgLng], {
            radius: 7,
            color: '#ffffff',
            fillColor: color,
            fillOpacity: 0.85,
            weight: 1.5,
          });
          group.addLayer(m);
        } else {
          const size = Math.min(54, 26 + Math.round(Math.log2(count) * 6));
          const icon = L.divIcon({
            className: 'anymap-leaflet-cluster',
            html:
              `<div style="width:${size}px;height:${size}px;border-radius:50%;` +
              `background:${color};color:#fff;display:flex;align-items:center;` +
              `justify-content:center;font-weight:700;font-size:12px;` +
              `border:2px solid #fff;box-shadow:0 2px 6px rgba(0,0,0,0.3);">${count}</div>`,
            iconSize: [size, size],
          });
          const marker = L.marker([avgLat, avgLng], { icon });
          marker.on('click', () => {
            map.setView([avgLat, avgLng], Math.min(map.getZoom() + 2, 18));
          });
          group.addLayer(marker);
        }
      });
    };

    const prevClusterOff = this.clusterHandlers.get(name);
    if (prevClusterOff) {
      prevClusterOff();
    }
    renderClusters();
    this.map.on('zoomend moveend', renderClusters);
    this.clusterHandlers.set(name, () => this.map?.off('zoomend moveend', renderClusters));
    this.registerLayerMeta(name, 'point', 'Cluster', '#2563eb', 1);
    if (kwargs.fitBounds && features.length > 0) {
      const latLngs = features.map((f) => {
        const c = (f.geometry as GeoJSON.Point).coordinates;
        return [c[1], c[0]] as [number, number];
      });
      this.map.fitBounds(L.latLngBounds(latLngs), { padding: [40, 40] });
    }
  }

  private handleAddDrawControl(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    // Remove any previously registered draw listeners/control before re-adding
    if (this.drawCleanup) {
      this.drawCleanup();
      this.drawCleanup = null;
    }
    const existingCtrl = this.controlsMap.get('draw');
    if (existingCtrl) {
      this.map.removeControl(existingCtrl);
      this.controlsMap.delete('draw');
    }
    const position = (kwargs.position as string) || 'topleft';
    if (!this.drawLayerGroup) {
      this.drawLayerGroup = L.layerGroup().addTo(this.map);
    }
    let activeMode: 'none' | 'point' | 'polyline' | 'polygon' = 'none';
    let draftCoords: [number, number][] = [];

    const flushDraft = () => {
      if (!this.drawLayerGroup || draftCoords.length === 0) return;
      if (activeMode === 'polyline' && draftCoords.length >= 2) {
        L.polyline(draftCoords.map(([lng, lat]) => [lat, lng]), { color: '#ff5722', weight: 3 }).addTo(this.drawLayerGroup);
        this.drawnFeatures.push({
          type: 'Feature',
          geometry: { type: 'LineString', coordinates: draftCoords },
          properties: {},
        });
      } else if (activeMode === 'polygon' && draftCoords.length >= 3) {
        const ring = [...draftCoords, draftCoords[0]];
        L.polygon(draftCoords.map(([lng, lat]) => [lat, lng]), { color: '#ff5722', fillOpacity: 0.3 }).addTo(this.drawLayerGroup);
        this.drawnFeatures.push({
          type: 'Feature',
          geometry: { type: 'Polygon', coordinates: [ring] },
          properties: {},
        });
      }
      draftCoords = [];
      this.syncDrawnFeatures();
    };

    const onClick = (e: L.LeafletMouseEvent) => {
      if (activeMode === 'none' || !this.drawLayerGroup) return;
      const coord: [number, number] = [e.latlng.lng, e.latlng.lat];
      if (activeMode === 'point') {
        L.circleMarker(e.latlng, { radius: 6, color: '#ff5722', fillOpacity: 0.85 }).addTo(this.drawLayerGroup);
        this.drawnFeatures.push({
          type: 'Feature',
          geometry: { type: 'Point', coordinates: coord },
          properties: {},
        });
        this.syncDrawnFeatures();
      } else {
        draftCoords.push(coord);
      }
    };

    const onDblClick = () => {
      if (activeMode === 'polyline' || activeMode === 'polygon') {
        flushDraft();
      }
    };

    this.map.on('click', onClick);
    this.map.on('dblclick', onDblClick);
    this.drawCleanup = () => {
      activeMode = 'none';
      draftCoords = [];
      this.map?.off('click', onClick);
      this.map?.off('dblclick', onDblClick);
    };

    const DrawCtrl = L.Control.extend({
      options: { position: this.convertPosition(position) },
      onAdd: () => {
        const div = L.DomUtil.create('div', 'leaflet-bar anymap-leaflet-draw');
        div.style.cssText = 'background:#fff;padding:4px;display:flex;gap:4px;';
        L.DomEvent.disableClickPropagation(div);
        for (const mode of ['point', 'polyline', 'polygon', 'done', 'clear'] as const) {
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.textContent = mode === 'done' ? 'Finish' : mode === 'clear' ? 'Clear' : mode;
          btn.style.cssText = 'border:1px solid #cbd5e1;background:#f8fafc;padding:2px 6px;cursor:pointer;font-size:11px;border-radius:3px;';
          btn.addEventListener('click', () => {
            if (mode === 'done') {
              flushDraft();
              activeMode = 'none';
            } else if (mode === 'clear') {
              this.handleClearDrawData([], {});
              draftCoords = [];
            } else {
              activeMode = activeMode === mode ? 'none' : mode;
              draftCoords = [];
            }
          });
          div.appendChild(btn);
        }
        return div;
      },
      onRemove: () => {
        if (this.drawCleanup) {
          this.drawCleanup();
          this.drawCleanup = null;
        }
      },
    });
    const ctrl = new DrawCtrl();
    ctrl.addTo(this.map);
    this.controlsMap.set('draw', ctrl);
  }

  private syncDrawnFeatures(): void {
    const fc: FeatureCollection = {
      type: 'FeatureCollection',
      features: [...this.drawnFeatures],
    };
    this.model.set('_draw_data', fc);
    this.model.save_changes();
    this.sendEvent('draw_update', fc);
  }

  private handleClearDrawData(_args: unknown[], _kwargs: Record<string, unknown>): void {
    this.drawnFeatures = [];
    this.drawLayerGroup?.clearLayers();
    this.syncDrawnFeatures();
  }

  private handleAddMeasureControl(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    if (this.measureCleanup) {
      this.measureCleanup();
      this.measureCleanup = null;
    }
    const existingCtrl = this.controlsMap.get('measure');
    if (existingCtrl) {
      this.map.removeControl(existingCtrl);
      this.controlsMap.delete('measure');
    }
    const position = (kwargs.position as string) || 'topleft';
    const unit = String(kwargs.unit || 'metric');
    let measuring = false;
    let points: L.LatLng[] = [];
    const measureGroup = L.layerGroup().addTo(this.map);
    let labelEl: HTMLSpanElement | null = null;

    const onMeasureClick = (e: L.LeafletMouseEvent) => {
      if (!measuring || !this.map) return;
      points.push(e.latlng);
      L.circleMarker(e.latlng, { radius: 4, color: '#0ea5e9', fillOpacity: 1 }).addTo(measureGroup);
      if (points.length >= 2) {
        L.polyline(points, { color: '#0ea5e9', dashArray: '6 4', weight: 2.5 }).addTo(measureGroup);
        let meters = 0;
        for (let i = 1; i < points.length; i++) {
          meters += points[i - 1].distanceTo(points[i]);
        }
        if (labelEl) {
          labelEl.textContent =
            unit === 'imperial'
              ? `${(meters * 0.000621371).toFixed(2)} mi`
              : meters >= 1000
                ? `${(meters / 1000).toFixed(2)} km`
                : `${Math.round(meters)} m`;
        }
      }
    };

    this.map.on('click', onMeasureClick);
    this.measureCleanup = () => {
      measuring = false;
      points = [];
      this.map?.off('click', onMeasureClick);
      measureGroup.clearLayers();
      this.map?.removeLayer(measureGroup);
    };

    const MeasureCtrl = L.Control.extend({
      options: { position: this.convertPosition(position) },
      onAdd: () => {
        const div = L.DomUtil.create('div', 'leaflet-bar anymap-leaflet-measure');
        div.style.cssText = 'background:#fff;padding:4px 6px;display:flex;align-items:center;gap:6px;font-size:11px;';
        L.DomEvent.disableClickPropagation(div);
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.textContent = 'Measure';
        btn.style.cssText = 'border:1px solid #cbd5e1;background:#f8fafc;padding:2px 6px;cursor:pointer;border-radius:3px;';
        labelEl = document.createElement('span');
        labelEl.textContent = '';
        btn.addEventListener('click', () => {
          measuring = !measuring;
          btn.style.background = measuring ? '#0ea5e9' : '#f8fafc';
          btn.style.color = measuring ? '#fff' : '#0f172a';
          if (!measuring) {
            points = [];
            measureGroup.clearLayers();
            if (labelEl) labelEl.textContent = '';
          }
        });
        div.appendChild(btn);
        div.appendChild(labelEl);
        return div;
      },
      onRemove: () => {
        if (this.measureCleanup) {
          this.measureCleanup();
          this.measureCleanup = null;
        }
      },
    });
    const ctrl = new MeasureCtrl();
    ctrl.addTo(this.map);
    this.controlsMap.set('measure', ctrl);
  }

  private handleAddFullscreenControl(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const position = (kwargs.position as string) || 'topleft';
    const FsCtrl = L.Control.extend({
      options: { position: this.convertPosition(position) },
      onAdd: () => {
        const div = L.DomUtil.create('div', 'leaflet-bar anymap-leaflet-fullscreen');
        L.DomEvent.disableClickPropagation(div);
        const btn = document.createElement('a');
        btn.href = '#';
        btn.title = 'Toggle Fullscreen';
        btn.textContent = '⛶';
        btn.style.cssText = 'display:block;width:28px;height:28px;line-height:28px;text-align:center;font-size:15px;';
        btn.addEventListener('click', (e) => {
          e.preventDefault();
          const container = this.mapContainer;
          if (!container) return;
          if (document.fullscreenElement) {
            void document.exitFullscreen?.();
          } else {
            void container.requestFullscreen?.();
          }
        });
        div.appendChild(btn);
        return div;
      },
    });
    const ctrl = new FsCtrl();
    ctrl.addTo(this.map);
    this.controlsMap.set('fullscreen', ctrl);
  }

  private handleAddLocateControl(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const position = (kwargs.position as string) || 'topleft';
    const LocateCtrl = L.Control.extend({
      options: { position: this.convertPosition(position) },
      onAdd: () => {
        const div = L.DomUtil.create('div', 'leaflet-bar anymap-leaflet-locate');
        L.DomEvent.disableClickPropagation(div);
        const btn = document.createElement('a');
        btn.href = '#';
        btn.title = 'Locate Me';
        btn.textContent = '◎';
        btn.style.cssText = 'display:block;width:28px;height:28px;line-height:28px;text-align:center;font-size:15px;';
        btn.addEventListener('click', (e) => {
          e.preventDefault();
          if (navigator.geolocation && this.map) {
            navigator.geolocation.getCurrentPosition((pos) => {
              this.map?.flyTo([pos.coords.latitude, pos.coords.longitude], 14);
            });
          }
        });
        div.appendChild(btn);
        return div;
      },
    });
    const ctrl = new LocateCtrl();
    ctrl.addTo(this.map);
    this.controlsMap.set('locate', ctrl);
  }

  private handleAddMinimapControl(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const position = (kwargs.position as string) || 'bottomright';
    const width = Number(kwargs.width ?? 150);
    const height = Number(kwargs.height ?? 150);
    const zoomOffset = Number(kwargs.zoomOffset ?? -5);
    const mainMap = this.map;

    const MinimapCtrl = L.Control.extend({
      options: { position: this.convertPosition(position) },
      onAdd: () => {
        const div = L.DomUtil.create('div', 'anymap-leaflet-minimap');
        div.style.cssText = `width:${width}px;height:${height}px;border:2px solid #fff;box-shadow:0 2px 6px rgba(0,0,0,0.3);border-radius:4px;overflow:hidden;`;
        L.DomEvent.disableClickPropagation(div);
        setTimeout(() => {
          if (!this.map) return;
          const mini = L.map(div, {
            center: mainMap.getCenter(),
            zoom: Math.max(0, mainMap.getZoom() + zoomOffset),
            zoomControl: false,
            attributionControl: false,
            dragging: false,
            scrollWheelZoom: false,
          });
          L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
            referrerPolicy: DEFAULT_REFERRER_POLICY,
          }).addTo(mini);
          const syncMini = () => {
            mini.setView(mainMap.getCenter(), Math.max(0, mainMap.getZoom() + zoomOffset), { animate: false });
          };
          mainMap.on('move', syncMini);
          this.minimapInstance = mini;
        }, 0);
        return div;
      },
    });
    const ctrl = new MinimapCtrl();
    ctrl.addTo(this.map);
    this.controlsMap.set('minimap', ctrl);
  }

  private handleGetVisibleFeatures(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const filterLayers = kwargs.layers as string[] | undefined;
    const bounds = this.map.getBounds();
    const visible: Feature[] = [];
    this.layersMap.forEach((layer, layerName) => {
      if (filterLayers && !filterLayers.includes(layerName)) return;
      if ('eachLayer' in layer && typeof (layer as L.LayerGroup).eachLayer === 'function') {
        (layer as L.LayerGroup).eachLayer((sub: L.Layer) => {
          const maybeGeo = sub as L.Layer & { feature?: Feature; getLatLng?: () => L.LatLng; getBounds?: () => L.LatLngBounds };
          if (!maybeGeo.feature) return;
          if (maybeGeo.getLatLng && bounds.contains(maybeGeo.getLatLng())) {
            visible.push(maybeGeo.feature);
          } else if (maybeGeo.getBounds && bounds.intersects(maybeGeo.getBounds())) {
            visible.push(maybeGeo.feature);
          }
        });
      }
    });
    const fc: FeatureCollection = { type: 'FeatureCollection', features: visible };
    this.model.set('_queried_features', { data: fc });
    this.model.save_changes();
  }

  protected override onSpatialSelection(
    geom: ScreenSelectionGeometry,
    targetLayers?: string[],
  ): void {
    if (!this.map) return;
    const [minX, minY, maxX, maxY] = geom.bbox;
    const allowed = targetLayers && targetLayers.length > 0 ? new Set(targetLayers) : null;
    const matched: Array<Record<string, unknown>> = [];

    this.layersMap.forEach((layer, layerId) => {
      if (allowed && !allowed.has(layerId)) return;
      const geoLayer = layer as unknown as {
        eachLayer?: (cb: (child: unknown) => void) => void;
      };
      if (typeof geoLayer.eachLayer !== 'function') return;
      geoLayer.eachLayer((child: unknown) => {
        const sub = child as {
          feature?: Feature;
          getLatLng?: () => L.LatLng;
          getBounds?: () => L.LatLngBounds;
        };
        if (!sub.feature || !this.map) return;
        const latlng =
          typeof sub.getLatLng === 'function'
            ? sub.getLatLng()
            : typeof sub.getBounds === 'function'
              ? sub.getBounds().getCenter()
              : null;
        if (!latlng) return;
        const pt = this.map.latLngToContainerPoint(latlng);
        const insideBox = pt.x >= minX && pt.x <= maxX && pt.y >= minY && pt.y <= maxY;
        if (!insideBox) return;
        if (geom.mode === 'lasso' && geom.polygon.length >= 3) {
          if (!pointInPolygon(pt.x, pt.y, geom.polygon)) return;
        }
        matched.push({
          type: 'Feature',
          layer: layerId,
          geometry: sub.feature.geometry,
          properties: { ...(sub.feature.properties || {}) },
        });
      });
    });

    this.setSelectedFeatures(matched);
  }

  // -------------------------------------------------------------------------
  // Cleanup
  // -------------------------------------------------------------------------

  destroy(): void {
    this.removeModelListeners();

    if (this.resizeDebounceTimer !== null) {
      window.clearTimeout(this.resizeDebounceTimer);
      this.resizeDebounceTimer = null;
    }

    if (this.resizeObserver) {
      this.resizeObserver.disconnect();
      this.resizeObserver = null;
    }

    if (this.drawCleanup) {
      this.drawCleanup();
      this.drawCleanup = null;
    }
    if (this.measureCleanup) {
      this.measureCleanup();
      this.measureCleanup = null;
    }
    this.clusterHandlers.forEach((off) => off());
    this.clusterHandlers.clear();
    if (this.minimapInstance) {
      this.minimapInstance.remove();
      this.minimapInstance = null;
    }

    this.markersMap.forEach((marker) => marker.remove());
    this.markersMap.clear();

    this.popupsMap.forEach((popup) => popup.remove());
    this.popupsMap.clear();

    this.layersMap.forEach((layer) => {
      if (this.map) {
        this.map.removeLayer(layer);
      }
    });
    this.layersMap.clear();

    this.controlsMap.forEach((control) => {
      if (this.map) {
        this.map.removeControl(control);
      }
    });
    this.controlsMap.clear();
    this.layerControl = null;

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
