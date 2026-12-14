/**
 * Microsoft Azure Maps Web SDK v3 renderer implementation.
 */

import { BaseMapRenderer } from '../core/BaseMapRenderer';
import {
  AnymapLayerControl,
  type LayerControlEntry,
  type LayerSymbolKind,
} from '../core/LayerControl';
import {
  createLegendPanel,
  normalizeCornerPosition,
} from '../core/overlayUi';
import { sanitizeCssColor } from '../utils/html';
import type { MapWidgetModel } from '../types/anywidget';
import type {
  AtlasControl,
  AtlasDataSource,
  AtlasHtmlMarker,
  AtlasLayer,
  AtlasMap,
  AtlasNamespace,
  AtlasPopup,
} from '../types/azuremaps';
import { loadAzureMapsSdk } from './azureMapsLoader';
import './azuremaps.css';

export const AZURE_MAPS_STYLES = [
  'road',
  'road_shaded_relief',
  'grayscale_light',
  'grayscale_dark',
  'night',
  'satellite',
  'satellite_road_labels',
  'high_contrast_dark',
  'high_contrast_light',
  'blank',
  'blank_accessible',
] as const;

const AZURE_KEY_HELP =
  'Set the AZURE_MAPS_KEY environment variable or pass subscription_key="..." to initialize Microsoft Azure Maps Web SDK v3 (styles: road, night, satellite, grayscale_dark, road_shaded_relief, live traffic, and weather radar).';

interface ManagedLayerEntry {
  id: string;
  kind: 'tile' | 'geojson' | 'heatmap' | 'weather';
  visible: boolean;
  opacity?: number;
  source?: AtlasDataSource;
  layers: AtlasLayer[];
  clickHandlers?: Array<{ layer: AtlasLayer; handler: (e: Record<string, unknown>) => void }>;
}

interface LegendItem {
  label: string;
  color: string;
}

interface LegendConfig {
  id: string;
  title: string;
  items: LegendItem[];
  position: string;
}

function createSafePopupElement(title: string, body: string): HTMLDivElement {
  const wrapper = document.createElement('div');
  wrapper.className = 'anymap-azuremaps-popup';
  if (title) {
    const strong = document.createElement('strong');
    strong.textContent = title;
    wrapper.appendChild(strong);
  }
  if (body && body !== title) {
    const div = document.createElement('div');
    div.textContent = body;
    wrapper.appendChild(div);
  }
  return wrapper;
}

export class AzureMapsRenderer extends BaseMapRenderer<AtlasMap> {
  private atlas: AtlasNamespace | null = null;
  private rootEl: HTMLDivElement | null = null;
  private canvasEl: HTMLDivElement | null = null;
  private noticeEl: HTMLDivElement | null = null;
  private resizeObserver: ResizeObserver | null = null;

  private managedLayers = new Map<string, ManagedLayerEntry>();
  private layerOrder: string[] = [];
  private markers = new Map<
    string,
    {
      marker: AtlasHtmlMarker;
      popup?: AtlasPopup;
      clickHandler?: (e: Record<string, unknown>) => void;
    }
  >();
  private nativeControls = new Map<string, AtlasControl>();
  private legends = new Map<string, LegendConfig>();
  private legendEls = new Map<string, HTMLDivElement>();
  private layerControl: AnymapLayerControl | null = null;
  private layerControlEl: HTMLDivElement | null = null;
  private sharedPopup: AtlasPopup | null = null;
  private isDestroyed = false;

  private subscriptionKey = '';
  private mapStyle = 'road';
  private sdkVersion = '3';
  private language = 'en-US';
  private view = 'Auto';

  constructor(model: MapWidgetModel, el: HTMLElement) {
    super(model, el);
    this.registerMethodHandlers();
  }

