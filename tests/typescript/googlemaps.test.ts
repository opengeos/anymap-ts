import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  buildGoogleMapsScriptUrl,
  loadGoogleMaps,
  resetGoogleMapsLoaderCache,
} from '../../src/googlemaps/googleMapsLoader';
import { GoogleMapsRenderer } from '../../src/googlemaps/GoogleMapsRenderer';
import type { MapWidgetModel } from '../../src/types/anywidget';

function createMockModel(initial: Record<string, unknown> = {}): {
  model: MapWidgetModel;
  state: Record<string, unknown>;
} {
  const state: Record<string, unknown> = {
    center: [-122.4194, 37.7749],
    zoom: 12,
    width: '100%',
    height: '400px',
    map_type: 'roadmap',
    tilt: 0,
    heading: 0,
    map_id: '',
    map_styles: [],
    traffic_enabled: false,
    transit_enabled: false,
    bicycling_enabled: false,
    api_key: 'test-api-key',
    _js_calls: [],
    _js_events: [],
    ...initial,
  };
  const listeners = new Map<string, Array<() => void>>();
  const model = {
    get: vi.fn((key: string) => state[key]),
    set: vi.fn((key: string, val: unknown) => {
      state[key] = val;
    }),
    save_changes: vi.fn(),
    on: vi.fn((ev: string, cb: () => void) => {
      const list = listeners.get(ev) || [];
      list.push(cb);
      listeners.set(ev, list);
    }),
    off: vi.fn(),
  } as unknown as MapWidgetModel;
  return { model, state };
}

