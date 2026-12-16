import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { ArcGISRenderer, extentToLngLatBounds, xyzToArcGISTemplate } from '../../src/arcgis/ArcGISRenderer';
import { buildArcGISAssetUrls, loadArcGIS, resetArcGISLoaderCache } from '../../src/arcgis/arcgisLoader';
import type { MapWidgetModel } from '../../src/types/anywidget';
import type { ArcGISModules } from '../../src/types/arcgis';

const PRELOADED_KEY = Symbol.for('anymap-ts.arcgis.modules');

function installMockArcGIS() {
  const addedLayers: Array<{ id?: string; visible: boolean; opacity: number; props: Record<string, unknown> }> = [];
  const graphics: unknown[] = [];
  const uiAdded: Array<{ widget: unknown; position?: string }> = [];
  const viewListeners: Record<string, (e: Record<string, unknown>) => void> = {};
  const watchHandlers: Record<string, (v: unknown) => void> = {};
  const goToCalls: unknown[] = [];
  let viewDestroyed = false;

  const esriConfig: { apiKey?: string; portalUrl?: string } = {};

  class MockLayer {
    id?: string;
    title?: string;
    visible: boolean;
    opacity: number;
    props: Record<string, unknown>;
    constructor(props: Record<string, unknown>) {
      this.props = props;
      this.id = props.id as string | undefined;
      this.title = props.title as string | undefined;
      this.visible = props.visible !== false;
      this.opacity = typeof props.opacity === 'number' ? props.opacity : 1;
    }
    when() {
      return Promise.resolve(this);
    }
  }

  class MockGraphicsLayer extends MockLayer {
    add(g: unknown) {
      graphics.push(g);
    }
    remove(g: unknown) {
      const idx = graphics.indexOf(g);
      if (idx >= 0) graphics.splice(idx, 1);
    }
    removeAll() {
      graphics.length = 0;
    }
  }

  class MockMap {
    basemap: unknown;
    ground?: unknown;
    constructor(props: Record<string, unknown>) {
      this.basemap = props.basemap;
      this.ground = props.ground;
    }
    add(layer: MockLayer) {
      addedLayers.push(layer);
    }
    remove(layer: MockLayer) {
      const idx = addedLayers.indexOf(layer);
      if (idx >= 0) addedLayers.splice(idx, 1);
    }
  }

  class MockView {
    map: MockMap;
    center = { longitude: -122.4194, latitude: 37.7749 };
    zoom = 11;
    extent = { xmin: -122.5, ymin: 37.7, xmax: -122.3, ymax: 37.85 };
    ui = {
      add: (widget: unknown, position?: string) => uiAdded.push({ widget, position }),
      remove: (widget: unknown) => {
        const idx = uiAdded.findIndex((x) => x.widget === widget);
        if (idx >= 0) uiAdded.splice(idx, 1);
      },
    };
    constructor(props: Record<string, unknown>) {
      this.map = props.map as MockMap;
    }
    when() {
      return Promise.resolve(this);
    }
    goTo(target: unknown) {
      goToCalls.push(target);
      return Promise.resolve();
    }
    on(eventName: string, handler: (e: Record<string, unknown>) => void) {
      viewListeners[eventName] = handler;
      return { remove: () => { delete viewListeners[eventName]; } };
    }
    watch(prop: string, handler: (v: unknown) => void) {
      watchHandlers[prop] = handler;
      return { remove: () => { delete watchHandlers[prop]; } };
    }
    destroy() {
      viewDestroyed = true;
    }
  }

  class MockWidget {
    props: Record<string, unknown>;
    constructor(props: Record<string, unknown>) {
      this.props = props;
    }
    destroy() {}
  }

  const modules: ArcGISModules = {
    esriConfig,
    Map: MockMap as unknown as ArcGISModules['Map'],
    WebMap: MockMap as unknown as ArcGISModules['WebMap'],
    WebScene: MockMap as unknown as ArcGISModules['WebScene'],
    MapView: MockView as unknown as ArcGISModules['MapView'],
    SceneView: MockView as unknown as ArcGISModules['SceneView'],
    GeoJSONLayer: MockLayer as unknown as ArcGISModules['GeoJSONLayer'],
    FeatureLayer: MockLayer as unknown as ArcGISModules['FeatureLayer'],
    MapImageLayer: MockLayer as unknown as ArcGISModules['MapImageLayer'],
    TileLayer: MockLayer as unknown as ArcGISModules['TileLayer'],
    WebTileLayer: MockLayer as unknown as ArcGISModules['WebTileLayer'],
    WMSLayer: MockLayer as unknown as ArcGISModules['WMSLayer'],
    VectorTileLayer: MockLayer as unknown as ArcGISModules['VectorTileLayer'],
    GraphicsLayer: MockGraphicsLayer as unknown as ArcGISModules['GraphicsLayer'],
    Graphic: MockWidget as unknown as ArcGISModules['Graphic'],
    Legend: MockWidget as unknown as ArcGISModules['Legend'],
    LayerList: MockWidget as unknown as ArcGISModules['LayerList'],
    BasemapGallery: MockWidget as unknown as ArcGISModules['BasemapGallery'],
    Search: MockWidget as unknown as ArcGISModules['Search'],
    Expand: MockWidget as unknown as ArcGISModules['Expand'],
  };

  (globalThis as unknown as Record<symbol, unknown>)[PRELOADED_KEY] = modules;
  return {
    esriConfig,
    addedLayers,
    graphics,
    uiAdded,
    viewListeners,
    watchHandlers,
    goToCalls,
    isDestroyed: () => viewDestroyed,
  };
}

