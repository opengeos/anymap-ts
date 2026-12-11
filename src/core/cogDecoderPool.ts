/**
 * The decoder pool every deck.gl COGLayer in anymap-ts uses.
 *
 * deck.gl-geotiff's default pool starts its workers from a `worker.js` file
 * beside the module (`new URL('./worker.js', import.meta.url)`). An anywidget
 * bundle is one file, so that worker never loads and every tile fails with
 * "Decoder worker failed to load". A pool without a worker factory decodes on
 * the main thread instead, which works wherever the bundle runs.
 */

import { DecoderPool } from '@developmentseed/geotiff';

let pool: DecoderPool | null = null;

/**
 * Returns the shared main-thread decoder pool, creating it on first use.
 *
 * @returns The pool to pass as a COGLayer's `pool` prop.
 */
export function cogDecoderPool(): DecoderPool {
  pool ??= new DecoderPool();
  return pool;
}
