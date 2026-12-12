import * as maplibregl from 'maplibre-gl';
import { createSelectionControl, pointInPolygon } from '../../src/core/selectionControl';

const container = document.getElementById('map') as HTMLElement;
const countEl = document.getElementById('selection-count');

const map = new maplibregl.Map({
  container,
  style: 'https://basemaps.cartocdn.com/gl/positron-gl-style/style.json',
  center: [-122.41, 37.785],
  zoom: 12,
});

const stations: GeoJSON.FeatureCollection = {
  type: 'FeatureCollection',
  features: Array.from({ length: 120 }, (_, i) => ({
    type: 'Feature',
    id: i + 1,
    geometry: {
      type: 'Point',
      coordinates: [
        -122.46 + ((i * 37) % 100) * 0.001,
        37.74 + ((i * 53) % 100) * 0.0008,
      ],
    },
    properties: { station_id: `ST-${i + 1}`, value: (i * 13) % 100 },
  })),
};

map.on('load', () => {
  map.addSource('stations', { type: 'geojson', data: stations });
  map.addLayer({
    id: 'stations-layer',
    type: 'circle',
    source: 'stations',
    paint: {
      'circle-color': '#2563eb',
      'circle-radius': 6,
      'circle-stroke-width': 1.5,
      'circle-stroke-color': '#ffffff',
    },
  });

  const sel = createSelectionControl({
    container,
    position: 'top-left',
    onSelect: (geometry) => {
      const [minX, minY, maxX, maxY] = geometry.bbox;
      const hits = map.queryRenderedFeatures([[minX, minY], [maxX, maxY]], {
        layers: ['stations-layer'],
      });
      const matched = hits.filter((f) => {
        if (geometry.mode !== 'lasso' || f.geometry.type !== 'Point') return true;
        const p = map.project(f.geometry.coordinates as [number, number]);
        return pointInPolygon(p.x, p.y, geometry.polygon);
      });
      if (countEl) {
        countEl.textContent = `Selected: ${matched.length} stations (${geometry.mode})`;
      }
    },
    onClear: () => {
      if (countEl) countEl.textContent = 'Selected: 0 stations';
    },
  });
  container.appendChild(sel.element);
});
