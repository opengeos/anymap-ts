/**
 * RustGIS iframe renderer implementation.
 *
 * Embeds the RustGIS WebAssembly app (`https://web.rustgis.app/?embed` by
 * default, or a self-hosted build via `app_url` / `RUSTGIS_WEB_URL`) inside
 * an iframe and bridges anymap-ts state and `ui.*` commands over RustGIS's
 * official postMessage protocol (`apps/rustgis-web/src/embed.rs`).
 */

import { BaseMapRenderer } from '../core/BaseMapRenderer';
import type { MapWidgetModel } from '../types/anywidget';

export const DEFAULT_RUSTGIS_APP_URL = 'https://web.rustgis.app/';
const MAX_COMMAND_RESULTS = 32;
const WEB_MERCATOR_HALF_WORLD = 20037508.342789244;
const EARTH_RADIUS_M = 6378137.0;
const INITIAL_RES_Z0 = 156543.03392804097;

/**
 * Validate an http(s) or root-relative URL and return a parsed URL instance.
 */
export function parseRustGISAppUrl(appUrl: string, baseHref?: string): URL {
  const trimmed = (appUrl || DEFAULT_RUSTGIS_APP_URL).trim();
  const base =
    baseHref ||
    (typeof window !== 'undefined' && window.location ? window.location.href : DEFAULT_RUSTGIS_APP_URL);
  const url = new URL(trimmed || DEFAULT_RUSTGIS_APP_URL, base);
  if (url.protocol !== 'http:' && url.protocol !== 'https:') {
    throw new Error(`RustGIS app_url must use http or https protocol, got "${url.protocol}"`);
  }
  return url;
}

/**
 * Build the embed iframe URL (`?embed` + optional `lang`).
 */
export function buildRustGISEmbedUrl(
  appUrl: string,
  options: { lang?: string } = {},
  baseHref?: string,
): { src: string; origin: string } {
  const url = parseRustGISAppUrl(appUrl, baseHref);
  // RustGIS web checks bare `?embed` (split('&').any(|kv| kv == "embed")).
  url.searchParams.delete('embed');
  if (options.lang && options.lang.trim()) {
    url.searchParams.set('lang', options.lang.trim());
  }
  const rest = url.searchParams.toString();
  url.search = rest ? `?embed&${rest}` : '?embed';
  return { src: url.href, origin: url.origin };
}

/**
 * Convert Web Mercator meters `(x, y)` to `[lng, lat]` degrees.
 */
export function mercatorToLngLat(x: number, y: number): [number, number] {
  const lng = (x / WEB_MERCATOR_HALF_WORLD) * 180.0;
  const lat = (2.0 * Math.atan(Math.exp(y / EARTH_RADIUS_M)) - Math.PI / 2.0) * (180.0 / Math.PI);
  return [lng, lat];
}

/**
 * Convert RustGIS camera resolution (m/px) to approximate Web Mercator zoom.
 */
export function resToZoom(res: number): number {
  if (!Number.isFinite(res) || res <= 0) return 2.0;
  return Math.max(0, Math.min(24, Math.log2(INITIAL_RES_Z0 / res)));
}

interface QueuedRun {
  rustgis: 'run';
  id: number;
  command: string;
  params: Record<string, unknown>;
}

/**
 * Renderer for RustGIS embedded in an iframe.
 */
export class RustGISRenderer extends BaseMapRenderer<HTMLIFrameElement> {
  private targetOrigin = '';
  private messageListener: ((event: MessageEvent) => void) | null = null;
  private readyTimer: ReturnType<typeof setTimeout> | null = null;
  private errorBannerEl: HTMLDivElement | null = null;
  private lastFromApp: string | null = null;
  private queuedRuns: QueuedRun[] = [];
  private commandSeq = 0;
  private isDestroyed = false;
  protected readyTimeoutMs = 25_000;

  constructor(model: MapWidgetModel, el: HTMLElement) {
    super(model, el);
    this.registerMethods();
  }

  private registerMethods(): void {
    this.registerMethod('setProject', this.handleSetProject.bind(this));
    this.registerMethod('runCommand', this.handleRunCommand.bind(this));
  }

