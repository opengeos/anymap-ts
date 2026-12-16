/**
 * ArcGIS Maps SDK for JavaScript (4.x) renderer implementation for anymap-ts.
 *
 * Supports both 2D `MapView` and 3D `SceneView`, ArcGIS Portal `WebMap`/
 * `WebScene` items, `FeatureLayer`, `MapImageLayer`, `TileLayer`,
 * `WebTileLayer`, `WMSLayer`, `VectorTileLayer`, `GeoJSONLayer`, `GraphicsLayer`
 * markers, and native Esri widgets (`Legend`, `LayerList`, `BasemapGallery`,
 * `Search`).
 */

import { BaseMapRenderer } from '../core/BaseMapRenderer';
import { AnymapLayerControl, type LayerControlEntry } from '../core/LayerControl';
import {
  createErrorBanner,
  createLegendPanel,
  normalizeCornerPosition,
} from '../core/overlayUi';
import { mercatorToLngLat } from '../utils/geo';
import { escapeHtml } from '../utils/html';
import type { MapWidgetModel } from '../types/anywidget';
import type {
  ArcGISExtent,
  ArcGISGraphicsLayer,
  ArcGISHandle,
  ArcGISLayer,
  ArcGISMapInstance,
  ArcGISModules,
  ArcGISViewInstance,
} from '../types/arcgis';
import { loadArcGIS } from './arcgisLoader';

/**
 * Convert an ArcGIS Extent (Web Mercator meters or WGS84 degrees) to `[west, south, east, north]` degrees.
 */
export function extentToLngLatBounds(ext: ArcGISExtent): [number, number, number, number] {
  const wkid = ext.spatialReference?.wkid;
  const isWebMercator =
    wkid === 102100 ||
    wkid === 102113 ||
    wkid === 3857 ||
    (wkid === undefined &&
      (Math.abs(ext.xmin) > 180 ||
        Math.abs(ext.xmax) > 180 ||
        Math.abs(ext.ymin) > 90 ||
        Math.abs(ext.ymax) > 90));
  if (!isWebMercator) {
    return [ext.xmin, ext.ymin, ext.xmax, ext.ymax];
  }
  const [west, south] = mercatorToLngLat(ext.xmin, ext.ymin, true);
  const [east, north] = mercatorToLngLat(ext.xmax, ext.ymax, true);
  return [west, south, east, north];
}

/**
 * Convert standard XYZ `{z}/{x}/{y}` template into Esri WebTileLayer `{level}/{col}/{row}`.
 */
export function xyzToArcGISTemplate(url: string): string {
  return url
    .replace(/\{z\}/gi, '{level}')
    .replace(/\{x\}/gi, '{col}')
    .replace(/\{y\}/gi, '{row}')
    .replace(/\{s\}/gi, '{subDomain}');
}

/**
 * Convert anymap-ts corner names (`top-right`, etc.) to Esri UI positions.
 */
function normalizeUiPosition(pos: unknown, fallback = 'top-right'): string {
  return normalizeCornerPosition(pos, fallback, ['manual']);
}

/**
 * Renderer for ArcGIS Maps SDK for JavaScript.
 */
export class ArcGISRenderer extends BaseMapRenderer<ArcGISViewInstance> {
  private esri: ArcGISModules | null = null;
  private esriMap: ArcGISMapInstance | null = null;
  private graphicsLayer: ArcGISGraphicsLayer | null = null;
  private trackedLayers: globalThis.Map<string, ArcGISLayer> = new globalThis.Map();
  private blobUrls: globalThis.Map<string, string> = new globalThis.Map();
  private markersMap: globalThis.Map<string, Record<string, unknown>> = new globalThis.Map();
  private uiWidgets: globalThis.Map<string, { component: unknown; destroy(): void }> = new globalThis.Map();
  private layerControl: AnymapLayerControl | null = null;
  private handles: ArcGISHandle[] = [];
  private isSyncingFromMap = false;
  private isDestroyed = false;

  constructor(model: MapWidgetModel, el: HTMLElement) {
    super(model, el);
    this.registerMethods();
  }

