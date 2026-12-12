/**
 * Anisotropic 3D Gaussian Splatting custom WebGL layer for MapLibre GL JS.
 *
 * Supports:
 * - Standard Antimatter15 `.splat` binary files (32 bytes/splat)
 * - Binary little-endian & ASCII `.ply` Gaussian Splat files
 * - Compressed `.spz` splat archives (gzip + NGSP header)
 *
 * Computes per-splat anisotropic covariance ellipses from quaternion rotations
 * and 3D scales, renders rotated elliptical Gaussians in WebGL shaders, and
 * supports camera-depth back-to-front sorting for clean alpha compositing.
 */

import * as maplibregl from 'maplibre-gl';

export interface GaussianSplatOptions {
  id: string;
  url: string;
  lng: number;
  lat: number;
  altitude?: number;
  scale?: number;
  pointSize?: number;
  opacity?: number;
  maxSplats?: number;
  format?: 'auto' | 'splat' | 'ply' | 'spz';
}

export interface ParsedSplatData {
  count: number;
  positions: Float32Array;
  colors: Float32Array;
  sizes: Float32Array;
  /** 3D log/linear scales `(sx, sy, sz)` per splat. */
  scales: Float32Array;
  /** Normalized unit quaternions `(qw, qx, qy, qz)` per splat. */
  rotations: Float32Array;
  /** Model-space XY anisotropic ellipse descriptors `(cosTheta, sinTheta, aspectRatio)` per splat. */
  ellipses: Float32Array;
}

const SH_C0 = 0.28209479177387814;

/**
 * Derive a model-space XY anisotropic ellipse `(cosTheta, sinTheta, aspectRatio)`
 * from a splat's 3D scale `(sx, sy, sz)` and unit quaternion `(qw, qx, qy, qz)`
 * by projecting `Sigma = R * diag(s^2) * R^T` onto the model XY plane.
 */
export function computeAnisotropicEllipse(
  sx: number,
  sy: number,
  sz: number,
  qw: number,
  qx: number,
  qy: number,
  qz: number,
): [number, number, number] {
  const qLen = Math.hypot(qw, qx, qy, qz) || 1;
  const w = qw / qLen;
  const x = qx / qLen;
  const y = qy / qLen;
  const z = qz / qLen;

  // First two rows of 3x3 rotation matrix R
  const r00 = 1 - 2 * (y * y + z * z);
  const r01 = 2 * (x * y - w * z);
  const r02 = 2 * (x * z + w * y);
  const r10 = 2 * (x * y + w * z);
  const r11 = 1 - 2 * (x * x + z * z);
  const r12 = 2 * (y * z - w * x);

  const vx = sx * sx;
  const vy = sy * sy;
  const vz = sz * sz;

  // Projected 2x2 covariance Sigma_2D = R_2x3 * diag(vx, vy, vz) * R_2x3^T
  const a = r00 * r00 * vx + r01 * r01 * vy + r02 * r02 * vz + 1e-6;
  const b = r00 * r10 * vx + r01 * r11 * vy + r02 * r12 * vz;
  const c = r10 * r10 * vx + r11 * r11 * vy + r12 * r12 * vz + 1e-6;

  const trace = a + c;
  const detTerm = Math.sqrt(Math.max(0, (a - c) * (a - c) + 4 * b * b));
  const lambda1 = Math.max(1e-6, 0.5 * (trace + detTerm));
  const lambda2 = Math.max(1e-6, 0.5 * (trace - detTerm));
  const aspect = Math.max(1.0, Math.min(6.0, Math.sqrt(lambda1 / lambda2)));
  const theta = 0.5 * Math.atan2(2 * b, a - c);
  return [Math.cos(theta), Math.sin(theta), aspect];
}

/**
 * Sort splat indices back-to-front along a view direction vector `(dx, dy, dz)`.
 */
