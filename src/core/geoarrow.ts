/**
 * Columnar binary buffer decoding and GPU Deck.gl layer builders for GeoArrow
 * / typed-array transport (Points, LineStrings, and Polygons/MultiPolygons).
 *
 * Consumes binary buffers sent over anywidget comm frames (DataView[]) or
 * base64-encoded fallback payloads (used in standalone HTML exports). Uses
 * zero-copy typed-array views over the underlying ArrayBuffer whenever
 * byteOffset alignment permits, copying only when unaligned.
 */

import type { FeatureCollection, Feature } from 'geojson';

export type GeoArrowGeometryType = 'Point' | 'LineString' | 'Polygon';

export interface GeoArrowBinaryPayload {
  geometryType?: 'Point';
  length: number;
  positions: Float64Array;
  colors: Uint8Array;
  radii: Float32Array;
  bounds?: [number, number, number, number] | null;
  properties?: Record<string, unknown[]> | null;
}

export interface GeoArrowLinesBinaryPayload {
  geometryType: 'LineString';
  length: number;
  vertexCount: number;
  positions: Float64Array;
  startIndices: Uint32Array;
  colors: Uint8Array;
  widths: Float32Array;
  bounds?: [number, number, number, number] | null;
  properties?: Record<string, unknown[]> | null;
}

export interface GeoArrowPolygonsBinaryPayload {
  geometryType: 'Polygon';
  length: number;
  vertexCount: number;
  positions: Float64Array;
  startIndices: Uint32Array;
  colors: Uint8Array;
  elevations: Float32Array;
  extruded: boolean;
  bounds?: [number, number, number, number] | null;
  properties?: Record<string, unknown[]> | null;
}

export type GeoArrowPayload =
  | (GeoArrowBinaryPayload & { geometryType: 'Point' })
  | GeoArrowLinesBinaryPayload
  | GeoArrowPolygonsBinaryPayload;

function base64ToUint8Array(b64: string): Uint8Array {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) {
    out[i] = bin.charCodeAt(i);
  }
  return out;
}

function toFloat64View(view: DataView | Uint8Array): Float64Array {
  if (view.byteLength % 8 !== 0) {
    throw new RangeError(
      `GeoArrow positions buffer byteLength (${view.byteLength}) must be a multiple of 8`,
    );
  }
  if (view.byteOffset % 8 === 0) {
    return new Float64Array(view.buffer, view.byteOffset, view.byteLength / 8);
  }
  const copy = new Uint8Array(view.byteLength);
  copy.set(new Uint8Array(view.buffer, view.byteOffset, view.byteLength));
  return new Float64Array(copy.buffer);
}

function toUint32View(view: DataView | Uint8Array): Uint32Array {
  if (view.byteLength % 4 !== 0) {
    throw new RangeError(
      `GeoArrow startIndices buffer byteLength (${view.byteLength}) must be a multiple of 4`,
    );
  }
  if (view.byteOffset % 4 === 0) {
    return new Uint32Array(view.buffer, view.byteOffset, view.byteLength / 4);
  }
  const copy = new Uint8Array(view.byteLength);
  copy.set(new Uint8Array(view.buffer, view.byteOffset, view.byteLength));
  return new Uint32Array(copy.buffer);
}

function toUint8View(view: DataView | Uint8Array): Uint8Array {
  return new Uint8Array(view.buffer, view.byteOffset, view.byteLength);
}

function toFloat32View(view: DataView | Uint8Array, label: string = 'radii'): Float32Array {
  if (view.byteLength % 4 !== 0) {
    throw new RangeError(
      `GeoArrow ${label} buffer byteLength (${view.byteLength}) must be a multiple of 4`,
    );
  }
  if (view.byteOffset % 4 === 0) {
    return new Float32Array(view.buffer, view.byteOffset, view.byteLength / 4);
  }
  const copy = new Uint8Array(view.byteLength);
  copy.set(new Uint8Array(view.buffer, view.byteOffset, view.byteLength));
  return new Float32Array(copy.buffer);
}

function resolveRawBuffers(
  kwargs: Record<string, unknown>,
  buffers: DataView[] | undefined,
  minCount: number,
): Array<DataView | Uint8Array> | null {
  if (buffers && buffers.length >= minCount) {
    return buffers;
  }
  const b64Buffers = kwargs.buffersBase64 as string[] | undefined;
  if (b64Buffers && b64Buffers.length >= minCount) {
    return b64Buffers.map((s) => base64ToUint8Array(s));
  }
  return null;
}

