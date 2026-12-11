/**
 * KeplerGL widget entry point.
 *
 * KeplerGL is a React-based visualization library. This widget displays and
 * reacts to datasets, layers, filters, config, view changes, and JS method
 * calls (`addData`, `removeData`, `setConfig`, `addFilter`, `addLayer`, `flyTo`).
 * For the full interactive React/Redux KeplerGL UI, use `to_html()`.
 */

import type { AnyModel } from '@anywidget/types';
import { escapeHtml } from '../utils/html';

interface KeplerJsCall {
  id: number;
  method: string;
  args: unknown[];
  kwargs: Record<string, unknown>;
}

interface KeplerGLModel extends AnyModel {
  get(key: 'center'): [number, number];
  get(key: 'zoom'): number;
  get(key: 'width'): string;
  get(key: 'height'): string;
  get(key: 'config'): Record<string, unknown>;
  get(key: 'datasets'): Record<string, unknown>;
  get(key: 'mapbox_token'): string;
  get(key: 'read_only'): boolean;
  get(key: '_js_calls'): KeplerJsCall[];
}

interface LocalKeplerState {
  center: [number, number];
  zoom: number;
  datasets: Record<string, any>;
  config: Record<string, any>;
  readOnly: boolean;
}

/**
 * Format bytes to human readable string.
 */
function formatBytes(bytes: number): string {
  if (bytes < 1024) return bytes + ' B';
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
  return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
}

/**
 * Create the widget content from state.
 */