export function sortSplatsBackToFront(
  positions: Float32Array,
  viewDir: readonly [number, number, number],
): Uint32Array {
  const count = Math.floor(positions.length / 3);
  const indices = new Uint32Array(count);
  const depths = new Float32Array(count);
  const [vx, vy, vz] = viewDir;
  for (let i = 0; i < count; i++) {
    indices[i] = i;
    depths[i] = positions[i * 3] * vx + positions[i * 3 + 1] * vy + positions[i * 3 + 2] * vz;
  }
  indices.sort((a, b) => depths[b] - depths[a]);
  return indices;
}

/**
 * Parse a standard 32-byte-per-splat binary `.splat` buffer.
 */
export function parseSplatBuffer(
  buffer: ArrayBuffer,
  maxSplats: number = 500_000,
): ParsedSplatData {
  const bytesPerSplat = 32;
  const totalCount = Math.floor(buffer.byteLength / bytesPerSplat);
  const count = Math.min(totalCount, maxSplats);

  const positions = new Float32Array(count * 3);
  const colors = new Float32Array(count * 4);
  const sizes = new Float32Array(count);
  const scales = new Float32Array(count * 3);
  const rotations = new Float32Array(count * 4);
  const ellipses = new Float32Array(count * 3);

  const byteLen = count * bytesPerSplat;
  const f32 = new Float32Array(buffer, 0, byteLen / 4);
  const u8 = new Uint8Array(buffer, 0, byteLen);

  for (let i = 0; i < count; i++) {
    const fBase = i * 8;
    const uBase = i * 32;
    positions[i * 3] = f32[fBase];
    positions[i * 3 + 1] = f32[fBase + 1];
    positions[i * 3 + 2] = f32[fBase + 2];

    const sx = Math.max(1e-4, Math.abs(f32[fBase + 3]));
    const sy = Math.max(1e-4, Math.abs(f32[fBase + 4]));
    const sz = Math.max(1e-4, Math.abs(f32[fBase + 5]));
    scales[i * 3] = sx;
    scales[i * 3 + 1] = sy;
    scales[i * 3 + 2] = sz;
    sizes[i] = Math.max(0.01, (sx + sy + sz) / 3);

    colors[i * 4] = u8[uBase + 24] / 255;
    colors[i * 4 + 1] = u8[uBase + 25] / 255;
    colors[i * 4 + 2] = u8[uBase + 26] / 255;
    colors[i * 4 + 3] = u8[uBase + 27] / 255;

    const qw = (u8[uBase + 28] - 128) / 128;
    const qx = (u8[uBase + 29] - 128) / 128;
    const qy = (u8[uBase + 30] - 128) / 128;
    const qz = (u8[uBase + 31] - 128) / 128;
    const qLen = Math.hypot(qw, qx, qy, qz) || 1;
    rotations[i * 4] = qw / qLen;
    rotations[i * 4 + 1] = qx / qLen;
    rotations[i * 4 + 2] = qy / qLen;
    rotations[i * 4 + 3] = qz / qLen;

    const [cosT, sinT, aspect] = computeAnisotropicEllipse(sx, sy, sz, qw, qx, qy, qz);
    ellipses[i * 3] = cosT;
    ellipses[i * 3 + 1] = sinT;
    ellipses[i * 3 + 2] = aspect;
  }

  return { count, positions, colors, sizes, scales, rotations, ellipses };
}

/**
 * Parse a binary little-endian or ASCII `.ply` Gaussian Splat file.
 */
