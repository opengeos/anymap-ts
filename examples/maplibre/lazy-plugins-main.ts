import * as maplibregl from 'maplibre-gl';
import {
  getLoadedPlugins,
  loadDeckLayers,
  loadPMTiles,
  loadTurfRouteHelpers,
} from '../../src/gl/lazyPlugins';

const map = new maplibregl.Map({
  container: 'map',
  style: 'https://basemaps.cartocdn.com/gl/positron-gl-style/style.json',
  center: [-122.4194, 37.7749],
  zoom: 11,
});

map.addControl(new maplibregl.NavigationControl(), 'top-right');

const statusEl = document.getElementById('plugin-status');

function refreshStatus(extra?: string): void {
  if (!statusEl) return;
  const loaded = getLoadedPlugins();
  const base = loaded.length ? `Loaded plugins: ${loaded.join(', ')}` : 'Loaded plugins: none';
  statusEl.textContent = extra ? `${base} (${extra})` : base;
}

document.getElementById('btn-turf')?.addEventListener('click', async () => {
  try {
    const { lineString, length } = await loadTurfRouteHelpers();
    const route = lineString([
      [-122.48, 37.76],
      [-122.42, 37.78],
      [-122.39, 37.80],
    ]);
    const km = length(route, { units: 'kilometers' }).toFixed(2);
    refreshStatus(`route length ${km} km`);
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    refreshStatus(`Turf load failed: ${msg}`);
  }
});

document.getElementById('btn-pmtiles')?.addEventListener('click', async () => {
  try {
    const { PMTiles } = await loadPMTiles();
    refreshStatus(`PMTiles ready: ${typeof PMTiles}`);
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    refreshStatus(`PMTiles load failed: ${msg}`);
  }
});

document.getElementById('btn-deck')?.addEventListener('click', async () => {
  try {
    const { ScatterplotLayer } = await loadDeckLayers();
    refreshStatus(`ScatterplotLayer ready: ${typeof ScatterplotLayer}`);
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    refreshStatus(`Deck.gl load failed: ${msg}`);
  }
});

refreshStatus();
