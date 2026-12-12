/**
 * Interactive Box and Lasso spatial selection control for universal reactive brushing.
 */

export type SelectionMode = 'none' | 'box' | 'lasso';

export interface ScreenSelectionGeometry {
  mode: 'box' | 'lasso';
  /** Screen-pixel polygon vertices `[[x, y], ...]` relative to the map container. */
  polygon: Array<[number, number]>;
  /** Bounding box in screen pixels `[minX, minY, maxX, maxY]`. */
  bbox: [number, number, number, number];
}

export interface SelectionControlOptions {
  container: HTMLElement;
  initialMode?: SelectionMode;
  position?: 'top-left' | 'top-right' | 'bottom-left' | 'bottom-right';
  onSelect: (selection: ScreenSelectionGeometry) => void;
  onClear?: () => void;
}

export interface SelectionControlHandle {
  element: HTMLElement;
  setMode: (mode: SelectionMode) => void;
  getMode: () => SelectionMode;
  destroy: () => void;
}

/**
 * Ray-casting point-in-polygon test in 2D screen or map coordinates.
 */
export function pointInPolygon(
  x: number,
  y: number,
  polygon: ReadonlyArray<readonly [number, number]>,
): boolean {
  let inside = false;
  for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
    const xi = polygon[i][0];
    const yi = polygon[i][1];
    const xj = polygon[j][0];
    const yj = polygon[j][1];
    const intersect = yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi || 1e-12) + xi;
    if (intersect) inside = !inside;
  }
  return inside;
}

