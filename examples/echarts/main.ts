import { render } from '../../src/echarts';
import type { MapWidgetModel } from '../../src/types/anywidget';

const sampleGeoJson = {
  type: 'FeatureCollection',
  features: [
    {
      type: 'Feature',
      properties: { name: 'North America', score: 86 },
      geometry: {
        type: 'Polygon',
        coordinates: [
          [
            [-130, 20],
            [-60, 20],
            [-60, 58],
            [-130, 58],
            [-130, 20],
          ],
        ],
      },
    },
    {
      type: 'Feature',
      properties: { name: 'Europe', score: 92 },
      geometry: {
        type: 'Polygon',
        coordinates: [
          [
            [-10, 36],
            [35, 36],
            [35, 62],
            [-10, 62],
            [-10, 36],
          ],
        ],
      },
    },
    {
      type: 'Feature',
      properties: { name: 'East Asia', score: 78 },
      geometry: {
        type: 'Polygon',
        coordinates: [
          [
            [95, 18],
            [145, 18],
            [145, 50],
            [95, 50],
            [95, 18],
          ],
        ],
      },
    },
  ],
};

const state: Record<string, unknown> = {
  center: [10, 35],
  zoom: 1.15,
  width: '100%',
  height: '100%',
  theme: 'dark',
  renderer: 'canvas',
  roam: true,
  title_text: 'Apache ECharts Thematic Flow Map',
  subtitle_text: 'Choropleth + Animated Flow Lines + Pulsing Hubs',
  _js_calls: [
    {
      id: 1,
      method: 'addChoropleth',
      args: [],
      kwargs: {
        name: 'Regional Index',
        mapName: 'demo_regions',
        geoJson: sampleGeoJson,
        valueColumn: 'score',
        cmap: 'teal',
        visualMapTitle: 'Index',
      },
    },
    {
      id: 2,
      method: 'addFlowLines',
      args: [],
      kwargs: {
        name: 'Data Corridors',
        color: '#38bdf8',
        effectColor: '#fef08a',
        data: [
          { from: [-74.01, 40.71], to: [-0.13, 51.51], fromName: 'NYC', toName: 'London' },
          { from: [-0.13, 51.51], to: [139.65, 35.68], fromName: 'London', toName: 'Tokyo' },
        ],
      },
    },
    {
      id: 3,
      method: 'addEffectScatter',
      args: [],
      kwargs: {
        name: 'Primary Hubs',
        color: '#f472b6',
        data: [
          { name: 'New York', lng: -74.01, lat: 40.71, value: 94 },
          { name: 'London', lng: -0.13, lat: 51.51, value: 89 },
          { name: 'Tokyo', lng: 139.65, lat: 35.68, value: 91 },
        ],
      },
    },
    {
      id: 4,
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
