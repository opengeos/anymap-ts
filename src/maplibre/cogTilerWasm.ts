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

export const COG_TILER_WASM_VERSION = '0.6.1';
export const COG_TILER_WASM_URL = `https://esm.sh/cog-tiler-wasm@${COG_TILER_WASM_VERSION}`;
export const COG_WASM_PROTOCOL = 'cog-wasm';

const MODULE_OVERRIDE_SYMBOL = Symbol.for('anymap-ts.cog-tiler-wasm.override');
const PROTOCOL_REGISTRY_SYMBOL = Symbol.for('anymap-ts.cog-wasm.registry');
const PROTOCOL_REGISTERED_SYMBOL = Symbol.for('anymap-ts.cog-wasm.registered');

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
}

type GlobalCogWasmState = typeof globalThis & {
  [MODULE_OVERRIDE_SYMBOL]?: CogTilerWasmModule;
  [PROTOCOL_REGISTRY_SYMBOL]?: globalThis.Map<string, RegistryEntry>;
  [PROTOCOL_REGISTERED_SYMBOL]?: boolean;
};

const moduleCache = new globalThis.Map<string, Promise<CogTilerWasmModule>>();

let instanceCounter = 0;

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
 * Register the shared `cog-wasm://` MapLibre custom protocol once globally.
 */
export function ensureCogWasmProtocol(
  addProtocolFn: typeof maplibregl.addProtocol = maplibregl.addProtocol,
): void {
  const g = globalThis as GlobalCogWasmState;
  if (g[PROTOCOL_REGISTERED_SYMBOL]) return;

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
  g[PROTOCOL_REGISTERED_SYMBOL] = true;
}

/**
 * Manages cog-tiler-wasm raster layers for a single MapLibreRenderer instance.
 */
export class CogWasmLayerManager {
  private readonly instanceId: string;
  private readonly map: MapLibreMap;
  private readonly localKeys: globalThis.Map<string, string> = new globalThis.Map();
  private readonly addProtocolFn: typeof maplibregl.addProtocol;

  constructor(
    map: MapLibreMap,
    addProtocolFn: typeof maplibregl.addProtocol = maplibregl.addProtocol,
  ) {
    this.map = map;
    this.instanceId = `m${++instanceCounter}`;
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
   */
  async addLayer(opts: AddCogWasmLayerOptions): Promise<{
    id: string;
    bounds: number[];
    crsLabel: string;
    info: Record<string, unknown>;
  }> {
    ensureCogWasmProtocol(this.addProtocolFn);
    const mod = await loadCogTilerWasm(opts.cogTilerUrl || COG_TILER_WASM_URL);

    let cogInput: string | Uint8Array | ArrayBuffer;
    if (opts.isBase64 && typeof opts.source === 'string') {
      cogInput = decodeBase64ToBytes(opts.source);
    } else {
      cogInput = opts.source;
    }

    const cogSource = await mod.openCog(cogInput);
    const key = this.layerKey(opts.id);
    const sourceId = `${opts.id}-cog-wasm-source`;
    const render = buildRenderOptions(opts);
    const registry = getProtocolRegistry();

    // Remove existing layer with same ID if replacing
    if (this.localKeys.has(opts.id)) {
      this.removeLayer(opts.id);
    }

    const entry: RegistryEntry = {
      source: cogSource,
      render,
      revision: 0,
      sourceId,
    };
    registry.set(key, entry);
    this.localKeys.set(opts.id, key);

    const bounds = cogSource.boundsLonLat;
    const validBounds =
      Array.isArray(bounds) &&
      bounds.length === 4 &&
      bounds.every((v) => typeof v === 'number' && Number.isFinite(v));

    if (this.map.getLayer(opts.id)) {
      this.map.removeLayer(opts.id);
    }
    if (this.map.getSource(sourceId)) {
      this.map.removeSource(sourceId);
    }

    const sourceSpec: maplibregl.RasterSourceSpecification = {
      type: 'raster',
      tiles: [this.tileUrl(key, entry.revision)],
      tileSize: opts.tileSize ?? 256,
      attribution: opts.attribution ?? '',
      ...(validBounds
        ? { bounds: bounds as [number, number, number, number] }
        : {}),
    };
    this.map.addSource(sourceId, sourceSpec);

    const opacity = typeof opts.opacity === 'number' ? opts.opacity : 1.0;
    const visible = opts.visible !== false;
    const layerSpec: maplibregl.RasterLayerSpecification = {
      id: opts.id,
      type: 'raster',
      source: sourceId,
      paint: {
        'raster-opacity': opacity,
      },
      layout: {
        visibility: visible ? 'visible' : 'none',
      },
    };
    this.map.addLayer(layerSpec, opts.beforeId);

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

    if (typeof opts.opacity === 'number' && this.map.getLayer(opts.id)) {
      this.map.setPaintProperty(opts.id, 'raster-opacity', opts.opacity);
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
   * Check whether a layer ID is managed by this manager.
   */
  hasLayer(layerId: string): boolean {
    return this.localKeys.has(layerId);
  }

  /**
   * Remove a WASM COG layer and free its registry entry.
   */
  removeLayer(layerId: string): boolean {
    const key = this.localKeys.get(layerId);
    if (!key) return false;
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
