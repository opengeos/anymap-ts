import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import type { MapWidgetModel } from '../../src/types/anywidget';
import {
  buildAzureMapsAssetUrls,
  _resetAzureMapsLoaderForTesting,
} from '../../src/azuremaps/azureMapsLoader';
import { AzureMapsRenderer } from '../../src/azuremaps/AzureMapsRenderer';

function createMockModel(initial: Record<string, unknown> = {}): MapWidgetModel {
  const state: Record<string, unknown> = {
    center: [-122.33, 47.6],
    zoom: 10,
    width: '100%',
    height: '600px',
    style: 'blank',
    map_style: 'blank',
    pitch: 20,
    bearing: 0,
    language: 'en-US',
    view: 'Auto',
    sdk_version: '3',
    subscription_key: '',
    _js_calls: [],
    _js_events: [],
    ...initial,
  };
  const listeners = new Map<string, Set<() => void>>();
  return {
    get: <T>(k: string): T => state[k] as T,
    set: (k: string, v: unknown) => {
      state[k] = v;
      for (const cb of listeners.get(`change:${k}`) || []) cb();
    },
    save_changes: vi.fn(),
    on: (ev: string, cb: () => void) => {
      if (!listeners.has(ev)) listeners.set(ev, new Set());
      listeners.get(ev)!.add(cb);
    },
    off: (ev: string, cb?: () => void) => {
      if (!cb) listeners.delete(ev);
      else listeners.get(ev)?.delete(cb);
    },
  } as unknown as MapWidgetModel;
}

function createMockContainer(): HTMLElement {
  const el = document.createElement('div');
  el.style.width = '800px';
  el.style.height = '600px';
  document.body.appendChild(el);
  return el;
}

