/**
 * Globe.gl widget entry point for anywidget.
 */

import './globegl.css';
import { GlobeGLRenderer } from './GlobeGLRenderer';
import type { AnyModel } from '@anywidget/types';
import type { MapWidgetModel } from '../types/anywidget';

declare global {
  interface HTMLElement {
    _globeglRenderer?: GlobeGLRenderer;
  }
}

function render({ model, el }: { model: AnyModel; el: HTMLElement }): () => void {
  if (el._globeglRenderer) {
    el._globeglRenderer.destroy();
    delete el._globeglRenderer;
  }

  const renderer = new GlobeGLRenderer(model as unknown as MapWidgetModel, el);
  el._globeglRenderer = renderer;

  renderer.initialize().catch((error) => {
    console.error('Failed to initialize Globe.gl map:', error);
    renderer.destroy();
    if (el._globeglRenderer === renderer) {
      delete el._globeglRenderer;
    }
  });

  return () => {
    if (el._globeglRenderer) {
      el._globeglRenderer.destroy();
      delete el._globeglRenderer;
    }
  };
}

export default { render };