  async initialize(): Promise<void> {
    this.createMapContainer();
    if (this.mapContainer) {
      this.mapContainer.classList.add('anymap-arcgis-container');
    }

    const theme = String(this.model.get('theme') || 'light') === 'dark' ? 'dark' : 'light';
    const sdkVersion = String(this.model.get('sdk_version') || '').trim() || undefined;
    try {
      this.esri = await loadArcGIS({ version: sdkVersion, theme });
    } catch (err) {
      if (this.isDestroyed) return;
      const msg = err instanceof Error ? err.message : String(err);
      this.renderErrorBanner(msg);
      this.sendEvent('error', { message: msg });
      return;
    }

    if (this.isDestroyed || !this.mapContainer) return;

    const apiKey = String(this.model.get('api_key') || '').trim();
    if (apiKey) {
      this.esri.esriConfig.apiKey = apiKey;
    }
    const portalUrl = String(this.model.get('portal_url') || '').trim();
    if (portalUrl) {
      this.esri.esriConfig.portalUrl = portalUrl;
    }

    this.map = this.createMap();
    this.setupViewEvents();
    // Queue initial trait calls before subscribing to live updates so updates
    // arriving during view.when() cannot overtake initial layer creation.
    this.processJsCalls();
    this.setupModelListeners();

    try {
      await this.map.when();
    } catch (err) {
      if (this.isDestroyed) return;
      this.removeModelListeners();
      const msg = err instanceof Error ? err.message : String(err);
      this.renderErrorBanner(msg);
      this.sendEvent('error', { message: msg });
      return;
    }
    if (this.isDestroyed || !this.map) return;

    this.isMapReady = true;
    this.processPendingCalls();
    this.processJsCalls();
    await this.flushCallQueue();
    if (this.isDestroyed || !this.map) return;

    this.syncCameraToModel(false);
    this.sendEvent('load', {});
  }

  protected createMap(): ArcGISViewInstance {
    if (!this.esri || !this.mapContainer) {
      throw new Error('ArcGIS SDK or container not initialized');
    }

    const isScene = Boolean(this.model.get('scene'));
    const basemap = String(this.model.get('basemap') || 'topo-vector');
    const ground = String(this.model.get('ground') || (isScene ? 'world-elevation' : ''));
    const webmapId = String(this.model.get('webmap_id') || '').trim();
    const center = (this.model.get('center') as [number, number]) || [0, 0];
    const zoom = Number(this.model.get('zoom') ?? 2);

    if (webmapId && isScene && this.esri.WebScene) {
      this.esriMap = new this.esri.WebScene({ portalItem: { id: webmapId } });
    } else if (webmapId && this.esri.WebMap) {
      this.esriMap = new this.esri.WebMap({ portalItem: { id: webmapId } });
    } else {
      const mapProps: Record<string, unknown> = { basemap };
      if (ground) mapProps.ground = ground;
      this.esriMap = new this.esri.Map(mapProps);
    }

    const viewProps: Record<string, unknown> = {
      container: this.mapContainer,
      map: this.esriMap,
      center: [Number(center[0] ?? 0), Number(center[1] ?? 0)],
      zoom,
    };

    if (isScene && this.esri.SceneView) {
      const tilt = Number(this.model.get('tilt') ?? 0);
      const heading = Number(this.model.get('heading') ?? 0);
      if (tilt > 0 || heading !== 0) {
        viewProps.camera = {
          position: {
            longitude: Number(center[0] ?? 0),
            latitude: Number(center[1] ?? 0),
            z: Math.max(500, 40_000_000 / Math.pow(2, zoom)),
          },
          tilt,
          heading,
        };
      }
      return new this.esri.SceneView(viewProps);
    }
    return new this.esri.MapView(viewProps);
  }

  private setupViewEvents(): void {
    if (!this.map) return;

    this.handles.push(
      this.map.on('click', (event) => {
        const pt = event.mapPoint as { longitude?: number; latitude?: number } | undefined;
        if (!pt || typeof pt.longitude !== 'number' || typeof pt.latitude !== 'number') return;
        this.model.set('clicked', { lng: pt.longitude, lat: pt.latitude });
        this.sendEvent('click', { lngLat: [pt.longitude, pt.latitude] });
        this.model.save_changes();
      }),
    );

    this.handles.push(
      this.map.watch('stationary', (isStationary) => {
        if (isStationary) {
          this.syncCameraToModel(true);
        }
      }),
    );
  }

