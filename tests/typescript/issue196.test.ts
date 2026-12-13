/**
 * Regression tests for Issue #196 covering sync protocol, StateManager,
 * layer lifecycle, style switches, async cancellation, draw data, cog-wasm,
 * MapLibre/Mapbox/OpenLayers/Cesium/KeplerGL/Potree parity.
 */

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { BaseMapRenderer } from '../../src/core/BaseMapRenderer';
import { StateManager } from '../../src/core/StateManager';
import {
  CogWasmLayerManager,
  ensureCogWasmProtocol,
  setCogTilerWasmOverride,
} from '../../src/maplibre/cogTilerWasm';
import { MapLibreRenderer } from '../../src/maplibre/MapLibreRenderer';
import { MapboxRenderer } from '../../src/mapbox/MapboxRenderer';
import { createMockModel, MockModel } from './helpers/mockModel';

// Minimal concrete renderer for BaseMapRenderer custom-message tests
class DummyRenderer extends BaseMapRenderer<Record<string, unknown>> {
  async initialize(): Promise<void> {
    this.createMapContainer();
    this.map = {};
    this.setupModelListeners();
    this.isMapReady = true;
    this.processPendingCalls();
  }
  destroy(): void {
    this.removeModelListeners();
    this.mapContainer?.remove();
    this.map = null;
  }
  protected createMap(): Record<string, unknown> { return {}; }
  protected onCenterChange(): void {}
  protected onZoomChange(): void {}
  protected onStyleChange(): void {}
  public reg(name: string, fn: (a: unknown[], k: Record<string, unknown>) => void) {
    this.registerMethod(name, fn);
  }
}

