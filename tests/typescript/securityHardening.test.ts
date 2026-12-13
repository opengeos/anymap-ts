/**
 * Regression tests for PR 1 TypeScript XSS and URL allowlist hardening.
 */

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { Popup } from 'maplibre-gl';
import {
  isAllowedHttpsOrLocalhostUrl,
  sanitizeHtml,
} from '../../src/utils/html';
import { buildFeaturePopupHtml } from '../../src/gl/popupHelpers';
import { formatTooltipContent } from '../../src/deckgl/DeckGLUI';
import { MapboxRenderer } from '../../src/mapbox/MapboxRenderer';
import { MapLibreRenderer } from '../../src/maplibre/MapLibreRenderer';
import { OpenLayersRenderer } from '../../src/openlayers/OpenLayersRenderer';
import {
  CogWasmLayerManager,
  loadCogTilerWasm,
  setCogTilerWasmOverride,
} from '../../src/maplibre/cogTilerWasm';

function createPopupStub() {
  const html: string[] = [];
  const popup: Record<string, any> = {};
  popup.setLngLat = vi.fn(() => popup);
  popup.setHTML = vi.fn((h: string) => {
    html.push(h);
    return popup;
  });
  popup.addTo = vi.fn(() => popup);
  popup.remove = vi.fn(() => popup);
  const Ctor = vi.fn(function PopupStub() {
    return popup;
  });
  return { Ctor, html, popup };
}

function createMapStub() {
  const handlers = new Map<string, (e: unknown) => void>();
  return {
    handlers,
    on: vi.fn((event: string, layerOrHandler: unknown, handler?: unknown) => {
      if (typeof layerOrHandler === 'string') {
        handlers.set(`${event}:${layerOrHandler}`, handler as (e: unknown) => void);
      } else {
        handlers.set(event, layerOrHandler as (e: unknown) => void);
      }
    }),
    off: vi.fn(),
    getCanvas: () => document.createElement('canvas'),
    getContainer: () => {
      const container = document.createElement('div');
      const wrapper = document.createElement('div');
      wrapper.className = 'maplibregl-control-container';
      container.appendChild(wrapper);
      return container;
    },
  };
}

