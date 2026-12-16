/**
 * Tests for OpenLayersRenderer lifecycle, layers, camera, and cleanup.
 */

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { createMockModel, MockModel } from './helpers/mockModel';

const mockView = {
  setCenter: vi.fn(),
  getCenter: vi.fn().mockReturnValue([0, 0]),
  setZoom: vi.fn(),
  getZoom: vi.fn().mockReturnValue(2),
  setRotation: vi.fn(),
  getRotation: vi.fn().mockReturnValue(0),
  animate: vi.fn(),
  fit: vi.fn(),
  calculateExtent: vi.fn().mockReturnValue([-1000, -1000, 1000, 1000]),
  getProjection: vi.fn().mockReturnValue({ getCode: () => 'EPSG:3857' }),
  on: vi.fn(),
  un: vi.fn(),
};

const mockInsertAt = vi.fn();

const mockOlMap = {
  getView: vi.fn().mockReturnValue(mockView),
  getLayers: vi.fn().mockReturnValue({ insertAt: mockInsertAt }),
  addLayer: vi.fn(),
  removeLayer: vi.fn(),
  addControl: vi.fn(),
  removeControl: vi.fn(),
  addOverlay: vi.fn(),
  removeOverlay: vi.fn(),
  addInteraction: vi.fn(),
  removeInteraction: vi.fn(),
  on: vi.fn().mockReturnValue({ key: 1 }),
  un: vi.fn(),
  forEachFeatureAtPixel: vi.fn(),
  getSize: vi.fn().mockReturnValue([800, 600]),
  updateSize: vi.fn(),
  setTarget: vi.fn(),
  getTargetElement: vi.fn().mockReturnValue(document.createElement('div')),
};

