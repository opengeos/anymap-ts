/**
 * Cesium 3D globe widget entry point.
 *
 * Cesium is bundled from the npm package to avoid CORS issues
 * in VS Code/Cursor notebook webviews, and delegates all rendering and
 * Python-JS method dispatch to CesiumRenderer.
 */

import type { AnyModel } from '@anywidget/types';
import type { MapWidgetModel } from '../types/anywidget';
import { CesiumRenderer } from './CesiumRenderer';

// Import Cesium widget CSS from the pre-built bundle
import 'cesium-widgets-css';

/**
 * anywidget render function.
 *
 * Each call keeps its own renderer, so displaying the same model in several
 * cells and closing one of them only destroys that view's viewer.
 */
async function render({ model, el }: { model: AnyModel; el: HTMLElement }): Promise<() => void> {
  let renderer: CesiumRenderer | null = new CesiumRenderer(model as unknown as MapWidgetModel, el);

  try {
    await renderer.initialize();
  } catch (error) {
    console.error('Failed to initialize Cesium viewer:', error);
    el.innerHTML = '<div style="padding: 20px; color: red;">Failed to initialize Cesium viewer</div>';
  }

  return () => {
    if (renderer) {
      renderer.destroy();
      renderer = null;
    }
  };
}

export default { render };
export { CesiumRenderer };
