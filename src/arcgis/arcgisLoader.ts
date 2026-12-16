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
const DOJO_REQUIRE_KEY = Symbol.for('anymap-ts.arcgis.dojoRequire');
const DOJO_DEFINE_KEY = Symbol.for('anymap-ts.arcgis.dojoDefine');
const DOJO_ACTIVE_DEPTH_KEY = Symbol.for('anymap-ts.arcgis.dojoActiveDepth');

const SCRIPT_LOAD_TIMEOUT_MS = 30_000;

type AmdRequireFn = ((
  deps: string[],
  cb: (...mods: unknown[]) => void,
  errCb?: (err: unknown) => void,
) => void) &
  ((...args: unknown[]) => unknown);

type AmdDefineFn = ((...args: unknown[]) => unknown) & {
  amd?: Record<string, unknown>;
};

interface LoaderGlobals {
  [LOAD_KEY]?: Promise<ArcGISModules>;
  [PRELOADED_KEY]?: ArcGISModules;
  [DOJO_REQUIRE_KEY]?: AmdRequireFn;
  [DOJO_DEFINE_KEY]?: AmdDefineFn;
  [DOJO_ACTIVE_DEPTH_KEY]?: number;
  require?: AmdRequireFn;
  define?: AmdDefineFn;
}

function isDojoDefine(fn: unknown): fn is AmdDefineFn {
  if (typeof fn !== 'function') return false;
  const amd = (fn as AmdDefineFn).amd;
  return Boolean(amd && typeof amd === 'object' && amd.vendor === 'dojotoolkit.org');
}

function setGlobalProperty(
  target: Record<string, unknown>,
  key: 'define' | 'require',
  value: unknown,
): void {
  try {
    if (value === undefined) {
      delete target[key];
      if (target[key] !== undefined) {
        target[key] = undefined;
      }
    } else {
      target[key] = value;
    }
  } catch {
    try {
      Object.defineProperty(target, key, {
        value,
        configurable: true,
        writable: true,
        enumerable: true,
      });
    } catch {
      // Ignore if host environment sealed the global property
    }
  }
}

const EXPLICIT_ESRI_MID_RE = /^(?:esri|dojo|dojox|dijit|@arcgis)\//;
const DOJO_CACHED_TOKEN_RE = /^(?:esri|dojo|dojox|dijit|@arcgis|\.\.?)\//;

function isExplicitEsriModuleId(id: unknown): boolean {
  return typeof id === 'string' && EXPLICIT_ESRI_MID_RE.test(id);
}

function isDojoCachedDepString(value: unknown): boolean {
  if (typeof value !== 'string') return false;
  if (EXPLICIT_ESRI_MID_RE.test(value)) return true;
  // Esri's built init.js uses space-separated dependency lists like
  // `"require ./config ./kernel"` or `"exports ../config ./arrayUtils"`
  // (a non-standard shorthand not used by standard AMD modules).
  if (value.includes(' ')) {
    return value.split(/\s+/).some((tok) => DOJO_CACHED_TOKEN_RE.test(tok));
  }
  return false;
}

function shouldRouteDefineToDojo(args: unknown[], page: LoaderGlobals): boolean {
  const currentScript =
    typeof document !== 'undefined'
      ? (document.currentScript as HTMLScriptElement | null)
      : null;
  const src = currentScript?.src || '';
  if (src) {
    return src.startsWith('https://js.arcgis.com/');
  }
  // When `document.currentScript` has no `src` (inline evaluation or cached module
  // factory inside `init.js`), route to Dojo only while Dojo `require()` is on the
  // call stack or when the module/dependency IDs explicitly reference Esri/Dojo
  // packages (never bare relative paths like `['./helper']`, which belong to
  // third-party AMD modules on the host loader).
  if ((page[DOJO_ACTIVE_DEPTH_KEY] ?? 0) > 0) {
    return true;
  }
  const first = args[0];
  if (isDojoCachedDepString(first)) {
    return true;
  }
  if (Array.isArray(first) && first.some(isExplicitEsriModuleId)) {
    return true;
  }
  if (
    typeof first === 'string' &&
    Array.isArray(args[1]) &&
    args[1].some(isExplicitEsriModuleId)
  ) {
    return true;
  }
  return false;
}

function shouldRouteRequireToDojo(args: unknown[]): boolean {
  const first = args[0];
  if (first && typeof first === 'object' && !Array.isArray(first) && 'cache' in first) {
    return true;
  }
  if (Array.isArray(first)) {
    return first.some(isExplicitEsriModuleId);
  }
  return isExplicitEsriModuleId(first);
}

