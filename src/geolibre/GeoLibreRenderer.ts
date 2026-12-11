/**
 * GeoLibre iframe renderer implementation.
 *
 * Mounts a GeoLibre web app (https://web.geolibre.app/ by default, or a
 * self-hosted/local URL) inside an iframe with `?embed=1` and bridges
 * anymap-ts method calls and events over GeoLibre's postMessage protocol
 * (`geolibre:ready`, `geolibre:command`, `geolibre:result`,
 * `geolibre:load-project`, `geolibre:state`, `geolibre:event`).
 */

import { BaseMapRenderer } from '../core/BaseMapRenderer';
import type { MapWidgetModel } from '../types/anywidget';

export const DEFAULT_GEOLIBRE_APP_URL = 'https://web.geolibre.app/';

interface PendingCommand {
  resolve: (value: unknown) => void;
  reject: (reason: Error) => void;
  timer: ReturnType<typeof setTimeout>;
}

/**
 * Validate an http(s) or root-relative URL and return a parsed URL instance.
 */
export function parseGeoLibreAppUrl(appUrl: string, baseHref?: string): URL {
  const trimmed = (appUrl || DEFAULT_GEOLIBRE_APP_URL).trim();
  const base =
    baseHref ||
    (typeof window !== 'undefined' && window.location ? window.location.href : DEFAULT_GEOLIBRE_APP_URL);
  const url = new URL(trimmed || DEFAULT_GEOLIBRE_APP_URL, base);
  if (url.protocol !== 'http:' && url.protocol !== 'https:') {
    throw new Error(`GeoLibre app_url must use http or https protocol, got "${url.protocol}"`);
  }
  return url;
}

/**
 * Build the full GeoLibre iframe URL with embed and presentation query params.
 */
export function buildGeoLibreEmbedUrl(
  appUrl: string,
  options: {
    projectUrl?: string;
    initialData?: string[];
    layout?: string;
    maponly?: boolean;
    theme?: string;
    crs?: string;
    plugins?: string[];
    extraParams?: Record<string, string | number | boolean>;
  },
  baseHref?: string,
): { src: string; origin: string } {
  const url = parseGeoLibreAppUrl(appUrl, baseHref);

  url.searchParams.set('embed', '1');
  if (!options.extraParams || !('welcome' in options.extraParams)) {
    url.searchParams.set('welcome', '0');
  }

  if (options.projectUrl) {
    const projectParsed = parseGeoLibreAppUrl(options.projectUrl, baseHref);
    url.searchParams.set('url', projectParsed.href);
  }

  if (options.layout && options.layout !== 'full') {
    url.searchParams.set('layout', options.layout);
  }

  if (options.maponly) {
    url.searchParams.set('maponly', '1');
  }

  if (options.theme) {
    url.searchParams.set('theme', options.theme);
  }

  if (options.crs) {
    url.searchParams.set('crs', options.crs);
  }

  if (Array.isArray(options.plugins) && options.plugins.length > 0) {
    url.searchParams.set('plugin', options.plugins.join(','));
  }

  if (Array.isArray(options.initialData)) {
    for (const dataUrl of options.initialData) {
      if (typeof dataUrl === 'string' && dataUrl.trim()) {
        url.searchParams.append('data', dataUrl.trim());
      }
    }
  }

  if (options.extraParams && typeof options.extraParams === 'object') {
    for (const [key, value] of Object.entries(options.extraParams)) {
      if (!key || key === 'embed' || value === undefined || value === null) continue;
      if (typeof value === 'boolean') {
        url.searchParams.set(key, value ? '1' : '0');
      } else {
        url.searchParams.set(key, String(value));
      }
    }
  }

  return { src: url.href, origin: url.origin };
}

/**
 * Renderer for GeoLibre embedded in an iframe.
 */
export class GeoLibreRenderer extends BaseMapRenderer<HTMLIFrameElement> {
  private targetOrigin: string = '';
  private commandSeq: number = 0;
  private projectSeq: number = 0;
  private pendingCommands: Map<string, PendingCommand> = new Map();
  private layerNameToId: Map<string, string> = new Map();
  private messageListener: ((event: MessageEvent) => void) | null = null;
  private isDestroyed: boolean = false;
  private commandTimeoutMs: number = 30_000;

  constructor(model: MapWidgetModel, el: HTMLElement) {
    super(model, el);
    this.registerAllMethods();
  }

