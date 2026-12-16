/**
 * Comprehensive unit tests for the standalone DeckGL renderer, layer factory, and UI.
 */

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

// Capture Deck constructor calls and setProps updates without requiring a real WebGL context in jsdom
const deckInstances: Array<{
  props: Record<string, unknown>;
  setProps: ReturnType<typeof vi.fn>;
  finalize: ReturnType<typeof vi.fn>;
}> = [];

vi.mock('@deck.gl/core', async () => {
  const actual = await vi.importActual<typeof import('@deck.gl/core')>('@deck.gl/core');
  class MockDeck {
    props: Record<string, unknown>;
    setProps: ReturnType<typeof vi.fn>;
    finalize: ReturnType<typeof vi.fn>;

    constructor(props: Record<string, unknown>) {
      this.props = { ...props };
      this.setProps = vi.fn((next: Record<string, unknown>) => {
        this.props = { ...this.props, ...next };
      });
      this.finalize = vi.fn();
      deckInstances.push(this);
    }
  }
  return {
    ...actual,
    Deck: MockDeck,
  };
});

vi.mock('../../src/deckgl/styles.css', () => ({}));

import {
  DeckGLRenderer,
  createDeckLayer,
  createBasemapTileLayer,
  makeAccessor,
  expandTileUrls,
  parseColorToRgba,
  resolveCoordinateSystem,
  computeScaleBar,
  formatTooltipHtml,
} from '../../src/deckgl/index';
import { COORDINATE_SYSTEM } from '@deck.gl/core';
import type { MapWidgetModel } from '../../src/types/anywidget';

function createMockModel(initialState: Record<string, unknown> = {}): MapWidgetModel & {
  _state: Record<string, unknown>;
  _listeners: Map<string, Array<(...args: unknown[]) => void>>;
  trigger: (event: string, ...args: unknown[]) => void;
} {
  const state: Record<string, unknown> = {
    center: [-122.4, 37.8],
    zoom: 10,
    pitch: 0,
    bearing: 0,
    min_zoom: 0,
    max_zoom: 20,
    min_pitch: 0,
    max_pitch: 85,
    width: '100%',
    height: '600px',
    view_type: 'map',
    background_color: '#0d1117',
    hover_tooltip: true,
    _js_calls: [],
    _js_events: [],
    _layers: {},
    _sources: {},
    _controls: {},
    ...initialState,
  };
  const listeners = new Map<string, Array<(...args: unknown[]) => void>>();

  const model = {
    _state: state,
    _listeners: listeners,
    get(key: string) {
      return state[key];
    },
    set(key: string, value: unknown) {
      state[key] = value;
    },
    save_changes: vi.fn(),
    send: vi.fn(),
    on(event: string, callback: (...args: unknown[]) => void) {
      if (!listeners.has(event)) listeners.set(event, []);
      listeners.get(event)!.push(callback);
    },
    off(event: string, callback?: (...args: unknown[]) => void) {
      if (!callback) {
        listeners.delete(event);
      } else {
        const list = listeners.get(event);
        if (list) listeners.set(event, list.filter((cb) => cb !== callback));
      }
    },
    trigger(event: string, ...args: unknown[]) {
      const list = listeners.get(event) || [];
      for (const cb of list.slice()) {
        cb(...args);
      }
    },
  };
  return model as unknown as ReturnType<typeof createMockModel>;
}

function sendCall(
  model: ReturnType<typeof createMockModel>,
  id: number,
  method: string,
  args: unknown[] = [],
  kwargs: Record<string, unknown> = {},
): void {
  model.trigger('msg:custom', {
    type: 'js_call',
    call: { id, method, args, kwargs },
  });
}