export function parsePlySplatBuffer(
  buffer: ArrayBuffer,
  maxSplats: number = 500_000,
): ParsedSplatData {
  const bytes = new Uint8Array(buffer);
  const headerSlice = new TextDecoder('ascii').decode(bytes.subarray(0, Math.min(bytes.length, 16384)));
  const endMarker = 'end_header\n';
  const endIdx = headerSlice.indexOf(endMarker);
  const crlfMarker = 'end_header\r\n';
  const crlfIdx = headerSlice.indexOf(crlfMarker);
  const headerEndOffset =
    endIdx >= 0 ? endIdx + endMarker.length : crlfIdx >= 0 ? crlfIdx + crlfMarker.length : -1;
  if (headerEndOffset < 0) {
    throw new Error('Invalid PLY file: missing end_header');
  }

  const headerLines = headerSlice.slice(0, headerEndOffset).split(/\r?\n/);
  let isAscii = false;
  let vertexCount = 0;
  let inVertex = false;
  const props: Array<{ name: string; type: string; size: number; offset: number }> = [];
  let rowStride = 0;

  const typeSize = (t: string): number => {
    switch (t) {
      case 'char':
      case 'int8':
      case 'uchar':
      case 'uint8':
        return 1;
      case 'short':
      case 'int16':
      case 'ushort':
      case 'uint16':
        return 2;
      case 'double':
      case 'float64':
        return 8;
      default:
        return 4;
    }
  };

  for (const rawLine of headerLines) {
    const line = rawLine.trim();
    if (line.startsWith('format binary_big_endian')) {
      throw new Error('Big-endian binary PLY files are not supported.');
    }
    if (line.startsWith('format ascii')) isAscii = true;
    else if (line.startsWith('element ')) {
      const parts = line.split(/\s+/);
      inVertex = parts[1] === 'vertex';
      if (inVertex) vertexCount = Number(parts[2] || 0);
    } else if (inVertex && line.startsWith('property ')) {
      const parts = line.split(/\s+/);
      if (parts[1] !== 'list') {
        const size = typeSize(parts[1]);
        props.push({ name: parts[2], type: parts[1], size, offset: rowStride });
        rowStride += size;
      }
    }
  }

  const propMap = new Map(props.map((p, idx) => [p.name, { ...p, idx }]));
  const count = Math.min(vertexCount, maxSplats);
  if (!isAscii && count > 0 && buffer.byteLength < headerEndOffset + count * rowStride) {
    throw new Error(
      `Truncated binary PLY buffer: expected at least ${headerEndOffset + count * rowStride} bytes, got ${buffer.byteLength}`,
    );
  }
  const positions = new Float32Array(count * 3);
  const colors = new Float32Array(count * 4);
  const sizes = new Float32Array(count);
  const scales = new Float32Array(count * 3);
  const rotations = new Float32Array(count * 4);
  const ellipses = new Float32Array(count * 3);

  const readField = (
    dv: DataView,
    rowStart: number,
    tokens: string[] | null,
    name: string,
    fallback: number,
  ): number => {
    const p = propMap.get(name);
    if (!p) return fallback;
    if (tokens) {
      const val = Number(tokens[p.idx]);
      return Number.isFinite(val) ? val : fallback;
    }
    const off = rowStart + p.offset;
    switch (p.type) {
      case 'char':
      case 'int8':
        return dv.getInt8(off);
      case 'uchar':
      case 'uint8':
        return dv.getUint8(off);
      case 'short':
      case 'int16':
        return dv.getInt16(off, true);
      case 'ushort':
      case 'uint16':
        return dv.getUint16(off, true);
      case 'int':
      case 'int32':
        return dv.getInt32(off, true);
      case 'uint':
      case 'uint32':
        return dv.getUint32(off, true);
      case 'double':
      case 'float64':
        return dv.getFloat64(off, true);
      default:
        return dv.getFloat32(off, true);
    }
  };

  const dv = new DataView(buffer);
  const asciiLines = isAscii
    ? new TextDecoder('ascii').decode(bytes.subarray(headerEndOffset)).trim().split(/\r?\n/)
    : null;

  const hasRgb = propMap.has('red') && propMap.has('green') && propMap.has('blue');
  const hasSh = propMap.has('f_dc_0');

  for (let i = 0; i < count; i++) {
    const rowStart = headerEndOffset + i * rowStride;
    const tokens = asciiLines ? (asciiLines[i] || '').trim().split(/\s+/) : null;

    positions[i * 3] = readField(dv, rowStart, tokens, 'x', 0);
    positions[i * 3 + 1] = readField(dv, rowStart, tokens, 'y', 0);
    positions[i * 3 + 2] = readField(dv, rowStart, tokens, 'z', 0);

    const sx = propMap.has('scale_0') ? Math.exp(readField(dv, rowStart, tokens, 'scale_0', -3)) : 0.05;
    const sy = propMap.has('scale_1') ? Math.exp(readField(dv, rowStart, tokens, 'scale_1', -3)) : sx;
    const sz = propMap.has('scale_2') ? Math.exp(readField(dv, rowStart, tokens, 'scale_2', -3)) : sx;
    scales[i * 3] = sx;
    scales[i * 3 + 1] = sy;
    scales[i * 3 + 2] = sz;
    sizes[i] = Math.max(0.01, (sx + sy + sz) / 3);

    if (hasSh) {
      colors[i * 4] = Math.max(0, Math.min(1, 0.5 + SH_C0 * readField(dv, rowStart, tokens, 'f_dc_0', 0)));
      colors[i * 4 + 1] = Math.max(0, Math.min(1, 0.5 + SH_C0 * readField(dv, rowStart, tokens, 'f_dc_1', 0)));
      colors[i * 4 + 2] = Math.max(0, Math.min(1, 0.5 + SH_C0 * readField(dv, rowStart, tokens, 'f_dc_2', 0)));
    } else if (hasRgb) {
      colors[i * 4] = readField(dv, rowStart, tokens, 'red', 200) / 255;
      colors[i * 4 + 1] = readField(dv, rowStart, tokens, 'green', 200) / 255;
      colors[i * 4 + 2] = readField(dv, rowStart, tokens, 'blue', 200) / 255;
    } else {
      colors[i * 4] = 0.8;
      colors[i * 4 + 1] = 0.85;
      colors[i * 4 + 2] = 0.95;
    }
    const rawOp = propMap.has('opacity') ? readField(dv, rowStart, tokens, 'opacity', 2) : 2;
    colors[i * 4 + 3] = 1 / (1 + Math.exp(-rawOp));

    const qw = readField(dv, rowStart, tokens, 'rot_0', 1);
    const qx = readField(dv, rowStart, tokens, 'rot_1', 0);
    const qy = readField(dv, rowStart, tokens, 'rot_2', 0);
    const qz = readField(dv, rowStart, tokens, 'rot_3', 0);
    const qLen = Math.hypot(qw, qx, qy, qz) || 1;
    rotations[i * 4] = qw / qLen;
    rotations[i * 4 + 1] = qx / qLen;
    rotations[i * 4 + 2] = qy / qLen;
    rotations[i * 4 + 3] = qz / qLen;

    const [cosT, sinT, aspect] = computeAnisotropicEllipse(sx, sy, sz, qw, qx, qy, qz);
    ellipses[i * 3] = cosT;
    ellipses[i * 3 + 1] = sinT;
    ellipses[i * 3 + 2] = aspect;
  }

  return { count, positions, colors, sizes, scales, rotations, ellipses };
}