function createWidgetContent(state: LocalKeplerState): HTMLElement {
  const container = document.createElement('div');
  container.style.cssText = `
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
    color: #fff;
    padding: 24px;
    border-radius: 8px;
    box-shadow: 0 4px 20px rgba(0,0,0,0.3);
  `;

  const { center, zoom, datasets, config, readOnly } = state;
  const visState = (config?.visState as Record<string, any>) || {};
  const layers: Array<Record<string, any>> = Array.isArray(visState.layers) ? visState.layers : [];
  const filters: Array<Record<string, any>> = Array.isArray(visState.filters) ? visState.filters : [];

  const datasetCount = Object.keys(datasets).length;
  let totalDataSize = 0;
  const datasetItems = Object.entries(datasets).map(([id, dataset]: [string, any]) => {
    const dataStr = JSON.stringify(dataset);
    totalDataSize += dataStr.length;
    const rows = dataset?.data?.rows?.length || dataset?.data?.data?.features?.length || 0;
    return `
      <div style="display: flex; justify-content: space-between; padding: 8px 0; border-bottom: 1px solid rgba(255,255,255,0.1);">
        <span style="color: #4fc3f7;">${escapeHtml(id)}</span>
        <span style="color: #81c784;">${rows.toLocaleString()} rows</span>
      </div>
    `;
  }).join('');

  const layerItems = layers.map((layer) => {
    const label = layer?.config?.label || layer?.type || 'layer';
    const type = layer?.type || 'unknown';
    const dataId = layer?.config?.dataId || '';
    return `
      <div style="display: flex; justify-content: space-between; padding: 6px 0; border-bottom: 1px solid rgba(255,255,255,0.1);">
        <span style="color: #ffd54f;">${escapeHtml(label)}</span>
        <span style="color: #aaa;">${escapeHtml(type)}${dataId ? ` (${escapeHtml(dataId)})` : ''}</span>
      </div>
    `;
  }).join('');

  const filterItems = filters.map((filter) => {
    const name = Array.isArray(filter?.name) ? filter.name.join(', ') : String(filter?.name || '');
    const type = filter?.type || 'range';
    return `
      <div style="display: flex; justify-content: space-between; padding: 6px 0; border-bottom: 1px solid rgba(255,255,255,0.1);">
        <span style="color: #ce93d8;">${escapeHtml(name)}</span>
        <span style="color: #aaa;">${escapeHtml(type)}</span>
      </div>
    `;
  }).join('');

  container.innerHTML = `
    <div style="display: flex; align-items: center; margin-bottom: 20px;">
      <div style="width: 48px; height: 48px; background: linear-gradient(135deg, #ff6b6b, #feca57); border-radius: 12px; display: flex; align-items: center; justify-content: center; margin-right: 16px;">
        <svg width="28" height="28" viewBox="0 0 24 24" fill="white">
          <path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm-1 17.93c-3.95-.49-7-3.85-7-7.93 0-.62.08-1.21.21-1.79L9 15v1c0 1.1.9 2 2 2v1.93zm6.9-2.54c-.26-.81-1-1.39-1.9-1.39h-1v-3c0-.55-.45-1-1-1H8v-2h2c.55 0 1-.45 1-1V7h2c1.1 0 2-.9 2-2v-.41c2.93 1.19 5 4.06 5 7.41 0 2.08-.8 3.97-2.1 5.39z"/>
        </svg>
      </div>
      <div>
        <h2 style="margin: 0; font-size: 20px; font-weight: 600;">KeplerGL Map</h2>
        <p style="margin: 4px 0 0 0; font-size: 13px; color: #888;">Interactive geospatial visualization</p>
      </div>
    </div>

    <div style="display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; margin-bottom: 24px;">
      <div style="background: rgba(255,255,255,0.05); padding: 16px; border-radius: 8px; text-align: center;">
        <div style="font-size: 24px; font-weight: bold; color: #4fc3f7;">${datasetCount}</div>
        <div style="font-size: 12px; color: #888; margin-top: 4px;">Datasets</div>
      </div>
      <div style="background: rgba(255,255,255,0.05); padding: 16px; border-radius: 8px; text-align: center;">
        <div style="font-size: 24px; font-weight: bold; color: #81c784;">${formatBytes(totalDataSize)}</div>
        <div style="font-size: 12px; color: #888; margin-top: 4px;">Data Size</div>
      </div>
      <div style="background: rgba(255,255,255,0.05); padding: 16px; border-radius: 8px; text-align: center;">
        <div style="font-size: 24px; font-weight: bold; color: #feca57;">${readOnly ? 'Read Only' : 'Interactive'}</div>
        <div style="font-size: 12px; color: #888; margin-top: 4px;">Mode</div>
      </div>
    </div>

    <div style="margin-bottom: 20px;">
      <h3 style="margin: 0 0 12px 0; font-size: 14px; color: #888; text-transform: uppercase; letter-spacing: 1px;">Map View</h3>
      <div style="background: rgba(255,255,255,0.05); padding: 16px; border-radius: 8px;">
        <div style="display: flex; justify-content: space-between; margin-bottom: 8px;">
          <span style="color: #888;">Center</span>
          <span style="color: #fff;">[${center[0].toFixed(4)}, ${center[1].toFixed(4)}]</span>
        </div>
        <div style="display: flex; justify-content: space-between;">
          <span style="color: #888;">Zoom</span>
          <span style="color: #fff;">${zoom}</span>
        </div>
      </div>
    </div>

    ${datasetCount > 0 ? `
      <div style="margin-bottom: 16px;">
        <h3 style="margin: 0 0 12px 0; font-size: 14px; color: #888; text-transform: uppercase; letter-spacing: 1px;">Datasets</h3>
        <div style="background: rgba(255,255,255,0.05); padding: 16px; border-radius: 8px;">
          ${datasetItems}
        </div>
      </div>
    ` : `
      <div style="text-align: center; padding: 20px; color: #666;">
        <p>No datasets loaded. Use <code style="background: rgba(255,255,255,0.1); padding: 2px 6px; border-radius: 4px;">add_data()</code> to add data.</p>
      </div>
    `}

    ${layers.length > 0 ? `
      <div style="margin-bottom: 16px;">
        <h3 style="margin: 0 0 12px 0; font-size: 14px; color: #888; text-transform: uppercase; letter-spacing: 1px;">Layers (${layers.length})</h3>
        <div style="background: rgba(255,255,255,0.05); padding: 16px; border-radius: 8px;">
          ${layerItems}
        </div>
      </div>
    ` : ''}

    ${filters.length > 0 ? `
      <div style="margin-bottom: 16px;">
        <h3 style="margin: 0 0 12px 0; font-size: 14px; color: #888; text-transform: uppercase; letter-spacing: 1px;">Filters (${filters.length})</h3>
        <div style="background: rgba(255,255,255,0.05); padding: 16px; border-radius: 8px;">
          ${filterItems}
        </div>
      </div>
    ` : ''}

    <div style="margin-top: 24px; padding-top: 16px; border-top: 1px solid rgba(255,255,255,0.1); text-align: center;">
      <p style="margin: 0; font-size: 12px; color: #666;">
        Use <code style="background: rgba(255,255,255,0.1); padding: 2px 6px; border-radius: 4px;">to_html()</code> to export as standalone interactive map
      </p>
    </div>
  `;

  return container;
}

/**
 * anywidget render function.
 */