describe('DeckGLLayerFactory helpers', () => {
  it('resolves coordinate system names to deck.gl COORDINATE_SYSTEM constants', () => {
    expect(resolveCoordinateSystem('CARTESIAN')).toBe(COORDINATE_SYSTEM.CARTESIAN);
    expect(resolveCoordinateSystem('meter-offsets')).toBe(COORDINATE_SYSTEM.METER_OFFSETS);
    expect(resolveCoordinateSystem('LNGLAT')).toBe(COORDINATE_SYSTEM.LNGLAT);
    expect(resolveCoordinateSystem('LNGLAT_OFFSETS')).toBe(COORDINATE_SYSTEM.LNGLAT_OFFSETS);
    expect(resolveCoordinateSystem(2)).toBe(2);
    expect(resolveCoordinateSystem('unknown')).toBeUndefined();
  });

  it('expands {s} subdomains and removes {r} placeholders', () => {
    expect(expandTileUrls('https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png')).toEqual([
      'https://a.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png',
      'https://b.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png',
      'https://c.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png',
    ]);
    expect(expandTileUrls('https://tile.openstreetmap.org/{z}/{x}/{y}.png')).toBe(
      'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
    );
  });

  it('parses hex, rgb, rgba, and array colors', () => {
    expect(parseColorToRgba('#ff8800')).toEqual([255, 136, 0, 255]);
    expect(parseColorToRgba('#0f8')).toEqual([0, 255, 136, 255]);
    expect(parseColorToRgba('rgba(10, 20, 30, 0.5)')).toEqual([10, 20, 30, 128]);
    expect(parseColorToRgba([1, 2, 3])).toEqual([1, 2, 3, 255]);
    expect(parseColorToRgba([1, 2, 3, 4])).toEqual([1, 2, 3, 4]);
  });

  it('resolves string accessors for flat objects and GeoJSON Feature properties', () => {
    const elevAccessor = makeAccessor('elevation', 'elevation');
    expect(elevAccessor({ elevation: 250 })).toBe(250);
    expect(
      elevAccessor({
        type: 'Feature',
        geometry: { type: 'Polygon', coordinates: [] },
        properties: { elevation: 500 },
      }),
    ).toBe(500);

    const coordAccessor = makeAccessor('coordinates', 'coordinates');
    expect(
      coordAccessor({
        type: 'Feature',
        geometry: { type: 'Point', coordinates: [-122.4, 37.8] },
        properties: {},
      }),
    ).toEqual([-122.4, 37.8]);
  });

  it('creates native TileLayer basemaps and all major DeckGL layer types', () => {
    const basemap = createBasemapTileLayer(
      'basemap-osm',
      'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
    );
    expect(basemap.id).toBe('basemap-osm');
    expect((basemap.props as any).loadOptions).toEqual({
      core: { fetch: { referrerPolicy: 'strict-origin-when-cross-origin' } },
    });

    const customPolicyBasemap = createBasemapTileLayer(
      'basemap-private',
      'https://tiles.example.com/{z}/{x}/{y}.png',
      { referrerPolicy: 'no-referrer' },
    );
    expect((customPolicyBasemap.props as any).loadOptions).toEqual({
      core: { fetch: { referrerPolicy: 'no-referrer' } },
    });

    const scatter = createDeckLayer('ScatterplotLayer', {
      id: 'pts',
      data: [{ coordinates: [-122.4, 37.8], radius: 10 }],
      getPosition: 'coordinates',
      getRadius: 'radius',
    });
    expect(scatter?.id).toBe('pts');

    const geojson = createDeckLayer('GeoJsonLayer', {
      id: 'gj',
      data: { type: 'FeatureCollection', features: [] },
      extruded: true,
      getElevation: 'elevation',
    });
    expect(geojson?.id).toBe('gj');

    const icon = createDeckLayer('IconLayer', {
      id: 'icons',
      data: [{ coordinates: [-122.4, 37.8] }],
    });
    expect(icon?.id).toBe('icons');
    expect((icon?.props as Record<string, unknown>).iconMapping).toHaveProperty('marker');

    const pc = createDeckLayer('PointCloudLayer', {
      id: 'pc',
      data: [{ position: [0, 0, 1] }],
      coordinateSystem: 'CARTESIAN',
    });
    expect((pc?.props as Record<string, unknown>).coordinateSystem).toBe(
      COORDINATE_SYSTEM.CARTESIAN,
    );

    expect(createDeckLayer('NonExistentLayer', { id: 'bad' })).toBeNull();
  });
});

describe('DeckGLUI helpers', () => {
  it('computes metric and imperial scale bars', () => {
    const metric = computeScaleBar(37.8, 10, 100, 'metric');
    expect(metric.label).toMatch(/(m|km)$/);
    expect(metric.widthPx).toBeGreaterThanOrEqual(24);
    expect(metric.widthPx).toBeLessThanOrEqual(100);

    const imperial = computeScaleBar(37.8, 10, 100, 'imperial');
    expect(imperial.label).toMatch(/(ft|mi)$/);
  });

  it('escapes HTML in auto-generated and template tooltips', () => {
    const info = {
      picked: true,
      x: 50,
      y: 60,
      layer: { id: '<b>bad</b>' },
      object: {
        properties: {
          name: '<script>alert(1)</script>',
          score: 42,
        },
      },
    } as never;

    const autoHtml = formatTooltipHtml(info, true);
    expect(autoHtml).toContain('&lt;script&gt;alert(1)&lt;/script&gt;');
    expect(autoHtml).not.toContain('<script>');
    expect(autoHtml).toContain('&lt;b&gt;bad&lt;/b&gt;');

    const tplHtml = formatTooltipHtml(info, 'Name: {name} ({score})');
    expect(tplHtml).toBe('Name: &lt;script&gt;alert(1)&lt;/script&gt; (42)');
  });
});

