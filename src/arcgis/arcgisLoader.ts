/**
 * Runtime CDN loader for the ArcGIS Maps SDK for JavaScript (4.x).
 *
 * Loads Esri's AMD build from `https://js.arcgis.com/<version>/` at runtime so
 * no proprietary Esri SDK code is bundled into anymap-ts.
 */

import type { ArcGISModules } from '../types/arcgis';

export const ARCGIS_JS_VERSION = '4.32';
export const ARCGIS_CDN_BASE = `https://js.arcgis.com/${ARCGIS_JS_VERSION}`;

const LOAD_KEY = Symbol.for('anymap-ts.arcgis.loader');
const PRELOADED_KEY = Symbol.for('anymap-ts.arcgis.modules');

interface LoaderGlobals {
  [LOAD_KEY]?: Promise<ArcGISModules>;
  [PRELOADED_KEY]?: ArcGISModules;
  require?: (deps: string[], cb: (...mods: unknown[]) => void, errCb?: (err: unknown) => void) => void;
}

export interface LoadArcGISOptions {
  version?: string;
  theme?: 'light' | 'dark';
}

const REQUIRED_AMD_MODULES = [
  'esri/config',
  'esri/Map',
  'esri/WebMap',
  'esri/WebScene',
  'esri/views/MapView',
  'esri/views/SceneView',
  'esri/layers/GeoJSONLayer',
  'esri/layers/FeatureLayer',
  'esri/layers/MapImageLayer',
  'esri/layers/TileLayer',
  'esri/layers/WebTileLayer',
  'esri/layers/WMSLayer',
  'esri/layers/VectorTileLayer',
  'esri/layers/GraphicsLayer',
  'esri/Graphic',
  'esri/widgets/Legend',
  'esri/widgets/LayerList',
  'esri/widgets/BasemapGallery',
  'esri/widgets/Search',
  'esri/widgets/Expand',
];

export function buildArcGISAssetUrls(options: LoadArcGISOptions = {}): {
  scriptUrl: string;
  cssUrl: string;
} {
  const version = (options.version || ARCGIS_JS_VERSION).trim();
  const theme = options.theme === 'dark' ? 'dark' : 'light';
  const base = `https://js.arcgis.com/${encodeURIComponent(version)}`;
  return {
    scriptUrl: `${base}/`,
    cssUrl: `${base}/esri/themes/${theme}/main.css`,
  };
}

function ensureCss(cssUrl: string): void {
  if (typeof document === 'undefined' || !document.head) return;
  const existing = document.head.querySelector<HTMLLinkElement>('link[data-anymap-arcgis-css]');
  if (existing) {
    if (existing.href !== cssUrl) {
      existing.href = cssUrl;
    }
    return;
  }
  const link = document.createElement('link');
  link.rel = 'stylesheet';
  link.href = cssUrl;
  link.setAttribute('data-anymap-arcgis-css', '1');
  document.head.appendChild(link);
}

function requireArcGISModules(amdRequire: NonNullable<LoaderGlobals['require']>): Promise<ArcGISModules> {
  return new Promise<ArcGISModules>((resolve, reject) => {
    try {
      amdRequire(
        REQUIRED_AMD_MODULES,
        (
          esriConfig,
          Map,
          WebMap,
          WebScene,
          MapView,
          SceneView,
          GeoJSONLayer,
          FeatureLayer,
          MapImageLayer,
          TileLayer,
          WebTileLayer,
          WMSLayer,
          VectorTileLayer,
          GraphicsLayer,
          Graphic,
          Legend,
          LayerList,
          BasemapGallery,
          Search,
          Expand,
        ) => {
          resolve({
            esriConfig: esriConfig as ArcGISModules['esriConfig'],
            Map: Map as ArcGISModules['Map'],
            WebMap: WebMap as ArcGISModules['WebMap'],
            WebScene: WebScene as ArcGISModules['WebScene'],
            MapView: MapView as ArcGISModules['MapView'],
            SceneView: SceneView as ArcGISModules['SceneView'],
            GeoJSONLayer: GeoJSONLayer as ArcGISModules['GeoJSONLayer'],
            FeatureLayer: FeatureLayer as ArcGISModules['FeatureLayer'],
            MapImageLayer: MapImageLayer as ArcGISModules['MapImageLayer'],
            TileLayer: TileLayer as ArcGISModules['TileLayer'],
            WebTileLayer: WebTileLayer as ArcGISModules['WebTileLayer'],
            WMSLayer: WMSLayer as ArcGISModules['WMSLayer'],
            VectorTileLayer: VectorTileLayer as ArcGISModules['VectorTileLayer'],
            GraphicsLayer: GraphicsLayer as ArcGISModules['GraphicsLayer'],
            Graphic: Graphic as ArcGISModules['Graphic'],
            Legend: Legend as ArcGISModules['Legend'],
            LayerList: LayerList as ArcGISModules['LayerList'],
            BasemapGallery: BasemapGallery as ArcGISModules['BasemapGallery'],
            Search: Search as ArcGISModules['Search'],
            Expand: Expand as ArcGISModules['Expand'],
          });
        },
        (err: unknown) => {
          reject(err instanceof Error ? err : new Error(String(err)));
        },
      );
    } catch (err) {
      reject(err instanceof Error ? err : new Error(String(err)));
    }
  });
}

