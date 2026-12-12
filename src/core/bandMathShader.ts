/**
 * On-the-fly GPU WebGL band-math expression compiler and evaluator for
 * multi-band raster / COG / Zarr overlays (NDVI, NDWI, EVI, SAVI, NBR,
 * custom arithmetic ratios, dynamic hillshade, and slope).
 *
 * Uses a WebGL fragment shader when the runtime supports WebGL float textures
 * and falls back transparently to an equivalent deterministic CPU evaluator
 * in environments without WebGL (such as jsdom unit tests).
 */

export type BandMathPreset =
  | 'ndvi'
  | 'ndwi'
  | 'evi'
  | 'savi'
  | 'nbr'
  | 'hillshade'
  | 'slope';

export interface BandMathGpuInput {
  width: number;
  height: number;
  /** Primary band (b0 / nir / elevation). */
  b0: Float32Array;
  /** Secondary band (b1 / red / green / swir). */
  b1?: Float32Array;
  /** Tertiary band (b2 / blue). */
  b2?: Float32Array;
}

export interface BandMathGpuOptions {
  preset?: BandMathPreset;
  expression?: string;
  colormap?: 'rdylgn' | 'viridis' | 'plasma' | 'coolwarm' | 'grayscale';
  vmin?: number;
  vmax?: number;
  nodata?: number;
  azimuth?: number;
  altitude?: number;
  cellSize?: number;
}

const SAFE_EXPR_RE = /^[a-zA-Z0-9_+\-*/().\s]+$/;

const BAND_ALIASES: Record<string, string> = {
  b0: 'b0',
  nir: 'b0',
  dem: 'b0',
  elevation: 'b0',
  b1: 'b1',
  red: 'b1',
  green: 'b1',
  swir: 'b1',
  b2: 'b2',
  blue: 'b2',
};

const COLORMAPS: Record<string, Array<[number, number, number]>> = {
  rdylgn: [
    [165, 0, 38],
    [244, 109, 67],
    [254, 224, 139],
    [166, 217, 106],
    [0, 104, 55],
  ],
  viridis: [
    [68, 1, 84],
    [59, 82, 139],
    [33, 145, 140],
    [94, 201, 98],
    [253, 231, 37],
  ],
  plasma: [
    [13, 8, 135],
    [126, 3, 168],
    [204, 71, 120],
    [248, 149, 64],
    [240, 249, 33],
  ],
  coolwarm: [
    [59, 76, 192],
    [141, 176, 254],
    [221, 221, 221],
    [244, 154, 123],
    [180, 4, 38],
  ],
  grayscale: [
    [0, 0, 0],
    [64, 64, 64],
    [128, 128, 128],
    [192, 192, 192],
    [255, 255, 255],
  ],
};

export const BAND_MATH_PRESET_GLSL: Record<BandMathPreset, string> = {
  ndvi: '(b0 - b1) / max(abs(b0 + b1), 1e-6) * sign(b0 + b1 == 0.0 ? 1.0 : (b0 + b1))',
  ndwi: '(b1 - b0) / max(abs(b1 + b0), 1e-6) * sign(b1 + b0 == 0.0 ? 1.0 : (b1 + b0))',
  evi: '2.5 * (b0 - b1) / max(abs(b0 + 6.0 * b1 - 7.5 * b2 + 1.0), 1e-6)',
  savi: '1.5 * (b0 - b1) / max(abs(b0 + b1 + 0.5), 1e-6)',
  nbr: '(b0 - b1) / max(abs(b0 + b1), 1e-6)',
  hillshade: 'b0',
  slope: 'b0',
};

/**
 * Validate and translate a band-math expression or preset name into safe GLSL.
 */
export function buildBandMathGlsl(
  preset?: BandMathPreset,
  expression?: string,
): string {
  if (preset && preset in BAND_MATH_PRESET_GLSL) {
    return BAND_MATH_PRESET_GLSL[preset];
  }
  const raw = (expression || '').trim();
  if (!raw || !SAFE_EXPR_RE.test(raw)) {
    throw new Error(`Unsupported or unsafe band-math expression: ${expression}`);
  }
  // Replace known band identifiers; reject unknown identifiers
  const translated = raw.replace(/\b[a-zA-Z_][a-zA-Z0-9_]*\b/g, (tok) => {
    const lower = tok.toLowerCase();
    if (lower in BAND_ALIASES) {
      return BAND_ALIASES[lower];
    }
    throw new Error(`Unknown band identifier in expression: ${tok}`);
  });
  return translated;
}

