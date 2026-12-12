#!/usr/bin/env node
/**
 * CI bundle size budget checker for anymap-ts static bundles.
 *
 * Exits with code 1 if any bundle exceeds its maximum allowed size.
 * Budgets include generous headroom (~15%) above current minified sizes to
 * catch accidental unshaken dependency regressions without blocking normal
 * feature growth.
 */

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const STATIC_DIR = path.resolve(__dirname, '..', 'anymap_ts', 'static');

// Max allowed sizes in MB (binary megabytes = 1024 * 1024 bytes)
const BUDGETS_MB = {
  'maplibre.js': 21.0,
  'mapbox.js': 18.0,
  'cesium.js': 5.5,
  'deckgl.js': 3.5,
  'potree.js': 1.2,
  'openlayers.js': 1.0,
  'leaflet.js': 0.35,
  'geolibre.js': 0.1,
  'keplergl.js': 0.1,
  'maplibre.css': 0.6,
  'mapbox.css': 0.45,
};

const REQUIRE_ALL = process.env.CI === 'true' || process.argv.includes('--strict');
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
  console.log(`  [${status}] ${filename.padEnd(16)} ${mb.toFixed(2).padStart(6)} MB / ${maxMb.toFixed(2)} MB`);
  if (mb > maxMb) {
    failed = true;
  }
}

if (failed) {
  console.error('\nBundle size budget exceeded! Inspect newly imported dependencies or move heavy plugins behind dynamic import().');
  process.exit(1);
}

console.log('\nAll bundle sizes within budget.');
