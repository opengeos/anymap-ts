/**
 * Restores `map.painter.transform` for plugins written against MapLibre 5.
 *
 * MapLibre 6 removed its internal transform. `@dvt3d/maplibre-three-plugin`
 * (used by maplibre-gl-components' 3D controls) still syncs its three.js camera
 * from `map.painter.transform`, so without it every frame throws and the map
 * stops drawing. This getter rebuilds the fields that plugin reads from
 * MapLibre 6's public camera API, with the formulas MapLibre 5 used.
 *
 * Remove once the plugin supports MapLibre 6.
 */

import type { Map as MapLibreMap } from 'maplibre-gl';

const DEG_TO_RAD = Math.PI / 180;
const TILE_SIZE = 512;

/** The MapLibre 5 transform fields the three.js plugin reads. */
export interface LegacyTransform {
  width: number;
  height: number;
  /** Vertical field of view, in degrees. */
  fov: number;
  /** Pitch, in degrees. */
  pitch: number;
  /** Bearing, in degrees. */
  bearing: number;
  zoom: number;
  scale: number;
  worldSize: number;
  center: ReturnType<MapLibreMap['getCenter']>;
  elevation: number;
  cameraToCenterDistance: number;
  farZ: number;
  /** Offset of the padded center from the canvas center, in pixels. */
  centerOffset: { x: number; y: number };
}

/**
 * Computes MapLibre 5's transform fields from a map's public camera state.
 *
 * @param map The map to read.
 * @returns The fields, computed fresh on each call.
 */
export function computeLegacyTransform(map: MapLibreMap): LegacyTransform {
  const canvas = map.getCanvas();
  const width = canvas.clientWidth || canvas.width;
  const height = canvas.clientHeight || canvas.height;
  const fov = map.getVerticalFieldOfView();
  const pitch = map.getPitch();
  const zoom = map.getZoom();
  const scale = Math.pow(2, zoom);
  const padding = map.getPadding();
  const centerOffset = {
    x: ((padding.left ?? 0) - (padding.right ?? 0)) / 2,
    y: ((padding.top ?? 0) - (padding.bottom ?? 0)) / 2,
  };

  const fovRad = fov * DEG_TO_RAD;
  const pitchRad = pitch * DEG_TO_RAD;
  const cameraToCenterDistance = (0.5 / Math.tan(fovRad / 2)) * height;

  // Distance to the furthest visible ground point, as MapLibre 5 derived farZ.
  const fovAboveCenter = fovRad * (0.5 + centerOffset.y / height);
  const groundAngle = Math.PI / 2 + pitchRad;
  const angle = Math.min(Math.max(Math.PI - groundAngle - fovAboveCenter, 0.01), Math.PI - 0.01);
  const topHalfSurfaceDistance =
    (Math.sin(fovAboveCenter) * cameraToCenterDistance) / Math.sin(angle);
  const furthestDistance =
    Math.cos(Math.PI / 2 - pitchRad) * topHalfSurfaceDistance + cameraToCenterDistance;

  return {
    width,
    height,
    fov,
    pitch,
    bearing: map.getBearing(),
    zoom,
    scale,
    worldSize: TILE_SIZE * scale,
    center: map.getCenter(),
    elevation: map.getCenterElevation(),
    cameraToCenterDistance,
    farZ: furthestDistance * 1.01,
    centerOffset,
  };
}

/**
 * Defines `map.painter.transform` when MapLibre no longer provides it.
 *
 * Does nothing on MapLibre 5, where the real transform exists.
 *
 * @param map The map to patch, right after it is created.
 */
export function installLegacyTransformShim(map: MapLibreMap): void {
  const painter = (map as unknown as { painter?: Record<string, unknown> }).painter;
  if (!painter || 'transform' in painter) return;
  Object.defineProperty(painter, 'transform', {
    configurable: true,
    get: () => computeLegacyTransform(map),
  });
}
