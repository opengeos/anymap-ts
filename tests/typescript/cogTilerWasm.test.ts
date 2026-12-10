/**
 * Tests for client-side cog-tiler-wasm integration in MapLibre.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  buildRenderOptions,
  COG_WASM_PROTOCOL,
  CogWasmLayerManager,
  decodeBase64ToBytes,
  ensureCogWasmProtocol,
  loadCogTilerWasm,
  parseCogWasmTileUrl,
  setCogTilerWasmOverride,
  type CogTilerWasmModule,
  type CogWasmSource,
} from '../../src/maplibre/cogTilerWasm';

const PROTOCOL_REGISTERED_SYMBOL = Symbol.for('anymap-ts.cog-wasm.registered');
const PROTOCOL_REGISTRY_SYMBOL = Symbol.for('anymap-ts.cog-wasm.registry');

function createMockMap() {
  const sources = new Map<string, any>();
  const layers = new Map<string, any>();

  return {
    sources,
    layers,
    addSource: vi.fn((id: string, spec: any) => {
      const src = {
        ...spec,
        setTiles: vi.fn((tiles: string[]) => {
          src.tiles = tiles;
        }),
      };
      sources.set(id, src);
    }),
    getSource: vi.fn((id: string) => sources.get(id)),
    removeSource: vi.fn((id: string) => {
      sources.delete(id);
    }),
    addLayer: vi.fn((spec: any, beforeId?: string) => {
      layers.set(spec.id, { ...spec, beforeId });
    }),
    getLayer: vi.fn((id: string) => layers.get(id)),
    removeLayer: vi.fn((id: string) => {
      layers.delete(id);
    }),
    setPaintProperty: vi.fn((id: string, prop: string, val: unknown) => {
      const l = layers.get(id);
      if (l) {
        l.paint = { ...(l.paint || {}), [prop]: val };
      }
    }),
    fitBounds: vi.fn(),
  };
}

function createMockCogSource(overrides: Partial<CogWasmSource> = {}): CogWasmSource {
  return {
    mode: 'warp',
    crsLabel: 'warped from EPSG:32615',
    boundsLonLat: [-90.5, 29.0, -89.5, 30.0],
    hasPalette: false,
    renderTilePNG: vi.fn(async () => new Uint8Array([137, 80, 78, 71])),
    info: vi.fn(() => ({ count: 3, dtype: 'float32' })),
    point: vi.fn(async (lon: number, lat: number) => ({
      coordinates: [lon, lat] as [number, number],
      values: [0.12, 0.24, 0.36],
      band_names: ['b1', 'b2', 'b3'],
    })),
    ...overrides,
  };
}

describe('cogTilerWasm', () => {
  beforeEach(() => {
    delete (globalThis as Record<symbol, unknown>)[PROTOCOL_REGISTERED_SYMBOL];
    delete (globalThis as Record<symbol, unknown>)[PROTOCOL_REGISTRY_SYMBOL];
    setCogTilerWasmOverride(null);
  });

  afterEach(() => {
    setCogTilerWasmOverride(null);
    delete (globalThis as Record<symbol, unknown>)[PROTOCOL_REGISTERED_SYMBOL];
    delete (globalThis as Record<symbol, unknown>)[PROTOCOL_REGISTRY_SYMBOL];
  });

  it('decodes base64 payloads into Uint8Array bytes', () => {
    const encoded = btoa('II*\0test');
    const bytes = decodeBase64ToBytes(encoded);
    expect(bytes).toBeInstanceOf(Uint8Array);
    expect(Array.from(bytes.slice(0, 4))).toEqual([73, 73, 42, 0]);
  });

  it('builds render options from vmin/vmax/rescale/colormap/bidx/stretch/gamma', () => {
    const render = buildRenderOptions({
      bidx: [3, 2, 1],
      colormap: 'turbo',
      vmin: 0.0,
      vmax: 0.5,
      nodata: -9999,
      stretch: 'sqrt',
      gamma: 1.4,
      reversed: true,
    });
    expect(render).toEqual({
      bidx: [3, 2, 1],
      colormap: 'turbo',
      min: 0.0,
      max: 0.5,
      nodata: -9999,
      stretch: 'sqrt',
      gamma: 1.4,
      reversed: true,
    });
  });

  it('parses valid cog-wasm tile URLs and rejects invalid ones', () => {
    expect(parseCogWasmTileUrl('cog-wasm://m1/emit%20scene/2/10/256/400')).toEqual({
      key: 'm1/emit%20scene',
      z: 10,
      x: 256,
      y: 400,
    });
    expect(parseCogWasmTileUrl('https://example.com/1/2/3')).toBeNull();
    expect(parseCogWasmTileUrl('cog-wasm://bad/url')).toBeNull();
    expect(parseCogWasmTileUrl('cog-wasm://m1/id/0/a/1/2')).toBeNull();
  });

  it('adds, renders tiles, restyles in place, queries points, and removes a WASM COG layer', async () => {
    const cogSource = createMockCogSource();
    const openCog = vi.fn(async () => cogSource);
    const init = vi.fn(async () => undefined);
    const mockMod: CogTilerWasmModule = { init, openCog };
    setCogTilerWasmOverride(mockMod);

    let registeredHandler: ((params: { url: string }) => Promise<{ data: Uint8Array }>) | null = null;
    const addProtocol = vi.fn((name: string, handler: any) => {
      expect(name).toBe(COG_WASM_PROTOCOL);
      registeredHandler = handler;
    });

    const map = createMockMap();
    const manager = new CogWasmLayerManager(map as any, addProtocol as any);

    const payload = btoa('fake-cog-bytes');
    const loaded = await manager.addLayer({
      id: 'emit-rgb',
      source: payload,
      isBase64: true,
      bidx: [1, 2, 3],
      vmin: 0,
      vmax: 0.3,
      opacity: 0.85,
      fitBounds: true,
    });

    expect(init).toHaveBeenCalledTimes(1);
    expect(openCog).toHaveBeenCalledTimes(1);
    expect((openCog.mock.calls[0] as unknown[])[0]).toBeInstanceOf(Uint8Array);
    expect(loaded.id).toBe('emit-rgb');
    expect(loaded.bounds).toEqual([-90.5, 29.0, -89.5, 30.0]);
    expect(map.addSource).toHaveBeenCalledTimes(1);
    expect(map.addLayer).toHaveBeenCalledTimes(1);
    expect(map.fitBounds).toHaveBeenCalledWith(
      [
        [-90.5, 29.0],
        [-89.5, 30.0],
      ],
      { padding: 40, duration: 1000 },
    );

    // Tile protocol resolves tile through registered CogSource
    const src = map.getSource('emit-rgb-cog-wasm-source');
    const tileTemplate: string = src.tiles[0];
    const concreteTileUrl = tileTemplate
      .replace('{z}', '8')
      .replace('{x}', '64')
      .replace('{y}', '105');

    expect(registeredHandler).not.toBeNull();
    const tileResp = await registeredHandler!({ url: concreteTileUrl });
    expect(Array.from(tileResp.data)).toEqual([137, 80, 78, 71]);
    expect(cogSource.renderTilePNG).toHaveBeenCalledWith(
      8,
      64,
      105,
      expect.objectContaining({ bidx: [1, 2, 3], min: 0, max: 0.3 }),
    );

    // Restyle in place bumps revision and refreshes MapLibre tiles without reopening COG
    const updated = manager.updateLayer({
      id: 'emit-rgb',
      colormap: 'viridis',
      vmin: 0.01,
      vmax: 0.25,
      opacity: 0.6,
    });
    expect(updated).toBe(true);
    expect(openCog).toHaveBeenCalledTimes(1);
    expect(src.setTiles).toHaveBeenCalledTimes(1);
    expect(src.tiles[0]).toContain('/1/{z}/{x}/{y}');
    expect(map.setPaintProperty).toHaveBeenCalledWith('emit-rgb', 'raster-opacity', 0.6);

    // Point query forwards to CogSource.point
    const pt = await manager.queryPoint('emit-rgb', -90.0, 29.5, [1, 2, 3]);
    expect(pt).toEqual({
      layerId: 'emit-rgb',
      coordinates: [-90.0, 29.5],
      values: [0.12, 0.24, 0.36],
      band_names: ['b1', 'b2', 'b3'],
    });

    // Removal cleans up map layer, source, and protocol registry
    expect(manager.hasLayer('emit-rgb')).toBe(true);
    expect(manager.removeLayer('emit-rgb')).toBe(true);
    expect(manager.hasLayer('emit-rgb')).toBe(false);
    expect(map.removeLayer).toHaveBeenCalledWith('emit-rgb');
    expect(map.removeSource).toHaveBeenCalledWith('emit-rgb-cog-wasm-source');

    const emptyAfterRemoval = await registeredHandler!({ url: concreteTileUrl });
    expect(emptyAfterRemoval.data.length).toBe(0);
  });

  it('registers the cog-wasm protocol only once across multiple calls', () => {
    const addProtocol = vi.fn();
    ensureCogWasmProtocol(addProtocol as any);
    ensureCogWasmProtocol(addProtocol as any);
    expect(addProtocol).toHaveBeenCalledTimes(1);
  });

  it('caches loadCogTilerWasm when override is set', async () => {
    const init = vi.fn(async () => undefined);
    const mod: CogTilerWasmModule = {
      init,
      openCog: vi.fn(async () => createMockCogSource()),
    };
    setCogTilerWasmOverride(mod);

    const m1 = await loadCogTilerWasm();
    const m2 = await loadCogTilerWasm();
    expect(m1).toBe(mod);
    expect(m2).toBe(mod);
    expect(init).toHaveBeenCalledTimes(1);
  });
});
