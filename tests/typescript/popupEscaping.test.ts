/**
 * Feature properties come from user data (GeoJSON, vector tiles), so popups
 * and tooltips built from them must escape keys and values before the HTML is
 * parsed. A property such as `<img src=x onerror=alert(1)>` must render as
 * text, not run script.
 */

import { describe, it, expect, vi, beforeEach } from 'vitest';
import { Popup } from 'maplibre-gl';
import { escapeHtml, renderSafeHtml, sanitizeHtml, sanitizeCssColor } from '../../src/utils';
import { MapLibreRenderer } from '../../src/maplibre/MapLibreRenderer';
import { MapboxRenderer } from '../../src/mapbox/MapboxRenderer';
import { LeafletRenderer } from '../../src/leaflet/LeafletRenderer';
import { createMockModel } from './helpers/mockModel';
import keplerglModule from '../../src/keplergl/index';

const PAYLOAD = '<img src=x onerror=alert(1)>';
const ESCAPED = '&lt;img src=x onerror=alert(1)&gt;';

/** Properties with a malicious value and a malicious key. */
const evilProps = () => ({ name: PAYLOAD, [`<b onmouseover=x>k</b>`]: 'v' });

function expectEscaped(html: string): void {
  expect(html).toContain(ESCAPED);
  expect(html).not.toContain('<img');
  expect(html).not.toContain('<b onmouseover');
  expect(html).toContain('&lt;b onmouseover=x&gt;k&lt;/b&gt;');
}

/** A popup stub that records the HTML handed to `setHTML`. */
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
  // Must be constructible with `new`.
  const Ctor = vi.fn(function PopupStub() {
    return popup;
  });
  return { Ctor, html };
}

/** A map stub that captures layer event handlers registered via `on`. */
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
  };
}

const featureEvent = (props: Record<string, unknown>) => ({
  features: [{ properties: props }],
  lngLat: { lng: 0, lat: 0 },
});

describe('escapeHtml', () => {
  it('escapes the five HTML-significant characters', () => {
    expect(escapeHtml(`<a href="x" title='y'>&</a>`)).toBe(
      '&lt;a href=&quot;x&quot; title=&#39;y&#39;&gt;&amp;&lt;/a&gt;'
    );
  });

  it('escapes & first so entities are not double-decoded', () => {
    expect(escapeHtml('&lt;')).toBe('&amp;lt;');
  });

  it('stringifies non-string values and maps null/undefined to empty', () => {
    expect(escapeHtml(42)).toBe('42');
    expect(escapeHtml(false)).toBe('false');
    expect(escapeHtml(null)).toBe('');
    expect(escapeHtml(undefined)).toBe('');
  });
});

describe('MapLibre feature popups and tooltips', () => {
  let stub: ReturnType<typeof createPopupStub>;
  let map: ReturnType<typeof createMapStub>;
  const proto = MapLibreRenderer.prototype as any;

  beforeEach(() => {
    stub = createPopupStub();
    vi.mocked(Popup).mockImplementation(stub.Ctor as any);
    map = createMapStub();
  });

  it('escapes keys and values in the all-properties popup table', () => {
    proto.handleAddPopup.call({ map }, [], { layerId: 'pts' });
    map.handlers.get('click:pts')!(featureEvent(evilProps()));
    expectEscaped(stub.html[0]);
  });

  it('escapes values in the selected-properties popup table', () => {
    proto.handleAddPopup.call({ map }, [], { layerId: 'pts', properties: ['name'] });
    map.handlers.get('click:pts')!(featureEvent(evilProps()));
    expect(stub.html[0]).toContain(ESCAPED);
    expect(stub.html[0]).not.toContain('<img');
  });

  it('escapes substituted values but keeps the template HTML', () => {
    proto.handleAddPopup.call({ map }, [], { layerId: 'pts', template: '<h3>{name}</h3>' });
    map.handlers.get('click:pts')!(featureEvent(evilProps()));
    expect(stub.html[0]).toContain(`<h3>${ESCAPED}</h3>`);
    expect(stub.html[0]).not.toContain('<img');
  });

  it('escapes keys and values in the tooltip', () => {
    const ctx = { map, tooltipLayerHandlers: new Map() };
    proto.handleAddTooltip.call(ctx, [], { layerId: 'pts' });
    map.handlers.get('mousemove:pts')!(featureEvent(evilProps()));
    expectEscaped(stub.html[0]);
  });

  it('escapes substituted values in the tooltip template', () => {
    const ctx = { map, tooltipLayerHandlers: new Map() };
    proto.handleAddTooltip.call(ctx, [], { layerId: 'pts', template: '<b>{name}</b>' });
    map.handlers.get('mousemove:pts')!(featureEvent(evilProps()));
    expect(stub.html[0]).toContain(`<b>${ESCAPED}</b>`);
    expect(stub.html[0]).not.toContain('<img');
  });

  it('escapes keys and values in PMTiles popups', () => {
    const html = proto.buildPMTilesPopupHTML.call(proto, evilProps(), {});
    expectEscaped(html);
  });
});