  private syncCameraToModel(emitMoveEnd: boolean): void {
    if (!this.map || this.isDestroyed) return;
    this.isSyncingFromMap = true;
    try {
      const centerPt = this.map.center;
      let centerArr: [number, number] | undefined;
      if (
        centerPt &&
        typeof centerPt.longitude === 'number' &&
        typeof centerPt.latitude === 'number'
      ) {
        centerArr = [centerPt.longitude, centerPt.latitude];
        this.model.set('current_center', centerArr);
      }
      if (typeof this.map.zoom === 'number' && Number.isFinite(this.map.zoom)) {
        this.model.set('current_zoom', this.map.zoom);
      }
      const ext = this.map.extent;
      let boundsArr: [number, number, number, number] | undefined;
      if (ext && typeof ext.xmin === 'number' && typeof ext.xmax === 'number') {
        boundsArr = extentToLngLatBounds(ext);
        this.model.set('current_bounds', boundsArr);
        this.model.set('viewport_bounds', boundsArr);
      }
      this.model.save_changes();

      if (emitMoveEnd && centerArr) {
        this.sendEvent('moveend', {
          center: centerArr,
          zoom: this.map.zoom,
          bounds: boundsArr,
        });
      }
    } finally {
      this.isSyncingFromMap = false;
    }
  }

  protected override setupModelListeners(): void {
    super.setupModelListeners();
    const onBasemap = (): void => {
      if (!this.esriMap) return;
      const bm = String(this.model.get('basemap') || 'topo-vector');
      this.esriMap.basemap = bm;
    };
    this.model.on('change:basemap', onBasemap);
    this.modelListeners.push(() => this.model.off('change:basemap', onBasemap));
  }

  protected onCenterChange(): void {
    if (!this.map || this.isSyncingFromMap) return;
    const c = this.model.get('center') as [number, number];
    if (Array.isArray(c) && c.length >= 2) {
      this.runDetached('onCenterChange', this.map.goTo({ center: [Number(c[0]), Number(c[1])] }));
    }
  }

  protected onZoomChange(): void {
    if (!this.map || this.isSyncingFromMap) return;
    const z = Number(this.model.get('zoom'));
    if (Number.isFinite(z)) {
      this.runDetached('onZoomChange', this.map.goTo({ zoom: z }));
    }
  }

  protected onStyleChange(): void {
    if (!this.esriMap) return;
    const s = this.model.get('style');
    if (typeof s === 'string' && s.trim()) {
      this.esriMap.basemap = s.trim();
    }
  }

  // -------------------------------------------------------------------------
  // Method Registry
  // -------------------------------------------------------------------------

  private registerMethods(): void {
    this.registerMethod('setCenter', this.handleSetCenter.bind(this));
    this.registerMethod('setZoom', this.handleSetZoom.bind(this));
    this.registerMethod('flyTo', this.handleFlyTo.bind(this));
    this.registerMethod('fitBounds', this.handleFitBounds.bind(this));
    this.registerMethod('setBasemap', this.handleSetBasemap.bind(this));

    this.registerMethod('addTileLayer', this.handleAddTileLayer.bind(this));
    this.registerMethod('addFeatureLayer', this.handleAddFeatureLayer.bind(this));
    this.registerMethod('addMapImageLayer', this.handleAddMapImageLayer.bind(this));
    this.registerMethod('addTileServiceLayer', this.handleAddTileServiceLayer.bind(this));
    this.registerMethod('addVectorTileLayer', this.handleAddVectorTileLayer.bind(this));
    this.registerMethod('addWmsLayer', this.handleAddWmsLayer.bind(this));
    this.registerMethod('addGeoJSON', this.handleAddGeoJSON.bind(this));

    this.registerMethod('addMarker', this.handleAddMarker.bind(this));
    this.registerMethod('removeMarker', this.handleRemoveMarker.bind(this));

    this.registerMethod('setVisibility', this.handleSetVisibility.bind(this));
    this.registerMethod('setOpacity', this.handleSetOpacity.bind(this));
    this.registerMethod('removeLayer', this.handleRemoveLayer.bind(this));

    this.registerMethod('addLayerControl', this.handleAddLayerControl.bind(this));
    this.registerMethod('removeLayerControl', () => this.handleRemoveControl(['layer-control'], {}));
    this.registerMethod('addLegend', this.handleAddLegend.bind(this));
    this.registerMethod('addBasemapGallery', this.handleAddBasemapGallery.bind(this));
    this.registerMethod('addSearchControl', this.handleAddSearchControl.bind(this));
    this.registerMethod('removeControl', this.handleRemoveControl.bind(this));
  }

