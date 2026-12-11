/**
 * Tests for GeoLibreRenderer and embed URL construction.
 */

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import {
  GeoLibreRenderer,
  DEFAULT_GEOLIBRE_APP_URL,
  buildGeoLibreEmbedUrl,
  parseGeoLibreAppUrl,
} from '../../src/geolibre/GeoLibreRenderer';
import { createMockModel, MockModel } from './helpers/mockModel';

describe('GeoLibre embed URL helpers', () => {
  it('builds default embed URL with embed=1 and welcome=0', () => {
    const { src, origin } = buildGeoLibreEmbedUrl(DEFAULT_GEOLIBRE_APP_URL, {});
    const parsed = new URL(src);
    expect(origin).toBe('https://web.geolibre.app');
    expect(parsed.searchParams.get('embed')).toBe('1');
    expect(parsed.searchParams.get('welcome')).toBe('0');
  });

  it('includes layout, maponly, theme, crs, plugins, data, project, and extraParams', () => {
    const { src } = buildGeoLibreEmbedUrl('https://gis.example.org/app/', {
      projectUrl: 'https://share.geolibre.app/demo.geolibre.json',
      initialData: ['https://example.org/a.geojson', 'https://example.org/b.tif'],
      layout: 'viewer',
      maponly: true,
      theme: 'dark',
      crs: 'EPSG:32632',
      plugins: ['swipe', 'graticule'],
      extraParams: { toolbar: 'none', draw: true, embed: '0' },
    });
    const parsed = new URL(src);
    expect(parsed.origin).toBe('https://gis.example.org');
    expect(parsed.searchParams.get('embed')).toBe('1');
    expect(parsed.searchParams.get('url')).toBe('https://share.geolibre.app/demo.geolibre.json');
    expect(parsed.searchParams.getAll('data')).toEqual([
      'https://example.org/a.geojson',
      'https://example.org/b.tif',
    ]);
    expect(parsed.searchParams.get('layout')).toBe('viewer');
    expect(parsed.searchParams.get('maponly')).toBe('1');
    expect(parsed.searchParams.get('theme')).toBe('dark');
    expect(parsed.searchParams.get('crs')).toBe('EPSG:32632');
    expect(parsed.searchParams.get('plugin')).toBe('swipe,graticule');
    expect(parsed.searchParams.get('toolbar')).toBe('none');
    expect(parsed.searchParams.get('draw')).toBe('1');
  });

  it('rejects non-http(s) URLs such as javascript: or data:', () => {
    expect(() => parseGeoLibreAppUrl('javascript:alert(1)')).toThrow(/http or https/);
    expect(() => parseGeoLibreAppUrl('data:text/html,<script>alert(1)</script>')).toThrow(
      /http or https/,
    );
  });
});