describe('Issue #196: Sync protocol & local StateManager', () => {
  it('BaseMapRenderer sends request_replay and deduplicates msg:custom calls', async () => {
    const model = createMockModel();
    const el = document.createElement('div');
    const renderer = new DummyRenderer(model, el);
    const spy = vi.fn();
    renderer.reg('ping', spy);

    await renderer.initialize();

    expect(model.send).toHaveBeenCalledWith({
      type: 'request_replay',
      after_id: 0,
    });

    model.trigger('msg:custom', {
      type: 'js_calls_replay',
      calls: [
        { id: 1, method: 'ping', args: ['a'], kwargs: {} },
        { id: 2, method: 'ping', args: ['b'], kwargs: {} },
      ],
    });
    // Duplicate replay or live call with id 2 must not execute twice
    model.trigger('msg:custom', {
      type: 'js_call',
      call: { id: 2, method: 'ping', args: ['b'], kwargs: {} },
    });
    model.trigger('msg:custom', {
      type: 'js_call',
      call: { id: 3, method: 'ping', args: ['c'], kwargs: {} },
    });

    expect(spy).toHaveBeenCalledTimes(3);
    expect(spy.mock.calls.map((c) => c[0][0])).toEqual(['a', 'b', 'c']);
    renderer.destroy();
  });

  it('StateManager stays local and never writes back to model traits', () => {
    const model = createMockModel();
    const setSpy = vi.spyOn(model, 'set');
    const sm = new StateManager(model);

    sm.addSource('s1', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
    sm.addLayer('l1', { id: 'l1', type: 'circle', source: 's1' });
    sm.setLayerVisibility('l1', false);
    sm.setLayerOpacity('l1', 0.4);
    sm.addControl('c1', 'navigation', 'top-right');
    sm.removeLayer('l1');
    sm.removeSource('s1');
    sm.removeControl('c1');

    expect(setSpy).not.toHaveBeenCalled();
    expect(model.save_changes).not.toHaveBeenCalled();
    expect(sm.getLayers()).toEqual({});
    expect(sm.getSources()).toEqual({});
    expect(sm.getControls()).toEqual({});
  });
});

describe('Issue #196: cog-wasm protocol per-bundle registration & async cancellation', () => {
  afterEach(() => {
    setCogTilerWasmOverride(null);
  });

  it('registers cog-wasm once per distinct addProtocolFn (separate bundles)', () => {
    const addProtoA = vi.fn();
    const addProtoB = vi.fn();

    ensureCogWasmProtocol(addProtoA as any);
    ensureCogWasmProtocol(addProtoA as any);
    ensureCogWasmProtocol(addProtoB as any);

    expect(addProtoA).toHaveBeenCalledTimes(1);
    expect(addProtoB).toHaveBeenCalledTimes(1);
  });

  it('cancels an in-flight addLayer when removeLayer runs before openCog resolves', async () => {
    let resolveOpen!: (src: any) => void;
    const openPromise = new Promise((res) => {
      resolveOpen = res;
    });
    setCogTilerWasmOverride({
      init: async () => {},
      openCog: () => openPromise as any,
    });

    const mockMap = {
      getLayer: vi.fn(() => undefined),
      getSource: vi.fn(() => undefined),
      addSource: vi.fn(),
      addLayer: vi.fn(),
      removeLayer: vi.fn(),
      removeSource: vi.fn(),
      fitBounds: vi.fn(),
    } as any;

    const addProto = vi.fn();
    const mgr = new CogWasmLayerManager(mockMap, addProto as any);
    const addPromise = mgr.addLayer({ id: 'race-cog', source: 'https://example.com/a.tif' });

    // Remove while openCog is still pending
    expect(mgr.hasLayer('race-cog')).toBe(true);
    expect(mgr.removeLayer('race-cog')).toBe(true);

    resolveOpen({
      mode: '3857',
      crsLabel: 'EPSG:3857',
      boundsLonLat: [-10, -10, 10, 10],
      hasPalette: false,
      renderTilePNG: async () => new Uint8Array(),
      info: () => ({}),
      point: async () => ({ coordinates: [0, 0], values: [], band_names: [] }),
    });

    const result = await addPromise;
    expect(result).toBeNull();
    expect(mockMap.addSource).not.toHaveBeenCalled();
    expect(mockMap.addLayer).not.toHaveBeenCalled();
    expect(mgr.hasLayer('race-cog')).toBe(false);
  });
});

describe('Issue #196: MapLibreRenderer lifecycle & parity fixes', () => {
  function createFakeMapLibreMap() {
    const sources = new Map<string, any>();
    const layers = new Map<string, any>();
    const listeners = new Map<string, Set<Function>>();
    const onceListeners = new Map<string, Set<Function>>();
    const featureStates: Array<{ target: any; state: any }> = [];
    const canvas = { style: { cursor: '' } };

    const map: any = {
      _sources: sources,
      _layers: layers,
      _featureStates: featureStates,
      getSource: (id: string) => sources.get(id),
      addSource: vi.fn((id: string, cfg: any) => {
        const src: any = { ...cfg };
        if (cfg.type === 'geojson') {
          src.setData = vi.fn((d: any) => { src.data = d; });
        }
        sources.set(id, src);
      }),
      removeSource: vi.fn((id: string) => { sources.delete(id); }),
      getLayer: (id: string) => layers.get(id),
      addLayer: vi.fn((cfg: any) => { layers.set(cfg.id, { ...cfg }); }),
      removeLayer: vi.fn((id: string) => { layers.delete(id); }),
      getStyle: () => ({ layers: Array.from(layers.values()), sources: Object.fromEntries(sources.entries()) }),
      setStyle: vi.fn(() => {
        sources.clear();
        layers.clear();
      }),
      setLayoutProperty: vi.fn((id: string, prop: string, val: any) => {
        const l = layers.get(id);
        if (l) { l.layout = { ...(l.layout || {}), [prop]: val }; }
      }),
      setPaintProperty: vi.fn((id: string, prop: string, val: any) => {
        const l = layers.get(id);
        if (l) { l.paint = { ...(l.paint || {}), [prop]: val }; }
      }),
      getPaintProperty: vi.fn((id: string, prop: string) => layers.get(id)?.paint?.[prop]),
      setFilter: vi.fn((id: string, filter: any) => {
        const l = layers.get(id);
        if (l) l.filter = filter;
      }),
      setTerrain: vi.fn(),
      setSky: vi.fn(),
      setProjection: vi.fn(),
      fitBounds: vi.fn(),
      triggerRepaint: vi.fn(),
      getCanvas: () => canvas,
      getContainer: () => document.createElement('div'),
      setFeatureState: vi.fn((target: any, state: any) => {
        featureStates.push({ target, state });
      }),
      on: vi.fn((event: string, layerOrFn: any, fn?: any) => {
        const key = typeof layerOrFn === 'string' ? `${event}:${layerOrFn}` : event;
        const cb = typeof layerOrFn === 'function' ? layerOrFn : fn;
        if (!listeners.has(key)) listeners.set(key, new Set());
        listeners.get(key)!.add(cb);
      }),
      once: vi.fn((event: string, cb: Function) => {
        if (!onceListeners.has(event)) onceListeners.set(event, new Set());
        onceListeners.get(event)!.add(cb);
      }),
      off: vi.fn((event: string, layerOrFn: any, fn?: any) => {
        const key = typeof layerOrFn === 'string' ? `${event}:${layerOrFn}` : event;
        const cb = typeof layerOrFn === 'function' ? layerOrFn : fn;
        listeners.get(key)?.delete(cb);
      }),
      fire: (key: string, payload?: any) => {
        listeners.get(key)?.forEach((cb) => cb(payload));
        const once = onceListeners.get(key);
        if (once) {
          onceListeners.delete(key);
          once.forEach((cb) => cb(payload));
        }
      },
      listenerCount: (key: string) => listeners.get(key)?.size ?? 0,
      remove: vi.fn(),
    };
    return map;
  }

  let model: MockModel;
  let el: HTMLElement;
  let renderer: MapLibreRenderer;
  let fakeMap: ReturnType<typeof createFakeMapLibreMap>;

  beforeEach(() => {
    model = createMockModel();
    el = document.createElement('div');
    renderer = new MapLibreRenderer(model, el);
    fakeMap = createFakeMapLibreMap();
    (renderer as any).map = fakeMap;
    (renderer as any).isMapReady = true;
  });

  it('remove_layer removes owned unused source and re-add updates GeoJSON via setData', () => {
    const d1 = { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: [1, 1] }, properties: {} }] };
    const d2 = { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: [2, 2] }, properties: {} }] };

    (renderer as any).handleAddGeoJSON([], { name: 'x', data: d1, fitBounds: false });
    expect(fakeMap.getSource('x-source').data).toEqual(d1);

    (renderer as any).handleRemoveLayer(['x'], {});
    expect(fakeMap.getLayer('x')).toBeUndefined();
    expect(fakeMap.getSource('x-source')).toBeUndefined();

    (renderer as any).handleAddGeoJSON([], { name: 'x', data: d2, fitBounds: false });
    expect(fakeMap.getSource('x-source').data).toEqual(d2);

    // Updating in place without removing calls setData with new data
    (renderer as any).handleAddGeoJSON([], { name: 'x', data: d1, fitBounds: false });
    expect(fakeMap.getSource('x-source').setData).toHaveBeenCalledWith(d1);
  });

  it('setStyle preserves user sources, layers, terrain, sky, and projection', () => {
    const fc = { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: [0, 0] }, properties: {} }] };
    (renderer as any).handleAddGeoJSON([], { name: 'pts', data: fc, fitBounds: false });
    (renderer as any).handleSetOpacity(['pts', 0.3], {});
    (renderer as any).handleAddTerrain([], { source: { url: 'https://dem/{z}/{x}/{y}.png', encoding: 'terrarium' }, exaggeration: 1.5 });
    (renderer as any).handleSetProjection(['globe'], {});

    model.set('style', 'https://example.com/new-style.json');
    (renderer as any).onStyleChange();
    expect(fakeMap.getLayer('pts')).toBeUndefined();

    // Simulate style.load completing
    fakeMap.fire('style.load');

    expect(fakeMap.getSource('pts-source')).toBeDefined();
    expect(fakeMap.getLayer('pts')).toBeDefined();
    expect(fakeMap.setPaintProperty).toHaveBeenCalledWith('pts', 'circle-opacity', 0.3);
    expect(fakeMap.setTerrain).toHaveBeenLastCalledWith({ source: 'terrain-dem', exaggeration: 1.5 });
    expect(fakeMap.setProjection).toHaveBeenLastCalledWith({ type: 'globe' });
  });

  it('set_visibility and set_opacity update deck.gl / COG layers', () => {
    const cloneSpy = vi.fn((props) => ({ id: 'my-cog', ...props, clone: cloneSpy }));
    (renderer as any).deckLayers.set('my-cog', { id: 'my-cog', clone: cloneSpy });
    const updateOverlaySpy = vi.spyOn(renderer as any, 'updateDeckOverlay').mockImplementation(() => {});

    (renderer as any).handleSetVisibility(['my-cog', false], {});
    expect(cloneSpy).toHaveBeenCalledWith({ visible: false });

    (renderer as any).handleSetOpacity(['my-cog', 0.5], {});
    expect(cloneSpy).toHaveBeenCalledWith({ opacity: 0.5 });
    expect(updateOverlaySpy).toHaveBeenCalledTimes(2);
  });

  it('repeated add_popup replaces old listeners instead of stacking', () => {
    (renderer as any).handleAddPopup([], { layerId: 'pts' });
    (renderer as any).handleAddPopup([], { layerId: 'pts' });
    (renderer as any).handleAddPopup([], { layerId: 'pts' });

    expect(fakeMap.listenerCount('click:pts')).toBe(1);
    expect(fakeMap.listenerCount('mouseenter:pts')).toBe(1);
    expect(fakeMap.listenerCount('mouseleave:pts')).toBe(1);

    (renderer as any).handleRemovePopup([], { layerId: 'pts' });
    expect(fakeMap.listenerCount('click:pts')).toBe(0);
    expect(fakeMap.listenerCount('mouseenter:pts')).toBe(0);
    expect(fakeMap.listenerCount('mouseleave:pts')).toBe(0);
  });

  it('handleAddLayer strips non-spec metadata keys before passing to map.addLayer', () => {
    fakeMap.addSource('pts-source', { type: 'geojson', data: {} });
    const addLayerSpy = vi.spyOn(fakeMap, 'addLayer');
    (renderer as any).handleAddLayer([], {
      id: 'pts',
      type: 'circle',
      source: 'pts-source',
      paint: { 'circle-color': '#f00' },
      layout: { visibility: 'visible' },
      slot: 'top',
      visible: false,
      opacity: 0.5,
      bounds: [-122.5, 37.7, -122.3, 37.9],
      filter: null,
      beforeId: 'labels',
    });

    expect(addLayerSpy).toHaveBeenCalledTimes(1);
    const [passedSpec, passedBeforeId] = addLayerSpy.mock.calls[0];
    expect(passedBeforeId).toBe('labels');
    expect(passedSpec.slot).toBe('top');
    expect(passedSpec).not.toHaveProperty('visible');
    expect(passedSpec).not.toHaveProperty('opacity');
    expect(passedSpec).not.toHaveProperty('bounds');
    expect(passedSpec).not.toHaveProperty('filter');
    expect(passedSpec).not.toHaveProperty('beforeId');
    expect(passedSpec.layout).toEqual({ visibility: 'none' });
  });

  it('hover effect clears feature state on previously hovered source', () => {
    fakeMap.addSource('src-a', { type: 'geojson', data: {} });
    fakeMap.addSource('src-b', { type: 'geojson', data: {} });
    fakeMap.addLayer({ id: 'layer-a', type: 'fill', source: 'src-a', paint: { 'fill-color': '#f00' } });
    fakeMap.addLayer({ id: 'layer-b', type: 'fill', source: 'src-b', paint: { 'fill-color': '#0f0' } });

    (renderer as any).handleAddHoverEffect([], { layerId: 'layer-a', highlightOpacity: 0.9 });
    (renderer as any).handleAddHoverEffect([], { layerId: 'layer-b', highlightOpacity: 0.9 });

    fakeMap.fire('mousemove:layer-a', { features: [{ id: 10 }] });
    fakeMap.fire('mousemove:layer-b', { features: [{ id: 20 }] });

    // Feature 10 must be cleared on src-a (NOT src-b!)
    expect(fakeMap._featureStates).toContainEqual({
      target: { source: 'src-a', id: 10 },
      state: { hover: false },
    });
    expect(fakeMap._featureStates).toContainEqual({
      target: { source: 'src-b', id: 20 },
      state: { hover: true },
    });
  });

  it('handleGetDrawData does not overwrite _draw_data while editor is not ready', () => {
    const saved = { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: [1, 2] }, properties: {} }] };
    model.set('_draw_data', saved);
    (renderer as any).geoEditorPlugin = { isReady: () => false, getFeatures: () => ({ type: 'FeatureCollection', features: [] }) };

    (renderer as any).handleGetDrawData([], {});

    expect(model.get('_draw_data')).toEqual(saved);
  });

  it('time slider autoplay interval is cleared on remove and destroy', () => {
    vi.useFakeTimers();
    try {
      const filterSpy = fakeMap.setFilter;
      (renderer as any).handleAddTimeSlider([], {
        layerId: 'pts',
        property: 'year',
        min: 2000,
        max: 2005,
        step: 1,
        interval: 100,
        autoPlay: true,
      });

      vi.advanceTimersByTime(250);
      const callsBeforeRemove = filterSpy.mock.calls.length;
      expect(callsBeforeRemove).toBeGreaterThan(0);

      (renderer as any).handleRemoveTimeSlider([], {});
      vi.advanceTimersByTime(500);
      expect(filterSpy.mock.calls.length).toBe(callsBeforeRemove);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('Issue #196: MapboxRenderer deck.gl accessors, markers, and kwargs', () => {
  it('converts string column names into deck.gl accessor functions', async () => {
    const model = createMockModel();
    const el = document.createElement('div');
    const renderer = new MapboxRenderer(model, el);
    (renderer as any).map = {
      getLayer: vi.fn(),
      getSource: vi.fn(),
      addLayer: vi.fn(),
      addSource: vi.fn(),
      setFog: vi.fn(),
      getStyle: () => ({ sources: {} }),
    };
    vi.spyOn(renderer as any, 'initializeDeckOverlay').mockImplementation(() => {});
    vi.spyOn(renderer as any, 'updateDeckOverlay').mockImplementation(() => {});

    await (renderer as any).handleAddScatterplotLayer([], {
      id: 'sc-1',
      data: [{ coords: [-122, 37], rad: 12 }],
      getPosition: 'coords',
      getRadius: 'rad',
      radiusMinPixels: 4,
      stroked: false,
    });
    const sc = (renderer as any).deckLayers.get('sc-1');
    expect(typeof sc.props.getPosition).toBe('function');
    expect(sc.props.getPosition({ coords: [-122, 37] })).toEqual([-122, 37]);
    expect(sc.props.getRadius({ rad: 12 })).toBe(12);
    expect(sc.props.radiusMinPixels).toBe(4);
    expect(sc.props.stroked).toBe(false);

    await (renderer as any).handleAddBitmapLayer([], {
      id: 'bm-1',
      image: 'https://example.com/a.png',
      bounds: [-10, -10, 10, 10],
      opacity: 0.6,
      tintColor: [255, 0, 0],
    });
    const bm = (renderer as any).deckLayers.get('bm-1');
    expect(bm.props.opacity).toBe(0.6);
    expect(bm.props.tintColor).toEqual([255, 0, 0]);

    (renderer as any).handleSetFog([], { lowColor: '#abcdef', horizonBlend: 0.25 });
    expect((renderer as any).map.setFog).toHaveBeenCalledWith(
      expect.objectContaining({ color: '#abcdef', 'horizon-blend': 0.25 }),
    );
  });

  it('MapboxRenderer awaits initializeDeckOverlay before registering a deck layer', async () => {
    const model = createMockModel();
    const el = document.createElement('div');
    const renderer = new MapboxRenderer(model, el);
    (renderer as any).map = {
      getLayer: vi.fn(),
      getSource: vi.fn(),
      addLayer: vi.fn(),
      addSource: vi.fn(),
      getStyle: () => ({ sources: {} }),
    };

    let resolveOverlay!: () => void;
    const overlayReady = new Promise<void>((resolve) => {
      resolveOverlay = resolve;
    });
    vi.spyOn(renderer as any, 'initializeDeckOverlay').mockReturnValue(overlayReady);
    vi.spyOn(renderer as any, 'updateDeckOverlay').mockImplementation(() => {});

    const pending = (renderer as any).handleAddScatterplotLayer([], {
      id: 'sc-wait',
      data: [{ coords: [-122, 37] }],
      getPosition: 'coords',
    });

    await Promise.resolve();
    expect((renderer as any).deckLayers.size).toBe(0);

    resolveOverlay();
    await pending;
    expect((renderer as any).deckLayers.has('sc-wait')).toBe(true);
  });

  it('removes marker groups created by addMarkers', () => {
    const model = createMockModel();
    const el = document.createElement('div');
    const renderer = new MapboxRenderer(model, el);
    const removed: number[] = [];
    let counter = 0;

    (renderer as any).map = {};
    (renderer as any).gl = {
      Marker: class {
        id = ++counter;
        setLngLat() { return this; }
        setPopup() { return this; }
        addTo() { return this; }
        remove() { removed.push(this.id); }
      },
      Popup: class {
        setHTML() { return this; }
      },
    };

    (renderer as any).handleAddMarkers([], {
      id: 'grp-1',
      markers: [
        { lngLat: [0, 0] },
        { lngLat: [1, 1] },
      ],
    });
    (renderer as any).handleRemoveMarker(['grp-1'], {});
    expect(removed).toEqual([1, 2]);
  });
});

describe('Issue #196: KeplerGL widget reacts to _js_calls and msg:custom', () => {
  it('applies queued commands and requests only newer calls on mount', async () => {
    const { default: kepler } = await import('../../src/keplergl/index');
    const model = createMockModel({
      _js_calls: [{ id: 3, method: 'flyTo', args: [12, 40], kwargs: { zoom: 8 } }],
    });
    const el = document.createElement('div');
    const cleanup = kepler.render({ model: model as any, el });
    expect(model.send).toHaveBeenCalledWith({ type: 'request_replay', after_id: 3 });
    expect(el.textContent).toContain('12.0000');
    model.trigger('msg:custom', {
      type: 'js_calls_replay',
      calls: [{ id: 4, method: 'flyTo', args: [15, 42], kwargs: { zoom: 9 } }],
    });
    expect(el.textContent).toContain('15.0000');
    cleanup();
  });

  it('updates displayed datasets, layers, filters, and view from calls', async () => {
    const { default: kepler } = await import('../../src/keplergl/index');
    const model = createMockModel({ center: [0, 0], zoom: 2 } as any);
    model.set('datasets', {});
    model.set('config', {});
    model.set('read_only', false);

    const el = document.createElement('div');
    const cleanup = kepler.render({ model: model as any, el });

    model.trigger('msg:custom', {
      type: 'js_call',
      call: {
        id: 1,
        method: 'addData',
        args: [],
        kwargs: { dataId: 'cities', data: { fields: [], rows: [[1], [2]] } },
      },
    });
    model.trigger('msg:custom', {
      type: 'js_call',
      call: {
        id: 2,
        method: 'addLayer',
        args: [],
        kwargs: { layer: { type: 'point', config: { dataId: 'cities', label: 'City Points' } } },
      },
    });
    model.trigger('msg:custom', {
      type: 'js_call',
      call: {
        id: 3,
        method: 'addFilter',
        args: [],
        kwargs: { filter: { dataId: ['cities'], name: ['pop'], type: 'range' } },
      },
    });
    model.trigger('msg:custom', {
      type: 'js_call',
      call: {
        id: 4,
        method: 'flyTo',
        args: [],
        kwargs: { lng: -122.4, lat: 37.8, zoom: 11 },
      },
    });

    expect(el.textContent).toContain('cities');
    expect(el.textContent).toContain('City Points');
    expect(el.textContent).toContain('pop');
    expect(el.textContent).toContain('-122.4000');
    expect(el.textContent).toContain('11');

    cleanup();
  });
});
