/**
 * Tests for MapLibre layer control adapters:
 * COGLayerAdapter, DeckLayerAdapter, MarkerLayerAdapter, and ZarrLayerAdapter.
 */

import { describe, it, expect, vi } from 'vitest';
import {
  COGLayerAdapter,
  DeckLayerAdapter,
  MarkerLayerAdapter,
  ZarrLayerAdapter,
} from '../../src/maplibre/adapters';

function createMockMap(hasSentinel = false) {
  return {
    getLayer: vi.fn((id: string) => (hasSentinel && id === '__deck-overlay-anchor' ? { id } : null)),
    triggerRepaint: vi.fn(),
  } as any;
}

function createFakeDeckLayer(props: Record<string, unknown> = {}) {
  const layer: any = {
    props: { visible: true, opacity: 1, ...props },
    clone(patch: Record<string, unknown>) {
      return createFakeDeckLayer({ ...layer.props, ...patch });
    },
  };
  return layer;
}

describe('COGLayerAdapter', () => {
  it('manages COG visibility, opacity, friendly names, sentinel beforeId, and change listeners', () => {
    const map = createMockMap(true);
    const overlay = { setProps: vi.fn() } as any;
    const layers = new Map<string, unknown>([['cog-sentinel_ndvi', createFakeDeckLayer()]]);

    const adapter = new COGLayerAdapter(map, overlay, layers);
    expect(adapter.type).toBe('cog');
    expect(adapter.getSymbolType()).toBe('cog');
    expect(adapter.getLayerIds()).toEqual(['cog-sentinel_ndvi']);
    expect(adapter.getName('cog-sentinel_ndvi')).toBe('Sentinel Ndvi');
    expect(adapter.getLayerState('missing')).toBeNull();
    expect(adapter.getLayerState('cog-sentinel_ndvi')).toEqual({
      visible: true,
      opacity: 1,
      name: 'Sentinel Ndvi',
    });

    adapter.setVisibility('cog-sentinel_ndvi', false);
    expect(adapter.getLayerState('cog-sentinel_ndvi')?.visible).toBe(false);
    expect((layers.get('cog-sentinel_ndvi') as any).props.beforeId).toBe('__deck-overlay-anchor');

    adapter.setOpacity('cog-sentinel_ndvi', 0.35);
    expect(adapter.getLayerState('cog-sentinel_ndvi')?.opacity).toBe(0.35);
    expect(overlay.setProps).toHaveBeenCalledTimes(2);
    expect(map.triggerRepaint).toHaveBeenCalledTimes(2);

    const events: Array<[string, string]> = [];
    const unsubscribe = adapter.onLayerChange((ev, id) => events.push([ev, id]));
    adapter.notifyLayerAdded('cog-1');
    adapter.notifyLayerRemoved('cog-1');
    unsubscribe();
    adapter.notifyLayerAdded('cog-2');
    expect(events).toEqual([
      ['add', 'cog-1'],
      ['remove', 'cog-1'],
    ]);
  });
});

describe('DeckLayerAdapter', () => {
  it('maps layer prefixes to display names, symbol types, visibility, and opacity', () => {
    const map = createMockMap(false);
    const overlay = { setProps: vi.fn() } as any;
    const layers = new Map<string, unknown>([
      ['scatterplot-0', createFakeDeckLayer({ opacity: 0.8 })],
      ['arc-flight_routes', createFakeDeckLayer()],
      ['hexagon-density', createFakeDeckLayer()],
      ['heatmap-crime', createFakeDeckLayer()],
      ['text-labels', createFakeDeckLayer()],
      ['column-buildings', createFakeDeckLayer()],
      ['cog-dem', createFakeDeckLayer()],
    ]);

    const adapter = new DeckLayerAdapter(map, overlay, layers);
    expect(adapter.getName('scatterplot-0')).toBe('Scatterplot Layer');
    expect(adapter.getName('arc-flight_routes')).toBe('Flight Routes');
    expect(adapter.getSymbolType('scatterplot-0')).toBe('circle');
    expect(adapter.getSymbolType('arc-flight_routes')).toBe('line');
    expect(adapter.getSymbolType('hexagon-density')).toBe('fill');
    expect(adapter.getSymbolType('heatmap-crime')).toBe('heatmap');
    expect(adapter.getSymbolType('text-labels')).toBe('symbol');
    expect(adapter.getSymbolType('column-buildings')).toBe('fill-extrusion');
    expect(adapter.getSymbolType('cog-dem')).toBe('raster');
    expect(adapter.getSymbolType('custom-layer')).toBe('deck');

    adapter.setVisibility('scatterplot-0', false);
    adapter.setOpacity('scatterplot-0', 0.25);
    expect(adapter.getLayerState('scatterplot-0')).toEqual({
      visible: false,
      opacity: 0.25,
      name: 'Scatterplot Layer',
    });
    expect(overlay.setProps).toHaveBeenCalledTimes(2);
  });
});

