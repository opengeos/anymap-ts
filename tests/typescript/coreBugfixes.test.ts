import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import * as maplibregl from 'maplibre-gl';
import { BaseMapRenderer } from '../../src/core/BaseMapRenderer';
import { RustGISRenderer } from '../../src/rustgis/RustGISRenderer';
import { ArcGISRenderer } from '../../src/arcgis/ArcGISRenderer';
import { resetArcGISLoaderCache } from '../../src/arcgis/arcgisLoader';
import {
  loadAzureMapsSdk,
  _resetAzureMapsLoaderForTesting,
} from '../../src/azuremaps/azureMapsLoader';
import { AzureMapsRenderer } from '../../src/azuremaps/AzureMapsRenderer';
import { createStacSearchControl } from '../../src/core/stacSearchControl';
import { GlobeGLRenderer } from '../../src/globegl/GlobeGLRenderer';
import { OpenLayersRenderer } from '../../src/openlayers/OpenLayersRenderer';
import { MapLibreRenderer } from '../../src/maplibre/MapLibreRenderer';
import { MapboxRenderer } from '../../src/mapbox/MapboxRenderer';
import type { MapWidgetModel } from '../../src/types/anywidget';

function createMockModel(initial: Record<string, unknown> = {}) {
  const state: Record<string, unknown> = {
    width: '100%',
    height: '400px',
    center: [0, 0],
    zoom: 2,
    _js_calls: [],
    _js_events: [],
    _layers: {},
    _sources: {},
    ...initial,
  };
  const listeners = new Map<string, Set<(...args: unknown[]) => void>>();
  const sent: Array<{ msg: unknown; buffers?: unknown }> = [];
  const model = {
    get: (k: string) => state[k],
    set: (k: string, v: unknown) => {
      state[k] = v;
      for (const cb of listeners.get(`change:${k}`) || []) cb();
    },
    save_changes: vi.fn(),
    send: vi.fn((msg: unknown, buffers?: unknown) => {
      sent.push({ msg, buffers });
    }),
    on: (ev: string, cb: (...args: unknown[]) => void) => {
      if (!listeners.has(ev)) listeners.set(ev, new Set());
      listeners.get(ev)!.add(cb);
    },
    off: (ev: string, cb?: (...args: unknown[]) => void) => {
      if (!cb) listeners.delete(ev);
      else listeners.get(ev)?.delete(cb);
    },
    emitCustom: (msg: unknown, buffers?: DataView[]) => {
      for (const cb of listeners.get('msg:custom') || []) cb(msg, buffers);
    },
  } as unknown as MapWidgetModel & { emitCustom: (msg: unknown, buffers?: DataView[]) => void };
  return { model, state, sent };
}

class DummyRenderer extends BaseMapRenderer<object> {
  async initialize(): Promise<void> {
    this.createMapContainer();
    this.setupModelListeners();
  }
  protected createMap(): object {
    return {};
  }
  protected onCenterChange(): void {}
  protected onZoomChange(): void {}
  protected onStyleChange(): void {}
  destroy(): void {
    this.removeModelListeners();
  }
  public registerTestRpc(name: string, fn: () => unknown): void {
    this.registerRpc(name, fn);
  }
  public getPendingCounts(): { calls: number; buffers: number; rpcs: number } {
    return {
      calls: this.pendingCalls.length,
      buffers: this.pendingCallBuffers.size,
      rpcs: this.pendingRpcsByPosition.size,
    };
  }
}