describe('DeckGLRenderer standalone integration', () => {
  let container: HTMLDivElement;

  beforeEach(() => {
    deckInstances.length = 0;
    container = document.createElement('div');
    document.body.appendChild(container);
  });

  afterEach(() => {
    container.remove();
  });

  it('initializes standalone Deck without MapLibre and mounts canvas host', async () => {
    const model = createMockModel({ center: [-122.4, 37.8], zoom: 11, pitch: 45, bearing: -15 });
    const renderer = new DeckGLRenderer(model, container);
    await renderer.initialize();

    expect(deckInstances).toHaveLength(1);
    const deck = deckInstances[0];
    expect(deck.props.controller).toBe(true);
    expect((deck.props.viewState as Record<string, unknown>).longitude).toBe(-122.4);
    expect((deck.props.viewState as Record<string, unknown>).latitude).toBe(37.8);
    expect((deck.props.viewState as Record<string, unknown>).zoom).toBe(11);
    expect((deck.props.viewState as Record<string, unknown>).pitch).toBe(45);
    expect((deck.props.viewState as Record<string, unknown>).bearing).toBe(-15);
    expect(container.querySelector('.anymap-deckgl-canvas-host')).not.toBeNull();

    renderer.destroy();
    expect(deck.finalize).toHaveBeenCalledTimes(1);
  });

  it('renders basemaps underneath data layers and supports visibility/opacity/removal', async () => {
    const model = createMockModel();
    const renderer = new DeckGLRenderer(model, container);
    await renderer.initialize();

    sendCall(model, 1, 'addScatterplotLayer', [], {
      id: 'scatter-1',
      data: [{ coordinates: [-122.4, 37.8], radius: 50 }],
    });
    sendCall(model, 2, 'addBasemap', ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'], {
      name: 'OSM',
      attribution: '© OpenStreetMap',
    });

    const deck = deckInstances[0];
    const layers = deck.props.layers as Array<{ id: string; props: Record<string, unknown> }>;
    // Basemap must be placed BEFORE data layers regardless of call order
    expect(layers.map((l) => l.id)).toEqual(['basemap-OSM', 'scatter-1']);

    // Visibility and opacity updates
    sendCall(model, 3, 'setDeckLayerVisibility', ['scatter-1', false]);
    const hiddenLayers = deck.props.layers as Array<{ id: string; props: Record<string, unknown> }>;
    expect(hiddenLayers[1].props.visible).toBe(false);

    sendCall(model, 4, 'setDeckLayerOpacity', ['scatter-1', 0.35]);
    const fadedLayers = deck.props.layers as Array<{ id: string; props: Record<string, unknown> }>;
    expect(fadedLayers[1].props.opacity).toBeCloseTo(0.35);

    // Update layer props
    sendCall(model, 5, 'updateDeckLayer', [], {
      id: 'scatter-1',
      radiusScale: 5,
    });
    const updatedLayers = deck.props.layers as Array<{ id: string; props: Record<string, unknown> }>;
    expect(updatedLayers[1].props.radiusScale).toBe(5);

    // Remove data layer
    sendCall(model, 6, 'removeDeckLayer', ['scatter-1']);
    expect(renderer.getLayerIds()).toEqual([]);
    expect(renderer.getBasemapIds()).toEqual(['basemap-OSM']);

    renderer.destroy();
  });

  it('supports layer control UI toggling visibility and opacity', async () => {
    const model = createMockModel();
    const renderer = new DeckGLRenderer(model, container);
    await renderer.initialize();

    sendCall(model, 1, 'addLayerControl', [], { position: 'top-right', collapsed: false });
    sendCall(model, 2, 'addBasemap', ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'], {
      name: 'OSM',
      attribution: 'OSM',
    });
    sendCall(model, 3, 'addHexagonLayer', [], {
      id: 'hex-1',
      data: [{ coordinates: [-122.4, 37.8] }],
    });

    const item = container.querySelector('[data-layer-id="hex-1"]');
    expect(item).not.toBeNull();

    const checkbox = item!.querySelector('input[type="checkbox"]') as HTMLInputElement;
    expect(checkbox.checked).toBe(true);
    checkbox.checked = false;
    checkbox.dispatchEvent(new Event('change'));

    const deck = deckInstances[0];
    const layers = deck.props.layers as Array<{ id: string; props: Record<string, unknown> }>;
    const hex = layers.find((l) => l.id === 'hex-1');
    expect(hex?.props.visible).toBe(false);

    renderer.destroy();
  });

  it('handles camera methods, fitBounds, view switching, lighting, and markers', async () => {
    const model = createMockModel();
    const renderer = new DeckGLRenderer(model, container);
    await renderer.initialize();

    sendCall(model, 1, 'flyTo', [-74.0, 40.7], { zoom: 12, pitch: 40, bearing: 25, duration: 500 });
    expect(renderer.getViewState().longitude).toBeCloseTo(-74.0);
    expect(renderer.getViewState().latitude).toBeCloseTo(40.7);
    expect(renderer.getViewState().zoom).toBe(12);
    expect(renderer.getViewState().pitch).toBe(40);
    expect(renderer.getViewState().bearing).toBe(25);

    sendCall(model, 2, 'fitBounds', [[-122.6, 37.6, -122.2, 38.0]], { padding: 40, duration: 0 });
    expect(renderer.getViewState().longitude).toBeCloseTo(-122.4, 1);
    expect(renderer.getViewState().latitude).toBeCloseTo(37.8, 1);

    sendCall(model, 3, 'setView', ['globe']);
    expect(renderer.getViewType()).toBe('globe');

    sendCall(model, 4, 'setLighting', [], { enabled: false });
    expect(deckInstances[0].props.effects).toEqual([]);

    sendCall(model, 5, 'addMarker', [-122.4, 37.8], { id: 'm1', popup: 'San Francisco' });
    const layers = deckInstances[0].props.layers as Array<{ id: string }>;
    expect(layers.some((l) => l.id === '__anymap_deckgl_markers__')).toBe(true);

    // Simulate clicking the marker to show popup and send click event
    const onClick = deckInstances[0].props.onClick as (info: unknown) => void;
    onClick({
      picked: true,
      x: 120,
      y: 140,
      coordinate: [-122.4, 37.8],
      index: 0,
      layer: { id: '__anymap_deckgl_markers__' },
      object: { id: 'm1', popup: 'San Francisco' },
    });
    const popupEl = container.querySelector('.anymap-deckgl-popup') as HTMLDivElement;
    expect(popupEl.style.display).toBe('block');
    expect(popupEl.textContent).toContain('San Francisco');

    const events = model.get('_js_events') as Array<{ type: string }>;
    expect(events.some((e) => e.type === 'click')).toBe(true);

    renderer.destroy();
  });

  it('handles generic addDeckGLLayer and static TripsLayer cleanly', async () => {
    const model = createMockModel();
    const renderer = new DeckGLRenderer(model, container);
    await renderer.initialize();

    sendCall(model, 1, 'addDeckGLLayer', [], {
      layerType: 'ArcLayer',
      id: 'arcs-generic',
      data: [{ source: [-122.4, 37.8], target: [-74.0, 40.7] }],
    });
    sendCall(model, 2, 'addTripsLayer', [], {
      id: 'trips-static',
      data: [{ waypoints: [[-122.4, 37.8], [-122.5, 37.7]], timestamps: [0, 100] }],
      animate: false,
      currentTime: 50,
    });
    sendCall(model, 3, 'setTripsTime', ['trips-static', 75]);

    expect(renderer.getLayerIds()).toEqual(['arcs-generic', 'trips-static']);
    const deck = deckInstances[0];
    const layers = deck.props.layers as Array<{ id: string; props: Record<string, unknown> }>;
    const trips = layers.find((l) => l.id === 'trips-static');
    expect(trips?.props.currentTime).toBe(75);

    renderer.destroy();
  });

  it('addresses review edge cases: distinct IDs, IconLayer auto-pack, TileLayer without data, basemap isolation, orbit rotation, and reset', async () => {
    // 1. Distinct IDs for ID-less layers in the same tick
    const l1 = createDeckLayer('ScatterplotLayer', { data: [] });
    const l2 = createDeckLayer('ScatterplotLayer', { data: [] });
    expect(l1?.id).not.toBe(l2?.id);

    // 2. IconLayer preserves auto-packing when descriptor objects with url are supplied
    const autoIcon = createDeckLayer('IconLayer', {
      id: 'auto-icons',
      data: [{ coordinates: [-122.4, 37.8], icon: { url: 'https://example.com/a.png', width: 32, height: 32 } }],
    });
    expect((autoIcon?.props as Record<string, unknown>).iconMapping).toEqual({});

    // 3. TileLayer with custom getTileData and no data does not throw
    const customTile = createDeckLayer('TileLayer', {
      id: 'custom-tile',
      getTileData: () => null,
    });
    expect(customTile?.id).toBe('custom-tile');

    // 4. Sub-meter scale bar displays nonzero cm/mm instead of "0 m"
    const subMeter = computeScaleBar(85, 24, 100, 'metric');
    expect(subMeter.label).not.toBe('0 m');
    expect(subMeter.label).toMatch(/(cm|mm|m)$/);

    // 5. Removing a data layer named "OSM" does not remove basemap "basemap-OSM"
    const model = createMockModel();
    const renderer = new DeckGLRenderer(model, container);
    await renderer.initialize();

    sendCall(model, 1, 'addBasemap', ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'], {
      name: 'OSM',
    });
    sendCall(model, 2, 'addScatterplotLayer', [], {
      id: 'OSM',
      data: [{ coordinates: [-122.4, 37.8] }],
    });
    sendCall(model, 3, 'removeDeckLayer', ['OSM']);
    expect(renderer.getLayerIds()).toEqual([]);
    expect(renderer.getBasemapIds()).toEqual(['basemap-OSM']);

    // 6. OrbitView rotationX / rotationOrbit + resetView restoring initial target
    sendCall(model, 4, 'setView', ['orbit']);
    sendCall(model, 5, 'setViewState', [], {
      target: [100, 50, 0],
      rotationX: 30,
      rotationOrbit: 45,
    });
    expect(renderer.getViewState().rotationX).toBe(30);
    expect(renderer.getViewState().rotationOrbit).toBe(45);
    expect(renderer.getViewState().target).toEqual([100, 50, 0]);

    sendCall(model, 6, 'resetView', [], { duration: 0 });
    expect(renderer.getViewState().target).toBeUndefined();
    expect(renderer.getViewState().rotationX).toBeUndefined();

    // 7. Removing the active popup's marker hides the popup; removing another leaves it open
    sendCall(model, 7, 'addMarker', [-122.4, 37.8], { id: 'mk1', popup: 'Popup 1' });
    sendCall(model, 8, 'addMarker', [-122.5, 37.7], { id: 'mk2' });
    const onClick = deckInstances[0].props.onClick as (info: unknown) => void;
    onClick({
      picked: true,
      x: 100,
      y: 100,
      coordinate: [-122.4, 37.8],
      index: 0,
      layer: { id: '__anymap_deckgl_markers__' },
      object: { id: 'mk1', popup: 'Popup 1' },
    });
    const popupEl = container.querySelector('.anymap-deckgl-popup') as HTMLDivElement;
    expect(popupEl.style.display).toBe('block');
    sendCall(model, 9, 'removeMarker', ['mk2']);
    expect(popupEl.style.display).toBe('block');
    sendCall(model, 10, 'removeMarker', ['mk1']);
    expect(popupEl.style.display).toBe('none');

    // 8. Tooltip text mode renders literally without HTML parsing and clears prior style overrides
    sendCall(model, 11, 'setTooltip', [{ text: '<b>Literal</b>', style: { color: 'red' } }]);
    const onHover = deckInstances[0].props.onHover as (info: unknown) => void;
    onHover({
      picked: true,
      x: 50,
      y: 50,
      layer: { id: 'test' },
      object: { name: 'A' },
    });
    const tipEl = container.querySelector('.anymap-deckgl-tooltip') as HTMLDivElement;
    expect(tipEl.textContent).toBe('<b>Literal</b>');
    expect(tipEl.querySelector('b')).toBeNull();
    expect(tipEl.style.color).toBe('red');

    sendCall(model, 12, 'setTooltip', [true]);
    onHover({
      picked: true,
      x: 50,
      y: 50,
      layer: { id: 'test' },
      object: { name: 'A' },
    });
    expect(tipEl.style.color).toBe('');

    renderer.destroy();
  });

  it('handles marker tooltips, first-person view navigation, and transition cleanup', async () => {
    const model = createMockModel({ center: [-122.4, 37.8], zoom: 10 });
    const renderer = new DeckGLRenderer(model, container);
    await renderer.initialize();

    const deck = deckInstances[0];
    const onHover = deck.props.onHover as (info: unknown) => void;
    const onViewStateChange = deck.props.onViewStateChange as (args: {
      viewState: Record<string, unknown>;
    }) => void;
    const tipEl = container.querySelector('.anymap-deckgl-tooltip') as HTMLDivElement;

    // 1. Marker hover shows marker.tooltip as plain text and hides tooltip when marker has none
    sendCall(model, 1, 'addMarker', [-122.4, 37.8], {
      id: 'mk-tip',
      tooltip: '<b>Station A</b>',
    });
    sendCall(model, 2, 'addMarker', [-122.5, 37.7], {
      id: 'mk-notip',
    });

    onHover({
      picked: true,
      x: 80,
      y: 80,
      layer: { id: '__anymap_deckgl_markers__' },
      object: {
        id: 'mk-tip',
        coordinates: [-122.4, 37.8],
        color: [51, 136, 255, 240],
        radius: 8,
        tooltip: '<b>Station A</b>',
      },
    });
    expect(tipEl.style.display).toBe('block');
    expect(tipEl.textContent).toBe('<b>Station A</b>');
    expect(tipEl.querySelector('b')).toBeNull();

    onHover({
      picked: true,
      x: 90,
      y: 90,
      layer: { id: '__anymap_deckgl_markers__' },
      object: {
        id: 'mk-notip',
        coordinates: [-122.5, 37.7],
        color: [51, 136, 255, 240],
        radius: 8,
      },
    });
    expect(tipEl.style.display).toBe('none');

    // 2. First-person view preserves position, fovy, focalDistance across interactions
    sendCall(model, 3, 'setView', ['first-person']);
    sendCall(model, 4, 'setViewState', [], {
      position: [10, 20, 5],
      fovy: 60,
      focalDistance: 2,
      pitch: 15,
      bearing: 90,
    });
    const lastFpProps = deck.setProps.mock.calls.at(-1)?.[0] as {
      viewState: Record<string, unknown>;
    };
    expect(lastFpProps.viewState.position).toEqual([10, 20, 5]);
    expect(lastFpProps.viewState.fovy).toBe(60);
    expect(lastFpProps.viewState.focalDistance).toBe(2);

    onViewStateChange({
      viewState: {
        longitude: -122.4,
        latitude: 37.8,
        position: [12, 24, 5],
        pitch: 18,
        bearing: 95,
      },
    });
    const afterDragProps = deck.setProps.mock.calls.at(-1)?.[0] as {
      viewState: Record<string, unknown>;
    };
    expect(afterDragProps.viewState.position).toEqual([12, 24, 5]);
    expect(renderer.getViewState().position).toEqual([12, 24, 5]);

    // 3. Transition props from flyTo are not persisted into subsequent pointer interactions
    sendCall(model, 5, 'setView', ['map']);
    sendCall(model, 6, 'flyTo', [-122.3, 37.7], { zoom: 12, duration: 1000 });
    const flyProps = deck.setProps.mock.calls.at(-1)?.[0] as {
      viewState: Record<string, unknown>;
    };
    expect(flyProps.viewState.transitionDuration).toBe(1000);
    expect(flyProps.viewState.transitionInterpolator).toBeDefined();

    onViewStateChange({
      viewState: {
        longitude: -122.31,
        latitude: 37.71,
        zoom: 12,
        pitch: 0,
        bearing: 0,
        transitionDuration: 1000,
        transitionInterpolator: flyProps.viewState.transitionInterpolator,
      },
    });
    const dragProps = deck.setProps.mock.calls.at(-1)?.[0] as {
      viewState: Record<string, unknown>;
    };
    expect(dragProps.viewState.transitionDuration).toBeUndefined();
    expect(dragProps.viewState.transitionInterpolator).toBeUndefined();

    // 4. Replacing a running TripsLayer with another layer type stops its animation
    const rafCallbacks: FrameRequestCallback[] = [];
    const origRaf = globalThis.requestAnimationFrame;
    const origCaf = globalThis.cancelAnimationFrame;
    globalThis.requestAnimationFrame = vi.fn((cb: FrameRequestCallback) => {
      rafCallbacks.push(cb);
      return rafCallbacks.length;
    });
    globalThis.cancelAnimationFrame = vi.fn();
    try {
      sendCall(model, 7, 'addTripsLayer', [], {
        id: 'shared-id',
        data: [{ waypoints: [[-122.4, 37.8], [-122.5, 37.7]], timestamps: [0, 100] }],
        animate: true,
        speed: 10,
      });
      expect(rafCallbacks.length).toBeGreaterThan(0);

      // Replace with a ScatterplotLayer using the same ID
      sendCall(model, 8, 'addScatterplotLayer', [], {
        id: 'shared-id',
        data: [{ coordinates: [-122.4, 37.8] }],
      });
      expect(globalThis.cancelAnimationFrame).toHaveBeenCalled();

      // Even if a stale queued rAF fires, it must not overwrite the ScatterplotLayer
      const staleCb = rafCallbacks[0];
      staleCb(performance.now() + 500);
      const finalLayers = deck.setProps.mock.calls.at(-1)?.[0]?.layers as Array<{
        id: string;
        constructor?: { name?: string };
      }>;
      const replaced = finalLayers.find((l) => l.id === 'shared-id');
      expect(replaced).toBeDefined();
      expect(replaced?.constructor?.name).toBe('ScatterplotLayer');
    } finally {
      globalThis.requestAnimationFrame = origRaf;
      globalThis.cancelAnimationFrame = origCaf;
    }

    // 5. HTML attribution markup is decoded to plain text without raw tags
    sendCall(model, 9, 'addControl', ['attribution'], { position: 'bottom-right' });
    sendCall(model, 10, 'addBasemap', ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'], {
      id: 'basemap-html-attr',
      name: 'OSM',
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    });
    const attrEl = container.querySelector('.anymap-deckgl-attribution') as HTMLDivElement;
    expect(attrEl.textContent).toContain('© OpenStreetMap contributors');
    expect(attrEl.textContent).not.toContain('<a');
    expect(attrEl.textContent).not.toContain('&copy;');

    // 6. Disabled tooltips suppress marker tooltips too
    sendCall(model, 11, 'setTooltip', [false]);
    onHover({
      picked: true,
      x: 80,
      y: 80,
      layer: { id: '__anymap_deckgl_markers__' },
      object: { id: 'mk-tip', tooltip: 'Should Stay Hidden' },
    });
    expect(tipEl.style.display).toBe('none');

    sendCall(model, 12, 'setTooltip', [{ enabled: false }]);
    onHover({
      picked: true,
      x: 80,
      y: 80,
      layer: { id: '__anymap_deckgl_markers__' },
      object: { id: 'mk-tip', tooltip: 'Still Hidden' },
    });
    expect(tipEl.style.display).toBe('none');

    // 7. Transitions are skipped for orbit/first-person views to avoid interpolator errors
    sendCall(model, 13, 'setView', ['orbit']);
    sendCall(model, 14, 'flyTo', [-122.4, 37.8], { zoom: 8, duration: 500 });
    const orbitProps = deck.setProps.mock.calls.at(-1)?.[0] as {
      viewState: Record<string, unknown>;
    };
    expect(orbitProps.viewState.transitionDuration).toBeUndefined();
    expect(orbitProps.viewState.transitionInterpolator).toBeUndefined();

    sendCall(model, 15, 'setView', ['first-person']);
    sendCall(model, 16, 'flyTo', [-122.4, 37.8], { zoom: 8, duration: 500 });
    const fpFlyProps = deck.setProps.mock.calls.at(-1)?.[0] as {
      viewState: Record<string, unknown>;
    };
    expect(fpFlyProps.viewState.transitionDuration).toBeUndefined();
    expect(fpFlyProps.viewState.transitionInterpolator).toBeUndefined();

    // 8. Remote GeoJSON fitBounds survives opacity/visibility clones before onDataLoad resolves
    sendCall(model, 17, 'setView', ['map']);
    sendCall(model, 18, 'addGeoJsonLayer', [], {
      id: 'remote-geo',
      data: 'https://example.com/data.geojson',
      fitBounds: true,
    });
    const layersBeforeOpacity = deck.setProps.mock.calls.at(-1)?.[0]?.layers as Array<{
      id: string;
      props?: { onDataLoad?: (d: unknown) => void };
    }>;
    const remoteGeoLayer = layersBeforeOpacity.find((l) => l.id === 'remote-geo');
    expect(remoteGeoLayer?.props?.onDataLoad).toBeTypeOf('function');

    // Clone layer via opacity update before data finishes loading
    sendCall(model, 19, 'setDeckLayerOpacity', ['remote-geo', 0.4]);
    const lngBeforeLoad = renderer.getViewState().longitude;
    remoteGeoLayer?.props?.onDataLoad?.({
      type: 'FeatureCollection',
      features: [
        { type: 'Feature', geometry: { type: 'Point', coordinates: [10, 20] }, properties: {} },
        { type: 'Feature', geometry: { type: 'Point', coordinates: [12, 22] }, properties: {} },
      ],
    });
    expect(renderer.getViewState().longitude).not.toBe(lngBeforeLoad);
    expect(Math.round(renderer.getViewState().longitude)).toBe(11);

    // 9. Static TripsLayer keeps seeked currentTime across updateDeckLayer
    sendCall(model, 20, 'addTripsLayer', [], {
      id: 'static-trips',
      data: [{ waypoints: [[-122.4, 37.8], [-122.5, 37.7]], timestamps: [0, 100] }],
      animate: false,
      currentTime: 0,
    });
    sendCall(model, 21, 'setTripsTime', ['static-trips', 75]);
    sendCall(model, 22, 'updateDeckLayer', [], { id: 'static-trips', getColor: '#00ff88' });
    const rebuiltLayers = deck.setProps.mock.calls.at(-1)?.[0]?.layers as Array<{
      id: string;
      props?: { currentTime?: number };
    }>;
    const rebuiltTrips = rebuiltLayers.find((l) => l.id === 'static-trips');
    expect(rebuiltTrips?.props?.currentTime).toBe(75);

    // 10. CSS hex color strings are parsed to RGBA tuples in color accessors
    const hexScatter = createDeckLayer('ScatterplotLayer', {
      id: 'hex-scatter',
      data: [{ coordinates: [-122.4, 37.8], myColor: '#00ff00' }],
      getFillColor: '#ff8800',
      getLineColor: 'myColor',
    });
    expect(hexScatter?.props.getFillColor).toEqual([255, 136, 0, 255]);
    const lineColorAccessor = hexScatter?.props.getLineColor as (d: unknown) => unknown;
    expect(lineColorAccessor({ myColor: '#00ff00' })).toEqual([0, 255, 0, 255]);

    // 11. Nested GeoJSON property objects are skipped instead of rendering [object Object]
    sendCall(model, 23, 'setTooltip', [true]);
    onHover({
      picked: true,
      x: 50,
      y: 50,
      layer: { id: 'geo' },
      object: {
        type: 'Feature',
        properties: { name: 'Park', nested: { a: 1 }, tags: ['green'] },
      },
    });
    expect(tipEl.textContent).toContain('Park');
    expect(tipEl.textContent).not.toContain('[object Object]');

    // 12. Pausing a TripsLayer cancels rAF and playTrips restarts it
    const origRaf2 = globalThis.requestAnimationFrame;
    const origCaf2 = globalThis.cancelAnimationFrame;
    let rafId = 0;
    const rafSpy = vi.fn(() => ++rafId);
    const cafSpy = vi.fn();
    globalThis.requestAnimationFrame = rafSpy;
    globalThis.cancelAnimationFrame = cafSpy;
    try {
      sendCall(model, 24, 'addTripsLayer', [], {
        id: 'pause-trips',
        data: [{ waypoints: [[-122.4, 37.8], [-122.5, 37.7]], timestamps: [0, 100] }],
        animate: true,
        speed: 10,
      });
      expect(rafSpy).toHaveBeenCalledTimes(1);
      sendCall(model, 25, 'pauseTrips', ['pause-trips']);
      expect(cafSpy).toHaveBeenCalledWith(1);
      sendCall(model, 26, 'playTrips', ['pause-trips'], { speed: 25 });
      expect(rafSpy).toHaveBeenCalledTimes(2);
    } finally {
      globalThis.requestAnimationFrame = origRaf2;
      globalThis.cancelAnimationFrame = origCaf2;
    }

    renderer.destroy();
  });

  it('removes arc and point cloud layers via removeArcLayer and removePointCloudLayer', async () => {
    const model = createMockModel();
    const container = document.createElement('div');
    document.body.appendChild(container);
    const renderer = new DeckGLRenderer(model, container);
    await renderer.initialize();

    const deck = deckInstances[deckInstances.length - 1];
    const getLayerIds = () =>
      ((deck.props.layers as Array<{ id: string }>) || []).map((l) => l.id);

    sendCall(model, 1, 'addArcLayer', [], {
      id: 'arc-1',
      data: [{ source: [-122.4, 37.8], target: [-122.3, 37.7] }],
    });
    sendCall(model, 2, 'addPointCloudLayer', [], {
      id: 'pc-1',
      data: [{ position: [-122.4, 37.8, 10] }],
    });
    expect(getLayerIds()).toContain('arc-1');
    expect(getLayerIds()).toContain('pc-1');

    sendCall(model, 3, 'removeArcLayer', ['arc-1']);
    expect(getLayerIds()).not.toContain('arc-1');
    expect(getLayerIds()).toContain('pc-1');

    sendCall(model, 4, 'removePointCloudLayer', ['pc-1']);
    expect(getLayerIds()).not.toContain('pc-1');

    renderer.destroy();
    container.remove();
  });
});
