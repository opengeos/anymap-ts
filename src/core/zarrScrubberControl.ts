/**
 * Interactive 4D Zarr multi-axis dimension scrubber control (e.g. time, depth, band).
 */

export interface ZarrDimensionAxis {
  name: string;
  values: Array<string | number>;
  index?: number;
}

export interface ZarrScrubberOptions {
  layerId: string;
  dimensions: ZarrDimensionAxis[];
  title?: string;
  position?: 'top-left' | 'top-right' | 'bottom-left' | 'bottom-right';
  onSelectorChange: (selector: Record<string, string | number>) => void;
}

export interface ZarrScrubberHandle {
  element: HTMLElement;
  getSelector: () => Record<string, string | number>;
  destroy: () => void;
}

export function createZarrScrubberControl(options: ZarrScrubberOptions): ZarrScrubberHandle {
  const state: Record<string, string | number> = {};
  for (const dim of options.dimensions) {
    const idx = Math.max(0, Math.min(dim.values.length - 1, dim.index ?? 0));
    state[dim.name] = dim.values[idx];
  }

  const pos = options.position || 'bottom-left';
  const posCss =
    pos === 'top-left'
      ? 'top:10px;left:10px;'
      : pos === 'top-right'
        ? 'top:10px;right:10px;'
        : pos === 'bottom-right'
          ? 'bottom:10px;right:10px;'
          : 'bottom:10px;left:10px;';

  const root = document.createElement('div');
  root.className = 'anymap-zarr-scrubber';
  root.style.cssText = [
    'position:absolute',
    posCss,
    'z-index:998',
    'width:260px',
    'background:rgba(15,23,42,0.92)',
    'color:#f1f5f9',
    'border:1px solid rgba(148,163,184,0.35)',
    'border-radius:10px',
    'padding:8px 10px',
    'box-shadow:0 6px 20px rgba(0,0,0,0.3)',
    'font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif',
    'font-size:12px',
    'pointer-events:auto',
  ].join(';');

  const titleEl = document.createElement('div');
  titleEl.style.cssText = 'font-weight:600;margin-bottom:6px;font-size:12px;';
  titleEl.textContent = options.title || `Zarr Dimensions (${options.layerId})`;
  root.appendChild(titleEl);

  for (const dim of options.dimensions) {
    const row = document.createElement('div');
    row.style.cssText = 'margin-bottom:6px;';

    const labelRow = document.createElement('div');
    labelRow.style.cssText = 'display:flex;justify-content:space-between;font-size:11px;margin-bottom:2px;';
    const nameSpan = document.createElement('span');
    nameSpan.textContent = dim.name;
    const valueSpan = document.createElement('span');
    valueSpan.className = `anymap-zarr-val-${dim.name}`;
    valueSpan.style.cssText = 'color:#38bdf8;font-weight:600;';
    const initIdx = Math.max(0, Math.min(dim.values.length - 1, dim.index ?? 0));
    valueSpan.textContent = String(dim.values[initIdx]);

    labelRow.appendChild(nameSpan);
    labelRow.appendChild(valueSpan);
    row.appendChild(labelRow);

    const slider = document.createElement('input');
    slider.type = 'range';
    slider.min = '0';
    slider.max = String(Math.max(0, dim.values.length - 1));
    slider.step = '1';
    slider.value = String(initIdx);
    slider.style.cssText = 'width:100%;cursor:pointer;';
    slider.addEventListener('input', () => {
      const idx = Number(slider.value);
      const nextVal = dim.values[idx];
      state[dim.name] = nextVal;
      valueSpan.textContent = String(nextVal);
      options.onSelectorChange({ ...state });
    });

    row.appendChild(slider);
    root.appendChild(row);
  }

  return {
    element: root,
    getSelector: () => ({ ...state }),
    destroy: () => root.remove(),
  };
}