  private registerMethodHandlers(): void {
    this.registerMethod('addTileLayer', (_args, kwargs) => this.handleAddTileLayer(kwargs));
    this.registerMethod('addGeoJSON', (_args, kwargs) => this.handleAddGeoJSON(kwargs));
    this.registerMethod('addHeatmap', (_args, kwargs) => this.handleAddHeatmap(kwargs));
    this.registerMethod('addMarker', (_args, kwargs) => this.handleAddMarker(kwargs));
    this.registerMethod('removeMarker', (args) => this.handleRemoveMarker(String(args[0] ?? '')));
    this.registerMethod('setTraffic', (_args, kwargs) => this.handleSetTraffic(kwargs));
    this.registerMethod('addWeather', (_args, kwargs) => this.handleAddWeather(kwargs));
    this.registerMethod('setStyle', (args, kwargs) =>
      this.handleSetStyle(String(kwargs.style ?? args[0] ?? 'road'))
    );
    this.registerMethod('addControl', (_args, kwargs) => this.handleAddControl(kwargs));
    this.registerMethod('removeControl', (args) => this.handleRemoveControl(String(args[0] ?? '')));
    this.registerMethod('addLayerControl', (_args, kwargs) =>
      this.handleAddLayerControl(kwargs)
    );
    this.registerMethod('removeLayerControl', () => this.handleRemoveLayerControl());
    this.registerMethod('addLegend', (_args, kwargs) => this.handleAddLegend(kwargs));
    this.registerMethod('setVisibility', (args) =>
      this.handleSetVisibility(String(args[0] ?? ''), Boolean(args[1]))
    );
    this.registerMethod('setOpacity', (args) =>
      this.handleSetOpacity(String(args[0] ?? ''), Number(args[1]))
    );
    this.registerMethod('removeLayer', (args) => this.handleRemoveLayer(String(args[0] ?? '')));
    this.registerMethod('flyTo', (args, kwargs) => this.handleFlyTo(args, kwargs));
    this.registerMethod('fitBounds', (args, kwargs) => this.handleFitBounds(args, kwargs));
    this.registerMethod('setCenter', (args) => {
      const lng = Number(args[0]);
      const lat = Number(args[1]);
      if (this.map && Number.isFinite(lng) && Number.isFinite(lat)) {
        this.map.setCamera({ center: [lng, lat] });
      }
    });
    this.registerMethod('setZoom', (args) => {
      const z = Number(args[0]);
      if (this.map && Number.isFinite(z)) {
        this.map.setCamera({ zoom: z });
      }
    });
  }

  async initialize(): Promise<void> {
    this.createMapContainer();
    this.subscriptionKey = String(this.model.get('subscription_key') || '').trim();
    this.mapStyle = String(this.model.get('map_style') || this.model.get('style') || 'road').trim();
    this.sdkVersion = String(this.model.get('sdk_version') || '3').trim();
    this.language = String(this.model.get('language') || 'en-US').trim();
    this.view = String(this.model.get('view') || 'Auto').trim();

    this.rootEl = document.createElement('div');
    this.rootEl.className = 'anymap-azuremaps-root';

    this.canvasEl = document.createElement('div');
    this.canvasEl.className = 'anymap-azuremaps-canvas';
    this.rootEl.appendChild(this.canvasEl);
    this.mapContainer?.appendChild(this.rootEl);

    if (!this.subscriptionKey) {
      this.showNotice('Azure Maps subscription key required', AZURE_KEY_HELP);
      this.setupModelListeners();
      this.sendEvent('error', {
        backend: 'azuremaps',
        message: 'Missing AZURE_MAPS_KEY subscription key.',
      });
      return;
    }

    try {
      this.atlas = await loadAzureMapsSdk({ version: this.sdkVersion });
    } catch (err) {
      if (this.isDestroyed) return;
      this.showNotice(
        'Failed to load Azure Maps Web SDK',
        err instanceof Error ? err.message : String(err)
      );
      this.sendEvent('error', {
        backend: 'azuremaps',
        message: err instanceof Error ? err.message : String(err),
      });
      return;
    }

    if (this.isDestroyed || !this.canvasEl) {
      return;
    }

    this.map = this.createMap();
    this.setupModelListeners();
    this.setupResizeObserver();

    this.map.events.add('ready', () => {
      if (!this.map) return;
      this.isMapReady = true;
      this.processJsCalls();
      this.processPendingCalls();
      this.sendEvent('ready', { backend: 'azuremaps', style: this.mapStyle });
    });

    this.map.events.add('click', (e: Record<string, unknown>) => {
      const pos = e.position;
      if (Array.isArray(pos) && pos.length >= 2) {
        this.sendEvent('click', {
          lngLat: [Number(pos[0]), Number(pos[1])],
        });
      }
    });

    this.map.events.add('moveend', () => {
      if (!this.map) return;
      const cam = this.map.getCamera();
      this.sendEvent('moveend', {
        center: cam.center ?? null,
        zoom: cam.zoom ?? null,
        pitch: cam.pitch ?? null,
        bearing: cam.bearing ?? null,
        bounds: cam.bounds ?? null,
      });
    });
  }

