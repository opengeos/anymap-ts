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
});
