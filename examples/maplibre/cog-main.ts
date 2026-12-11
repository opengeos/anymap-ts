import * as maplibregl from 'maplibre-gl';
import { MapLibreOverlay } from '@deck.gl/maplibre';
import { COGLayer, type COGSource } from '@developmentseed/deck.gl-geotiff';
import { LayerControl } from 'maplibre-gl-layer-control';
import 'maplibre-gl-layer-control/style.css';
import { COGLayerAdapter } from '../../src/maplibre/adapters/COGLayerAdapter';
import { cogDecoderPool } from '../../src/core/cogDecoderPool';

// NLCD 2024 Land Cover COG (Continental US)
const COG_URL = 'https://s3.us-east-1.amazonaws.com/ds-deck.gl-raster-public/cog/Annual_NLCD_LndCov_2024_CU_C1V1.tif';

// US bounds
const US_BOUNDS: [[number, number], [number, number]] = [[-125, 24], [-66, 50]];

// Create map centered on Continental US
const map = new maplibregl.Map({
  container: 'map',
  style: 'https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json',
  center: [-98.5, 39.8],
  zoom: 4,
});

map.addControl(new maplibregl.NavigationControl(), 'top-right');
map.addControl(new maplibregl.ScaleControl({ unit: 'metric' }), 'bottom-right');

// Create deck.gl overlay
const deckOverlay = new MapLibreOverlay({ layers: [] });
let cogLayer: COGLayer | null = null;
let cogLayerVisible = true;
let currentOpacity = 0.8;
const deckLayers = new Map<string, unknown>();
const cogAdapter = new COGLayerAdapter(map, deckOverlay, deckLayers);

map.on('load', () => {
  map.addControl(deckOverlay as unknown as maplibregl.IControl);

  // Add layer control
  const layerControl = new LayerControl({
    collapsed: true,
    customLayerAdapters: [cogAdapter],
  });
  map.addControl(layerControl as unknown as maplibregl.IControl, 'top-left');

  // Auto-load on startup
  setTimeout(loadNLCD, 500);
});

function showStatus(message: string, type: 'loading' | 'success' | 'error'): void {
  const status = document.getElementById('status');
  if (status) {
    status.textContent = message;
    status.className = `status-message status-${type}`;
    status.style.display = 'block';
  }
}

function hideStatus(): void {
  const status = document.getElementById('status');
  if (status) {
    status.style.display = 'none';
  }
}

async function loadNLCD(): Promise<void> {
  const btn = document.getElementById('btn-load');
  if (btn) {
    btn.classList.add('loading');
    btn.textContent = 'Loading...';
  }
  showStatus('Loading COG tiles...', 'loading');

  try {
    if (cogLayer) {
      const currentState = cogAdapter.getLayerState(cogLayer.id);
      if (currentState) {
        cogLayerVisible = currentState.visible;
      }
      deckLayers.delete(cogLayer.id);
      cogAdapter.notifyLayerRemoved(cogLayer.id);
    }

    // Create a COGLayer with custom geoKeysParser
    cogLayer = new COGLayer({
      id: 'cog-nlcd',
      source: COG_URL,
      pool: cogDecoderPool(),
      opacity: currentOpacity,
      visible: cogLayerVisible,
      onSourceLoad: (source: COGSource) => {
        const { west, south, east, north } = source.geographicBounds;
        map.fitBounds([[west, south], [east, north]], { padding: 50, duration: 1500 });
        showStatus('COG layer loaded successfully!', 'success');
        setTimeout(hideStatus, 3000);
      },
    });

    deckLayers.set(cogLayer.id, cogLayer);
    deckOverlay.setProps({ layers: Array.from(deckLayers.values()) });
    cogAdapter.notifyLayerAdded(cogLayer.id);
    if (!cogLayerVisible) {
      cogAdapter.setVisibility(cogLayer.id, false);
      cogLayer = deckLayers.get(cogLayer.id) as COGLayer;
    }

    if (btn) {
      btn.textContent = 'Reload NLCD 2024';
    }
  } catch (error) {
    const errorMessage = error instanceof Error ? error.message : 'Unknown error';
    showStatus(`Error: ${errorMessage}`, 'error');
    console.error('COG load error:', error);
    if (btn) {
      btn.textContent = 'Load NLCD 2024 Land Cover';
    }
  }

  if (btn) {
    btn.classList.remove('loading');
  }
}

function updateOpacity(): void {
  const opacityInput = document.getElementById('opacity') as HTMLInputElement;
  const opacityValue = document.getElementById('opacityValue');

  if (opacityInput && opacityValue) {
    currentOpacity = parseInt(opacityInput.value) / 100;
    opacityValue.textContent = `${Math.round(currentOpacity * 100)}%`;

    if (cogLayer) {
      cogAdapter.setOpacity(cogLayer.id, currentOpacity);
      cogLayer = deckLayers.get(cogLayer.id) as COGLayer;
    }
  }
}

function fitToBounds(): void {
  map.fitBounds(US_BOUNDS, { padding: 50, duration: 2000 });
}

function toggleLayer(): void {
  if (cogLayer) {
    const currentState = cogAdapter.getLayerState(cogLayer.id);
    cogLayerVisible = !(currentState?.visible ?? cogLayerVisible);
    cogAdapter.setVisibility(cogLayer.id, cogLayerVisible);
    cogLayer = deckLayers.get(cogLayer.id) as COGLayer;
  }
}

// Bind event listeners
document.getElementById('btn-load')?.addEventListener('click', loadNLCD);
document.getElementById('opacity')?.addEventListener('input', updateOpacity);
document.getElementById('btn-fit')?.addEventListener('click', fitToBounds);
document.getElementById('btn-toggle')?.addEventListener('click', toggleLayer);
