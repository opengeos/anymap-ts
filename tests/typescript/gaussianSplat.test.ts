import { describe, it, expect } from 'vitest';
import { parseSplatBuffer } from '../../src/maplibre/gaussianSplatLayer';

describe('Gaussian Splat .splat parser', () => {
  it('parses standard 32-byte Antimatter15 splat records accurately', () => {
    const buf = new ArrayBuffer(64); // 2 splats
    const f32 = new Float32Array(buf);
    const u8 = new Uint8Array(buf);

    // Splat 0: position (1, 2, 3), scale (0.5, 0.5, 0.5), rgba (255, 128, 0, 255)
    f32[0] = 1.0;
    f32[1] = 2.0;
    f32[2] = 3.0;
    f32[3] = 0.5;
    f32[4] = 0.5;
    f32[5] = 0.5;
    u8[24] = 255;
    u8[25] = 128;
    u8[26] = 0;
    u8[27] = 255;

    // Splat 1: position (-4, 5, -6), scale (1, 2, 3), rgba (0, 255, 255, 128)
    f32[8] = -4.0;
    f32[9] = 5.0;
    f32[10] = -6.0;
    f32[11] = 1.0;
    f32[12] = 2.0;
    f32[13] = 3.0;
    u8[56] = 0;
    u8[57] = 255;
    u8[58] = 255;
    u8[59] = 128;

    const parsed = parseSplatBuffer(buf);
    expect(parsed.count).toBe(2);
    expect(Array.from(parsed.positions)).toEqual([1, 2, 3, -4, 5, -6]);
    expect(parsed.sizes[0]).toBeCloseTo(0.5);
    expect(parsed.sizes[1]).toBeCloseTo(2.0);
    expect(parsed.colors[0]).toBeCloseTo(1.0);
    expect(parsed.colors[1]).toBeCloseTo(128 / 255);
    expect(parsed.colors[7]).toBeCloseTo(128 / 255);
  });
});