  protected createMap(): AtlasMap {
    if (!this.atlas || !this.canvasEl) {
      throw new Error('Azure Maps SDK or canvas element is not ready.');
    }
    const centerRaw = this.model.get('center');
    const center: [number, number] =
      Array.isArray(centerRaw) && centerRaw.length >= 2
        ? [Number(centerRaw[0]), Number(centerRaw[1])]
        : [-122.33, 47.6];
    const zoom = Number(this.model.get('zoom') ?? 4);
    const pitch = Number(this.model.get('pitch') ?? 0);
    const bearing = Number(this.model.get('bearing') ?? 0);

    const mapOptions: Record<string, unknown> = {
      center,
      zoom: Number.isFinite(zoom) ? zoom : 4,
      pitch: Number.isFinite(pitch) ? pitch : 0,
      bearing: Number.isFinite(bearing) ? bearing : 0,
      style: this.mapStyle,
      language: this.language,
      view: this.view,
      showLogo: true,
      showFeedbackLink: false,
      preserveDrawingBuffer: true,
      authOptions: {
        authType: this.atlas.AuthenticationType.subscriptionKey,
        subscriptionKey: this.subscriptionKey,
      },
    };

    return new this.atlas.Map(this.canvasEl, mapOptions);
  }

  private showNotice(heading: string, detail: string): void {
    if (!this.rootEl) return;
    if (this.noticeEl) this.noticeEl.remove();
    const wrap = document.createElement('div');
    wrap.className = 'anymap-azuremaps-notice';
    const card = document.createElement('div');
    card.className = 'anymap-azuremaps-notice-card';
    const h3 = document.createElement('h3');
    h3.textContent = heading;
    const p = document.createElement('p');
    p.textContent = detail;
    card.appendChild(h3);
    card.appendChild(p);
    wrap.appendChild(card);
    this.rootEl.appendChild(wrap);
    this.noticeEl = wrap;
  }

  private setupResizeObserver(): void {
    if (!this.rootEl || typeof ResizeObserver === 'undefined') return;
    this.resizeObserver = new ResizeObserver(() => {
      this.map?.resize();
    });
    this.resizeObserver.observe(this.rootEl);
  }

  protected onCenterChange(): void {
    const center = this.model.get('center');
    if (this.map && Array.isArray(center) && center.length >= 2) {
      const lng = Number(center[0]);
      const lat = Number(center[1]);
      if (Number.isFinite(lng) && Number.isFinite(lat)) {
        this.map.setCamera({ center: [lng, lat] });
      }
    }
  }

  protected onZoomChange(): void {
    const z = Number(this.model.get('zoom'));
    if (this.map && Number.isFinite(z)) {
      this.map.setCamera({ zoom: z });
    }
  }

  protected onStyleChange(): void {
    const next = String(this.model.get('style') || '').trim();
    if (next && next !== this.mapStyle) {
      this.handleSetStyle(next);
    }
  }

  private handleSetStyle(style: string): void {
    if (!this.map) return;
    this.mapStyle = style;
    this.map.setStyle({ style });
  }

