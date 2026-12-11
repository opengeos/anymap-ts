/**
 * MapLibre GL JS with its worker URL set, for the Vite-built examples.
 *
 * MapLibre 6 cannot find its worker file inside a bundler's output, so every
 * bundler needs one `setWorkerUrl()` call. vite.config.ts aliases the bare
 * 'maplibre-gl' import to this module, so the examples and the plugins they
 * load share one MapLibre copy that already knows where its worker is.
 */
import { setWorkerUrl } from 'maplibre-gl/dist/maplibre-gl.mjs';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url';

setWorkerUrl(workerUrl);

export * from 'maplibre-gl/dist/maplibre-gl.mjs';
