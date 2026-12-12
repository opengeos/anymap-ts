/**
 * Google Maps module entry point for anywidget.
 */

import { GoogleMapsRenderer } from './GoogleMapsRenderer';
import type { AnyModel } from '@anywidget/types';
import type { MapWidgetModel } from '../types/anywidget';
import './googlemaps.css';

declare global {
  interface HTMLElement {
    _googleMapsRenderer?: GoogleMapsRenderer;
  }
}

function render({ model, el }: { model: AnyModel; el: HTMLElement }): () => void {
  if (el._googleMapsRenderer) {
    el._googleMapsRenderer.destroy();
    delete el._googleMapsRenderer;
  }

  const renderer = new GoogleMapsRenderer(model as unknown as MapWidgetModel, el);
  el._googleMapsRenderer = renderer;

  renderer.initialize().catch((error) => {
    console.error('Failed to initialize Google Maps widget:', error);
  });

  return () => {
    if (el._googleMapsRenderer) {
      el._googleMapsRenderer.destroy();
      delete el._googleMapsRenderer;
    }
  };
}

export default { render };
export { GoogleMapsRenderer };
export { loadGoogleMaps, buildGoogleMapsScriptUrl } from './googleMapsLoader';