  private handleAddTileLayer(kwargs: Record<string, unknown>): void {
    if (!this.map || !this.atlas) return;
    const id = String(kwargs.name || `tile-${this.managedLayers.size + 1}`);
    const url = String(kwargs.url || '').trim();
    if (!url) return;

    this.handleRemoveLayer(id);
    const opacity = Number.isFinite(Number(kwargs.opacity)) ? Number(kwargs.opacity) : 1.0;
    const tileSize = Number.isFinite(Number(kwargs.tileSize)) ? Number(kwargs.tileSize) : 256;
    const minSourceZoom = Number.isFinite(Number(kwargs.minZoom)) ? Number(kwargs.minZoom) : 0;
    const maxSourceZoom = Number.isFinite(Number(kwargs.maxZoom)) ? Number(kwargs.maxZoom) : 22;
    const visible = kwargs.visible !== false;

    const tileLayer = new this.atlas.layer.TileLayer(
      {
        tileUrl: url,
        tileSize,
        minSourceZoom,
        maxSourceZoom,
        opacity,
        visible,
      },
      id
    );
    this.map.layers.add(tileLayer);
    this.registerManagedLayer({
      id,
      kind: 'tile',
      visible,
      layers: [tileLayer],
    });
  }

  private handleAddGeoJSON(kwargs: Record<string, unknown>): void {
    if (!this.map || !this.atlas) return;
    const id = String(kwargs.name || `geojson-${this.managedLayers.size + 1}`);
    const data = kwargs.data;
    if (!data || typeof data !== 'object') return;

    this.handleRemoveLayer(id);

    const cluster = Boolean(kwargs.cluster);
    const clusterRadius = Number.isFinite(Number(kwargs.clusterRadius))
      ? Number(kwargs.clusterRadius)
      : 45;
    const source = new this.atlas.source.DataSource(`${id}-src`, {
      cluster,
      clusterRadius,
    });
    source.add(data);
    this.map.sources.add(source);

    const fillColor = sanitizeCssColor(kwargs.fillColor, '#38bdf8');
    const fillOpacity = Number.isFinite(Number(kwargs.fillOpacity))
      ? Number(kwargs.fillOpacity)
      : 0.45;
    const strokeColor = sanitizeCssColor(kwargs.strokeColor, '#0284c7');
    const strokeWidth = Number.isFinite(Number(kwargs.strokeWidth))
      ? Number(kwargs.strokeWidth)
      : 2.0;
    const circleColor = sanitizeCssColor(kwargs.circleColor, '#ef4444');
    const circleRadius = Number.isFinite(Number(kwargs.circleRadius))
      ? Number(kwargs.circleRadius)
      : 6.0;
    const visible = kwargs.visible !== false;

    const polyLayer = new this.atlas.layer.PolygonLayer(source, `${id}-poly`, {
      fillColor,
      fillOpacity,
      visible,
      filter: ['any', ['==', ['geometry-type'], 'Polygon'], ['==', ['geometry-type'], 'MultiPolygon']],
    });
    const lineLayer = new this.atlas.layer.LineLayer(source, `${id}-line`, {
      strokeColor,
      strokeWidth,
      visible,
      filter: [
        'any',
        ['==', ['geometry-type'], 'LineString'],
        ['==', ['geometry-type'], 'MultiLineString'],
        ['==', ['geometry-type'], 'Polygon'],
        ['==', ['geometry-type'], 'MultiPolygon'],
      ],
    });
    const bubbleLayer = new this.atlas.layer.BubbleLayer(source, `${id}-pt`, {
      color: circleColor,
      radius: circleRadius,
      strokeColor: '#ffffff',
      strokeWidth: 1.5,
      visible,
      filter: ['any', ['==', ['geometry-type'], 'Point'], ['==', ['geometry-type'], 'MultiPoint']],
    });

    const layers: AtlasLayer[] = [polyLayer, lineLayer, bubbleLayer];
    this.map.layers.add(layers);

    const clickHandlers: Array<{ layer: AtlasLayer; handler: (e: Record<string, unknown>) => void }> = [];
    if (kwargs.popup !== false) {
      const bindClick = (layer: AtlasLayer) => {
        const handler = (e: Record<string, unknown>) => {
          if (!this.map || !this.atlas) return;
          const shapes = e.shapes as Array<{ getProperties?: () => Record<string, unknown> }> | undefined;
          const pos = e.position as [number, number] | undefined;
          if (!shapes || !shapes.length || !pos) return;
          const props = typeof shapes[0].getProperties === 'function' ? shapes[0].getProperties() : {};
          const label = String(props.name ?? props.NAME ?? props.title ?? id);
          const summary = Object.entries(props)
            .filter(([k, v]) => k !== 'name' && v !== null && v !== undefined && typeof v !== 'object')
            .slice(0, 4)
            .map(([k, v]) => `${k}: ${v}`)
            .join(' | ');
          if (!this.sharedPopup) {
            this.sharedPopup = new this.atlas.Popup({ pixelOffset: [0, -10] });
          }
          this.sharedPopup.setOptions({
            content: createSafePopupElement(label, summary),
            position: pos,
          });
          this.sharedPopup.open(this.map);
        };
        this.map?.events.add('click', layer, handler);
        clickHandlers.push({ layer, handler });
      };
      layers.forEach(bindClick);
    }

    this.registerManagedLayer({
      id,
      kind: 'geojson',
      visible,
      source,
      layers,
      clickHandlers,
    });
  }

