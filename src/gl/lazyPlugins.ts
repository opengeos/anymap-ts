/**
 * Cached dynamic plugin loader registry for heavy optional mapping libraries.
 *
 * Centralizing dynamic `import()` calls ensures:
 * - Split CDN builds (`npm run build:cdn`) emit separate on-demand chunks instead
 *   of bloating initial entry bundles.
 * - Duplicate concurrent loads share a single in-flight Promise.
 * - Callers and diagnostics can inspect which optional plugins have been loaded.
 */

const loadedPlugins = new Set<string>();
const inflightPromises = new Map<string, Promise<unknown>>();

function loadCached<T>(pluginName: string, loader: () => Promise<T>): Promise<T> {
  const existing = inflightPromises.get(pluginName) as Promise<T> | undefined;
  if (existing) {
    return existing;
  }
  const promise = loader()
    .then((mod) => {
      loadedPlugins.add(pluginName);
      return mod;
    })
    .catch((err) => {
      inflightPromises.delete(pluginName);
      throw err;
    });
  inflightPromises.set(pluginName, promise);
  return promise;
}

/** Return the sorted list of optional plugin identifiers loaded in this session. */
export function getLoadedPlugins(): string[] {
  return Array.from(loadedPlugins).sort();
}

/** Check whether a named optional plugin has finished loading. */
export function isPluginLoaded(pluginName: string): boolean {
  return loadedPlugins.has(pluginName);
}

/** Reset registry state (intended for unit tests only). */
export function resetLoadedPluginsForTests(): void {
  loadedPlugins.clear();
  inflightPromises.clear();
}

export async function loadTurfRouteHelpers() {
  return loadCached('turf-route', async () => {
    const [{ default: along }, { default: length }, { lineString }] = await Promise.all([
      import('@turf/along'),
      import('@turf/length'),
      import('@turf/helpers'),
    ]);
    return { along, length, lineString };
  });
}

export async function loadPMTiles() {
  return loadCached('pmtiles', () => import('pmtiles'));
}

export async function loadGaussianSplatLayer() {
  return loadCached('gaussian-splat', () => import('../maplibre/gaussianSplatLayer'));
}

export async function loadMapLibreComponents() {
  return loadCached('maplibre-gl-components', () => import('maplibre-gl-components'));
}

export async function loadDeckMapLibreOverlay() {
  return loadCached('deckgl-maplibre', () => import('@deck.gl/maplibre'));
}

export async function loadDeckMapboxOverlay() {
  return loadCached('deckgl-mapbox', () => import('@deck.gl/mapbox'));
}

export async function loadDeckLayers() {
  return loadCached('deckgl-layers', () => import('@deck.gl/layers'));
}

export async function loadDeckAggregationLayers() {
  return loadCached('deckgl-aggregation-layers', () => import('@deck.gl/aggregation-layers'));
}

export async function loadDeckGeoLayers() {
  return loadCached('deckgl-geo-layers', () => import('@deck.gl/geo-layers'));
}

export async function loadDeckMeshLayers() {
  return loadCached('deckgl-mesh-layers', () => import('@deck.gl/mesh-layers'));
}

export async function loadZarrLayer() {
  return loadCached('zarr-layer', () => import('@carbonplan/zarr-layer'));
}

export async function loadCogLayer() {
  return loadCached('cog-layer', () => import('@developmentseed/deck.gl-geotiff'));
}

export async function loadLidarPlugin() {
  return loadCached('lidar', () => import('maplibre-gl-lidar'));
}

export async function loadGeoPhotoPlugin() {
  return loadCached('geophoto', () => import('maplibre-gl-geophoto'));
}

export async function loadGeoAgentPlugin() {
  return loadCached('geoagent', () => import('maplibre-gl-geoagent'));
}