  // -------------------------------------------------------------------------
  // Camera & Basemap
  // -------------------------------------------------------------------------

  private handleSetCenter(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const lng = Number(args[0] ?? kwargs.lng ?? 0);
    const lat = Number(args[1] ?? kwargs.lat ?? 0);
    this.runDetached('setCenter', this.map.goTo({ center: [lng, lat] }));
  }

  private handleSetZoom(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const zoom = Number(args[0] ?? kwargs.zoom ?? 2);
    this.runDetached('setZoom', this.map.goTo({ zoom }));
  }

  private handleFlyTo(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const lng = Number(args[0] ?? kwargs.lng ?? 0);
    const lat = Number(args[1] ?? kwargs.lat ?? 0);
    const target: Record<string, unknown> = { center: [lng, lat] };
    if (kwargs.zoom !== undefined && kwargs.zoom !== null) target.zoom = Number(kwargs.zoom);
    if (kwargs.heading !== undefined && kwargs.heading !== null) target.heading = Number(kwargs.heading);
    if (kwargs.tilt !== undefined && kwargs.tilt !== null) target.tilt = Number(kwargs.tilt);
    const duration = kwargs.duration !== undefined ? Number(kwargs.duration) : 1200;
    this.runDetached('flyTo', this.map.goTo(target, { duration }));
  }

  private handleFitBounds(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const bounds = (args[0] || kwargs.bounds) as number[] | undefined;
    if (!Array.isArray(bounds) || bounds.length < 4) return;
    const extent = {
      type: 'extent',
      xmin: Number(bounds[0]),
      ymin: Number(bounds[1]),
      xmax: Number(bounds[2]),
      ymax: Number(bounds[3]),
      spatialReference: { wkid: 4326 },
    };
    this.runDetached('fitBounds', this.map.goTo(extent));
  }

