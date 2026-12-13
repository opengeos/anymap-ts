import { describe, it, expect, vi, beforeEach } from 'vitest';
import type { MapWidgetModel } from '../../src/types/anywidget';

function createMockModel(initial: Record<string, unknown> = {}): MapWidgetModel {
  const state: Record<string, unknown> = {
    center: [0, 0],
    zoom: 1.15,
    width: '100%',
    height: '580px',
    theme: 'dark',
    renderer: 'canvas',
    background_color: '',
    roam: true,
    title_text: '',
    subtitle_text: '',
    map_name: '',
    _js_calls: [],
    _js_events: [],
    ...initial,
  };
  const listeners = new Map<string, Set<() => void>>();
  return {
    get: <T>(k: string): T => state[k] as T,
    set: (k: string, v: unknown) => {
      state[k] = v;
      for (const cb of listeners.get(`change:${k}`) || []) cb();
    },
    save_changes: vi.fn(),
    on: (ev: string, cb: () => void) => {
      if (!listeners.has(ev)) listeners.set(ev, new Set());
      listeners.get(ev)!.add(cb);
    },
    off: (ev: string, cb?: () => void) => {
      if (!cb) listeners.delete(ev);
      else listeners.get(ev)?.delete(cb);
    },
  } as unknown as MapWidgetModel;
}

function createMockContainer(): HTMLElement {
  const el = document.createElement('div');
  el.style.width = '800px';
  el.style.height = '600px';
  document.body.appendChild(el);
  return el;
}

const mockSetOption = vi.fn();
const mockResize = vi.fn();
const mockDispose = vi.fn();
const mockOn = vi.fn();
const mockRegisterMap = vi.fn();

vi.mock('echarts/core', () => ({
  use: vi.fn(),
  registerMap: (...args: unknown[]) => mockRegisterMap(...args),
  init: vi.fn(() => ({
    setOption: mockSetOption,
    resize: mockResize,
    dispose: mockDispose,
    on: mockOn,
  })),
}));

vi.mock('echarts/charts', () => ({
  MapChart: {},
  LinesChart: {},
  EffectScatterChart: {},
  ScatterChart: {},
  HeatmapChart: {},
}));

vi.mock('echarts/components', () => ({
  GeoComponent: {},
  TooltipComponent: {},
  VisualMapComponent: {},
  TitleComponent: {},
  LegendComponent: {},
  ToolboxComponent: {},
}));

vi.mock('echarts/renderers', () => ({
  CanvasRenderer: {},
  SVGRenderer: {},
}));

import { EChartsRenderer, ECHARTS_COLOR_SCALES } from '../../src/echarts/EChartsRenderer';
import { COLOR_RAMPS } from '../../src/utils/colors';

