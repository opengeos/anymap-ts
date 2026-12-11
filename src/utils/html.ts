/**
 * HTML string helpers.
 */

const HTML_ESCAPES: Record<string, string> = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;',
};

/**
 * Escape a value for safe insertion into HTML text or a quoted attribute.
 *
 * Use this for anything derived from data (feature property keys and values,
 * dataset ids, layer names) before interpolating it into a string that is
 * parsed as HTML (`setHTML`, `innerHTML`, `bindPopup`, `bindTooltip`).
 * `null` and `undefined` become an empty string; other values go through
 * `String()`.
 */
export function escapeHtml(value: unknown): string {
  if (value === null || value === undefined) return '';
  return String(value).replace(/[&<>"']/g, (ch) => HTML_ESCAPES[ch]);
}
