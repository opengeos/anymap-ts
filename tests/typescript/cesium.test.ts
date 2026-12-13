/**
 * Tests for CesiumRenderer lifecycle, imagery, 3D tiles, data sources, entities, and camera.
 */

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { createMockModel, MockModel } from './helpers/mockModel';

const mockMoveEndListeners: Array<() => void> = [];
const mockImageryLayer = { show: true, alpha: 1.0 };
const mockDataSource = { show: true };
const mockEntity = { id: 'e1', show: true };

const mockViewer = {
  imageryLayers: {
    addImageryProvider: vi.fn(() => ({ ...mockImageryLayer })),
    remove: vi.fn(),
  },
  scene: {
    primitives: {
      add: vi.fn((p: any) => p),
      remove: vi.fn(),
    },
    globe: {
      verticalExaggeration: 1.0,
      verticalExaggerationRelativeHeight: 0.0,
      clippingPlanes: undefined as any,
    },
    terrainProvider: null as any,
  },
  dataSources: {
    add: vi.fn(async (ds: any) => ds),
    remove: vi.fn(),
  },
  entities: {
    add: vi.fn((opts: any) => ({ ...mockEntity, ...opts })),
    remove: vi.fn(),
  },
  camera: {
    setView: vi.fn(),
    flyTo: vi.fn(),
    flyHome: vi.fn(),
    positionCartographic: { longitude: 0, latitude: 0, height: 1000000 },
    computeViewRectangle: vi.fn().mockReturnValue(null),
    moveEnd: {
      addEventListener: vi.fn((fn: () => void) => {
        mockMoveEndListeners.push(fn);
        return vi.fn();
      }),
    },
  },
  clock: {
    startTime: null as any,
    stopTime: null as any,
    currentTime: null as any,
    multiplier: 1.0,
    shouldAnimate: false,
  },
  flyTo: vi.fn(),
  zoomTo: vi.fn(),
  destroy: vi.fn(),
};

vi.mock('cesium', () => ({
  Ion: { defaultAccessToken: '' },
  Viewer: vi.fn().mockImplementation(function () {
    return mockViewer;
  }),
  UrlTemplateImageryProvider: vi.fn().mockImplementation(function (opts: any) {
    return { opts };
  }),
  WebMapServiceImageryProvider: vi.fn().mockImplementation(function (opts: any) {
    return { opts };
  }),
  SingleTileImageryProvider: {
    fromUrl: vi.fn(async (url: string, opts?: any) => ({ url, opts })),
  },
  Cartesian3: {
    fromDegrees: vi.fn((lng: number, lat: number, h?: number) => ({ lng, lat, h })),
  },
  Rectangle: {
    fromDegrees: vi.fn((w: number, s: number, e: number, n: number) => ({ w, s, e, n })),
  },
  Color: {
    fromCssColorString: vi.fn((c: string) => ({ css: c })),
    WHITE: { css: '#ffffff' },
  },
  Math: {
    toRadians: (deg: number) => (deg * Math.PI) / 180,
    toDegrees: (rad: number) => (rad * 180) / Math.PI,
  },
  GeoJsonDataSource: {
    load: vi.fn(async () => ({ ...mockDataSource })),
  },
  Cesium3DTileset: {
    fromUrl: vi.fn(async () => ({ show: true, clippingPlanes: undefined })),
    fromIonAssetId: vi.fn(async () => ({ show: true, clippingPlanes: undefined })),
  },
  EllipsoidTerrainProvider: vi.fn(function () {}),
  JulianDate: {
    fromIso8601: vi.fn((s: string) => ({ iso: s })),
  },
  ClippingPlane: vi.fn().mockImplementation(function (n: any, d: number) {
    return { n, d };
  }),
  ClippingPlaneCollection: vi.fn().mockImplementation(function (opts: any) {
    return opts;
  }),
  Transforms: {
    headingPitchRollQuaternion: vi.fn(() => ({ q: true })),
  },
  HeadingPitchRoll: vi.fn(function () {}),
}));

import { CesiumRenderer } from '../../src/cesium/CesiumRenderer';

