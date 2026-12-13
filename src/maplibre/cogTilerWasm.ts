/**
 * Client-side COG tiling for MapLibre powered by cog-tiler-wasm.
 *
 * Lazily loads `cog-tiler-wasm` (defaulting to esm.sh so its `.wasm` assets
 * resolve cleanly even when anywidget serves `maplibre.js` from a blob URL)
 * and registers a shared `cog-wasm://` MapLibre custom protocol that supports
 * multiple concurrent layers and dynamic restyling without re-uploading bytes.
 */

import * as maplibregl from 'maplibre-gl';
import type { Map as MapLibreMap, RasterTileSource } from 'maplibre-gl';
import { isAllowedHttpsOrLocalhostUrl } from '../utils/html';

export const COG_TILER_WASM_VERSION = '0.6.1';
export const COG_TILER_WASM_URL = `https://esm.sh/cog-tiler-wasm@${COG_TILER_WASM_VERSION}`;
export const COG_WASM_PROTOCOL = 'cog-wasm';

const MODULE_OVERRIDE_SYMBOL = Symbol.for('anymap-ts.cog-tiler-wasm.override');
const PROTOCOL_REGISTRY_SYMBOL = Symbol.for('anymap-ts.cog-wasm.registry');
const PROTOCOL_REGISTERED_FNS_SYMBOL = Symbol.for('anymap-ts.cog-wasm.registered-fns');
const INSTANCE_COUNTER_SYMBOL = Symbol.for('anymap-ts.cog-wasm.instance-counter');

export interface CogWasmRenderOptions {
  min?: number;
  max?: number;
  rescale?: [number, number][] | [number, number];
  colormap?: string;
  bidx?: number[];
  nodata?: number;
  stretch?: 'linear' | 'sqrt' | 'log';
  gamma?: number;
  reversed?: boolean;
  opacity?: number;
}

export interface CogWasmSource {
  readonly mode: '3857' | 'warp';
  readonly crsLabel: string;
  readonly boundsLonLat: number[];
  readonly hasPalette: boolean;
  renderTilePNG(z: number, x: number, y: number, opts?: CogWasmRenderOptions): Promise<Uint8Array>;
  info(): Record<string, unknown>;
  point(
    lon: number,
    lat: number,
    opts?: { bidx?: number[] },
  ): Promise<{
    coordinates: [number, number];
    values: number[];
    band_names: string[];
    outside?: boolean;
  }>;
}

export interface CogTilerWasmModule {
  init(): Promise<unknown>;
  openCog(source: string | ArrayBuffer | Uint8Array | Blob): Promise<CogWasmSource>;
  colormaps?(): string[];
}

export interface AddCogWasmLayerOptions {
  id: string;
  source: string | Uint8Array | ArrayBuffer;
  isBase64?: boolean;
  bidx?: number[];
  colormap?: string;
  vmin?: number;
  vmax?: number;
  rescale?: [number, number][] | [number, number];
  nodata?: number;
  stretch?: 'linear' | 'sqrt' | 'log';
  gamma?: number;
  reversed?: boolean;
  opacity?: number;
  visible?: boolean;
  fitBounds?: boolean;
  beforeId?: string;
  tileSize?: number;
  attribution?: string;
  cogTilerUrl?: string;
}

export interface UpdateCogWasmLayerOptions {
  id: string;
  bidx?: number[];
  colormap?: string;
  vmin?: number;
  vmax?: number;
  rescale?: [number, number][] | [number, number];
  nodata?: number;
  stretch?: 'linear' | 'sqrt' | 'log';
  gamma?: number;
  reversed?: boolean;
  opacity?: number;
}

interface RegistryEntry {
  source: CogWasmSource;
  render: CogWasmRenderOptions;
  revision: number;
  sourceId: string;
  tileSize: number;
  attribution: string;
  bounds?: [number, number, number, number];
  opacity: number;
  visible: boolean;
  beforeId?: string;
}

type GlobalCogWasmState = typeof globalThis & {
  [MODULE_OVERRIDE_SYMBOL]?: CogTilerWasmModule;
  [PROTOCOL_REGISTRY_SYMBOL]?: globalThis.Map<string, RegistryEntry>;
  [PROTOCOL_REGISTERED_FNS_SYMBOL]?: WeakSet<Function>;
  [INSTANCE_COUNTER_SYMBOL]?: number;
};

