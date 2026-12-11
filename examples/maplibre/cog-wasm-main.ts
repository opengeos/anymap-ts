import * as maplibregl from 'maplibre-gl';
import { LayerControl } from 'maplibre-gl-layer-control';
import 'maplibre-gl-layer-control/style.css';
import { CogWasmLayerManager } from '../../src/maplibre/cogTilerWasm';

const LAYER_ID = 'cog-wasm-dem';
const DEFAULT_COG_URL = 'https://data.source.coop/giswqs/opengeos/dem.tif';

const map = new maplibregl.Map({
  container: 'map',
  style: 'https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json',
  center: [-120.5, 44.0],
  zoom: 5,
});

map.addControl(new maplibregl.NavigationControl(), 'top-right');
map.addControl(new maplibregl.ScaleControl(), 'bottom-right');

const cogManager = new CogWasmLayerManager(map);
let currentBounds: [number, number, number, number] | null = null;
let layerVisible = true;

const layerControl = new LayerControl({
  collapsed: true,
  panelWidth: 260,
});
map.addControl(layerControl as unknown as maplibregl.IControl, 'top-right');

const statusEl = document.getElementById('status') as HTMLDivElement;
const pointEl = document.getElementById('point-readout') as HTMLDivElement;
const urlInput = document.getElementById('cog-url') as HTMLInputElement;
const fileInput = document.getElementById('cog-file') as HTMLInputElement;
const colormapSelect = document.getElementById('colormap') as HTMLSelectElement;
const vminInput = document.getElementById('vmin') as HTMLInputElement;
const vmaxInput = document.getElementById('vmax') as HTMLInputElement;
const stretchSelect = document.getElementById('stretch') as HTMLSelectElement;
const gammaInput = document.getElementById('gamma') as HTMLInputElement;
const reversedCheckbox = document.getElementById('reversed') as HTMLInputElement;
const opacitySlider = document.getElementById('opacity') as HTMLInputElement;
const opacityValue = document.getElementById('opacityValue') as HTMLSpanElement;

function showStatus(message: string, type: 'loading' | 'success' | 'error'): void {
  statusEl.textContent = message;
  statusEl.className = `status-message ${type}`;
  statusEl.style.display = 'block';
}

function readRenderParams() {
  const vmin = Number(vminInput.value);
  const vmax = Number(vmaxInput.value);
  const gamma = Number(gammaInput.value);
  const opacity = Number(opacitySlider.value) / 100;
  return {
    colormap: colormapSelect.value,
    vmin: Number.isFinite(vmin) ? vmin : 0,
    vmax: Number.isFinite(vmax) && vmax > vmin ? vmax : (Number.isFinite(vmin) ? vmin + 1 : 1600),
    stretch: stretchSelect.value as 'linear' | 'sqrt' | 'log',
    gamma: Number.isFinite(gamma) && gamma > 0 ? gamma : 1,
    reversed: reversedCheckbox.checked,
    opacity,
  };
}

async function loadCog(source: string | Uint8Array): Promise<void> {
  showStatus('Loading cog-tiler-wasm and opening COG...', 'loading');
  try {
    const params = readRenderParams();
    const result = await cogManager.addLayer({
      id: LAYER_ID,
      source,
      ...params,
      visible: layerVisible,
      fitBounds: true,
    });
    if (result.bounds.length === 4) {
      currentBounds = result.bounds as [number, number, number, number];
    }
    showStatus(`Loaded (${result.crsLabel})`, 'success');
  } catch (error) {
    console.error('Failed to load WASM COG:', error);
    showStatus(`Error: ${error instanceof Error ? error.message : String(error)}`, 'error');
  }
}

function applyStyleUpdate(): void {
  if (!cogManager.hasLayer(LAYER_ID)) return;
  const params = readRenderParams();
  cogManager.updateLayer({
    id: LAYER_ID,
    ...params,
  });
  showStatus(`Updated style (${params.colormap}, ${params.vmin}..${params.vmax})`, 'success');
}

document.getElementById('btn-load')?.addEventListener('click', () => {
  const url = urlInput.value.trim() || DEFAULT_COG_URL;
  void loadCog(url);
});

fileInput.addEventListener('change', async () => {
  const file = fileInput.files?.[0];
  if (!file) return;
  const bytes = new Uint8Array(await file.arrayBuffer());
  void loadCog(bytes);
});

document.getElementById('btn-apply')?.addEventListener('click', applyStyleUpdate);
colormapSelect.addEventListener('change', applyStyleUpdate);
stretchSelect.addEventListener('change', applyStyleUpdate);
reversedCheckbox.addEventListener('change', applyStyleUpdate);

opacitySlider.addEventListener('input', () => {
  opacityValue.textContent = `${opacitySlider.value}%`;
  if (cogManager.hasLayer(LAYER_ID)) {
    cogManager.updateLayer({
      id: LAYER_ID,
      opacity: Number(opacitySlider.value) / 100,
    });
  }
});

document.getElementById('btn-fit')?.addEventListener('click', () => {
  if (currentBounds) {
    map.fitBounds(
      [
        [currentBounds[0], currentBounds[1]],
        [currentBounds[2], currentBounds[3]],
      ],
      { padding: 40, duration: 800 },
    );
  }
});

document.getElementById('btn-toggle')?.addEventListener('click', () => {
  if (!map.getLayer(LAYER_ID)) return;
  layerVisible = !layerVisible;
  map.setLayoutProperty(LAYER_ID, 'visibility', layerVisible ? 'visible' : 'none');
});

map.on('click', async (e) => {
  if (!cogManager.hasLayer(LAYER_ID)) return;
  const { lng, lat } = e.lngLat;
  try {
    const sample = await cogManager.queryPoint(LAYER_ID, lng, lat);
    if (!sample || sample.outside) {
      pointEl.textContent = `(${lat.toFixed(4)}, ${lng.toFixed(4)}): outside raster bounds`;
    } else {
      const formatted = sample.values
        .map((v, i) => `${sample.band_names[i] ?? `b${i + 1}`}: ${Number.isFinite(v) ? v.toFixed(2) : 'nodata'}`)
        .join(', ');
      pointEl.textContent = `(${lat.toFixed(4)}, ${lng.toFixed(4)}) -> ${formatted}`;
    }
  } catch (err) {
    pointEl.textContent = `Point query failed: ${err instanceof Error ? err.message : String(err)}`;
  }
});

map.on('load', () => {
  void loadCog(DEFAULT_COG_URL);
});