/**
 * Unpack binary point buffers transmitted over anywidget comm or base64 fallback.
 */
export function unpackGeoArrowPoints(
  kwargs: Record<string, unknown>,
  buffers?: DataView[],
): GeoArrowBinaryPayload {
  const length = Number(kwargs.length || 0);
  if (!Number.isInteger(length) || length < 0) {
    throw new RangeError(`Invalid GeoArrow length: ${kwargs.length}`);
  }
  const raw = resolveRawBuffers(kwargs, buffers, 3);

  let positions: Float64Array;
  let colors: Uint8Array;
  let radii: Float32Array;

  if (raw) {
    positions = toFloat64View(raw[0]);
    colors = toUint8View(raw[1]);
    radii = toFloat32View(raw[2], 'radii');
  } else {
    positions = new Float64Array(0);
    colors = new Uint8Array(0);
    radii = new Float32Array(0);
  }

  if (positions.length < length * 2) {
    throw new RangeError(
      `GeoArrow positions buffer too short: expected at least ${length * 2} float64 values, got ${positions.length}`,
    );
  }
  if (colors.length < length * 4) {
    throw new RangeError(
      `GeoArrow colors buffer too short: expected at least ${length * 4} uint8 values, got ${colors.length}`,
    );
  }
  if (radii.length < length) {
    throw new RangeError(
      `GeoArrow radii buffer too short: expected at least ${length} float32 values, got ${radii.length}`,
    );
  }

  return {
    geometryType: 'Point',
    length,
    positions,
    colors,
    radii,
    bounds: (kwargs.bounds as [number, number, number, number] | null) || null,
    properties: (kwargs.properties as Record<string, unknown[]> | null) || null,
  };
}

/**
 * Unpack binary LineString/MultiLineString buffers for Deck.gl PathLayer.
 */
export function unpackGeoArrowLines(
  kwargs: Record<string, unknown>,
  buffers?: DataView[],
): GeoArrowLinesBinaryPayload {
  const length = Number(kwargs.length || 0);
  if (!Number.isInteger(length) || length < 0) {
    throw new RangeError(`Invalid GeoArrow line count: ${kwargs.length}`);
  }
  const raw = resolveRawBuffers(kwargs, buffers, 4);

  let positions: Float64Array;
  let startIndices: Uint32Array;
  let colors: Uint8Array;
  let widths: Float32Array;

  if (raw) {
    positions = toFloat64View(raw[0]);
    startIndices = toUint32View(raw[1]);
    colors = toUint8View(raw[2]);
    widths = toFloat32View(raw[3], 'widths');
  } else {
    positions = new Float64Array(0);
    startIndices = new Uint32Array([0]);
    colors = new Uint8Array(0);
    widths = new Float32Array(0);
  }

  const vertexCount = Number(kwargs.vertexCount ?? positions.length / 2);
  if (!Number.isInteger(vertexCount) || vertexCount < 0) {
    throw new RangeError(`Invalid GeoArrow vertexCount: ${kwargs.vertexCount}`);
  }
  if (startIndices.length < length + 1) {
    throw new RangeError(
      `GeoArrow startIndices too short: expected at least ${length + 1} uint32 values, got ${startIndices.length}`,
    );
  }
  if (positions.length < vertexCount * 2) {
    throw new RangeError(
      `GeoArrow positions buffer too short: expected at least ${vertexCount * 2} float64 values, got ${positions.length}`,
    );
  }
  if (colors.length < vertexCount * 4) {
    throw new RangeError(
      `GeoArrow colors buffer too short: expected at least ${vertexCount * 4} uint8 values, got ${colors.length}`,
    );
  }
  if (widths.length < vertexCount) {
    throw new RangeError(
      `GeoArrow widths buffer too short: expected at least ${vertexCount} float32 values, got ${widths.length}`,
    );
  }

  return {
    geometryType: 'LineString',
    length,
    vertexCount,
    positions,
    startIndices,
    colors,
    widths,
    bounds: (kwargs.bounds as [number, number, number, number] | null) || null,
    properties: (kwargs.properties as Record<string, unknown[]> | null) || null,
  };
}

