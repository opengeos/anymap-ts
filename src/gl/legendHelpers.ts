/**
 * Shared legend DOM builder for MapLibre, Mapbox, and other HTML-overlay renderers.
 */

import { escapeHtml, sanitizeCssColor } from '../utils/html';

export interface LegendEntry {
  label: string;
  color: string;
}

export interface LegendDomOptions {
  title?: string;
  items: LegendEntry[];
  opacity?: number;
  maxHeight?: string;
}

/**
 * Create a styled, XSS-safe legend DOM element.
 */
export function buildLegendElement(options: LegendDomOptions): HTMLDivElement {
  const div = document.createElement('div');
  div.className = 'anymap-legend';
  const opacity = options.opacity ?? 0.92;
  const maxHeight = options.maxHeight || '300px';
  div.style.cssText =
    `background:rgba(255,255,255,${opacity});padding:10px 14px;border-radius:6px;` +
    `font-size:12px;box-shadow:0 1px 4px rgba(0,0,0,0.18);max-height:${maxHeight};` +
    `overflow-y:auto;color:#1f2937;font-family:-apple-system,BlinkMacSystemFont,sans-serif;`;

  let html = '';
  if (options.title) {
    html += `<div style="font-weight:700;margin-bottom:6px;color:#111827;">${escapeHtml(options.title)}</div>`;
  }
  for (const item of options.items) {
    const color = sanitizeCssColor(item.color);
    html +=
      `<div style="display:flex;align-items:center;margin:3px 0;">` +
      `<span style="width:16px;height:12px;display:inline-block;background:${color};` +
      `border:1px solid rgba(0,0,0,0.15);margin-right:8px;border-radius:2px;flex-shrink:0;"></span>` +
      `<span>${escapeHtml(item.label)}</span></div>`;
  }
  div.innerHTML = html;
  return div;
}
