/**
 * Zero-copy GeoArrow / columnar binary buffer decoding utilities.
 *
 * Consumes binary buffers sent over anywidget comm frames (DataView[]) or
 * base64-encoded fallback payloads (used in standalone HTML exports) and builds
 * either Deck.gl binary attribute objects or GeoJSON FeatureCollections.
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

function toArrayBuffer(view: DataView | Uint8Array): ArrayBuffer {
  const bytes = new Uint8Array(view.byteLength);
  bytes.set(new Uint8Array(view.buffer, view.byteOffset, view.byteLength));
  return bytes.buffer;
}

/**
 * Unpack binary point buffers transmitted over anywidget comm or base64 fallback.
 */
export function unpackGeoArrowPoints(
  kwargs: Record<string, unknown>,
  buffers?: DataView[],
): GeoArrowBinaryPayload {
  const length = Number(kwargs.length || 0);
  const b64Buffers = kwargs.buffersBase64 as string[] | undefined;

  let posBuf: ArrayBuffer;
  let colBuf: ArrayBuffer;
  let radBuf: ArrayBuffer;

  if (buffers && buffers.length >= 3) {
    posBuf = toArrayBuffer(buffers[0]);
    colBuf = toArrayBuffer(buffers[1]);
    radBuf = toArrayBuffer(buffers[2]);
  } else if (b64Buffers && b64Buffers.length >= 3) {
    posBuf = toArrayBuffer(base64ToUint8Array(b64Buffers[0]));
    colBuf = toArrayBuffer(base64ToUint8Array(b64Buffers[1]));
    radBuf = toArrayBuffer(base64ToUint8Array(b64Buffers[2]));
  } else {
    posBuf = new ArrayBuffer(0);
    colBuf = new ArrayBuffer(0);
    radBuf = new ArrayBuffer(0);
  }

  return {
    length,
    positions: new Float64Array(posBuf),
    colors: new Uint8Array(colBuf),
    radii: new Float32Array(radBuf),
    bounds: (kwargs.bounds as [number, number, number, number] | null) || null,
  };
}

/**
 * Build a zero-copy Deck.gl binary data object for ScatterplotLayer.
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
