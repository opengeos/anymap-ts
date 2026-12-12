import { describe, it, expect } from 'vitest';
import {
  unpackGeoArrowPoints,
  unpackGeoArrowLines,
  unpackGeoArrowPolygons,
  unpackGeoArrow,
  toDeckBinaryScatterData,
  toDeckBinaryPathData,
  toDeckBinaryPolygonData,
  getPickedBinaryProperties,
  binaryPointsToGeoJSON,
  binaryToGeoJSON,
} from '../../src/core/geoarrow';
import { createGeoArrowDeckLayer } from '../../src/core/geoarrowDeck';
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

  it('unpacks LineString buffers, builds PathLayer binary data, and converts to GeoJSON', () => {
    const pos = new Float64Array([-122.4, 37.8, -122.3, 37.85, -74.0, 40.7, -73.9, 40.75, -73.8, 40.8]);
    const starts = new Uint32Array([0, 2, 5]);
    const colors = new Uint8Array(5 * 4).fill(200);
    const widths = new Float32Array([4, 4, 8, 8, 8]);
    const buffers = [
      new DataView(pos.buffer),
      new DataView(starts.buffer),
      new DataView(colors.buffer),
      new DataView(widths.buffer),
    ];

    const payload = unpackGeoArrowLines(
      {
        geometryType: 'LineString',
        length: 2,
        vertexCount: 5,
        properties: { route: ['West', 'East'] },
      },
      buffers,
    );
    expect(payload.geometryType).toBe('LineString');
    expect(payload.length).toBe(2);
    expect(payload.vertexCount).toBe(5);

    const pathData = toDeckBinaryPathData(payload);
    expect(pathData.startIndices).toEqual(starts);
    expect(pathData.attributes.getPath.size).toBe(2);
    expect(pathData.attributes.getWidth.value[2]).toBe(8);

    const layer = createGeoArrowDeckLayer('arrow-lines', payload, { opacity: 0.8 });
    expect(layer.id).toBe('arrow-lines');

    const fc = binaryToGeoJSON(payload);
    expect(fc.features).toHaveLength(2);
    expect(fc.features[0].geometry.type).toBe('LineString');
    expect((fc.features[1].geometry as GeoJSON.LineString).coordinates).toHaveLength(3);
    expect(fc.features[1].properties?.route).toBe('East');
  });

  it('unpacks extruded Polygon buffers, picks columnar properties, and builds SolidPolygonLayer', () => {
    const pos = new Float64Array([
      0, 0, 1, 0, 1, 1, 0, 1, 0, 0,
      2, 2, 3, 2, 3, 3, 2, 2,
    ]);
    const starts = new Uint32Array([0, 5, 9]);
    const colors = new Uint8Array(9 * 4).fill(180);
    const elevations = new Float32Array([100, 100, 100, 100, 100, 250, 250, 250, 250]);
    const buffers = [
      new DataView(pos.buffer),
      new DataView(starts.buffer),
      new DataView(colors.buffer),
      new DataView(elevations.buffer),
    ];

    const payload = unpackGeoArrow(
      {
        geometryType: 'Polygon',
        length: 2,
        vertexCount: 9,
        extruded: true,
        properties: { district: ['Alpha', 'Beta'], floors: [10, 25] },
      },
      buffers,
    );
    expect(payload.geometryType).toBe('Polygon');
    if (payload.geometryType !== 'Polygon') throw new Error('Expected Polygon');
    expect(payload.extruded).toBe(true);

    const polyData = toDeckBinaryPolygonData(payload);
    expect(polyData.startIndices).toEqual(starts);
    expect(polyData.attributes.getElevation.value[5]).toBe(250);

    const picked = getPickedBinaryProperties(payload.properties, 1);
    expect(picked).toEqual({ _index: 1, district: 'Beta', floors: 25 });

    const hovered: Array<Record<string, unknown> | null> = [];
    const layer = createGeoArrowDeckLayer(
      'arrow-polys',
      payload,
      { opacity: 0.75 },
      { onHover: (f) => hovered.push(f) },
    );
    expect(layer.id).toBe('arrow-polys');
    const onHoverFn = (layer.props as { onHover?: (info: { index: number }) => void }).onHover;
    onHoverFn?.({ index: 1 });
    onHoverFn?.({ index: -1 });
    expect(hovered[0]?.properties).toEqual({ _index: 1, district: 'Beta', floors: 25 });
    expect(hovered[1]).toBeNull();

    const fc = binaryToGeoJSON(payload);
    expect(fc.features).toHaveLength(2);
    expect(fc.features[0].geometry.type).toBe('Polygon');
    expect(fc.features[1].properties?._elevation).toBe(250);
    expect(fc.features[1].properties?._color).toMatch(/^rgba\(/);

    expect(() =>
      unpackGeoArrowPolygons({ geometryType: 'Polygon', length: 2, vertexCount: 99 }, buffers),
    ).toThrow(RangeError);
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