describe('sanitizeHtml URL allowlist and srcset sanitization', () => {
  it('allows safe URL schemes and strips disallowed schemes', () => {
    const safe = sanitizeHtml(
      '<a href="https://example.com/a">https</a>' +
        '<a href="mailto:test@example.com">mail</a>' +
        '<a href="tel:+1234567890">tel</a>' +
        '<a href="/relative/path">rel</a>' +
        '<a href="#section">frag</a>' +
        '<img src="data:image/png;base64,iVBORw0KGgo=">',
    );
    expect(safe).toContain('href="https://example.com/a"');
    expect(safe).toContain('href="mailto:test@example.com"');
    expect(safe).toContain('href="tel:+1234567890"');
    expect(safe).toContain('href="/relative/path"');
    expect(safe).toContain('href="#section"');
    expect(safe).toContain('src="data:image/png;base64,iVBORw0KGgo="');

    const unsafe = sanitizeHtml(
      '<a href="file:///etc/passwd">file</a>' +
        '<a href="blob:https://example.com/123">blob</a>' +
        '<a href="ftp://example.com/a">ftp</a>' +
        '<a href="//evil.example/x">proto-rel</a>' +
        '<a href="/\\evil.example/x">backslash-proto-rel</a>' +
        '<a href="/ \\evil.example/x">spaced-backslash-proto-rel</a>' +
        '<img src="data:image/svg+xml;base64,PHN2Zz4=">',
    );
    expect(unsafe).not.toContain('href=');
    expect(unsafe).not.toContain('src=');
  });

  it('preserves safe inline styles only when allowSafeStyle is enabled', () => {
    const strippedByDefault = sanitizeHtml('<b style="color:red">Hello</b>');
    expect(strippedByDefault).toBe('<b>Hello</b>');

    const preserved = sanitizeHtml(
      '<b style="color:red; font-weight:600" onclick="evil()">Hello</b>' +
        '<span style="background:url(javascript:alert(1))">BadUrl</span>' +
        '<span style="color:blue; background:url(https://evil.example/x.png)">Mixed</span>' +
        '<span style="width:expression(alert(1)); behavior:url(x.htc); -moz-binding:url(x.xml)">Legacy</span>' +
        '<span style="background:u/*x*/rl(https://evil.example)">CommentBypass</span>' +
        '<span style="background:\\75rl(https://evil.example)">EscapeBypass</span>',
      { allowSafeStyle: true },
    );
    expect(preserved).toContain('<b style="color:red; font-weight:600">Hello</b>');
    expect(preserved).not.toContain('onclick');
    expect(preserved).toContain('<span>BadUrl</span>');
    expect(preserved).toContain('<span style="color:blue">Mixed</span>');
    expect(preserved).toContain('<span>Legacy</span>');
    expect(preserved).toContain('<span>CommentBypass</span>');
    expect(preserved).toContain('<span>EscapeBypass</span>');
    expect(preserved).not.toContain('javascript:');
    expect(preserved).not.toContain('evil.example');
    expect(preserved).not.toContain('expression(');
  });

  it('sanitizes srcset candidates and strips unsafe entries', () => {
    const mixed = sanitizeHtml(
      '<img srcset="https://example.com/ok.png 1x, javascript:alert(1) 2x, data:image/svg+xml;base64,PHN2Zz4= 3x">',
    );
    expect(mixed).toContain('https://example.com/ok.png 1x');
    expect(mixed).not.toContain('javascript:');
    expect(mixed).not.toContain('svg+xml');

    const onlyBad = sanitizeHtml(
      '<img srcset="file:///etc/passwd 1x, data:image/svg+xml;base64,PHN2Zz4= 2x">',
    );
    expect(onlyBad).not.toContain('srcset');

    const safeData = sanitizeHtml(
      '<img srcset="data:image/png;base64,iVBORw0KGgo= 1x">',
    );
    expect(safeData).toContain('data:image/png;base64,iVBORw0KGgo= 1x');
  });
});