vi.mock('ol/ol.css', () => ({}));
vi.mock('ol/Map', () => ({
  default: vi.fn().mockImplementation(function () {
    return mockOlMap;
  }),
}));
vi.mock('ol/View', () => ({
  default: vi.fn().mockImplementation(function () {
    return mockView;
  }),
}));
vi.mock('ol/proj', () => ({
  fromLonLat: vi.fn((c: number[]) => c),
  toLonLat: vi.fn((c: number[]) => c),
  transformExtent: vi.fn((e: number[]) => e),
  get: vi.fn().mockReturnValue({ getExtent: () => [-20037508, -20037508, 20037508, 20037508] }),
}));
vi.mock('ol/layer/Tile', () => ({
  default: vi.fn().mockImplementation(function (opts?: any) {
    return {
      ...opts,
      setVisible: vi.fn(),
      getVisible: vi.fn().mockReturnValue(true),
      setOpacity: vi.fn(),
      setZIndex: vi.fn(),
      get: vi.fn((k: string) => opts?.[k]),
    };
  }),
}));
vi.mock('ol/layer/Vector', () => ({
  default: vi.fn().mockImplementation(function (opts?: any) {
    return {
      ...opts,
      setVisible: vi.fn(),
      getVisible: vi.fn().mockReturnValue(true),
      setOpacity: vi.fn(),
      setStyle: vi.fn(),
      setZIndex: vi.fn(),
      getSource: vi.fn().mockReturnValue({
        getExtent: () => [-122.5, 37.7, -122.3, 37.9],
        getFeatures: () => [],
        clear: vi.fn(),
        addFeature: vi.fn(),
      }),
      get: vi.fn((k: string) => opts?.[k]),
    };
  }),
}));
vi.mock('ol/layer/Heatmap', () => ({
  default: vi.fn().mockImplementation(function (opts?: any) {
    return {
      ...opts,
      setVisible: vi.fn(),
      setOpacity: vi.fn(),
      setZIndex: vi.fn(),
      getSource: vi.fn().mockReturnValue({ getExtent: () => [-122.5, 37.7, -122.3, 37.9] }),
    };
  }),
}));
vi.mock('ol/layer/Image', () => ({
  default: vi.fn().mockImplementation(function (opts?: any) {
    return {
      ...opts,
      setVisible: vi.fn(),
      setOpacity: vi.fn(),
      setZIndex: vi.fn(),
    };
  }),
}));
vi.mock('ol/layer/VectorTile', () => ({
  default: vi.fn().mockImplementation(function (opts?: any) {
    return {
      ...opts,
      setVisible: vi.fn(),
      setOpacity: vi.fn(),
      setZIndex: vi.fn(),
    };
  }),
}));
vi.mock('ol/layer/Graticule', () => ({
  default: vi.fn().mockImplementation(function (opts?: any) {
    return {
      ...opts,
      setVisible: vi.fn(),
      setOpacity: vi.fn(),
    };
  }),
}));
vi.mock('ol/layer/Group', () => ({ default: vi.fn(function () {}) }));
vi.mock('ol/source/XYZ', () => ({
  default: vi.fn(function (opts?: any) {
    return { ...opts };
  }),
}));
vi.mock('ol/source/OSM', () => ({ default: vi.fn(function () {}) }));
vi.mock('ol/source/TileWMS', () => ({ default: vi.fn(function () {}) }));
vi.mock('ol/source/ImageWMS', () => ({ default: vi.fn(function () {}) }));
vi.mock('ol/source/WMTS', () => ({ default: vi.fn(function () {}) }));
vi.mock('ol/tilegrid/WMTS', () => ({ default: vi.fn(function () {}) }));
vi.mock('ol/source/Vector', () => ({
  default: vi.fn().mockImplementation(function () {
    return {
      getExtent: () => [-122.5, 37.7, -122.3, 37.9],
      getFeatures: () => [],
      addFeature: vi.fn(),
      addFeatures: vi.fn(),
      clear: vi.fn(),
      on: vi.fn(),
    };
  }),
}));
vi.mock('ol/source/VectorTile', () => ({ default: vi.fn(function () {}) }));
vi.mock('ol/source/Cluster', () => ({
  default: vi.fn().mockImplementation(function () {
    return {
      getSource: () => ({ getExtent: () => [-122.5, 37.7, -122.3, 37.9] }),
    };
  }),
}));
vi.mock('ol/source/ImageStatic', () => ({ default: vi.fn(function () {}) }));
vi.mock('ol/format/GeoJSON', () => ({
  default: vi.fn().mockImplementation(function () {
    return {
      readFeatures: vi.fn().mockReturnValue([]),
      writeFeaturesObject: vi.fn().mockReturnValue({ type: 'FeatureCollection', features: [] }),
    };
  }),
}));
vi.mock('ol/format/MVT', () => ({ default: vi.fn(function () {}) }));
vi.mock('ol/Feature', () => ({
  default: vi.fn().mockImplementation(function (props?: any) {
    return {
      ...props,
      setId: vi.fn(),
      setStyle: vi.fn(),
      getProperties: () => props || {},
    };
  }),
}));
vi.mock('ol/geom/Point', () => ({ default: vi.fn(function () {}) }));
vi.mock('ol/geom/LineString', () => ({ default: vi.fn(function () {}) }));
vi.mock('ol/geom/Polygon', () => ({ default: vi.fn(function () {}) }));
vi.mock('ol/sphere', () => ({ getArea: vi.fn(() => 0), getLength: vi.fn(() => 0) }));
vi.mock('ol/style', () => ({
  Circle: vi.fn(function () {}),
  Fill: vi.fn(function () {}),
  Stroke: vi.fn(function () {}),
  Style: vi.fn(function () {}),
  Text: vi.fn(function () {}),
}));
vi.mock('ol/control', () => ({
  Zoom: vi.fn(function () {}),
  ScaleLine: vi.fn(function () {}),
  FullScreen: vi.fn(function () {}),
  Attribution: vi.fn(function () {}),
  Rotate: vi.fn(function () {}),
  MousePosition: vi.fn(function () {}),
  OverviewMap: vi.fn(function () {}),
  ZoomSlider: vi.fn(function () {}),
  ZoomToExtent: vi.fn(function () {}),
}));
vi.mock('ol/interaction', () => ({
  defaults: vi.fn().mockReturnValue({ extend: vi.fn().mockReturnValue([]) }),
  DragRotateAndZoom: vi.fn(function () {}),
  Select: vi.fn().mockImplementation(function () {
    return { on: vi.fn() };
  }),
  Draw: vi.fn().mockImplementation(function () {
    return { on: vi.fn() };
  }),
  Modify: vi.fn().mockImplementation(function () {
    return { on: vi.fn() };
  }),
  Snap: vi.fn(function () {}),
}));
vi.mock('ol/coordinate', () => ({ createStringXY: vi.fn(() => () => '') }));
vi.mock('ol/Overlay', () => ({
  default: vi.fn().mockImplementation(function () {
    return { setPosition: vi.fn() };
  }),
}));
vi.mock('ol/extent', () => ({
  getTopLeft: vi.fn(() => [0, 0]),
  getWidth: vi.fn(() => 40075016),
}));
vi.mock('ol/events/condition', () => ({ click: vi.fn() }));
vi.mock('ol/Observable', () => ({ unByKey: vi.fn() }));

