/**
 * D3-Geo widget entry point for anywidget.
 */

import './d3geo.css';
import { D3GeoRenderer } from './D3GeoRenderer';
import type { AnyModel } from '@anywidget/types';
import type { MapWidgetModel } from '../types/anywidget';

declare global {
  interface HTMLElement {
    _d3geoRenderer?: D3GeoRenderer;
  }
}

function render({ model, el }: { model: AnyModel; el: HTMLElement }): () => void {
  if (el._d3geoRenderer) {
    el._d3geoRenderer.destroy();
    delete el._d3geoRenderer;
  }

  const renderer = new D3GeoRenderer(model as unknown as MapWidgetModel, el);
  el._d3geoRenderer = renderer;

  renderer.initialize().catch((error) => {
    console.error('Failed to initialize D3-Geo map:', error);
    renderer.destroy();
    if (el._d3geoRenderer === renderer) {
      delete el._d3geoRenderer;
    }
  });

  return () => {
    if (el._d3geoRenderer) {
      el._d3geoRenderer.destroy();
      delete el._d3geoRenderer;
    }
  };
}

export default { render };