function render({ model, el }: { model: KeplerGLModel; el: HTMLElement }): () => void {
  el.style.width = '100%';
  el.style.display = 'block';

  const container = document.createElement('div');
  container.style.width = model.get('width') || '100%';
  container.style.height = model.get('height') || 'auto';
  container.style.minHeight = '300px';
  container.style.position = 'relative';
  el.appendChild(container);

  const state: LocalKeplerState = {
    center: model.get('center') || [-122.4, 37.8],
    zoom: model.get('zoom') ?? 10,
    datasets: { ...(model.get('datasets') || {}) },
    config: { ...(model.get('config') || {}) },
    readOnly: model.get('read_only') || false,
  };

  let lastProcessedCallId = 0;
  const processedCallIds = new Set<number>();

  const renderUI = () => {
    container.innerHTML = '';
    container.appendChild(createWidgetContent(state));
  };

  const applyCall = (call: KeplerJsCall): boolean => {
    if (!call || typeof call.id !== 'number' || processedCallIds.has(call.id)) {
      return false;
    }
    processedCallIds.add(call.id);
    if (call.id > lastProcessedCallId) {
      lastProcessedCallId = call.id;
    }
    const { method, kwargs = {} } = call;
    switch (method) {
      case 'addData': {
        const dataId = kwargs.dataId as string;
        if (dataId) {
          state.datasets = {
            ...state.datasets,
            [dataId]: { info: { id: dataId, label: dataId }, data: kwargs.data },
          };
        }
        return true;
      }
      case 'removeData': {
        const dataId = kwargs.dataId as string;
        if (dataId && dataId in state.datasets) {
          const next = { ...state.datasets };
          delete next[dataId];
          state.datasets = next;
        }
        return true;
      }
      case 'setConfig': {
        if (kwargs.config && typeof kwargs.config === 'object') {
          state.config = { ...(kwargs.config as Record<string, unknown>) };
        }
        return true;
      }
      case 'addFilter': {
        if (kwargs.filter && typeof kwargs.filter === 'object') {
          const vis = { ...((state.config.visState as Record<string, unknown>) || {}) };
          const filters = Array.isArray(vis.filters) ? [...vis.filters] : [];
          const serialized = JSON.stringify(kwargs.filter);
          if (!filters.some((f) => JSON.stringify(f) === serialized)) {
            filters.push(kwargs.filter);
          }
          vis.filters = filters;
          state.config = { ...state.config, visState: vis };
        }
        return true;
      }
      case 'addLayer': {
        if (kwargs.layer && typeof kwargs.layer === 'object') {
          const vis = { ...((state.config.visState as Record<string, unknown>) || {}) };
          const layers = Array.isArray(vis.layers) ? [...vis.layers] : [];
          const serialized = JSON.stringify(kwargs.layer);
          if (!layers.some((l) => JSON.stringify(l) === serialized)) {
            layers.push(kwargs.layer);
          }
          vis.layers = layers;
          state.config = { ...state.config, visState: vis };
        }
        return true;
      }
      case 'flyTo': {
        const lng = (kwargs.lng as number | undefined) ?? (call.args?.[0] as number | undefined);
        const lat = (kwargs.lat as number | undefined) ?? (call.args?.[1] as number | undefined);
        if (typeof lng === 'number' && typeof lat === 'number') {
          state.center = [lng, lat];
        }
        if (typeof kwargs.zoom === 'number') {
          state.zoom = kwargs.zoom;
        }
        return true;
      }
      default:
        return false;
    }
  };

  const syncFromModel = () => {
    state.center = model.get('center') || state.center;
    state.zoom = model.get('zoom') ?? state.zoom;
    state.datasets = { ...(model.get('datasets') || {}) };
    state.config = { ...(model.get('config') || {}) };
    state.readOnly = model.get('read_only') || false;
    renderUI();
  };

  const processJsCalls = () => {
    const calls = model.get('_js_calls') || [];
    let changed = false;
    for (const call of calls) {
      if (applyCall(call)) {
        changed = true;
      }
    }
    if (changed) renderUI();
  };

  const handleCustomMessage = (msg: unknown) => {
    if (!msg || typeof msg !== 'object') return;
    const payload = msg as { type?: string; call?: KeplerJsCall; calls?: KeplerJsCall[] };
    let changed = false;
    if (payload.type === 'js_call' && payload.call) {
      changed = applyCall(payload.call);
    } else if (payload.type === 'js_calls_replay' && Array.isArray(payload.calls)) {
      for (const call of payload.calls) {
        if (applyCall(call)) changed = true;
      }
    }
    if (changed) renderUI();
  };

  model.on('change:datasets', syncFromModel);
  model.on('change:config', syncFromModel);
  model.on('change:center', syncFromModel);
  model.on('change:zoom', syncFromModel);
  model.on('change:_js_calls', processJsCalls);
  model.on('msg:custom', handleCustomMessage);

  processJsCalls();
  renderUI();

  if (typeof model.send === 'function') {
    try {
      model.send({ type: 'request_replay', after_id: lastProcessedCallId });
    } catch {
      // Offline / mock model
    }
  }

  return () => {
    model.off('change:datasets', syncFromModel);
    model.off('change:config', syncFromModel);
    model.off('change:center', syncFromModel);
    model.off('change:zoom', syncFromModel);
    model.off('change:_js_calls', processJsCalls);
    model.off('msg:custom', handleCustomMessage);
    if (container.parentNode) {
      container.parentNode.removeChild(container);
    }
  };
}

export default { render };
