import { describe, it, expect, vi, beforeEach } from 'vitest';
import { MapboxRenderer } from '../../src/mapbox/MapboxRenderer';
import { createMockModel } from './helpers/mockModel';

function createMockMapboxMap() {
  const sources = new Map<string, Record<string, unknown>>();
  const layers = new Map<string, Record<string, unknown>>();
  const layerOrder: string[] = [];

  const mockMap = {
    addSource: vi.fn((id: string, config: Record<string, unknown>) => {
      sources.set(id, config);
    }),
    getSource: vi.fn((id: string) => sources.get(id)),
    removeSource: vi.fn((id: string) => {
      sources.delete(id);
    }),
    addLayer: vi.fn((spec: Record<string, unknown>, beforeId?: string) => {
      const id = String(spec.id);
      layers.set(id, spec);
      const existingIdx = layerOrder.indexOf(id);
      if (existingIdx >= 0) layerOrder.splice(existingIdx, 1);
      if (beforeId && layerOrder.includes(beforeId)) {
        layerOrder.splice(layerOrder.indexOf(beforeId), 0, id);
      } else {
        layerOrder.push(id);
      }
    }),
    getLayer: vi.fn((id: string) => layers.get(id)),
    removeLayer: vi.fn((id: string) => {
      layers.delete(id);
      const idx = layerOrder.indexOf(id);
      if (idx >= 0) layerOrder.splice(idx, 1);
    }),
    setPaintProperty: vi.fn(),
    setLayoutProperty: vi.fn(),
    setFilter: vi.fn(),
    fitBounds: vi.fn(),
    addControl: vi.fn(),
    removeControl: vi.fn(),
    getCanvas: vi.fn(() => ({ width: 800, height: 600 })),
    queryRenderedFeatures: vi.fn(() => [
      {
        type: 'Feature',
        id: 1,
        geometry: { type: 'Point', coordinates: [-122.4, 37.8] },
        properties: { name: 'SF' },
      },
    ]),
    // Emulate Mapbox GL JS 3.37 behavior: unknown source returns [] without throwing.
    querySourceFeatures: vi.fn((sourceId: string) => {
      if (sourceId === 'pts-source') {
        return [
          {
            type: 'Feature',
            id: 7,
            geometry: { type: 'Point', coordinates: [-122.4, 37.8] },
            properties: { city: 'San Francisco' },
          },
        ];
      }
      return [];
    }),
    _sources: sources,
    _layers: layers,
    _layerOrder: layerOrder,
  };

  return mockMap;
}

