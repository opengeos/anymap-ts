import * as maplibregl from 'maplibre-gl';
import { createIndoorControl } from '../../src/core/indoorControl';
import { createSunControl } from '../../src/core/sunControl';
import { createGaussianSplatLayer } from '../../src/maplibre/gaussianSplatLayer';

/** Generate a compact synthetic 32-byte-per-splat .splat Blob URL for offline demo rendering. */
function buildDemoSplatBlobUrl(count = 96): string {
  const buf = new ArrayBuffer(count * 32);
  const f32 = new Float32Array(buf);
  const u8 = new Uint8Array(buf);
  for (let i = 0; i < count; i++) {
    const angle = (i / count) * Math.PI * 6;
    const radius = 12 + (i % 8) * 3;
    const height = 10 + (i / count) * 45;
    const baseF = i * 8;
    const baseB = i * 32;
    f32[baseF] = Math.cos(angle) * radius;
    f32[baseF + 1] = Math.sin(angle) * radius;
    f32[baseF + 2] = height;
    f32[baseF + 3] = 2.8;
    f32[baseF + 4] = 1.2;
    f32[baseF + 5] = 1.6;
    u8[baseB + 24] = Math.round(56 + (i / count) * 180);
    u8[baseB + 25] = Math.round(189 - (i / count) * 60);
    u8[baseB + 26] = 248;
    u8[baseB + 27] = 220;
    u8[baseB + 28] = 255;
    u8[baseB + 29] = 128;
    u8[baseB + 30] = 128;
    u8[baseB + 31] = 128;
  }
  return URL.createObjectURL(new Blob([buf], { type: 'application/octet-stream' }));
}

const container = document.getElementById('map') as HTMLElement;

const map = new maplibregl.Map({
  container,
  style: 'https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json',
  center: [-122.405, 37.788],
  zoom: 15.5,
  pitch: 55,
  bearing: -20,
});

map.addControl(new maplibregl.NavigationControl(), 'top-right');

const indoorRooms: GeoJSON.FeatureCollection = {
  type: 'FeatureCollection',
  features: [
    {
      type: 'Feature',
      geometry: {
        type: 'Polygon',
        coordinates: [[[-122.408, 37.787], [-122.404, 37.787], [-122.404, 37.790], [-122.408, 37.790], [-122.408, 37.787]]],
      },
      properties: { level: 1, room: 'Main Lobby', height: 18, color: '#38bdf8' },
    },
    {
      type: 'Feature',
      geometry: {
        type: 'Polygon',
        coordinates: [[[-122.4075, 37.7875], [-122.4045, 37.7875], [-122.4045, 37.7895], [-122.4075, 37.7895], [-122.4075, 37.7875]]],
      },
      properties: { level: 2, room: 'GIS Lab', height: 32, color: '#a855f7' },
    },
    {
      type: 'Feature',
      geometry: {
        type: 'Polygon',
        coordinates: [[[-122.407, 37.788], [-122.405, 37.788], [-122.405, 37.7892], [-122.407, 37.7892], [-122.407, 37.788]]],
      },
      properties: { level: 3, room: 'Sky Observatory', height: 48, color: '#f59e0b' },
    },
  ],
};

map.on('load', () => {
  map.addSource('indoor-building', { type: 'geojson', data: indoorRooms });
  map.addLayer({
    id: 'indoor-rooms',
    type: 'fill-extrusion',
    source: 'indoor-building',
    paint: {
      'fill-extrusion-color': ['get', 'color'],
      'fill-extrusion-height': ['get', 'height'],
      'fill-extrusion-opacity': 0.85,
    },
  });

  const indoor = createIndoorControl({
    floors: [3, 2, 1],
    activeFloor: 1,
    title: 'Floor',
    position: 'top-right',
    onFloorChange: (floor) => {
      map.setFilter('indoor-rooms', ['==', ['get', 'level'], floor]);
    },
  });
  container.appendChild(indoor.element);
  map.setFilter('indoor-rooms', ['==', ['get', 'level'], 1]);

  const sun = createSunControl({
    lat: 37.788,
    lng: -122.405,
    initialHour: 15.0,
    position: 'top-left',
    onSunChange: ({ azimuth, altitude }) => {
      const polar = Math.max(0, Math.min(90, 90 - altitude));
      map.setLight({
        anchor: 'map',
        position: [1.5, azimuth, polar],
        intensity: Math.max(0.2, Math.min(1, 0.25 + (altitude / 90) * 0.75)),
      });
    },
  });
  container.appendChild(sun.element);

  const splatUrl = buildDemoSplatBlobUrl(96);
  void createGaussianSplatLayer({
    id: 'demo-gaussian-splat',
    url: splatUrl,
    lng: -122.406,
    lat: 37.7885,
    altitude: 0,
    scale: 1.0,
    pointSize: 16,
    opacity: 0.9,
    format: 'splat',
  }).then((layer) => {
    map.addLayer(layer);
  });
});