  /**
   * Register method handlers callable from Python via `call_js_method`.
   */
  private registerAllMethods(): void {
    // View / camera
    this.registerMethod('setCenter', this.handleSetCenter.bind(this));
    this.registerMethod('setZoom', this.handleSetZoom.bind(this));
    this.registerMethod('flyTo', this.handleFlyTo.bind(this));
    this.registerMethod('fitBounds', this.handleFitBounds.bind(this));
    this.registerMethod('setView', this.handleSetView.bind(this));
    this.registerMethod('zoomToLayer', this.handleZoomToLayer.bind(this));

    // Layers / data
    this.registerMethod('addGeoJSON', this.handleAddGeoJSON.bind(this));
    this.registerMethod('addTileLayer', this.handleAddTileLayer.bind(this));
    this.registerMethod('addBasemap', this.handleAddBasemap.bind(this));
    this.registerMethod('addCOGLayer', this.handleAddCOGLayer.bind(this));
    this.registerMethod('removeLayer', this.handleRemoveLayer.bind(this));
    this.registerMethod('setVisibility', this.handleSetVisibility.bind(this));
    this.registerMethod('setOpacity', this.handleSetOpacity.bind(this));
    this.registerMethod('setLayerStyle', this.handleSetLayerStyle.bind(this));
    this.registerMethod('setFilter', this.handleSetFilter.bind(this));
    this.registerMethod('setLabels', this.handleSetLabels.bind(this));

    // GeoLibre-specific
    this.registerMethod('loadProject', this.handleLoadProject.bind(this));
    this.registerMethod('setRenderer', this.handleSetRenderer.bind(this));
    this.registerMethod('setControlVisible', this.handleSetControlVisible.bind(this));
    this.registerMethod('callCommand', this.handleCallCommand.bind(this));
  }

  /**
   * Initialize the GeoLibre iframe widget.
   */
  async initialize(): Promise<void> {
    this.isDestroyed = false;
    this.createMapContainer();
    this.setupModelListeners();
    this.map = this.createMap();
    // Queue any calls already present on the model until geolibre:ready fires.
    this.processJsCalls();
  }

  /**
   * Create and mount the GeoLibre iframe.
   */
  protected createMap(): HTMLIFrameElement {
    const appUrl = (this.model.get('app_url') as string) || DEFAULT_GEOLIBRE_APP_URL;
    const projectUrl = (this.model.get('project_url') as string) || '';
    const initialData = (this.model.get('initial_data') as string[]) || [];
    const layout = (this.model.get('layout') as string) || '';
    const maponly = Boolean(this.model.get('maponly'));
    const theme = (this.model.get('theme') as string) || '';
    const crs = (this.model.get('crs') as string) || '';
    const plugins = (this.model.get('plugins') as string[]) || [];
    const extraParams =
      (this.model.get('extra_params') as Record<string, string | number | boolean>) || {};

    const { src, origin } = buildGeoLibreEmbedUrl(appUrl, {
      projectUrl,
      initialData,
      layout,
      maponly,
      theme,
      crs,
      plugins,
      extraParams,
    });
    this.targetOrigin = origin;

    const iframe = document.createElement('iframe');
    iframe.title = 'GeoLibre Map';
    iframe.allow = 'fullscreen; geolocation';
    iframe.style.cssText = 'width: 100%; height: 100%; border: 0; display: block;';

    this.messageListener = (event: MessageEvent) => this.handleWindowMessage(event);
    window.addEventListener('message', this.messageListener);

    iframe.src = src;
    this.mapContainer?.appendChild(iframe);
    return iframe;
  }

  /**
   * Handle inbound postMessage payloads from the GeoLibre iframe.
   */
  private handleWindowMessage(event: MessageEvent): void {
    if (this.isDestroyed || !this.map || !this.map.contentWindow) return;
    if (event.source !== this.map.contentWindow) return;
    if (this.targetOrigin && event.origin !== this.targetOrigin) return;

    const data = event.data as Record<string, unknown> | null;
    if (!data || typeof data !== 'object' || typeof data.type !== 'string') return;

    switch (data.type) {
      case 'geolibre:ready':
        this.onIframeReady(data);
        break;
      case 'geolibre:result':
        this.onCommandResult(data);
        break;
      case 'geolibre:event':
        this.onGeoLibreEvent(data);
        break;
      case 'geolibre:state':
        this.sendEvent('state', { seq: data.seq, project: data.project });
        break;
      case 'geolibre:error':
        console.error('[GeoLibre]', data.message);
        this.sendEvent('error', { message: data.message });
        break;
      default:
        break;
    }
  }

