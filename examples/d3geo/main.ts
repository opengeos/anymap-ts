import '../../src/d3geo/d3geo.css';
import { D3GeoRenderer } from '../../src/d3geo/D3GeoRenderer';
import type { MapWidgetModel } from '../../src/types/anywidget';

const sampleRegions = {
  type: 'FeatureCollection',
  features: [
    {
      type: 'Feature',
      properties: { name: 'North America', score: 82 },
      geometry: {
        type: 'Polygon',
        coordinates: [[[-125, 25], [-70, 25], [-70, 55], [-125, 55], [-125, 25]]],
      },
    },
    {
      type: 'Feature',
      properties: { name: 'Europe', score: 91 },
      geometry: {
        type: 'Polygon',
        coordinates: [[[-10, 36], [30, 36], [30, 62], [-10, 62], [-10, 36]]],
      },
    },
    {
      type: 'Feature',
      properties: { name: 'East Asia', score: 68 },
      geometry: {
        type: 'Polygon',
        coordinates: [[[95, 20], [145, 20], [145, 50], [95, 50], [95, 20]]],
      },
    },
  ],
};

const state: Record<string, unknown> = {
  center: [0, 0],
  zoom: 1,
  width: '100%',
  height: '100vh',
  projection: 'equalEarth',
  rotate: [0, 0, 0],
  graticule: true,
  sphere: true,
  background: '#f8fafc',
  ocean_color: '#dbeafe',
  _last_svg: '',
  _js_calls: [
    {
      id: 1,
      method: 'addChoropleth',
      args: [],
      kwargs: { name: 'regions', data: sampleRegions, column: 'score', cmap: 'viridis', legend: true },
    },
    { id: 2, method: 'addLayerControl', args: [], kwargs: { position: 'top-right' } },
  ],
  _js_events: [],
};

const listeners = new Map<string, Set<() => void>>();
const model = {
  get: (key: string) => state[key],
  set: (key: string, val: unknown) => {
    state[key] = val;
    for (const cb of listeners.get(`change:${key}`) || []) cb();
  },
  save_changes: () => {},
  on: (event: string, cb: () => void) => {
    if (!listeners.has(event)) listeners.set(event, new Set());
    listeners.get(event)!.add(cb);
  },
  off: (event: string, cb?: () => void) => {
    if (!cb) listeners.delete(event);
    else listeners.get(event)?.delete(cb);
  },
} as unknown as MapWidgetModel;

const app = document.getElementById('app')!;
const renderer = new D3GeoRenderer(model, app);
renderer.initialize();