function copyFunctionProperties(target: unknown, sources: unknown[]): void {
  for (const src of sources) {
    if (!src || (typeof src !== 'function' && typeof src !== 'object')) continue;
    for (const key of Object.getOwnPropertyNames(src)) {
      if (key === 'length' || key === 'name' || key === 'prototype') continue;
      const desc = Object.getOwnPropertyDescriptor(src, key);
      if (!desc) continue;
      try {
        Object.defineProperty(target, key, desc);
      } catch {
        // Ignore non-configurable properties
      }
    }
  }
}

function invokeDojoRequire<T>(page: LoaderGlobals, fn: () => T): T {
  page[DOJO_ACTIVE_DEPTH_KEY] = (page[DOJO_ACTIVE_DEPTH_KEY] ?? 0) + 1;
  try {
    return fn();
  } finally {
    page[DOJO_ACTIVE_DEPTH_KEY] = Math.max(0, (page[DOJO_ACTIVE_DEPTH_KEY] ?? 1) - 1);
  }
}

function createBridgedDefine(
  dojoDefine: AmdDefineFn,
  prevDefine: AmdDefineFn,
  page: LoaderGlobals,
): AmdDefineFn {
  const bridged: AmdDefineFn = function (this: unknown, ...args: unknown[]): unknown {
    if (shouldRouteDefineToDojo(args, page)) {
      return dojoDefine.apply(this, args);
    }
    return prevDefine.apply(this, args);
  };
  copyFunctionProperties(bridged, [dojoDefine, prevDefine]);
  bridged.amd = dojoDefine.amd ?? prevDefine.amd ?? { vendor: 'dojotoolkit.org' };
  return bridged;
}

