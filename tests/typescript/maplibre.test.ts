/**
 * Tests for MapLibre renderer and anywidget render function.
 */

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import * as maplibregl from 'maplibre-gl';
import { createMockModel, MockModel } from './helpers/mockModel';
import { MapLibreRenderer } from '../../src/maplibre/MapLibreRenderer';
import maplibreModule from '../../src/maplibre/index';

describe('MapLibreRenderer and anywidget render', () => {
  let model: MockModel;
  let el: HTMLElement;

  beforeEach(() => {
    vi.clearAllMocks();
    model = createMockModel({
      width: '100%',
      height: '500px',
      center: [-122.4, 37.8],
      zoom: 10,
      style: 'https://demotiles.maplibre.org/style.json',
    });
    el = document.createElement('div');
    document.body.appendChild(el);
  });

  afterEach(() => {
    el.remove();
  });

  it('render() creates a MapLibre container inside el with model dimensions', async () => {
    const cleanup = maplibreModule.render({ model: model as any, el });

    await vi.waitFor(() => {
      expect(el.firstElementChild).not.toBeNull();
    });

    const container = el.firstElementChild as HTMLElement;
    expect(container.style.width).toBe('100%');
    expect(container.style.height).toBe('500px');
    expect(el._mapRenderer).toBeInstanceOf(MapLibreRenderer);
    expect(typeof cleanup).toBe('function');

    cleanup();
    expect(el._mapRenderer).toBeUndefined();
  });

  it('re-render cleans up the previous instance', async () => {
    maplibreModule.render({ model: model as any, el });
    await vi.waitFor(() => {
      expect(el._mapRenderer).toBeInstanceOf(MapLibreRenderer);
    });

    const firstRenderer = el._mapRenderer!;
    const destroySpy = vi.spyOn(firstRenderer, 'destroy');

    const cleanup2 = maplibreModule.render({ model: model as any, el });
    await vi.waitFor(() => {
      expect(el._mapRenderer).not.toBe(firstRenderer);
    });

    expect(destroySpy).toHaveBeenCalledTimes(1);
    cleanup2();
  });

  it('registers model trait listeners after initialization', async () => {
    expect(model.getListeners().size).toBe(0);
    const renderer = new MapLibreRenderer(model as any, el);
    await renderer.initialize();

    const listeners = model.getListeners();
    expect(listeners.has('change:center')).toBe(true);
    expect(listeners.has('change:zoom')).toBe(true);
    expect(listeners.has('change:style')).toBe(true);
    expect(listeners.has('change:_js_calls')).toBe(true);

    renderer.destroy();
  });

  it('executes real renderer method handlers (flyTo, fitBounds, addSource, addLayer, setVisibility, removeLayer)', async () => {
    const renderer = new MapLibreRenderer(model as any, el);
    await renderer.initialize();

    const mapInstance = (maplibregl.Map as any).mock.results[0].value;
    const sources = new Map<string, any>();
    const layers = new Map<string, any>();
    mapInstance.addSource.mockImplementation((id: string, cfg: any) => {
      sources.set(id, cfg);
    });
    mapInstance.getSource.mockImplementation((id: string) => sources.get(id) ?? null);
    mapInstance.addLayer.mockImplementation((cfg: any) => {
      layers.set(cfg.id, cfg);
    });
    mapInstance.getLayer.mockImplementation((id: string) => layers.get(id) ?? null);
    mapInstance.removeLayer.mockImplementation((id: string) => {
      layers.delete(id);
    });

    model.set('_js_calls', [
      { id: 1, method: 'flyTo', args: [-74.0, 40.7], kwargs: { zoom: 12, duration: 500 } },
      { id: 2, method: 'fitBounds', args: [[-122.5, 37.7, -122.3, 37.9]], kwargs: { padding: 20 } },
      {
        id: 3,
        method: 'addSource',
        args: ['cities-src'],
        kwargs: {
          type: 'geojson',
          data: { type: 'FeatureCollection', features: [] },
        },
      },
      {
        id: 4,
        method: 'addLayer',
        args: [],
        kwargs: { id: 'cities-layer', type: 'circle', source: 'cities-src' },
      },
      { id: 5, method: 'setVisibility', args: ['cities-layer', false], kwargs: {} },
      { id: 6, method: 'setOpacity', args: ['cities-layer', 0.4], kwargs: {} },
      { id: 7, method: 'removeLayer', args: ['cities-layer'], kwargs: {} },
    ]);
    model.trigger('change:_js_calls');

    expect(mapInstance.flyTo).toHaveBeenCalledWith(
      expect.objectContaining({ center: [-74.0, 40.7], zoom: 12 }),
    );
    expect(mapInstance.fitBounds).toHaveBeenCalled();
    expect(mapInstance.addSource).toHaveBeenCalledWith(
      'cities-src',
      expect.objectContaining({ type: 'geojson' }),
    );
    expect(mapInstance.addLayer).toHaveBeenCalledWith(
      expect.objectContaining({ id: 'cities-layer', type: 'circle' }),
      undefined,
    );
    expect(mapInstance.setLayoutProperty).toHaveBeenCalledWith(
      'cities-layer',
      'visibility',
      'none',
    );
    expect(mapInstance.setPaintProperty).toHaveBeenCalledWith(
      'cities-layer',
      'circle-opacity',
      0.4,
    );
    expect(mapInstance.removeLayer).toHaveBeenCalledWith('cities-layer');

    renderer.destroy();
    expect(mapInstance.remove).toHaveBeenCalledTimes(1);
  });

  it('adds and removes markers through the real MapLibreRenderer', async () => {
    const renderer = new MapLibreRenderer(model as any, el);
    await renderer.initialize();

    model.set('_js_calls', [
      { id: 1, method: 'addMarker', args: [-122.4, 37.8], kwargs: { id: 'm1', popup: 'SF' } },
      { id: 2, method: 'removeMarker', args: ['m1'], kwargs: {} },
    ]);
    model.trigger('change:_js_calls');

    expect(maplibregl.Marker).toHaveBeenCalled();
    const markerInst = (maplibregl.Marker as any).mock.results[0].value;
    expect(markerInst.setLngLat).toHaveBeenCalledWith([-122.4, 37.8]);
    expect(markerInst.addTo).toHaveBeenCalled();
    expect(markerInst.remove).toHaveBeenCalled();

    renderer.destroy();
  });

  it('handles Phase 2 async RPCs (rpcGetVisibleFeatures, rpcGetLayerData, rpcQueryCogWasmPoint)', async () => {
    const renderer = new MapLibreRenderer(model as any, el);
    await renderer.initialize();

    const mapInstance = (maplibregl.Map as any).mock.results[0].value;
    mapInstance.queryRenderedFeatures = vi.fn(() => [
      {
        type: 'Feature',
        id: 1,
        geometry: { type: 'Point', coordinates: [-122.4, 37.8] },
        properties: { name: 'SF' },
        layer: { id: 'cities' },
        source: 'cities-src',
      },
    ]);
    mapInstance.getLayer = vi.fn((id: string) =>
      id === 'cities' ? { id: 'cities', source: 'cities-src' } : null,
    );
    mapInstance.querySourceFeatures = vi.fn((srcId: string) =>
      srcId === 'cities-src'
        ? [
            {
              type: 'Feature',
              id: 1,
              geometry: { type: 'Point', coordinates: [-122.4, 37.8] },
              properties: { name: 'SF' },
            },
          ]
        : [],
    );

    model.send.mockClear();
    model.trigger('msg:custom', {
      type: 'js_rpc',
      request_id: 'req-vis',
      method: 'rpcGetVisibleFeatures',
      args: [],
      kwargs: { layers: ['cities'] },
    });
    model.trigger('msg:custom', {
      type: 'js_rpc',
      request_id: 'req-data',
      method: 'rpcGetLayerData',
      args: [],
      kwargs: { sourceId: 'cities' },
    });
    model.trigger('msg:custom', {
      type: 'js_rpc',
      request_id: 'req-cog',
      method: 'rpcQueryCogWasmPoint',
      args: [],
      kwargs: { id: 'missing-cog', lng: -122.4, lat: 37.8 },
    });

    await vi.waitFor(() => {
      expect(model.send).toHaveBeenCalledTimes(3);
    });

    const responses = Object.fromEntries(
      model.send.mock.calls.map((c: any[]) => [c[0].request_id, c[0]]),
    );

    expect(responses['req-vis'].error).toBeNull();
    expect(responses['req-vis'].result.type).toBe('FeatureCollection');
    expect(responses['req-vis'].result.features).toHaveLength(1);
    expect(responses['req-vis'].result.features[0].properties.name).toBe('SF');

    expect(responses['req-data'].error).toBeNull();
    expect(responses['req-data'].result.type).toBe('FeatureCollection');
    expect(responses['req-data'].result.features).toHaveLength(1);

    expect(responses['req-cog'].error).toBeNull();
    expect(responses['req-cog'].result).toBeNull();

    renderer.destroy();
  });

  it('forwards beforeId to map.addLayer in addGeoJSON, addTileLayer, and addChoropleth', async () => {
    const renderer = new MapLibreRenderer(model as any, el);
    await renderer.initialize();

    const mapInstance = (maplibregl.Map as any).mock.results[0].value;
    const layers = new Map<string, any>([['labels', { id: 'labels', type: 'symbol' }]]);
    const sources = new Map<string, any>();
    mapInstance.getLayer.mockImplementation((id: string) => layers.get(id) ?? null);
    mapInstance.getSource.mockImplementation((id: string) => sources.get(id) ?? null);
    mapInstance.addSource.mockImplementation((id: string, cfg: any) => sources.set(id, cfg));
    mapInstance.addLayer.mockImplementation((cfg: any) => layers.set(cfg.id, cfg));

    model.set('_js_calls', [
      {
        id: 1,
        method: 'addGeoJSON',
        args: [],
        kwargs: {
          name: 'pts',
          data: { type: 'FeatureCollection', features: [] },
          layerType: 'circle',
          beforeId: 'labels',
        },
      },
      {
        id: 2,
        method: 'addTileLayer',
        args: ['https://tile.example.com/{z}/{x}/{y}.png'],
        kwargs: { name: 'tiles', beforeId: 'labels' },
      },
      {
        id: 3,
        method: 'addChoropleth',
        args: [],
        kwargs: {
          name: 'choro',
          data: { type: 'FeatureCollection', features: [] },
          stepExpression: ['step', ['get', 'v'], '#fff'],
          hover: false,
          beforeId: 'labels',
        },
      },
    ]);
    model.trigger('change:_js_calls');

    const calls = mapInstance.addLayer.mock.calls;
    expect(calls).toContainEqual([expect.objectContaining({ id: 'pts' }), 'labels']);
    expect(calls).toContainEqual([expect.objectContaining({ id: 'tiles' }), 'labels']);
    expect(calls).toContainEqual([expect.objectContaining({ id: 'choro' }), 'labels']);
    expect(calls).toContainEqual([expect.objectContaining({ id: 'choro-outline' }), 'labels']);

    renderer.destroy();
  });
});