describe('isAllowedHttpsOrLocalhostUrl', () => {
  it('accepts https and loopback http URLs and rejects all others', () => {
    expect(isAllowedHttpsOrLocalhostUrl('https://esm.sh/cog-tiler-wasm@0.6.1')).toBe(true);
    expect(isAllowedHttpsOrLocalhostUrl('http://localhost:8000/plugin.js')).toBe(true);
    expect(isAllowedHttpsOrLocalhostUrl('http://127.0.0.1:8080/style.css')).toBe(true);
    expect(isAllowedHttpsOrLocalhostUrl('http://[::1]:8080/mod.js')).toBe(true);

    expect(isAllowedHttpsOrLocalhostUrl('http://example.com/plugin.js')).toBe(false);
    expect(isAllowedHttpsOrLocalhostUrl('javascript:alert(1)')).toBe(false);
    expect(isAllowedHttpsOrLocalhostUrl('data:text/javascript,alert(1)')).toBe(false);
    expect(isAllowedHttpsOrLocalhostUrl('blob:https://example.com/1')).toBe(false);
    expect(isAllowedHttpsOrLocalhostUrl('file:///tmp/plugin.js')).toBe(false);
    expect(isAllowedHttpsOrLocalhostUrl('')).toBe(false);
    expect(isAllowedHttpsOrLocalhostUrl(null)).toBe(false);
  });

  it('resolves relative plugin URLs against document.baseURI', () => {
    const baseSpy = vi
      .spyOn(document, 'baseURI', 'get')
      .mockReturnValue('https://notebook.example.org/lab/tree/index.html');
    try {
      expect(isAllowedHttpsOrLocalhostUrl('./plugin.js')).toBe(true);
      expect(isAllowedHttpsOrLocalhostUrl('../shared/plugin.css')).toBe(true);
      expect(isAllowedHttpsOrLocalhostUrl('/static/plugin.js')).toBe(true);
      expect(isAllowedHttpsOrLocalhostUrl('//evil.example/plugin.js')).toBe(false);
      expect(isAllowedHttpsOrLocalhostUrl('/\\evil.example/plugin.js')).toBe(false);
    } finally {
      baseSpy.mockRestore();
    }

    const localSpy = vi
      .spyOn(document, 'baseURI', 'get')
      .mockReturnValue('http://localhost:8888/lab');
    try {
      expect(isAllowedHttpsOrLocalhostUrl('./plugin.js')).toBe(true);
    } finally {
      localSpy.mockRestore();
    }

    const insecureSpy = vi
      .spyOn(document, 'baseURI', 'get')
      .mockReturnValue('http://insecure.example/page.html');
    try {
      expect(isAllowedHttpsOrLocalhostUrl('./plugin.js')).toBe(false);
    } finally {
      insecureSpy.mockRestore();
    }

    const fileSpy = vi
      .spyOn(document, 'baseURI', 'get')
      .mockReturnValue('file:///tmp/map.html');
    try {
      expect(isAllowedHttpsOrLocalhostUrl('./plugin.js')).toBe(false);
    } finally {
      fileSpy.mockRestore();
    }

    // Same-origin non-loopback http: is allowed (e.g. LAN Jupyter server)
    const origLocation = window.location;
    const lanBaseSpy = vi
      .spyOn(document, 'baseURI', 'get')
      .mockReturnValue('http://192.168.1.10:8888/lab/tree/nb.ipynb');
    try {
      Object.defineProperty(window, 'location', {
        value: { ...origLocation, origin: 'http://192.168.1.10:8888' },
        configurable: true,
      });
      expect(isAllowedHttpsOrLocalhostUrl('./plugin.js')).toBe(true);
      expect(isAllowedHttpsOrLocalhostUrl('http://192.168.1.10:8888/static/a.js')).toBe(true);
      expect(isAllowedHttpsOrLocalhostUrl('http://192.168.1.99:8888/static/a.js')).toBe(false);
    } finally {
      Object.defineProperty(window, 'location', {
        value: origLocation,
        configurable: true,
      });
      lanBaseSpy.mockRestore();
    }
  });
});

describe('Mapbox marker popup and tooltip escaping', () => {
  it('escapes HTML by default and sanitizes when allowHtml is true', () => {
    const popupStub = createPopupStub();
    const markerEl = document.createElement('div');
    const MarkerCtor = vi.fn(function MarkerStub() {
      return {
        setLngLat: vi.fn().mockReturnThis(),
        setPopup: vi.fn().mockReturnThis(),
        addTo: vi.fn().mockReturnThis(),
        getElement: () => markerEl,
        remove: vi.fn(),
      };
    });

    const ctx: any = {
      map: createMapStub(),
      gl: { Popup: popupStub.Ctor, Marker: MarkerCtor },
      markersMap: new Map(),
      markerGroupsMap: new Map(),
      fallbackIdCounter: 0,
      handleRemoveMarker: vi.fn(),
      attachMarkerTooltip: MapboxRenderer.prototype['attachMarkerTooltip'],
    };

    (MapboxRenderer.prototype as any).handleAddMarker.call(ctx, [0, 0], {
      popup: '<b>Hello</b><script>evil()</script>',
      tooltip: '<img src=x onerror=evil()>',
    });
    expect(popupStub.html[0]).toContain('&lt;b&gt;Hello&lt;/b&gt;');
    expect(popupStub.html[0]).not.toContain('<script>');
    expect(popupStub.html[1]).toContain('&lt;img src=x onerror=evil()&gt;');
    expect(popupStub.html[1]).not.toContain('<img');

    popupStub.html.length = 0;
    (MapboxRenderer.prototype as any).handleAddMarkers.call(ctx, [], {
      allowHtml: true,
      markers: [
        {
          lngLat: [1, 2],
          popup: '<b>Bold</b><script>evil()</script>',
          tooltip: '<span onclick="evil()">Tip</span>',
        },
      ],
    });
    expect(popupStub.html[0]).toContain('<b>Bold</b>');
    expect(popupStub.html[0]).not.toContain('<script>');
    expect(popupStub.html[1]).toContain('<span>Tip</span>');
    expect(popupStub.html[1]).not.toContain('onclick');
  });
});