describe('CesiumRenderer', () => {
  let model: MockModel;
  let el: HTMLElement;

  beforeEach(() => {
    vi.clearAllMocks();
    mockMoveEndListeners.length = 0;
    model = createMockModel({
      center: [-122.4, 37.8],
      zoom: 8,
      width: '100%',
      height: '500px',
      access_token: 'test-token',
    });
    el = document.createElement('div');
    document.body.appendChild(el);
  });

  afterEach(() => {
    el.remove();
  });

  it('initializes viewer with initial camera view and destroys cleanly', async () => {
    const renderer = new CesiumRenderer(model as any, el);
    await renderer.initialize();

    expect(mockViewer.imageryLayers.addImageryProvider).toHaveBeenCalledTimes(1);
    expect(mockViewer.camera.setView).toHaveBeenCalled();

    renderer.destroy();
    expect(mockViewer.destroy).toHaveBeenCalledTimes(1);
  });

  it('handles imagery, GeoJSON, entity, camera, legend, and removal calls', async () => {
    const renderer = new CesiumRenderer(model as any, el);
    await renderer.initialize();

    model.set('_js_calls', [
      {
        id: 1,
        method: 'addImageryLayer',
        args: [],
        kwargs: { name: 'sat', url: 'https://example.com/{z}/{x}/{y}.png', type: 'xyz' },
      },
      {
        id: 2,
        method: 'addGeoJSON',
        args: [],
        kwargs: {
          name: 'cities',
          data: { type: 'FeatureCollection', features: [] },
          flyTo: false,
        },
      },
      {
        id: 3,
        method: 'addEntity',
        args: [],
        kwargs: { id: 'pt-1', entityType: 'point', lng: -122.4, lat: 37.8, height: 10 },
      },
      { id: 4, method: 'flyTo', args: [-74.0, 40.7], kwargs: { height: 5000, duration: 1 } },
      { id: 5, method: 'fitBounds', args: [[-122.5, 37.7, -122.3, 37.9]], kwargs: {} },
      { id: 6, method: 'setTerrainExaggeration', args: [], kwargs: { exaggeration: 2.0 } },
      {
        id: 7,
        method: 'addLegend',
        args: [],
        kwargs: { id: 'elev', title: 'Elevation', items: [{ label: 'Low', color: '#00f' }] },
      },
    ]);
    model.trigger('change:_js_calls');

    await vi.waitFor(() => {
      expect(mockViewer.dataSources.add).toHaveBeenCalledTimes(1);
    });

    expect(mockViewer.entities.add).toHaveBeenCalledTimes(1);
    expect(mockViewer.camera.flyTo).toHaveBeenCalledTimes(2);
    expect((mockViewer.scene as any).verticalExaggeration).toBe(2.0);
    expect(el.textContent).toContain('Elevation');

    model.set('_js_calls', [
      ...model.get('_js_calls'),
      { id: 8, method: 'removeImageryLayer', args: ['sat'], kwargs: {} },
      { id: 9, method: 'removeDataSource', args: ['cities'], kwargs: {} },
      { id: 10, method: 'removeEntity', args: ['pt-1'], kwargs: {} },
      { id: 11, method: 'removeLegend', args: [], kwargs: { id: 'elev' } },
    ]);
    model.trigger('change:_js_calls');

    expect(mockViewer.imageryLayers.remove).toHaveBeenCalled();
    expect(mockViewer.dataSources.remove).toHaveBeenCalled();
    expect(mockViewer.entities.remove).toHaveBeenCalled();
    expect(el.textContent).not.toContain('Elevation');

    renderer.destroy();
  });

  it('preserves pending visibility and opacity mutations while single_tile imagery loads', async () => {
    const Cesium = await import('cesium');
    let resolveProvider!: (provider: any) => void;
    const providerPromise = new Promise((resolve) => {
      resolveProvider = resolve;
    });
    vi.mocked((Cesium as any).SingleTileImageryProvider.fromUrl).mockReturnValueOnce(
      providerPromise as any
    );

    const createdLayers: Array<{ show: boolean; alpha: number }> = [];
    mockViewer.imageryLayers.addImageryProvider.mockImplementation(() => {
      const layer = { show: true, alpha: 1.0 };
      createdLayers.push(layer);
      return layer;
    });

    const renderer = new CesiumRenderer(model as any, el);
    await renderer.initialize();
    createdLayers.length = 0;

    model.set('_js_calls', [
      {
        id: 1,
        method: 'addImageryLayer',
        args: [],
        kwargs: {
          name: 'raster',
          url: 'data:image/png;base64,AA==',
          type: 'single_tile',
          bounds: [-123, 37, -121, 39],
          alpha: 0.9,
        },
      },
      { id: 2, method: 'setVisibility', args: ['raster', false], kwargs: {} },
      { id: 3, method: 'setOpacity', args: ['raster', 0.25], kwargs: {} },
    ]);
    model.trigger('change:_js_calls');

    expect((Cesium as any).Rectangle.fromDegrees).toHaveBeenCalledWith(-123, 37, -121, 39);
    expect(createdLayers).toHaveLength(0);

    resolveProvider({ kind: 'single_tile' });
    await vi.waitFor(() => {
      expect(createdLayers).toHaveLength(1);
    });

    expect(createdLayers[0].show).toBe(false);
    expect(createdLayers[0].alpha).toBeCloseTo(0.25);

    // Replacing the existing layer while mutations arrive mid-load applies them to the replacement
    let resolveReplacement!: (provider: any) => void;
    const replacementPromise = new Promise((resolve) => {
      resolveReplacement = resolve;
    });
    vi.mocked((Cesium as any).SingleTileImageryProvider.fromUrl).mockReturnValueOnce(
      replacementPromise as any
    );

    model.set('_js_calls', [
      ...model.get('_js_calls'),
      {
        id: 4,
        method: 'addImageryLayer',
        args: [],
        kwargs: {
          name: 'raster',
          url: 'data:image/png;base64,BB==',
          type: 'single_tile',
          bounds: [-123, 37, -121, 39],
          alpha: 0.8,
        },
      },
      { id: 5, method: 'setVisibility', args: ['raster', false], kwargs: {} },
      { id: 6, method: 'setOpacity', args: ['raster', 0.15], kwargs: {} },
    ]);
    model.trigger('change:_js_calls');

    resolveReplacement({ kind: 'single_tile_v2' });
    await vi.waitFor(() => {
      expect(createdLayers).toHaveLength(2);
    });

    expect(createdLayers[1].show).toBe(false);
    expect(createdLayers[1].alpha).toBeCloseTo(0.15);

    renderer.destroy();
  });
});
