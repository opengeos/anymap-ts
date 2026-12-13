/**
 * Interactive STAC API search panel control.
 *
 * Queries any STAC API `/search` endpoint using the current map viewport bbox,
 * displays matching items safely via `textContent`, and emits GeoJSON footprints.
 */

import type { Feature, FeatureCollection } from 'geojson';

export interface StacSearchControlOptions {
  catalogUrl?: string;
  collections?: string[];
  datetime?: string;
  limit?: number;
  position?: 'top-left' | 'top-right' | 'bottom-left' | 'bottom-right';
  getCurrentBbox?: () => [number, number, number, number] | null;
  onResults: (fc: FeatureCollection) => void;
  onItemSelect?: (feature: Feature) => void;
}

export interface StacSearchControlHandle {
  element: HTMLElement;
  destroy: () => void;
}

export function createStacSearchControl(
  options: StacSearchControlOptions,
): StacSearchControlHandle {
  const pos = options.position || 'top-right';
  const posCss =
    pos === 'top-left'
      ? 'top:10px;left:10px;'
      : pos === 'bottom-left'
        ? 'bottom:10px;left:10px;'
        : pos === 'bottom-right'
          ? 'bottom:10px;right:10px;'
          : 'top:10px;right:50px;';

  const root = document.createElement('div');
  root.className = 'anymap-stac-search';
  root.style.cssText = [
    'position:absolute',
    posCss,
    'z-index:999',
    'width:280px',
    'background:rgba(15,23,42,0.94)',
    'color:#f1f5f9',
    'border:1px solid rgba(148,163,184,0.35)',
    'border-radius:10px',
    'padding:8px 10px',
    'box-shadow:0 8px 24px rgba(0,0,0,0.32)',
    'font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif',
    'font-size:12px',
    'pointer-events:auto',
  ].join(';');

  const heading = document.createElement('div');
  heading.style.cssText = 'font-weight:600;margin-bottom:6px;';
  heading.textContent = 'STAC Catalog Search';
  root.appendChild(heading);

  const inputStyle =
    'width:100%;box-sizing:border-box;margin-bottom:6px;background:#020617;color:#e2e8f0;border:1px solid rgba(148,163,184,0.35);border-radius:6px;padding:4px 6px;font-size:11px;';

  const urlInput = document.createElement('input');
  urlInput.type = 'text';
  urlInput.placeholder = 'STAC API URL';
  urlInput.value = options.catalogUrl || 'https://earth-search.aws.element84.com/v1';
  urlInput.style.cssText = inputStyle;
  root.appendChild(urlInput);

  const collInput = document.createElement('input');
  collInput.type = 'text';
  collInput.placeholder = 'Collections (comma-separated)';
  collInput.value = (options.collections || ['sentinel-2-l2a']).join(', ');
  collInput.style.cssText = inputStyle;
  root.appendChild(collInput);

  const dtInput = document.createElement('input');
  dtInput.type = 'text';
  dtInput.placeholder = 'Datetime interval (e.g. 2024-01-01/2024-12-31)';
  dtInput.value = options.datetime || '';
  dtInput.style.cssText = inputStyle;
  root.appendChild(dtInput);

  const searchBtn = document.createElement('button');
  searchBtn.type = 'button';
  searchBtn.className = 'anymap-stac-submit';
  searchBtn.textContent = 'Search Current View';
  searchBtn.style.cssText =
    'width:100%;background:#0284c7;color:#fff;border:none;border-radius:6px;padding:5px 10px;font-size:11px;font-weight:600;cursor:pointer;margin-bottom:6px;';
  root.appendChild(searchBtn);

  const statusEl = document.createElement('div');
  statusEl.className = 'anymap-stac-status';
  statusEl.style.cssText = 'font-size:11px;color:#94a3b8;margin-bottom:4px;';
  statusEl.textContent = 'Ready';
  root.appendChild(statusEl);

  const listEl = document.createElement('div');
  listEl.className = 'anymap-stac-results';
  listEl.style.cssText = 'max-height:140px;overflow-y:auto;display:flex;flex-direction:column;gap:4px;';
  root.appendChild(listEl);

  let activeController: AbortController | null = null;
  let destroyed = false;

  searchBtn.addEventListener('click', async () => {
    const rawUrl = urlInput.value.trim().replace(/\/+$/, '');
    if (!rawUrl.startsWith('http://') && !rawUrl.startsWith('https://')) {
      statusEl.textContent = 'Enter a valid http(s) STAC API URL';
      return;
    }
    const endpoint = rawUrl.endsWith('/search') ? rawUrl : `${rawUrl}/search`;
    const body: Record<string, unknown> = { limit: options.limit ?? 15 };
    const bbox = options.getCurrentBbox?.();
    if (bbox) body.bbox = bbox;
    const cols = collInput.value
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    if (cols.length) body.collections = cols;
    if (dtInput.value.trim()) body.datetime = dtInput.value.trim();

    activeController?.abort();
    const controller = new AbortController();
    activeController = controller;

    searchBtn.disabled = true;
    statusEl.textContent = 'Searching STAC...';
    listEl.textContent = '';

    try {
      const resp = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
        signal: controller.signal,
      });
      if (destroyed || controller.signal.aborted) return;
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const fc = (await resp.json()) as FeatureCollection;
      if (destroyed || controller.signal.aborted) return;
      const features = Array.isArray(fc.features) ? fc.features : [];
      statusEl.textContent = `Found ${features.length} item(s)`;
      options.onResults({ type: 'FeatureCollection', features });

      for (const feat of features) {
        const itemBtn = document.createElement('button');
        itemBtn.type = 'button';
        itemBtn.style.cssText =
          'text-align:left;background:rgba(30,41,59,0.85);color:#e2e8f0;border:1px solid rgba(148,163,184,0.2);border-radius:6px;padding:4px 6px;font-size:11px;cursor:pointer;';
        const dt = String((feat.properties as Record<string, unknown>)?.datetime || '').slice(0, 10);
        itemBtn.textContent = `${String(feat.id || 'item')} ${dt ? `(${dt})` : ''}`;
        itemBtn.addEventListener('click', () => options.onItemSelect?.(feat));
        listEl.appendChild(itemBtn);
      }
    } catch (err) {
      if (
        destroyed ||
        controller.signal.aborted ||
        (err instanceof Error && err.name === 'AbortError')
      ) {
        return;
      }
      statusEl.textContent = err instanceof Error ? err.message : String(err);
    } finally {
      if (activeController === controller) {
        activeController = null;
        searchBtn.disabled = false;
      }
    }
  });

  return {
    element: root,
    destroy: () => {
      destroyed = true;
      activeController?.abort();
      activeController = null;
      root.remove();
    },
  };
}