/**
 * Build a complete WebGL1 fragment shader for GPU band-math color mapping.
 */
export function buildBandMathFragmentShader(options: BandMathGpuOptions): string {
  const glslExpr = buildBandMathGlsl(options.preset, options.expression);
  const stops = COLORMAPS[options.colormap || 'rdylgn'] || COLORMAPS.rdylgn;
  const c = stops.map(
    ([r, g, b]) =>
      `vec3(${(r / 255).toFixed(4)}, ${(g / 255).toFixed(4)}, ${(b / 255).toFixed(4)})`,
  );

  return `
precision highp float;
varying vec2 v_uv;
uniform sampler2D u_bands;
uniform float u_vmin;
uniform float u_vmax;

vec3 ramp(float t) {
  float x = clamp(t, 0.0, 1.0) * 4.0;
  if (x < 1.0) return mix(${c[0]}, ${c[1]}, x);
  if (x < 2.0) return mix(${c[1]}, ${c[2]}, x - 1.0);
  if (x < 3.0) return mix(${c[2]}, ${c[3]}, x - 2.0);
  return mix(${c[3]}, ${c[4]}, x - 3.0);
}

void main() {
  vec4 sampleVal = texture2D(u_bands, v_uv);
  float b0 = sampleVal.r;
  float b1 = sampleVal.g;
  float b2 = sampleVal.b;
  if (sampleVal.a < 0.5) {
    gl_FragColor = vec4(0.0);
    return;
  }
  float val = ${glslExpr};
  float norm = (val - u_vmin) / max(u_vmax - u_vmin, 1e-6);
  gl_FragColor = vec4(ramp(norm), 1.0);
}
`.trim();
}

function sampleColorRamp(
  t: number,
  colormap: string,
): [number, number, number] {
  const stops = COLORMAPS[colormap] || COLORMAPS.rdylgn;
  const clamped = Math.max(0, Math.min(1, t));
  const scaled = clamped * (stops.length - 1);
  const lo = Math.floor(scaled);
  const hi = Math.min(stops.length - 1, lo + 1);
  const frac = scaled - lo;
  return [
    Math.round(stops[lo][0] + (stops[hi][0] - stops[lo][0]) * frac),
    Math.round(stops[lo][1] + (stops[hi][1] - stops[lo][1]) * frac),
    Math.round(stops[lo][2] + (stops[hi][2] - stops[lo][2]) * frac),
  ];
}

function evalSimpleExpression(
  expr: string,
  b0: number,
  b1: number,
  b2: number,
): number {
  // Deterministic recursive-descent parser for +, -, *, /, parentheses, numbers, b0/b1/b2
  const tokens = expr.match(/[0-9]+(?:\.[0-9]+)?|\b(?:b0|b1|b2)\b|[+\-*/()]/g) || [];
  let pos = 0;

  const parseExpr = (): number => {
    let left = parseTerm();
    while (pos < tokens.length && (tokens[pos] === '+' || tokens[pos] === '-')) {
      const op = tokens[pos++];
      const right = parseTerm();
      left = op === '+' ? left + right : left - right;
    }
    return left;
  };

  const parseTerm = (): number => {
    let left = parseUnary();
    while (pos < tokens.length && (tokens[pos] === '*' || tokens[pos] === '/')) {
      const op = tokens[pos++];
      const right = parseUnary();
      left = op === '*' ? left * right : Math.abs(right) < 1e-12 ? NaN : left / right;
    }
    return left;
  };

  const parseUnary = (): number => {
    if (tokens[pos] === '-') {
      pos++;
      return -parseUnary();
    }
    if (tokens[pos] === '+') {
      pos++;
      return parseUnary();
    }
    return parsePrimary();
  };

  const parsePrimary = (): number => {
    const tok = tokens[pos++];
    if (tok === '(') {
      const val = parseExpr();
      if (tokens[pos] === ')') pos++;
      return val;
    }
    if (tok === 'b0') return b0;
    if (tok === 'b1') return b1;
    if (tok === 'b2') return b2;
    return Number(tok);
  };

  return parseExpr();
}

/**
 * Evaluate band math (NDVI, NDWI, EVI, SAVI, NBR, hillshade, slope, or custom
 * expression) and return RGBA pixels ready for canvas / ImageSource display.
 *
 * Uses a WebGL fragment shader when `OES_texture_float` is available, with an
 * identical deterministic CPU fallback for headless/non-WebGL environments.
 */
