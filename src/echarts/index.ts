/**
 * ECharts widget entry point for anywidget.
 */

import { EChartsRenderer } from './EChartsRenderer';
import type { MapWidgetModel } from '../types/anywidget';

export { EChartsRenderer } from './EChartsRenderer';

export function render({ model, el }: { model: MapWidgetModel; el: HTMLElement }): () => void {
  const renderer = new EChartsRenderer(model, el);

  renderer.initialize().catch((err) => {
    console.error('[anymap-ts] Failed to initialize ECharts map:', err);
  });

  return () => {
    renderer.destroy();
  };
}

export default { render };
