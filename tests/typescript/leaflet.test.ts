/**
 * Tests for real LeafletRenderer and anywidget render function.
 */

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import * as L from 'leaflet';
import { createMockModel, MockModel } from './helpers/mockModel';
import { LeafletRenderer } from '../../src/leaflet/LeafletRenderer';
import leafletModule from '../../src/leaflet/index';

vi.mock('../../src/leaflet/leaflet-overrides.css', () => ({}));

describe('LeafletRenderer and anywidget render', () => {
  let model: MockModel;
  let el: HTMLElement;

  beforeEach(() => {
    vi.clearAllMocks();
    model = createMockModel({
      width: '100%',
      height: '400px',
      center: [-122.4, 37.8],
      zoom: 10,
      style: '',
    });
    el = document.createElement('div');
    document.body.appendChild(el);
  });

  afterEach(() => {
    el.remove();
  });

  it('render() mounts a real LeafletRenderer with matching dimensions', async () => {
    const customModel = createMockModel({ width: '800px', height: '600px' });
    const cleanup = leafletModule.render({ model: customModel as any, el });

    await vi.waitFor(() => {
      expect(el._leafletRenderer).toBeInstanceOf(LeafletRenderer);
    });

    const container = el.firstElementChild as HTMLElement;
    expect(container).not.toBeNull();
    expect(container.style.width).toBe('800px');
    expect(container.style.height).toBe('600px');
    expect(L.map).toHaveBeenCalled();

    cleanup();
    expect(el._leafletRenderer).toBeUndefined();
  });

  it('re-render destroys the previous renderer', async () => {
    leafletModule.render({ model: model as any, el });
    await vi.waitFor(() => {
      expect(el._leafletRenderer).toBeInstanceOf(LeafletRenderer);
    });

    const firstRenderer = el._leafletRenderer!;
    const destroySpy = vi.spyOn(firstRenderer, 'destroy');

    const cleanup2 = leafletModule.render({ model: model as any, el });
    await vi.waitFor(() => {
      expect(el._leafletRenderer).not.toBe(firstRenderer);
    });

    expect(destroySpy).toHaveBeenCalledTimes(1);
    cleanup2();
  });

  it('executes real LeafletRenderer handlers (basemap, GeoJSON, markers, camera, layer visibility/removal)', async () => {
    const renderer = new LeafletRenderer(model as any, el);
    await renderer.initialize();

    const mapInstance = (L.map as any).mock.results[0].value;

    model.set('_js_calls', [
      {
        id: 1,
        method: 'addBasemap',
        args: ['https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png'],
        kwargs: { name: 'OSM', attribution: 'OSM' },
      },
      {
        id: 2,
        method: 'addGeoJSON',
        args: [],
        kwargs: {
          name: 'cities',
          data: {
            type: 'FeatureCollection',
            features: [
              {
                type: 'Feature',
                geometry: { type: 'Point', coordinates: [-122.4, 37.8] },
                properties: { name: 'SF' },
              },
            ],
          },
          fitBounds: false,
        },
      },
      {
        id: 3,
        method: 'addMarker',
        args: [-122.4, 37.8],
        kwargs: { id: 'pin-1', popup: 'San Francisco', tooltip: 'SF' },
      },
      { id: 4, method: 'flyTo', args: [-74.0, 40.7], kwargs: { zoom: 12 } },
      { id: 5, method: 'fitBounds', args: [[-122.5, 37.7, -122.3, 37.9]], kwargs: {} },
      { id: 6, method: 'setVisibility', args: ['cities', false], kwargs: {} },
      { id: 7, method: 'setOpacity', args: ['cities', 0.5], kwargs: {} },
      { id: 8, method: 'removeLayer', args: ['cities'], kwargs: {} },
      { id: 9, method: 'removeMarker', args: ['pin-1'], kwargs: {} },
    ]);
    model.trigger('change:_js_calls');

    expect(L.tileLayer).toHaveBeenCalledWith(
      'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',
      expect.objectContaining({
        referrerPolicy: 'strict-origin-when-cross-origin',
      }),
    );
    expect(L.geoJSON).toHaveBeenCalled();
    expect(L.marker).toHaveBeenCalledWith([37.8, -122.4], expect.any(Object));
    expect(mapInstance.flyTo).toHaveBeenCalledWith([40.7, -74.0], 12, expect.any(Object));
    expect(mapInstance.fitBounds).toHaveBeenCalledWith(
      [
        [37.7, -122.5],
        [37.9, -122.3],
      ],
      expect.any(Object),
    );
    expect(mapInstance.removeLayer).toHaveBeenCalled();

    renderer.destroy();
    expect(mapInstance.remove).toHaveBeenCalledTimes(1);
  });

  it('reacts to center and zoom model trait changes', async () => {
    const renderer = new LeafletRenderer(model as any, el);
    await renderer.initialize();

    const mapInstance = (L.map as any).mock.results[0].value;
    model.set('center', [2.35, 48.85]);
    model.trigger('change:center');
    model.set('zoom', 13);
    model.trigger('change:zoom');

    expect(mapInstance.setView).toHaveBeenCalledWith([48.85, 2.35], 2);
    expect(mapInstance.setZoom).toHaveBeenCalledWith(13);

    renderer.destroy();
  });
});
