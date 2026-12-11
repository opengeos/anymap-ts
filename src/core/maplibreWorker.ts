/**
 * Points MapLibre GL JS at a worker inlined into this bundle.
 *
 * MapLibre 6 ships as ESM only and loads its worker from a separate file next
 * to `maplibre-gl.mjs`. An anywidget bundle is a single file served from the
 * Jupyter server (or embedded in exported HTML), so there is no such file to
 * fetch. The worker script is self-contained, so esbuild inlines it as text
 * here and MapLibre starts it from a same-origin Blob URL, which also keeps
 * maps working offline.
 *
 * Import this module for its side effect from every entry point whose bundle
 * carries MapLibre, before any map is created.
 */

import { getVersion, setWorkerUrl } from 'maplibre-gl';
import workerSource from 'maplibre-gl/dist/maplibre-gl-worker.mjs' with { type: 'text' };

const WORKER_URL_KEY = Symbol.for(`anymap-ts.maplibre-worker-url.${getVersion()}`);

type WorkerUrlHolder = { [WORKER_URL_KEY]?: string };

/**
 * Creates the worker Blob URL once per page and hands it to MapLibre.
 *
 * Each anywidget bundle has its own MapLibre copy, so every copy must be told;
 * the Blob URL itself is shared per MapLibre version through `globalThis`.
 */
function installMaplibreWorker(): void {
  if (typeof Blob === 'undefined' || typeof URL.createObjectURL !== 'function') return;
  const holder = globalThis as WorkerUrlHolder;
  let url = holder[WORKER_URL_KEY];
  if (!url) {
    url = URL.createObjectURL(new Blob([workerSource], { type: 'text/javascript' }));
    holder[WORKER_URL_KEY] = url;
  }
  setWorkerUrl(url);
}

installMaplibreWorker();
