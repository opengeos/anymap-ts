import { describe, it, expect, vi, beforeEach } from 'vitest';
import {
  BaseGLRenderer,
  buildFitBoundsOptions,
  buildFlyToOptions,
  computeLayerVisibilityValue,
  defaultOpacityPropertyForLayerType,
  extractCameraState,
  getLoadedPlugins,
  hoverFallback,
  isPluginLoaded,
  loadPMTiles,
  loadTurfRouteHelpers,
  resetLoadedPluginsForTests,
  rgbaToHex,
  type GLMapLike,
} from '../../src/gl';
import { MapLibreRenderer } from '../../src/maplibre/MapLibreRenderer';
import { MapboxRenderer } from '../../src/mapbox/MapboxRenderer';

function createMockGLMap(): GLMapLike {
  return {
    setCenter: vi.fn(),
    setZoom: vi.fn(),
    setBearing: vi.fn(),
    setPitch: vi.fn(),
    flyTo: vi.fn(),
    fitBounds: vi.fn(),
    getCenter: () => ({ lng: -122.4, lat: 37.8 }),
    getZoom: () => 11.5,
    getBearing: () => 15,
    getPitch: () => 45,
    getBounds: () => ({
      getWest: () => -122.5,
      getSouth: () => 37.7,
      getEast: () => -122.3,
      getNorth: () => 37.9,
    }),
    getLayer: vi.fn((id: string) =>
      id === 'fill-layer'
        ? { type: 'fill' }
        : id === 'symbol-layer'
          ? { type: 'symbol' }
          : undefined,
    ),
    getSource: vi.fn(),
    setPaintProperty: vi.fn(),
    setLayoutProperty: vi.fn(),
    setFilter: vi.fn(),
    moveLayer: vi.fn(),
    removeLayer: vi.fn(),
    removeSource: vi.fn(),
    resize: vi.fn(),
    remove: vi.fn(),
  };
}

class TestGLRenderer extends BaseGLRenderer<GLMapLike> {
  async initialize(): Promise<void> {}
  destroy(): void {}
  protected createMap(): GLMapLike {
    return createMockGLMap();
  }
  protected onCenterChange(): void {}
  protected onZoomChange(): void {}
  protected onStyleChange(): void {}

  public attachMap(map: GLMapLike): void {
    this.map = map;
  }
  public runSyncCamera(): void {
    this.syncGLCameraToModel();
  }
  public runFlyTo(args: unknown[], kwargs: Record<string, unknown>): boolean {
    return this.applyGLFlyTo(args, kwargs);
  }
  public runFitBounds(args: unknown[], kwargs: Record<string, unknown>): boolean {
    return this.applyGLFitBounds(args, kwargs);
  }
  public runSetVisibility(id: string, visible: boolean): boolean {
    return this.applyGLSetVisibility(id, visible);
  }
  public runSetOpacity(id: string, opacity: number): boolean {
    return this.applyGLSetOpacity(id, opacity);
  }
  public runFilter(id: string, filter: unknown): boolean {
    return this.applyGLFilter(id, filter);
  }
  public runMove(id: string, before?: string): boolean {
    return this.applyGLMoveLayer(id, before);
  }
}

