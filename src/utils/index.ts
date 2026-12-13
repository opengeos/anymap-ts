/**
 * Utility functions index.
 */

export { parseColor, hexToRgba, COLOR_RAMPS, getColorRamp } from './colors';
export {
  toLngLat,
  toLatLng,
  inferGeometryType,
  mercatorToLngLat,
  WEB_MERCATOR_HALF_WORLD,
  EARTH_RADIUS_M,
} from './geo';
export {
  escapeHtml,
  sanitizeHtml,
  renderSafeHtml,
  sanitizeCssColor,
  isAllowedHttpsOrLocalhostUrl,
} from './html';
export type { SanitizeHtmlOptions } from './html';
