import type { AnyModel } from '@anywidget/types';
import kepler from '../../src/keplergl';

interface DataPoint {
  id: number;
  latitude: number;
  longitude: number;
  value: number;
  category: string;
}

// Generate sample data (matching notebook example)
function generateData(count = 100): DataPoint[] {
  const categories = ['A', 'B', 'C'];
  return Array.from({ length: count }, (_, i) => ({
    id: i,
    latitude: 37.8 + (Math.random() - 0.5) * 0.4,
    longitude: -122.4 + (Math.random() - 0.5) * 0.4,
    value: Math.floor(Math.random() * 100) + 1,
    category: categories[Math.floor(Math.random() * 3)],
  }));
}

// GeoJSON polygon (matching notebook example)
const polygonData: GeoJSON.Feature<GeoJSON.Polygon> = {
  type: 'Feature',
  geometry: {
    type: 'Polygon',
    coordinates: [
      [
        [-122.5, 37.7],
        [-122.3, 37.7],
        [-122.3, 37.9],
        [-122.5, 37.9],
        [-122.5, 37.7],
      ],
    ],
  },
  properties: { name: 'Area' },
};

const state: Record<string, unknown> = {
  height: 'calc(100vh - 48px)',
  center: [-122.4, 37.8],
  zoom: 10,
  datasets: {
    sample_points: { data: generateData() },
    polygon: { data: { type: 'geojson', data: polygonData } },
  },
};

const model = {
  get: (key: string) => state[key],
  on() {},
  off() {},
} as AnyModel;

const dispose = kepler.render({ model, el: document.querySelector('main')! });
if (import.meta.hot) import.meta.hot.dispose(dispose);
