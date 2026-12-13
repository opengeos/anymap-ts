/**
 * On-the-fly GPU WebGL band-math expression compiler and evaluator for
 * multi-band raster / COG / Zarr overlays (NDVI, NDWI, NDBI, EVI, SAVI, NBR,
 * custom arithmetic ratios, dynamic hillshade, and slope).
 *
 * Uses a WebGL fragment shader when the runtime supports WebGL float textures
 * and falls back transparently to an equivalent deterministic CPU evaluator
 * in environments without WebGL (such as jsdom unit tests).
 */

export type BandMathPreset =
  | 'ndvi'
  | 'ndwi'
  | 'ndbi'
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
  /**
   * Opt in to WebGL shader readback when a WebGL2/WebGL1 context is available.
   * Defaults to `false` to run CPU evaluation directly without creating a
   * throwaway WebGL context + `gl.readPixels` stall for the same pixels.
   */
  preferWebGL?: boolean;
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

/**
 * Signed GLSL preset expressions matching the exact CPU formulas.
 * Division-by-zero pixels are masked out via the precomputed validity mask in alpha.
 */
const hasOwn = (obj: object, key: string): boolean =>
  Object.prototype.hasOwnProperty.call(obj, key);

export const BAND_MATH_PRESET_GLSL: Record<BandMathPreset, string> = {
  ndvi: '(b0 - b1) / (b0 + b1)',
  ndwi: '(b1 - b0) / (b1 + b0)',
  ndbi: '(b1 - b0) / (b1 + b0)',
  evi: '2.5 * (b0 - b1) / (b0 + 6.0 * b1 - 7.5 * b2 + 1.0)',
  savi: '1.5 * (b0 - b1) / (b0 + b1 + 0.5)',
  nbr: '(b0 - b1) / (b0 + b1)',
  hillshade: 'b0',
  slope: 'b0',
};

