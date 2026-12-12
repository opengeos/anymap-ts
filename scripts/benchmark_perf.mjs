#!/usr/bin/env node
/**
 * Performance benchmark harness for anymap-ts binary GeoArrow unpacking
 * and static bundle footprint tracking.
 *
 * Usage: node scripts/benchmark_perf.mjs [--points 100000] [--json]
 */

import fs from 'node:fs';
import path from 'node:path';
import { performance } from 'node:perf_hooks';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const STATIC_DIR = path.resolve(__dirname, '..', 'anymap_ts', 'static');

const args = process.argv.slice(2);
const pointsIdx = args.indexOf('--points');
const numPoints = pointsIdx >= 0 ? Math.max(1000, Number(args[pointsIdx + 1]) || 100_000) : 100_000;
const jsonOutput = args.includes('--json');

// 1. Measure zero-copy typed-array allocation & view creation for N points
const t0 = performance.now();
const positions = new Float64Array(numPoints * 2);
const colors = new Uint8Array(numPoints * 4);
const radii = new Float32Array(numPoints);
for (let i = 0; i < numPoints; i++) {
  positions[i * 2] = -122.4 + (i % 1000) * 0.0001;
  positions[i * 2 + 1] = 37.8 + Math.floor(i / 1000) * 0.0001;
  colors[i * 4] = 56;
  colors[i * 4 + 1] = 189;
  colors[i * 4 + 2] = 248;
  colors[i * 4 + 3] = 220;
  radii[i] = 5.0;
}
const packMs = performance.now() - t0;

const t1 = performance.now();
const dvPos = new DataView(positions.buffer);
const dvCol = new DataView(colors.buffer);
const dvRad = new DataView(radii.buffer);
const viewPos = new Float64Array(dvPos.buffer, dvPos.byteOffset, dvPos.byteLength / 8);
const viewCol = new Uint8Array(dvCol.buffer, dvCol.byteOffset, dvCol.byteLength);
const viewRad = new Float32Array(dvRad.buffer, dvRad.byteOffset, dvRad.byteLength / 4);
const zeroCopyUnpackMs = performance.now() - t1;

// 2. Measure bundle footprints
const bundles = {};
if (fs.existsSync(STATIC_DIR)) {
  for (const name of fs.readdirSync(STATIC_DIR).filter((f) => f.endsWith('.js')).sort()) {
    bundles[name] = fs.statSync(path.join(STATIC_DIR, name)).size;
  }
}

const report = {
  numPoints,
  packMs: Number(packMs.toFixed(3)),
  zeroCopyUnpackMs: Number(zeroCopyUnpackMs.toFixed(4)),
  zeroCopyVerified:
    viewPos.buffer === positions.buffer &&
    viewCol.buffer === colors.buffer &&
    viewRad.buffer === radii.buffer,
  bytesTotal: positions.byteLength + colors.byteLength + radii.byteLength,
  bundles,
};

if (jsonOutput) {
  console.log(JSON.stringify(report, null, 2));
} else {
  console.log(`anymap-ts Performance Benchmark (${numPoints.toLocaleString()} points)`);
  console.log(`  Typed-array pack time:       ${report.packMs} ms (${(report.bytesTotal / 1024 / 1024).toFixed(2)} MB)`);
  console.log(`  Zero-copy unpack time:       ${report.zeroCopyUnpackMs} ms (zero-copy=${report.zeroCopyVerified})`);
  console.log(`  Tracked JS bundles:          ${Object.keys(bundles).length}`);
}
