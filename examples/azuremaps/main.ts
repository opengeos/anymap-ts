import { render } from '../../src/azuremaps';
import type { MapWidgetModel } from '../../src/types/anywidget';

const state: Record<string, unknown> = {
  center: [-122.3321, 47.6062],
  zoom: 11,
  width: '100%',
  height: '100%',
  style: 'road',
  map_style: 'road',
  pitch: 35,
  bearing: -15,
  subscription_key: '',
  sdk_version: '3',
  language: 'en-US',
  view: 'Auto',
  _js_calls: [
    {
      id: 1,
      method: 'addTileLayer',
      args: [],
      kwargs: {
        name: 'OpenStreetMap',
        url: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
        opacity: 1.0,
      },
    },
    {
      id: 2,
      method: 'addGeoJSON',
      args: [],
      kwargs: {
        name: 'Seattle Landmarks',
        fillColor: '#0078d4',
        fillOpacity: 0.3,
        strokeColor: '#005a9e',
        circleColor: '#ef4444',
        circleRadius: 8,
        data: {
          type: 'FeatureCollection',
          features: [
            {
              type: 'Feature',
              properties: { name: 'Space Needle', category: 'Landmark' },
              geometry: { type: 'Point', coordinates: [-122.3493, 47.6205] },
            },
            {
              type: 'Feature',
              properties: { name: 'Pike Place Market', category: 'Market' },
              geometry: { type: 'Point', coordinates: [-122.3422, 47.6097] },
            },
          ],
        },
      },
    },
    {
      id: 3,
      method: 'addMarker',
      args: [],
      kwargs: {
        id: 'hq',
        lng: -122.3321,
        lat: 47.6062,
        title: 'Seattle Downtown',
        popup: 'Azure Maps Web SDK v3',
        color: '#0078d4',
      },
    },
    {
      id: 4,
      method: 'addControl',
      args: [],
      kwargs: { type: 'zoom', position: 'top-left' },
    },
    {
      id: 5,
      method: 'addControl',
      args: [],
      kwargs: { type: 'compass', position: 'top-left' },
    },
    {
      id: 6,
      method: 'addControl',
      args: [],
      kwargs: { type: 'pitch', position: 'top-left' },
    },
    {
      id: 7,
      method: 'addLayerControl',
      args: [],
      kwargs: { position: 'top-right' },
    },
  ],
  _js_events: [],
};

const listeners = new Map<string, Set<() => void>>();
const model: MapWidgetModel = {
  get: <T>(key: string): T => state[key] as T,
  set: (key: string, value: unknown) => {
    state[key] = value;
    listeners.get(`change:${key}`)?.forEach((cb) => cb());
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
};

const container = document.getElementById('app');
if (container) {
  render({ model, el: container });
}
