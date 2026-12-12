/**
 * Azure Maps widget entry point for anywidget.
 */

import { AzureMapsRenderer } from './AzureMapsRenderer';
import type { MapWidgetModel } from '../types/anywidget';

export { AzureMapsRenderer } from './AzureMapsRenderer';

export function render({ model, el }: { model: MapWidgetModel; el: HTMLElement }): () => void {
  const renderer = new AzureMapsRenderer(model, el);

  renderer.initialize().catch((err) => {
    console.error('[anymap-ts] Failed to initialize Azure Maps:', err);
  });

  return () => {
    renderer.destroy();
  };
}

export default { render };