/**
 * Unpack binary Polygon/MultiPolygon buffers for Deck.gl SolidPolygonLayer.
 */
export function unpackGeoArrowPolygons(
  kwargs: Record<string, unknown>,
  buffers?: DataView[],
): GeoArrowPolygonsBinaryPayload {
  const length = Number(kwargs.length || 0);
  if (!Number.isInteger(length) || length < 0) {
    throw new RangeError(`Invalid GeoArrow polygon count: ${kwargs.length}`);
  }
  const raw = resolveRawBuffers(kwargs, buffers, 4);

  let positions: Float64Array;
  let startIndices: Uint32Array;
  let colors: Uint8Array;
  let elevations: Float32Array;

  if (raw) {
    positions = toFloat64View(raw[0]);
    startIndices = toUint32View(raw[1]);
    colors = toUint8View(raw[2]);
    elevations = toFloat32View(raw[3], 'elevations');
  } else {
    positions = new Float64Array(0);
    startIndices = new Uint32Array([0]);
    colors = new Uint8Array(0);
    elevations = new Float32Array(0);
  }

  const vertexCount = Number(kwargs.vertexCount ?? positions.length / 2);
  if (!Number.isInteger(vertexCount) || vertexCount < 0) {
    throw new RangeError(`Invalid GeoArrow vertexCount: ${kwargs.vertexCount}`);
  }
  if (startIndices.length < length + 1) {
    throw new RangeError(
      `GeoArrow startIndices too short: expected at least ${length + 1} uint32 values, got ${startIndices.length}`,
    );
  }
  if (positions.length < vertexCount * 2) {
    throw new RangeError(
      `GeoArrow positions buffer too short: expected at least ${vertexCount * 2} float64 values, got ${positions.length}`,
    );
  }
  if (colors.length < vertexCount * 4) {
    throw new RangeError(
      `GeoArrow colors buffer too short: expected at least ${vertexCount * 4} uint8 values, got ${colors.length}`,
    );
  }
  if (elevations.length < vertexCount) {
    throw new RangeError(
      `GeoArrow elevations buffer too short: expected at least ${vertexCount} float32 values, got ${elevations.length}`,
    );
  }

  return {
    geometryType: 'Polygon',
    length,
    vertexCount,
    positions,
    startIndices,
    colors,
    elevations,
    extruded: Boolean(kwargs.extruded),
    bounds: (kwargs.bounds as [number, number, number, number] | null) || null,
    properties: (kwargs.properties as Record<string, unknown[]> | null) || null,
  };
}

/**
 * Unpack any GeoArrow binary payload (Point, LineString, or Polygon).
 */
export function unpackGeoArrow(
  kwargs: Record<string, unknown>,
  buffers?: DataView[],
): GeoArrowPayload {
  const gtype = String(kwargs.geometryType || 'Point');
  if (gtype === 'LineString') {
    return unpackGeoArrowLines(kwargs, buffers);
  }
  if (gtype === 'Polygon') {
    return unpackGeoArrowPolygons(kwargs, buffers);
  }
  const pts = unpackGeoArrowPoints(kwargs, buffers);
  return { ...pts, geometryType: 'Point' };
}

/**
 * Build a Deck.gl binary attribute object for ScatterplotLayer.
 */
export function toDeckBinaryScatterData(payload: GeoArrowBinaryPayload): {
  length: number;
  attributes: {
    getPosition: { value: Float64Array; size: number };
    getFillColor: { value: Uint8Array; size: number };
    getRadius: { value: Float32Array; size: number };
  };
} {
  return {
    length: payload.length,
    attributes: {
      getPosition: { value: payload.positions, size: 2 },
      getFillColor: { value: payload.colors, size: 4 },
      getRadius: { value: payload.radii, size: 1 },
    },
  };
}

/**
 * Build a Deck.gl binary attribute object for PathLayer.
 */
export function toDeckBinaryPathData(payload: GeoArrowLinesBinaryPayload): {
  length: number;
  startIndices: Uint32Array;
  attributes: {
    getPath: { value: Float64Array; size: number };
    getColor: { value: Uint8Array; size: number };
    getWidth: { value: Float32Array; size: number };
  };
} {
  return {
    length: payload.length,
    startIndices: payload.startIndices,
    attributes: {
      getPath: { value: payload.positions, size: 2 },
      getColor: { value: payload.colors, size: 4 },
      getWidth: { value: payload.widths, size: 1 },
    },
  };
}