function installMockGoogleMaps() {
  const overlayArr: unknown[] = [];
  const dataLayers: Array<{
    features: Array<{ id?: string; props: Record<string, unknown>; coords: Array<{ lat: () => number; lng: () => number }> }>;
    style: unknown;
    map: unknown;
    listeners: Record<string, (e: unknown) => void>;
  }> = [];
  const markers: Array<{ opts: Record<string, unknown>; map: unknown; listeners: Record<string, (e: unknown) => void> }> = [];
  const infoWindows: Array<{ content: unknown; opened: boolean; closed: boolean }> = [];
  const streetViewState = { position: null as unknown, pov: null as unknown, visible: false };

  const mapListeners: Record<string, (e: unknown) => void> = {};
  const mapInstance = {
    center: { lat: () => 37.7749, lng: () => -122.4194 },
    zoom: 12,
    mapTypeId: 'roadmap',
    tilt: 0,
    heading: 0,
    getCenter: vi.fn(() => mapInstance.center),
    setCenter: vi.fn((ll: { lat: number; lng: number }) => {
      mapInstance.center = { lat: () => ll.lat, lng: () => ll.lng };
    }),
    panTo: vi.fn((ll: { lat: number; lng: number }) => {
      mapInstance.center = { lat: () => ll.lat, lng: () => ll.lng };
    }),
    getZoom: vi.fn(() => mapInstance.zoom),
    setZoom: vi.fn((z: number) => {
      mapInstance.zoom = z;
    }),
    getBounds: vi.fn(() => ({
      getSouthWest: () => ({ lat: () => 37.7, lng: () => -122.5 }),
      getNorthEast: () => ({ lat: () => 37.85, lng: () => -122.35 }),
    })),
    fitBounds: vi.fn(),
    getMapTypeId: vi.fn(() => mapInstance.mapTypeId),
    setMapTypeId: vi.fn((t: string) => {
      mapInstance.mapTypeId = t;
    }),
    getTilt: vi.fn(() => mapInstance.tilt),
    setTilt: vi.fn((t: number) => {
      mapInstance.tilt = t;
    }),
    getHeading: vi.fn(() => mapInstance.heading),
    setHeading: vi.fn((h: number) => {
      mapInstance.heading = h;
    }),
    setOptions: vi.fn(),
    getStreetView: vi.fn(() => ({
      setPosition: vi.fn((p: unknown) => {
        streetViewState.position = p;
      }),
      setPov: vi.fn((p: unknown) => {
        streetViewState.pov = p;
      }),
      setVisible: vi.fn((v: boolean) => {
        streetViewState.visible = v;
      }),
      getVisible: () => streetViewState.visible,
    })),
    overlayMapTypes: {
      getLength: () => overlayArr.length,
      getAt: (i: number) => overlayArr[i],
      push: (el: unknown) => overlayArr.push(el),
      removeAt: (i: number) => overlayArr.splice(i, 1)[0],
    },
    addListener: vi.fn((name: string, fn: (e: unknown) => void) => {
      mapListeners[name] = fn;
      return { remove: vi.fn() };
    }),
  };

  class MockMap {
    constructor(_el: HTMLElement, opts: Record<string, unknown>) {
      if (opts.mapTypeId) mapInstance.mapTypeId = String(opts.mapTypeId);
      if (typeof opts.zoom === 'number') mapInstance.zoom = opts.zoom;
      return mapInstance;
    }
  }

  class MockData {
    features: Array<{ id?: string; props: Record<string, unknown>; coords: Array<{ lat: () => number; lng: () => number }> }> = [];
    style: unknown = null;
    map: unknown;
    listeners: Record<string, (e: unknown) => void> = {};
    constructor(opts?: { map?: unknown }) {
      this.map = opts?.map ?? null;
      dataLayers.push(this);
    }
    addGeoJson(fc: { features?: Array<{ id?: string; properties?: Record<string, unknown>; geometry?: { type: string; coordinates: number[] } }> }) {
      for (const f of fc.features || []) {
        const c = f.geometry?.type === 'Point' ? f.geometry.coordinates : [-122.4194, 37.7749];
        this.features.push({
          id: f.id,
          props: f.properties || {},
          coords: [{ lat: () => c[1], lng: () => c[0] }],
        });
      }
      return [];
    }
    setStyle(s: unknown) {
      this.style = s;
    }
    setMap(m: unknown) {
      this.map = m;
    }
    forEach(cb: (feat: unknown) => void) {
      for (const f of this.features) {
        cb({
          getId: () => f.id,
          getGeometry: () => ({
            getType: () => 'Point',
            forEachLatLng: (fn: (ll: { lat: () => number; lng: () => number }) => void) => {
              for (const ll of f.coords) fn(ll);
            },
          }),
          forEachProperty: (fn: (val: unknown, key: string) => void) => {
            for (const [k, v] of Object.entries(f.props)) fn(v, k);
          },
        });
      }
    }
    addListener(name: string, fn: (e: unknown) => void) {
      this.listeners[name] = fn;
      return { remove: vi.fn() };
    }
  }

  class MockMarker {
    opts: Record<string, unknown>;
    map: unknown;
    listeners: Record<string, (e: unknown) => void> = {};
    constructor(opts: Record<string, unknown>) {
      this.opts = opts;
      this.map = opts.map;
      markers.push(this);
    }
    setMap(m: unknown) {
      this.map = m;
    }
    addListener(name: string, fn: (e: unknown) => void) {
      this.listeners[name] = fn;
      return { remove: vi.fn() };
    }
  }

  class MockInfoWindow {
    content: unknown = null;
    opened = false;
    closed = false;
    setContent(c: unknown) {
      this.content = c;
    }
    setPosition() {}
    open() {
      this.opened = true;
    }
    close() {
      this.closed = true;
    }
    constructor() {
      infoWindows.push(this);
    }
  }

  class MockOverlay {
    map: unknown = null;
    opts: Record<string, unknown>;
    constructor(opts: Record<string, unknown> = {}) {
      this.opts = opts;
      this.map = opts.map ?? null;
    }
    setMap(m: unknown) {
      this.map = m;
    }
    setOptions(o: Record<string, unknown>) {
      this.opts = { ...this.opts, ...o };
    }
  }

  class MockImageMapType {
    opacity = 1;
    getTileUrl: (coord: { x: number; y: number }, zoom: number) => string | null;
    constructor(opts: { getTileUrl: (coord: { x: number; y: number }, zoom: number) => string | null; opacity?: number }) {
      this.getTileUrl = opts.getTileUrl;
      this.opacity = opts.opacity ?? 1;
    }
    setOpacity(o: number) {
      this.opacity = o;
    }
  }

  (globalThis as unknown as { google?: unknown }).google = {
    maps: {
      Map: MockMap,
      LatLng: class {
        constructor(public latVal: number, public lngVal: number) {}
        lat() {
          return this.latVal;
        }
        lng() {
          return this.lngVal;
        }
      },
      Data: MockData,
      Marker: MockMarker,
      InfoWindow: MockInfoWindow,
      Polyline: MockOverlay,
      Polygon: MockOverlay,
      Circle: MockOverlay,
      Rectangle: MockOverlay,
      GroundOverlay: class extends MockOverlay {
        constructor(_url: string, _bounds: unknown, opts: Record<string, unknown> = {}) {
          super(opts);
        }
      },
      ImageMapType: MockImageMapType,
      Size: class {
        constructor(public w: number, public h: number) {}
      },
      TrafficLayer: MockOverlay,
      TransitLayer: MockOverlay,
      BicyclingLayer: MockOverlay,
      visualization: {
        HeatmapLayer: MockOverlay,
      },
      event: {
        clearInstanceListeners: vi.fn(),
      },
    },
  };

  return { mapInstance, mapListeners, overlayArr, dataLayers, markers, infoWindows, streetViewState };
}