/**
 * Parse a compressed `.spz` Gaussian Splat archive (gzip-wrapped NGSP header).
 */
export async function parseSpzSplatBuffer(
  buffer: ArrayBuffer,
  maxSplats: number = 500_000,
): Promise<ParsedSplatData> {
  const bytes = new Uint8Array(buffer);
  let rawBytes = bytes;

  // Decompress gzip if magic header 0x1f 0x8b is present
  if (bytes.length >= 2 && bytes[0] === 0x1f && bytes[1] === 0x8b) {
    if (typeof DecompressionStream === 'undefined') {
      throw new Error('DecompressionStream("gzip") is required to decode .spz files');
    }
    const ds = new DecompressionStream('gzip');
    const stream = new Blob([bytes]).stream().pipeThrough(ds);
    rawBytes = new Uint8Array(await new Response(stream).arrayBuffer());
  }

  if (rawBytes.byteLength < 16) {
    throw new Error('Invalid SPZ buffer: truncated header');
  }
  const dv = new DataView(rawBytes.buffer, rawBytes.byteOffset, rawBytes.byteLength);
  const magic = dv.getUint32(0, true);
  if (magic !== 0x5053474e) {
    throw new Error(`Invalid SPZ magic: expected 0x5053474e ("NGSP"), got 0x${magic.toString(16)}`);
  }

  const numPoints = dv.getUint32(8, true);
  const fracBits = rawBytes[13] || 12;
  const posScale = 1 / (1 << fracBits);
  const count = Math.min(numPoints, maxSplats);

  const positions = new Float32Array(count * 3);
  const colors = new Float32Array(count * 4);
  const sizes = new Float32Array(count);
  const scales = new Float32Array(count * 3);
  const rotations = new Float32Array(count * 4);
  const ellipses = new Float32Array(count * 3);

  const posBase = 16;
  const alphaBase = posBase + numPoints * 9;
  const colorBase = alphaBase + numPoints;
  const scaleBase = colorBase + numPoints * 3;
  const rotBase = scaleBase + numPoints * 3;

  const readInt24 = (off: number): number => {
    let val = rawBytes[off] | (rawBytes[off + 1] << 8) | (rawBytes[off + 2] << 16);
    if (val & 0x800000) val |= ~0xffffff;
    return val;
  };

  for (let i = 0; i < count; i++) {
    const po = posBase + i * 9;
    if (po + 9 <= rawBytes.length) {
      positions[i * 3] = readInt24(po) * posScale;
      positions[i * 3 + 1] = readInt24(po + 3) * posScale;
      positions[i * 3 + 2] = readInt24(po + 6) * posScale;
    }
    colors[i * 4 + 3] = alphaBase + i < rawBytes.length ? rawBytes[alphaBase + i] / 255 : 1;
    const co = colorBase + i * 3;
    if (co + 3 <= rawBytes.length) {
      colors[i * 4] = rawBytes[co] / 255;
      colors[i * 4 + 1] = rawBytes[co + 1] / 255;
      colors[i * 4 + 2] = rawBytes[co + 2] / 255;
    }
    const so = scaleBase + i * 3;
    const sx = so + 3 <= rawBytes.length ? Math.exp(rawBytes[so] / 16 - 10) : 0.05;
    const sy = so + 3 <= rawBytes.length ? Math.exp(rawBytes[so + 1] / 16 - 10) : 0.05;
    const sz = so + 3 <= rawBytes.length ? Math.exp(rawBytes[so + 2] / 16 - 10) : 0.05;
    scales[i * 3] = sx;
    scales[i * 3 + 1] = sy;
    scales[i * 3 + 2] = sz;
    sizes[i] = Math.max(0.01, (sx + sy + sz) / 3);

    const ro = rotBase + i * 3;
    let qx = 0;
    let qy = 0;
    let qz = 0;
    if (ro + 3 <= rawBytes.length) {
      qx = rawBytes[ro] / 127.5 - 1;
      qy = rawBytes[ro + 1] / 127.5 - 1;
      qz = rawBytes[ro + 2] / 127.5 - 1;
    }
    const qw = Math.sqrt(Math.max(0, 1 - qx * qx - qy * qy - qz * qz));
    rotations[i * 4] = qw;
    rotations[i * 4 + 1] = qx;
    rotations[i * 4 + 2] = qy;
    rotations[i * 4 + 3] = qz;

    const [cosT, sinT, aspect] = computeAnisotropicEllipse(sx, sy, sz, qw, qx, qy, qz);
    ellipses[i * 3] = cosT;
    ellipses[i * 3 + 1] = sinT;
    ellipses[i * 3 + 2] = aspect;
  }

  return { count, positions, colors, sizes, scales, rotations, ellipses };
}

