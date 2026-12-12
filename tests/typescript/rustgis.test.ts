import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import {
  RustGISRenderer,
  buildRustGISEmbedUrl,
  parseRustGISAppUrl,
  mercatorToLngLat,
  resToZoom,
} from '../../src/rustgis/RustGISRenderer';
import type { MapWidgetModel } from '../../src/types/anywidget';

function createMockModel(initial: Record<string, unknown> = {}) {
  const state: Record<string, unknown> = {
    app_url: 'https://web.rustgis.app/',
    width: '100%',
    height: '600px',
    lang: '',
    theme: '',
    _project: JSON.stringify({
      format: 2,
      name: 'Test',
      maps: [
        {
          name: 'Map',
          layers: [],
          basemap: 'Paper',
          camera: { center: { x: 0, y: 0 }, res: 156543.03392804097, bearing: 0, pitch: 0 },
          projection: 'WebMercator',
          tiles: [],
        },
      ],
      active_map: 0,
    }),
    _js_calls: [],
    _js_events: [],
    _command_results: [],
    ...initial,
  };
  const listeners = new Map<string, Set<() => void>>();
  const model = {
    get: (k: string) => state[k],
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
  return { model, state };
}

describe('RustGISRenderer', () => {
  beforeEach(() => {
    document.body.innerHTML = '';
  });

  afterEach(() => {
    document.body.innerHTML = '';
  });

  it('validates app_url protocol and builds embed URLs', () => {
    expect(() => parseRustGISAppUrl('javascript:alert(1)')).toThrow(/http or https/i);
    const { src, origin } = buildRustGISEmbedUrl('https://web.rustgis.app/', { lang: 'de' });
    expect(origin).toBe('https://web.rustgis.app');
    expect(src).toBe('https://web.rustgis.app/?embed&lang=de');
    const bare = buildRustGISEmbedUrl('https://web.rustgis.app/');
    expect(bare.src).toBe('https://web.rustgis.app/?embed');

    const [lng, lat] = mercatorToLngLat(0, 0);
    expect(lng).toBeCloseTo(0, 5);
    expect(lat).toBeCloseTo(0, 5);
    expect(resToZoom(156543.03392804097)).toBeCloseTo(0, 3);
  });

  it('bridges ready handshake, project sync without echo, and ui.* commands', async () => {
    const el = document.createElement('div');
    document.body.appendChild(el);
    const { model, state } = createMockModel({
      theme: 'dark',
      _js_calls: [{ id: 1, method: 'runCommand', args: ['ui.pane.contents'], kwargs: { params: { visible: true } } }],
    });

    const renderer = new RustGISRenderer(model, el);
    await renderer.initialize();

    const iframe = el.querySelector('iframe') as HTMLIFrameElement;
    expect(iframe).not.toBeNull();
    expect(iframe.src).toBe('https://web.rustgis.app/?embed');
    expect(iframe.allow).not.toContain('clipboard-read');

    const posted: Array<{ msg: unknown; origin: string }> = [];
    const fakeWin = {
      postMessage: (msg: unknown, origin: string) => posted.push({ msg, origin }),
    };
    Object.defineProperty(iframe, 'contentWindow', { value: fakeWin, configurable: true });

    // Simulate ready message from RustGIS iframe
    window.dispatchEvent(
      new MessageEvent('message', {
        data: { rustgis: 'ready' },
        origin: 'https://web.rustgis.app',
        source: fakeWin as unknown as Window,
      }),
    );

    // Should have posted initial project, initial theme, and queued ui.pane.contents
    expect(posted.length).toBe(3);
    expect((posted[0].msg as Record<string, unknown>).rustgis).toBe('project');
    expect((posted[1].msg as Record<string, unknown>).command).toBe('ui.theme');
    expect((posted[1].msg as Record<string, unknown>).params).toEqual({ dark: true });
    expect((posted[2].msg as Record<string, unknown>).command).toBe('ui.pane.contents');

    // Inbound project update from RustGIS updates model & camera without echoing back
    const updatedProj = JSON.stringify({
      format: 2,
      name: 'Edited',
      maps: [
        {
          name: 'Map',
          layers: [],
          basemap: 'Paper',
          camera: { center: { x: 0, y: 0 }, res: 156543.03392804097 / 16, bearing: 0, pitch: 0 },
          projection: 'WebMercator',
          tiles: [],
        },
      ],
      active_map: 0,
    });
    window.dispatchEvent(
      new MessageEvent('message', {
        data: { rustgis: 'project', text: updatedProj },
        origin: 'https://web.rustgis.app',
        source: fakeWin as unknown as Window,
      }),
    );

    expect(state._project).toBe(updatedProj);
    expect(state.current_zoom).toBeCloseTo(4, 2);
    expect(posted.length).toBe(3); // Must NOT echo back

    // Inbound command result is recorded
    window.dispatchEvent(
      new MessageEvent('message', {
        data: { rustgis: 'result', id: 1, ok: true, value: { visible: true } },
        origin: 'https://web.rustgis.app',
        source: fakeWin as unknown as Window,
      }),
    );
    expect((state._command_results as unknown[]).length).toBe(1);

    renderer.destroy();
    expect(el.querySelector('iframe')).toBeNull();
  });
});