  private handleAddHeatmap(kwargs: Record<string, unknown>): void {
    if (!this.map || !this.atlas) return;
    const id = String(kwargs.name || `heatmap-${this.managedLayers.size + 1}`);
    const data = kwargs.data;
    if (!data || typeof data !== 'object') return;

    this.handleRemoveLayer(id);
    const source = new this.atlas.source.DataSource(`${id}-src`);
    source.add(data);
    this.map.sources.add(source);

    const radius = Number.isFinite(Number(kwargs.radius)) ? Number(kwargs.radius) : 20;
    const opacity = Number.isFinite(Number(kwargs.opacity)) ? Number(kwargs.opacity) : 0.8;
    const intensity = Number.isFinite(Number(kwargs.intensity)) ? Number(kwargs.intensity) : 1.0;
    const visible = kwargs.visible !== false;

    const opts: Record<string, unknown> = {
      radius,
      opacity,
      intensity,
      visible,
    };
    if (typeof kwargs.weightProperty === 'string' && kwargs.weightProperty) {
      opts.weight = ['coalesce', ['to-number', ['get', kwargs.weightProperty]], 1];
    }

    const layer = new this.atlas.layer.HeatMapLayer(source, id, opts);
    this.map.layers.add(layer);
    this.registerManagedLayer({
      id,
      kind: 'heatmap',
      visible,
      source,
      layers: [layer],
    });
  }

  private handleAddMarker(kwargs: Record<string, unknown>): void {
    if (!this.map || !this.atlas) return;
    const id = String(kwargs.id || `marker-${this.markers.size + 1}`);
    const lng = Number(kwargs.lng);
    const lat = Number(kwargs.lat);
    if (!Number.isFinite(lng) || !Number.isFinite(lat)) return;

    this.handleRemoveMarker(id);

    const color = sanitizeCssColor(kwargs.color, '#0078d4');
    const title = String(kwargs.title || '');
    const popupText = String(kwargs.popup || '');
    const text = typeof kwargs.text === 'string' ? kwargs.text : undefined;
    const draggable = Boolean(kwargs.draggable);

    let popup: AtlasPopup | undefined;
    if (popupText || title) {
      popup = new this.atlas.Popup({
        content: createSafePopupElement(title, popupText),
        position: [lng, lat],
        pixelOffset: [0, -30],
      });
    }

    const marker = new this.atlas.HtmlMarker({
      position: [lng, lat],
      color,
      text,
      draggable,
      popup,
    });
    this.map.markers.add(marker);
    let clickHandler: ((e: Record<string, unknown>) => void) | undefined;
    if (popup) {
      clickHandler = () => {
        if (!this.map) return;
        if (typeof marker.togglePopup === 'function') {
          marker.togglePopup();
        } else {
          popup.open(this.map);
        }
      };
      this.map.events.add('click', marker, clickHandler);
    }
    this.markers.set(id, { marker, popup, clickHandler });
  }