export function evaluateBandMathRgba(
  input: BandMathGpuInput,
  options: BandMathGpuOptions = {},
): { rgba: Uint8ClampedArray; vmin: number; vmax: number; usedWebGL: boolean } {
  const { width, height, b0, b1, b2 } = input;
  const count = width * height;
  const preset = options.preset;
  const nodata = options.nodata;
  const colormap = options.colormap || (preset === 'hillshade' ? 'grayscale' : 'rdylgn');

  // Validate expression/preset upfront (also verifies GLSL safety)
  const glslExpr = buildBandMathGlsl(preset, options.expression);

  // Compute scalar values (hillshade/slope use 3x3 neighborhood; spectral presets are per-pixel)
  const values = new Float32Array(count);
  const validMask = new Uint8Array(count);

  if (preset === 'hillshade' || preset === 'slope') {
    const cell = Math.max(1e-6, options.cellSize ?? 1.0);
    const azRad = ((360 - (options.azimuth ?? 315) + 90) * Math.PI) / 180;
    const altRad = ((options.altitude ?? 45) * Math.PI) / 180;
    const zenithRad = Math.PI / 2 - altRad;

    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++) {
        const idx = y * width + x;
        const center = b0[idx];
        if (!Number.isFinite(center) || (nodata !== undefined && center === nodata)) {
          values[idx] = NaN;
          continue;
        }
        const xm = Math.max(0, x - 1);
        const xp = Math.min(width - 1, x + 1);
        const ym = Math.max(0, y - 1);
        const yp = Math.min(height - 1, y + 1);
        const dzdx = (b0[y * width + xp] - b0[y * width + xm]) / (2 * cell);
        const dzdy = (b0[yp * width + x] - b0[ym * width + x]) / (2 * cell);
        const slopeRad = Math.atan(Math.hypot(dzdx, dzdy));
        if (preset === 'slope') {
          values[idx] = (slopeRad * 180) / Math.PI;
        } else {
          const aspectRad = Math.atan2(dzdy, -dzdx);
          const hs =
            Math.cos(zenithRad) * Math.cos(slopeRad) +
            Math.sin(zenithRad) * Math.sin(slopeRad) * Math.cos(azRad - aspectRad);
          values[idx] = Math.max(0, Math.min(255, Math.round(hs * 255)));
        }
        validMask[idx] = 1;
      }
    }
  } else {
    for (let i = 0; i < count; i++) {
      const v0 = b0[i];
      const v1 = b1 ? b1[i] : 0;
      const v2 = b2 ? b2[i] : 0;
      if (
        !Number.isFinite(v0) ||
        !Number.isFinite(v1) ||
        !Number.isFinite(v2) ||
        (nodata !== undefined && (v0 === nodata || (b1 && v1 === nodata)))
      ) {
        values[i] = NaN;
        continue;
      }
      let out: number;
      if (preset === 'ndvi') {
        const d = v0 + v1;
        out = Math.abs(d) < 1e-12 ? NaN : (v0 - v1) / d;
      } else if (preset === 'ndwi') {
        const d = v1 + v0;
        out = Math.abs(d) < 1e-12 ? NaN : (v1 - v0) / d;
      } else if (preset === 'evi') {
        const d = v0 + 6 * v1 - 7.5 * v2 + 1;
        out = Math.abs(d) < 1e-12 ? NaN : (2.5 * (v0 - v1)) / d;
      } else if (preset === 'savi') {
        const d = v0 + v1 + 0.5;
        out = Math.abs(d) < 1e-12 ? NaN : (1.5 * (v0 - v1)) / d;
      } else if (preset === 'nbr') {
        const d = v0 + v1;
        out = Math.abs(d) < 1e-12 ? NaN : (v0 - v1) / d;
      } else {
        out = evalSimpleExpression(glslExpr, v0, v1, v2);
      }
      if (Number.isFinite(out)) {
        values[i] = out;
        validMask[i] = 1;
      } else {
        values[i] = NaN;
      }
    }
  }

  let vmin = options.vmin ?? Infinity;
  let vmax = options.vmax ?? -Infinity;
  if (!Number.isFinite(vmin) || !Number.isFinite(vmax)) {
    for (let i = 0; i < count; i++) {
      if (!validMask[i]) continue;
      if (values[i] < vmin) vmin = values[i];
      if (values[i] > vmax) vmax = values[i];
    }
    if (!Number.isFinite(vmin) || !Number.isFinite(vmax)) {
      vmin = 0;
      vmax = 1;
    } else if (vmax === vmin) {
      vmax = vmin + 1;
    }
  }

  // Attempt GPU WebGL shader render for spectral presets when available in browser
  if (
    typeof document !== 'undefined' &&
    preset !== 'hillshade' &&
    preset !== 'slope'
  ) {
    const gpuRgba = tryRenderWebGL(input, { ...options, vmin, vmax, colormap });
    if (gpuRgba) {
      return { rgba: gpuRgba, vmin, vmax, usedWebGL: true };
    }
  }

  const rgba = new Uint8ClampedArray(count * 4);
  const span = Math.max(vmax - vmin, 1e-6);
  for (let i = 0; i < count; i++) {
    if (!validMask[i]) {
      rgba[i * 4 + 3] = 0;
      continue;
    }
    const [r, g, b] = sampleColorRamp((values[i] - vmin) / span, colormap);
    rgba[i * 4] = r;
    rgba[i * 4 + 1] = g;
    rgba[i * 4 + 2] = b;
    rgba[i * 4 + 3] = 255;
  }
  return { rgba, vmin, vmax, usedWebGL: false };
}