describe('MarkerLayerAdapter', () => {
  it('tracks marker groups, visibility, opacity, naming, and removal', () => {
    const map = createMockMap(false);
    const el1 = document.createElement('div');
    const marker1 = {
      addTo: vi.fn().mockReturnThis(),
      remove: vi.fn(),
      getElement: () => el1,
    } as any;

    const adapter = new MarkerLayerAdapter(map);
    const events: Array<[string, string]> = [];
    adapter.onLayerChange((ev, id) => events.push([ev, id]));

    adapter.addMarkerGroup('markers-0', 'markers-0', [marker1]);
    expect(adapter.getLayerIds()).toEqual(['markers-0']);
    expect(adapter.getName('markers-0')).toBe('Markers 1');
    expect(adapter.getName('marker-2')).toBe('Marker 3');

    adapter.setOpacity('markers-0', 0.4);
    expect(el1.style.opacity).toBe('0.4');

    adapter.setVisibility('markers-0', false);
    expect(marker1.remove).toHaveBeenCalledTimes(1);

    adapter.setVisibility('markers-0', true);
    expect(marker1.addTo).toHaveBeenCalledWith(map);
    expect(el1.style.opacity).toBe('0.4');

    adapter.removeLayer('markers-0');
    expect(adapter.getLayerIds()).toEqual([]);
    expect(events).toEqual([
      ['add', 'markers-0'],
      ['remove', 'markers-0'],
    ]);
  });
});

describe('ZarrLayerAdapter', () => {
  it('hides/restores Zarr opacity cleanly and tracks visibility state', () => {
    const map = createMockMap(false);
    const zarrLayer: any = {
      opacity: 0.85,
      setOpacity: vi.fn((v: number) => {
        zarrLayer.opacity = v;
      }),
    };
    const zarrLayers = new Map<string, any>([['zarr-sst_anomaly', zarrLayer]]);

    const adapter = new ZarrLayerAdapter(map, zarrLayers);
    adapter.notifyLayerAdded('zarr-sst_anomaly');
    expect(adapter.getName('zarr-sst_anomaly')).toBe('Sst Anomaly');
    expect(adapter.getSymbolType()).toBe('zarr');
    expect(adapter.getLayerState('zarr-sst_anomaly')).toEqual({
      visible: true,
      opacity: 0.85,
      name: 'Sst Anomaly',
    });

    adapter.setVisibility('zarr-sst_anomaly', false);
    expect(zarrLayer.setOpacity).toHaveBeenCalledWith(0);
    expect(adapter.getLayerState('zarr-sst_anomaly')?.visible).toBe(false);

    // Updating opacity while hidden should store it without showing the layer
    adapter.setOpacity('zarr-sst_anomaly', 0.5);
    expect(zarrLayer.opacity).toBe(0);

    // Restoring visibility applies the updated opacity
    adapter.setVisibility('zarr-sst_anomaly', true);
    expect(zarrLayer.setOpacity).toHaveBeenLastCalledWith(0.5);
    expect(map.triggerRepaint).toHaveBeenCalledTimes(3);
  });
});