  private handleRemoveMarker(id: string): void {
    const entry = this.markers.get(id);
    if (!entry || !this.map) return;
    if (entry.clickHandler) {
      this.map.events.remove('click', entry.marker, entry.clickHandler);
    }
    entry.popup?.close();
    this.map.markers.remove(entry.marker);
    this.markers.delete(id);
  }

  private handleSetTraffic(kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const flow = String(kwargs.flow || 'relative');
    const incidents = Boolean(kwargs.incidents);
    this.map.setTraffic({ flow, incidents });
  }

  private handleAddWeather(kwargs: Record<string, unknown>): void {
    if (!this.map || !this.atlas || !this.subscriptionKey) return;
    const layerType = kwargs.layer === 'infrared' ? 'microsoft.weather.infrared.main' : 'microsoft.weather.radar.main';
    const id = String(kwargs.name || `weather-${kwargs.layer || 'radar'}`);
    const opacity = Number.isFinite(Number(kwargs.opacity)) ? Number(kwargs.opacity) : 0.75;
    const tileUrl = `https://atlas.microsoft.com/map/tile?api-version=2.0&tilesetId=${layerType}&zoom={z}&x={x}&y={y}&subscription-key=${encodeURIComponent(this.subscriptionKey)}`;
    this.handleAddTileLayer({
      name: id,
      url: tileUrl,
      opacity,
      tileSize: 256,
      minZoom: 0,
      maxZoom: 15,
      visible: kwargs.visible !== false,
    });
  }

  private handleAddControl(kwargs: Record<string, unknown>): void {
    if (!this.map || !this.atlas) return;
    const type = String(kwargs.type || 'zoom').toLowerCase();
    const position = normalizeCornerPosition(kwargs.position, 'top-right');
    const key = `${type}-${position}`;
    this.handleRemoveControl(key);

    let ctrl: AtlasControl | null = null;
    if (type === 'zoom') {
      ctrl = new this.atlas.control.ZoomControl();
    } else if (type === 'compass') {
      ctrl = new this.atlas.control.CompassControl();
    } else if (type === 'pitch') {
      ctrl = new this.atlas.control.PitchControl();
    } else if (type === 'style') {
      const styles = Array.isArray(kwargs.mapStyles)
        ? kwargs.mapStyles
        : ['road', 'grayscale_light', 'grayscale_dark', 'night', 'satellite', 'satellite_road_labels'];
      ctrl = new this.atlas.control.StyleControl({ mapStyles: styles });
    } else if (type === 'scale' && this.atlas.control.ScaleControl) {
      ctrl = new this.atlas.control.ScaleControl();
    } else if (type === 'fullscreen' && this.atlas.control.FullscreenControl) {
      ctrl = new this.atlas.control.FullscreenControl();
    }

    if (ctrl) {
      this.map.controls.add(ctrl, { position });
      this.nativeControls.set(key, ctrl);
    }
  }

  private handleRemoveControl(key: string): void {
    const ctrl = this.nativeControls.get(key);
    if (!ctrl || !this.map) return;
    this.map.controls.remove(ctrl);
    this.nativeControls.delete(key);
  }

  private isDarkStyle(style: string): boolean {
    return (
      style === 'night' ||
      style === 'grayscale_dark' ||
      style === 'high_contrast_dark' ||
      style === 'satellite' ||
      style === 'satellite_road_labels'
    );
  }

  private handleAddLayerControl(kwargs: Record<string, unknown>): void {
    this.handleRemoveLayerControl();
    const position = normalizeCornerPosition(kwargs.position, 'top-right');
    const collapsed = kwargs.collapsed !== undefined ? Boolean(kwargs.collapsed) : false;

    if (!this.rootEl) return;
    const lc = new AnymapLayerControl({
      title: 'Layers',
      position,
      collapsed,
      theme: this.isDarkStyle(this.mapStyle) ? 'dark' : 'light',
      positioned: true,
      className: 'anymap-azuremaps-panel anymap-azuremaps-layer-control',
      filterLayers: Array.isArray(kwargs.layers) ? (kwargs.layers as string[]) : undefined,
      onToggle: (id, visible) => {
        this.handleSetVisibility(id, visible);
      },
      onOpacityChange: (id, opacity) => {
        this.handleSetOpacity(id, opacity);
      },
      onRemove: (id) => {
        this.handleRemoveLayer(id);
      },
    });
    this.layerControl = lc;
    this.layerControlEl = lc.getElement();
    this.rootEl.appendChild(this.layerControlEl);
    this.renderLayerControl();
  }

