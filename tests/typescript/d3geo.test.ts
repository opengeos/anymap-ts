import { geoArea } from 'd3-geo';
import type { FeatureCollection } from 'geojson';
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import {
  D3GeoRenderer,
  SUPPORTED_D3GEO_PROJECTIONS,
  createD3Projection,
  rewindFeatureCollectionForD3,
} from '../../src/d3geo/D3GeoRenderer';
import type { MapWidgetModel } from '../../src/types/anywidget';

function createMockModel(initial: Record<string, unknown> = {}) {
  const state: Record<string, unknown> = {
    center: [0, 0],
    zoom: 1,
    width: '100%',
    height: '500px',
    projection: 'equalEarth',
    rotate: [0, 0, 0],
    graticule: true,
    sphere: true,
    background: '#f8fafc',
    ocean_color: '#dbeafe',
    _last_svg: '',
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

describe('D3GeoRenderer', () => {
  beforeEach(() => {
    document.body.innerHTML = '';
  });

  afterEach(() => {
    document.body.innerHTML = '';
  });

  it('constructs core and extended projections cleanly', () => {
    expect(SUPPORTED_D3GEO_PROJECTIONS.length).toBeGreaterThanOrEqual(20);
    for (const name of ['naturalEarth1', 'equalEarth', 'robinson', 'winkel3', 'orthographic', 'albersUsa', 'homolosine']) {
      const proj = createD3Projection(name);
      expect(typeof proj).toBe('function');
    }
  });

  it('renders SVG sphere, graticule, choropleth, bubbles, markers, legend, and exports _last_svg', async () => {
    const fc = {
      type: 'FeatureCollection',
      features: [
        {
          type: 'Feature',
          properties: { name: 'BoxA', val: 10 },
          geometry: {
            type: 'Polygon',
            coordinates: [[[-20, 10], [20, 10], [20, 40], [-20, 40], [-20, 10]]],
          },
        },
        {
          type: 'Feature',
          properties: { name: 'BoxB', val: 90 },
          geometry: {
            type: 'Polygon',
            coordinates: [[[30, 10], [70, 10], [70, 40], [30, 40], [30, 10]]],
          },
        },
      ],
    };

    const el = document.createElement('div');
    document.body.appendChild(el);
    const { model, state } = createMockModel({
      _js_calls: [
        { id: 1, method: 'addChoropleth', args: [], kwargs: { name: 'boxes', data: fc, column: 'val', cmap: 'viridis', legend: true } },
        { id: 2, method: 'addBubbles', args: [], kwargs: { name: 'bub', data: fc, column: 'val', color: '#ef4444' } },
        { id: 3, method: 'addMarker', args: [], kwargs: { id: 'm1', lng: 0, lat: 25, title: 'Center' } },
        { id: 4, method: 'addLayerControl', args: [], kwargs: { position: 'top-right' } },
        { id: 5, method: 'setProjection', args: ['robinson'], kwargs: {} },
      ],
    });

    const renderer = new D3GeoRenderer(model, el);
    await renderer.initialize();

    const svg = el.querySelector('svg.anymap-d3geo-svg');
    expect(svg).not.toBeNull();
    expect(svg?.querySelector('.anymap-d3geo-sphere')).not.toBeNull();
    expect(svg?.querySelector('.anymap-d3geo-graticule')).not.toBeNull();
    expect(svg?.querySelector('g[data-layer="boxes"]')?.querySelectorAll('path').length).toBe(2);
    expect(svg?.querySelector('g[data-layer="bub"]')?.querySelectorAll('circle').length).toBe(2);
    expect(svg?.querySelector('g[data-layer="__markers"]')?.querySelectorAll('circle').length).toBe(1);
    expect(el.querySelector('.anymap-d3geo-layer-control')).not.toBeNull();
    expect(el.querySelector('.anymap-d3geo-legend')).not.toBeNull();
    expect(String(state._last_svg)).toContain('<svg');

    renderer.destroy();
    expect(el.querySelector('svg')).toBeNull();
  });

  it('rewinds RFC 7946 counterclockwise exterior rings so d3-geo renders interiors instead of complements', () => {
    const rfc7946: FeatureCollection = {
      type: 'FeatureCollection',
      features: [
        {
          type: 'Feature',
          properties: { name: 'CCW Box' },
          geometry: {
            type: 'Polygon',
            // Counterclockwise (standard RFC 7946 exterior ring): d3-geo sees > 2*pi before rewinding
            coordinates: [
              [
                [-10, 10],
                [10, 10],
                [10, 30],
                [-10, 30],
                [-10, 10],
              ],
            ],
          },
        },
      ],
    };

    expect(geoArea(rfc7946.features[0])).toBeGreaterThan(2 * Math.PI);
    const rewound = rewindFeatureCollectionForD3(rfc7946);
    expect(geoArea(rewound.features[0])).toBeLessThan(1.0);
  });

  it('ignores null/empty choropleth values, guards prototype keys, and removes choropleth legends on layer removal', async () => {
    const fc = {
      type: 'FeatureCollection',
      features: [
        {
          type: 'Feature',
          properties: { name: 'Missing', val: null },
          geometry: { type: 'Polygon', coordinates: [[[-10, 10], [-10, 20], [0, 20], [0, 10], [-10, 10]]] },
        },
        {
          type: 'Feature',
          properties: { name: 'Empty', val: '' },
          geometry: { type: 'Polygon', coordinates: [[[10, 10], [10, 20], [20, 20], [20, 10], [10, 10]]] },
        },
        {
          type: 'Feature',
          properties: { name: 'Valid', val: 50 },
          geometry: { type: 'Polygon', coordinates: [[[30, 10], [30, 20], [40, 20], [40, 10], [30, 10]]] },
        },
      ],
    };

    const el = document.createElement('div');
    document.body.appendChild(el);
    const { model } = createMockModel({
      projection: 'constructor',
      _js_calls: [
        { id: 1, method: 'addChoropleth', args: [], kwargs: { name: 'choro', data: fc, column: 'val', cmap: 'constructor', legend: true } },
      ],
    });
    const renderer = new D3GeoRenderer(model, el);
    await renderer.initialize();

    const paths = el.querySelectorAll('g[data-layer="choro"] path');
    expect(paths.length).toBe(3);
    expect(paths[0].getAttribute('fill')).toBe('#cbd5e1');
    expect(paths[1].getAttribute('fill')).toBe('#cbd5e1');
    expect(paths[2].getAttribute('fill')).not.toBe('#cbd5e1');
    expect(el.querySelectorAll('.anymap-d3geo-legend').length).toBe(1);

    model.set('_js_calls', [{ id: 2, method: 'removeLayer', args: ['choro'], kwargs: {} }]);
    expect(el.querySelectorAll('.anymap-d3geo-legend').length).toBe(0);

    renderer.destroy();
  });

  it('clips back-of-globe markers on orthographic projection and handles single-point fitBounds', async () => {
    const el = document.createElement('div');
    document.body.appendChild(el);
    const { model } = createMockModel({
      projection: 'orthographic',
      rotate: [0, 0, 0],
      _js_calls: [
        {
          id: 1,
          method: 'addGeoJSON',
          args: [],
          kwargs: {
            name: 'single-pt',
            data: { type: 'Point', coordinates: [0, 0] },
            fitBounds: true,
          },
        },
        { id: 2, method: 'addMarker', args: [], kwargs: { id: 'front', lng: 0, lat: 0, title: 'Front' } },
        { id: 3, method: 'addMarker', args: [], kwargs: { id: 'back', lng: 180, lat: 0, title: 'Back' } },
      ],
    });
    const renderer = new D3GeoRenderer(model, el);
    await renderer.initialize();

    // Only the front-hemisphere marker should render; [180, 0] is behind the globe horizon
    expect(el.querySelectorAll('g[data-layer="__markers"] circle').length).toBe(1);
    expect(el.querySelectorAll('g[data-layer="single-pt"] path').length).toBe(1);
    renderer.destroy();
  });
});