/**
 * Auto-detect `.ply`, `.spz`, or `.splat` format and parse the buffer.
 */
export async function parseGaussianSplatAuto(
  buffer: ArrayBuffer,
  url = '',
  maxSplats = 500_000,
  format: 'auto' | 'splat' | 'ply' | 'spz' = 'auto',
): Promise<ParsedSplatData> {
  const bytes = new Uint8Array(buffer);
  const lowerUrl = url.toLowerCase();
  const isPlyHeader =
    bytes.length >= 4 && bytes[0] === 0x70 && bytes[1] === 0x6c && bytes[2] === 0x79;
  const isGzipHeader = bytes.length >= 2 && bytes[0] === 0x1f && bytes[1] === 0x8b;

  if (format === 'ply' || (format === 'auto' && (lowerUrl.endsWith('.ply') || isPlyHeader))) {
    return parsePlySplatBuffer(buffer, maxSplats);
  }
  if (format === 'spz' || (format === 'auto' && (lowerUrl.endsWith('.spz') || isGzipHeader))) {
    return parseSpzSplatBuffer(buffer, maxSplats);
  }
  return parseSplatBuffer(buffer, maxSplats);
}

/**
 * Create a MapLibre CustomLayerInterface rendering an anisotropic 3D Gaussian Splat cloud.
 */