const moduleCache = new globalThis.Map<string, Promise<CogTilerWasmModule>>();

function nextInstanceId(): string {
  const g = globalThis as GlobalCogWasmState;
  const next = (g[INSTANCE_COUNTER_SYMBOL] ?? 0) + 1;
  g[INSTANCE_COUNTER_SYMBOL] = next;
  return `m${next}`;
}

/**
 * Decode a base64 string into a Uint8Array.
 */
export function decodeBase64ToBytes(base64: string): Uint8Array {
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes;
}

/**
 * Build cog-tiler-wasm RenderOptions from normalized layer kwargs.
 */
export function buildRenderOptions(
  opts: Partial<AddCogWasmLayerOptions | UpdateCogWasmLayerOptions>,
  base: CogWasmRenderOptions = {},
): CogWasmRenderOptions {
  const render: CogWasmRenderOptions = { ...base };
  if (opts.bidx !== undefined && opts.bidx !== null) {
    render.bidx = opts.bidx;
  }
  if (opts.colormap !== undefined && opts.colormap !== null) {
    render.colormap = opts.colormap;
  }
  if (opts.rescale !== undefined && opts.rescale !== null) {
    render.rescale = opts.rescale;
  }
  if (opts.vmin !== undefined && opts.vmin !== null) {
    render.min = opts.vmin;
  }
  if (opts.vmax !== undefined && opts.vmax !== null) {
    render.max = opts.vmax;
  }
  if (opts.nodata !== undefined && opts.nodata !== null) {
    render.nodata = opts.nodata;
  }
  if (opts.stretch !== undefined && opts.stretch !== null) {
    render.stretch = opts.stretch;
  }
  if (opts.gamma !== undefined && opts.gamma !== null) {
    render.gamma = opts.gamma;
  }
  if (opts.reversed !== undefined && opts.reversed !== null) {
    render.reversed = opts.reversed;
  }
  return render;
}

/**
 * Set or clear a host/test override for the `cog-tiler-wasm` module.
 */
export function setCogTilerWasmOverride(mod: CogTilerWasmModule | null): void {
  const g = globalThis as GlobalCogWasmState;
  if (mod === null) {
    delete g[MODULE_OVERRIDE_SYMBOL];
  } else {
    g[MODULE_OVERRIDE_SYMBOL] = mod;
  }
  moduleCache.clear();
}

/**
 * Lazily import and initialize `cog-tiler-wasm`.
 * Cached per module URL; cleared on failure so subsequent calls can retry.
 */
export function loadCogTilerWasm(moduleUrl: string = COG_TILER_WASM_URL): Promise<CogTilerWasmModule> {
  if (!isAllowedHttpsOrLocalhostUrl(moduleUrl)) {
    return Promise.reject(
      new Error(`Refusing to load cog-tiler-wasm from disallowed URL: ${moduleUrl}`),
    );
  }

  const g = globalThis as GlobalCogWasmState;
  const override = g[MODULE_OVERRIDE_SYMBOL];
  if (override) {
    const cached = moduleCache.get('__override__');
    if (cached) return cached;
    const p = Promise.resolve(override.init()).then(() => override);
    moduleCache.set('__override__', p);
    return p;
  }

  const existing = moduleCache.get(moduleUrl);
  if (existing) return existing;

  const promise = (async () => {
    const mod = (await import(/* @vite-ignore */ moduleUrl)) as CogTilerWasmModule;
    if (!mod || typeof mod.init !== 'function' || typeof mod.openCog !== 'function') {
      throw new Error(`Module loaded from ${moduleUrl} does not export cog-tiler-wasm init/openCog`);
    }
    await mod.init();
    return mod;
  })().catch((err) => {
    moduleCache.delete(moduleUrl);
    throw err;
  });

  moduleCache.set(moduleUrl, promise);
  return promise;
}

function getProtocolRegistry(): globalThis.Map<string, RegistryEntry> {
  const g = globalThis as GlobalCogWasmState;
  if (!g[PROTOCOL_REGISTRY_SYMBOL]) {
    g[PROTOCOL_REGISTRY_SYMBOL] = new globalThis.Map<string, RegistryEntry>();
  }
  return g[PROTOCOL_REGISTRY_SYMBOL];
}