/**
 * Load the ArcGIS Maps SDK for JavaScript once per page.
 */
export function loadArcGIS(options: LoadArcGISOptions = {}): Promise<ArcGISModules> {
  const page = globalThis as unknown as LoaderGlobals;
  const { scriptUrl, cssUrl } = buildArcGISAssetUrls(options);
  ensureCss(cssUrl);

  if (page[PRELOADED_KEY]) {
    return Promise.resolve(page[PRELOADED_KEY]!);
  }
  if (page[LOAD_KEY]) {
    return page[LOAD_KEY]!;
  }

  const loadPromise = new Promise<ArcGISModules>((resolve, reject) => {
    const finish = (): void => {
      if (typeof page.require !== 'function') {
        delete page[LOAD_KEY];
        reject(new Error('ArcGIS script loaded but AMD `require` is unavailable.'));
        return;
      }
      requireArcGISModules(page.require)
        .then(resolve)
        .catch((err) => {
          delete page[LOAD_KEY];
          reject(err);
        });
    };

    // Only reuse `page.require` when an Esri ArcGIS script tag is already present and not still loading.
    const existingScript = document.querySelector<HTMLScriptElement>(
      'script[data-anymap-arcgis-sdk], script[src^="https://js.arcgis.com/"]',
    );
    if (existingScript && existingScript.dataset.loading !== '1') {
      if (typeof page.require === 'function') {
        finish();
        return;
      }
      if (existingScript.dataset.loaded === '1') {
        delete page[LOAD_KEY];
        reject(new Error('ArcGIS script loaded but AMD `require` is unavailable.'));
        return;
      }
    }

    if (existingScript) {
      existingScript.addEventListener(
        'load',
        () => {
          delete existingScript.dataset.loading;
          existingScript.dataset.loaded = '1';
          finish();
        },
        { once: true },
      );
      existingScript.addEventListener(
        'error',
        () => {
          delete existingScript.dataset.loading;
          delete page[LOAD_KEY];
          reject(new Error(`Could not load ArcGIS Maps SDK from ${scriptUrl}.`));
        },
        { once: true },
      );
      return;
    }

    const script = document.createElement('script');
    script.src = scriptUrl;
    script.async = true;
    script.setAttribute('data-anymap-arcgis-sdk', '1');
    script.dataset.loading = '1';
    script.addEventListener(
      'load',
      () => {
        delete script.dataset.loading;
        script.dataset.loaded = '1';
        finish();
      },
      { once: true },
    );
    script.addEventListener(
      'error',
      () => {
        delete script.dataset.loading;
        script.remove();
        delete page[LOAD_KEY];
        reject(new Error(`Could not load ArcGIS Maps SDK from ${scriptUrl}.`));
      },
      { once: true },
    );
    document.head.appendChild(script);
  });

  page[LOAD_KEY] = loadPromise;
  return loadPromise;
}

/**
 * Reset cached loader state (used by unit tests).
 */
export function resetArcGISLoaderCache(): void {
  const page = globalThis as unknown as LoaderGlobals;
  delete page[LOAD_KEY];
  delete page[PRELOADED_KEY];
}
