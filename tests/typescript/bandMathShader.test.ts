import { describe, expect, it } from 'vitest';
import {
  buildBandMathFragmentShader,
  buildBandMathGlsl,
  evaluateBandMathRgba,
} from '../../src/core/bandMathShader';
import { configureDuckDBBaseUrl } from '../../src/core/duckdbGeoParquet';

describe('GPU WebGL Band-Math Shader & Evaluator', () => {
  it('compiles safe presets and custom expressions into GLSL and rejects unsafe input', () => {
    expect(buildBandMathGlsl('ndvi')).toContain('b0 - b1');
    expect(buildBandMathGlsl(undefined, '(nir - red) / (nir + red)')).toBe(
      '( b0 - b1 ) / ( b0 + b1 )',
    );
    const shader = buildBandMathFragmentShader({ preset: 'ndvi', colormap: 'rdylgn' });
    expect(shader).toContain('gl_FragColor');
    expect(shader).toContain('texture2D(u_bands, v_uv)');

    expect(() => buildBandMathGlsl(undefined, 'system("rm -rf /")')).toThrow();
    expect(() => buildBandMathGlsl(undefined, 'b0 + unknown_var')).toThrow();
  });

  it('evaluates NDVI, custom expressions, hillshade, slope, and nodata masks deterministically', () => {
    const nir = new Float32Array([0.8, 0.2, 0.5, -9999]);
    const red = new Float32Array([0.2, 0.8, 0.5, 0.1]);

    const ndvi = evaluateBandMathRgba(
      { width: 2, height: 2, b0: nir, b1: red },
      { preset: 'ndvi', nodata: -9999, vmin: -1, vmax: 1 },
    );
    expect(ndvi.rgba.length).toBe(16);
    // Pixel 0 (NDVI = +0.6): opaque greenish
    expect(ndvi.rgba[3]).toBe(255);
    expect(ndvi.rgba[1]).toBeGreaterThan(ndvi.rgba[0]);
    // Pixel 1 (NDVI = -0.6): opaque reddish
    expect(ndvi.rgba[7]).toBe(255);
    expect(ndvi.rgba[4]).toBeGreaterThan(ndvi.rgba[5]);
    // Pixel 3 (nodata): transparent
    expect(ndvi.rgba[15]).toBe(0);

    const custom = evaluateBandMathRgba(
      { width: 2, height: 2, b0: nir, b1: red },
      { expression: '(nir - red) * 2.0', nodata: -9999 },
    );
    expect(custom.rgba[3]).toBe(255);
    expect(custom.rgba[15]).toBe(0);

    const dem = new Float32Array([
      10, 20, 30,
      10, 25, 40,
      10, 30, 50,
    ]);
    const hs = evaluateBandMathRgba(
      { width: 3, height: 3, b0: dem },
      { preset: 'hillshade', cellSize: 10 },
    );
    expect(hs.rgba.length).toBe(36);
    expect(hs.rgba[3]).toBe(255);

    const sl = evaluateBandMathRgba(
      { width: 3, height: 3, b0: dem },
      { preset: 'slope', cellSize: 10 },
    );
    expect(sl.vmax).toBeGreaterThan(0);
  });

  it('preserves signed denominators, leading-decimal/sci literals, b2 nodata, and explicit vmin/vmax', () => {
    expect(buildBandMathGlsl('ndbi')).toBe('(b1 - b0) / (b1 + b0)');
    expect(buildBandMathGlsl('evi')).not.toContain('abs(');
    expect(buildBandMathGlsl('savi')).not.toContain('abs(');
    expect(buildBandMathGlsl('nbr')).not.toContain('abs(');

    // Leading decimal (.5) and scientific notation (1e-2)
    const lit = evaluateBandMathRgba(
      { width: 2, height: 1, b0: new Float32Array([1.0, 2.0]) },
      { expression: 'b0 + .5 + 1e-2', vmin: 0 },
    );
    expect(lit.vmin).toBe(0);
    expect(lit.vmax).toBeCloseTo(2.51, 2);

    // b2 nodata masking for EVI
    const evi = evaluateBandMathRgba(
      {
        width: 2,
        height: 1,
        b0: new Float32Array([0.8, 0.8]),
        b1: new Float32Array([0.2, 0.2]),
        b2: new Float32Array([0.1, -9999]),
      },
      { preset: 'evi', nodata: -9999 },
    );
    expect(evi.rgba[3]).toBe(255);
    expect(evi.rgba[7]).toBe(0);

    // Origin-root DuckDB base URL '/' is accepted without error
    expect(() => configureDuckDBBaseUrl('/')).not.toThrow();
    expect(() => configureDuckDBBaseUrl(null)).not.toThrow();
  });

  it('allows configuring a local offline DuckDB-Wasm base URL', () => {
    expect(() => configureDuckDBBaseUrl('http://127.0.0.1:8765/')).not.toThrow();
    expect(() => configureDuckDBBaseUrl(null)).not.toThrow();
  });
});
