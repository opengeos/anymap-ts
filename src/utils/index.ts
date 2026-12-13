/**
 * Utility functions index.
 */

export { parseColor, hexToRgba } from './colors';
export { toLngLat, toLatLng, inferGeometryType } from './geo';
export {
  escapeHtml,
  sanitizeHtml,
  renderSafeHtml,
  sanitizeCssColor,
  isAllowedHttpsOrLocalhostUrl,
} from './html';
export type { SanitizeHtmlOptions } from './html';
