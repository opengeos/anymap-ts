#!/usr/bin/env node
/**
 * Performance benchmark harness for anymap-ts binary GeoArrow unpacking
 * (executing the real src/core/geoarrow.ts unpackGeoArrowPoints implementation)
 * and static bundle footprint tracking.
 *
 * Usage: node scripts/benchmark_perf.mjs [--points 100000] [--json]
 */

import fs from 'node:fs';
import path from 'node:path';
import { performance } from 'node:perf_hooks';
import { fileURLToPath } from 'node:url';
import esbuild from 'esbuild';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, '..');
const STATIC_DIR = path.resolve(REPO_ROOT, 'anymap_ts', 'static');
const GEOARROW_SRC = path.resolve(REPO_ROOT, 'src', 'core', 'geoarrow.ts');

function parseNumPoints(argv) {
  const pointsIdx = argv.indexOf('--points');
  if (pointsIdx < 0) return 100_000;
  const raw = argv[pointsIdx + 1];
  if (!raw || !/^\d+$/.test(raw)) {
    console.error(`Invalid --points value: ${raw ?? '(missing)'}. Expected an integer >= 1000.`);
    process.exit(1);
  }
  const parsed = Number(raw);
  if (!Number.isSafeInteger(parsed) || parsed < 1000) {
    console.error(`Invalid --points value: ${raw}. Expected an integer >= 1000.`);
    process.exit(1);
  }
  return parsed;
}

const args = process.argv.slice(2);
const numPoints = parseNumPoints(args);
const jsonOutput = args.includes('--json');
const assertBudget = args.includes('--assert-budget');

// Bundle src/core/geoarrow.ts in memory and import the real unpackGeoArrowPoints
const built = esbuild.buildSync({
  entryPoints: [GEOARROW_SRC],
  bundle: true,
  format: 'esm',
  platform: 'neutral',
  write: false,
});
const code = built.outputFiles[0].text;
const geoarrowMod = await import(
  `data:text/javascript;base64,${Buffer.from(code, 'utf8').toString('base64')}`
);
const { unpackGeoArrowPoints } = geoarrowMod;

// 1. Prepare packed binary buffers matching anywidget comm DataView frames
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

const dvPos = new DataView(positions.buffer);
const dvCol = new DataView(colors.buffer);
const dvRad = new DataView(radii.buffer);

// 2. Benchmark the actual src/core/geoarrow.ts unpackGeoArrowPoints() path
const t1 = performance.now();
const unpacked = unpackGeoArrowPoints(
  { length: numPoints },
  [dvPos, dvCol, dvRad],
);
const zeroCopyUnpackMs = performance.now() - t1;

// 3. Measure bundle footprints
const bundles = {};
if (fs.existsSync(STATIC_DIR)) {
  for (const name of fs.readdirSync(STATIC_DIR).filter((f) => f.endsWith('.js')).sort()) {
    bundles[name] = fs.statSync(path.join(STATIC_DIR, name)).size;
  }
}

const mem = process.memoryUsage();
const report = {
  numPoints,
  sourceModule: 'src/core/geoarrow.ts',
  synthesizeMs: Number(packMs.toFixed(3)),
  packMs: Number(packMs.toFixed(3)),
  zeroCopyUnpackMs: Number(zeroCopyUnpackMs.toFixed(4)),
  zeroCopyVerified:
    unpacked.length === numPoints &&
    unpacked.positions.buffer === positions.buffer &&
    unpacked.colors.buffer === colors.buffer &&
    unpacked.radii.buffer === radii.buffer,
  bytesTotal: positions.byteLength + colors.byteLength + radii.byteLength,
  heapUsedMB: Number((mem.heapUsed / 1024 / 1024).toFixed(2)),
  bundles,
};

if (jsonOutput) {
  console.log(JSON.stringify(report, null, 2));
} else {
  console.log(`anymap-ts Performance Benchmark (${numPoints.toLocaleString()} points)`);
  console.log(`  Source module:               ${report.sourceModule}`);
  console.log(`  Fixture synthesis time:      ${report.synthesizeMs} ms (${(report.bytesTotal / 1024 / 1024).toFixed(2)} MB)`);
  console.log(`  Zero-copy unpack time:       ${report.zeroCopyUnpackMs} ms (zero-copy=${report.zeroCopyVerified})`);
  console.log(`  Heap used:                   ${report.heapUsedMB} MB`);
  console.log(`  Tracked JS bundles:          ${Object.keys(bundles).length}`);
}

if (assertBudget) {
  const errors = [];
  if (!report.zeroCopyVerified) {
    errors.push('Zero-copy buffer identity check failed');
  }
  if (report.zeroCopyUnpackMs > 50) {
    errors.push(`Zero-copy unpack time ${report.zeroCopyUnpackMs} ms exceeded 50 ms budget`);
  }
  if (errors.length > 0) {
    console.error('Performance budget failed:\n  - ' + errors.join('\n  - '));
    process.exit(1);
  }
}
