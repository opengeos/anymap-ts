/**
 * 3D Gaussian Splatting custom WebGL layer for MapLibre GL JS.
 *
 * Parses standard Antimatter15 `.splat` binary files (32 bytes per splat:
 * float32[3] position, float32[3] scale, uint8[4] RGBA, uint8[4] rotation)
 * and renders them with radial Gaussian falloff via lazy-loaded Three.js.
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
}

export interface ParsedSplatData {
  count: number;
  positions: Float32Array;
  colors: Float32Array;
  sizes: Float32Array;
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

  const byteLen = count * bytesPerSplat;
  const f32 = new Float32Array(buffer, 0, byteLen / 4);
  const u8 = new Uint8Array(buffer, 0, byteLen);

  for (let i = 0; i < count; i++) {
    const fBase = i * 8;
    const uBase = i * 32;
    positions[i * 3] = f32[fBase];
    positions[i * 3 + 1] = f32[fBase + 1];
    positions[i * 3 + 2] = f32[fBase + 2];

    const sx = Math.abs(f32[fBase + 3]);
    const sy = Math.abs(f32[fBase + 4]);
    const sz = Math.abs(f32[fBase + 5]);
    sizes[i] = Math.max(0.01, (sx + sy + sz) / 3);

    colors[i * 4] = u8[uBase + 24] / 255;
    colors[i * 4 + 1] = u8[uBase + 25] / 255;
    colors[i * 4 + 2] = u8[uBase + 26] / 255;
    colors[i * 4 + 3] = u8[uBase + 27] / 255;
  }

  return { count, positions, colors, sizes };
}

/**
 * Create a MapLibre CustomLayerInterface rendering a 3D Gaussian Splat cloud.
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
  let disposed = false;

  // Hoist transform matrices out of render() to avoid per-frame allocations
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
        .then((buf) => {
          if (disposed || !scene) return;
          const parsed = parseSplatBuffer(buf, options.maxSplats ?? 500_000);
          geometry = new THREE.BufferGeometry();
          geometry.setAttribute('position', new THREE.BufferAttribute(parsed.positions, 3));
          geometry.setAttribute('color', new THREE.BufferAttribute(parsed.colors, 4));
          geometry.setAttribute('aSize', new THREE.BufferAttribute(parsed.sizes, 1));

          material = new THREE.ShaderMaterial({
            transparent: true,
            depthWrite: false,
            uniforms: {
              uPointSize: { value: options.pointSize ?? 12.0 },
              uOpacity: { value: options.opacity ?? 0.95 },
            },
            vertexShader: `
              attribute vec4 color;
              attribute float aSize;
              varying vec4 vColor;
              uniform float uPointSize;
              void main() {
                vColor = color;
                vec4 mvPosition = modelViewMatrix * vec4(position, 1.0);
                gl_Position = projectionMatrix * mvPosition;
                gl_PointSize = clamp(uPointSize * max(0.25, aSize * 10.0), 1.0, 64.0);
              }
            `,
            fragmentShader: `
              varying vec4 vColor;
              uniform float uOpacity;
              void main() {
                vec2 c = gl_PointCoord * 2.0 - 1.0;
                float r2 = dot(c, c);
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
      // Do not call forceContextLoss() because the WebGL context is shared with MapLibre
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