describe('GeoLibreRenderer', () => {
  let model: MockModel;
  let el: HTMLElement;
  let renderer: GeoLibreRenderer;
  let postMessageSpy: ReturnType<typeof vi.fn>;
  let fakeContentWindow: { postMessage: ReturnType<typeof vi.fn> };

  function dispatchFromIframe(data: unknown, origin = 'https://web.geolibre.app') {
    window.dispatchEvent(
      new MessageEvent('message', {
        data,
        origin,
        source: fakeContentWindow as unknown as MessageEventSource,
      }),
    );
  }

  function configureModel(overrides: Record<string, unknown> = {}) {
    model = createMockModel({
      center: [-122.4, 37.8],
      zoom: 10,
      width: '100%',
      height: '600px',
      bearing: 15,
      pitch: 30,
    });
    const defaults: Record<string, unknown> = {
      app_url: DEFAULT_GEOLIBRE_APP_URL,
      layout: 'viewer',
      maponly: false,
      theme: '',
      renderer: 'maplibre',
      project_url: '',
      project_data: {},
      initial_data: [],
      crs: '',
      plugins: [],
      extra_params: {},
      _initial_view: {},
      _command_results: {},
    };
    for (const [k, v] of Object.entries({ ...defaults, ...overrides })) {
      model.set(k, v);
    }
  }

  async function mountRenderer(overrides: Record<string, unknown> = {}) {
    if (renderer) {
      renderer.destroy();
    }
    configureModel(overrides);
    renderer = new GeoLibreRenderer(model, el);
    await renderer.initialize();

    const iframe = renderer.getMap()!;
    postMessageSpy = vi.fn();
    fakeContentWindow = { postMessage: postMessageSpy };
    Object.defineProperty(iframe, 'contentWindow', {
      value: fakeContentWindow,
      configurable: true,
    });
  }

  beforeEach(async () => {
    el = document.createElement('div');
    document.body.appendChild(el);
    await mountRenderer();
  });

  afterEach(() => {
    renderer.destroy();
    el.remove();
    vi.restoreAllMocks();
  });

  it('mounts an iframe with embed=1 and ignores messages from foreign origins', () => {
    const iframe = renderer.getMap()!;
    expect(iframe.tagName).toBe('IFRAME');
    expect(iframe.src).toContain('embed=1');
    expect(iframe.src).toContain('layout=viewer');
    expect(renderer.getIsMapReady()).toBe(false);

    dispatchFromIframe({ type: 'geolibre:ready', version: '3.13.0' }, 'https://evil.example');
    expect(renderer.getIsMapReady()).toBe(false);

    dispatchFromIframe({ type: 'geolibre:ready', version: '3.13.0' });
    expect(renderer.getIsMapReady()).toBe(true);
    expect(postMessageSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        type: 'geolibre:command',
        method: 'setView',
        params: { center: [-122.4, 37.8], zoom: 10, bearing: 15, pitch: 30 },
      }),
      'https://web.geolibre.app',
    );
  });

  it('completes handshake on URL startup data and applies explicit view after layer-change', async () => {
    await mountRenderer({
      initial_data: ['https://example.org/places.geojson'],
      _initial_view: { center: [-122.4, 37.8], zoom: 12 },
    });

    dispatchFromIframe({ type: 'geolibre:ready', version: '3.13.0' });
    // Sends non-mutating getView immediately to complete embedHost handshake
    expect(postMessageSpy).toHaveBeenCalledWith(
      expect.objectContaining({ type: 'geolibre:command', method: 'getView' }),
      'https://web.geolibre.app',
    );

    postMessageSpy.mockClear();
    dispatchFromIframe({
      type: 'geolibre:event',
      event: 'layer-change',
      payload: { layerIds: ['places'] },
    });
    expect(postMessageSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        type: 'geolibre:command',
        method: 'setView',
        params: { center: [-122.4, 37.8], zoom: 12 },
      }),
      'https://web.geolibre.app',
    );
  });

  it('sends single-axis flyTo on center/zoom trait changes', () => {
    dispatchFromIframe({ type: 'geolibre:ready', version: '3.13.0' });
    postMessageSpy.mockClear();

    model.set('center', [-73.98, 40.75]);
    model.trigger('change:center');
    expect(postMessageSpy).toHaveBeenLastCalledWith(
      expect.objectContaining({
        type: 'geolibre:command',
        method: 'flyTo',
        params: { center: [-73.98, 40.75] },
      }),
      'https://web.geolibre.app',
    );

    model.set('zoom', 14);
    model.trigger('change:zoom');
    expect(postMessageSpy).toHaveBeenLastCalledWith(
      expect.objectContaining({
        type: 'geolibre:command',
        method: 'flyTo',
        params: { zoom: 14 },
      }),
      'https://web.geolibre.app',
    );
  });

  it('maps user layer names to GeoLibre layer IDs across add/opacity/remove and translates tile zoom keys', async () => {
    postMessageSpy.mockImplementation((msg: Record<string, unknown>) => {
      if (msg.type === 'geolibre:command') {
        const value = msg.method === 'addGeoJsonLayer' ? 'internal-layer-42' : 'tile-7';
        queueMicrotask(() => {
          dispatchFromIframe({
            type: 'geolibre:result',
            requestId: msg.requestId,
            ok: true,
            value,
          });
        });
      }
    });

    dispatchFromIframe({ type: 'geolibre:ready', version: '3.13.0' });
    postMessageSpy.mockClear();

    const fc = { type: 'FeatureCollection', features: [] };
    model.set('_js_calls', [
      { id: 1, method: 'addGeoJSON', args: [], kwargs: { name: 'cities', data: fc } },
      { id: 2, method: 'setOpacity', args: ['cities', 0.5], kwargs: {} },
      { id: 3, method: 'removeLayer', args: ['cities'], kwargs: {} },
      {
        id: 4,
        method: 'addTileLayer',
        args: [],
        kwargs: {
          name: 'osm',
          url: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
          minZoom: 5,
          maxZoom: 12,
        },
      },
    ]);
    model.trigger('change:_js_calls');

    await (renderer as unknown as { flushCallQueue(): Promise<void> }).flushCallQueue();

    const calls = postMessageSpy.mock.calls.map(([payload]) => payload);
    expect(calls).toEqual([
      expect.objectContaining({
        type: 'geolibre:command',
        method: 'addGeoJsonLayer',
        params: { name: 'cities', geojson: fc },
      }),
      expect.objectContaining({
        type: 'geolibre:command',
        method: 'setOpacity',
        params: { layerId: 'internal-layer-42', opacity: 0.5 },
      }),
      expect.objectContaining({
        type: 'geolibre:command',
        method: 'removeLayer',
        params: { layerId: 'internal-layer-42' },
      }),
      expect.objectContaining({
        type: 'geolibre:command',
        method: 'addTileLayer',
        params: {
          name: 'osm',
          url: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
          options: { minzoom: 5, maxzoom: 12 },
        },
      }),
    ]);
  });

  it('resolves GeoJSON URL stubs before calling addGeoJsonLayer', async () => {
    const resolved = { type: 'FeatureCollection', features: [] };
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify(resolved), { status: 200 }),
    );
    postMessageSpy.mockImplementation((msg: Record<string, unknown>) => {
      if (msg.type === 'geolibre:command') {
        queueMicrotask(() => {
          dispatchFromIframe({
            type: 'geolibre:result',
            requestId: msg.requestId,
            ok: true,
            value: 'geo-99',
          });
        });
      }
    });

    dispatchFromIframe({ type: 'geolibre:ready', version: '3.13.0' });
    postMessageSpy.mockClear();

    model.set('_js_calls', [
      {
        id: 1,
        method: 'addGeoJSON',
        args: [],
        kwargs: {
          name: 'remote',
          data: { type: 'url', url: 'https://example.org/data.geojson' },
          fitBounds: true,
        },
      },
    ]);
    model.trigger('change:_js_calls');

    await (renderer as unknown as { flushCallQueue(): Promise<void> }).flushCallQueue();

    const calls = postMessageSpy.mock.calls.map(([payload]) => payload);
    expect(calls).toEqual([
      expect.objectContaining({
        type: 'geolibre:command',
        method: 'addGeoJsonLayer',
        params: { name: 'remote', geojson: resolved },
      }),
      expect.objectContaining({
        type: 'geolibre:command',
        method: 'zoomToLayer',
        params: { layerId: 'geo-99' },
      }),
    ]);
  });

  it('syncs click and view-change events from GeoLibre back to model traits', () => {
    dispatchFromIframe({ type: 'geolibre:ready', version: '3.13.0' });

    dispatchFromIframe({
      type: 'geolibre:event',
      event: 'view-change',
      payload: {
        center: [-122.5, 37.7],
        zoom: 12,
        bearing: 0,
        pitch: 0,
        bounds: [-123, 37, -122, 38],
      },
    });
    expect(model.get('current_center')).toEqual([-122.5, 37.7]);
    expect(model.get('current_zoom')).toBe(12);
    expect(model.get('current_bounds')).toEqual([-123, 37, -122, 38]);

    dispatchFromIframe({
      type: 'geolibre:event',
      event: 'click',
      payload: { lngLat: [-122.41, 37.77], features: [{ id: 'f1' }] },
    });
    expect(model.get('clicked')).toEqual({
      lng: -122.41,
      lat: 37.77,
      features: [{ id: 'f1' }],
    });
  });

  it('runs callCommand detached without blocking subsequent calls and stores results', async () => {
    let slowRequestId: string | null = null;
    postMessageSpy.mockImplementation((msg: Record<string, unknown>) => {
      if (msg.type === 'geolibre:command') {
        if (msg.method === 'runWhiteboxTool') {
          slowRequestId = msg.requestId as string;
        } else {
          queueMicrotask(() => {
            dispatchFromIframe({
              type: 'geolibre:result',
              requestId: msg.requestId,
              ok: true,
              value: null,
            });
          });
        }
      }
    });

    dispatchFromIframe({ type: 'geolibre:ready', version: '3.13.0' });
    postMessageSpy.mockClear();

    model.set('_js_calls', [
      {
        id: 1,
        method: 'callCommand',
        args: [],
        kwargs: { command: 'runWhiteboxTool', params: {}, callKey: 'wb', timeoutMs: 120_000 },
      },
      { id: 2, method: 'setZoom', args: [8], kwargs: {} },
    ]);
    model.trigger('change:_js_calls');

    // setZoom must be sent immediately while runWhiteboxTool is still pending
    const sentMethods = postMessageSpy.mock.calls.map(([p]) => p.method);
    expect(sentMethods).toEqual(['runWhiteboxTool', 'flyTo']);

    dispatchFromIframe({
      type: 'geolibre:result',
      requestId: slowRequestId,
      ok: true,
      value: { done: true },
    });
    await Promise.resolve();
    await Promise.resolve();
    expect(model.get('_command_results')).toEqual({ wb: { done: true } });
  });

  it('surfaces a visible error banner if the iframe never reports ready', async () => {
    const errSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
    renderer.destroy();
    configureModel();
    renderer = new GeoLibreRenderer(model, el);
    (renderer as unknown as { readyTimeoutMs: number }).readyTimeoutMs = 20;
    await renderer.initialize();

    await new Promise((resolve) => setTimeout(resolve, 45));
    expect(el.querySelector('[data-geolibre-error="ready-timeout"]')).not.toBeNull();
    expect(errSpy).toHaveBeenCalledWith(expect.stringContaining('Timed out waiting for GeoLibre'));
  });
});
