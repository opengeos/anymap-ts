import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import {
  GlobeGLRenderer,
  GLOBE_TEXTURE_PRESETS,
  zoomToAltitude,
  altitudeToZoom,
} from '../../src/globegl/GlobeGLRenderer';
import type { MapWidgetModel } from '../../src/types/anywidget';

const PRELOADED_FACTORY_KEY = Symbol.for('anymap-ts.globegl.factory');

function createMockGlobeFactory() {
  const calls: Record<string, unknown[]> = {};
  let destroyed = false;
  let clickCb: ((coords: { lat: number; lng: number }) => void) | null = null;
  const controls = {
    autoRotate: false,
    autoRotateSpeed: 0.6,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  };

  const api: Record<string, unknown> = {
    _destructor: () => {
      destroyed = true;
    },
    controls: () => controls,
    onGlobeClick: (cb: (coords: { lat: number; lng: number }) => void) => {
      clickCb = cb;
      return api;
    },
    pointOfView: (...args: unknown[]) => {
      if (args.length === 0) return { lat: 25, lng: -40, altitude: 2.2 };
      (calls.pointOfView ||= []).push(args);
      return api;
    },
  };

  const chainMethods = [
    'width', 'height', 'globeImageUrl', 'bumpImageUrl', 'backgroundImageUrl',
    'backgroundColor', 'showAtmosphere', 'atmosphereColor', 'atmosphereAltitude',
    'showGraticules', 'arcsData', 'arcStartLat', 'arcStartLng', 'arcEndLat',
    'arcEndLng', 'arcColor', 'arcAltitude', 'arcStroke', 'arcDashLength',
    'arcDashGap', 'arcDashAnimateTime', 'arcLabel', 'pointsData', 'pointLat',
    'pointLng', 'pointAltitude', 'pointRadius', 'pointColor', 'pointLabel',
    'ringsData', 'ringLat', 'ringLng', 'ringColor', 'ringMaxRadius',
    'ringPropagationSpeed', 'ringRepeatPeriod', 'polygonsData', 'polygonCapColor',
    'polygonSideColor', 'polygonStrokeColor', 'polygonAltitude', 'polygonLabel',
    'hexBinPointsData', 'hexBinPointLat', 'hexBinPointLng', 'hexBinPointWeight',
    'hexBinResolution', 'hexMargin', 'hexAltitude', 'hexTopColor', 'hexSideColor',
    'pathsData', 'pathPoints', 'pathPointLat', 'pathPointLng', 'pathPointAlt',
    'pathColor', 'pathStroke', 'pathDashLength', 'pathDashGap', 'pathDashAnimateTime',
    'pathLabel', 'labelsData', 'labelLat', 'labelLng', 'labelText', 'labelSize',
    'labelDotRadius', 'labelColor', 'labelAltitude',
  ];
  for (const name of chainMethods) {
    api[name] = (...args: unknown[]) => {
      (calls[name] ||= []).push(args);
      return api;
    };
  }

  (globalThis as unknown as Record<symbol, unknown>)[PRELOADED_FACTORY_KEY] = () => api;
  return {
    calls,
    controls,
    triggerClick: (coords: { lat: number; lng: number }) => clickCb?.(coords),
    isDestroyed: () => destroyed,
  };
}

