/**
 * GeoLibre widget entry point for anywidget.
 */

import { GeoLibreRenderer } from './GeoLibreRenderer';
import type { AnyModel } from '@anywidget/types';
import type { MapWidgetModel } from '../types/anywidget';

declare global {
  interface HTMLElement {
    _geolibreRenderer?: GeoLibreRenderer;
  }
}

function render({ model, el }: { model: AnyModel; el: HTMLElement }): () => void {
  if (el._geolibreRenderer) {
    el._geolibreRenderer.destroy();
    delete el._geolibreRenderer;
  }

  const renderer = new GeoLibreRenderer(model as unknown as MapWidgetModel, el);
  el._geolibreRenderer = renderer;

  renderer.initialize().catch((error) => {
    console.error('Failed to initialize GeoLibre map:', error);
    renderer.destroy();
    if (el._geolibreRenderer === renderer) {
      delete el._geolibreRenderer;
    }
  });

  return () => {
    if (el._geolibreRenderer) {
      el._geolibreRenderer.destroy();
      delete el._geolibreRenderer;
    }
  };
}

export default { render };
