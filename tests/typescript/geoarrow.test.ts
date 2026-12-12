import { describe, it, expect } from 'vitest';
import {
  unpackGeoArrowPoints,
  toDeckBinaryScatterData,
  binaryPointsToGeoJSON,
} from '../../src/core/geoarrow';
import { rowsToFeatureCollection } from '../../src/core/duckdbGeoParquet';

describe('GeoArrow binary unpacking', () => {
  it('unpacks DataView binary buffers into zero-copy DeckGL attributes and GeoJSON', () => {
    const pos = new Float64Array([-122.4, 37.8, -74.0, 40.7]);
    const colors = new Uint8Array([255, 0, 0, 255, 0, 255, 0, 200]);
    const radii = new Float32Array([6, 12]);

    const buffers = [
      new DataView(pos.buffer),
      new DataView(colors.buffer),
      new DataView(radii.buffer),
    ];

    const payload = unpackGeoArrowPoints(
      { length: 2, bounds: [-122.4, 37.8, -74.0, 40.7] },
      buffers,
    );
    expect(payload.length).toBe(2);
    expect(payload.positions[0]).toBeCloseTo(-122.4);
    expect(payload.positions[3]).toBeCloseTo(40.7);
    expect(payload.radii[1]).toBe(12);

    const deckData = toDeckBinaryScatterData(payload);
    expect(deckData.length).toBe(2);
    expect(deckData.attributes.getPosition.size).toBe(2);
    expect(deckData.attributes.getFillColor.size).toBe(4);

    const fc = binaryPointsToGeoJSON(payload);
    expect(fc.type).toBe('FeatureCollection');
    expect(fc.features).toHaveLength(2);
    expect((fc.features[1].geometry as GeoJSON.Point).coordinates).toEqual([-74.0, 40.7]);
    expect(fc.features[1].properties?._radius).toBe(12);
  });

  it('unpacks base64 fallback buffers for standalone HTML export', () => {
    const pos = new Float64Array([-104.99, 39.74]);
    const colors = new Uint8Array([10, 20, 30, 255]);
    const radii = new Float32Array([8]);

    const toB64 = (buf: ArrayBuffer) => Buffer.from(buf).toString('base64');
    const payload = unpackGeoArrowPoints({
      length: 1,
      buffersBase64: [toB64(pos.buffer), toB64(colors.buffer), toB64(radii.buffer)],
    });

    expect(payload.length).toBe(1);
    expect(payload.positions[0]).toBeCloseTo(-104.99);
    expect(payload.positions[1]).toBeCloseTo(39.74);
  });

  it('validates buffer lengths and rejects truncated payloads', () => {
    const pos = new Float64Array([-122.4, 37.8]);
    const colors = new Uint8Array([255, 0, 0, 255]);
    const radii = new Float32Array([6]);
    const buffers = [
      new DataView(pos.buffer),
      new DataView(colors.buffer),
      new DataView(radii.buffer),
    ];

    expect(() => unpackGeoArrowPoints({ length: 5 }, buffers)).toThrow(RangeError);
    expect(() => unpackGeoArrowPoints({ length: -1 }, buffers)).toThrow(RangeError);
  });

  it('uses zero-copy views when DataView byteOffset is aligned', () => {
    const pos = new Float64Array([-122.4, 37.8]);
    const colors = new Uint8Array([255, 0, 0, 255]);
    const radii = new Float32Array([6]);
    const payload = unpackGeoArrowPoints(
      { length: 1 },
      [new DataView(pos.buffer), new DataView(colors.buffer), new DataView(radii.buffer)],
    );
    expect(payload.positions.buffer).toBe(pos.buffer);
    expect(payload.colors.buffer).toBe(colors.buffer);
    expect(payload.radii.buffer).toBe(radii.buffer);
  });
});

describe('DuckDB rowsToFeatureCollection', () => {
  it('skips rows with null, undefined, or empty coordinates instead of plotting [0, 0]', () => {
    const fc = rowsToFeatureCollection([
      { lng: -122.4, lat: 37.8, name: 'SF' },
      { lng: null, lat: 37.8, name: 'NullLng' },
      { lng: -122.4, lat: null, name: 'NullLat' },
      { lng: '', lat: '', name: 'Empty' },
      { lng: 0, lat: 0, name: 'NullIslandValid' },
    ]);
    expect(fc.features).toHaveLength(2);
    expect(fc.features.map((f) => f.properties?.name)).toEqual(['SF', 'NullIslandValid']);
  });
});
