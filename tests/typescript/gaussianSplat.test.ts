import { describe, it, expect } from 'vitest';
import {
  computeAnisotropicEllipse,
  parsePlySplatBuffer,
  parseSplatBuffer,
  parseSpzSplatBuffer,
  sortSplatsBackToFront,
} from '../../src/maplibre/gaussianSplatLayer';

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
    expect(parsed.ellipses.length).toBe(6);
    expect(parsed.rotations.length).toBe(8);
  });

  it('computes anisotropic covariance ellipses and sorts splats back-to-front', () => {
    // Stretched 4:1 along x axis -> aspect ratio close to 4
    const [cosT, sinT, aspect] = computeAnisotropicEllipse(4.0, 1.0, 1.0, 1, 0, 0, 0);
    expect(Math.hypot(cosT, sinT)).toBeCloseTo(1.0, 4);
    expect(aspect).toBeCloseTo(4.0, 2);

    const positions = new Float32Array([0, 0, 1, 0, 0, 10, 0, 0, 5]);
    const sorted = sortSplatsBackToFront(positions, [0, 0, 1]);
    expect(Array.from(sorted)).toEqual([1, 2, 0]);
  });

  it('parses ASCII and binary little-endian PLY Gaussian Splat files', () => {
    const asciiPly = [
      'ply',
      'format ascii 1.0',
      'element vertex 2',
      'property float x',
      'property float y',
      'property float z',
      'property uchar red',
      'property uchar green',
      'property uchar blue',
      'end_header',
      '1.5 2.5 3.5 255 0 128',
      '-1.0 0.0 2.0 0 255 64',
    ].join('\n');
    const parsedAscii = parsePlySplatBuffer(new TextEncoder().encode(asciiPly).buffer);
    expect(parsedAscii.count).toBe(2);
    expect(parsedAscii.positions[0]).toBeCloseTo(1.5);
    expect(parsedAscii.colors[0]).toBeCloseTo(1.0);
    expect(parsedAscii.colors[5]).toBeCloseTo(1.0);

    // Binary little-endian PLY
    const header = [
      'ply',
      'format binary_little_endian 1.0',
      'element vertex 1',
      'property float x',
      'property float y',
      'property float z',
      'property float scale_0',
      'property float scale_1',
      'property float scale_2',
      'end_header\n',
    ].join('\n');
    const hdrBytes = new TextEncoder().encode(header);
    const bin = new Uint8Array(hdrBytes.length + 24);
    bin.set(hdrBytes, 0);
    const dv = new DataView(bin.buffer, hdrBytes.length);
    dv.setFloat32(0, 7.0, true);
    dv.setFloat32(4, 8.0, true);
    dv.setFloat32(8, 9.0, true);
    dv.setFloat32(12, 0.0, true); // exp(0)=1
    dv.setFloat32(16, -1.0, true);
    dv.setFloat32(20, -1.0, true);

    const parsedBin = parsePlySplatBuffer(bin.buffer);
    expect(parsedBin.count).toBe(1);
    expect(Array.from(parsedBin.positions)).toEqual([7, 8, 9]);
    expect(parsedBin.ellipses[2]).toBeGreaterThan(2.0);
  });

  it('parses uncompressed NGSP SPZ buffers and rejects invalid magic', async () => {
    // 1 point: 16-byte header + 9 pos + 1 alpha + 3 color + 3 scale + 3 rot = 35 bytes
    const raw = new Uint8Array(35);
    const dv = new DataView(raw.buffer);
    dv.setUint32(0, 0x5053474e, true); // "NGSP"
    dv.setUint32(4, 2, true); // version
    dv.setUint32(8, 1, true); // numPoints=1
    raw[13] = 12; // fracBits=12 -> 4096 units = 1.0
    // x = 4096 (0x001000)
    raw[16] = 0x00;
    raw[17] = 0x10;
    raw[18] = 0x00;
    raw[25] = 255; // alpha
    raw[26] = 255; // r
    raw[27] = 0; // g
    raw[28] = 128; // b

    const parsed = await parseSpzSplatBuffer(raw.buffer);
    expect(parsed.count).toBe(1);
    expect(parsed.positions[0]).toBeCloseTo(1.0, 2);
    expect(parsed.colors[0]).toBeCloseTo(1.0, 2);

    await expect(parseSpzSplatBuffer(new Uint8Array(20).buffer)).rejects.toThrow(/Invalid SPZ magic/);
  });
});