  async initialize(): Promise<void> {
    this.createMapContainer();
    if (this.mapContainer) {
      this.mapContainer.style.position = 'relative';
      this.mapContainer.style.overflow = 'hidden';
    }

    try {
      this.map = this.createMap();
    } catch (err) {
      if (this.isDestroyed) return;
      const msg = err instanceof Error ? err.message : String(err);
      this.renderErrorBanner(msg);
      this.sendEvent('error', { message: msg });
      return;
    }

    this.setupMessageListener();
    this.setupModelListeners();

    this.readyTimer = setTimeout(() => {
      if (this.isDestroyed || this.isMapReady) return;
      this.renderErrorBanner(
        `RustGIS app at ${this.targetOrigin} did not signal ready within ${Math.round(
          this.readyTimeoutMs / 1000,
        )}s. Check network connectivity or RUSTGIS_WEB_URL.`,
      );
    }, this.readyTimeoutMs);

    this.processJsCalls();
    this.processPendingCalls();
  }

  protected createMap(): HTMLIFrameElement {
    if (!this.mapContainer) {
      throw new Error('Map container not initialized');
    }
    const appUrl = String(this.model.get('app_url') || DEFAULT_RUSTGIS_APP_URL);
    const lang = String(this.model.get('lang') || '');
    const { src, origin } = buildRustGISEmbedUrl(appUrl, { lang });
    this.targetOrigin = origin;

    const iframe = document.createElement('iframe');
    iframe.src = src;
    iframe.className = 'anymap-rustgis-iframe';
    iframe.style.width = '100%';
    iframe.style.height = '100%';
    iframe.style.border = '0';
    iframe.style.display = 'block';
    iframe.allow = 'fullscreen; clipboard-write';
    iframe.allowFullscreen = true;
    iframe.setAttribute('title', 'RustGIS Interactive Map');
    this.mapContainer.appendChild(iframe);
    return iframe;
  }

  private postToApp(msg: Record<string, unknown>): void {
    if (!this.map || !this.map.contentWindow || !this.targetOrigin) return;
    this.map.contentWindow.postMessage(msg, this.targetOrigin);
  }

  private sendCurrentProject(): void {
    if (!this.isMapReady || this.isDestroyed) return;
    const text = String(this.model.get('_project') || '');
    if (!text || text === this.lastFromApp) return;
    this.postToApp({ rustgis: 'project', text });
  }

  private setupMessageListener(): void {
    this.messageListener = (event: MessageEvent) => {
      if (this.isDestroyed || !this.map) return;
      if (event.source !== this.map.contentWindow) return;
      if (event.origin !== this.targetOrigin) return;

      const msg = event.data as Record<string, unknown> | null;
      if (!msg || typeof msg !== 'object') return;
      const kind = msg.rustgis;

      if (kind === 'ready') {
        if (this.readyTimer) {
          clearTimeout(this.readyTimer);
          this.readyTimer = null;
        }
        this.clearErrorBanner();
        this.isMapReady = true;
        this.lastFromApp = null;
        this.sendCurrentProject();

        const initialTheme = String(this.model.get('theme') || '').trim().toLowerCase();
        if (initialTheme === 'dark' || initialTheme === 'light') {
          this.postToApp({
            rustgis: 'run',
            id: ++this.commandSeq,
            command: 'ui.theme',
            params: { dark: initialTheme === 'dark' },
          });
        }

        const pending = this.queuedRuns.splice(0, this.queuedRuns.length);
        for (const run of pending) {
          this.postToApp(run as unknown as Record<string, unknown>);
        }
        this.sendEvent('load', { origin: this.targetOrigin });
      } else if (kind === 'project' && typeof msg.text === 'string') {
        this.lastFromApp = msg.text;
        this.model.set('_project', msg.text);
        this.syncCameraFromProjectText(msg.text);
        this.model.save_changes();
        this.sendEvent('project_change', { length: msg.text.length });
      } else if (kind === 'result') {
        const resultEntry = {
          id: msg.id ?? null,
          ok: msg.ok === true,
          value: msg.value ?? null,
          error: msg.error ?? null,
        };
        const prev = (this.model.get('_command_results') as unknown[]) || [];
        const next = [...prev, resultEntry].slice(-MAX_COMMAND_RESULTS);
        this.model.set('_command_results', next);
        this.model.save_changes();
        this.sendEvent('command_result', resultEntry);
      }
    };
    window.addEventListener('message', this.messageListener);
  }

