import * as maplibregl from 'maplibre-gl';
import { MapLibreOverlay } from '@deck.gl/maplibre';
import { LayerControl } from 'maplibre-gl-layer-control';
import 'maplibre-gl-layer-control/style.css';
import { DeckLayerAdapter } from '../../src/maplibre/adapters/DeckLayerAdapter';
import { unpackGeoArrow } from '../../src/core/geoarrow';
import { createGeoArrowDeckLayer } from '../../src/core/geoarrowDeck';

const map = new maplibregl.Map({
  container: 'map',
  style: 'https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json',
  center: [-122.41, 37.785],
  zoom: 12.2,
  pitch: 48,
  bearing: -15,
});

map.addControl(new maplibregl.NavigationControl(), 'top-right');
map.addControl(new maplibregl.ScaleControl({ unit: 'metric' }), 'bottom-right');

const deckOverlay = new MapLibreOverlay({ layers: [] });
const deckLayers = new Map<string, unknown>();
const deckAdapter = new DeckLayerAdapter(map, deckOverlay, deckLayers);
const readoutEl = document.getElementById('pick-readout');

function showPicked(feature: Record<string, unknown> | null): void {
  if (!readoutEl) return;
  if (!feature) {
    readoutEl.textContent = 'Hover any feature to inspect binary columnar properties.';
    return;
  }
  const props = (feature.properties as Record<string, unknown>) || {};
  readoutEl.textContent = `[${String(feature.layerId)}] ${JSON.stringify(props)}`;
}

function updateOverlay(): void {
  deckOverlay.setProps({ layers: Array.from(deckLayers.values()) });
}

function addBinaryDemoLayers(): void {
  // 1. Extruded 3D binary Polygons (3 city blocks around SF downtown)
  const polyPositions = new Float64Array([
    -122.418, 37.786, -122.412, 37.786, -122.412, 37.791, -122.418, 37.791, -122.418, 37.786,
    -122.406, 37.783, -122.400, 37.783, -122.400, 37.788, -122.406, 37.788, -122.406, 37.783,
    -122.402, 37.790, -122.396, 37.790, -122.396, 37.795, -122.402, 37.795, -122.402, 37.790,
  ]);
  const polyStarts = new Uint32Array([0, 5, 10, 15]);
  const polyColors = new Uint8Array([
    ...Array(5).fill([68, 1, 84, 210]).flat(),
    ...Array(5).fill([33, 145, 140, 210]).flat(),
    ...Array(5).fill([253, 231, 37, 210]).flat(),
  ]);
  const polyElevations = new Float32Array([
    ...Array(5).fill(180),
    ...Array(5).fill(340),
    ...Array(5).fill(520),
  ]);
  const polyPayload = unpackGeoArrow(
    {
      geometryType: 'Polygon',
      length: 3,
      vertexCount: 15,
      extruded: true,
      properties: {
        district: ['Civic Center', 'SoMa', 'Financial District'],
        height_m: [180, 340, 520],
      },
    },
    [
      new DataView(polyPositions.buffer),
      new DataView(polyStarts.buffer),
      new DataView(polyColors.buffer),
      new DataView(polyElevations.buffer),
    ],
  );
  deckLayers.set(
    'geoarrow-polygons',
    createGeoArrowDeckLayer('geoarrow-polygons', polyPayload, { opacity: 0.85 }, { onHover: showPicked }),
  );
  deckAdapter.notifyLayerAdded('geoarrow-polygons');

  // 2. Binary LineStrings (2 transit corridors)
  const linePositions = new Float64Array([
    -122.435, 37.775, -122.418, 37.781, -122.394, 37.793,
    -122.422, 37.768, -122.410, 37.782, -122.404, 37.801,
  ]);
  const lineStarts = new Uint32Array([0, 3, 6]);
  const lineColors = new Uint8Array([
    ...Array(3).fill([56, 189, 248, 240]).flat(),
    ...Array(3).fill([251, 146, 60, 240]).flat(),
  ]);
  const lineWidths = new Float32Array([6, 6, 6, 5, 5, 5]);
  const linePayload = unpackGeoArrow(
    {
      geometryType: 'LineString',
      length: 2,
      vertexCount: 6,
      properties: { corridor: ['Market St Spine', 'Van Ness Corridor'] },
    },
    [
      new DataView(linePositions.buffer),
      new DataView(lineStarts.buffer),
      new DataView(lineColors.buffer),
      new DataView(lineWidths.buffer),
    ],
  );
  deckLayers.set(
    'geoarrow-lines',
    createGeoArrowDeckLayer('geoarrow-lines', linePayload, { opacity: 0.95 }, { onHover: showPicked }),
  );
  deckAdapter.notifyLayerAdded('geoarrow-lines');

  // 3. Binary Points (400 synthetic sensor stations)
  const count = 400;
  const ptPositions = new Float64Array(count * 2);
  const ptColors = new Uint8Array(count * 4);
  const ptRadii = new Float32Array(count);
  const labels: string[] = [];
  for (let i = 0; i < count; i++) {
    const angle = (i / count) * Math.PI * 10;
    const r = 0.004 + (i / count) * 0.032;
    ptPositions[i * 2] = -122.41 + Math.cos(angle) * r;
    ptPositions[i * 2 + 1] = 37.785 + Math.sin(angle) * r * 0.8;
    ptColors[i * 4] = 244;
    ptColors[i * 4 + 1] = Math.round(63 + (i / count) * 160);
    ptColors[i * 4 + 2] = 94;
    ptColors[i * 4 + 3] = 225;
    ptRadii[i] = 3 + (i % 6);
    labels.push(`Station #${i + 1}`);
  }
  const ptPayload = unpackGeoArrow(
    {
      geometryType: 'Point',
      length: count,
      properties: { station: labels },
    },
    [new DataView(ptPositions.buffer), new DataView(ptColors.buffer), new DataView(ptRadii.buffer)],
  );
  deckLayers.set(
    'geoarrow-points',
    createGeoArrowDeckLayer('geoarrow-points', ptPayload, { opacity: 0.9 }, { onHover: showPicked }),
  );
  deckAdapter.notifyLayerAdded('geoarrow-points');

  updateOverlay();
}

map.on('load', () => {
  map.addControl(deckOverlay as unknown as maplibregl.IControl);

  const layerControl = new LayerControl({
    collapsed: true,
    customLayerAdapters: [deckAdapter],
    panelWidth: 340,
  });
  map.addControl(layerControl as unknown as maplibregl.IControl, 'top-right');

  addBinaryDemoLayers();
});
