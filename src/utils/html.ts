/**
 * HTML string helpers and XSS sanitization utilities.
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

/**
 * Strip dangerous script tags, inline event handlers, and javascript: URLs
 * from opt-in HTML content.
 */
export function sanitizeHtml(html: string): string {
  return String(html)
    .replace(/<script\b[^<]*(?:(?!<\/script>)<[^<]*)*<\/script>/gi, '')
    .replace(/<iframe\b[^<]*(?:(?!<\/iframe>)<[^<]*)*<\/iframe>/gi, '')
    .replace(/\son[a-z]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)/gi, '')
    .replace(/(href|src)\s*=\s*(["'])\s*javascript:[^"']*\2/gi, '$1=$2#$2');
}

/**
 * Render user-supplied popup/tooltip text safely.
 *
 * Escapes HTML by default (`allowHtml = false`) so plain text cannot inject
 * arbitrary markup. When callers explicitly opt in (`allowHtml = true`),
 * dangerous script tags and event handlers are still stripped.
 */
export function renderSafeHtml(value: unknown, allowHtml: boolean = false): string {
  if (value === null || value === undefined) return '';
  const str = String(value);
  return allowHtml ? sanitizeHtml(str) : escapeHtml(str);
}

/**
 * Validate a CSS color value before interpolating it into an inline style.
 * Falls back to `#888888` if the string contains characters that could break
 * out of a CSS declaration (such as `;`, `"`, `'`, `<`, `>`, or `url(`).
 */
export function sanitizeCssColor(color: unknown, fallback: string = '#888888'): string {
  if (typeof color !== 'string') return fallback;
  const trimmed = color.trim();
  if (!trimmed || /[;<>'"\\]|url\s*\(|expression\s*\(/i.test(trimmed)) {
    return fallback;
  }
  return trimmed;
}