function createBridgedRequire(
  dojoRequire: AmdRequireFn,
  prevRequire: AmdRequireFn,
  page: LoaderGlobals,
): AmdRequireFn {
  const bridged = function (this: unknown, ...args: unknown[]): unknown {
    if (shouldRouteRequireToDojo(args)) {
      return invokeDojoRequire(page, () => dojoRequire.apply(this, args));
    }
    return prevRequire.apply(this, args);
  };
  // Copy Dojo properties first, then host RequireJS properties (config, toUrl,
  // specified, etc.) so classic Jupyter/RequireJS callers keep working.
  copyFunctionProperties(bridged, [dojoRequire, prevRequire]);
  return bridged as AmdRequireFn;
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

function requireArcGISModules(
  amdRequire: NonNullable<LoaderGlobals['require']>,
  page: LoaderGlobals,
): Promise<ArcGISModules> {
  return new Promise<ArcGISModules>((resolve, reject) => {
    try {
      invokeDojoRequire(page, () => {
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
      });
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
    const rawGlobal = globalThis as unknown as Record<string, unknown>;
    let stashed = false;
    let prevDefine: AmdDefineFn | undefined;
    let prevRequire: AmdRequireFn | undefined;

    const stashForeignAmd = (): void => {
      if (stashed) return;
      // Environments like Google Colab (`colab-cdn-widget-manager`) or classic
      // Jupyter (RequireJS) pre-define `window.define` (and sometimes `window.require`).
      // Esri's Dojo loader checks `if (!window.define)` before attaching `window.require`,
      // so temporarily clearing foreign AMD globals allows Dojo to initialize cleanly.
      if (!isDojoDefine(page.define)) {
        prevDefine = typeof page.define === 'function' ? page.define : undefined;
        prevRequire = typeof page.require === 'function' ? page.require : undefined;
        stashed = true;
        if (prevDefine !== undefined) {
          setGlobalProperty(rawGlobal, 'define', undefined);
        }
        if (prevRequire !== undefined) {
          setGlobalProperty(rawGlobal, 'require', undefined);
        }
      }
    };

    const restoreForeignAmd = (): void => {
      if (!stashed) return;
      if (prevDefine !== undefined) {
        setGlobalProperty(rawGlobal, 'define', prevDefine);
      }
      if (prevRequire !== undefined) {
        setGlobalProperty(rawGlobal, 'require', prevRequire);
      }
      stashed = false;
    };

    const finish = (): void => {
      const activeRequire = page[DOJO_REQUIRE_KEY] ?? page.require;
      const activeDefine = page[DOJO_DEFINE_KEY] ?? page.define;

      if (typeof activeRequire !== 'function') {
        restoreForeignAmd();
        delete page[LOAD_KEY];
        reject(new Error('ArcGIS script loaded but AMD `require` is unavailable.'));
        return;
      }

      page[DOJO_REQUIRE_KEY] = activeRequire;
      if (typeof activeDefine === 'function') {
        page[DOJO_DEFINE_KEY] = activeDefine;
      }

      if (stashed) {
        if (prevDefine !== undefined && typeof activeDefine === 'function' && activeDefine !== prevDefine) {
          setGlobalProperty(
            rawGlobal,
            'define',
            createBridgedDefine(activeDefine, prevDefine, page),
          );
        } else if (prevDefine !== undefined && typeof activeDefine !== 'function') {
          setGlobalProperty(rawGlobal, 'define', prevDefine);
        }

        if (prevRequire !== undefined && activeRequire !== prevRequire) {
          setGlobalProperty(
            rawGlobal,
            'require',
            createBridgedRequire(activeRequire, prevRequire, page),
          );
        }
        stashed = false;
      }

      requireArcGISModules(activeRequire, page)
        .then(resolve)
        .catch((err) => {
          delete page[LOAD_KEY];
          reject(err);
        });
    };

    const attachScriptListeners = (
      targetScript: HTMLScriptElement,
      removeOnError: boolean,
    ): (() => void) => {
      let settled = false;
      const timer = setTimeout(() => {
        if (settled) return;
        settled = true;
        delete targetScript.dataset.loading;
        if (removeOnError) {
          targetScript.remove();
        } else {
          targetScript.dataset.loaded = '1';
        }
        // Restore host AMD globals immediately so a stalled CDN fetch never leaves
        // Colab/RequireJS broken. Keeping `prevDefine` restored also ensures Dojo's
        // `if (!w.define)` guard will not overwrite host globals if the script later arrives.
        restoreForeignAmd();
        delete page[LOAD_KEY];
        reject(new Error(`Timed out loading ArcGIS Maps SDK from ${scriptUrl}.`));
      }, SCRIPT_LOAD_TIMEOUT_MS);

      const onLoad = (): void => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        delete targetScript.dataset.loading;
        targetScript.dataset.loaded = '1';
        finish();
      };

      const onError = (): void => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        delete targetScript.dataset.loading;
        if (removeOnError) {
          targetScript.remove();
        }
        restoreForeignAmd();
        delete page[LOAD_KEY];
        reject(new Error(`Could not load ArcGIS Maps SDK from ${scriptUrl}.`));
      };

      targetScript.addEventListener('load', onLoad, { once: true });
      targetScript.addEventListener('error', onError, { once: true });

      return () => {
        settled = true;
        clearTimeout(timer);
        targetScript.removeEventListener('load', onLoad);
        targetScript.removeEventListener('error', onError);
      };
    };

    // Only reuse `page.require` when an Esri ArcGIS script tag is already present and not still loading.
    const existingScript = document.querySelector<HTMLScriptElement>(
      'script[data-anymap-arcgis-sdk], script[src^="https://js.arcgis.com/"]',
    );
    if (existingScript) {
      if (
        existingScript.dataset.loading !== '1' &&
        (typeof page[DOJO_REQUIRE_KEY] === 'function' ||
          (typeof page.require === 'function' &&
            (isDojoDefine(page.define) || existingScript.dataset.loaded === '1')))
      ) {
        finish();
        return;
      }
      if (existingScript.dataset.loaded !== '1') {
        // Wait for an in-flight ArcGIS script (whether inserted by this loader or by the host page)
        // instead of injecting a competing copy.
        attachScriptListeners(existingScript, false);
        return;
      }
      // Only remove a stale script that this loader inserted (never remove a
      // host-inserted ArcGIS script tag).
      if (existingScript.hasAttribute('data-anymap-arcgis-sdk')) {
        existingScript.remove();
      }
    }

    stashForeignAmd();

    const script = document.createElement('script');
    script.src = scriptUrl;
    script.async = true;
    script.setAttribute('data-anymap-arcgis-sdk', '1');
    script.dataset.loading = '1';
    const cancelListeners = attachScriptListeners(script, true);
    try {
      document.head.appendChild(script);
    } catch (err) {
      cancelListeners();
      delete script.dataset.loading;
      restoreForeignAmd();
      delete page[LOAD_KEY];
      reject(err instanceof Error ? err : new Error(String(err)));
    }
  });

  page[LOAD_KEY] = loadPromise;
  loadPromise.catch(() => {
    if (page[LOAD_KEY] === loadPromise) {
      delete page[LOAD_KEY];
    }
  });
  return loadPromise;
}

/**
 * Reset cached loader state (used by unit tests).
 */
export function resetArcGISLoaderCache(): void {
  const page = globalThis as unknown as LoaderGlobals;
  delete page[LOAD_KEY];
  delete page[PRELOADED_KEY];
  delete page[DOJO_REQUIRE_KEY];
  delete page[DOJO_DEFINE_KEY];
  delete page[DOJO_ACTIVE_DEPTH_KEY];
}