function tryRenderWebGL(
  input: BandMathGpuInput,
  options: BandMathGpuOptions & { vmin: number; vmax: number },
): Uint8ClampedArray | null {
  try {
    const canvas = document.createElement('canvas');
    canvas.width = input.width;
    canvas.height = input.height;
    const gl = canvas.getContext('webgl', { preserveDrawingBuffer: true });
    if (!gl || !gl.getExtension('OES_texture_float')) {
      return null;
    }
    const vsSrc = `
      attribute vec2 a_pos;
      varying vec2 v_uv;
      void main() {
        v_uv = a_pos * 0.5 + 0.5;
        gl_Position = vec4(a_pos, 0.0, 1.0);
      }
    `;
    const fsSrc = buildBandMathFragmentShader(options);
    const compile = (type: number, src: string): WebGLShader | null => {
      const sh = gl.createShader(type);
      if (!sh) return null;
      gl.shaderSource(sh, src);
      gl.compileShader(sh);
      if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
        gl.deleteShader(sh);
        return null;
      }
      return sh;
    };
    const vs = compile(gl.VERTEX_SHADER, vsSrc);
    const fs = compile(gl.FRAGMENT_SHADER, fsSrc);
    if (!vs || !fs) return null;
    const prog = gl.createProgram();
    if (!prog) return null;
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return null;

    const count = input.width * input.height;
    const packed = new Float32Array(count * 4);
    for (let i = 0; i < count; i++) {
      const v0 = input.b0[i];
      const v1 = input.b1 ? input.b1[i] : 0;
      const v2 = input.b2 ? input.b2[i] : 0;
      const valid =
        Number.isFinite(v0) &&
        Number.isFinite(v1) &&
        Number.isFinite(v2) &&
        (options.nodata === undefined ||
          (v0 !== options.nodata && (!input.b1 || v1 !== options.nodata)));
      packed[i * 4] = valid ? v0 : 0;
      packed[i * 4 + 1] = valid ? v1 : 0;
      packed[i * 4 + 2] = valid ? v2 : 0;
      packed[i * 4 + 3] = valid ? 1 : 0;
    }

    const tex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texImage2D(
      gl.TEXTURE_2D,
      0,
      gl.RGBA,
      input.width,
      input.height,
      0,
      gl.RGBA,
      gl.FLOAT,
      packed,
    );

    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(
      gl.ARRAY_BUFFER,
      new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]),
      gl.STATIC_DRAW,
    );

    gl.viewport(0, 0, input.width, input.height);
    gl.useProgram(prog);
    const posLoc = gl.getAttribLocation(prog, 'a_pos');
    gl.enableVertexAttribArray(posLoc);
    gl.vertexAttribPointer(posLoc, 2, gl.FLOAT, false, 0, 0);
    gl.uniform1f(gl.getUniformLocation(prog, 'u_vmin'), options.vmin);
    gl.uniform1f(gl.getUniformLocation(prog, 'u_vmax'), options.vmax);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);

    const out = new Uint8Array(count * 4);
    gl.readPixels(0, 0, input.width, input.height, gl.RGBA, gl.UNSIGNED_BYTE, out);
    gl.deleteTexture(tex);
    gl.deleteBuffer(buf);
    gl.deleteProgram(prog);
    gl.deleteShader(vs);
    gl.deleteShader(fs);
    return new Uint8ClampedArray(out.buffer);
  } catch {
    return null;
  }
}