export function createSelectionControl(options: SelectionControlOptions): SelectionControlHandle {
  let mode: SelectionMode = options.initialMode || 'none';
  let drawing = false;
  let startPt: [number, number] | null = null;
  let lassoPts: Array<[number, number]> = [];

  const pos = options.position || 'top-left';
  const posCss =
    pos === 'top-right'
      ? 'top:12px;right:52px;'
      : pos === 'bottom-left'
        ? 'bottom:16px;left:12px;'
        : pos === 'bottom-right'
          ? 'bottom:16px;right:12px;'
          : 'top:12px;left:12px;';

  const toolbar = document.createElement('div');
  toolbar.className = 'anymap-selection-control';
  toolbar.style.cssText = [
    'position:absolute',
    posCss,
    'z-index:1002',
    'display:flex',
    'gap:4px',
    'background:rgba(15,23,42,0.92)',
    'color:#f1f5f9',
    'border:1px solid rgba(148,163,184,0.35)',
    'border-radius:8px',
    'padding:4px',
    'box-shadow:0 4px 16px rgba(0,0,0,0.3)',
    'font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif',
    'font-size:11px',
    'pointer-events:auto',
  ].join(';');

  const overlay = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  overlay.setAttribute('class', 'anymap-selection-overlay');
  overlay.style.cssText =
    'position:absolute;inset:0;width:100%;height:100%;z-index:1001;pointer-events:none;display:none;';
  const shapeEl = document.createElementNS('http://www.w3.org/2000/svg', 'polygon');
  shapeEl.setAttribute('fill', 'rgba(56, 189, 248, 0.2)');
  shapeEl.setAttribute('stroke', '#38bdf8');
  shapeEl.setAttribute('stroke-width', '2');
  shapeEl.setAttribute('stroke-dasharray', '4 3');
  overlay.appendChild(shapeEl);
  options.container.appendChild(overlay);

  const makeBtn = (label: string, cls: string): HTMLButtonElement => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = cls;
    b.textContent = label;
    b.style.cssText =
      'padding:4px 8px;border:none;border-radius:6px;cursor:pointer;font-size:11px;background:#334155;color:#e2e8f0;';
    return b;
  };

  const boxBtn = makeBtn('Box', 'anymap-select-box');
  const lassoBtn = makeBtn('Lasso', 'anymap-select-lasso');
  const clearBtn = makeBtn('Clear', 'anymap-select-clear');
  toolbar.appendChild(boxBtn);
  toolbar.appendChild(lassoBtn);
  toolbar.appendChild(clearBtn);

  const syncUi = (): void => {
    boxBtn.style.background = mode === 'box' ? '#2563eb' : '#334155';
    lassoBtn.style.background = mode === 'lasso' ? '#2563eb' : '#334155';
    overlay.style.display = mode === 'none' ? 'none' : 'block';
    overlay.style.pointerEvents = mode === 'none' ? 'none' : 'auto';
    overlay.style.cursor = mode === 'none' ? '' : 'crosshair';
  };

  const getRelPt = (e: PointerEvent): [number, number] => {
    const rect = options.container.getBoundingClientRect();
    return [e.clientX - rect.left, e.clientY - rect.top];
  };

  const renderShape = (pts: Array<[number, number]>): void => {
    shapeEl.setAttribute('points', pts.map(([x, y]) => `${x},${y}`).join(' '));
  };

  const onPointerDown = (e: PointerEvent): void => {
    if (mode === 'none') return;
    e.preventDefault();
    overlay.setPointerCapture?.(e.pointerId);
    drawing = true;
    startPt = getRelPt(e);
    lassoPts = [startPt];
    renderShape(lassoPts);
  };

  const onPointerMove = (e: PointerEvent): void => {
    if (!drawing || !startPt || mode === 'none') return;
    const cur = getRelPt(e);
    if (mode === 'box') {
      const [x0, y0] = startPt;
      const [x1, y1] = cur;
      renderShape([
        [x0, y0],
        [x1, y0],
        [x1, y1],
        [x0, y1],
      ]);
    } else {
      const last = lassoPts[lassoPts.length - 1];
      if (!last || (Math.hypot(cur[0] - last[0], cur[1] - last[1]) >= 3 && lassoPts.length < 5000)) {
        lassoPts.push(cur);
        renderShape(lassoPts);
      }
    }
  };

  const onPointerCancel = (e: PointerEvent): void => {
    if (!drawing) return;
    drawing = false;
    startPt = null;
    lassoPts = [];
    shapeEl.setAttribute('points', '');
    try {
      overlay.releasePointerCapture?.(e.pointerId);
    } catch {
      // Ignore if pointer was not captured
    }
  };

  const onPointerUp = (e: PointerEvent): void => {
    if (!drawing || !startPt || mode === 'none') return;
    drawing = false;
    try {
      overlay.releasePointerCapture?.(e.pointerId);
    } catch {
      // Ignore if pointer was not captured
    }
    const endPt = getRelPt(e);
    let polygon: Array<[number, number]>;
    if (mode === 'box') {
      const [x0, y0] = startPt;
      const [x1, y1] = endPt;
      polygon = [
        [Math.min(x0, x1), Math.min(y0, y1)],
        [Math.max(x0, x1), Math.min(y0, y1)],
        [Math.max(x0, x1), Math.max(y0, y1)],
        [Math.min(x0, x1), Math.max(y0, y1)],
      ];
    } else {
      lassoPts.push(endPt);
      polygon = [...lassoPts];
    }
    const xs = polygon.map((p) => p[0]);
    const ys = polygon.map((p) => p[1]);
    const bbox: [number, number, number, number] = [
      Math.min(...xs),
      Math.min(...ys),
      Math.max(...xs),
      Math.max(...ys),
    ];
    renderShape(polygon);
    options.onSelect({ mode, polygon, bbox });
  };

  overlay.addEventListener('pointerdown', onPointerDown);
  overlay.addEventListener('pointermove', onPointerMove);
  overlay.addEventListener('pointerup', onPointerUp);
  overlay.addEventListener('pointercancel', onPointerCancel);

  boxBtn.addEventListener('click', () => {
    mode = mode === 'box' ? 'none' : 'box';
    syncUi();
  });
  lassoBtn.addEventListener('click', () => {
    mode = mode === 'lasso' ? 'none' : 'lasso';
    syncUi();
  });
  clearBtn.addEventListener('click', () => {
    mode = 'none';
    shapeEl.setAttribute('points', '');
    syncUi();
    options.onClear?.();
  });

  syncUi();

  return {
    element: toolbar,
    setMode: (next: SelectionMode) => {
      mode = next;
      syncUi();
    },
    getMode: () => mode,
    destroy: () => {
      overlay.removeEventListener('pointerdown', onPointerDown);
      overlay.removeEventListener('pointermove', onPointerMove);
      overlay.removeEventListener('pointerup', onPointerUp);
      overlay.removeEventListener('pointercancel', onPointerCancel);
      overlay.remove();
      toolbar.remove();
    },
  };
}