import { OpenLayersRenderer } from '../../src/openlayers/OpenLayersRenderer';

describe('OpenLayersRenderer', () => {
  let model: MockModel;
  let el: HTMLElement;

  beforeEach(() => {
    vi.clearAllMocks();
    model = createMockModel({
      center: [-122.4, 37.8],
      zoom: 10,
      width: '100%',
      height: '500px',
    });
    el = document.createElement('div');
    document.body.appendChild(el);
  });

  afterEach(() => {
    el.remove();
  });

  it('initializes container, map, and cleans up on destroy', async () => {
    const renderer = new OpenLayersRenderer(model as any, el);
    await renderer.initialize();

    expect(el.firstElementChild).not.toBeNull();
    expect(mockOlMap.addOverlay).toHaveBeenCalled();

    renderer.destroy();
    expect(mockOlMap.setTarget).toHaveBeenCalledWith(undefined);
  });

  it('handles basemap, GeoJSON, heatmap, camera, and layer visibility/opacity/removal calls', async () => {
    const renderer = new OpenLayersRenderer(model as any, el);
    await renderer.initialize();

    const sampleGeoJSON = {
      type: 'FeatureCollection',
      features: [
        {
          type: 'Feature',
          geometry: { type: 'Point', coordinates: [-122.4, 37.8] },
          properties: { weight: 5 },
        },
      ],
    };

    model.set('_js_calls', [
      {
        id: 1,
        method: 'addBasemap',
        args: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],
        kwargs: { name: 'OSM' },
      },
      {
        id: 2,
        method: 'addGeoJSON',
        args: [],
        kwargs: { name: 'pts', data: sampleGeoJSON, fitBounds: false },
      },
      {
        id: 3,
        method: 'addHeatmap',
        args: [],
        kwargs: { name: 'heat', data: sampleGeoJSON, fitBounds: false },
      },
      { id: 4, method: 'flyTo', args: [-74.0, 40.7], kwargs: { zoom: 11, duration: 500 } },
      { id: 5, method: 'fitBounds', args: [[-122.5, 37.7, -122.3, 37.9]], kwargs: { padding: 30 } },
      { id: 6, method: 'setVisibility', args: ['pts', false], kwargs: {} },
      { id: 7, method: 'setOpacity', args: ['pts', 0.6], kwargs: {} },
      { id: 8, method: 'removeLayer', args: ['pts'], kwargs: {} },
    ]);
    model.trigger('change:_js_calls');

    expect(mockInsertAt).toHaveBeenCalledTimes(1);
    expect(mockInsertAt.mock.calls[0][1].source).toEqual(
      expect.objectContaining({
        url: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
        referrerPolicy: 'strict-origin-when-cross-origin',
      }),
    );
    expect(mockOlMap.addLayer).toHaveBeenCalledTimes(2);
    expect(mockView.animate).toHaveBeenCalledWith(
      expect.objectContaining({ center: [-74.0, 40.7], zoom: 11 }),
    );
    expect(mockView.fit).toHaveBeenCalled();
    expect(mockOlMap.removeLayer).toHaveBeenCalledTimes(1);

    renderer.destroy();
  });

  it('updates view center, zoom, and rotation on trait changes', async () => {
    const renderer = new OpenLayersRenderer(model as any, el);
    await renderer.initialize();

    model.set('center', [10, 20]);
    model.trigger('change:center');
    model.set('zoom', 8);
    model.trigger('change:zoom');
    model.set('_js_calls', [{ id: 1, method: 'setRotation', args: [0.5], kwargs: {} }]);
    model.trigger('change:_js_calls');

    expect(mockView.setCenter).toHaveBeenCalledWith([10, 20]);
    expect(mockView.setZoom).toHaveBeenCalledWith(8);
    expect(mockView.setRotation).toHaveBeenCalledWith(0.5);

    renderer.destroy();
  });
});