/**
 * Parse a `cog-wasm://<instanceId>/<encodedLayerId>/<rev>/<z>/<x>/<y>` tile URL.
 */
export function parseCogWasmTileUrl(
  url: string,
): { key: string; z: number; x: number; y: number } | null {
  const prefix = `${COG_WASM_PROTOCOL}://`;
  if (!url.startsWith(prefix)) return null;
  const rest = url.slice(prefix.length);
  const parts = rest.split('/');
  if (parts.length !== 6) return null;
  const [instanceId, encodedLayerId, _rev, zStr, xStr, yStr] = parts;
  const z = Number(zStr);
  const x = Number(xStr);
  const y = Number(yStr);
  if (!Number.isInteger(z) || !Number.isInteger(x) || !Number.isInteger(y)) {
    return null;
  }
  return {
    key: `${instanceId}/${encodedLayerId}`,
    z,
    x,
    y,
  };
}

/**
 * Register the shared `cog-wasm://` MapLibre custom protocol once per
 * `addProtocolFn` (so separate bundles such as `maplibre.js` and `deckgl.js`
 * each register the protocol on their own bundled MapLibre instance).
 */
export function ensureCogWasmProtocol(
  addProtocolFn: typeof maplibregl.addProtocol = maplibregl.addProtocol,
): void {
  const g = globalThis as GlobalCogWasmState;
  if (!g[PROTOCOL_REGISTERED_FNS_SYMBOL]) {
    g[PROTOCOL_REGISTERED_FNS_SYMBOL] = new WeakSet<Function>();
  }
  const registeredFns = g[PROTOCOL_REGISTERED_FNS_SYMBOL];
  if (registeredFns.has(addProtocolFn)) return;

  const registry = getProtocolRegistry();
  addProtocolFn(COG_WASM_PROTOCOL, async (params: { url: string }) => {
    const parsed = parseCogWasmTileUrl(params.url);
    if (!parsed) return { data: new Uint8Array() };
    const entry = registry.get(parsed.key);
    if (!entry) return { data: new Uint8Array() };
    try {
      const png = await entry.source.renderTilePNG(
        parsed.z,
        parsed.x,
        parsed.y,
        entry.render,
      );
      return { data: png };
    } catch (err) {
      console.error(`${COG_WASM_PROTOCOL} tile error (${parsed.key} ${parsed.z}/${parsed.x}/${parsed.y}):`, err);
      return { data: new Uint8Array() };
    }
  });
  registeredFns.add(addProtocolFn);
}

/**
 * Manages cog-tiler-wasm raster layers for a single MapLibreRenderer instance.
 */
export class CogWasmLayerManager {
  private readonly instanceId: string;
  private readonly map: MapLibreMap;
  private readonly localKeys: globalThis.Map<string, string> = new globalThis.Map();
  private readonly pendingTokens: globalThis.Map<string, number> = new globalThis.Map();
  private readonly addProtocolFn: typeof maplibregl.addProtocol;
  private opSeq: number = 0;
  private destroyed: boolean = false;

  constructor(
    map: MapLibreMap,
    addProtocolFn: typeof maplibregl.addProtocol = maplibregl.addProtocol,
  ) {
    this.map = map;
    this.instanceId = nextInstanceId();
    this.addProtocolFn = addProtocolFn;
  }

  private tileUrl(key: string, revision: number): string {
    return `${COG_WASM_PROTOCOL}://${key}/${revision}/{z}/{x}/{y}`;
  }

  private layerKey(layerId: string): string {
    return `${this.instanceId}/${encodeURIComponent(layerId)}`;
  }

