/**
 * Color conversion utilities.
 */

/**
 * Convert color from various formats to [r, g, b, a].
 */
export function parseColor(color: string | number[]): number[] {
  if (Array.isArray(color)) {
    return color.length === 3 ? [...color, 255] : color;
  }
  // Parse hex color
  if (color.startsWith('#')) {
    const hex = color.slice(1);
    if (hex.length === 3) {
      return [
        parseInt(hex[0] + hex[0], 16),
        parseInt(hex[1] + hex[1], 16),
        parseInt(hex[2] + hex[2], 16),
        255,
      ];
    }
    return [
      parseInt(hex.slice(0, 2), 16),
      parseInt(hex.slice(2, 4), 16),
      parseInt(hex.slice(4, 6), 16),
      hex.length === 8 ? parseInt(hex.slice(6, 8), 16) : 255,
    ];
  }
  return [51, 136, 255, 255]; // Default blue
}

/**
 * Shared 5-stop hex color ramps used across thematic renderers.
 */
export const COLOR_RAMPS: Record<string, string[]> = {
  viridis: ['#440154', '#3b528b', '#21918c', '#5ec962', '#fde725'],
  plasma: ['#0d0887', '#7e03a8', '#cc4778', '#f89540', '#f0f921'],
  blues: ['#eff3ff', '#bdd7e7', '#6baed6', '#3182bd', '#08519c'],
  reds: ['#fee5d9', '#fcae91', '#fb6a4a', '#de2d26', '#a50f15'],
  greens: ['#edf8e9', '#bae4b3', '#74c476', '#31a354', '#006d2c'],
  oranges: ['#feedde', '#fdbe85', '#fd8d3c', '#e6550d', '#a63603'],
  purples: ['#f2f0f7', '#cbc9e2', '#9e9ac8', '#756bb1', '#54278f'],
  ylorrd: ['#ffffb2', '#fecc5c', '#fd8d3c', '#f03b20', '#bd0026'],
  rdbu: ['#b2182b', '#ef8a62', '#f7f7f7', '#67a9cf', '#2166ac'],
  spectral: ['#d7191c', '#fdae61', '#ffffbf', '#abdda4', '#2b83ba'],
  teal: ['#0f172a', '#155e75', '#0891b2', '#22d3ee', '#cffafe'],
};

/**
 * Look up a named color ramp safely (immune to Object.prototype properties).
 * Returns a fresh shallow copy so caller mutations do not alter shared palettes.
 */
export function getColorRamp(
  name: unknown,
  fallback: string = 'viridis',
  ramps: Record<string, string[]> = COLOR_RAMPS,
): string[] {
  const key = typeof name === 'string' ? name.toLowerCase() : fallback;
  if (Object.prototype.hasOwnProperty.call(ramps, key)) {
    return [...ramps[key]];
  }
  if (Object.prototype.hasOwnProperty.call(ramps, fallback)) {
    return [...ramps[fallback]];
  }
  return Object.prototype.hasOwnProperty.call(ramps, 'viridis')
    ? [...ramps.viridis]
    : [...COLOR_RAMPS.viridis];
}

/**
 * Convert hex color to rgba format.
 */
export function hexToRgba(hex: string, alpha: number = 1): string {
  const result = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(hex);
  if (result) {
    const r = parseInt(result[1], 16);
    const g = parseInt(result[2], 16);
    const b = parseInt(result[3], 16);
    return `rgba(${r}, ${g}, ${b}, ${alpha})`;
  }
  return hex;
}
