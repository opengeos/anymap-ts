/**
 * Standalone DeckGL map widget entry point.
 *
 * Uses @deck.gl/core directly with native TileLayer basemaps, GPU layers,
 * 3D views, lighting, picking tooltips, and UI controls (zero MapLibre dependency).
 */

import './styles.css';
import { DeckGLRenderer } from './DeckGLRenderer';
import type { RenderContext } from '../types/anywidget';

export { DeckGLRenderer } from './DeckGLRenderer';
export {
  createDeckLayer,
  createBasemapTileLayer,
  makeAccessor,
  expandTileUrls,
  parseColorToRgba,
  resolveCoordinateSystem,
  SUPPORTED_DECK_LAYER_TYPES,
} from './DeckGLLayerFactory';
export { DeckGLUI, computeScaleBar, formatTooltipHtml } from './DeckGLUI';

declare global {
  interface HTMLElement {
    _deckRenderer?: DeckGLRenderer;
  }
}

function render({ model, el }: RenderContext): () => void {
  if (el._deckRenderer) {
    el._deckRenderer.destroy();
    delete el._deckRenderer;
  }

  const renderer = new DeckGLRenderer(model, el);
  el._deckRenderer = renderer;

  renderer.initialize().catch((error) => {
    console.error('Failed to initialize DeckGL map:', error);
  });

  return () => {
    if (el._deckRenderer) {
      el._deckRenderer.destroy();
      delete el._deckRenderer;
    }
  };
}

export default { render };
