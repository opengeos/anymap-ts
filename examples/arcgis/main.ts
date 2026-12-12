import '../../src/arcgis/arcgis.css';
import { ArcGISRenderer } from '../../src/arcgis/ArcGISRenderer';
import type { MapWidgetModel } from '../../src/types/anywidget';

const state: Record<string, unknown> = {
  center: [-122.4194, 37.7749],
  zoom: 11,
  width: '100%',
  height: '100vh',
  basemap: 'osm',
  scene: false,
  ground: '',
  theme: 'light',
  api_key: '',
  webmap_id: '',
  portal_url: '',
  sdk_version: '4.32',
  tilt: 0,
  heading: 0,
  _js_calls: [
    {
      id: 1,
      method: 'addMarker',
      args: [],
      kwargs: { id: 'sf', lng: -122.4194, lat: 37.7749, title: 'San Francisco', popup: 'ArcGIS Maps SDK in anymap-ts' },
    },
    { id: 2, method: 'addLayerControl', args: [], kwargs: { position: 'top-right', collapsed: true } },
    { id: 3, method: 'addLegend', args: [], kwargs: { position: 'bottom-right', collapsed: false } },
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
const renderer = new ArcGISRenderer(model, app);
renderer.initialize();