describe('Mapbox feature popups and tooltips', () => {
  const proto = MapboxRenderer.prototype as any;

  it('escapes keys and values in the popup', () => {
    const stub = createPopupStub();
    const map = createMapStub();
    proto.handleAddPopup.call({ map, gl: { Popup: stub.Ctor } }, [], { layerId: 'pts' });
    map.handlers.get('click:pts')!(featureEvent(evilProps()));
    expectEscaped(stub.html[0]);
  });

  it('escapes substituted values in the popup template', () => {
    const stub = createPopupStub();
    const map = createMapStub();
    proto.handleAddPopup.call({ map, gl: { Popup: stub.Ctor } }, [], {
      layerId: 'pts',
      template: '<h3>{name}</h3>',
    });
    map.handlers.get('click:pts')!(featureEvent(evilProps()));
    expect(stub.html[0]).toContain(`<h3>${ESCAPED}</h3>`);
  });

  it('escapes keys and values in the tooltip', () => {
    const stub = createPopupStub();
    const map = createMapStub();
    const ctx = { map, gl: { Popup: stub.Ctor }, tooltipLayerHandlers: new Map() };
    proto.handleAddTooltip.call(ctx, [], { layerId: 'pts' });
    map.handlers.get('mousemove:pts')!(featureEvent(evilProps()));
    expectEscaped(stub.html[0]);
  });

  it('escapes keys and values in PMTiles popups', () => {
    expectEscaped(proto.buildPMTilesPopupHTML.call(proto, evilProps(), {}));
  });
});

describe('Leaflet GeoJSON popups and tooltips', () => {
  const proto = LeafletRenderer.prototype as any;

  function addGeoJSON(kwargs: Record<string, unknown>) {
    const layersMap = new Map<string, any>();
    const ctx = {
      map: { addLayer: vi.fn(), fitBounds: vi.fn() },
      layersMap,
      layerControl: null,
      getDefaultStyle: () => ({}),
    };
    proto.handleAddGeoJSON.call(ctx, [], {
      name: 'evil',
      fitBounds: false,
      data: {
        type: 'FeatureCollection',
        features: [
          {
            type: 'Feature',
            geometry: { type: 'LineString', coordinates: [[0, 0], [1, 1]] },
            properties: evilProps(),
          },
        ],
      },
      ...kwargs,
    });
    const layers: any[] = [];
    layersMap.get('evil').eachLayer((l: any) => layers.push(l));
    return layers[0];
  }

  it('escapes keys and values in the popup', () => {
    const layer = addGeoJSON({ popupProperties: true });
    expectEscaped(layer.getPopup().getContent());
  });

  it('escapes the tooltip property value', () => {
    const layer = addGeoJSON({ tooltipProperty: 'name' });
    expect(layer.getTooltip().getContent()).toBe(ESCAPED);
  });
});

describe('KeplerGL dataset summary', () => {
  it('renders dataset ids as text', () => {
    const model = createMockModel({}) as any;
    const values: Record<string, unknown> = { datasets: { [PAYLOAD]: { data: {} } } };
    const get = model.get.bind(model);
    model.get = (key: string) => (key in values ? values[key] : get(key));
    const el = document.createElement('div');
    const cleanup = keplerglModule.render({ model, el });
    expect(el.innerHTML).not.toContain('<img');
    expect(el.querySelector('img')).toBeNull();
    expect(el.textContent).toContain(PAYLOAD);
    cleanup();
  });
});

describe('renderSafeHtml, sanitizeHtml, and sanitizeCssColor', () => {
  it('escapes HTML by default when allowHtml is false', () => {
    expect(renderSafeHtml('<b>Hello</b><script>alert(1)</script>')).toBe(
      '&lt;b&gt;Hello&lt;/b&gt;&lt;script&gt;alert(1)&lt;/script&gt;'
    );
  });

  it('strips scripts, iframes, event handlers, and javascript URLs when allowHtml is true', () => {
    const out = renderSafeHtml(
      '<b>Hi</b><script>alert(1)</script><img src=x onerror=alert(2)><a href="javascript:alert(3)">x</a>',
      true
    );
    expect(out).toContain('<b>Hi</b>');
    expect(out).not.toContain('<script');
    expect(out).not.toContain('onerror');
    expect(out).not.toContain('javascript:');
  });

  it('sanitizeHtml removes inline event handlers cleanly', () => {
    expect(sanitizeHtml('<div onclick="evil()">ok</div>')).toBe('<div>ok</div>');
  });

  it('sanitizeHtml blocks slash-separated attributes, entity-encoded javascript URLs, and iframes', () => {
    const slashImg = sanitizeHtml('<img/src="x"/onerror=alert(1)>');
    expect(slashImg).not.toContain('onerror');

    const slashUnquoted = sanitizeHtml('<img/src=x/onerror=alert(1)>');
    const parsed = new DOMParser().parseFromString(slashUnquoted, 'text/html');
    expect(parsed.querySelector('img')?.hasAttribute('onerror')).toBe(false);

    const unquotedJs = sanitizeHtml('<a href=javascript:alert(1)>click</a>');
    expect(unquotedJs).not.toContain('javascript:');

    const entityJs = sanitizeHtml('<a href="&#106;avascript:alert(1)">click</a>');
    expect(entityJs).not.toContain('javascript:');
    expect(entityJs).not.toContain('href=');

    const iframe = sanitizeHtml('<p>ok</p><iframe src="https://evil.example"></iframe>');
    expect(iframe).toContain('<p>ok</p>');
    expect(iframe).not.toContain('<iframe');

    const dataHtml = sanitizeHtml('<a href="data:text/html,<script>alert(1)</script>">bad</a>');
    expect(dataHtml).not.toContain('href=');
  });

  it('sanitizeCssColor allows normal colors and rejects injection payloads', () => {
    expect(sanitizeCssColor('#ff00aa')).toBe('#ff00aa');
    expect(sanitizeCssColor('rgba(10, 20, 30, 0.5)')).toBe('rgba(10, 20, 30, 0.5)');
    expect(sanitizeCssColor('red; background:url(javascript:alert(1))')).toBe('#888888');
    expect(sanitizeCssColor('red}body{background:red')).toBe('#888888');
    expect(sanitizeCssColor('"><img src=x onerror=alert(1)>')).toBe('#888888');
  });
});
