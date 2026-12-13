/**
 * Renames MapLibre's private `_classRegistryKey` in built bundles.
 *
 * MapLibre sets that property permanently on the global `Set` and `Error`, and
 * Mapbox GL JS reads a property of the same name, so with both on one page every
 * Mapbox tile fails with "Cannot read properties of undefined (reading 'omit')".
 * A notebook can hold both, and mapbox.js itself bundles MapLibre through
 * maplibre-gl-components. Every bundle (or code-split directory) that carries
 * MapLibre needs this step.
 *
 * Usage: node scripts/isolateMaplibreRegistry.mjs <bundle.js|dir>...
 */
import { readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

function collectJsFiles(target) {
  const stat = statSync(target);
  if (stat.isDirectory()) {
    return readdirSync(target)
      .filter((name) => name.endsWith('.js'))
      .map((name) => join(target, name));
  }
  return [target];
}

export function isolateMaplibreRegistry(target) {
  const files = collectJsFiles(target);
  let patched = 0;
  for (const file of files) {
    const source = readFileSync(file, 'utf8');
    if (!source.includes('_classRegistryKey')) continue;
    writeFileSync(file, source.replaceAll('_classRegistryKey', '_anymapMaplibreRegistryKey'));
    patched += 1;
  }
  if (patched === 0) {
    console.warn(`${target}: no _classRegistryKey found; has MapLibre renamed it?`);
  }
  return patched;
}

const isMain =
  process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url);

if (isMain) {
  for (const target of process.argv.slice(2)) {
    isolateMaplibreRegistry(target);
  }
}