describe('HTML template sanitization across renderers', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('sanitizes templates in popupHelpers and DeckGLUI while keeping safe inline styles', () => {
    const popupHtml = buildFeaturePopupHtml(
      { name: 'Site A' },
      {
        template:
          '<b style="color:red">{name}</b>' +
          '<span style="background:url(javascript:evil())">x</span>' +
          '<script>evil()</script><a href="javascript:evil()">x</a>',
      },
    );
    expect(popupHtml).toContain('<b style="color:red">Site A</b>');
    expect(popupHtml).not.toContain('<script>');
    expect(popupHtml).not.toContain('javascript:');

    const tip = formatTooltipContent(
      { picked: true, object: { properties: { name: 'Site A' } }, layer: { id: 'l' } } as any,
      '<b style="color:red">{name}</b><img src=x onerror=evil()>',
    );
    expect(tip?.content).toContain('<b style="color:red">Site A</b>');
    expect(tip?.content).not.toContain('onerror');
  });

  it('sanitizes templates in MapLibreRenderer, MapboxRenderer, and OpenLayersRenderer', () => {
    const mlStub = createPopupStub();
    vi.mocked(Popup).mockImplementation(mlStub.Ctor as any);
    const mlMap = createMapStub();
    const mlProto = MapLibreRenderer.prototype as any;

    mlProto.handleAddPopup.call({ map: mlMap }, [], {
      layerId: 'pts',
      template: '<b>{name}</b><script>evil()</script>',
    });
    mlMap.handlers.get('click:pts')!({
      features: [{ properties: { name: 'A' } }],
      lngLat: { lng: 0, lat: 0 },
    });
    expect(mlStub.html[0]).toContain('<b>A</b>');
    expect(mlStub.html[0]).not.toContain('<script>');

    mlStub.html.length = 0;
    mlProto.handleAddTooltip.call({ map: mlMap, tooltipLayerHandlers: new Map() }, [], {
      layerId: 'pts',
      template: '<span onclick="evil()">{name}</span>',
    });
    mlMap.handlers.get('mousemove:pts')!({
      features: [{ properties: { name: 'A' } }],
      lngLat: { lng: 0, lat: 0 },
    });
    expect(mlStub.html[0]).toContain('<span>A</span>');
    expect(mlStub.html[0]).not.toContain('onclick');

    const pmHtml = mlProto.buildPMTilesPopupHTML.call(
      mlProto,
      { name: 'A' },
      { template: '<i>{name}</i><iframe src="https://evil.example"></iframe>' },
    );
    expect(pmHtml).toContain('<i>A</i>');
    expect(pmHtml).not.toContain('<iframe');

    // Mapbox templates
    const mbStub = createPopupStub();
    const mbMap = createMapStub();
    const mbProto = MapboxRenderer.prototype as any;
    mbProto.handleAddPopup.call({ map: mbMap, gl: { Popup: mbStub.Ctor } }, [], {
      layerId: 'pts',
      template: '<b>{name}</b><img src=x onerror=evil()>',
    });
    mbMap.handlers.get('click:pts')!({
      features: [{ properties: { name: 'B' } }],
      lngLat: { lng: 0, lat: 0 },
    });
    expect(mbStub.html[0]).toContain('<b>B</b>');
    expect(mbStub.html[0]).not.toContain('onerror');

    const mbPm = mbProto.buildPMTilesPopupHTML.call(
      mbProto,
      { name: 'B' },
      { template: '<b>{name}</b><script>evil()</script>' },
    );
    expect(mbPm).toContain('<b>B</b>');
    expect(mbPm).not.toContain('<script>');

    // OpenLayers setupFeaturePopup template
    let clickCb: ((evt: any) => void) | null = null;
    const popupContent = document.createElement('div');
    const olLayer = {};
    const olCtx: any = {
      map: {
        on: vi.fn((ev: string, cb: (evt: any) => void) => {
          if (ev === 'click') clickCb = cb;
        }),
        forEachFeatureAtPixel: vi.fn((_px: unknown, cb: (f: any, l: any) => void) => {
          cb({ getProperties: () => ({ name: 'C' }) }, olLayer);
        }),
      },
      layersMap: new Map([['pts', olLayer]]),
      layerPopupKeys: new Map(),
      popupContent,
      popupOverlay: { setPosition: vi.fn() },
    };
    (OpenLayersRenderer.prototype as any).setupFeaturePopup.call(
      olCtx,
      'pts',
      '<b>{name}</b><script>evil()</script>',
    );
    clickCb!({ pixel: [0, 0], coordinate: [0, 0] });
    expect(popupContent.innerHTML).toContain('<b>C</b>');
    expect(popupContent.innerHTML).not.toContain('<script>');
  });
});

