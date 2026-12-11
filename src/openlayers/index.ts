/**
 * OpenLayers map widget entry point.
 */

import 'ol/ol.css';
import '../styles/openlayers.css';
import { OpenLayersRenderer } from './OpenLayersRenderer';
import type { MapWidgetModel, RenderContext } from '../types/anywidget';

/**
 * anywidget render function.
 *
 * Each call keeps its own renderer, so displaying the same model in several
 * cells and closing one of them only destroys that view's map.
 */
export function render({ model, el }: RenderContext): () => void {
  let renderer: OpenLayersRenderer | null = new OpenLayersRenderer(model, el);

  // Initialize the map
  renderer.initialize().catch((error) => {
    console.error('Failed to initialize OpenLayers map:', error);
  });

  // Return cleanup function
  return () => {
    if (renderer) {
      renderer.destroy();
      renderer = null;
    }
  };
}

export default { render };
