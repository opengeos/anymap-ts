import { describe, expect, it, vi } from 'vitest';

vi.mock('maplibre-gl', async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>();
  class MockPopup {
    setLngLat() {
      return this;
    }
    setHTML() {
      return this;
    }
    addTo() {
      return this;
    }
    remove() {
      return this;
    }
  }
  return {
    ...actual,
    Popup: MockPopup,
    default: {
      ...(actual.default as Record<string, unknown> | undefined),
      Popup: MockPopup,
    },
  };
});

import { evaluateBandMathRgba } from '../../src/core/bandMathShader';
import {
  CORNER_POSITION_STYLES,
  createErrorBanner,
  createLayerControlPanel,
  createLegendPanel,
  normalizeCornerPosition,
} from '../../src/core/overlayUi';
import { StreamLayerInstance } from '../../src/core/streamLayer';
import { MapLibreRenderer } from '../../src/maplibre/MapLibreRenderer';
import { COLOR_RAMPS, getColorRamp, mercatorToLngLat } from '../../src/utils';

describe('PR 4 TypeScript performance and deduplication', () => {
  it('deduplicates MapLibre tooltip setHoveredFeature on repeated mousemove and clears on mouseleave', () => {
    const listeners = new Map<string, (...args: unknown[]) => void>();
    const offCalls: Array<{ event: string; layerId: string }> = [];
    const mockMap = {
      on: vi.fn((event: string, layerId: string, fn: (...args: unknown[]) => void) => {
        listeners.set(`${event}:${layerId}`, fn);
      }),
      off: vi.fn((event: string, layerId: string) => {
        offCalls.push({ event, layerId });
        listeners.delete(`${event}:${layerId}`);
      }),
    };

    const setCalls: Array<{ key: string; value: unknown }> = [];
    const mockModel = {
      get: vi.fn(() => undefined),
      set: vi.fn((key: string, value: unknown) => {
        setCalls.push({ key, value });
      }),
      save_changes: vi.fn(),
      on: vi.fn(),
      off: vi.fn(),
      send: vi.fn(),
    };

    const renderer = Object.create(MapLibreRenderer.prototype) as Record<string, unknown>;
    renderer.map = mockMap;
    renderer.model = mockModel;
    renderer.tooltipLayerHandlers = new Map();
    const hoveredEvents: unknown[] = [];
    renderer.setHoveredFeature = vi.fn((feat: unknown) => {
      hoveredEvents.push(feat);
    });

    (renderer.handleAddTooltip as (args: unknown[], kwargs: Record<string, unknown>) => void)(
      [],
      { layerId: 'cities', template: '{name}' },
    );

    const move = listeners.get('mousemove:cities');
    const leave = listeners.get('mouseleave:cities');
    expect(move).toBeTypeOf('function');
    expect(leave).toBeTypeOf('function');

    // Fire 10 mousemove events over the exact same feature -> only 1 comm update
    for (let i = 0; i < 10; i++) {
      move!({
        lngLat: { lng: -122.4 + i * 0.0001, lat: 37.8 },
        features: [{ id: 42, properties: { name: 'San Francisco' } }],
      });
    }
    expect(hoveredEvents).toHaveLength(1);
    expect(hoveredEvents[0]).toEqual({
      layerId: 'cities',
      id: 42,
      properties: { name: 'San Francisco' },
    });

    // Moving to a different feature emits a new hover update
    move!({
      lngLat: { lng: -74.0, lat: 40.7 },
      features: [{ id: 99, properties: { name: 'New York' } }],
    });
    expect(hoveredEvents).toHaveLength(2);

    // Mouseleave clears hovered feature once
    leave!();
    leave!();
    expect(hoveredEvents).toHaveLength(3);
    expect(hoveredEvents[2]).toBeNull();

    // Remove tooltip cleans up both mousemove and mouseleave listeners
    (renderer.handleRemoveTooltip as (args: unknown[], kwargs: Record<string, unknown>) => void)(
      [],
      { layerId: 'cities' },
    );
    expect(offCalls).toEqual([
      { event: 'mousemove', layerId: 'cities' },
      { event: 'mouseleave', layerId: 'cities' },
    ]);
  });

  it('coalesces rapid StreamLayerInstance pushes into a single animation frame and cancels on dispose', () => {
    const origRaf = globalThis.requestAnimationFrame;
    const origCaf = globalThis.cancelAnimationFrame;

    let nextId = 1;
    const rafQueue = new Map<number, FrameRequestCallback>();
    const cancelled: number[] = [];

    globalThis.requestAnimationFrame = ((cb: FrameRequestCallback) => {
      const id = nextId++;
      rafQueue.set(id, cb);
      return id;
    }) as typeof requestAnimationFrame;
    globalThis.cancelAnimationFrame = ((id: number) => {
      cancelled.push(id);
      rafQueue.delete(id);
    }) as typeof cancelAnimationFrame;

    try {
      const onUpdate = vi.fn();
      const stream = new StreamLayerInstance({
        id: 'telemetry',
        maxFeatures: 50,
        onUpdate,
      });

      for (let i = 0; i < 5; i++) {
        stream.push({ lng: -122.4 + i * 0.01, lat: 37.8, seq: i });
      }
      // Coalesced into a single scheduled RAF
      expect(rafQueue.size).toBe(1);
      expect(onUpdate).not.toHaveBeenCalled();

      // Flush RAF -> single onUpdate carrying all 5 features
      const callbacks = Array.from(rafQueue.values());
      rafQueue.clear();
      callbacks.forEach((cb) => cb(16));
      expect(onUpdate).toHaveBeenCalledTimes(1);
      expect(onUpdate.mock.calls[0][0].features).toHaveLength(5);

      // Push then dispose before RAF fires -> cancels pending RAF and does not emit
      stream.push({ lng: -122.0, lat: 37.5 });
      expect(rafQueue.size).toBe(1);
      stream.dispose();
      expect(cancelled).toHaveLength(1);
      expect(rafQueue.size).toBe(0);
      expect(onUpdate).toHaveBeenCalledTimes(1);
    } finally {
      globalThis.requestAnimationFrame = origRaf;
      globalThis.cancelAnimationFrame = origCaf;
    }
  });

  it('evaluates band math directly on CPU without spawning a throwaway WebGL context by default', () => {
    const createElSpy = vi.spyOn(document, 'createElement');
    const res = evaluateBandMathRgba(
      {
        width: 2,
        height: 1,
        b0: new Float32Array([0.8, 0.2]),
        b1: new Float32Array([0.2, 0.8]),
      },
      { preset: 'ndvi', vmin: -1, vmax: 1 },
    );
    expect(res.usedWebGL).toBe(false);
    expect(res.rgba).toHaveLength(8);
    expect(createElSpy).not.toHaveBeenCalled();
    createElSpy.mockRestore();
  });

  it('provides safe shared overlayUi, COLOR_RAMPS, and mercatorToLngLat utilities', () => {
    expect(normalizeCornerPosition(' TOP-LEFT ', 'bottom-right')).toBe('top-left');
    expect(normalizeCornerPosition('invalid-pos', 'bottom-left')).toBe('bottom-left');
    expect(normalizeCornerPosition('manual', 'top-right', ['manual'])).toBe('manual');
    expect(CORNER_POSITION_STYLES['top-right']).toContain('right:12px');

    const legend = createLegendPanel({
      title: '<img src=x onerror=alert(1)>',
      items: [
        { label: '<b>Safe</b>', color: '#22c55e' },
        { label: 'BadColor', color: 'red;background:url(javascript:alert(1))' },
      ],
      defaultColor: '#38bdf8',
    });
    expect(legend.querySelectorAll('img')).toHaveLength(0);
    expect(legend.querySelectorAll('b')).toHaveLength(0);
    expect(legend.textContent).toContain('<img src=x onerror=alert(1)>');

    const toggled: Array<[string, boolean]> = [];
    const ctrl = createLayerControlPanel({
      layers: [{ id: 'roads', visible: true }],
      onToggle: (id, vis) => toggled.push([id, vis]),
    });
    const cb = ctrl.querySelector('input[type="checkbox"]') as HTMLInputElement;
    cb.checked = false;
    cb.dispatchEvent(new Event('change'));
    expect(toggled).toEqual([['roads', false]]);

    const emptyCtrl = createLayerControlPanel({
      layers: [],
      emptyText: 'No layers',
      onToggle: () => {},
    });
    expect(emptyCtrl.textContent).toContain('No layers');

    const banner = createErrorBanner({
      title: 'Load failed',
      message: '<script>alert(1)</script>',
      className: 'test-banner',
    });
    expect(banner.querySelectorAll('script')).toHaveLength(0);
    expect(banner.querySelector('h3')?.textContent).toBe('Load failed');
    expect(banner.querySelector('p')?.textContent).toBe('<script>alert(1)</script>');

    expect(COLOR_RAMPS.viridis).toHaveLength(5);
    expect(getColorRamp('plasma')).toEqual(COLOR_RAMPS.plasma);
    expect(getColorRamp('constructor')).toEqual(COLOR_RAMPS.viridis);

    expect(mercatorToLngLat(0, 0)).toEqual([0, 0]);
    const [clampedLng, clampedLat] = mercatorToLngLat(9e9, 9e9, true);
    expect(clampedLng).toBe(180);
    expect(clampedLat).toBeCloseTo(85.05112878, 6);
  });
});