describe('EChartsRenderer', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('exposes named color scales and mounts choropleth, flows, hubs, SVG maps, controls, and destroys cleanly', async () => {
    expect(ECHARTS_COLOR_SCALES.viridis.length).toBeGreaterThanOrEqual(5);

    const model = createMockModel({
      theme: 'dark',
      renderer: 'canvas',
      title_text: 'Global Flows',
      _js_calls: [
        {
          id: 1,
          method: 'addChoropleth',
          args: [],
          kwargs: {
            name: 'GDP',
            mapName: 'demo_world',
            valueColumn: 'gdp',
            geoJson: {
              type: 'FeatureCollection',
              features: [
                {
                  type: 'Feature',
                  properties: { name: 'Region A', gdp: 42 },
                  geometry: {
                    type: 'Polygon',
                    coordinates: [
                      [
                        [0, 0],
                        [10, 0],
                        [10, 10],
                        [0, 10],
                        [0, 0],
                      ],
                    ],
                  },
                },
              ],
            },
          },
        },
        {
          id: 2,
          method: 'addFlowLines',
          args: [],
          kwargs: {
            name: 'Routes',
            data: [{ from: [-74, 40.7], to: [0, 51.5], fromName: 'NYC', toName: 'LON' }],
          },
        },
        {
          id: 3,
          method: 'addEffectScatter',
          args: [],
          kwargs: {
            name: 'Hubs',
            data: [{ name: 'NYC', lng: -74, lat: 40.7, value: 90 }],
          },
        },
        {
          id: 4,
          method: 'addLayerControl',
          args: [],
          kwargs: { position: 'top-right' },
        },
        {
          id: 5,
          method: 'addLegend',
          args: [],
          kwargs: {
            id: 'main',
            title: 'Metrics',
            items: [{ label: 'High', color: '#38bdf8' }],
            position: 'bottom-right',
          },
        },
      ],
    });
    const el = createMockContainer();
    const renderer = new EChartsRenderer(model, el);
    await renderer.initialize();

    expect(mockRegisterMap).toHaveBeenCalled();
    expect(mockSetOption).toHaveBeenCalled();
    const lastOption = mockSetOption.mock.calls[mockSetOption.mock.calls.length - 1][0];
    expect(lastOption.geo.map).toMatch(/demo_world$/);
    expect(lastOption.series.map((s: { id: string }) => s.id)).toEqual(['GDP', 'Routes', 'Hubs']);
    expect(lastOption.visualMap).toBeDefined();
    expect(lastOption.visualMap.seriesIndex).toBe(0);
    expect(el.querySelectorAll('.anymap-echarts-panel').length).toBe(2);

    // Click forwarding
    const clickHandler = mockOn.mock.calls.find((c) => c[0] === 'click')?.[1];
    expect(clickHandler).toBeTypeOf('function');
    clickHandler({ name: 'NYC', seriesName: 'Hubs', value: [-74, 40.7, 90] });
    const events = model.get<Array<{ type: string; data: { name?: string } }>>('_js_events');
    expect(events.some((e) => e.type === 'click' && e.data.name === 'NYC')).toBe(true);

    renderer.destroy();
    expect(mockDispose).toHaveBeenCalledTimes(1);
    expect(el.querySelector('.anymap-echarts-root')).toBeNull();
  });

  it('registers SVG maps and handles visibility toggles and layer removal', async () => {
    const model = createMockModel({
      theme: 'light',
      renderer: 'svg',
      _js_calls: [
        {
          id: 1,
          method: 'addSvgMap',
          args: [],
          kwargs: {
            svg: '<svg viewBox="0 0 100 100"><rect name="Room 1" width="50" height="50"/></svg>',
            mapName: 'floor',
            name: 'Occupancy',
            data: [{ name: 'Room 1', value: 75 }],
          },
        },
        {
          id: 2,
          method: 'setVisibility',
          args: ['Occupancy', false],
          kwargs: {},
        },
      ],
    });
    const el = createMockContainer();
    const renderer = new EChartsRenderer(model, el);
    await renderer.initialize();

    expect(mockRegisterMap).toHaveBeenCalledWith(
      expect.stringMatching(/floor$/),
      expect.objectContaining({ svg: expect.stringContaining('<svg') })
    );
    const lastOption = mockSetOption.mock.calls[mockSetOption.mock.calls.length - 1][0];
    expect(lastOption.series).toEqual([]);
    renderer.destroy();
  });

  it('handles positional flyTo, relative fitBounds, stacked visualMaps, GeometryCollection, companion retirement, empty values override, pending calls, and setTitle after notMerge', async () => {
    const unitPoly = {
      type: 'FeatureCollection',
      features: [
        {
          type: 'Feature',
          properties: { name: 'Unit', value: 10 },
          geometry: {
            type: 'Polygon',
            coordinates: [
              [
                [0, 0],
                [1, 0],
                [1, 1],
                [0, 1],
                [0, 0],
              ],
            ],
          },
        },
      ],
    };

    const model = createMockModel({
      _js_calls: [
        {
          id: 1,
          method: 'registerMap',
          args: [],
          kwargs: { name: 'unit', geoJson: unitPoly },
        },
        {
          id: 2,
          method: 'addChoropleth',
          args: [],
          kwargs: { name: 'c1', geoJson: unitPoly, mapName: 'unit', data: [] },
        },
        {
          id: 3,
          method: 'addChoropleth',
          args: [],
          kwargs: {
            name: 'c2',
            mapName: 'unit',
            data: [{ name: 'Unit', value: 42 }],
          },
        },
        {
          id: 4,
          method: 'fitBounds',
          args: [[0, 0, 1, 1]],
          kwargs: {},
        },
        {
          id: 5,
          method: 'flyTo',
          args: [0.5, 0.5, 2.5],
          kwargs: {},
        },
        {
          id: 6,
          method: 'addGeoJSON',
          args: [],
          kwargs: {
            name: 'mixed',
            data: {
              type: 'FeatureCollection',
              features: [
                unitPoly.features[0],
                {
                  type: 'Feature',
                  properties: { name: 'GC' },
                  geometry: {
                    type: 'GeometryCollection',
                    geometries: [{ type: 'Point', coordinates: [0.5, 0.5] }],
                  },
                },
              ],
            },
          },
        },
        {
          id: 7,
          method: 'addGeoJSON',
          args: [],
          kwargs: { name: 'mixed', data: unitPoly },
        },
        {
          id: 8,
          method: 'setOption',
          args: [],
          kwargs: { option: { title: { text: 'Raw' } }, notMerge: true },
        },
        {
          id: 9,
          method: 'setTitle',
          args: [],
          kwargs: { title: 'AfterRaw' },
        },
      ],
    });
    const el = createMockContainer();
    const renderer = new EChartsRenderer(model, el);
    // Queue a call before initialize() to verify pendingCalls drain
    renderer.invokeMethod('addScatter', [], {
      name: 'queued-pts',
      data: [{ lng: 0.2, lat: 0.3, name: 'Q' }],
    });
    await renderer.initialize();

    const lastOption = mockSetOption.mock.calls[mockSetOption.mock.calls.length - 1][0];
    // setTitle after notMerge rebuilds managed option with new title
    expect(lastOption.title?.text).toBe('AfterRaw');
    // positional flyTo applied center and zoom
    expect(lastOption.geo?.center).toEqual([0.5, 0.5]);
    expect(lastOption.geo?.zoom).toBe(2.5);
    // empty data=[] override on c1 cleared derived value=10
    const c1Series = lastOption.series.find((s: Record<string, unknown>) => s.id === 'c1');
    expect(c1Series.data).toEqual([]);
    // two visible visualMaps are stacked vertically
    expect(Array.isArray(lastOption.visualMap)).toBe(true);
    expect(lastOption.visualMap[1].bottom).toBeGreaterThan(lastOption.visualMap[0].bottom);
    // replaced 'mixed' dataset retired its old companion 'mixed-points'
    expect(
      lastOption.series.some((s: Record<string, unknown>) => s.id === 'mixed-points')
    ).toBe(false);
    // queued pre-init call was drained
    expect(
      lastOption.series.some((s: Record<string, unknown>) => s.id === 'queued-pts')
    ).toBe(true);

    // Check fitBounds on [0, 0, 1, 1] produces zoom === 1.0 (not 20)
    const fitCall = mockSetOption.mock.calls.find(
      (call) =>
        call[0]?.geo?.center?.[0] === 0.5 &&
        call[0]?.geo?.center?.[1] === 0.5 &&
        call[0]?.geo?.zoom === 1
    );
    expect(fitCall).toBeDefined();
    renderer.destroy();
  });

  it('preserves exact ECharts color scale palettes, ordering, fallback, and isolation', async () => {
    expect(ECHARTS_COLOR_SCALES).not.toBe(COLOR_RAMPS);
    expect(Object.keys(ECHARTS_COLOR_SCALES).sort()).toEqual([
      'blues',
      'greens',
      'plasma',
      'reds',
      'spectral',
      'teal',
      'viridis',
      'ylorrd',
    ]);
    expect(ECHARTS_COLOR_SCALES.viridis).toEqual([
      '#440154',
      '#3b528b',
      '#21918c',
      '#5ec962',
      '#fde725',
    ]);
    expect(ECHARTS_COLOR_SCALES.plasma).toEqual([
      '#0d0887',
      '#7e03a8',
      '#cc4778',
      '#f89540',
      '#f0f921',
    ]);
    expect(ECHARTS_COLOR_SCALES.blues).toEqual([
      '#eff6ff',
      '#bfdbfe',
      '#60a5fa',
      '#2563eb',
      '#1e3a8a',
    ]);
    expect(ECHARTS_COLOR_SCALES.reds).toEqual([
      '#fef2f2',
      '#fecaca',
      '#f87171',
      '#dc2626',
      '#7f1d1d',
    ]);
    expect(ECHARTS_COLOR_SCALES.greens).toEqual([
      '#f0fdf4',
      '#bbf7d0',
      '#4ade80',
      '#16a34a',
      '#14532d',
    ]);
    expect(ECHARTS_COLOR_SCALES.ylorrd).toEqual([
      '#ffffcc',
      '#fed976',
      '#fd8d3c',
      '#e31a1c',
      '#800026',
    ]);
    expect(ECHARTS_COLOR_SCALES.spectral).toEqual([
      '#3288bd',
      '#66c2a5',
      '#fee08b',
      '#f46d43',
      '#d53e4f',
    ]);
    expect(ECHARTS_COLOR_SCALES.teal).toEqual([
      '#0f172a',
      '#155e75',
      '#0891b2',
      '#22d3ee',
      '#cffafe',
    ]);

    // Verify unknown ECharts palette (e.g. 'oranges') falls back to ECharts viridis,
    // while 'spectral' uses the preserved blue-to-red ECharts ordering.
    const model = createMockModel({
      _js_calls: [
        {
          id: 1,
          method: 'addChoropleth',
          args: [],
          kwargs: {
            name: 'spectral-layer',
            mapName: 'm_spec',
            valueColumn: 'v',
            cmap: 'spectral',
            geoJson: {
              type: 'FeatureCollection',
              features: [
                {
                  type: 'Feature',
                  properties: { name: 'A', v: 10 },
                  geometry: {
                    type: 'Polygon',
                    coordinates: [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]],
                  },
                },
              ],
            },
          },
        },
        {
          id: 2,
          method: 'addChoropleth',
          args: [],
          kwargs: {
            name: 'fallback-layer',
            mapName: 'm_spec',
            valueColumn: 'v',
            cmap: 'oranges',
            geoJson: {
              type: 'FeatureCollection',
              features: [
                {
                  type: 'Feature',
                  properties: { name: 'A', v: 10 },
                  geometry: {
                    type: 'Polygon',
                    coordinates: [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]],
                  },
                },
              ],
            },
          },
        },
      ],
    });
    const el = createMockContainer();
    const renderer = new EChartsRenderer(model, el);
    await renderer.initialize();

    const lastOpt = mockSetOption.mock.calls[mockSetOption.mock.calls.length - 1][0];
    const visualMaps = Array.isArray(lastOpt.visualMap)
      ? lastOpt.visualMap
      : [lastOpt.visualMap];
    expect(visualMaps[0].inRange.color).toEqual(ECHARTS_COLOR_SCALES.spectral);
    expect(visualMaps[1].inRange.color).toEqual(ECHARTS_COLOR_SCALES.viridis);
    renderer.destroy();
  });
});