describe('Core Correctness Bugfixes (TypeScript)', () => {
  beforeEach(() => {
    document.body.innerHTML = '';
    resetArcGISLoaderCache();
    _resetAzureMapsLoaderForTesting();
  });

  afterEach(() => {
    document.body.innerHTML = '';
    resetArcGISLoaderCache();
    _resetAzureMapsLoaderForTesting();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('BaseMapRenderer clears pending queues and rejects queued RPCs on destroy', async () => {
    const el = document.createElement('div');
    const { model, sent } = createMockModel();
    const renderer = new DummyRenderer(model, el);
    const rpcSpy = vi.fn(() => 'should-not-run');
    renderer.registerTestRpc('rpcEcho', rpcSpy);
    await renderer.initialize();

    // Queue a call with buffer and an RPC while map is not ready
    model.emitCustom(
      { type: 'js_call', call: { id: 1, method: 'unknown', args: [], kwargs: {} } },
      [new DataView(new ArrayBuffer(4))],
    );
    model.emitCustom({
      type: 'js_rpc',
      request_id: 'req-42',
      method: 'rpcEcho',
      args: [],
      kwargs: {},
    });
    expect(renderer.getPendingCounts()).toEqual({ calls: 1, buffers: 1, rpcs: 1 });

    renderer.destroy();
    expect(renderer.getPendingCounts()).toEqual({ calls: 0, buffers: 0, rpcs: 0 });
    expect(rpcSpy).not.toHaveBeenCalled();

    const rpcResp = sent.find(
      (s) => (s.msg as Record<string, unknown>).type === 'js_rpc_response',
    );
    expect(rpcResp).toBeDefined();
    expect((rpcResp!.msg as Record<string, unknown>).request_id).toBe('req-42');
    expect((rpcResp!.msg as Record<string, unknown>).error).toBeTruthy();
  });

  it('RustGISRenderer registers message listener before iframe creation and defers pending calls until ready', async () => {
    const el = document.createElement('div');
    document.body.appendChild(el);
    const { model } = createMockModel({
      app_url: 'https://web.rustgis.app/',
      _js_calls: [{ id: 1, method: 'runCommand', args: ['ui.pane.layers'], kwargs: {} }],
    });

    const order: string[] = [];
    const origAdd = window.addEventListener.bind(window);
    vi.spyOn(window, 'addEventListener').mockImplementation((type, listener, opts) => {
      if (type === 'message') order.push('listener');
      return origAdd(type, listener as EventListenerOrEventListenerObject, opts);
    });
    const origCreate = document.createElement.bind(document);
    vi.spyOn(document, 'createElement').mockImplementation((tag: string, opts?: ElementCreationOptions) => {
      if (tag === 'iframe') order.push('iframe');
      return origCreate(tag, opts);
    });

    const renderer = new RustGISRenderer(model, el);
    await renderer.initialize();
    expect(order.indexOf('listener')).toBeLessThan(order.indexOf('iframe'));
    // Pending calls must not have been drained before ready
    expect(
      (renderer as unknown as { pendingCalls: unknown[] }).pendingCalls.length,
    ).toBe(1);

    const iframe = el.querySelector('iframe') as HTMLIFrameElement;
    const posted: unknown[] = [];
    const fakeWin = { postMessage: (msg: unknown) => posted.push(msg) };
    Object.defineProperty(iframe, 'contentWindow', { value: fakeWin, configurable: true });

    window.dispatchEvent(
      new MessageEvent('message', {
        data: { rustgis: 'ready' },
        origin: 'https://web.rustgis.app',
        source: fakeWin as unknown as Window,
      }),
    );

    expect(
      (renderer as unknown as { pendingCalls: unknown[] }).pendingCalls.length,
    ).toBe(0);
    expect(
      posted.some((m) => (m as Record<string, unknown>).command === 'ui.pane.layers'),
    ).toBe(true);
    renderer.destroy();
  });

  it('ArcGISRenderer awaits view.when() before marking map ready and running queued calls', async () => {
    const PRELOADED_KEY = Symbol.for('anymap-ts.arcgis.modules');
    let resolveWhen!: () => void;
    const whenPromise = new Promise<void>((r) => {
      resolveWhen = r;
    });
    const addedLayers: unknown[] = [];

    const MapCtor = class {
      add = (l: unknown) => addedLayers.push(l);
      remove = vi.fn();
    };
    const ViewCtor = class {
      ui = { add: vi.fn(), remove: vi.fn() };
      on = () => ({ remove: vi.fn() });
      watch = () => ({ remove: vi.fn() });
      when = () => whenPromise;
      goTo = vi.fn(() => Promise.resolve());
      destroy = vi.fn();
    };
    const LayerCtor = class {
      constructor(public props: Record<string, unknown>) {}
    };

    (globalThis as unknown as Record<symbol, unknown>)[PRELOADED_KEY] = {
      esriConfig: {},
      Map: MapCtor,
      MapView: ViewCtor,
      SceneView: ViewCtor,
      WebTileLayer: LayerCtor,
      FeatureLayer: LayerCtor,
      GeoJSONLayer: LayerCtor,
      GraphicsLayer: LayerCtor,
      Graphic: LayerCtor,
    };

    try {
      const el = document.createElement('div');
      const { model } = createMockModel({
        _js_calls: [
          {
            id: 1,
            method: 'addTileLayer',
            args: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],
            kwargs: { name: 'osm' },
          },
        ],
      });
      const renderer = new ArcGISRenderer(model, el);
      const initPromise = renderer.initialize();
      await Promise.resolve();
      await Promise.resolve();

      // Must NOT have executed calls before when() settles
      expect(renderer.getIsMapReady()).toBe(false);
      expect(addedLayers.length).toBe(0);

      // Deliver only the live visibility command while view.when() is pending;
      // initial addTileLayer (id 1) must have been queued before listeners attached.
      model.emitCustom({
        type: 'js_call',
        call: {
          id: 2,
          method: 'setVisibility',
          args: ['osm', false],
          kwargs: {},
        },
      });

      resolveWhen();
      await initPromise;
      expect(renderer.getIsMapReady()).toBe(true);
      expect(addedLayers.length).toBe(1);
      expect((addedLayers[0] as { visible?: boolean }).visible).toBe(false);

      renderer.destroy();
    } finally {
      delete (globalThis as unknown as Record<symbol, unknown>)[PRELOADED_KEY];
    }
  });

  it('azureMapsLoader removes script and clears cache when onload fires without global atlas', async () => {
    delete (globalThis as Record<string, unknown>).atlas;
    const loadPromise = loadAzureMapsSdk({ version: '3' });
    const script = document.head.querySelector<HTMLScriptElement>(
      'script[data-anymap-azuremaps-js]',
    );
    expect(script).not.toBeNull();
    script!.onload?.(new Event('load'));

    await expect(loadPromise).rejects.toThrow(/atlas/);
    expect(
      document.head.querySelector('script[data-anymap-azuremaps-js]'),
    ).toBeNull();
    // Subsequent attempt should not return the stale rejected cached promise
    const second = loadAzureMapsSdk({ version: '3' });
    expect(second).not.toBe(loadPromise);
    const script2 = document.head.querySelector<HTMLScriptElement>(
      'script[data-anymap-azuremaps-js]',
    );
    expect(script2).not.toBeNull();
    script2!.onerror?.(new Event('error'));
    await expect(second).rejects.toThrow(/Failed to load/);
  });

  it('AzureMapsRenderer tracks and removes layer and marker click listeners', async () => {
    const addedEvents: Array<{ type: string; target: unknown; handler: unknown }> = [];
    const removedEvents: Array<{ type: string; target: unknown; handler: unknown }> = [];

    class FakeLayer {
      setOptions = vi.fn();
    }
    class FakeDataSource {
      add = vi.fn();
      clear = vi.fn();
    }
    class FakeMarker {
      getElement = () => document.createElement('div');
    }
    class FakePopup {
      open = vi.fn();
      close = vi.fn();
      setOptions = vi.fn();
    }
    class FakeMap {
      events = {
        add: (type: string, target: unknown, handler?: unknown) => {
          addedEvents.push({ type, target, handler });
          if (type === 'ready' && typeof target === 'function') {
            (target as () => void)();
          }
        },
        remove: (type: string, target: unknown, handler?: unknown) => {
          removedEvents.push({ type, target, handler });
        },
      };
      sources = { add: vi.fn(), remove: vi.fn() };
      layers = { add: vi.fn(), remove: vi.fn() };
      markers = { add: vi.fn(), remove: vi.fn() };
      controls = { add: vi.fn(), remove: vi.fn() };
      popups = { add: vi.fn(), remove: vi.fn() };
      setCamera = vi.fn();
      getCamera = () => ({});
      setStyle = vi.fn();
      setTraffic = vi.fn();
      resize = vi.fn();
      dispose = vi.fn();
    }

    (globalThis as Record<string, unknown>).atlas = {
      AuthenticationType: { subscriptionKey: 'subscriptionKey', anonymous: 'anonymous' },
      Map: FakeMap,
      source: { DataSource: FakeDataSource },
      layer: {
        TileLayer: FakeLayer,
        PolygonLayer: FakeLayer,
        LineLayer: FakeLayer,
        BubbleLayer: FakeLayer,
        SymbolLayer: FakeLayer,
        HeatMapLayer: FakeLayer,
      },
      HtmlMarker: FakeMarker,
      Popup: FakePopup,
      control: {},
    };

    const el = document.createElement('div');
    const { model } = createMockModel({ subscription_key: 'test-key' });
    const renderer = new AzureMapsRenderer(model, el);
    await renderer.initialize();

    renderer.invokeMethod('addGeoJSON', [], {
      name: 'g1',
      data: { type: 'FeatureCollection', features: [] },
    });
    renderer.invokeMethod('addMarker', [], { id: 'm1', lng: 1, lat: 2, popup: 'hi' });

    const layerClickCount = addedEvents.filter((e) => e.type === 'click' && e.handler).length;
    expect(layerClickCount).toBe(4); // 3 geojson sublayers + 1 marker

    renderer.invokeMethod('removeLayer', ['g1'], {});
    renderer.invokeMethod('removeMarker', ['m1'], {});
    expect(removedEvents.filter((e) => e.type === 'click').length).toBe(4);

    renderer.destroy();
    delete (globalThis as Record<string, unknown>).atlas;
  });

  it('stacSearchControl aborts in-flight fetch on destroy and new search', async () => {
    const signals: AbortSignal[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn((_url: string, init?: RequestInit) => {
        if (init?.signal) signals.push(init.signal);
        return new Promise(() => {
          // Never resolves
        });
      }),
    );

    const onResults = vi.fn();
    const ctrl = createStacSearchControl({ onResults });
    document.body.appendChild(ctrl.element);
    const btn = ctrl.element.querySelector<HTMLButtonElement>('.anymap-stac-submit')!;

    btn.click();
    expect(signals.length).toBe(1);
    expect(signals[0].aborted).toBe(false);

    // Re-enable button and trigger a second search -> first must abort
    btn.disabled = false;
    btn.click();
    expect(signals.length).toBe(2);
    expect(signals[0].aborted).toBe(true);
    expect(signals[1].aborted).toBe(false);

    // Destroy -> second must abort
    ctrl.destroy();
    expect(signals[1].aborted).toBe(true);
  });

  it('GlobeGLRenderer supports LineString, MultiLineString, and MultiPoint in handleAddGeoJSON', () => {
    const el = document.createElement('div');
    const { model } = createMockModel();
    const renderer = new GlobeGLRenderer(model, el);

    let capturedPaths: unknown[] = [];
    let capturedPoints: unknown[] = [];
    const fakeGlobe = {
      pathsData: (d: unknown[]) => {
        capturedPaths = d;
        return fakeGlobe;
      },
      pathPoints: () => fakeGlobe,
      pathPointLat: () => fakeGlobe,
      pathPointLng: () => fakeGlobe,
      pathPointAlt: () => fakeGlobe,
      pathColor: () => fakeGlobe,
      pathStroke: () => fakeGlobe,
      pathDashLength: () => fakeGlobe,
      pathDashGap: () => fakeGlobe,
      pathDashAnimateTime: () => fakeGlobe,
      pathLabel: () => fakeGlobe,
      pointsData: (d: unknown[]) => {
        capturedPoints = d;
        return fakeGlobe;
      },
      pointLat: () => fakeGlobe,
      pointLng: () => fakeGlobe,
      pointAltitude: () => fakeGlobe,
      pointRadius: () => fakeGlobe,
      pointColor: () => fakeGlobe,
      pointLabel: () => fakeGlobe,
      polygonsData: () => fakeGlobe,
      polygonCapColor: () => fakeGlobe,
      polygonSideColor: () => fakeGlobe,
      polygonStrokeColor: () => fakeGlobe,
      polygonAltitude: () => fakeGlobe,
      polygonLabel: () => fakeGlobe,
      arcsData: () => fakeGlobe,
      arcStartLat: () => fakeGlobe,
      arcStartLng: () => fakeGlobe,
      arcEndLat: () => fakeGlobe,
      arcEndLng: () => fakeGlobe,
      arcColor: () => fakeGlobe,
      arcAltitude: () => fakeGlobe,
      arcStroke: () => fakeGlobe,
      arcDashLength: () => fakeGlobe,
      arcDashGap: () => fakeGlobe,
      arcDashAnimateTime: () => fakeGlobe,
      arcLabel: () => fakeGlobe,
      ringsData: () => fakeGlobe,
      ringLat: () => fakeGlobe,
      ringLng: () => fakeGlobe,
      ringColor: () => fakeGlobe,
      ringMaxRadius: () => fakeGlobe,
      ringPropagationSpeed: () => fakeGlobe,
      ringRepeatPeriod: () => fakeGlobe,
      hexBinPointsData: () => fakeGlobe,
      hexBinPointLat: () => fakeGlobe,
      hexBinPointLng: () => fakeGlobe,
      hexBinPointWeight: () => fakeGlobe,
      hexBinResolution: () => fakeGlobe,
      hexMargin: () => fakeGlobe,
      hexAltitude: () => fakeGlobe,
      hexTopColor: () => fakeGlobe,
      hexSideColor: () => fakeGlobe,
      labelsData: () => fakeGlobe,
      labelLat: () => fakeGlobe,
      labelLng: () => fakeGlobe,
      labelText: () => fakeGlobe,
      labelSize: () => fakeGlobe,
      labelDotRadius: () => fakeGlobe,
      labelColor: () => fakeGlobe,
      labelAltitude: () => fakeGlobe,
    };

    (renderer as unknown as { map: unknown; isMapReady: boolean }).map = fakeGlobe;
    (renderer as unknown as { isMapReady: boolean }).isMapReady = true;

    renderer.invokeMethod('addGeoJSON', [], {
      name: 'geo-lines-pts',
      data: {
        type: 'FeatureCollection',
        features: [
          {
            type: 'Feature',
            geometry: { type: 'LineString', coordinates: [[-74, 40], [0, 51]] },
            properties: { name: 'transatlantic' },
          },
          {
            type: 'Feature',
            geometry: {
              type: 'MultiLineString',
              coordinates: [
                [[10, 20], [30, 40]],
                [[50, 60], [70, 80]],
              ],
            },
            properties: { name: 'multi' },
          },
          {
            type: 'Feature',
            geometry: {
              type: 'MultiPoint',
              coordinates: [[-122, 37], [139, 35]],
            },
            properties: { name: 'hubs' },
          },
        ],
      },
    });

    expect(capturedPaths.length).toBe(3);
    const firstPath = capturedPaths[0] as { points: number[][] };
    // GeoJSON [lng=-74, lat=40] converted to Globe.gl [lat=40, lng=-74, alt]
    expect(firstPath.points[0][0]).toBe(40);
    expect(firstPath.points[0][1]).toBe(-74);
    expect(capturedPoints.length).toBe(2);

    // Overwriting with LineString-only must clean up previous companion points layer
    renderer.invokeMethod('addGeoJSON', [], {
      name: 'geo-lines-pts',
      data: {
        type: 'FeatureCollection',
        features: [
          {
            type: 'Feature',
            geometry: { type: 'LineString', coordinates: [[0, 0], [10, 10]] },
            properties: { name: 'replacement' },
          },
        ],
      },
    });
    expect(capturedPaths.length).toBe(1);
    expect(capturedPoints.length).toBe(0);

    renderer.invokeMethod('removeLayer', ['geo-lines-pts'], {});
    expect(capturedPaths.length).toBe(0);
    expect(capturedPoints.length).toBe(0);
    renderer.destroy();
  });

  it('OpenLayersRenderer uses legendsMap, single-pass popup templates, and cleans up click keys', () => {
    const el = document.createElement('div');
    const { model } = createMockModel();
    const renderer = new OpenLayersRenderer(model, el);

    const container = document.createElement('div');
    const popupContent = document.createElement('div');
    const popupOverlay = { setPosition: vi.fn() };
    const clickHandlers: Array<(evt: unknown) => void> = [];

    const fakeLayer = { id: 'lyr' };
    let currentProps: Record<string, unknown> = { name: 'Paris' };
    const fakeMap = {
      addLayer: vi.fn(),
      removeLayer: vi.fn(),
      on: vi.fn((ev: string, fn: (evt: unknown) => void) => {
        if (ev === 'click') clickHandlers.push(fn);
        return {
          type: ev,
          listener: fn,
          target: {
            removeEventListener: vi.fn((_type: string, listener: (evt: unknown) => void) => {
              const idx = clickHandlers.indexOf(listener);
              if (idx >= 0) clickHandlers.splice(idx, 1);
            }),
          },
        };
      }),
      forEachFeatureAtPixel: (
        _px: unknown,
        cb: (feat: { getProperties: () => Record<string, unknown> }, lyr: unknown) => void,
      ) => {
        cb({ getProperties: () => ({ ...currentProps }) }, fakeLayer);
      },
      setTarget: vi.fn(),
    };

    const r = renderer as unknown as Record<string, unknown>;
    r.map = fakeMap;
    r.mapContainer = container;
    r.popupContent = popupContent;
    r.popupOverlay = popupOverlay;
    (r.layersMap as Map<string, unknown>).set('layer.with:special[0]', fakeLayer);

    // Legend with CSS-special layer name stored in Map and cleanly removed
    (
      renderer as unknown as {
        addChoroplethLegend: (n: string, c: string, b: number[], cols: string[]) => void;
      }
    ).addChoroplethLegend('layer.with:special[0]', 'pop', [0, 10], ['#fff']);
    expect(container.querySelectorAll('.ol-legend').length).toBe(1);

    // Popup replaces ALL occurrences of {name} in a single pass
    (
      renderer as unknown as {
        setupFeaturePopup: (n: string, p?: string) => void;
      }
    ).setupFeaturePopup('layer.with:special[0]', '{name} / {name}');
    expect(clickHandlers.length).toBe(1);
    clickHandlers[0]({ pixel: [0, 0], coordinate: [0, 0] });
    expect(popupContent.innerHTML).toBe('Paris / Paris');

    // Single-pass scan must not re-expand placeholders inside property values
    currentProps = { k0: '{k1}{k1}', k1: 'expanded' };
    (
      renderer as unknown as {
        setupFeaturePopup: (n: string, p?: string) => void;
      }
    ).setupFeaturePopup('layer.with:special[0]', '{k0}');
    expect(clickHandlers.length).toBe(1);
    clickHandlers[0]({ pixel: [0, 0], coordinate: [0, 0] });
    expect(popupContent.innerHTML).toBe('{k1}{k1}');

    // removeLayer removes legend from Map without querySelector error & detaches click listener
    (
      renderer as unknown as {
        handleRemoveLayer: (a: unknown[], k: Record<string, unknown>) => void;
      }
    ).handleRemoveLayer(['layer.with:special[0]'], {});
    expect(container.querySelectorAll('.ol-legend').length).toBe(0);
    expect((r.layerPopupKeys as Map<string, unknown>).size).toBe(0);
    expect(clickHandlers.length).toBe(0);
  });

  it('MapLibreRenderer cleans up tooltips, legends, order sync timer, and validates corner positions', () => {
    const el = document.createElement('div');
    const { model } = createMockModel();
    const renderer = new MapLibreRenderer(model, el);

    const mapDom = document.createElement('div');
    const br = document.createElement('div');
    br.className = 'maplibregl-ctrl-bottom-right';
    mapDom.appendChild(br);

    const offCalls: Array<[string, string]> = [];
    const fakeMap = {
      getContainer: () => mapDom,
      on: vi.fn(),
      off: vi.fn((ev: string, layer: string) => offCalls.push([ev, layer])),
      removeControl: vi.fn(),
      remove: vi.fn(),
      getLayer: vi.fn(),
      getSource: vi.fn(),
    };

    const r = renderer as unknown as Record<string, unknown>;
    r.map = fakeMap;
    r.isMapReady = true;

    // Invalid corner position must not throw SyntaxError in querySelector
    expect(() => {
      renderer.invokeMethod('addLegend', [], {
        id: 'leg-1',
        title: 'T',
        items: [{ label: 'A', color: '#ff0000' }],
        position: 'invalid[selector]!!',
      });
    }).not.toThrow();
    expect(br.querySelector('#leg-1')).not.toBeNull();

    // Tooltip registers and removes both mousemove and mouseleave and calls popup.remove()
    const popupRemoveSpy = vi.fn();
    vi.mocked(maplibregl.Popup).mockImplementationOnce(function () {
      return {
        setLngLat: vi.fn().mockReturnThis(),
        setHTML: vi.fn().mockReturnThis(),
        addTo: vi.fn().mockReturnThis(),
        remove: popupRemoveSpy,
      } as unknown as maplibregl.Popup;
    });
    renderer.invokeMethod('addTooltip', [], { layerId: 'pts', properties: ['a'] });
    renderer.invokeMethod('removeTooltip', [], { layerId: 'pts' });
    expect(offCalls).toContainEqual(['mousemove', 'pts']);
    expect(offCalls).toContainEqual(['mouseleave', 'pts']);
    expect(popupRemoveSpy).toHaveBeenCalledTimes(1);

    // destroy() clears legendsMap and layerControlOrderSyncTimer
    r.layerControlOrderSyncTimer = window.setTimeout(() => {}, 60_000);
    renderer.destroy();
    expect((r.legendsMap as Map<string, unknown>).size).toBe(0);
    expect(r.layerControlOrderSyncTimer).toBeNull();
  });

  it('MapboxRenderer registers stream layers, fixes tooltip/opacity/PMTiles cleanup, and validates positions', () => {
    const el = document.createElement('div');
    const { model } = createMockModel();
    const renderer = new MapboxRenderer(model, el);

    const mapDom = document.createElement('div');
    const tr = document.createElement('div');
    tr.className = 'mapboxgl-ctrl-top-right';
    mapDom.appendChild(tr);

    const sources = new Map<string, { data: unknown; setData: ReturnType<typeof vi.fn> }>();
    const layers = new Set<string>();
    const onceCallbacks = new Map<string, () => void>();
    const offCalls: Array<unknown[]> = [];
    const popupRemove = vi.fn();
    const popupHtmlCalls: string[] = [];

    const fakeMap = {
      getContainer: () => mapDom,
      getCanvas: () => ({ style: { cursor: '' } }),
      getSource: (id: string) => sources.get(id),
      addSource: (id: string, cfg?: { data?: unknown }) =>
        sources.set(id, { data: cfg?.data, setData: vi.fn() }),
      removeSource: (id: string) => sources.delete(id),
      getLayer: (id: string) => (layers.has(id) ? { id, type: 'circle' } : undefined),
      addLayer: (cfg: { id: string }) => layers.add(cfg.id),
      removeLayer: (id: string) => layers.delete(id),
      on: vi.fn(),
      once: vi.fn((ev: string, cb: () => void) => {
        onceCallbacks.set(ev, cb);
      }),
      off: vi.fn((...args: unknown[]) => offCalls.push(args)),
      setStyle: vi.fn(() => {
        layers.clear();
        sources.clear();
      }),
      fitBounds: vi.fn(),
      removeControl: vi.fn(),
      remove: vi.fn(),
      queryRenderedFeatures: vi.fn(() => []),
    };

    const r = renderer as unknown as Record<string, unknown>;
    r.map = fakeMap;
    r.isMapReady = true;
    r.gl = {
      Popup: class {
        setLngLat() {
          return this;
        }
        setHTML(h: string) {
          popupHtmlCalls.push(h);
          return this;
        }
        addTo() {
          return this;
        }
        remove = popupRemove;
      },
    };

    // Stream layer add, push, style-change restore, clear, and generic removeLayer delegation
    renderer.invokeMethod('addStreamLayer', [], {
      id: 'mb-stream',
      idField: 'unit',
      trailLength: 5,
    });
    expect(layers.has('mb-stream')).toBe(true);
    expect(layers.has('mb-stream-trails')).toBe(true);
    renderer.invokeMethod('pushStreamFeatures', [], {
      id: 'mb-stream',
      features: [
        { type: 'Feature', geometry: { type: 'Point', coordinates: [1, 2] }, properties: { unit: 'a' } },
        { type: 'Feature', geometry: { type: 'Point', coordinates: [3, 4] }, properties: { unit: 'a' } },
      ],
    });
    (r.streamLayers as Map<string, { flush: () => void }>).get('mb-stream')!.flush();
    expect(sources.get('mb-stream')!.setData).toHaveBeenCalled();

    // Style change wipes sources/layers; style.load restores stream + trail with latest data
    (renderer as unknown as { applyStyleChange: (s: string) => void }).applyStyleChange(
      'mapbox://styles/mapbox/dark-v11',
    );
    expect(layers.has('mb-stream')).toBe(false);
    onceCallbacks.get('style.load')?.();
    expect(layers.has('mb-stream')).toBe(true);
    expect(layers.has('mb-stream-trails')).toBe(true);
    expect((sources.get('mb-stream')!.data as { features: unknown[] }).features.length).toBe(1);
    expect((sources.get('mb-stream-trails')!.data as { features: unknown[] }).features.length).toBe(1);

    renderer.invokeMethod('clearStreamLayer', [], { id: 'mb-stream' });
    // Generic removeLayer routes stream layers through handleRemoveStreamLayer
    renderer.invokeMethod('removeLayer', ['mb-stream'], {});
    expect(layers.has('mb-stream')).toBe(false);
    expect(layers.has('mb-stream-trails')).toBe(false);
    expect((r.streamLayers as Map<string, unknown>).has('mb-stream')).toBe(false);

    // Independent stream named 'fleet-trails' is not clobbered by trail-less 'fleet'
    renderer.invokeMethod('addStreamLayer', [], { id: 'fleet-trails', trailLength: 0 });
    renderer.invokeMethod('addStreamLayer', [], { id: 'fleet', trailLength: 0 });
    expect(layers.has('fleet-trails')).toBe(true);
    renderer.invokeMethod('removeStreamLayer', [], { id: 'fleet' });
    expect(layers.has('fleet-trails')).toBe(true);
    renderer.invokeMethod('removeStreamLayer', [], { id: 'fleet-trails' });

    // Tooltip honors kwargs.properties and cleans up mouseleave + popup.remove()
    let moveCb: ((e: unknown) => void) | undefined;
    (fakeMap.on as ReturnType<typeof vi.fn>).mockImplementation(
      (ev: string, _layer: string, cb: (e: unknown) => void) => {
        if (ev === 'mousemove') moveCb = cb;
      },
    );
    renderer.invokeMethod('addTooltip', [], { layerId: 'cities', properties: ['name'] });
    moveCb?.({
      lngLat: { lng: 0, lat: 0 },
      features: [{ properties: { name: 'Tokyo', secret: 'hidden' } }],
    });
    expect(popupHtmlCalls[0]).toContain('Tokyo');
    expect(popupHtmlCalls[0]).not.toContain('hidden');
    renderer.invokeMethod('removeTooltip', [], { layerId: 'cities' });
    expect(popupRemove).toHaveBeenCalled();
    expect(offCalls.some((c) => c[0] === 'mouseleave' && c[1] === 'cities')).toBe(true);

    // Opacity slider replaces old container and validates position
    renderer.invokeMethod('addOpacitySlider', [], {
      layerId: 'l1',
      position: 'bad[selector]',
    });
    renderer.invokeMethod('addOpacitySlider', [], {
      layerId: 'l1',
      position: 'top-right',
    });
    expect(tr.querySelectorAll('.anymap-opacity-slider').length).toBe(1);

    // PMTiles popup listeners are tracked and removed on handleRemovePMTilesLayer
    (
      renderer as unknown as {
        registerPMTilesPopup: (p: string, t: string, cfg: Record<string, unknown>) => void;
      }
    ).registerPMTilesPopup('pm1', 'pm1', { enabled: true });
    offCalls.length = 0;
    renderer.invokeMethod('removePMTilesLayer', ['pm1'], {});
    expect(offCalls.some((c) => c[0] === 'click' && c[1] === 'pm1')).toBe(true);
    expect(offCalls.some((c) => c[0] === 'mouseenter' && c[1] === 'pm1')).toBe(true);
    expect(offCalls.some((c) => c[0] === 'mouseleave' && c[1] === 'pm1')).toBe(true);

    // MapboxRenderer overrides executeWorkbenchSql and onWorkbenchResultLayer
    expect(MapboxRenderer.prototype['executeWorkbenchSql']).not.toBe(
      BaseMapRenderer.prototype['executeWorkbenchSql'],
    );
    (
      renderer as unknown as {
        onWorkbenchResultLayer: (id: string, fc: GeoJSON.FeatureCollection) => void;
      }
    ).onWorkbenchResultLayer('sql-res', {
      type: 'FeatureCollection',
      features: [
        { type: 'Feature', geometry: { type: 'Point', coordinates: [0, 0] }, properties: {} },
      ],
    });
    expect(layers.has('sql-res')).toBe(true);
    expect(sources.has('sql-res-source')).toBe(true);

    renderer.destroy();
  });

  it('duckdbGeoParquet terminates worker and revokes blob URL when db.instantiate fails', async () => {
    const terminateSpy = vi.fn();
    const createSpy = vi
      .spyOn(URL, 'createObjectURL')
      .mockReturnValue('blob:fake-duckdb-worker');
    const revokeSpy = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {});
    vi.stubGlobal(
      'Worker',
      class {
        terminate = terminateSpy;
      },
    );
    vi.doMock('@duckdb/duckdb-wasm', () => ({
      getJsDelivrBundles: () => ({}),
      selectBundle: async () => ({
        mainModule: 'duckdb.wasm',
        mainWorker: 'worker.js',
        pthreadWorker: undefined,
      }),
      ConsoleLogger: class {},
      LogLevel: { WARNING: 2 },
      AsyncDuckDB: class {
        async instantiate() {
          throw new Error('wasm instantiate boom');
        }
      },
    }));

    vi.resetModules();
    const { executeDuckDBSpatialSql } = await import('../../src/core/duckdbGeoParquet');
    await expect(executeDuckDBSpatialSql('SELECT 1')).rejects.toThrow(/wasm instantiate boom/);
    expect(createSpy).toHaveBeenCalledTimes(1);
    expect(terminateSpy).toHaveBeenCalledTimes(1);
    expect(revokeSpy).toHaveBeenCalledWith('blob:fake-duckdb-worker');
    vi.doUnmock('@duckdb/duckdb-wasm');
  });
});