  /**
   * Open a COG (remote URL or in-memory bytes/base64) and add it as a native
   * MapLibre raster source + layer served via the `cog-wasm://` protocol.
   * Returns `null` if the layer was removed or the manager was destroyed
   * before opening completed.
   */
  async addLayer(opts: AddCogWasmLayerOptions): Promise<{
    id: string;
    bounds: number[];
    crsLabel: string;
    info: Record<string, unknown>;
  } | null> {
    if (this.destroyed) return null;
    const token = ++this.opSeq;
    this.pendingTokens.set(opts.id, token);

    ensureCogWasmProtocol(this.addProtocolFn);
    const tilerUrl = opts.cogTilerUrl || COG_TILER_WASM_URL;
    if (!isAllowedHttpsOrLocalhostUrl(tilerUrl)) {
      throw new Error(`Refusing to load cog-tiler-wasm from disallowed URL: ${tilerUrl}`);
    }
    const mod = await loadCogTilerWasm(tilerUrl);
    if (this.destroyed || this.pendingTokens.get(opts.id) !== token) {
      return null;
    }

    let cogInput: string | Uint8Array | ArrayBuffer;
    if (opts.isBase64 && typeof opts.source === 'string') {
      cogInput = decodeBase64ToBytes(opts.source);
    } else {
      cogInput = opts.source;
    }

    const cogSource = await mod.openCog(cogInput);
    if (this.destroyed || this.pendingTokens.get(opts.id) !== token) {
      return null;
    }
    this.pendingTokens.delete(opts.id);

    const key = this.layerKey(opts.id);
    const sourceId = `${opts.id}-cog-wasm-source`;
    const render = buildRenderOptions(opts);
    const registry = getProtocolRegistry();

    // Remove existing layer with same ID if replacing
    if (this.localKeys.has(opts.id)) {
      this.removeLayer(opts.id);
    }

    const bounds = cogSource.boundsLonLat;
    const validBounds =
      Array.isArray(bounds) &&
      bounds.length === 4 &&
      bounds.every((v) => typeof v === 'number' && Number.isFinite(v));

    const opacity = typeof opts.opacity === 'number' ? opts.opacity : 1.0;
    const visible = opts.visible !== false;
    const tileSize = opts.tileSize ?? 256;
    const attribution = opts.attribution ?? '';

    const entry: RegistryEntry = {
      source: cogSource,
      render,
      revision: 0,
      sourceId,
      tileSize,
      attribution,
      bounds: validBounds ? (bounds as [number, number, number, number]) : undefined,
      opacity,
      visible,
      beforeId: opts.beforeId,
    };
    registry.set(key, entry);
    this.localKeys.set(opts.id, key);

    this.attachLayerToMap(opts.id, key, entry);

    if (opts.fitBounds !== false && validBounds) {
      this.map.fitBounds(
        [
          [bounds[0], bounds[1]],
          [bounds[2], bounds[3]],
        ],
        { padding: 40, duration: 1000 },
      );
    }

    let info: Record<string, unknown> = {};
    try {
      info = cogSource.info();
    } catch {
      info = {};
    }

    return {
      id: opts.id,
      bounds: validBounds ? bounds : [],
      crsLabel: cogSource.crsLabel,
      info,
    };
  }

  private attachLayerToMap(layerId: string, key: string, entry: RegistryEntry): void {
    if (this.map.getLayer(layerId)) {
      this.map.removeLayer(layerId);
    }
    if (this.map.getSource(entry.sourceId)) {
      this.map.removeSource(entry.sourceId);
    }

    const sourceSpec: maplibregl.RasterSourceSpecification = {
      type: 'raster',
      tiles: [this.tileUrl(key, entry.revision)],
      tileSize: entry.tileSize,
      attribution: entry.attribution,
      ...(entry.bounds ? { bounds: entry.bounds } : {}),
    };
    this.map.addSource(entry.sourceId, sourceSpec);

    const layerSpec: maplibregl.RasterLayerSpecification = {
      id: layerId,
      type: 'raster',
      source: entry.sourceId,
      paint: {
        'raster-opacity': entry.opacity,
      },
      layout: {
        visibility: entry.visible ? 'visible' : 'none',
      },
    };
    const beforeId =
      entry.beforeId && this.map.getLayer(entry.beforeId) ? entry.beforeId : undefined;
    this.map.addLayer(layerSpec, beforeId);
  }

  /**
   * Re-attach all open WASM COG layers after a basemap/style change.
   */
  reattachAll(): void {
    if (this.destroyed) return;
    const registry = getProtocolRegistry();
    for (const [layerId, key] of this.localKeys.entries()) {
      const entry = registry.get(key);
      if (entry && !this.map.getLayer(layerId)) {
        this.attachLayerToMap(layerId, key, entry);
      }
    }
  }

