/**
 * Runtime CDN loader for the Microsoft Azure Maps Web SDK (v3).
 *
 * Loads `atlas.min.js` and `atlas.min.css` dynamically from
 * `https://atlas.microsoft.com/sdk/javascript/mapcontrol/<version>/` so no
 * proprietary SDK code is bundled into anymap-ts.
 */

import type { AtlasNamespace } from '../types/azuremaps';

export const AZURE_MAPS_SDK_VERSION = '3';

const LOAD_KEY = Symbol.for('anymap-ts.azuremaps.loader');

interface LoaderGlobals {
  [LOAD_KEY]?: Promise<AtlasNamespace>;
  atlas?: AtlasNamespace;
}

export interface LoadAzureMapsOptions {
  version?: string;
}

export function buildAzureMapsAssetUrls(options: LoadAzureMapsOptions = {}): {
  scriptUrl: string;
  cssUrl: string;
} {
  const rawVersion = (options.version || AZURE_MAPS_SDK_VERSION).trim();
  const safeVersion = /^[0-9]+(?:\.[0-9]+){0,2}$/.test(rawVersion)
    ? rawVersion
    : AZURE_MAPS_SDK_VERSION;
  const base = `https://atlas.microsoft.com/sdk/javascript/mapcontrol/${safeVersion}`;
  return {
    scriptUrl: `${base}/atlas.min.js`,
    cssUrl: `${base}/atlas.min.css`,
  };
}

function ensureCss(cssUrl: string): void {
  if (typeof document === 'undefined' || !document.head) return;
  const existing = document.head.querySelector<HTMLLinkElement>('link[data-anymap-azuremaps-css]');
  if (existing) {
    if (existing.href !== cssUrl) {
      existing.href = cssUrl;
    }
    return;
  }
  const link = document.createElement('link');
  link.rel = 'stylesheet';
  link.href = cssUrl;
  link.setAttribute('data-anymap-azuremaps-css', '1');
  document.head.appendChild(link);
}

export function loadAzureMapsSdk(options: LoadAzureMapsOptions = {}): Promise<AtlasNamespace> {
  const g = globalThis as unknown as LoaderGlobals;
  if (g.atlas && typeof g.atlas.Map === 'function') {
    const { cssUrl } = buildAzureMapsAssetUrls(options);
    ensureCss(cssUrl);
    return Promise.resolve(g.atlas);
  }
  if (g[LOAD_KEY]) {
    return g[LOAD_KEY];
  }

  if (typeof document === 'undefined' || !document.head) {
    return Promise.reject(new Error('Azure Maps Web SDK requires a browser DOM environment.'));
  }

  const { scriptUrl, cssUrl } = buildAzureMapsAssetUrls(options);
  ensureCss(cssUrl);

  const promise = new Promise<AtlasNamespace>((resolve, reject) => {
    const existingScript = document.head.querySelector<HTMLScriptElement>(
      'script[data-anymap-azuremaps-js]'
    );
    if (existingScript) {
      existingScript.addEventListener('load', () => {
        if (g.atlas && typeof g.atlas.Map === 'function') {
          resolve(g.atlas);
        } else {
          delete g[LOAD_KEY];
          existingScript.remove();
          reject(new Error('Azure Maps SDK loaded but global `atlas` namespace was not found.'));
        }
      });
      existingScript.addEventListener('error', () => {
        delete g[LOAD_KEY];
        existingScript.remove();
        reject(new Error(`Failed to load Azure Maps Web SDK from ${scriptUrl}`));
      });
      return;
    }

    const script = document.createElement('script');
    script.src = scriptUrl;
    script.async = true;
    script.setAttribute('data-anymap-azuremaps-js', '1');
    script.onload = () => {
      if (g.atlas && typeof g.atlas.Map === 'function') {
        resolve(g.atlas);
      } else {
        delete g[LOAD_KEY];
        script.remove();
        reject(new Error('Azure Maps SDK loaded but global `atlas` namespace was not found.'));
      }
    };
    script.onerror = () => {
      delete g[LOAD_KEY];
      script.remove();
      reject(new Error(`Failed to load Azure Maps Web SDK from ${scriptUrl}`));
    };
    document.head.appendChild(script);
  });

  g[LOAD_KEY] = promise;
  return promise;
}

export function _resetAzureMapsLoaderForTesting(): void {
  const g = globalThis as unknown as LoaderGlobals;
  delete g[LOAD_KEY];
}
