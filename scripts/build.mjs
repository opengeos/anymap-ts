#!/usr/bin/env node
/**
 * Unified esbuild runner for all 16 anymap-ts backend bundles and the
 * code-split CDN bundle.
 *
 * Usage:
 *   node scripts/build.mjs                           # build all 16 backends + cdn
 *   node scripts/build.mjs --targets=maplibre,leaflet
 *   node scripts/build.mjs --targets=maplibre --sourcemap
 *   node scripts/build.mjs --targets=maplibre --watch
 */

import { rmSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import * as esbuild from 'esbuild';
import { isolateMaplibreRegistry } from './isolateMaplibreRegistry.mjs';

const __dirname = dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = resolve(__dirname, '..');
const STATIC_DIR = resolve(REPO_ROOT, 'anymap_ts', 'static');
const CDN_DIR = resolve(STATIC_DIR, 'cdn');

const MAPBOX_CDN_ALIAS = { 'mapbox-gl': './mapbox-gl-must-load-from-cdn' };
const NODE_EXTERNALS = ['path', 'fs', 'node:module'];
const CESIUM_BASE_URL = '"https://cesium.com/downloads/cesiumjs/releases/1.148/Build/Cesium/"';

const BACKEND_CONFIGS = {
  maplibre: {
    entryPoints: ['src/maplibre/index.ts'],
    outfile: 'anymap_ts/static/maplibre.js',
    alias: MAPBOX_CDN_ALIAS,
    loader: { '.css': 'css' },
    external: NODE_EXTERNALS,
    isolateTarget: resolve(STATIC_DIR, 'maplibre.js'),
  },
  mapbox: {
    entryPoints: ['src/mapbox/index.ts'],
    outfile: 'anymap_ts/static/mapbox.js',
    alias: MAPBOX_CDN_ALIAS,
    loader: { '.css': 'css' },
    external: NODE_EXTERNALS,
    isolateTarget: resolve(STATIC_DIR, 'mapbox.js'),
  },
  leaflet: {
    entryPoints: ['src/leaflet/index.ts'],
    outfile: 'anymap_ts/static/leaflet.js',
    alias: MAPBOX_CDN_ALIAS,
    loader: { '.css': 'css', '.png': 'dataurl' },
  },
  deckgl: {
    entryPoints: ['src/deckgl/index.ts'],
    outfile: 'anymap_ts/static/deckgl.js',
    loader: { '.css': 'css' },
    external: NODE_EXTERNALS,
  },
  openlayers: {
    entryPoints: ['src/openlayers/index.ts'],
    outfile: 'anymap_ts/static/openlayers.js',
    alias: MAPBOX_CDN_ALIAS,
    loader: { '.css': 'css' },
  },
  cesium: {
    entryPoints: ['src/cesium/index.ts'],
    outfile: 'anymap_ts/static/cesium.js',
    alias: {
      ...MAPBOX_CDN_ALIAS,
      cesium: './node_modules/cesium/Build/Cesium/index.js',
      'cesium-widgets-css': './node_modules/cesium/Build/Cesium/Widgets/widgets.css',
    },
    define: { CESIUM_BASE_URL },
    loader: { '.css': 'css' },
  },
  keplergl: {
    entryPoints: ['src/keplergl/index.ts'],
    outfile: 'anymap_ts/static/keplergl.js',
    alias: MAPBOX_CDN_ALIAS,
    loader: { '.css': 'css' },
  },
  potree: {
    entryPoints: ['src/potree/index.ts'],
    outfile: 'anymap_ts/static/potree.js',
    alias: MAPBOX_CDN_ALIAS,
    loader: { '.css': 'css' },
  },
  geolibre: {
    entryPoints: ['src/geolibre/index.ts'],
    outfile: 'anymap_ts/static/geolibre.js',
  },
  googlemaps: {
    entryPoints: ['src/googlemaps/index.ts'],
    outfile: 'anymap_ts/static/googlemaps.js',
    loader: { '.css': 'css' },
  },
  rustgis: {
    entryPoints: ['src/rustgis/index.ts'],
    outfile: 'anymap_ts/static/rustgis.js',
  },
  arcgis: {
    entryPoints: ['src/arcgis/index.ts'],
    outfile: 'anymap_ts/static/arcgis.js',
    loader: { '.css': 'css' },
  },
  d3geo: {
    entryPoints: ['src/d3geo/index.ts'],
    outfile: 'anymap_ts/static/d3geo.js',
    loader: { '.css': 'css' },
  },
  globegl: {
    entryPoints: ['src/globegl/index.ts'],
    outfile: 'anymap_ts/static/globegl.js',
    loader: { '.css': 'css' },
  },
  azuremaps: {
    entryPoints: ['src/azuremaps/index.ts'],
    outfile: 'anymap_ts/static/azuremaps.js',
    loader: { '.css': 'css' },
  },
  echarts: {
    entryPoints: ['src/echarts/index.ts'],
    outfile: 'anymap_ts/static/echarts.js',
    loader: { '.css': 'css' },
  },
  cdn: {
    entryPoints: {
      maplibre: 'src/maplibre/index.ts',
      mapbox: 'src/mapbox/index.ts',
      deckgl: 'src/deckgl/index.ts',
      openlayers: 'src/openlayers/index.ts',
      leaflet: 'src/leaflet/index.ts',
      potree: 'src/potree/index.ts',
    },
    outdir: 'anymap_ts/static/cdn',
    splitting: true,
    alias: MAPBOX_CDN_ALIAS,
    loader: { '.css': 'css', '.png': 'dataurl' },
    external: NODE_EXTERNALS,
    cleanDir: CDN_DIR,
    isolateTarget: CDN_DIR,
  },
};

export const ALL_TARGETS = Object.keys(BACKEND_CONFIGS);

function parseArgs(argv) {
  let targets = null;
  let sourcemap = false;
  let watch = false;
  const positional = [];

  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--sourcemap') {
      sourcemap = true;
    } else if (arg === '--watch') {
      watch = true;
    } else if (arg.startsWith('--targets=')) {
      targets = arg
        .slice('--targets='.length)
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);
    } else if (arg === '--targets' && i + 1 < argv.length) {
      i += 1;
      targets = argv[i]
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);
    } else if (!arg.startsWith('-')) {
      positional.push(arg);
    }
  }

  const selected = targets ?? (positional.length > 0 ? positional : ALL_TARGETS);
  if (selected.length === 0) {
    console.error(
      `No build targets selected. Valid targets: ${ALL_TARGETS.join(', ')}`,
    );
    process.exit(1);
  }
  for (const name of selected) {
    if (!Object.prototype.hasOwnProperty.call(BACKEND_CONFIGS, name)) {
      console.error(
        `Unknown build target '${name}'. Valid targets: ${ALL_TARGETS.join(', ')}`,
      );
      process.exit(1);
    }
  }
  return { targets: selected, sourcemap, watch };
}

