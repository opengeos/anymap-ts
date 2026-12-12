#!/usr/bin/env node
/**
 * CI bundle size budget checker for anymap-ts static and code-split CDN bundles.
 *
 * Exits with code 1 if any bundle or split CDN entry exceeds its maximum allowed size.
 * Pass `--report` to print a detailed summary of split CDN chunk sizes.
 */

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const STATIC_DIR = path.resolve(__dirname, '..', 'anymap_ts', 'static');
const CDN_DIR = path.join(STATIC_DIR, 'cdn');

// Max allowed sizes in MB (binary megabytes = 1024 * 1024 bytes) for single-file bundles
const BUDGETS_MB = {
  'maplibre.js': 21.0,
  'mapbox.js': 18.0,
  'cesium.js': 5.5,
  'deckgl.js': 3.5,
  'globegl.js': 2.5,
  'potree.js': 1.2,
  'openlayers.js': 1.0,
  'leaflet.js': 0.35,
  'd3geo.js': 0.25,
  'azuremaps.js': 0.10,
  'echarts.js': 1.0,
  'geolibre.js': 0.1,
  'googlemaps.js': 0.1,
  'rustgis.js': 0.1,
  'arcgis.js': 0.1,
  'keplergl.js': 0.1,
  'maplibre.css': 0.6,
  'mapbox.css': 0.45,
};

// Max allowed sizes in MB for code-split CDN entry chunks (eager initial payload)
const CDN_ENTRY_BUDGETS_MB = {
  'maplibre.js': 0.45,
  'mapbox.js': 0.25,
  'deckgl.js': 0.25,
  'leaflet.js': 0.3,
  'openlayers.js': 0.8,
  'potree.js': 0.5,
};

const REQUIRE_ALL = process.env.CI === 'true' || process.argv.includes('--strict');
const PRINT_REPORT = process.argv.includes('--report');
let failed = false;

console.log('Checking anymap-ts static bundle size budgets:');
for (const [filename, maxMb] of Object.entries(BUDGETS_MB)) {
  const filePath = path.join(STATIC_DIR, filename);
  if (!fs.existsSync(filePath)) {
    if (REQUIRE_ALL) {
      console.error(`  [MISS] ${filename} (required in CI/strict mode, not built)`);
      failed = true;
    } else {
      console.warn(`  [SKIP] ${filename} (not built)`);
    }
    continue;
  }
  const bytes = fs.statSync(filePath).size;
  const mb = bytes / (1024 * 1024);
  const status = mb <= maxMb ? 'OK  ' : 'FAIL';
  console.log(`  [${status}] ${filename.padEnd(18)} ${mb.toFixed(2).padStart(6)} MB / ${maxMb.toFixed(2)} MB`);
  if (mb > maxMb) {
    failed = true;
  }
}

if (fs.existsSync(CDN_DIR)) {
  console.log('\nChecking code-split CDN entry chunk budgets:');
  for (const [filename, maxMb] of Object.entries(CDN_ENTRY_BUDGETS_MB)) {
    const filePath = path.join(CDN_DIR, filename);
    if (!fs.existsSync(filePath)) {
      if (REQUIRE_ALL) {
        console.error(`  [MISS] cdn/${filename} (required in CI/strict mode, not built)`);
        failed = true;
      } else {
        console.warn(`  [SKIP] cdn/${filename} (not built)`);
      }
      continue;
    }
    const bytes = fs.statSync(filePath).size;
    const mb = bytes / (1024 * 1024);
    const status = mb <= maxMb ? 'OK  ' : 'FAIL';
    console.log(`  [${status}] ${('cdn/' + filename).padEnd(18)} ${mb.toFixed(2).padStart(6)} MB / ${maxMb.toFixed(2)} MB`);
    if (mb > maxMb) {
      failed = true;
    }
  }

  if (PRINT_REPORT) {
    const chunks = fs
      .readdirSync(CDN_DIR)
      .filter((f) => f.endsWith('.js'))
      .map((f) => ({ name: f, bytes: fs.statSync(path.join(CDN_DIR, f)).size }))
      .sort((a, b) => b.bytes - a.bytes);
    console.log(`\nSplit CDN chunks (${chunks.length} JS files):`);
    for (const chunk of chunks.slice(0, 15)) {
      console.log(`  ${chunk.name.padEnd(36)} ${(chunk.bytes / 1024).toFixed(1).padStart(8)} KB`);
    }
  }
} else if (REQUIRE_ALL) {
  console.error('\n  [MISS] cdn/ directory (required in CI/strict mode, run npm run build:cdn)');
  failed = true;
} else {
  console.warn('\n  [SKIP] cdn/ directory (not built locally)');
}

if (failed) {
  console.error('\nBundle size budget exceeded! Inspect newly imported dependencies or move heavy plugins behind dynamic import().');
  process.exit(1);
}

console.log('\nAll bundle sizes within budget.');