  private syncCameraFromProjectText(text: string): void {
    try {
      const parsed = JSON.parse(text) as {
        maps?: Array<{
          camera?: { center?: { x?: number; y?: number }; res?: number; bearing?: number; pitch?: number };
          projection?: unknown;
        }>;
        active_map?: number;
      };
      const idx = typeof parsed.active_map === 'number' ? parsed.active_map : 0;
      const activeMap = parsed.maps?.[idx] ?? parsed.maps?.[0];
      const cam = activeMap?.camera;
      if (!cam || !cam.center) return;
      if (
        activeMap?.projection === 'WebMercator' &&
        typeof cam.center.x === 'number' &&
        typeof cam.center.y === 'number'
      ) {
        this.model.set('current_center', mercatorToLngLat(cam.center.x, cam.center.y));
      }
      if (typeof cam.res === 'number') {
        this.model.set('current_zoom', resToZoom(cam.res));
      }
    } catch {
      // Ignore malformed project JSON from external source
    }
  }

  protected override setupModelListeners(): void {
    super.setupModelListeners();
    const onProject = (): void => {
      this.sendCurrentProject();
    };
    const onHeight = (): void => {
      if (this.mapContainer) {
        this.mapContainer.style.height = String(this.model.get('height') || '600px');
      }
    };
    this.model.on('change:_project', onProject);
    this.model.on('change:height', onHeight);
    this.modelListeners.push(
      () => this.model.off('change:_project', onProject),
      () => this.model.off('change:height', onHeight),
    );
  }

  protected onCenterChange(): void {
    // Camera updates flow through `_project` JSON synchronization.
  }

  protected onZoomChange(): void {
    // Camera updates flow through `_project` JSON synchronization.
  }

  protected onStyleChange(): void {
    // Basemap / style updates flow through `_project` JSON synchronization.
  }

  private handleSetProject(args: unknown[], kwargs: Record<string, unknown>): void {
    const text = String(args[0] ?? kwargs.text ?? '');
    if (!text) return;
    this.lastFromApp = null;
    if (this.isMapReady) {
      this.postToApp({ rustgis: 'project', text });
    }
  }

  private handleRunCommand(args: unknown[], kwargs: Record<string, unknown>): void {
    const command = String(args[0] ?? kwargs.command ?? '').trim();
    if (!command) return;
    const params =
      (kwargs.params && typeof kwargs.params === 'object'
        ? (kwargs.params as Record<string, unknown>)
        : {}) || {};
    const msg: QueuedRun = {
      rustgis: 'run',
      id: ++this.commandSeq,
      command,
      params,
    };
    if (this.isMapReady) {
      this.postToApp(msg as unknown as Record<string, unknown>);
    } else {
      this.queuedRuns.push(msg);
    }
  }

  private renderErrorBanner(message: string): void {
    if (!this.mapContainer) return;
    this.clearErrorBanner();
    const banner = document.createElement('div');
    banner.className = 'anymap-rustgis-error';
    banner.style.cssText =
      'position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:24px;text-align:center;background:#f8fafc;color:#1e293b;border:1px solid #cbd5e1;border-radius:6px;z-index:10;font-family:sans-serif;';
    const title = document.createElement('h3');
    title.style.cssText = 'margin:0 0 8px 0;font-size:16px;color:#b91c1c;';
    title.textContent = 'RustGIS could not load';
    const body = document.createElement('p');
    body.style.cssText = 'margin:0;max-width:460px;font-size:13px;line-height:1.5;color:#475569;';
    body.textContent = message;
    banner.appendChild(title);
    banner.appendChild(body);
    this.mapContainer.appendChild(banner);
    this.errorBannerEl = banner;
  }

  private clearErrorBanner(): void {
    if (this.errorBannerEl) {
      this.errorBannerEl.remove();
      this.errorBannerEl = null;
    }
  }

  destroy(): void {
    this.isDestroyed = true;
    this.removeModelListeners();
    if (this.readyTimer) {
      clearTimeout(this.readyTimer);
      this.readyTimer = null;
    }
    if (this.messageListener) {
      window.removeEventListener('message', this.messageListener);
      this.messageListener = null;
    }
    this.queuedRuns = [];
    this.clearErrorBanner();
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
