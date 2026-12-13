/**
 * Shared overlay UI helpers for map renderers (corner positioning, legend
 * panels, layer visibility controls, and error banners).
 *
 * All user-facing strings are inserted via `textContent` and colors are
 * validated via `sanitizeCssColor` to prevent HTML/CSS injection.
 */

import { sanitizeCssColor } from '../utils/html';

export type CornerPosition = 'top-left' | 'top-right' | 'bottom-left' | 'bottom-right';

const CORNER_POSITIONS: ReadonlySet<string> = new Set<CornerPosition>([
  'top-left',
  'top-right',
  'bottom-left',
  'bottom-right',
]);

export const CORNER_POSITION_STYLES: Record<CornerPosition, string> = {
  'top-left': 'top:12px;left:12px;',
  'top-right': 'top:12px;right:12px;',
  'bottom-left': 'bottom:12px;left:12px;',
  'bottom-right': 'bottom:12px;right:12px;',
};

export interface LegendPanelItem {
  label: string;
  color: string;
}

export interface LegendPanelOptions {
  title?: string;
  items: LegendPanelItem[];
  className?: string;
  titleClassName?: string;
  rowClassName?: string;
  swatchClassName?: string;
  styleText?: string;
  titleStyleText?: string;
  rowStyleText?: string;
  swatchStyleText?: string;
  defaultColor?: string;
}

export interface LayerControlItem {
  id: string;
  label?: string;
  visible: boolean;
}

export interface LayerControlPanelOptions {
  title?: string;
  layers: LayerControlItem[];
  onToggle: (id: string, visible: boolean) => void;
  className?: string;
  titleClassName?: string;
  rowClassName?: string;
  styleText?: string;
  emptyText?: string;
}

export interface ErrorBannerOptions {
  title: string;
  message: string;
  className?: string;
  styleText?: string;
  titleStyleText?: string;
  bodyStyleText?: string;
}

/**
 * Validate and normalize a corner overlay position string.
 */
export function normalizeCornerPosition(
  pos: unknown,
  fallback?: CornerPosition,
): CornerPosition;
export function normalizeCornerPosition(
  pos: unknown,
  fallback: string,
  extraAllowed: readonly string[],
): string;
export function normalizeCornerPosition(
  pos: unknown,
  fallback: string = 'top-right',
  extraAllowed?: readonly string[],
): string {
  const normalized = typeof pos === 'string' ? pos.trim().toLowerCase() : '';
  if (CORNER_POSITIONS.has(normalized)) {
    return normalized;
  }
  if (extraAllowed && extraAllowed.includes(normalized)) {
    return normalized;
  }
  return fallback;
}

/**
 * Create a safe DOM legend panel with sanitized color swatches.
 */
export function createLegendPanel(options: LegendPanelOptions): HTMLDivElement {
  const panel = document.createElement('div');
  panel.className = options.className || 'anymap-legend';
  if (options.styleText) {
    panel.style.cssText = options.styleText;
  }

  if (options.title) {
    const titleEl = document.createElement('div');
    if (options.titleClassName) {
      titleEl.className = options.titleClassName;
    }
    if (options.titleStyleText) {
      titleEl.style.cssText = options.titleStyleText;
    }
    titleEl.textContent = options.title;
    panel.appendChild(titleEl);
  }

  const fallbackColor = options.defaultColor || '#38bdf8';
  for (const item of options.items) {
    const row = document.createElement('div');
    if (options.rowClassName) {
      row.className = options.rowClassName;
    }
    if (options.rowStyleText) {
      row.style.cssText = options.rowStyleText;
    }

    const swatch = document.createElement('span');
    if (options.swatchClassName) {
      swatch.className = options.swatchClassName;
    }
    if (options.swatchStyleText) {
      swatch.style.cssText = options.swatchStyleText;
    }
    swatch.style.backgroundColor = sanitizeCssColor(item.color || fallbackColor, fallbackColor);

    const label = document.createElement('span');
    label.textContent = String(item.label ?? '');

    row.appendChild(swatch);
    row.appendChild(label);
    panel.appendChild(row);
  }

  return panel;
}

/**
 * Create a safe DOM layer visibility toggle control panel.
 */
export function createLayerControlPanel(
  options: LayerControlPanelOptions,
): HTMLDivElement {
  const panel = document.createElement('div');
  if (options.className) {
    panel.className = options.className;
  }
  if (options.styleText) {
    panel.style.cssText = options.styleText;
  }

  const titleEl = document.createElement('div');
  if (options.titleClassName) {
    titleEl.className = options.titleClassName;
  }
  titleEl.textContent = options.title ?? 'Layers';
  panel.appendChild(titleEl);

  if (options.layers.length === 0 && options.emptyText) {
    const empty = document.createElement('div');
    empty.style.color = '#64748b';
    empty.textContent = options.emptyText;
    panel.appendChild(empty);
    return panel;
  }

  for (const layer of options.layers) {
    const row = document.createElement('label');
    if (options.rowClassName) {
      row.className = options.rowClassName;
    }

    const cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.checked = layer.visible;
    cb.addEventListener('change', () => {
      options.onToggle(layer.id, cb.checked);
    });

    const text = document.createElement('span');
    text.textContent = layer.label ?? layer.id;

    row.appendChild(cb);
    row.appendChild(text);
    panel.appendChild(row);
  }

  return panel;
}

/**
 * Create a safe DOM error banner element.
 */
export function createErrorBanner(options: ErrorBannerOptions): HTMLDivElement {
  const banner = document.createElement('div');
  if (options.className) {
    banner.className = options.className;
  }
  if (options.styleText) {
    banner.style.cssText = options.styleText;
  }

  const heading = document.createElement('h3');
  if (options.titleStyleText) {
    heading.style.cssText = options.titleStyleText;
  }
  heading.textContent = options.title;

  const body = document.createElement('p');
  if (options.bodyStyleText) {
    body.style.cssText = options.bodyStyleText;
  }
  body.textContent = options.message;

  banner.appendChild(heading);
  banner.appendChild(body);
  return banner;
}