function createMockModel(initial: Record<string, unknown> = {}) {
  const state: Record<string, unknown> = {
    center: [-40, 25],
    zoom: 2,
    altitude: 2.2,
    width: '100%',
    height: '580px',
    globe_texture: 'night',
    globe_image_url: '',
    bump_image_url: '',
    background_image_url: '',
    background_color: '#020617',
    show_atmosphere: true,
    atmosphere_color: '#38bdf8',
    atmosphere_altitude: 0.18,
    show_graticules: false,
    auto_rotate: true,
    auto_rotate_speed: 0.5,
    _js_calls: [],
    _js_events: [],
    ...initial,
  };
  const listeners = new Map<string, Set<() => void>>();
  const model = {
    get: (k: string) => state[k],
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
  return { model, state };
}

describe('GlobeGLRenderer', () => {
  beforeEach(() => {
    document.body.innerHTML = '';
    delete (globalThis as unknown as Record<symbol, unknown>)[PRELOADED_FACTORY_KEY];
  });

  afterEach(() => {
    document.body.innerHTML = '';
    delete (globalThis as unknown as Record<symbol, unknown>)[PRELOADED_FACTORY_KEY];
  });

  it('converts zoom and altitude symmetrically and exposes texture presets', () => {
    expect(Object.keys(GLOBE_TEXTURE_PRESETS)).toContain('blue-marble');
    expect(Object.keys(GLOBE_TEXTURE_PRESETS)).toContain('night');
    const alt = zoomToAltitude(4);
    expect(altitudeToZoom(alt)).toBeCloseTo(4, 3);
  });

  it('mounts layers, choropleth legend, layer control, click events, and destroys cleanly', async () => {
    const mocks = createMockGlobeFactory();
    const el = document.createElement('div');
    document.body.appendChild(el);

    const fc = {
      type: 'FeatureCollection',
      features: [
        {
          type: 'Feature',
          properties: { name: 'A', val: 10 },
          geometry: { type: 'Polygon', coordinates: [[[-10, 10], [10, 10], [10, 20], [-10, 20], [-10, 10]]] },
        },
      ],
    };

    const { model, state } = createMockModel({
      _js_calls: [
        { id: 1, method: 'addArcs', args: [], kwargs: { name: 'flights', data: [{ startLat: 40, startLng: -74, endLat: 51, endLng: 0 }] } },
        { id: 2, method: 'addRings', args: [], kwargs: { name: 'hubs', data: [{ lat: 40, lng: -74 }] } },
        { id: 3, method: 'addChoropleth', args: [], kwargs: { name: 'regions', data: fc, column: 'val', legend: true } },
        { id: 4, method: 'addHexBins', args: [], kwargs: { name: 'hex', data: [{ lat: 40, lng: -74, weight: 5 }] } },
        { id: 5, method: 'addPaths', args: [], kwargs: { name: 'tracks', data: [{ points: [[40, -74], [51, 0]] }] } },
        { id: 6, method: 'addLabels', args: [], kwargs: { name: 'cities', data: [{ lat: 40, lng: -74, text: 'NYC' }] } },
        { id: 7, method: 'addMarker', args: [], kwargs: { id: 'm1', lng: -74, lat: 40, popup: '<b>NYC</b>' } },
        { id: 8, method: 'addLayerControl', args: [], kwargs: { position: 'top-right' } },
      ],
    });

    const renderer = new GlobeGLRenderer(model, el);
    await renderer.initialize();

    expect(mocks.controls.autoRotate).toBe(true);
    expect(mocks.calls.arcsData.at(-1)?.[0]).toHaveLength(1);
    expect(mocks.calls.ringsData.at(-1)?.[0]).toHaveLength(1);
    expect(mocks.calls.polygonsData.at(-1)?.[0]).toHaveLength(1);
    expect(mocks.calls.hexBinPointsData.at(-1)?.[0]).toHaveLength(1);
    expect(mocks.calls.pathsData.at(-1)?.[0]).toHaveLength(1);
    expect(mocks.calls.labelsData.at(-1)?.[0]).toHaveLength(1);
    expect(mocks.calls.pointsData.at(-1)?.[0]).toHaveLength(1);
    expect(el.querySelector('.anymap-globegl-layer-control')).not.toBeNull();
    expect(el.querySelector('.anymap-globegl-legend')).not.toBeNull();

    // Removing choropleth cleans up its auto-legend
    model.set('_js_calls', [{ id: 9, method: 'removeLayer', args: ['regions'], kwargs: {} }]);
    expect(el.querySelector('.anymap-globegl-legend')).toBeNull();

    mocks.triggerClick({ lat: 35.9, lng: -83.9 });
    expect(state.clicked).toEqual({ lng: -83.9, lat: 35.9 });

    renderer.destroy();
    expect(mocks.isDestroyed()).toBe(true);
    expect(el.querySelector('.anymap-globegl-container')).toBeNull();
  });

  it('handles none texture, zoom-derived altitude, per-layer arc colors, explicit zeros, and mixed GeoJSON cleanup', async () => {
    const mocks = createMockGlobeFactory();
    const el = document.createElement('div');
    document.body.appendChild(el);

    const mixedFc = {
      type: 'FeatureCollection',
      features: [
        {
          type: 'Feature',
          properties: { name: 'Poly' },
          geometry: { type: 'Polygon', coordinates: [[[-5, 5], [5, 5], [5, 10], [-5, 10], [-5, 5]]] },
        },
        {
          type: 'Feature',
          properties: { name: 'Pin' },
          geometry: { type: 'Point', coordinates: [0, 7] },
        },
      ],
    };

    const { model } = createMockModel({
      globe_texture: 'none',
      altitude: 0,
      zoom: 5,
      _js_calls: [
        {
          id: 1,
          method: 'addArcs',
          args: [],
          kwargs: {
            name: 'a1',
            color: '#ff0000',
            dashGap: 0,
            data: [{ startLat: 0, startLng: 0, endLat: 10, endLng: 10 }],
          },
        },
        {
          id: 2,
          method: 'addArcs',
          args: [],
          kwargs: {
            name: 'a2',
            color: '#00ff00',
            data: [{ startLat: 20, startLng: 20, endLat: 30, endLng: 30 }],
          },
        },
        { id: 3, method: 'addGeoJSON', args: [], kwargs: { name: 'mixed', data: mixedFc } },
      ],
    });

    const renderer = new GlobeGLRenderer(model, el);
    await renderer.initialize();

    expect(mocks.calls.globeImageUrl.at(-1)?.[0]).toBe('');
    expect(mocks.calls.pointOfView[0]?.[0]).toMatchObject({ altitude: zoomToAltitude(5) });

    const arcItems = mocks.calls.arcsData.at(-1)?.[0] as Record<string, unknown>[];
    const colorAccessor = mocks.calls.arcColor.at(-1)?.[0] as (d: object) => string;
    const gapAccessor = mocks.calls.arcDashGap.at(-1)?.[0] as (d: object) => number;
    expect(colorAccessor(arcItems[0])).toBe('#ff0000');
    expect(colorAccessor(arcItems[1])).toBe('#00ff00');
    expect(gapAccessor(arcItems[0])).toBe(0);

    // Mixed GeoJSON companion points are removed alongside polygons
    expect(mocks.calls.pointsData.at(-1)?.[0]).toHaveLength(1);
    model.set('_js_calls', [
      { id: 4, method: 'removeLayer', args: ['mixed'], kwargs: {} },
      { id: 5, method: 'fitBounds', args: [[-10, 20, 30, 60]], kwargs: { duration: 800 } },
    ]);
    expect(mocks.calls.pointsData.at(-1)?.[0]).toHaveLength(0);
    expect(mocks.calls.polygonsData.at(-1)?.[0]).toHaveLength(0);
    const fitPov = mocks.calls.pointOfView.at(-1);
    expect(fitPov?.[0]).toMatchObject({ lng: 10, lat: 40 });
    expect(fitPov?.[1]).toBe(800);

    // Antimeridian-crossing bounds normalize east += 360 and wrap midpoint to [-180, 180]
    model.set('_js_calls', [
      { id: 6, method: 'fitBounds', args: [[170, -10, -170, 10]], kwargs: { duration: 400 } },
    ]);
    const antiSymPov = mocks.calls.pointOfView.at(-1)?.[0] as {
      lng: number;
      lat: number;
      altitude: number;
    };
    expect(antiSymPov.lng).toBe(180);
    expect(antiSymPov.lat).toBe(0);
    expect(antiSymPov.altitude).toBeCloseTo(zoomToAltitude(Math.log2(360 / 20)), 5);

    model.set('_js_calls', [
      { id: 7, method: 'fitBounds', args: [[170, -10, -160, 10]], kwargs: { duration: 400 } },
    ]);
    const antiWrapPov = mocks.calls.pointOfView.at(-1)?.[0] as {
      lng: number;
      lat: number;
      altitude: number;
    };
    expect(antiWrapPov.lng).toBe(-175);
    expect(antiWrapPov.lat).toBe(0);
    expect(antiWrapPov.altitude).toBeCloseTo(zoomToAltitude(Math.log2(360 / 30)), 5);

    renderer.destroy();
  });
});
