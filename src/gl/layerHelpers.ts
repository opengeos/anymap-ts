/**
 * Shared GL layer styling, visibility, opacity, and hover expression helpers
 * used by both MapLibre and Mapbox renderers.
 */

/**
 * Return the value a hover `case` expression falls back to.
 *
 * Legacy `{stops: ...}` functions cannot sit inside an expression, so those and
 * unset values fall back to the provided scalar default.
 */
export function hoverFallback(current: unknown, fallback: unknown): unknown {
  if (current === undefined || current === null || current === '' || current === 0) {
    return fallback;
  }
  if (typeof current === 'object' && !Array.isArray(current)) {
    return fallback;
  }
  return current;
}

/**
 * Convert an RGB/RGBA numeric array to a `#rrggbb` hex string.
 */
export function rgbaToHex(
  rgba: readonly number[] | undefined,
  fallback = '#3388ff',
): string {
  if (!rgba || rgba.length < 3) return fallback;
  const parts = rgba.slice(0, 3).map((c) => {
    const clamped = Math.max(0, Math.min(255, Math.round(Number(c) || 0)));
    return clamped.toString(16).padStart(2, '0');
  });
  return `#${parts.join('')}`;
}

const OPACITY_PROPERTY_BY_LAYER_TYPE: Record<string, string> = {
  fill: 'fill-opacity',
  line: 'line-opacity',
  circle: 'circle-opacity',
  symbol: 'icon-opacity',
  raster: 'raster-opacity',
  'fill-extrusion': 'fill-extrusion-opacity',
  heatmap: 'heatmap-opacity',
  background: 'background-opacity',
  hillshade: 'hillshade-exaggeration',
};

/**
 * Map a GL layer type string (`fill`, `line`, `circle`, `raster`, etc.)
 * to its corresponding primary paint opacity property name.
 */
export function defaultOpacityPropertyForLayerType(layerType: string | undefined): string | null {
  if (!layerType) return null;
  return OPACITY_PROPERTY_BY_LAYER_TYPE[layerType] ?? null;
}

/**
 * Normalize a boolean visibility flag into a GL layout visibility value.
 */
export function computeLayerVisibilityValue(visible: boolean): 'visible' | 'none' {
  return visible ? 'visible' : 'none';
}
