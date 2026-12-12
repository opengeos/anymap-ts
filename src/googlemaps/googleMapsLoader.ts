/**
 * Dynamically loads the Google Maps JavaScript API from Google's CDN.
 *
 * Google Maps JavaScript API is proprietary and requires a user-supplied
 * API key (`GOOGLE_MAPS_API_KEY`). It is never bundled into anymap-ts builds.
 */

import type { GoogleMapsNamespace } from '../types/googlemaps';

export const GOOGLE_MAPS_API_BASE = 'https://maps.googleapis.com/maps/api/js';

const LOAD_KEY = Symbol.for('anymap-ts.google-maps.loader');

interface LoaderGlobals {
  [LOAD_KEY]?: Promise<GoogleMapsNamespace>;
  google?: { maps?: GoogleMapsNamespace };
  gm_authFailure?: () => void;
  [key: string]: unknown;
}

export interface LoadGoogleMapsOptions {
  apiKey: string;
  version?: string;
  libraries?: string[];
  language?: string;
  region?: string;
}

/**
 * Build the Google Maps JavaScript API script URL.
 */
export function buildGoogleMapsScriptUrl(
  options: LoadGoogleMapsOptions,
  callbackName: string,
): string {
  const params = new URLSearchParams();
  params.set('key', options.apiKey);
  params.set('v', options.version || 'weekly');
  const libs = options.libraries && options.libraries.length > 0
    ? options.libraries
    : ['visualization', 'places'];
  params.set('libraries', libs.join(','));
  params.set('loading', 'async');
  params.set('callback', callbackName);
  if (options.language) params.set('language', options.language);
  if (options.region) params.set('region', options.region);
  return `${GOOGLE_MAPS_API_BASE}?${params.toString()}`;
}

/**
 * Load the Google Maps JavaScript API once per page and return `google.maps`.
 *
 * If `window.google.maps.Map` is already defined (for example, preloaded by a
 * host page or test mock), returns it immediately without injecting a script.
 */
export function loadGoogleMaps(options: LoadGoogleMapsOptions): Promise<GoogleMapsNamespace> {
  const page = globalThis as unknown as LoaderGlobals;

  if (page.google?.maps && typeof page.google.maps.Map === 'function') {
    return Promise.resolve(page.google.maps);
  }

  const cached = page[LOAD_KEY];
  if (cached) {
    return cached;
  }

  const apiKey = (options.apiKey || '').trim();
  if (!apiKey) {
    return Promise.reject(
      new Error(
        'Google Maps API key is required. Pass api_key="..." or set the GOOGLE_MAPS_API_KEY environment variable.',
      ),
    );
  }

  const loadPromise = new Promise<GoogleMapsNamespace>((resolve, reject) => {
    const callbackName = `__anymapGoogleMapsInit_${Math.random().toString(36).slice(2, 10)}`;
    const script = document.createElement('script');
    script.async = true;
    script.defer = true;

    let settled = false;
    const prevAuthFailure = page.gm_authFailure;

    const cleanup = (): void => {
      delete page[callbackName];
      if (page.gm_authFailure === onAuthFailure) {
        page.gm_authFailure = prevAuthFailure;
      }
    };

    const fail = (err: Error): void => {
      if (settled) return;
      settled = true;
      cleanup();
      script.remove();
      delete page[LOAD_KEY];
      reject(err);
    };

    const onAuthFailure = (): void => {
      if (typeof prevAuthFailure === 'function') {
        try {
          prevAuthFailure();
        } catch {
          // ignore previous handler errors
        }
      }
      fail(
        new Error(
          'Google Maps authentication failed. Verify that GOOGLE_MAPS_API_KEY is valid and has the Maps JavaScript API enabled.',
        ),
      );
    };

    page.gm_authFailure = onAuthFailure;

    page[callbackName] = () => {
      if (settled) return;
      settled = true;
      cleanup();
      if (page.google?.maps && typeof page.google.maps.Map === 'function') {
        resolve(page.google.maps);
      } else {
        delete page[LOAD_KEY];
        reject(new Error('Google Maps script loaded but `google.maps.Map` is unavailable.'));
      }
    };

    script.addEventListener(
      'error',
      () => fail(new Error('Could not load Google Maps JavaScript API script.')),
      { once: true },
    );

    script.src = buildGoogleMapsScriptUrl({ ...options, apiKey }, callbackName);
    document.head.appendChild(script);
  });

  page[LOAD_KEY] = loadPromise;
  return loadPromise;
}

/**
 * Reset cached loader state (used by unit tests).
 */
export function resetGoogleMapsLoaderCache(): void {
  const page = globalThis as unknown as LoaderGlobals;
  delete page[LOAD_KEY];
}
