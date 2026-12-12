import { describe, it, expect, vi } from 'vitest';
import {
  StreamLayerInstance,
  normalizeIncomingStreamPayload,
} from '../../src/core/streamLayer';
import {
  computeNumericColumnStats,
  createAttributeTableControl,
  createSqlConsoleControl,
  normalizeTableRows,
  rowsToCsv,
} from '../../src/core/workbenchControl';
import { createZarrScrubberControl } from '../../src/core/zarrScrubberControl';
import { createStacSearchControl } from '../../src/core/stacSearchControl';

describe('StreamLayerInstance', () => {
  it('normalizes coordinate objects, features, JSON strings, and ring-buffers with trails', () => {
    expect(normalizeIncomingStreamPayload('{"lng":-122.4,"lat":37.8,"id":"v1"}')).toHaveLength(1);
    expect(normalizeIncomingStreamPayload('not-json')).toEqual([]);

    const updates: Array<{ count: number; trails: number }> = [];
    const stream = new StreamLayerInstance({
      id: 'fleet',
      idField: 'vid',
      maxFeatures: 2,
      trailLength: 3,
      onUpdate: (fc, trails) => {
        updates.push({ count: fc.features.length, trails: trails.features.length });
      },
    });

    stream.push([
      { vid: 'A', lng: -122.4, lat: 37.8 },
      { vid: 'B', lng: -122.3, lat: 37.9 },
    ]);
    stream.push({ vid: 'A', lng: -122.35, lat: 37.82 });
    stream.push({ vid: 'C', lng: -122.2, lat: 37.7 }); // Evicts oldest ('B') due to maxFeatures=2

    const fc = stream.getFeatureCollection();
    expect(fc.features).toHaveLength(2);
    expect(fc.features.map((f) => f.properties?.vid)).toEqual(['A', 'C']);

    const trails = stream.getTrailsCollection();
    expect(trails.features).toHaveLength(1);
    expect(trails.features[0].properties?.vid).toBe('A');
    expect((trails.features[0].geometry as GeoJSON.LineString).coordinates).toEqual([
      [-122.4, 37.8],
      [-122.35, 37.82],
    ]);

    stream.clear();
    expect(stream.getFeatureCollection().features).toHaveLength(0);
    stream.dispose();
  });
});

describe('Workbench controls (Attribute Table, SQL Console, Zarr Scrubber, STAC Search)', () => {
  it('filters, sorts, computes numeric stats, exports CSV, and escapes HTML in Attribute Table', () => {
    const fc: GeoJSON.FeatureCollection = {
      type: 'FeatureCollection',
      features: [
        {
          type: 'Feature',
          geometry: { type: 'Point', coordinates: [-122.4, 37.8] },
          properties: { name: 'San Francisco', pop: 870 },
        },
        {
          type: 'Feature',
          geometry: { type: 'Point', coordinates: [-74.0, 40.7] },
          properties: { name: '<img src=x onerror=alert(1)>NYC', pop: 8300 },
        },
        {
          type: 'Feature',
          geometry: { type: 'Point', coordinates: [-97.7, 30.3] },
          properties: { name: 'Austin', pop: 960 },
        },
      ],
    };
    const rows = normalizeTableRows(fc);
    expect(rows[0]._center).toEqual([-122.4, 37.8]);

    const stats = computeNumericColumnStats(rows, 'pop');
    expect(stats?.min).toBe(870);
    expect(stats?.max).toBe(8300);

    const csv = rowsToCsv(rows, ['name', 'pop']);
    expect(csv.split('\n')).toHaveLength(4);

    const clicked: number[] = [];
    const handle = createAttributeTableControl({
      title: 'Cities',
      rows,
      onRowClick: (r) => clicked.push(r._index),
    });
    document.body.appendChild(handle.element);

    // XSS payload must be rendered as plain text, never an <img> node
    expect(handle.element.querySelectorAll('img')).toHaveLength(0);

    // Filter rows
    const input = handle.element.querySelector('.anymap-attr-search') as HTMLInputElement;
    input.value = 'austin';
    input.dispatchEvent(new Event('input'));
    expect(handle.element.querySelector('.anymap-attr-count')?.textContent).toBe('1 / 3 rows');

    // Click visible row
    const tr = handle.element.querySelector('tbody tr') as HTMLTableRowElement;
    tr.click();
    expect(clicked).toEqual([2]);

    handle.destroy();
  });

  it('executes SQL queries in SqlConsoleControl and displays results safely', async () => {
    const onResultLayer = vi.fn();
    const handle = createSqlConsoleControl({
      defaultSql: 'SELECT 1',
      onExecute: async () => ({
        type: 'FeatureCollection',
        features: [
          { type: 'Feature', geometry: { type: 'Point', coordinates: [0, 0] }, properties: {} },
        ],
      }),
      onResultLayer,
    });
    document.body.appendChild(handle.element);

    const runBtn = handle.element.querySelector('.anymap-sql-run') as HTMLButtonElement;
    runBtn.click();
    await new Promise((r) => setTimeout(r, 10));

    expect(onResultLayer).toHaveBeenCalledTimes(1);
    expect(handle.element.querySelector('.anymap-sql-status')?.textContent).toContain('1 features');
    handle.destroy();
  });

  it('scrubs multi-axis Zarr dimensions and mounts STAC search panel cleanly', () => {
    const changes: Array<Record<string, string | number>> = [];
    const scrubber = createZarrScrubberControl({
      layerId: 'z1',
      dimensions: [
        { name: 'time', values: ['2024', '2025', '2026'] },
        { name: 'depth', values: [0, 100] },
      ],
      onSelectorChange: (sel) => changes.push(sel),
    });
    document.body.appendChild(scrubber.element);
    expect(scrubber.getSelector()).toEqual({ time: '2024', depth: 0 });

    const sliders = scrubber.element.querySelectorAll('input[type="range"]');
    expect(sliders).toHaveLength(2);
    (sliders[0] as HTMLInputElement).value = '2';
    sliders[0].dispatchEvent(new Event('input'));
    expect(changes[0]).toEqual({ time: '2026', depth: 0 });
    scrubber.destroy();

    const stac = createStacSearchControl({
      onResults: vi.fn(),
    });
    document.body.appendChild(stac.element);
    expect(stac.element.querySelector('.anymap-stac-submit')).not.toBeNull();
    stac.destroy();
  });
});
