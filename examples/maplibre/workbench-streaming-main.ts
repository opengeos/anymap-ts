import * as maplibregl from 'maplibre-gl';
import { executeDuckDBSpatialSql } from '../../src/core/duckdbGeoParquet';
import { StreamLayerInstance } from '../../src/core/streamLayer';
import {
  createAttributeTableControl,
  createSqlConsoleControl,
  normalizeTableRows,
} from '../../src/core/workbenchControl';
import { createZarrScrubberControl } from '../../src/core/zarrScrubberControl';

const mapContainer = document.getElementById('map') as HTMLElement;

const map = new maplibregl.Map({
  container: mapContainer,
  style: 'https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json',
  center: [-122.41, 37.785],
  zoom: 12,
});

map.addControl(new maplibregl.NavigationControl(), 'top-right');

const vehicles = [
  { vehicle_id: 'BUS-101', route: 'Market St', lng: -122.435, lat: 37.775, speed_kmh: 34 },
  { vehicle_id: 'BUS-204', route: 'Van Ness', lng: -122.421, lat: 37.782, speed_kmh: 28 },
  { vehicle_id: 'TRAM-07', route: 'Embarcadero', lng: -122.398, lat: 37.794, speed_kmh: 22 },
  { vehicle_id: 'FERRY-3', route: 'Bay Crossing', lng: -122.385, lat: 37.799, speed_kmh: 41 },
];

map.on('load', () => {
  map.addSource('live-vehicles', {
    type: 'geojson',
    data: { type: 'FeatureCollection', features: [] },
  });
  map.addSource('live-trails', {
    type: 'geojson',
    data: { type: 'FeatureCollection', features: [] },
  });
  map.addLayer({
    id: 'live-trails-layer',
    type: 'line',
    source: 'live-trails',
    paint: { 'line-color': '#38bdf8', 'line-width': 2.5, 'line-opacity': 0.7 },
  });
  map.addLayer({
    id: 'live-vehicles-layer',
    type: 'circle',
    source: 'live-vehicles',
    paint: {
      'circle-color': '#22d3ee',
      'circle-radius': 7,
      'circle-stroke-width': 2,
      'circle-stroke-color': '#0f172a',
    },
  });

  const attrTable = createAttributeTableControl({
    title: 'Live Fleet Telemetry',
    rows: normalizeTableRows(vehicles),
    onRowClick: (row) => {
      if (row._center) {
        map.flyTo({ center: row._center, zoom: 13.5, duration: 500 });
      }
    },
  });
  mapContainer.appendChild(attrTable.element);

  const sqlConsole = createSqlConsoleControl({
    title: 'DuckDB Spatial SQL',
    collapsed: true,
    onExecute: executeDuckDBSpatialSql,
    presets: [
      {
        label: 'SF Landmarks',
        sql: "SELECT 'Ferry Building' AS name, -122.3934 AS lng, 37.7955 AS lat UNION ALL SELECT 'Coit Tower', -122.4058, 37.8024",
      },
    ],
    onResultLayer: (fc) => {
      const src = map.getSource('sql-res') as maplibregl.GeoJSONSource | undefined;
      if (src) {
        src.setData(fc);
      } else {
        map.addSource('sql-res', { type: 'geojson', data: fc });
        map.addLayer({
          id: 'sql-res-layer',
          type: 'circle',
          source: 'sql-res',
          paint: { 'circle-color': '#f59e0b', 'circle-radius': 8 },
        });
      }
    },
  });
  mapContainer.appendChild(sqlConsole.element);

  const scrubber = createZarrScrubberControl({
    layerId: 'demo-zarr',
    title: '4D Zarr Slice',
    position: 'top-right',
    dimensions: [
      { name: 'time', values: ['2025-01', '2025-04', '2025-07', '2025-10'] },
      { name: 'depth_m', values: [0, 50, 200, 1000] },
    ],
    onSelectorChange: () => {
      // Hooked to updateZarrLayer in real Zarr maps
    },
  });
  mapContainer.appendChild(scrubber.element);

  const stream = new StreamLayerInstance({
    id: 'live-vehicles',
    idField: 'vehicle_id',
    trailLength: 20,
    maxFeatures: 100,
    onUpdate: (fc, trails) => {
      (map.getSource('live-vehicles') as maplibregl.GeoJSONSource | undefined)?.setData(fc);
      (map.getSource('live-trails') as maplibregl.GeoJSONSource | undefined)?.setData(trails);
      attrTable.setRows?.(normalizeTableRows(fc));
    },
  });

  stream.push(vehicles);
  let tick = 0;
  setInterval(() => {
    tick += 1;
    for (let i = 0; i < vehicles.length; i++) {
      const angle = tick * 0.25 + i * 1.4;
      vehicles[i].lng += Math.cos(angle) * 0.0012;
      vehicles[i].lat += Math.sin(angle) * 0.0009;
      vehicles[i].speed_kmh = Math.round(20 + 25 * Math.abs(Math.sin(angle)));
    }
    stream.push(vehicles);
  }, 800);
});
