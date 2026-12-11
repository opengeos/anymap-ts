/**
 * Tests for the MapLibre 5 transform shim used by the three.js plugin.
 */
import { describe, it, expect } from 'vitest';
import type { Map as MapLibreMap } from 'maplibre-gl';
import {
  computeLegacyTransform,
  installLegacyTransformShim,
} from '../../src/maplibre/legacyTransformShim';

/** A map stub exposing only the public camera API the shim reads. */
function stubMap(painter: Record<string, unknown> | undefined = {}): MapLibreMap {
  return {
    painter,
    getCanvas: () => ({ clientWidth: 800, clientHeight: 600, width: 1600, height: 1200 }),
    getVerticalFieldOfView: () => 36.87,
    getPitch: () => 0,
    getBearing: () => 15,
    getZoom: () => 3,
    getPadding: () => ({ top: 40, bottom: 0, left: 20, right: 0 }),
    getCenter: () => ({ lng: -100, lat: 40 }),
    getCenterElevation: () => 0,
  } as unknown as MapLibreMap;
}

describe('computeLegacyTransform', () => {
  it('derives MapLibre 5 fields from the public camera API', () => {
    const t = computeLegacyTransform(stubMap());
    expect(t.width).toBe(800);
    expect(t.height).toBe(600);
    expect(t.scale).toBe(8);
    expect(t.worldSize).toBe(4096);
    expect(t.bearing).toBe(15);
    expect(t.centerOffset).toEqual({ x: 10, y: 20 });
    // 0.5 / tan(fov / 2) * height
    expect(t.cameraToCenterDistance).toBeCloseTo((0.5 / Math.tan((36.87 * Math.PI) / 360)) * 600, 6);
    expect(t.farZ).toBeGreaterThan(t.cameraToCenterDistance);
  });
});

describe('installLegacyTransformShim', () => {
  it('defines painter.transform when MapLibre lacks it', () => {
    const map = stubMap();
    installLegacyTransformShim(map);
    const transform = (map as unknown as { painter: { transform: { zoom: number } } }).painter.transform;
    expect(transform.zoom).toBe(3);
  });

  it('leaves an existing transform alone', () => {
    const real = { fov: 1 };
    const map = stubMap({ transform: real });
    installLegacyTransformShim(map);
    expect((map as unknown as { painter: { transform: unknown } }).painter.transform).toBe(real);
  });

  it('patches a painter MapLibre replaces after a WebGL context restore', () => {
    const map = stubMap();
    installLegacyTransformShim(map);
    installLegacyTransformShim(map);
    const stub = map as unknown as { painter: Record<string, unknown> };

    // MapLibre assigns a fresh painter in _setupPainter, then resizes at once.
    stub.painter = {};
    expect((stub.painter.transform as { zoom: number }).zoom).toBe(3);
  });

  it('does nothing without a painter', () => {
    expect(() => installLegacyTransformShim(stubMap(undefined))).not.toThrow();
  });
});