describe('GoogleMapsLoader & GoogleMapsRenderer', () => {
  beforeEach(() => {
    resetGoogleMapsLoaderCache();
    delete (globalThis as unknown as { google?: unknown }).google;
  });

  afterEach(() => {
    resetGoogleMapsLoaderCache();
    delete (globalThis as unknown as { google?: unknown }).google;
    document.body.innerHTML = '';
  });

  it('builds Google Maps script URLs cleanly and rejects missing API keys', async () => {
    const url = buildGoogleMapsScriptUrl({ apiKey: 'AIzaTest123' }, '__cb');
    expect(url).toContain('https://maps.googleapis.com/maps/api/js');
    expect(url).toContain('key=AIzaTest123');
    expect(url).toContain('callback=__cb');
    expect(url).toContain('loading=async');

    await expect(loadGoogleMaps({ apiKey: '' })).rejects.toThrow(/API key is required/i);
  });

  it('renders an inline error banner when API key is missing', async () => {
    const el = document.createElement('div');
    document.body.appendChild(el);
    const { model } = createMockModel({ api_key: '' });
    const renderer = new GoogleMapsRenderer(model, el);
    await renderer.initialize();
    expect(el.querySelector('.anymap-googlemaps-error')).not.toBeNull();
    renderer.destroy();
  });

  it('initializes map, processes layers/markers/XSS-safe popups/traffic/StreetView, and cleans up', async () => {
    const mocks = installMockGoogleMaps();
    const el = document.createElement('div');
    document.body.appendChild(el);

    const { model, state } = createMockModel({
      map_type: 'hybrid',
      traffic_enabled: true,
      _js_calls: [
        {
          id: 1,
          method: 'addTileLayer',
          args: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],
          kwargs: { name: 'osm', opacity: 0.8 },
        },
        {
          id: 2,
          method: 'addGeoJSON',
          args: [],
          kwargs: {
            name: 'cities',
            data: {
              type: 'FeatureCollection',
              features: [
                {
                  type: 'Feature',
                  id: 'sf',
                  geometry: { type: 'Point', coordinates: [-122.4194, 37.7749] },
                  properties: { name: 'San Francisco' },
                },
              ],
            },
          },
        },
        {
          id: 3,
          method: 'addMarker',
          args: [-122.4194, 37.7749],
          kwargs: {
            id: 'm1',
            popup: '<img src=x onerror="window.__gmaps_xss=1">Hello',
            allowHtml: false,
          },
        },
        {
          id: 4,
          method: 'addCircle',
          args: [],
          kwargs: { name: 'c1', lng: -122.4194, lat: 37.7749, radius: 500 },
        },
        {
          id: 5,
          method: 'addHeatmap',
          args: [],
          kwargs: { name: 'hm1', data: [[-122.4194, 37.7749, 2.0]] },
        },
        {
          id: 6,
          method: 'setStreetView',
          args: [],
          kwargs: { lng: -122.4194, lat: 37.7749, heading: 90, pitch: 5, visible: true },
        },
        {
          id: 7,
          method: 'addLayerControl',
          args: [],
          kwargs: { position: 'top-right' },
        },
        {
          id: 8,
          method: 'addLegend',
          args: [],
          kwargs: {
            id: 'leg1',
            title: '<b>Legend</b>',
            items: [{ label: 'City', color: '#2563eb' }],
          },
        },
      ],
    });

    const renderer = new GoogleMapsRenderer(model, el);
    await renderer.initialize();

    expect(mocks.mapInstance.mapTypeId).toBe('hybrid');
    expect(mocks.overlayArr.length).toBe(1);
    expect(mocks.dataLayers.length).toBe(1);
    expect(mocks.markers.length).toBe(1);
    expect(mocks.streetViewState.visible).toBe(true);
    expect(el.querySelector('.anymap-googlemaps-layer-control')).not.toBeNull();
    expect(el.querySelector('.anymap-googlemaps-legend')).not.toBeNull();

    // Trigger marker click -> InfoWindow must escape XSS payload when allowHtml=false
    mocks.markers[0].listeners.click({});
    expect(mocks.infoWindows.length).toBe(1);
    const contentEl = mocks.infoWindows[0].content as HTMLElement;
    expect(contentEl.querySelector('img')).toBeNull();
    expect(contentEl.textContent).toContain('Hello');

    // Trigger idle -> syncs current_center, current_bounds, viewport_bounds
    mocks.mapListeners.idle({});
    expect(state.current_center).toEqual([-122.4194, 37.7749]);
    expect(state.viewport_bounds).toEqual([-122.5, 37.7, -122.35, 37.85]);

    // Clean destroy
    renderer.destroy();
    expect(mocks.overlayArr.length).toBe(0);
    expect(el.querySelector('.anymap-googlemaps-layer-control')).toBeNull();
  });

  it('falls back to Canvas OverlayView when visualization.HeatmapLayer throws (Maps JS v3.65+)', async () => {
    installMockGoogleMaps();
    const overlayPane = document.createElement('div');
    let setMapCalledWith: unknown = null;
    class MockOverlayView {
      setMap(m: unknown) {
        setMapCalledWith = m;
        if (m) this.onAdd();
        else this.onRemove();
      }
      onAdd() {}
      draw() {}
      onRemove() {}
      getPanes() {
        return { overlayLayer: overlayPane };
      }
      getProjection() {
        return { fromLatLngToDivPixel: () => ({ x: 50, y: 50 }) };
      }
    }
    const gmaps = (globalThis as unknown as { google: { maps: Record<string, unknown> } }).google.maps;
    gmaps.OverlayView = MockOverlayView;
    gmaps.visualization = {
      HeatmapLayer: function () {
        throw new Error('The Heatmap Layer functionality is no longer available as of version 3.65.');
      },
    };

    const el = document.createElement('div');
    document.body.appendChild(el);
    const { model } = createMockModel({
      _js_calls: [
        {
          id: 1,
          method: 'addHeatmap',
          args: [],
          kwargs: {
            name: 'canvas-heat',
            data: [[-73.9855, 40.758, 1.0]],
            radius: 30,
            opacity: 0.75,
          },
        },
        { id: 2, method: 'addLayerControl', args: [], kwargs: { position: 'top-right' } },
      ],
    });

    const renderer = new GoogleMapsRenderer(model, el);
    await renderer.initialize();

    expect(setMapCalledWith).not.toBeNull();
    expect(overlayPane.querySelector('canvas')).not.toBeNull();
    expect(el.querySelector('.anymap-googlemaps-layer-control')?.textContent).toContain('canvas-heat');

    renderer.destroy();
    expect(setMapCalledWith).toBeNull();
    expect(overlayPane.querySelector('canvas')).toBeNull();
  });

  it('guards async heatmap import races against removeLayer and preserves pending state', async () => {
    installMockGoogleMaps();
    const resolvers: Array<(v: Record<string, unknown>) => void> = [];
    const createdOverlays: Array<{ map: unknown; opts: Record<string, unknown> }> = [];
    const gmaps = (globalThis as unknown as { google: { maps: Record<string, unknown> } }).google.maps;
    delete gmaps.visualization;
    gmaps.importLibrary = () =>
      new Promise<Record<string, unknown>>((res) => {
        resolvers.push(res);
      });

    const el = document.createElement('div');
    document.body.appendChild(el);
    const { model } = createMockModel({
      _js_calls: [
        { id: 1, method: 'addHeatmap', args: [], kwargs: { name: 'h1', data: [[-122.4, 37.78, 1]] } },
        { id: 2, method: 'removeLayer', args: ['h1'], kwargs: {} },
        { id: 3, method: 'addHeatmap', args: [], kwargs: { name: 'h2', data: [[-122.4, 37.78, 1]] } },
        { id: 4, method: 'setVisibility', args: ['h2', false], kwargs: {} },
      ],
    });

    const renderer = new GoogleMapsRenderer(model, el);
    await renderer.initialize();

    class MockHeatmap {
      map: unknown;
      opts: Record<string, unknown>;
      constructor(opts: Record<string, unknown>) {
        this.opts = opts;
        this.map = opts.map;
        createdOverlays.push(this);
      }
      setMap(m: unknown) {
        this.map = m;
      }
      setOptions(o: Record<string, unknown>) {
        Object.assign(this.opts, o);
      }
    }

    expect(resolvers.length).toBe(2);
    for (const resolveViz of resolvers) {
      resolveViz({ HeatmapLayer: MockHeatmap });
    }
    await new Promise((r) => setTimeout(r, 10));

    // h1 was cancelled before its import resolved; only h2 was created and immediately hidden.
    expect(createdOverlays.length).toBe(1);
    expect(createdOverlays[0].map).toBeNull();

    renderer.destroy();
  });
});