  private handleSetBasemap(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.esriMap) return;
    const bm = String(args[0] ?? kwargs.basemap ?? 'topo-vector').trim();
    if (bm) this.esriMap.basemap = bm;
  }

  // -------------------------------------------------------------------------
  // Layers
  // -------------------------------------------------------------------------

  private registerLayer(id: string, layer: ArcGISLayer): void {
    if (!this.esriMap) return;
    this.handleRemoveLayer([id], {});
    this.esriMap.add(layer);
    this.trackedLayers.set(id, layer);
    this.refreshLayerControl();
  }

  private handleAddTileLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.esri) return;
    const url = String(args[0] ?? kwargs.url ?? '');
    if (!url) return;
    const id = String(kwargs.name || kwargs.id || `tile-${Date.now()}`);
    const urlTemplate = xyzToArcGISTemplate(url);
    const layerProps: Record<string, unknown> = {
      id,
      title: id,
      urlTemplate,
      opacity: kwargs.opacity !== undefined ? Number(kwargs.opacity) : 1.0,
      visible: kwargs.visible !== false,
      copyright: String(kwargs.attribution || ''),
    };
    if (urlTemplate.includes('{subDomain}')) {
      layerProps.subDomains = Array.isArray(kwargs.subDomains)
        ? kwargs.subDomains.map(String)
        : ['a', 'b', 'c'];
    }
    const layer = new this.esri.WebTileLayer(layerProps);
    this.registerLayer(id, layer);
  }

  private handleAddFeatureLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.esri) return;
    const url = String(args[0] ?? kwargs.url ?? '');
    if (!url) return;
    const id = String(kwargs.name || kwargs.id || `feature-${Date.now()}`);
    const props: Record<string, unknown> = {
      id,
      title: String(kwargs.title || id),
      url,
      opacity: kwargs.opacity !== undefined ? Number(kwargs.opacity) : 1.0,
      visible: kwargs.visible !== false,
    };
    if (kwargs.definitionExpression) props.definitionExpression = String(kwargs.definitionExpression);
    if (Array.isArray(kwargs.outFields)) props.outFields = kwargs.outFields;
    if (kwargs.renderer && typeof kwargs.renderer === 'object') props.renderer = kwargs.renderer;
    if (kwargs.popupTemplate && typeof kwargs.popupTemplate === 'object') {
      props.popupTemplate = kwargs.popupTemplate;
    }
    const layer = new this.esri.FeatureLayer(props);
    this.registerLayer(id, layer);
  }

  private handleAddMapImageLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.esri?.MapImageLayer) return;
    const url = String(args[0] ?? kwargs.url ?? '');
    if (!url) return;
    const id = String(kwargs.name || kwargs.id || `mapimage-${Date.now()}`);
    const layer = new this.esri.MapImageLayer({
      id,
      title: String(kwargs.title || id),
      url,
      opacity: kwargs.opacity !== undefined ? Number(kwargs.opacity) : 1.0,
      visible: kwargs.visible !== false,
    });
    this.registerLayer(id, layer);
  }

  private handleAddTileServiceLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.esri?.TileLayer) return;
    const url = String(args[0] ?? kwargs.url ?? '');
    if (!url) return;
    const id = String(kwargs.name || kwargs.id || `tileservice-${Date.now()}`);
    const layer = new this.esri.TileLayer({
      id,
      title: String(kwargs.title || id),
      url,
      opacity: kwargs.opacity !== undefined ? Number(kwargs.opacity) : 1.0,
      visible: kwargs.visible !== false,
    });
    this.registerLayer(id, layer);
  }

  private handleAddVectorTileLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.esri?.VectorTileLayer) return;
    const url = String(args[0] ?? kwargs.url ?? '');
    if (!url) return;
    const id = String(kwargs.name || kwargs.id || `vectortile-${Date.now()}`);
    const layer = new this.esri.VectorTileLayer({
      id,
      title: String(kwargs.title || id),
      url,
      opacity: kwargs.opacity !== undefined ? Number(kwargs.opacity) : 1.0,
      visible: kwargs.visible !== false,
    });
    this.registerLayer(id, layer);
  }

  private handleAddWmsLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.esri?.WMSLayer) return;
    const url = String(args[0] ?? kwargs.url ?? '');
    if (!url) return;
    const id = String(kwargs.name || kwargs.id || `wms-${Date.now()}`);
    const sublayers = Array.isArray(kwargs.layers)
      ? (kwargs.layers as string[]).map((name) => ({ name }))
      : typeof kwargs.layers === 'string' && kwargs.layers
        ? kwargs.layers.split(',').map((name) => ({ name: name.trim() }))
        : undefined;
    const layer = new this.esri.WMSLayer({
      id,
      title: String(kwargs.title || id),
      url,
      ...(sublayers ? { sublayers } : {}),
      opacity: kwargs.opacity !== undefined ? Number(kwargs.opacity) : 1.0,
      visible: kwargs.visible !== false,
    });
    this.registerLayer(id, layer);
  }

  private handleAddGeoJSON(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.esri) return;
    const data = kwargs.data as Record<string, unknown> | undefined;
    if (!data) return;
    const id = String(kwargs.name || kwargs.id || `geojson-${Date.now()}`);

    const blob = new Blob([JSON.stringify(data)], { type: 'application/geo+json' });
    const blobUrl = URL.createObjectURL(blob);

    const props: Record<string, unknown> = {
      id,
      title: String(kwargs.title || id),
      url: blobUrl,
      opacity: kwargs.opacity !== undefined ? Number(kwargs.opacity) : 0.85,
      visible: kwargs.visible !== false,
    };
    if (kwargs.renderer && typeof kwargs.renderer === 'object') {
      props.renderer = kwargs.renderer;
    }
    if (kwargs.popupProperties !== false) {
      const content =
        Array.isArray(kwargs.popupProperties) && kwargs.popupProperties.length > 0
          ? [
              {
                type: 'fields',
                fieldInfos: kwargs.popupProperties.map((fieldName) => ({
                  fieldName: String(fieldName),
                })),
              },
            ]
          : [{ type: 'fields' }];
      props.popupTemplate = {
        title: escapeHtml(id),
        content,
      };
    }

    const layer = new this.esri.GeoJSONLayer(props);
    this.registerLayer(id, layer);
    this.blobUrls.set(id, blobUrl);

    if (kwargs.fitBounds !== false && layer.when && this.map) {
      const viewRef = this.map;
      this.runDetached(
        'fitGeoJSON',
        layer.when().then(() => {
          if (!this.isDestroyed && layer.fullExtent) {
            return viewRef.goTo(layer.fullExtent);
          }
          return undefined;
        }),
      );
    }
  }

  // -------------------------------------------------------------------------
  // Markers
  // -------------------------------------------------------------------------

  private ensureGraphicsLayer(): ArcGISGraphicsLayer | null {
    if (this.graphicsLayer) return this.graphicsLayer;
    if (!this.esri || !this.esriMap) return null;
    this.graphicsLayer = new this.esri.GraphicsLayer({ id: '__anymap_markers', title: 'Markers' });
    this.esriMap.add(this.graphicsLayer);
    return this.graphicsLayer;
  }

  private handleAddMarker(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.esri) return;
    const gl = this.ensureGraphicsLayer();
    if (!gl) return;
    const id = String(kwargs.id || `marker-${Date.now()}`);
    this.handleRemoveMarker([id], {});

    const lng = Number(kwargs.lng ?? 0);
    const lat = Number(kwargs.lat ?? 0);
    const color = String(kwargs.color || '#ef4444');
    const title = String(kwargs.title || 'Marker');
    const popupText = kwargs.popup !== undefined && kwargs.popup !== null ? String(kwargs.popup) : '';

    const graphic = new this.esri.Graphic({
      geometry: { type: 'point', longitude: lng, latitude: lat },
      symbol: {
        type: 'simple-marker',
        color,
        size: Number(kwargs.size ?? 10),
        outline: { color: '#ffffff', width: 1.5 },
      },
      attributes: { id, title },
      ...(popupText
        ? {
            popupTemplate: {
              title: escapeHtml(title),
              content: escapeHtml(popupText),
            },
          }
        : {}),
    });
    gl.add(graphic);
    this.markersMap.set(id, graphic);
  }

  private handleRemoveMarker(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(args[0] ?? kwargs.id ?? '');
    const existing = this.markersMap.get(id);
    if (existing && this.graphicsLayer) {
      this.graphicsLayer.remove(existing);
    }
    this.markersMap.delete(id);
  }

  // -------------------------------------------------------------------------
  // Layer Management
  // -------------------------------------------------------------------------

  private handleSetVisibility(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(args[0] ?? kwargs.id ?? kwargs.name ?? '');
    const visible = Boolean(args[1] ?? kwargs.visible ?? true);
    const layer = this.trackedLayers.get(id);
    if (layer) {
      layer.visible = visible;
      this.refreshLayerControl();
      return;
    }
    const marker = this.markersMap.get(id);
    if (marker) {
      marker.visible = visible;
    }
  }

  private handleSetOpacity(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(args[0] ?? kwargs.id ?? kwargs.name ?? '');
    const opacity = Math.max(0, Math.min(1, Number(args[1] ?? kwargs.opacity ?? 1)));
    const layer = this.trackedLayers.get(id);
    if (layer) {
      layer.opacity = opacity;
      this.refreshLayerControl();
    }
  }

  private handleRemoveLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(args[0] ?? kwargs.id ?? kwargs.name ?? '');
    const layer = this.trackedLayers.get(id);
    if (layer && this.esriMap) {
      this.esriMap.remove(layer);
    }
    this.trackedLayers.delete(id);
    const blobUrl = this.blobUrls.get(id);
    if (blobUrl) {
      URL.revokeObjectURL(blobUrl);
      this.blobUrls.delete(id);
    }
    this.refreshLayerControl();
  }

  // -------------------------------------------------------------------------
  // Native Esri UI Widgets
  // -------------------------------------------------------------------------

  private mountUiWidget(
    key: string,
    widget: { destroy?(): void },
    position: string,
    expand: boolean,
  ): void {
    if (!this.map || !this.esri) return;
    this.handleRemoveControl([key], {});
    const wrapped = expand && this.esri.Expand
      ? new this.esri.Expand({ view: this.map, content: widget })
      : null;
    const component = wrapped ?? widget;
    this.map.ui.add(component, position);
    this.uiWidgets.set(key, {
      component,
      destroy: () => {
        if (wrapped) wrapped.destroy?.();
        widget.destroy?.();
      },
    });
  }

  private handleAddLayerControl(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    this.handleRemoveControl(['layer-control'], {});
    const pos = normalizeUiPosition(kwargs.position, 'top-right');
    const cornerPos = normalizeCornerPosition(pos, 'top-right');
    const theme = String(this.model.get('theme') || 'light') === 'dark' ? 'dark' : 'light';

    const lc = new AnymapLayerControl({
      title: 'Layers',
      position: cornerPos,
      collapsed: kwargs.collapsed !== undefined ? Boolean(kwargs.collapsed) : true,
      theme,
      positioned: false,
      className: 'anymap-arcgis-layer-control',
      filterLayers: Array.isArray(kwargs.layers) ? (kwargs.layers as string[]) : undefined,
      onToggle: (id, visible) => {
        this.handleSetVisibility([id, visible], {});
      },
      onOpacityChange: (id, opacity) => {
        this.handleSetOpacity([id, opacity], {});
      },
      onZoomTo: (id) => {
        const layer = this.trackedLayers.get(id) as (ArcGISLayer & { fullExtent?: unknown }) | undefined;
        if (layer?.fullExtent && this.map) {
          this.map.goTo(layer.fullExtent).catch(() => {});
        }
      },
      onRemove: (id) => {
        this.handleRemoveLayer([id], {});
      },
    });
    this.layerControl = lc;
    const el = lc.getElement();
    this.map.ui.add(el, pos);
    this.uiWidgets.set('layer-control', {
      component: el,
      destroy: () => {
        lc.destroy();
        if (this.layerControl === lc) {
          this.layerControl = null;
        }
      },
    });
    this.refreshLayerControl();
  }

  private refreshLayerControl(): void {
    if (!this.layerControl) return;
    const entries: LayerControlEntry[] = Array.from(this.trackedLayers.entries())
      .reverse()
      .map(([id, layer]) => {
        const typed = layer as ArcGISLayer & { title?: string; type?: string; fullExtent?: unknown };
        const layerType = String(typed.type || '').toLowerCase();
        const isRaster = layerType.includes('tile') || layerType.includes('wms') || layerType.includes('image');
        return {
          id,
          label: typed.title || id,
          visible: layer.visible !== false,
          opacity: typeof layer.opacity === 'number' ? layer.opacity : 1,
          hasOpacity: true,
          badge: layerType ? layerType.replace(/-/g, ' ') : 'Layer',
          symbol: isRaster ? 'raster' : 'vector',
          group: 'layer' as const,
          zoomable: Boolean(typed.fullExtent),
          removable: true,
        };
      });
    this.layerControl.update(entries);
  }

  private buildCustomLegendPanel(
    title: string,
    entries: Array<{ label: string; color: string }>,
  ): HTMLDivElement {
    return createLegendPanel({
      title,
      items: entries,
      className: 'anymap-legend anymap-arcgis-custom-legend',
      styleText:
        'background:rgba(255,255,255,0.94);color:#111827;padding:8px 12px;border-radius:6px;' +
        'box-shadow:0 2px 8px rgba(0,0,0,0.18);font:12px/1.4 system-ui,-apple-system,sans-serif;min-width:120px;',
      titleStyleText: 'font-weight:600;margin-bottom:6px;',
      rowStyleText: 'display:flex;align-items:center;gap:6px;margin:2px 0;',
      swatchStyleText: 'display:inline-block;width:12px;height:12px;border-radius:2px;flex-shrink:0;',
      defaultColor: '#888888',
    });
  }

  private handleAddLegend(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map || !this.esri?.Legend) return;
    const pos = normalizeUiPosition(kwargs.position, 'bottom-right');
    const key = String(kwargs.id || 'legend');

    // Render custom swatch panel when caller provides custom labels/colors/items
    const customEntries: Array<{ label: string; color: string }> = [];
    if (Array.isArray(kwargs.items)) {
      for (const raw of kwargs.items) {
        if (raw && typeof raw === 'object') {
          const obj = raw as Record<string, unknown>;
          customEntries.push({
            label: String(obj.label ?? ''),
            color: String(obj.color ?? '#3b82f6'),
          });
        }
      }
    } else if (kwargs.items && typeof kwargs.items === 'object') {
      for (const [label, color] of Object.entries(kwargs.items as Record<string, unknown>)) {
        customEntries.push({ label, color: String(color ?? '#3b82f6') });
      }
    } else if (Array.isArray(kwargs.labels)) {
      const colors = Array.isArray(kwargs.colors) ? kwargs.colors : [];
      for (let i = 0; i < kwargs.labels.length; i++) {
        customEntries.push({
          label: String(kwargs.labels[i] ?? ''),
          color: String(colors[i] ?? '#3b82f6'),
        });
      }
    }

    if (customEntries.length > 0) {
      const panel = this.buildCustomLegendPanel(String(kwargs.title || 'Legend'), customEntries);
      this.handleRemoveControl([key], {});
      if (Boolean(kwargs.collapsed) && this.esri.Expand) {
        const exp = new this.esri.Expand({ view: this.map, content: panel });
        this.map.ui.add(exp, pos);
        this.uiWidgets.set(key, {
          component: exp,
          destroy: () => {
            exp.destroy?.();
            panel.remove();
          },
        });
      } else {
        this.map.ui.add(panel, pos);
        this.uiWidgets.set(key, {
          component: panel,
          destroy: () => panel.remove(),
        });
      }
      return;
    }

    const widget = new this.esri.Legend({ view: this.map });
    this.mountUiWidget(key, widget, pos, Boolean(kwargs.collapsed));
  }

  private handleAddBasemapGallery(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map || !this.esri?.BasemapGallery) return;
    const pos = normalizeUiPosition(kwargs.position, 'top-right');
    const widget = new this.esri.BasemapGallery({ view: this.map });
    this.mountUiWidget('basemap-gallery', widget, pos, kwargs.collapsed !== false);
  }

  private handleAddSearchControl(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map || !this.esri?.Search) return;
    const pos = normalizeUiPosition(kwargs.position, 'top-right');
    const widget = new this.esri.Search({ view: this.map });
    this.mountUiWidget('search', widget, pos, false);
  }

  private handleRemoveControl(args: unknown[], kwargs: Record<string, unknown>): void {
    const key = String(args[0] ?? kwargs.id ?? kwargs.name ?? '');
    const existing = this.uiWidgets.get(key);
    if (existing) {
      if (this.map) {
        try {
          this.map.ui.remove(existing.component);
        } catch {
          // ignore UI removal errors so DOM/widget teardown still runs
        }
      }
      try {
        existing.destroy();
      } catch {
        // ignore teardown errors
      }
    }
    this.uiWidgets.delete(key);
  }

  private renderErrorBanner(message: string): void {
    if (!this.mapContainer) return;
    const banner = createErrorBanner({
      title: 'ArcGIS Maps SDK could not load',
      message,
      className: 'anymap-arcgis-error',
    });
    this.mapContainer.appendChild(banner);
  }

  destroy(): void {
    this.isDestroyed = true;
    this.removeModelListeners();
    for (const h of this.handles) {
      try {
        h.remove();
      } catch {
        // ignore teardown errors
      }
    }
    this.handles = [];

    for (const url of this.blobUrls.values()) {
      URL.revokeObjectURL(url);
    }
    this.blobUrls.clear();
    this.trackedLayers.clear();
    this.markersMap.clear();
    this.graphicsLayer = null;

    for (const entry of this.uiWidgets.values()) {
      try {
        entry.destroy();
      } catch {
        // ignore teardown errors
      }
    }
    this.uiWidgets.clear();

    if (this.map) {
      try {
        this.map.destroy();
      } catch {
        // ignore teardown errors
      }
      this.map = null;
    }
    this.esriMap = null;

    if (this.mapContainer) {
      this.mapContainer.remove();
      this.mapContainer = null;
    }
  }
}
