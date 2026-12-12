/**
 * RustGIS widget entry point for anywidget.
 */

import { RustGISRenderer } from './RustGISRenderer';
import type { AnyModel } from '@anywidget/types';
import type { MapWidgetModel } from '../types/anywidget';

declare global {
  interface HTMLElement {
    _rustgisRenderer?: RustGISRenderer;
  }
}

function render({ model, el }: { model: AnyModel; el: HTMLElement }): () => void {
  if (el._rustgisRenderer) {
    el._rustgisRenderer.destroy();
    delete el._rustgisRenderer;
  }

  const renderer = new RustGISRenderer(model as unknown as MapWidgetModel, el);
  el._rustgisRenderer = renderer;

  renderer.initialize().catch((error) => {
    console.error('Failed to initialize RustGIS map:', error);
    renderer.destroy();
    if (el._rustgisRenderer === renderer) {
      delete el._rustgisRenderer;
    }
  });

  return () => {
    if (el._rustgisRenderer) {
      el._rustgisRenderer.destroy();
      delete el._rustgisRenderer;
    }
  };
}

export default { render };