/**
 * Build a Deck.gl binary attribute object for SolidPolygonLayer.
 */
export function toDeckBinaryPolygonData(payload: GeoArrowPolygonsBinaryPayload): {
  length: number;
  startIndices: Uint32Array;
  attributes: {
    getPolygon: { value: Float64Array; size: number };
    getFillColor: { value: Uint8Array; size: number };
    getElevation: { value: Float32Array; size: number };
  };
} {
  return {
    length: payload.length,
    startIndices: payload.startIndices,
    attributes: {
      getPolygon: { value: payload.positions, size: 2 },
      getFillColor: { value: payload.colors, size: 4 },
      getElevation: { value: payload.elevations, size: 1 },
    },
  };
}

/**
 * Extract feature properties for a picked binary feature index (`info.index`).
 */
export function getPickedBinaryProperties(
  properties: Record<string, unknown[]> | null | undefined,
  index: number,
): Record<string, unknown> {
  const row: Record<string, unknown> = { _index: index };
  if (!properties || index < 0) return row;
  for (const [col, values] of Object.entries(properties)) {
    if (Array.isArray(values) && index < values.length) {
      row[col] = values[index];
    }
  }
  return row;
}

function rgbaAtVertex(colors: Uint8Array, vertexIdx: number): string | undefined {
  const base = vertexIdx * 4;
  if (base + 3 >= colors.length) return undefined;
  const r = colors[base];
  const g = colors[base + 1];
  const b = colors[base + 2];
  const a = +(colors[base + 3] / 255).toFixed(3);
  return `rgba(${r},${g},${b},${a})`;
}

/**
 * Convert unpacked binary point buffers into a GeoJSON FeatureCollection.
 */
export function binaryPointsToGeoJSON(payload: GeoArrowBinaryPayload): FeatureCollection {
  const features: Feature[] = new Array(payload.length);
  for (let i = 0; i < payload.length; i++) {
    const lng = payload.positions[i * 2];
    const lat = payload.positions[i * 2 + 1];
    const radius = payload.radii[i] ?? 5;
    const color = rgbaAtVertex(payload.colors, i);
    features[i] = {
      type: 'Feature',
      id: i,
      geometry: {
        type: 'Point',
        coordinates: [lng, lat],
      },
      properties: {
        ...getPickedBinaryProperties(payload.properties, i),
        _radius: radius,
        ...(color ? { _color: color } : {}),
      },
    };
  }
  return {
    type: 'FeatureCollection',
    features,
  };
}

/**
 * Convert any unpacked GeoArrow binary payload into a GeoJSON FeatureCollection
 * (fallback for renderers without a Deck.gl overlay).
 */
export function binaryToGeoJSON(payload: GeoArrowPayload): FeatureCollection {
  if (payload.geometryType === 'Point') {
    return binaryPointsToGeoJSON(payload);
  }
  const features: Feature[] = [];
  for (let i = 0; i < payload.length; i++) {
    const start = payload.startIndices[i];
    const end = payload.startIndices[i + 1];
    const coords: [number, number][] = [];
    for (let v = start; v < end; v++) {
      coords.push([payload.positions[v * 2], payload.positions[v * 2 + 1]]);
    }
    const color = rgbaAtVertex(payload.colors, start);
    if (payload.geometryType === 'LineString' && coords.length >= 2) {
      features.push({
        type: 'Feature',
        id: i,
        geometry: { type: 'LineString', coordinates: coords },
        properties: {
          ...getPickedBinaryProperties(payload.properties, i),
          _width: payload.widths[start] ?? 2,
          ...(color ? { _color: color } : {}),
        },
      });
    } else if (payload.geometryType === 'Polygon' && coords.length >= 3) {
      const ring =
        coords[0][0] === coords[coords.length - 1][0] &&
        coords[0][1] === coords[coords.length - 1][1]
          ? coords
          : [...coords, coords[0]];
      features.push({
        type: 'Feature',
        id: i,
        geometry: { type: 'Polygon', coordinates: [ring] },
        properties: {
          ...getPickedBinaryProperties(payload.properties, i),
          _elevation: payload.elevations[start] ?? 0,
          ...(color ? { _color: color } : {}),
        },
      });
    }
  }
  return { type: 'FeatureCollection', features };
}
