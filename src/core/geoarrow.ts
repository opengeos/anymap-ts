/**
 * Columnar binary buffer decoding utilities for GeoArrow / typed-array transport.
 *
 * Consumes binary buffers sent over anywidget comm frames (DataView[]) or
 * base64-encoded fallback payloads (used in standalone HTML exports). Uses
 * zero-copy typed-array views over the underlying ArrayBuffer whenever
 * byteOffset alignment permits, copying only when unaligned.
 */

import type { FeatureCollection, Feature } from 'geojson';

export interface GeoArrowBinaryPayload {
  length: number;
  positions: Float64Array;
  colors: Uint8Array;
  radii: Float32Array;
  bounds?: [number, number, number, number] | null;
}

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

function toUint8View(view: DataView | Uint8Array): Uint8Array {
  return new Uint8Array(view.buffer, view.byteOffset, view.byteLength);
}

function toFloat32View(view: DataView | Uint8Array): Float32Array {
  if (view.byteLength % 4 !== 0) {
    throw new RangeError(
      `GeoArrow radii buffer byteLength (${view.byteLength}) must be a multiple of 4`,
    );
  }
  if (view.byteOffset % 4 === 0) {
    return new Float32Array(view.buffer, view.byteOffset, view.byteLength / 4);
  }
  const copy = new Uint8Array(view.byteLength);
  copy.set(new Uint8Array(view.buffer, view.byteOffset, view.byteLength));
  return new Float32Array(copy.buffer);
}

/**
 * Unpack binary point buffers transmitted over anywidget comm or base64 fallback.
 *
 * Validates that every typed array has sufficient elements for `length` so
 * mismatched payloads fail fast instead of rendering NaN geometry.
 */
export function unpackGeoArrowPoints(
  kwargs: Record<string, unknown>,
  buffers?: DataView[],
): GeoArrowBinaryPayload {
  const length = Number(kwargs.length || 0);
  if (!Number.isInteger(length) || length < 0) {
    throw new RangeError(`Invalid GeoArrow length: ${kwargs.length}`);
  }
  const b64Buffers = kwargs.buffersBase64 as string[] | undefined;

  let positions: Float64Array;
  let colors: Uint8Array;
  let radii: Float32Array;

  if (buffers && buffers.length >= 3) {
    positions = toFloat64View(buffers[0]);
    colors = toUint8View(buffers[1]);
    radii = toFloat32View(buffers[2]);
  } else if (b64Buffers && b64Buffers.length >= 3) {
    positions = toFloat64View(base64ToUint8Array(b64Buffers[0]));
    colors = toUint8View(base64ToUint8Array(b64Buffers[1]));
    radii = toFloat32View(base64ToUint8Array(b64Buffers[2]));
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
    length,
    positions,
    colors,
    radii,
    bounds: (kwargs.bounds as [number, number, number, number] | null) || null,
  };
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
 * Convert unpacked binary point buffers into a GeoJSON FeatureCollection
 * (for renderers that require GeoJSON sources, such as native MapLibre layers).
 */
export function binaryPointsToGeoJSON(payload: GeoArrowBinaryPayload): FeatureCollection {
  const features: Feature[] = new Array(payload.length);
  for (let i = 0; i < payload.length; i++) {
    const lng = payload.positions[i * 2];
    const lat = payload.positions[i * 2 + 1];
    const radius = payload.radii[i] ?? 5;
    features[i] = {
      type: 'Feature',
      id: i,
      geometry: {
        type: 'Point',
        coordinates: [lng, lat],
      },
      properties: {
        _radius: radius,
      },
    };
  }
  return {
    type: 'FeatureCollection',
    features,
  };
}