export async function createGaussianSplatLayer(
  options: GaussianSplatOptions,
): Promise<maplibregl.CustomLayerInterface> {
  const THREE = await import('three');
  const mercator = maplibregl.MercatorCoordinate.fromLngLat(
    [options.lng, options.lat],
    options.altitude ?? 0,
  );
  const meterScale = mercator.meterInMercatorCoordinateUnits() * (options.scale ?? 1.0);

  let camera: InstanceType<typeof THREE.Camera> | null = null;
  let scene: InstanceType<typeof THREE.Scene> | null = null;
  let renderer: InstanceType<typeof THREE.WebGLRenderer> | null = null;
  let geometry: InstanceType<typeof THREE.BufferGeometry> | null = null;
  let material: InstanceType<typeof THREE.ShaderMaterial> | null = null;
  let points: InstanceType<typeof THREE.Points> | null = null;
  let mapRef: maplibregl.Map | null = null;
  let splatPositions: Float32Array | null = null;
  let lastSortDir: [number, number, number] = [0, 0, 1];
  let disposed = false;

  const projMatrix = new THREE.Matrix4();
  const modelMatrix = new THREE.Matrix4()
    .makeTranslation(mercator.x, mercator.y, mercator.z)
    .scale(new THREE.Vector3(meterScale, -meterScale, meterScale));

  const customLayer: maplibregl.CustomLayerInterface = {
    id: options.id,
    type: 'custom',
    renderingMode: '3d',

    onAdd(map: maplibregl.Map, gl: WebGLRenderingContext) {
      mapRef = map;
      camera = new THREE.Camera();
      scene = new THREE.Scene();

      renderer = new THREE.WebGLRenderer({
        canvas: map.getCanvas(),
        context: gl,
        antialias: true,
      });
      renderer.autoClear = false;

      fetch(options.url)
        .then((resp) => {
          if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
          return resp.arrayBuffer();
        })
        .then((buf) =>
          parseGaussianSplatAuto(buf, options.url, options.maxSplats ?? 500_000, options.format ?? 'auto'),
        )
        .then((parsed) => {
          if (disposed || !scene) return;
          geometry = new THREE.BufferGeometry();
          geometry.setAttribute('position', new THREE.BufferAttribute(parsed.positions, 3));
          geometry.setAttribute('color', new THREE.BufferAttribute(parsed.colors, 4));
          geometry.setAttribute('aSize', new THREE.BufferAttribute(parsed.sizes, 1));
          geometry.setAttribute('aEllipse', new THREE.BufferAttribute(parsed.ellipses, 3));

          splatPositions = parsed.positions;
          lastSortDir = [0, 0, 1];
          const sortedIndices = sortSplatsBackToFront(parsed.positions, lastSortDir);
          geometry.setIndex(new THREE.BufferAttribute(sortedIndices, 1));

          material = new THREE.ShaderMaterial({
            transparent: true,
            depthWrite: false,
            uniforms: {
              uPointSize: { value: options.pointSize ?? 14.0 },
              uOpacity: { value: options.opacity ?? 0.95 },
            },
            vertexShader: `
              attribute vec4 color;
              attribute float aSize;
              attribute vec3 aEllipse;
              varying vec4 vColor;
              varying vec3 vEllipse;
              uniform float uPointSize;
              void main() {
                vColor = color;
                vEllipse = aEllipse;
                vec4 mvPosition = modelViewMatrix * vec4(position, 1.0);
                gl_Position = projectionMatrix * mvPosition;
                gl_PointSize = clamp(uPointSize * max(0.25, aSize * 10.0), 1.0, 96.0);
              }
            `,
            fragmentShader: `
              varying vec4 vColor;
              varying vec3 vEllipse;
              uniform float uOpacity;
              void main() {
                vec2 c = gl_PointCoord * 2.0 - 1.0;
                float cosT = vEllipse.x;
                float sinT = vEllipse.y;
                float aspect = max(1.0, vEllipse.z);
                vec2 rot = vec2(c.x * cosT + c.y * sinT, -c.x * sinT + c.y * cosT);
                rot.y *= aspect;
                float r2 = dot(rot, rot);
                if (r2 > 1.0) discard;
                float alpha = exp(-2.5 * r2) * vColor.a * uOpacity;
                if (alpha < 0.01) discard;
                gl_FragColor = vec4(vColor.rgb, alpha);
              }
            `,
          });

          points = new THREE.Points(geometry, material);
          scene.add(points);
          mapRef?.triggerRepaint();
        })
        .catch((err) => {
          console.error(`Failed to load Gaussian Splat from ${options.url}:`, err);
        });
    },

    render(_gl: WebGLRenderingContext, args: { defaultProjectionData: { mainMatrix: ArrayLike<number> } }) {
      if (!renderer || !scene || !camera) return;
      projMatrix.fromArray(Array.from(args.defaultProjectionData.mainMatrix));
      camera.projectionMatrix.copy(projMatrix).multiply(modelMatrix);

      if (geometry && splatPositions) {
        // Extract approximate view-depth axis from the combined MVP Z row and
        // re-sort splats back-to-front whenever camera orientation changes noticeably.
        const m = camera.projectionMatrix.elements;
        const dx = m[2];
        const dy = m[6];
        const dz = m[10];
        const len = Math.hypot(dx, dy, dz) || 1;
        const nx = dx / len;
        const ny = dy / len;
        const nz = dz / len;
        const dot = nx * lastSortDir[0] + ny * lastSortDir[1] + nz * lastSortDir[2];
        if (dot < 0.995) {
          lastSortDir = [nx, ny, nz];
          const reSorted = sortSplatsBackToFront(splatPositions, lastSortDir);
          geometry.setIndex(new THREE.BufferAttribute(reSorted, 1));
        }
      }

      renderer.resetState();
      renderer.render(scene, camera);
    },

    onRemove() {
      disposed = true;
      if (scene && points) {
        scene.remove(points);
      }
      geometry?.dispose();
      material?.dispose();
      renderer?.dispose();
      geometry = null;
      material = null;
      points = null;
      renderer = null;
      scene = null;
      camera = null;
      mapRef = null;
    },
  };

  return customLayer;
}