function makeEsbuildOptions(name, { sourcemap }) {
  const spec = BACKEND_CONFIGS[name];
  const { isolateTarget, cleanDir, ...esbuildFields } = spec;
  const plugins = [];

  if (isolateTarget) {
    plugins.push({
      name: `isolate-maplibre-registry-${name}`,
      setup(build) {
        build.onEnd((result) => {
          if (result.errors.length === 0) {
            isolateMaplibreRegistry(isolateTarget);
          }
        });
      },
    });
  }

  return {
    cleanDir,
    options: {
      absWorkingDir: REPO_ROOT,
      bundle: true,
      format: 'esm',
      minify: true,
      sourcemap,
      plugins,
      ...esbuildFields,
    },
  };
}

async function run() {
  const { targets, sourcemap, watch } = parseArgs(process.argv.slice(2));

  if (watch) {
    const contexts = [];
    for (const name of targets) {
      const { cleanDir, options } = makeEsbuildOptions(name, { sourcemap });
      if (cleanDir) rmSync(cleanDir, { recursive: true, force: true });
      const ctx = await esbuild.context(options);
      await ctx.watch();
      contexts.push(ctx);
    }
    console.log(`Watching targets: ${targets.join(', ')}`);
    const shutdown = async () => {
      await Promise.all(contexts.map((ctx) => ctx.dispose()));
      process.exit(0);
    };
    process.on('SIGINT', shutdown);
    process.on('SIGTERM', shutdown);
    return;
  }

  for (const name of targets) {
    const { cleanDir, options } = makeEsbuildOptions(name, { sourcemap });
    if (cleanDir) rmSync(cleanDir, { recursive: true, force: true });
    await esbuild.build(options);
  }
  console.log(`Built ${targets.length} target(s): ${targets.join(', ')}`);
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