describe('MapLibre legend color and plugin/COG WASM URL validation', () => {
  afterEach(() => {
    setCogTilerWasmOverride(null);
  });

  it('sanitizes legend swatch color in MapLibreRenderer', () => {
    const map = createMapStub();
    const container = map.getContainer();
    map.getContainer = () => container;
    const ctx: any = {
      map,
      legendsMap: new Map(),
      handleRemoveLegend: vi.fn(),
      normalizeCornerPosition: (MapLibreRenderer.prototype as any).normalizeCornerPosition,
    };
    (MapLibreRenderer.prototype as any).handleAddLegend.call(ctx, [], {
      id: 'leg-1',
      title: 'Test',
      items: [{ label: 'Bad', color: 'red; background-image: url(https://evil.example)' }],
    });
    const legendEl = container.querySelector('#leg-1');
    expect(legendEl).not.toBeNull();
    expect(legendEl!.innerHTML).not.toContain('background-image');
    expect(legendEl!.innerHTML).toContain('rgb(136, 136, 136)');
  });

  it('rejects disallowed URLs in loadCogTilerWasm and CogWasmLayerManager', async () => {
    await expect(loadCogTilerWasm('http://evil.example/tiler.js')).rejects.toThrow(
      'disallowed URL',
    );
    await expect(loadCogTilerWasm('javascript:alert(1)')).rejects.toThrow('disallowed URL');

    const mgr = new CogWasmLayerManager(createMapStub() as any, vi.fn() as any);
    await expect(
      mgr.addLayer({
        id: 'c1',
        source: 'https://example.com/a.tif',
        cogTilerUrl: 'data:text/javascript,export{}',
      }),
    ).rejects.toThrow('disallowed URL');
  });

  it('rejects disallowed cssUrl and jsUrl in MapLibreRenderer.handleLoadPlugin', async () => {
    const errSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
    try {
      const ctx: any = {
        map: createMapStub(),
        pluginInstances: new Map(),
        removePluginDomElements: vi.fn(),
        resolveGlobalFunction: vi.fn(),
      };

      (MapLibreRenderer.prototype as any).handleLoadPlugin.call(ctx, [], {
        name: 'bad-css',
        css_url: 'javascript:alert(1)',
        js_code: 'export default function() {}',
      });
      await new Promise((r) => setTimeout(r, 20));
      expect(document.querySelector('link[data-plugin="bad-css"]')).toBeNull();
      expect(ctx.pluginInstances.has('bad-css')).toBe(false);
      expect(errSpy).toHaveBeenCalled();

      errSpy.mockClear();
      (MapLibreRenderer.prototype as any).handleLoadPlugin.call(ctx, [], {
        name: 'bad-js',
        js_url: 'http://evil.example/plugin.js',
        module: false,
      });
      await new Promise((r) => setTimeout(r, 20));
      expect(document.querySelector('script[data-plugin="bad-js"]')).toBeNull();
      expect(ctx.pluginInstances.has('bad-js')).toBe(false);
      expect(errSpy).toHaveBeenCalled();
    } finally {
      errSpy.mockRestore();
    }
  });
});