describe('MapboxRenderer RPCs, beforeId, stack restoration, and control grid', () => {
  let el: HTMLDivElement;

  beforeEach(() => {
    el = document.createElement('div');
    document.body.innerHTML = '';
    document.body.appendChild(el);
  });

  function createRendererWithMockMap() {
    const model = createMockModel();
    const renderer = new MapboxRenderer(model as any, el);
    const mockMap = createMockMapboxMap();
    (renderer as any).map = mockMap;
    return { model, renderer, mockMap };
  }

  it('resolveBeforeId returns existing layer id and warns when target is missing', () => {
    const { renderer, mockMap } = createRendererWithMockMap();
    mockMap.addLayer({ id: 'anchor', type: 'circle', source: 'anchor-source' });

    const warnSpy = vi.spyOn(console, 'warn').mockImplementation(() => {});
    expect((renderer as any).resolveBeforeId('anchor')).toBe('anchor');
    expect(warnSpy).not.toHaveBeenCalled();

    expect((renderer as any).resolveBeforeId('missing-layer')).toBeUndefined();
    expect(warnSpy).toHaveBeenCalledWith(
      "Layer 'missing-layer' does not exist on the map; appending layer on top.",
    );
    warnSpy.mockRestore();
  });

  it('preserves beforeId insertion order across style changes', () => {
    const { renderer, mockMap } = createRendererWithMockMap();

    (renderer as any).handleAddGeoJSON([], {
      name: 'layer-a',
      data: { type: 'FeatureCollection', features: [] },
      layerType: 'circle',
      fitBounds: false,
    });
    (renderer as any).handleAddGeoJSON([], {
      name: 'layer-b',
      data: { type: 'FeatureCollection', features: [] },
      layerType: 'circle',
      fitBounds: false,
      beforeId: 'layer-a',
    });

    expect(mockMap._layerOrder).toEqual(['layer-b', 'layer-a']);

    // Simulate style reload clearing map layers/sources
    mockMap._layers.clear();
    mockMap._sources.clear();
    mockMap._layerOrder.length = 0;

    (renderer as any).restoreUserLayersAfterStyleChange();
    expect(mockMap._layerOrder).toEqual(['layer-b', 'layer-a']);
  });

  it('resolves layer ID to its -source ID in rpcGetLayerData and rpcQuerySourceFeatures', async () => {
    const { renderer, mockMap } = createRendererWithMockMap();

    (renderer as any).handleAddGeoJSON([], {
      name: 'pts',
      data: {
        type: 'FeatureCollection',
        features: [
          {
            type: 'Feature',
            id: 7,
            geometry: { type: 'Point', coordinates: [-122.4, 37.8] },
            properties: { city: 'San Francisco' },
          },
        ],
      },
      layerType: 'circle',
      fitBounds: false,
    });

    const rpcHandlers = (renderer as any).rpcHandlers as Map<
      string,
      (args: unknown[], kwargs: Record<string, unknown>) => unknown
    >;

    const layerData = (await rpcHandlers.get('rpcGetLayerData')!([], {
      layerId: 'pts',
    })) as { type: string; features: Array<{ properties: Record<string, unknown> }> };
    expect(layerData.type).toBe('FeatureCollection');
    expect(layerData.features).toHaveLength(1);
    expect(layerData.features[0].properties.city).toBe('San Francisco');
    expect(mockMap.querySourceFeatures).toHaveBeenCalledWith('pts-source');

    const sourceFeatures = (await rpcHandlers.get('rpcQuerySourceFeatures')!([], {
      sourceId: 'pts',
    })) as Array<{ id: number; properties: Record<string, unknown> }>;
    expect(sourceFeatures).toHaveLength(1);
    expect(sourceFeatures[0].id).toBe(7);
    expect(sourceFeatures[0].properties.city).toBe('San Francisco');

    // Vector-tile layer with source-layer forwards { sourceLayer } to querySourceFeatures
    mockMap.addSource('roads-source', { type: 'vector' });
    mockMap.addLayer({
      id: 'roads',
      type: 'line',
      source: 'roads-source',
      'source-layer': 'transportation',
    });
    await rpcHandlers.get('rpcGetLayerData')!([], { layerId: 'roads' });
    expect(mockMap.querySourceFeatures).toHaveBeenCalledWith('roads-source', {
      sourceLayer: 'transportation',
    });
  });

  it('returns expected shapes from rpcQueryRenderedFeatures, rpcGetVisibleFeatures, and rpcGetDrawData', async () => {
    const { model, renderer } = createRendererWithMockMap();
    const rpcHandlers = (renderer as any).rpcHandlers as Map<
      string,
      (args: unknown[], kwargs: Record<string, unknown>) => unknown
    >;

    const rendered = (await rpcHandlers.get('rpcQueryRenderedFeatures')!([], {
      layers: ['pts'],
    })) as Array<{ type: string; id: number; properties: Record<string, unknown> }>;
    expect(rendered).toHaveLength(1);
    expect(rendered[0].type).toBe('Feature');
    expect(rendered[0].id).toBe(1);
    expect(rendered[0].properties.name).toBe('SF');

    const visible = (await rpcHandlers.get('rpcGetVisibleFeatures')!([], {})) as {
      type: string;
      features: unknown[];
    };
    expect(visible.type).toBe('FeatureCollection');
    expect(visible.features).toHaveLength(1);

    model.set('_draw_data', { type: 'FeatureCollection', features: [{ type: 'Feature' }] });
    const drawData = (await rpcHandlers.get('rpcGetDrawData')!([], {})) as {
      type: string;
      features: unknown[];
    };
    expect(drawData.type).toBe('FeatureCollection');
    expect(drawData.features).toHaveLength(1);
  });

  it('forwards ControlGridOptions kwargs in handleAddControlGrid', async () => {
    const { renderer, mockMap } = createRendererWithMockMap();
    const addControlGridMock = vi.fn(() => ({ onAdd: vi.fn(), onRemove: vi.fn() }));
    (renderer as any).loadMaplibreComponents = vi.fn(async () => ({
      addControlGrid: addControlGridMock,
    }));

    await (renderer as any).handleAddControlGrid([], {
      position: 'top-left',
      defaultControls: ['navigation', 'fullscreen'],
      exclude: ['globe'],
      rows: 1,
      columns: 2,
      collapsed: false,
      collapsible: true,
      title: 'Tools',
      showRowColumnControls: true,
      gap: 6,
      basemapStyleUrl: 'https://example.com/style.json',
      excludeLayers: ['helper-*'],
    });

    expect(addControlGridMock).toHaveBeenCalledWith(mockMap, {
      position: 'top-left',
      defaultControls: ['navigation', 'fullscreen'],
      exclude: ['globe'],
      rows: 1,
      columns: 2,
      collapsed: false,
      collapsible: true,
      title: 'Tools',
      showRowColumnControls: true,
      gap: 6,
      basemapStyleUrl: 'https://example.com/style.json',
      excludeLayers: ['helper-*'],
    });
  });
});
