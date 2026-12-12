/**
 * Declarations for non-TypeScript imports that esbuild handles.
 */

// Stylesheets imported for their side effect (esbuild's css loader).
declare module '*.css';
declare module 'cesium-widgets-css';

// MapLibre's worker script, inlined as text via `with { type: 'text' }`.
declare module 'maplibre-gl/dist/maplibre-gl-worker.mjs' {
  const source: string;
  export default source;
}

declare module 'd3-geo-projection' {
  import type { GeoProjection } from 'd3-geo';
  export function geoRobinson(): GeoProjection;
  export function geoWinkel3(): GeoProjection;
  export function geoMollweide(): GeoProjection;
  export function geoEckert4(): GeoProjection;
  export function geoSinusoidal(): GeoProjection;
  export function geoKavrayskiy7(): GeoProjection;
  export function geoHammer(): GeoProjection;
  export function geoInterruptedHomolosine(): GeoProjection;
}