  /**
   * Complete the iframe handshake, apply initial state, and flush pending calls.
   */
  private onIframeReady(readyPayload: Record<string, unknown>): void {
    if (this.isMapReady) return;
    this.isMapReady = true;

    const projectData = this.model.get('project_data') as Record<string, unknown> | undefined;
    const projectUrl = (this.model.get('project_url') as string) || '';
    const initialData = (this.model.get('initial_data') as string[]) || [];

    if (projectData && Object.keys(projectData).length > 0) {
      this.postLoadProject(projectData);
    } else if (!projectUrl && initialData.length === 0) {
      const center = this.model.get('center') || [0, 0];
      const zoom = this.model.get('zoom') ?? 2;
      const bearing = (this.model.get('bearing') as number) ?? 0;
      const pitch = (this.model.get('pitch') as number) ?? 0;
      void this.sendCommand('setView', { center, zoom, bearing, pitch }).catch((err) => {
        if (!this.isDestroyed) {
          console.warn('[GeoLibre] Initial setView failed:', err);
        }
      });
    }

    const renderer = (this.model.get('renderer') as string) || 'maplibre';
    if (renderer && renderer !== 'maplibre') {
      void this.sendCommand('setRenderer', { renderer }).catch((err) => {
        if (!this.isDestroyed) {
          console.warn('[GeoLibre] Initial setRenderer failed:', err);
        }
      });
    }

    this.processPendingCalls();
    this.sendEvent('ready', { version: readyPayload.version ?? null });
  }

  /**
   * Resolve or reject a pending command promise on `geolibre:result`.
   */
  private onCommandResult(data: Record<string, unknown>): void {
    const requestId = typeof data.requestId === 'string' ? data.requestId : null;
    if (!requestId) return;
    const pending = this.pendingCommands.get(requestId);
    if (!pending) return;

    this.pendingCommands.delete(requestId);
    clearTimeout(pending.timer);

    if (data.ok === true) {
      pending.resolve(data.value);
    } else {
      pending.reject(new Error(String(data.error ?? 'GeoLibre command failed')));
    }
  }

  /**
   * Forward GeoLibre interaction events into anymap-ts traits and event queue.
   */
  private onGeoLibreEvent(data: Record<string, unknown>): void {
    const eventName = typeof data.event === 'string' ? data.event : '';
    const payload = (data.payload ?? {}) as Record<string, unknown>;

    if (eventName === 'view-change') {
      if (Array.isArray(payload.center) && payload.center.length === 2) {
        this.model.set('current_center', payload.center);
      }
      if (typeof payload.zoom === 'number') {
        this.model.set('current_zoom', payload.zoom);
      }
      if (Array.isArray(payload.bounds) && payload.bounds.length === 4) {
        this.model.set('current_bounds', payload.bounds);
      }
      this.model.save_changes();
      this.sendEvent('moveend', payload);
    } else if (eventName === 'click') {
      const lngLat = Array.isArray(payload.lngLat) ? payload.lngLat : null;
      const clicked = lngLat
        ? { lng: lngLat[0], lat: lngLat[1], features: payload.features ?? [] }
        : payload;
      this.model.set('clicked', clicked);
      this.model.save_changes();
      this.sendEvent('click', clicked);
    } else if (eventName) {
      this.sendEvent(eventName.replace(/-/g, '_'), payload);
    }
  }

  /**
   * Post a `geolibre:load-project` payload into the iframe.
   */
  private postLoadProject(project: Record<string, unknown> | string): void {
    if (!this.map?.contentWindow || !this.targetOrigin) return;
    this.projectSeq += 1;
    this.map.contentWindow.postMessage(
      {
        type: 'geolibre:load-project',
        project,
        seq: this.projectSeq,
      },
      this.targetOrigin,
    );
  }