describe('AzureMapsRenderer & loader', () => {
  beforeEach(() => {
    _resetAzureMapsLoaderForTesting();
    document.body.innerHTML = '';
  });

  afterEach(() => {
    delete (globalThis as Record<string, unknown>).atlas;
  });

  it('builds safe CDN URLs and sanitizes invalid versions', () => {
    expect(buildAzureMapsAssetUrls({ version: '3' })).toEqual({
      scriptUrl: 'https://atlas.microsoft.com/sdk/javascript/mapcontrol/3/atlas.min.js',
      cssUrl: 'https://atlas.microsoft.com/sdk/javascript/mapcontrol/3/atlas.min.css',
    });
    expect(buildAzureMapsAssetUrls({ version: '../../evil' }).scriptUrl).toContain(
      '/mapcontrol/3/atlas.min.js'
    );
  });

  it('shows setup notice when subscription_key is missing for a keyed style', async () => {
    const model = createMockModel({ style: 'road', map_style: 'road', subscription_key: '' });
    const el = createMockContainer();
    const renderer = new AzureMapsRenderer(model, el);
    await renderer.initialize();

    expect(el.querySelector('.anymap-azuremaps-notice')).not.toBeNull();
    const events = model.get<Array<{ type: string }>>('_js_events');
    expect(events.some((e) => e.type === 'error')).toBe(true);
    renderer.destroy();
  });

  it('mounts keyless blank map with tile, GeoJSON, heatmap, markers, controls, and destroys cleanly', async () => {
    const readyHandlers: Array<() => void> = [];
    const markerClickHandlers: Array<() => void> = [];
    const mockAddLayer = vi.fn();
    const mockRemoveLayer = vi.fn();
    const mockAddSource = vi.fn();
    const mockRemoveSource = vi.fn();
    const mockAddMarker = vi.fn();
    const mockRemoveMarker = vi.fn();
    const mockTogglePopup = vi.fn();
    const mockPopupOpen = vi.fn();
    const mockAddControl = vi.fn();
    const mockSetCamera = vi.fn();
    const mockSetTraffic = vi.fn();
    const mockDispose = vi.fn();

    (globalThis as Record<string, unknown>).atlas = {
      AuthenticationType: { subscriptionKey: 'subscriptionKey', anonymous: 'anonymous' },
      Map: vi.fn(function () {
        return {
          events: {
            add: vi.fn((ev: string, fnOrTarget: unknown, handler?: () => void) => {
              if (ev === 'ready' && typeof fnOrTarget === 'function') {
                readyHandlers.push(fnOrTarget as () => void);
              } else if (ev === 'click' && typeof handler === 'function') {
                markerClickHandlers.push(handler);
              }
            }),
            remove: vi.fn(),
          },
          sources: { add: mockAddSource, remove: mockRemoveSource },
          layers: { add: mockAddLayer, remove: mockRemoveLayer },
          markers: { add: mockAddMarker, remove: mockRemoveMarker },
          controls: { add: mockAddControl, remove: vi.fn() },
          popups: { add: vi.fn(), remove: vi.fn() },
          setCamera: mockSetCamera,
          getCamera: vi.fn(() => ({ center: [-122.33, 47.6], zoom: 10 })),
          setStyle: vi.fn(),
          setTraffic: mockSetTraffic,
          resize: vi.fn(),
          dispose: mockDispose,
        };
      }),
      source: {
        DataSource: vi.fn(function () {
          return { add: vi.fn(), clear: vi.fn() };
        }),
      },
      layer: {
        TileLayer: vi.fn(function () {
          return { setOptions: vi.fn() };
        }),
        PolygonLayer: vi.fn(function () {
          return { setOptions: vi.fn() };
        }),
        LineLayer: vi.fn(function () {
          return { setOptions: vi.fn() };
        }),
        BubbleLayer: vi.fn(function () {
          return { setOptions: vi.fn() };
        }),
        SymbolLayer: vi.fn(function () {
          return { setOptions: vi.fn() };
        }),
        HeatMapLayer: vi.fn(function () {
          return { setOptions: vi.fn() };
        }),
      },
      HtmlMarker: vi.fn(function () {
        return { setOptions: vi.fn(), getElement: vi.fn(), togglePopup: mockTogglePopup };
      }),
      Popup: vi.fn(function () {
        return { open: mockPopupOpen, close: vi.fn(), setOptions: vi.fn() };
      }),
      control: {
        ZoomControl: vi.fn(function () {
          return {};
        }),
        CompassControl: vi.fn(function () {
          return {};
        }),
        PitchControl: vi.fn(function () {
          return {};
        }),
        StyleControl: vi.fn(function () {
          return {};
        }),
      },
    };

    const model = createMockModel({
      style: 'road',
      map_style: 'road',
      subscription_key: 'test-azure-key',
      _js_calls: [
        {
          id: 1,
          method: 'addTileLayer',
          args: [],
          kwargs: { name: 'OSM', url: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png' },
        },
        {
          id: 2,
          method: 'addGeoJSON',
          args: [],
          kwargs: {
            name: 'pts',
            data: {
              type: 'FeatureCollection',
              features: [
                {
                  type: 'Feature',
                  properties: { name: 'Seattle' },
                  geometry: { type: 'Point', coordinates: [-122.33, 47.6] },
                },
              ],
            },
          },
        },
        {
          id: 3,
          method: 'addHeatmap',
          args: [],
          kwargs: {
            name: 'heat',
            data: {
              type: 'FeatureCollection',
              features: [
                {
                  type: 'Feature',
                  properties: { w: 5 },
                  geometry: { type: 'Point', coordinates: [-122.33, 47.6] },
                },
              ],
            },
          },
        },
        {
          id: 4,
          method: 'addMarker',
          args: [],
          kwargs: { id: 'm1', lng: -122.33, lat: 47.6, title: 'HQ', popup: 'Hello' },
        },
        { id: 5, method: 'addControl', args: [], kwargs: { type: 'zoom', position: 'top-left' } },
        { id: 6, method: 'addLayerControl', args: [], kwargs: { position: 'top-right' } },
        {
          id: 7,
          method: 'addLegend',
          args: [],
          kwargs: { id: 'leg', title: 'Legend', items: [{ label: 'Hub', color: '#0078d4' }] },
        },
        {
          id: 8,
          method: 'flyTo',
          args: [-74.0, 40.7],
          kwargs: { zoom: 11, duration: 500 },
        },
      ],
    });
    const el = createMockContainer();
    const renderer = new AzureMapsRenderer(model, el);
    await renderer.initialize();
    readyHandlers.forEach((fn) => fn());

    expect(mockAddLayer).toHaveBeenCalled();
    expect(mockAddSource).toHaveBeenCalledTimes(2);
    expect(mockAddMarker).toHaveBeenCalledTimes(1);
    expect(mockAddControl).toHaveBeenCalledTimes(1);
    expect(mockSetCamera).toHaveBeenCalledWith(
      expect.objectContaining({ center: [-74.0, 40.7], zoom: 11, type: 'fly' }),
    );
    expect(el.querySelectorAll('.anymap-azuremaps-panel').length).toBe(2);

    // Marker click triggers popup toggle
    markerClickHandlers.at(-1)?.();
    expect(mockTogglePopup).toHaveBeenCalledTimes(1);

    renderer.destroy();
    expect(mockDispose).toHaveBeenCalledTimes(1);
    expect(el.querySelector('.anymap-azuremaps-root')).toBeNull();
  });
});
