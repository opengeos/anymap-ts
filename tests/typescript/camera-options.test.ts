/**
 * Tests for camera method handlers (flyTo / fitBounds) in the MapLibre and
 * Leaflet renderers: a missing zoom keeps the current zoom, and explicit 0
 * values for padding and duration are preserved instead of being replaced by
 * the defaults.
 */

import { describe, it, expect, vi } from 'vitest';
import { MapLibreRenderer } from '../../src/maplibre/MapLibreRenderer';
import { LeafletRenderer } from '../../src/leaflet/LeafletRenderer';

/** Build a renderer instance without running its constructor. */
function bareRenderer<T>(proto: object, map: unknown): T {
  const renderer = Object.create(proto) as Record<string, unknown>;
  renderer.map = map;
  return renderer as T;
}

function mockMapLibreMap() {
  return {
    flyTo: vi.fn(),
    fitBounds: vi.fn(),
    getZoom: vi.fn().mockReturnValue(7),
  };
}

describe('MapLibreRenderer camera handlers', () => {
  it('flyTo with null zoom keeps the current zoom', () => {
    const map = mockMapLibreMap();
    const r = bareRenderer<any>(MapLibreRenderer.prototype, map);
    r.handleFlyTo([10, 20], { zoom: null, duration: 2000 });
    expect(map.flyTo).toHaveBeenCalledTimes(1);
    const options = map.flyTo.mock.calls[0][0];
    expect(options.center).toEqual([10, 20]);
    // MapLibre turns a null zoom into +null === 0, so it must not be passed.
    expect(options.zoom).toBeUndefined();
  });

  it('flyTo without zoom kwarg keeps the current zoom', () => {
    const map = mockMapLibreMap();
    const r = bareRenderer<any>(MapLibreRenderer.prototype, map);
    r.handleFlyTo([10, 20], { duration: 2000 });
    const options = map.flyTo.mock.calls[0][0];
    expect(options.zoom).toBeUndefined();
  });

  it('flyTo passes an explicit zoom of 0 and duration of 0', () => {
    const map = mockMapLibreMap();
    const r = bareRenderer<any>(MapLibreRenderer.prototype, map);
    r.handleFlyTo([10, 20], { zoom: 0, duration: 0 });
    const options = map.flyTo.mock.calls[0][0];
    expect(options.zoom).toBe(0);
    expect(options.duration).toBe(0);
  });

  it('fitBounds preserves padding 0 and duration 0', () => {
    const map = mockMapLibreMap();
    const r = bareRenderer<any>(MapLibreRenderer.prototype, map);
    r.handleFitBounds([[-10, -10, 10, 10]], { padding: 0, duration: 0 });
    const options = map.fitBounds.mock.calls[0][1];
    expect(options.padding).toBe(0);
    expect(options.duration).toBe(0);
  });

  it('fitBounds still uses defaults when kwargs are missing', () => {
    const map = mockMapLibreMap();
    const r = bareRenderer<any>(MapLibreRenderer.prototype, map);
    r.handleFitBounds([[-10, -10, 10, 10]], {});
    const options = map.fitBounds.mock.calls[0][1];
    expect(options.padding).toBe(50);
    expect(options.duration).toBe(1000);
  });
});

function mockLeafletMap() {
  return {
    flyTo: vi.fn(),
    fitBounds: vi.fn(),
    getZoom: vi.fn().mockReturnValue(7),
  };
}

describe('LeafletRenderer camera handlers', () => {
  it('flyTo with null zoom keeps the current zoom', () => {
    const map = mockLeafletMap();
    const r = bareRenderer<any>(LeafletRenderer.prototype, map);
    r.handleFlyTo([10, 20], { zoom: null, duration: 2000 });
    expect(map.flyTo).toHaveBeenCalledTimes(1);
    const [latlng, zoom] = map.flyTo.mock.calls[0];
    expect(latlng).toEqual([20, 10]);
    expect(zoom).toBe(7);
  });

  it('flyTo passes an explicit zoom of 0', () => {
    const map = mockLeafletMap();
    const r = bareRenderer<any>(LeafletRenderer.prototype, map);
    r.handleFlyTo([10, 20], { zoom: 0 });
    expect(map.flyTo.mock.calls[0][1]).toBe(0);
  });

  it('fitBounds preserves padding 0', () => {
    const map = mockLeafletMap();
    const r = bareRenderer<any>(LeafletRenderer.prototype, map);
    r.handleFitBounds([[-10, -10, 10, 10]], { padding: 0, duration: 1000 });
    const options = map.fitBounds.mock.calls[0][1];
    expect(options.padding).toEqual([0, 0]);
  });
});