  private handleRemoveLayerControl(): void {
    if (this.layerControl) {
      this.layerControl.destroy();
      this.layerControl = null;
      this.layerControlEl = null;
    } else if (this.layerControlEl) {
      this.layerControlEl.remove();
      this.layerControlEl = null;
    }
  }

  private handleAddLegend(kwargs: Record<string, unknown>): void {
    const id = String(kwargs.id || 'legend');
    const title = String(kwargs.title || 'Legend');
    const position = normalizeCornerPosition(kwargs.position, 'bottom-right');
    const rawItems = Array.isArray(kwargs.items)
      ? (kwargs.items as Array<Record<string, unknown>>)
      : [];
    const items: LegendItem[] = rawItems.map((it) => ({
      label: String(it.label ?? ''),
      color: sanitizeCssColor(it.color, '#0078d4'),
    }));
    this.legends.set(id, { id, title, items, position });
    this.renderLegends();
  }

  private handleSetVisibility(id: string, visible: boolean): void {
    const entry = this.managedLayers.get(id);
    if (entry) {
      entry.visible = visible;
      entry.layers.forEach((l) => l.setOptions({ visible }));
      this.renderLayerControl();
      return;
    }
    const markerEntry = this.markers.get(id);
    if (markerEntry) {
      markerEntry.marker.setOptions({ visible });
      if (!visible) {
        markerEntry.popup?.close();
      }
    }
  }

  private handleSetOpacity(id: string, opacity: number): void {
    const entry = this.managedLayers.get(id);
    if (!entry || !Number.isFinite(opacity)) return;
    const clamped = Math.max(0, Math.min(1, opacity));
    entry.opacity = clamped;
    entry.layers.forEach((l) => {
      if (entry.kind === 'tile' || entry.kind === 'heatmap' || entry.kind === 'weather') {
        l.setOptions({ opacity: clamped });
      } else {
        l.setOptions({ fillOpacity: clamped, strokeOpacity: clamped, opacity: clamped });
      }
    });
    this.renderLayerControl();
  }

  private handleRemoveLayer(id: string): void {
    const entry = this.managedLayers.get(id);
    if (!entry || !this.map) return;
    if (entry.clickHandlers) {
      for (const { layer, handler } of entry.clickHandlers) {
        this.map.events.remove('click', layer, handler);
      }
    }
    this.map.layers.remove(entry.layers);
    if (entry.source) {
      this.map.sources.remove(entry.source);
    }
    this.managedLayers.delete(id);
    this.layerOrder = this.layerOrder.filter((k) => k !== id);
    this.renderLayerControl();
  }

  private handleFlyTo(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const opts: Record<string, unknown> = {
      type: 'fly',
      duration: Number.isFinite(Number(kwargs.duration)) ? Number(kwargs.duration) : 1200,
    };
    const lng = Number(kwargs.lng ?? args[0]);
    const lat = Number(kwargs.lat ?? args[1]);
    if (Number.isFinite(lng) && Number.isFinite(lat)) {
      opts.center = [lng, lat];
    }
    if (kwargs.zoom !== undefined && Number.isFinite(Number(kwargs.zoom))) {
      opts.zoom = Number(kwargs.zoom);
    }
    if (kwargs.pitch !== undefined && Number.isFinite(Number(kwargs.pitch))) {
      opts.pitch = Number(kwargs.pitch);
    }
    if (kwargs.bearing !== undefined && Number.isFinite(Number(kwargs.bearing))) {
      opts.bearing = Number(kwargs.bearing);
    }
    this.map.setCamera(opts);
  }