const TOKEN_RE =
  /\s*(?:((?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)|([a-zA-Z_][a-zA-Z0-9_]*)|([+\-*/()]))/y;

/**
 * Tokenize a validated band-math expression once, rejecting unrecognized
 * characters or unknown identifiers and normalizing aliases to b0/b1/b2.
 */
export function tokenizeBandMathExpression(expression: string): string[] {
  const raw = (expression || '').trim();
  if (!raw || !SAFE_EXPR_RE.test(raw)) {
    throw new Error(`Unsupported or unsafe band-math expression: ${expression}`);
  }
  const tokens: string[] = [];
  TOKEN_RE.lastIndex = 0;
  while (TOKEN_RE.lastIndex < raw.length) {
    const start = TOKEN_RE.lastIndex;
    const match = TOKEN_RE.exec(raw);
    if (!match) {
      throw new Error(
        `Invalid token in band-math expression at position ${start}: ${raw.slice(start)}`,
      );
    }
    if (match[1] !== undefined) {
      tokens.push(match[1]);
    } else if (match[2] !== undefined) {
      const lower = match[2].toLowerCase();
      if (!hasOwn(BAND_ALIASES, lower)) {
        throw new Error(`Unknown band identifier in expression: ${match[2]}`);
      }
      tokens.push(BAND_ALIASES[lower]);
    } else if (match[3] !== undefined) {
      tokens.push(match[3]);
    }
  }
  if (tokens.length === 0) {
    throw new Error(`Empty band-math expression: ${expression}`);
  }
  // Verify balanced syntax on a dry run
  evaluateTokens(tokens, 1, 1, 1);
  return tokens;
}

/**
 * Validate and translate a band-math expression or preset name into safe GLSL.
 */
export function buildBandMathGlsl(
  preset?: BandMathPreset,
  expression?: string,
): string {
  if (preset && hasOwn(BAND_MATH_PRESET_GLSL, preset)) {
    return BAND_MATH_PRESET_GLSL[preset];
  }
  const tokens = tokenizeBandMathExpression(expression || '');
  // Ensure GLSL float literals (add .0 to pure integer tokens)
  return tokens
    .map((tok) => (/^\d+$/.test(tok) ? `${tok}.0` : tok))
    .join(' ');
}

/**
 * Build a complete WebGL1 fragment shader for GPU band-math color mapping.
 */
export function buildBandMathFragmentShader(options: BandMathGpuOptions): string {
  const glslExpr = buildBandMathGlsl(options.preset, options.expression);
  const cmapKey = options.colormap || 'rdylgn';
  const stops = hasOwn(COLORMAPS, cmapKey) ? COLORMAPS[cmapKey] : COLORMAPS.rdylgn;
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
  const stops = hasOwn(COLORMAPS, colormap) ? COLORMAPS[colormap] : COLORMAPS.rdylgn;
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

function evaluateTokens(
  tokens: readonly string[],
  b0: number,
  b1: number,
  b2: number,
): number {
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
    if (pos >= tokens.length) {
      throw new Error('Unexpected end of band-math expression');
    }
    const tok = tokens[pos++];
    if (tok === '(') {
      const val = parseExpr();
      if (tokens[pos] !== ')') {
        throw new Error('Unmatched opening parenthesis in band-math expression');
      }
      pos++;
      return val;
    }
    if (tok === 'b0') return b0;
    if (tok === 'b1') return b1;
    if (tok === 'b2') return b2;
    const num = Number(tok);
    if (!Number.isFinite(num)) {
      throw new Error(`Invalid numeric token in band-math expression: ${tok}`);
    }
    return num;
  };

  const result = parseExpr();
  if (pos !== tokens.length) {
    throw new Error(`Unexpected trailing token in band-math expression: ${tokens[pos]}`);
  }
  return result;
}

/**
 * Evaluate band math (NDVI, NDWI, NDBI, EVI, SAVI, NBR, hillshade, slope, or
 * custom expression) and return RGBA pixels ready for canvas / ImageSource display.
 *
 * Uses a WebGL fragment shader when `OES_texture_float` is available and passes
 * WebGL error checks, with an identical deterministic CPU fallback otherwise.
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

  // Validate expression/preset upfront and pre-tokenize custom expression once
  buildBandMathGlsl(preset, options.expression);
  const customTokens =
    !preset || !hasOwn(BAND_MATH_PRESET_GLSL, preset)
      ? tokenizeBandMathExpression(options.expression || '')
      : null;

  const values = new Float32Array(count);
  const validMask = new Uint8Array(count);

  if (preset === 'hillshade' || preset === 'slope') {
    const cell = Math.max(1e-6, options.cellSize ?? 1.0);
    const azRad = ((360 - (options.azimuth ?? 315) + 90) * Math.PI) / 180;
    const altRad = ((options.altitude ?? 45) * Math.PI) / 180;
    const zenithRad = Math.PI / 2 - altRad;

    const isInvalidDem = (val: number): boolean =>
      !Number.isFinite(val) || (nodata !== undefined && val === nodata);

    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++) {
        const idx = y * width + x;
        const center = b0[idx];
        if (isInvalidDem(center)) {
          values[idx] = NaN;
          continue;
        }
        const xm = Math.max(0, x - 1);
        const xp = Math.min(width - 1, x + 1);
        const ym = Math.max(0, y - 1);
        const yp = Math.min(height - 1, y + 1);
        const left = b0[y * width + xm];
        const right = b0[y * width + xp];
        const up = b0[ym * width + x];
        const down = b0[yp * width + x];
        if (
          isInvalidDem(left) ||
          isInvalidDem(right) ||
          isInvalidDem(up) ||
          isInvalidDem(down)
        ) {
          values[idx] = NaN;
          continue;
        }
        const dzdx = (right - left) / (2 * cell);
        const dzdy = (down - up) / (2 * cell);
        const slopeRad = Math.atan(Math.hypot(dzdx, dzdy));
        let out: number;
        if (preset === 'slope') {
          out = (slopeRad * 180) / Math.PI;
        } else {
          const aspectRad = Math.atan2(dzdy, -dzdx);
          const hs =
            Math.cos(zenithRad) * Math.cos(slopeRad) +
            Math.sin(zenithRad) * Math.sin(slopeRad) * Math.cos(azRad - aspectRad);
          out = Math.max(0, Math.min(255, Math.round(hs * 255)));
        }
        if (Number.isFinite(out)) {
          values[idx] = out;
          validMask[idx] = 1;
        } else {
          values[idx] = NaN;
        }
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
        (nodata !== undefined &&
          (v0 === nodata || (b1 && v1 === nodata) || (b2 && v2 === nodata)))
      ) {
        values[i] = NaN;
        continue;
      }
      let out: number;
      if (preset === 'ndvi') {
        const d = v0 + v1;
        out = Math.abs(d) < 1e-12 ? NaN : (v0 - v1) / d;
      } else if (preset === 'ndwi' || preset === 'ndbi') {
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
        out = evaluateTokens(customTokens!, v0, v1, v2);
      }
      if (Number.isFinite(out)) {
        values[i] = out;
        validMask[i] = 1;
      } else {
        values[i] = NaN;
      }
    }
  }

  // Compute missing vmin/vmax independently without overwriting explicit caller bounds
  const hasExplicitMin = options.vmin !== undefined && Number.isFinite(options.vmin);
  const hasExplicitMax = options.vmax !== undefined && Number.isFinite(options.vmax);
  let dataMin = Infinity;
  let dataMax = -Infinity;
  if (!hasExplicitMin || !hasExplicitMax) {
    for (let i = 0; i < count; i++) {
      if (!validMask[i]) continue;
      if (values[i] < dataMin) dataMin = values[i];
      if (values[i] > dataMax) dataMax = values[i];
    }
  }
  const vmin = hasExplicitMin ? Number(options.vmin) : Number.isFinite(dataMin) ? dataMin : 0;
  let vmax = hasExplicitMax ? Number(options.vmax) : Number.isFinite(dataMax) ? dataMax : 1;
  if (vmax <= vmin) {
    vmax = vmin + 1;
  }

  // Only run the WebGL shader path when explicitly requested; otherwise
  // colormap the already-evaluated CPU `values[]` directly to avoid a
  // redundant throwaway WebGL context creation and `gl.readPixels` stall.
  if (
    options.preferWebGL === true &&
    typeof document !== 'undefined' &&
    preset !== 'hillshade' &&
    preset !== 'slope'
  ) {
    const gpuRgba = tryRenderWebGL(input, validMask, { ...options, vmin, vmax, colormap });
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
  validMask: Uint8Array,
  options: BandMathGpuOptions & { vmin: number; vmax: number },
): Uint8ClampedArray | null {
  let gl: WebGLRenderingContext | null = null;
  let tex: WebGLTexture | null = null;
  let buf: WebGLBuffer | null = null;
  let prog: WebGLProgram | null = null;
  let vs: WebGLShader | null = null;
  let fs: WebGLShader | null = null;

  try {
    const canvas = document.createElement('canvas');
    canvas.width = input.width;
    canvas.height = input.height;
    gl = canvas.getContext('webgl', { preserveDrawingBuffer: true });
    if (!gl || !gl.getExtension('OES_texture_float')) {
      return null;
    }
    const maxTex = Number(gl.getParameter(gl.MAX_TEXTURE_SIZE) || 0);
    if (maxTex > 0 && (input.width > maxTex || input.height > maxTex)) {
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
      if (!gl) return null;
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
    vs = compile(gl.VERTEX_SHADER, vsSrc);
    fs = compile(gl.FRAGMENT_SHADER, fsSrc);
    if (!vs || !fs) return null;
    prog = gl.createProgram();
    if (!prog) return null;
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return null;

    const count = input.width * input.height;
    const packed = new Float32Array(count * 4);
    for (let i = 0; i < count; i++) {
      const valid = validMask[i] === 1;
      packed[i * 4] = valid ? input.b0[i] : 0;
      packed[i * 4 + 1] = valid && input.b1 ? input.b1[i] : 0;
      packed[i * 4 + 2] = valid && input.b2 ? input.b2[i] : 0;
      packed[i * 4 + 3] = valid ? 1 : 0;
    }

    tex = gl.createTexture();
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

    buf = gl.createBuffer();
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

    if (gl.getError() !== gl.NO_ERROR) {
      return null;
    }
    const out = new Uint8Array(count * 4);
    gl.readPixels(0, 0, input.width, input.height, gl.RGBA, gl.UNSIGNED_BYTE, out);
    if (gl.getError() !== gl.NO_ERROR) {
      return null;
    }
    return new Uint8ClampedArray(out.buffer);
  } catch {
    return null;
  } finally {
    if (gl) {
      if (tex) gl.deleteTexture(tex);
      if (buf) gl.deleteBuffer(buf);
      if (prog) gl.deleteProgram(prog);
      if (vs) gl.deleteShader(vs);
      if (fs) gl.deleteShader(fs);
      gl.getExtension('WEBGL_lose_context')?.loseContext();
    }
  }
}
