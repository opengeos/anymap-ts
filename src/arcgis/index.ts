/**
 * ArcGIS Maps SDK widget entry point for anywidget.
 */

import './arcgis.css';
import { ArcGISRenderer } from './ArcGISRenderer';
import type { AnyModel } from '@anywidget/types';
import type { MapWidgetModel } from '../types/anywidget';

declare global {
  interface HTMLElement {
    _arcgisRenderer?: ArcGISRenderer;
  }
}

function render({ model, el }: { model: AnyModel; el: HTMLElement }): () => void {
  if (el._arcgisRenderer) {
    el._arcgisRenderer.destroy();
    delete el._arcgisRenderer;
  }

  const renderer = new ArcGISRenderer(model as unknown as MapWidgetModel, el);
  el._arcgisRenderer = renderer;

  renderer.initialize().catch((error) => {
    console.error('Failed to initialize ArcGIS map:', error);
    renderer.destroy();
    if (el._arcgisRenderer === renderer) {
      delete el._arcgisRenderer;
    }
  });

  return () => {
    if (el._arcgisRenderer) {
      el._arcgisRenderer.destroy();
      delete el._arcgisRenderer;
    }
  };
}

export default { render };