  private handleFitBounds(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const raw = (kwargs.bounds ?? args[0]) as unknown;
    if (!Array.isArray(raw) || raw.length < 4) return;
    const bounds = raw.slice(0, 4).map(Number);
    if (bounds.some((v) => !Number.isFinite(v))) return;
    const padding = Number.isFinite(Number(kwargs.padding)) ? Number(kwargs.padding) : 40;
    this.map.setCamera({ bounds, padding });
  }

  private registerManagedLayer(entry: ManagedLayerEntry): void {
    if (!this.managedLayers.has(entry.id)) {
      this.layerOrder.push(entry.id);
    }
    this.managedLayers.set(entry.id, entry);
    if (this.layerControl) {
      this.renderLayerControl();
    }
  }

  private azureLayerMeta(kind: ManagedLayerEntry['kind']): { symbol: LayerSymbolKind; badge: string } {
    switch (kind) {
      case 'geojson':
        return { symbol: 'vector', badge: 'GeoJSON' };
      case 'heatmap':
        return { symbol: 'heatmap', badge: 'Heatmap' };
      case 'weather':
        return { symbol: 'raster', badge: 'Weather' };
      default:
        return { symbol: 'raster', badge: 'Tile' };
    }
  }

  private renderLayerControl(): void {
    if (!this.layerControl) return;
    const items: LayerControlEntry[] = this.layerOrder
      .map((id) => this.managedLayers.get(id))
      .filter((entry): entry is ManagedLayerEntry => Boolean(entry))
      .reverse()
      .map((entry) => {
        const meta = this.azureLayerMeta(entry.kind);
        return {
          id: entry.id,
          label: entry.id,
          visible: entry.visible,
          opacity: entry.opacity ?? 1,
          hasOpacity: true,
          badge: meta.badge,
          symbol: meta.symbol,
          group: 'layer' as const,
          removable: true,
        };
      });
    this.layerControl.setTheme(this.isDarkStyle(this.mapStyle) ? 'dark' : 'light');
    this.layerControl.update(items);
  }

  private renderLegends(): void {
    if (!this.rootEl) return;
    for (const el of this.legendEls.values()) {
      el.remove();
    }
    this.legendEls.clear();

    for (const cfg of this.legends.values()) {
      const panel = createLegendPanel({
        title: cfg.title,
        items: cfg.items,
        className: `anymap-azuremaps-panel anymap-azuremaps-pos-${cfg.position}`,
        titleClassName: 'anymap-azuremaps-panel-title',
        rowClassName: 'anymap-azuremaps-legend-row',
        swatchClassName: 'anymap-azuremaps-legend-swatch',
        defaultColor: '#0078d4',
      });
      this.rootEl.appendChild(panel);
      this.legendEls.set(cfg.id, panel);
    }
  }

  destroy(): void {
    this.isDestroyed = true;
    this.pendingCalls = [];
    this.removeModelListeners();
    if (this.resizeObserver) {
      this.resizeObserver.disconnect();
      this.resizeObserver = null;
    }
    this.sharedPopup?.close();
    this.sharedPopup = null;
    if (this.map) {
      for (const entry of this.managedLayers.values()) {
        if (entry.clickHandlers) {
          for (const { layer, handler } of entry.clickHandlers) {
            this.map.events.remove('click', layer, handler);
          }
        }
      }
      for (const entry of this.markers.values()) {
        if (entry.clickHandler) {
          this.map.events.remove('click', entry.marker, entry.clickHandler);
        }
      }
      this.map.dispose();
      this.map = null;
    }
    this.managedLayers.clear();
    this.layerOrder = [];
    this.markers.clear();
    this.nativeControls.clear();
    this.handleRemoveLayerControl();
    for (const el of this.legendEls.values()) {
      el.remove();
    }
    this.legendEls.clear();
    if (this.noticeEl) {
      this.noticeEl.remove();
      this.noticeEl = null;
    }
    if (this.rootEl) {
      this.rootEl.remove();
      this.rootEl = null;
    }
    this.canvasEl = null;
  }
}