  /**
   * Record visibility change so reattachAll() preserves it across style switches.
   */
  setLayerVisibility(layerId: string, visible: boolean): void {
    const key = this.localKeys.get(layerId);
    if (!key) return;
    const entry = getProtocolRegistry().get(key);
    if (entry) entry.visible = visible;
  }

  /**
   * Record opacity change so reattachAll() preserves it across style switches.
   */
  setLayerOpacity(layerId: string, opacity: number): void {
    const key = this.localKeys.get(layerId);
    if (!key) return;
    const entry = getProtocolRegistry().get(key);
    if (entry) entry.opacity = opacity;
  }

  /**
   * Update render parameters on an existing WASM COG layer without re-uploading bytes.
   */
  updateLayer(opts: UpdateCogWasmLayerOptions): boolean {
    const key = this.localKeys.get(opts.id);
    if (!key) return false;
    const registry = getProtocolRegistry();
    const entry = registry.get(key);
    if (!entry) return false;

    const hasRenderChange =
      opts.bidx !== undefined ||
      opts.colormap !== undefined ||
      opts.vmin !== undefined ||
      opts.vmax !== undefined ||
      opts.rescale !== undefined ||
      opts.nodata !== undefined ||
      opts.stretch !== undefined ||
      opts.gamma !== undefined ||
      opts.reversed !== undefined;

    if (hasRenderChange) {
      entry.render = buildRenderOptions(opts, entry.render);
      entry.revision += 1;
      const src = this.map.getSource(entry.sourceId) as RasterTileSource | undefined;
      if (src && typeof src.setTiles === 'function') {
        src.setTiles([this.tileUrl(key, entry.revision)]);
      }
    }

    if (typeof opts.opacity === 'number') {
      entry.opacity = opts.opacity;
      if (this.map.getLayer(opts.id)) {
        this.map.setPaintProperty(opts.id, 'raster-opacity', opts.opacity);
      }
    }

    return true;
  }

  /**
   * Query band value(s) at a WGS84 coordinate on an existing WASM COG layer.
   */
  async queryPoint(
    layerId: string,
    lng: number,
    lat: number,
    bidx?: number[],
  ): Promise<{
    layerId: string;
    coordinates: [number, number];
    values: number[];
    band_names: string[];
    outside?: boolean;
  } | null> {
    const key = this.localKeys.get(layerId);
    if (!key) return null;
    const entry = getProtocolRegistry().get(key);
    if (!entry) return null;
    const result = await entry.source.point(lng, lat, bidx ? { bidx } : undefined);
    return { layerId, ...result };
  }

  /**
   * Check whether a layer ID is managed (or currently loading) by this manager.
   */
  hasLayer(layerId: string): boolean {
    return this.localKeys.has(layerId) || this.pendingTokens.has(layerId);
  }

  /**
   * Remove a WASM COG layer (or cancel its in-flight load) and free its registry entry.
   */
  removeLayer(layerId: string): boolean {
    const hadPending = this.pendingTokens.delete(layerId);
    const key = this.localKeys.get(layerId);
    if (!key) return hadPending;
    const registry = getProtocolRegistry();
    const entry = registry.get(key);

    if (this.map.getLayer(layerId)) {
      this.map.removeLayer(layerId);
    }
    if (entry && this.map.getSource(entry.sourceId)) {
      this.map.removeSource(entry.sourceId);
    }

    registry.delete(key);
    this.localKeys.delete(layerId);
    return true;
  }

  /**
   * Remove all layers belonging to this renderer instance.
   */
  destroy(): void {
    this.destroyed = true;
    this.pendingTokens.clear();
    const registry = getProtocolRegistry();
    for (const [layerId, key] of this.localKeys.entries()) {
      const entry = registry.get(key);
      if (this.map) {
        if (this.map.getLayer(layerId)) {
          this.map.removeLayer(layerId);
        }
        if (entry && this.map.getSource(entry.sourceId)) {
          this.map.removeSource(entry.sourceId);
        }
      }
      registry.delete(key);
    }
    this.localKeys.clear();
  }
}