function createMockModel(initial: Record<string, unknown> = {}) {
  const state: Record<string, unknown> = {
    center: [-122.4194, 37.7749],
    zoom: 11,
    width: '100%',
    height: '600px',
    basemap: 'topo-vector',
    scene: false,
    ground: '',
    theme: 'light',
    api_key: '',
    webmap_id: '',
    portal_url: '',
    sdk_version: '4.32',
    tilt: 0,
    heading: 0,
    _js_calls: [],
    _js_events: [],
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

describe('ArcGISLoader & ArcGISRenderer', () => {
  beforeEach(() => {
    resetArcGISLoaderCache();
    document.body.innerHTML = '';
    vi.stubGlobal('URL', {
      ...URL,
      createObjectURL: vi.fn(() => 'blob:mock-geojson'),
      revokeObjectURL: vi.fn(),
    });
  });

  afterEach(() => {
    resetArcGISLoaderCache();
    vi.unstubAllGlobals();
    document.body.innerHTML = '';
  });

  it('builds ArcGIS CDN URLs and translates XYZ templates', () => {
    const urls = buildArcGISAssetUrls({ version: '4.32', theme: 'dark' });
    expect(urls.scriptUrl).toBe('https://js.arcgis.com/4.32/');
    expect(urls.cssUrl).toBe('https://js.arcgis.com/4.32/esri/themes/dark/main.css');
    expect(xyzToArcGISTemplate('https://{s}.tile.osm.org/{z}/{x}/{y}.png')).toBe(
      'https://{subDomain}.tile.osm.org/{level}/{col}/{row}.png',
    );
  });

  it('initializes MapView, adds enterprise/GeoJSON layers, XSS-safe markers, widgets, and cleans up', async () => {
    const mocks = installMockArcGIS();
    const el = document.createElement('div');
    document.body.appendChild(el);

    const { model, state } = createMockModel({
      api_key: 'AAPK_TEST_KEY',
      _js_calls: [
        { id: 1, method: 'addTileLayer', args: ['https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png'], kwargs: { name: 'osm-xyz', opacity: 0.7 } },
        { id: 2, method: 'addFeatureLayer', args: ['https://services.arcgis.com/demo/FeatureServer/0'], kwargs: { name: 'parcels', definitionExpression: 'POP > 1000' } },
        { id: 3, method: 'addGeoJSON', args: [], kwargs: { name: 'cities', data: { type: 'FeatureCollection', features: [] }, fitBounds: false, popupProperties: ['name', 'population'] } },
        { id: 4, method: 'addMarker', args: [], kwargs: { id: 'm1', lng: -122.4, lat: 37.78, title: '<b>SF</b>', popup: '<img src=x onerror=alert(1)>' } },
        { id: 5, method: 'addLayerControl', args: [], kwargs: { position: 'top-right' } },
        { id: 6, method: 'addLegend', args: [], kwargs: { position: 'bottom-right' } },
        { id: 7, method: 'setOpacity', args: ['parcels', 0.4], kwargs: {} },
        { id: 8, method: 'setVisibility', args: ['parcels', false], kwargs: {} },
      ],
    });

    const renderer = new ArcGISRenderer(model, el);
    await renderer.initialize();

    expect(mocks.esriConfig.apiKey).toBe('AAPK_TEST_KEY');
    expect(mocks.addedLayers.length).toBe(4); // osm-xyz, parcels, cities, __anymap_markers
    const osmTile = mocks.addedLayers.find((l) => l.id === 'osm-xyz');
    expect(osmTile?.props.urlTemplate).toBe('https://{subDomain}.tile.openstreetmap.org/{level}/{col}/{row}.png');
    expect(osmTile?.props.subDomains).toEqual(['a', 'b', 'c']);
    const cities = mocks.addedLayers.find((l) => l.id === 'cities');
    expect(cities?.props.popupTemplate).toEqual({
      title: 'cities',
      content: [{ type: 'fields', fieldInfos: [{ fieldName: 'name' }, { fieldName: 'population' }] }],
    });
    const parcels = mocks.addedLayers.find((l) => l.id === 'parcels');
    expect(parcels?.opacity).toBeCloseTo(0.4);
    expect(parcels?.visible).toBe(false);
    expect(mocks.graphics.length).toBe(1);
    const markerProps = (mocks.graphics[0] as { props: { popupTemplate: { content: string } } }).props;
    expect(markerProps.popupTemplate.content).not.toContain('<img');
    expect(mocks.uiAdded.length).toBe(2);

    // Click and stationary events sync back to Python
    mocks.viewListeners.click({ mapPoint: { longitude: -122.41, latitude: 37.77 } });
    expect(state.clicked).toEqual({ lng: -122.41, lat: 37.77 });
    mocks.watchHandlers.stationary(true);
    expect(state.current_center).toEqual([-122.4194, 37.7749]);
    expect(state.viewport_bounds).toEqual([-122.5, 37.7, -122.3, 37.85]);

    renderer.destroy();
    expect(mocks.isDestroyed()).toBe(true);
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:mock-geojson');
  });

  it('injects the Esri script even when a non-Esri global require already exists', async () => {
    const foreignRequire = vi.fn();
    (globalThis as unknown as Record<string, unknown>).require = foreignRequire;
    try {
      const promise = loadArcGIS({ version: '4.32', theme: 'light' });
      const script = document.head.querySelector<HTMLScriptElement>('script[data-anymap-arcgis-sdk="1"]');
      expect(script).not.toBeNull();
      expect(script?.src).toBe('https://js.arcgis.com/4.32/');
      // Foreign RequireJS must not have been invoked before the Esri script loads
      expect(foreignRequire).not.toHaveBeenCalled();

      // Simulate Esri script replacing global require and firing load
      const esriRequire = vi.fn((_deps: string[], cb: (...mods: unknown[]) => void) => {
        cb(...Array(20).fill({}));
      });
      (globalThis as unknown as Record<string, unknown>).require = esriRequire;
      script?.dispatchEvent(new Event('load'));

      const loaded = await promise;
      expect(esriRequire).toHaveBeenCalledTimes(1);
      expect(loaded).toBeDefined();
      script?.remove();
    } finally {
      delete (globalThis as unknown as Record<string, unknown>).require;
    }
  });

  it('stashes pre-existing foreign window.define (e.g. Google Colab) so Dojo installs require, then bridges define', async () => {
    const colabDefine = vi.fn();
    const g = globalThis as unknown as Record<string, unknown>;
    g.define = colabDefine;
    delete g.require;
    try {
      const promise = loadArcGIS({ version: '4.32', theme: 'light' });
      const script = document.head.querySelector<HTMLScriptElement>('script[data-anymap-arcgis-sdk="1"]');
      expect(script).not.toBeNull();
      // Foreign `define` must be cleared before Esri's init.js executes so Dojo runs `if (!w.define)`
      expect(g.define).toBeUndefined();

      // Simulate Dojo init.js installing its own define & require
      const dojoDefine = Object.assign(vi.fn(), { amd: { vendor: 'dojotoolkit.org' } });
      const dojoRequire = vi.fn((_deps: string[], cb: (...mods: unknown[]) => void) => {
        cb(...Array(20).fill({}));
      });
      g.define = dojoDefine;
      g.require = dojoRequire;
      script?.dispatchEvent(new Event('load'));

      const loaded = await promise;
      expect(dojoRequire).toHaveBeenCalledTimes(1);
      expect(loaded).toBeDefined();

      // Bridged `define` routes explicit Esri/Dojo deps and init.js space-separated
      // dep strings to Dojo, while third-party inline AMD calls (including relative
      // dependencies like `./helper`) route to the host `define`.
      const bridgedDefine = g.define as (...args: unknown[]) => unknown;
      expect(typeof bridgedDefine).toBe('function');
      bridgedDefine(['esri/Map'], () => ({}));
      expect(dojoDefine).toHaveBeenCalledTimes(1);
      expect(colabDefine).not.toHaveBeenCalled();

      bridgedDefine('require ./config ./kernel', () => ({}));
      expect(dojoDefine).toHaveBeenCalledTimes(2);
      expect(colabDefine).not.toHaveBeenCalled();

      bridgedDefine(['./helper'], () => ({}));
      expect(colabDefine).toHaveBeenCalledTimes(1);
      expect(dojoDefine).toHaveBeenCalledTimes(2);

      bridgedDefine('app/mod', ['./helper'], () => ({}));
      expect(colabDefine).toHaveBeenCalledTimes(2);
      expect(dojoDefine).toHaveBeenCalledTimes(2);

      bridgedDefine(['@jupyter-widgets/base'], () => ({}));
      expect(colabDefine).toHaveBeenCalledTimes(3);

      bridgedDefine(['plotly'], () => ({}));
      expect(colabDefine).toHaveBeenCalledTimes(4);
      expect(dojoDefine).toHaveBeenCalledTimes(2);

      script?.remove();
    } finally {
      delete g.define;
      delete g.require;
    }
  });

  it('preserves host RequireJS properties (config, toUrl) on bridged window.require', async () => {
    const configFn = vi.fn();
    const toUrlFn = vi.fn((p: string) => `/static/${p}`);
    const hostRequire = Object.assign(vi.fn(), { config: configFn, toUrl: toUrlFn });
    const hostDefine = Object.assign(vi.fn(), { amd: { jQuery: true } });
    const g = globalThis as unknown as Record<string, unknown>;
    g.require = hostRequire;
    g.define = hostDefine;
    try {
      const promise = loadArcGIS({ version: '4.32', theme: 'light' });
      const script = document.head.querySelector<HTMLScriptElement>('script[data-anymap-arcgis-sdk="1"]');
      const dojoDefine = Object.assign(vi.fn(), { amd: { vendor: 'dojotoolkit.org' } });
      const dojoRequire = vi.fn((_deps: string[], cb: (...mods: unknown[]) => void) => {
        cb(...Array(20).fill({}));
      });
      g.define = dojoDefine;
      g.require = dojoRequire;
      script?.dispatchEvent(new Event('load'));
      await promise;

      const bridgedReq = g.require as Record<string, unknown>;
      expect(bridgedReq.config).toBe(configFn);
      expect(bridgedReq.toUrl).toBe(toUrlFn);
      script?.remove();
    } finally {
      delete g.define;
      delete g.require;
    }
  });

  it('waits on an existing host-inserted ArcGIS script without inserting a duplicate', async () => {
    const hostScript = document.createElement('script');
    hostScript.src = 'https://js.arcgis.com/4.32/';
    document.head.appendChild(hostScript);
    const g = globalThis as unknown as Record<string, unknown>;
    try {
      const promise = loadArcGIS({ version: '4.32', theme: 'light' });
      const scripts = document.querySelectorAll('script[src^="https://js.arcgis.com/"]');
      expect(scripts.length).toBe(1);

      const dojoRequire = vi.fn((_deps: string[], cb: (...mods: unknown[]) => void) => {
        cb(...Array(20).fill({}));
      });
      g.require = dojoRequire;
      hostScript.dispatchEvent(new Event('load'));

      const loaded = await promise;
      expect(loaded).toBeDefined();
      expect(dojoRequire).toHaveBeenCalledTimes(1);
    } finally {
      hostScript.remove();
      delete g.require;
    }
  });

  it('restores foreign window.define if the ArcGIS script fails to load or append throws', async () => {
    const colabDefine = vi.fn();
    const g = globalThis as unknown as Record<string, unknown>;
    g.define = colabDefine;
    delete g.require;
    try {
      const promise = loadArcGIS({ version: '4.32', theme: 'light' });
      const script = document.head.querySelector<HTMLScriptElement>('script[data-anymap-arcgis-sdk="1"]');
      expect(g.define).toBeUndefined();
      script?.dispatchEvent(new Event('error'));
      await expect(promise).rejects.toThrow(/Could not load ArcGIS Maps SDK/);
      expect(g.define).toBe(colabDefine);

      // Verify appendChild throwing also restores globals and does not poison cache
      const appendSpy = vi.spyOn(document.head, 'appendChild').mockImplementationOnce(() => {
        throw new Error('CSP blocked append');
      });
      await expect(loadArcGIS({ version: '4.32', theme: 'light' })).rejects.toThrow(/CSP blocked append/);
      expect(g.define).toBe(colabDefine);
      appendSpy.mockRestore();
    } finally {
      delete g.define;
      delete g.require;
    }
  });

  it('converts Web Mercator wkid 102100 extents to WGS84 degrees and renders custom swatch legends', async () => {
    const deg = extentToLngLatBounds({
      xmin: -13627665.27,
      ymin: 4547675.35,
      xmax: -13616533.32,
      ymax: 4558807.30,
      spatialReference: { wkid: 102100 },
    });
    expect(deg[0]).toBeCloseTo(-122.4194, 2);
    expect(deg[1]).toBeCloseTo(37.7749, 2);

    const mocks = installMockArcGIS();
    const el = document.createElement('div');
    document.body.appendChild(el);
    const { model } = createMockModel({
      _js_calls: [
        {
          id: 1,
          method: 'addLegend',
          args: [],
          kwargs: { id: 'custom-leg', title: 'Land Cover', labels: ['Forest', 'Water'], colors: ['#228b22', '#1e90ff'], position: 'bottom-left' },
        },
      ],
    });
    const renderer = new ArcGISRenderer(model, el);
    await renderer.initialize();

    expect(mocks.uiAdded.length).toBe(1);
    const addedEl = mocks.uiAdded[0].widget as HTMLElement;
    expect(addedEl.className).toContain('anymap-arcgis-custom-legend');
    expect(addedEl.textContent).toContain('Land Cover');
    expect(addedEl.textContent).toContain('Forest');
    expect(addedEl.textContent).toContain('Water');

    renderer.destroy();
  });
});
