/**
 * Shared popup, tooltip, and contrast-wrapping utilities for MapLibre and Mapbox renderers.
 */

import { escapeHtml, renderSafeHtml, sanitizeHtml } from '../utils/html';

/**
 * Wrap popup/tooltip content with dark-text-on-light-background inline styles
 * so content stays legible across both light and dark JupyterLab themes.
 *
 * Escapes HTML by default (`allowHtml = false`). When composing with
 * `buildFeaturePopupHtml()` (which already returns pre-escaped table markup),
 * pass `allowHtml = true` or render the returned table directly.
 */
export function wrapWithContrastStyle(content: string, allowHtml: boolean = false): string {
  const safe = renderSafeHtml(content, allowHtml);
  return `<div style="color:#1f2937;font-size:13px;line-height:1.45;">${safe}</div>`;
}

/**
 * Format feature properties into an escaped HTML table or interpolated template.
 */
export function buildFeaturePopupHtml(
  properties: Record<string, unknown>,
  options: {
    template?: string;
    selectedProperties?: string[];
  } = {},
): string {
  const { template, selectedProperties } = options;
  if (template) {
    const replaced = template.replace(/\{(\w+)\}/g, (_, key: string) =>
      properties[key] !== undefined ? escapeHtml(properties[key]) : '',
    );
    return sanitizeHtml(replaced, { allowSafeStyle: true });
  }
  const entries = selectedProperties
    ? selectedProperties
        .filter((key) => properties[key] !== undefined)
        .map((key) => [key, properties[key]] as const)
    : Object.entries(properties);

  if (entries.length === 0) {
    return '<div style="color:#6b7280;font-size:12px;">No properties</div>';
  }

  const rows = entries
    .map(
      ([k, v]) =>
        `<tr><td style="font-weight:600;padding:2px 8px 2px 0;color:#111827;">${escapeHtml(k)}</td>` +
        `<td style="padding:2px 0;color:#374151;">${escapeHtml(v)}</td></tr>`,
    )
    .join('');

  return `<table style="border-collapse:collapse;font-size:12px;">${rows}</table>`;
}