  /**
   * Send a scripting command to GeoLibre over postMessage and await its result.
   */
  protected sendCommand<T = unknown>(
    method: string,
    params: Record<string, unknown> = {},
    timeoutMs: number = this.commandTimeoutMs,
  ): Promise<T> {
    if (this.isDestroyed || !this.map?.contentWindow) {
      return Promise.reject(new Error('GeoLibre iframe is not connected'));
    }
    const requestId = `anymap-gl-${Date.now()}-${++this.commandSeq}`;
    this.map.contentWindow.postMessage(
      {
        type: 'geolibre:command',
        requestId,
        method,
        params,
      },
      this.targetOrigin,
    );

    return new Promise<T>((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pendingCommands.delete(requestId);
        reject(new Error(`GeoLibre command "${method}" timed out after ${timeoutMs}ms`));
      }, timeoutMs);

      this.pendingCommands.set(requestId, {
        resolve: (value) => resolve(value as T),
        reject,
        timer,
      });
    });
  }

  /**
   * Resolve a user-supplied layer name to GeoLibre's internal layer ID if known.
   */
  private resolveLayerId(idOrName: string): string {
    return this.layerNameToId.get(idOrName) ?? idOrName;
  }

  // ---------------------------------------------------------------------------
  // Trait change handlers
  // ---------------------------------------------------------------------------

  protected onCenterChange(): void {
    if (!this.isMapReady) return;
    const center = this.model.get('center');
    const zoom = this.model.get('zoom');
    void this.sendCommand('flyTo', { center, zoom }).catch((err) => {
      console.error('[GeoLibre] onCenterChange failed:', err);
    });
  }

  protected onZoomChange(): void {
    if (!this.isMapReady) return;
    const center = this.model.get('center');
    const zoom = this.model.get('zoom');
    void this.sendCommand('flyTo', { center, zoom }).catch((err) => {
      console.error('[GeoLibre] onZoomChange failed:', err);
    });
  }

  protected onStyleChange(): void {
    if (!this.isMapReady) return;
    const style = this.model.get('style');
    if (typeof style === 'string' && style.trim()) {
      void this.sendCommand('setBasemap', { url: style.trim() }).catch((err) => {
        console.error('[GeoLibre] onStyleChange failed:', err);
      });
    }
  }

  // ---------------------------------------------------------------------------
  // Method handlers
  // ---------------------------------------------------------------------------

  private async handleSetCenter(args: unknown[]): Promise<void> {
    const [lng, lat] = args as [number, number];
    const zoom = this.model.get('zoom');
    await this.sendCommand('flyTo', { center: [lng, lat], zoom });
  }

  private async handleSetZoom(args: unknown[]): Promise<void> {
    const [zoom] = args as [number];
    const center = this.model.get('center');
    await this.sendCommand('flyTo', { center, zoom });
  }

  private async handleFlyTo(args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    const [lng, lat] = args as [number, number];
    const params: Record<string, unknown> = { center: [lng, lat] };
    if (kwargs.zoom !== undefined) params.zoom = kwargs.zoom;
    if (kwargs.bearing !== undefined) params.bearing = kwargs.bearing;
    if (kwargs.pitch !== undefined) params.pitch = kwargs.pitch;
    if (kwargs.duration !== undefined) params.duration = kwargs.duration;
    await this.sendCommand('flyTo', params);
  }

  private async handleFitBounds(args: unknown[]): Promise<void> {
    const [bounds] = args as [[number, number, number, number]];
    await this.sendCommand('fitBounds', { bounds });
  }

  private async handleSetView(_args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    await this.sendCommand('setView', kwargs);
  }

  private async handleZoomToLayer(args: unknown[]): Promise<void> {
    const [idOrName] = args as [string];
    await this.sendCommand('zoomToLayer', { layerId: this.resolveLayerId(idOrName) });
  }

  private async handleAddGeoJSON(_args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    const name = String(kwargs.name || 'GeoJSON');
    const params: Record<string, unknown> = {
      name,
      geojson: kwargs.data,
    };
    if (kwargs.style !== undefined) {
      params.style = kwargs.style;
    }
    const layerId = await this.sendCommand<string>('addGeoJsonLayer', params);
    if (typeof layerId === 'string' && layerId) {
      this.layerNameToId.set(name, layerId);
      if (kwargs.fitBounds && kwargs.bounds) {
        await this.sendCommand('fitBounds', { bounds: kwargs.bounds });
      }
    }
  }

  private async handleAddTileLayer(_args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    const name = String(kwargs.name || 'Tile layer');
    const url = String(kwargs.url || '');
    const options: Record<string, unknown> = {};
    if (kwargs.opacity !== undefined) options.opacity = kwargs.opacity;
    if (kwargs.attribution !== undefined) options.attribution = kwargs.attribution;
    if (kwargs.minZoom !== undefined) options.minZoom = kwargs.minZoom;
    if (kwargs.maxZoom !== undefined) options.maxZoom = kwargs.maxZoom;
    if (kwargs.tileSize !== undefined) options.tileSize = kwargs.tileSize;
    const layerId = await this.sendCommand<string>('addTileLayer', { name, url, options });
    if (typeof layerId === 'string' && layerId) {
      this.layerNameToId.set(name, layerId);
    }
  }

  private async handleAddBasemap(_args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    const url = String(kwargs.url || '');
    if (!url) return;
    await this.sendCommand('setBasemap', { url });
  }

  private async handleAddCOGLayer(_args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    const name = String(kwargs.name || 'COG');
    const url = String(kwargs.url || '');
    const options = (kwargs.options as Record<string, unknown>) || {};
    const layerId = await this.sendCommand<string>('addCogLayer', { name, url, options });
    if (typeof layerId === 'string' && layerId) {
      this.layerNameToId.set(name, layerId);
    }
  }

  private async handleRemoveLayer(args: unknown[]): Promise<void> {
    const [idOrName] = args as [string];
    const layerId = this.resolveLayerId(idOrName);
    await this.sendCommand('removeLayer', { layerId });
    this.layerNameToId.delete(idOrName);
    for (const [key, val] of this.layerNameToId.entries()) {
      if (val === layerId) {
        this.layerNameToId.delete(key);
      }
    }
  }

  private async handleSetVisibility(args: unknown[]): Promise<void> {
    const [idOrName, visible] = args as [string, boolean];
    await this.sendCommand('setVisibility', {
      layerId: this.resolveLayerId(idOrName),
      visible: Boolean(visible),
    });
  }

  private async handleSetOpacity(args: unknown[]): Promise<void> {
    const [idOrName, opacity] = args as [string, number];
    await this.sendCommand('setOpacity', {
      layerId: this.resolveLayerId(idOrName),
      opacity,
    });
  }

  private async handleSetLayerStyle(args: unknown[]): Promise<void> {
    const [idOrName, style] = args as [string, Record<string, unknown>];
    await this.sendCommand('setStyle', {
      layerId: this.resolveLayerId(idOrName),
      style,
    });
  }

  private async handleSetFilter(args: unknown[]): Promise<void> {
    const [idOrName, expression] = args as [string, unknown[] | string | null];
    await this.sendCommand('setFilter', {
      layerId: this.resolveLayerId(idOrName),
      expression,
    });
  }

  private async handleSetLabels(args: unknown[]): Promise<void> {
    const [idOrName, labels] = args as [string, Record<string, unknown>];
    await this.sendCommand('setLabels', {
      layerId: this.resolveLayerId(idOrName),
      labels,
    });
  }

  private async handleLoadProject(_args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (kwargs.project && typeof kwargs.project === 'object') {
      this.postLoadProject(kwargs.project as Record<string, unknown>);
      return;
    }
    const url = typeof kwargs.url === 'string' ? kwargs.url.trim() : '';
    if (!url) return;
    const parsed = parseGeoLibreAppUrl(url);
    const response = await fetch(parsed.href);
    if (!response.ok) {
      throw new Error(`Failed to fetch GeoLibre project (${response.status}): ${parsed.href}`);
    }
    const text = await response.text();
    if (!this.isDestroyed) {
      this.postLoadProject(text);
    }
  }

  private async handleSetRenderer(args: unknown[]): Promise<void> {
    const [renderer] = args as [string];
    await this.sendCommand('setRenderer', { renderer });
  }

  private async handleSetControlVisible(
    args: unknown[],
    kwargs: Record<string, unknown>,
  ): Promise<void> {
    const [control, visible] = args as [string, boolean];
    const params: Record<string, unknown> = { control, visible: Boolean(visible) };
    if (kwargs.options !== undefined) {
      params.options = kwargs.options;
    }
    await this.sendCommand('setControlVisible', params);
  }

  private async handleCallCommand(_args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    const method = String(kwargs.command || kwargs.method || '');
    if (!method) return;
    const params = (kwargs.params as Record<string, unknown>) || {};
    const callKey = typeof kwargs.callKey === 'string' ? kwargs.callKey : method;
    const value = await this.sendCommand(method, params);
    if (!this.isDestroyed) {
      const existing = (this.model.get('_command_results') as Record<string, unknown>) || {};
      this.model.set('_command_results', { ...existing, [callKey]: value });
      this.model.save_changes();
      this.sendEvent('command_result', { method, callKey, value });
    }
  }

  /**
   * Clean up listeners, timers, and DOM elements.
   */
  destroy(): void {
    this.isDestroyed = true;
    this.isMapReady = false;
    this.removeModelListeners();

    if (this.messageListener) {
      window.removeEventListener('message', this.messageListener);
      this.messageListener = null;
    }

    for (const pending of this.pendingCommands.values()) {
      clearTimeout(pending.timer);
      pending.reject(new Error('GeoLibre renderer destroyed'));
    }
    this.pendingCommands.clear();
    this.layerNameToId.clear();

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
