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

  beforeEach(async () => {
    model = createMockModel({
      center: [-122.4, 37.8],
      zoom: 10,
      width: '100%',
      height: '600px',
      bearing: 15,
      pitch: 30,
    });
    model.set('app_url', DEFAULT_GEOLIBRE_APP_URL);
    model.set('layout', 'viewer');
    model.set('maponly', false);
    model.set('theme', '');
    model.set('renderer', 'maplibre');
    model.set('project_url', '');
    model.set('project_data', {});
    model.set('initial_data', []);
    model.set('crs', '');
    model.set('plugins', []);
    model.set('extra_params', {});
    model.set('_command_results', {});
    el = document.createElement('div');
    document.body.appendChild(el);
    renderer = new GeoLibreRenderer(model, el);
    await renderer.initialize();

    const iframe = renderer.getMap()!;
    postMessageSpy = vi.fn();
    fakeContentWindow = { postMessage: postMessageSpy };
    Object.defineProperty(iframe, 'contentWindow', {
      value: fakeContentWindow,
      configurable: true,
    });
  });

  afterEach(() => {
    renderer.destroy();
    el.remove();
  });

  it('mounts an iframe with embed=1 and ignores messages from foreign origins', () => {
    const iframe = renderer.getMap()!;
    expect(iframe.tagName).toBe('IFRAME');
    expect(iframe.src).toContain('embed=1');
    expect(iframe.src).toContain('layout=viewer');
    expect(renderer.getIsMapReady()).toBe(false);

    // Foreign origin ready message must be ignored
    dispatchFromIframe({ type: 'geolibre:ready', version: '3.13.0' }, 'https://evil.example');
    expect(renderer.getIsMapReady()).toBe(false);

    // Trusted origin ready message completes handshake and sets initial view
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

  it('maps user layer names to GeoLibre layer IDs across add/opacity/remove', async () => {
    // Auto-reply to geolibre:command messages
    postMessageSpy.mockImplementation((msg: Record<string, unknown>) => {
      if (msg.type === 'geolibre:command') {
        const value = msg.method === 'addGeoJsonLayer' ? 'internal-layer-42' : null;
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

  it('stores callCommand results in _command_results', async () => {
    postMessageSpy.mockImplementation((msg: Record<string, unknown>) => {
      if (msg.type === 'geolibre:command') {
        const value = msg.method === 'listLayers' ? [{ id: 'l1', name: 'roads' }] : null;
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
    model.set('_js_calls', [
      {
        id: 1,
        method: 'callCommand',
        args: [],
        kwargs: { method: 'listLayers', params: {}, callKey: 'layers' },
      },
    ]);
    model.trigger('change:_js_calls');

    await (renderer as unknown as { flushCallQueue(): Promise<void> }).flushCallQueue();
    expect(model.get('_command_results')).toEqual({
      layers: [{ id: 'l1', name: 'roads' }],
    });
  });
});
