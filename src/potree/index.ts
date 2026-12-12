/**
 * Potree point cloud viewer widget entry point.
 *
 * Uses potree-core (npm) + Three.js for bundled point cloud rendering.
 * Supports Potree 1.x (`cloud.js`) and Potree 2.0 (`metadata.json`) formats
 * with Eye Dome Lighting (EDL), multiple color modes, annotations, clip boxes,
 * point picking, and an interactive overlay control panel.
 */

import { escapeHtml } from '../utils/html';
import { PotreeViewerWidget, type PotreeModel } from './PotreeViewerWidget';

export { PotreeViewerWidget } from './PotreeViewerWidget';
export type { PotreeModel, PotreeJsCall } from './PotreeViewerWidget';
export { PotreeRequestManager, parsePointCloudUrl, parseByteRangeHeader } from './PotreeRequestManager';
export { PotreeUI, formatPointCount } from './PotreeUI';

/**
 * anywidget render function.
 */
async function render({
  model,
  el,
}: {
  model: PotreeModel;
  el: HTMLElement;
}): Promise<() => void> {
  const widget = new PotreeViewerWidget(model, el);

  try {
    await widget.initialize();
  } catch (error) {
    console.error('Failed to initialize Potree viewer:', error);
    el.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:center;height:400px;
        background:linear-gradient(135deg,#0f0f23,#1a1a3e);color:#e57373;font-family:sans-serif;
        border-radius:8px;padding:24px;">
        <div style="text-align:center">
          <div style="font-size:20px;margin-bottom:12px;">Failed to initialize Potree viewer</div>
          <div style="font-size:12px;color:#94a3b8;margin-top:12px;">${escapeHtml(error)}</div>
        </div>
      </div>
    `;
  }

  return () => {
    widget.destroy();
  };
}

export default { render };
