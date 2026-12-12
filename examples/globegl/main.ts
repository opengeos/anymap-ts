import '../../src/globegl/globegl.css';
import { GlobeGLRenderer } from '../../src/globegl/GlobeGLRenderer';
import type { MapWidgetModel } from '../../src/types/anywidget';

const arcs = [
  { startLat: 40.7128, startLng: -74.006, endLat: 51.5072, endLng: -0.1276, label: 'New York -> London' },
  { startLat: 37.7749, startLng: -122.4194, endLat: 35.6762, endLng: 139.6503, label: 'San Francisco -> Tokyo' },
  { startLat: 51.5072, startLng: -0.1276, endLat: -23.5505, endLng: -46.6333, label: 'London -> Sao Paulo' },
  { startLat: 35.9606, startLng: -83.9207, endLat: 48.8566, endLng: 2.3522, label: 'Knoxville -> Paris' },
];

const rings = [
  { lat: 40.7128, lng: -74.006, color: '#38bdf8', maxRadius: 5 },
  { lat: 51.5072, lng: -0.1276, color: '#f43f5e', maxRadius: 5 },
  { lat: 35.6762, lng: 139.6503, color: '#f59e0b', maxRadius: 5 },
];

const state: Record<string, unknown> = {
  center: [-40, 25],
  zoom: 2,
  altitude: 2.2,
  width: '100%',
  height: '100vh',
  globe_texture: 'night',
  globe_image_url: '',
  bump_image_url: '',
  background_image_url: '',
  background_color: '#020617',
  show_atmosphere: true,
  atmosphere_color: '#38bdf8',
  atmosphere_altitude: 0.2,
  show_graticules: false,
  auto_rotate: true,
  auto_rotate_speed: 0.5,
  _js_calls: [
    { id: 1, method: 'addArcs', args: [], kwargs: { name: 'flights', data: arcs, color: ['#38bdf8', '#f43f5e'] } },
    { id: 2, method: 'addRings', args: [], kwargs: { name: 'hubs', data: rings } },
    { id: 3, method: 'addLayerControl', args: [], kwargs: { position: 'top-right' } },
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
const renderer = new GlobeGLRenderer(model, app);
renderer.initialize();