describe('Shared GL architecture (BaseGLRenderer, helpers, lazyPlugins)', () => {
  beforeEach(() => {
    resetLoadedPluginsForTests();
  });

  it('MapLibreRenderer and MapboxRenderer both inherit from BaseGLRenderer', () => {
    expect(Object.getPrototypeOf(MapLibreRenderer.prototype)).toBe(BaseGLRenderer.prototype);
    expect(Object.getPrototypeOf(MapboxRenderer.prototype)).toBe(BaseGLRenderer.prototype);
  });

  it('normalizes flyTo and fitBounds options safely', () => {
    expect(buildFlyToOptions([-122.4, 37.8], { zoom: 12, pitch: 40 })).toEqual({
      center: [-122.4, 37.8],
      zoom: 12,
      pitch: 40,
      essential: true,
    });
    expect(buildFlyToOptions([], { center: [-74.0, 40.7], duration: 800 })).toEqual({
      center: [-74.0, 40.7],
      duration: 800,
      essential: true,
    });
    expect(buildFlyToOptions([], {})).toBeNull();

    expect(buildFitBoundsOptions([[-122.5, 37.7, -122.3, 37.9]], { padding: 30, maxZoom: 15 })).toEqual({
      bounds: [
        [-122.5, 37.7],
        [-122.3, 37.9],
      ],
      options: { padding: 30, maxZoom: 15 },
    });
    expect(buildFitBoundsOptions([], { bounds: [[-10, -5], [10, 5]] })).toEqual({
      bounds: [
        [-10, -5],
        [10, 5],
      ],
      options: { padding: 50 },
    });
  });

  it('computes layer styling helpers accurately', () => {
    expect(hoverFallback(undefined, '#000')).toBe('#000');
    expect(hoverFallback({ stops: [[0, 1]] }, 0.5)).toBe(0.5);
    expect(hoverFallback('#ff0000', '#000')).toBe('#ff0000');
    expect(rgbaToHex([255, 16, 0, 200])).toBe('#ff1000');
    expect(rgbaToHex(undefined, '#123456')).toBe('#123456');
    expect(defaultOpacityPropertyForLayerType('fill')).toBe('fill-opacity');
    expect(defaultOpacityPropertyForLayerType('fill-extrusion')).toBe('fill-extrusion-opacity');
    expect(defaultOpacityPropertyForLayerType('unknown')).toBeNull();
    expect(computeLayerVisibilityValue(true)).toBe('visible');
    expect(computeLayerVisibilityValue(false)).toBe('none');
  });

  it('BaseGLRenderer delegates camera, visibility, opacity, filter, and move operations', () => {
    const model = {
      get: vi.fn(() => undefined),
      set: vi.fn(),
      save_changes: vi.fn(),
      on: vi.fn(),
      off: vi.fn(),
    };
    const renderer = new TestGLRenderer(model as never, document.createElement('div'));
    const map = createMockGLMap();
    renderer.attachMap(map);

    expect(extractCameraState(map)).toEqual({
      center: [-122.4, 37.8],
      zoom: 11.5,
      bearing: 15,
      pitch: 45,
      bounds: [-122.5, 37.7, -122.3, 37.9],
    });

    renderer.runSyncCamera();
    expect(model.set).toHaveBeenCalledWith('current_center', [-122.4, 37.8]);
    expect(model.set).toHaveBeenCalledWith('current_zoom', 11.5);
    expect(model.save_changes).toHaveBeenCalled();

    expect(renderer.runFlyTo([-74.0, 40.7], { zoom: 10 })).toBe(true);
    expect(map.flyTo).toHaveBeenCalled();
    expect(renderer.runFitBounds([[-122.5, 37.7, -122.3, 37.9]], {})).toBe(true);
    expect(map.fitBounds).toHaveBeenCalled();

    expect(renderer.runSetVisibility('fill-layer', false)).toBe(true);
    expect(map.setLayoutProperty).toHaveBeenCalledWith('fill-layer', 'visibility', 'none');
    expect(renderer.runSetVisibility('missing', true)).toBe(false);

    expect(renderer.runSetOpacity('symbol-layer', 0.6)).toBe(true);
    expect(map.setPaintProperty).toHaveBeenCalledWith('symbol-layer', 'icon-opacity', 0.6);
    expect(map.setPaintProperty).toHaveBeenCalledWith('symbol-layer', 'text-opacity', 0.6);

    expect(renderer.runFilter('fill-layer', ['==', 'type', 'park'])).toBe(true);
    expect(map.setFilter).toHaveBeenCalledWith('fill-layer', ['==', 'type', 'park']);
    expect(renderer.runMove('fill-layer', 'symbol-layer')).toBe(true);
    expect(map.moveLayer).toHaveBeenCalledWith('fill-layer', 'symbol-layer');
  });

  it('lazyPlugins caches dynamic imports and reports loaded plugins', async () => {
    expect(getLoadedPlugins()).toEqual([]);
    expect(isPluginLoaded('turf-route')).toBe(false);

    const [t1, t2] = await Promise.all([loadTurfRouteHelpers(), loadTurfRouteHelpers()]);
    expect(t1).toBe(t2);
    expect(typeof t1.along).toBe('function');
    expect(typeof t1.length).toBe('function');
    expect(typeof t1.lineString).toBe('function');
    expect(isPluginLoaded('turf-route')).toBe(true);

    const pm = await loadPMTiles();
    expect(pm).toBeDefined();
    expect(isPluginLoaded('pmtiles')).toBe(true);
    expect(getLoadedPlugins()).toEqual(['pmtiles', 'turf-route']);
  });
});
