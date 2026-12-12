/**
 * Shared GL camera & viewport helper utilities for MapLibre and Mapbox renderers.
 */

export interface GLLngLatLike {
  lng: number;
  lat: number;
}

export interface GLLngLatBoundsLike {
  getWest(): number;
  getSouth(): number;
  getEast(): number;
  getNorth(): number;
}

/**
 * Common map instance interface shared between MapLibre GL JS and Mapbox GL JS.
 */
export interface GLMapLike {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  setCenter(center: any): unknown;
  setZoom(zoom: number): unknown;
  setBearing(bearing: number): unknown;
  setPitch(pitch: number): unknown;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  flyTo(options: any): unknown;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  fitBounds(bounds: any, options?: any): unknown;
  getCenter(): GLLngLatLike;
  getZoom(): number;
  getBearing(): number;
  getPitch(): number;
  getBounds(): GLLngLatBoundsLike | null;
  getLayer(id: string): { type?: string } | undefined;
  getSource(id: string): unknown;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  setPaintProperty(layerId: string, name: any, value: any): unknown;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  setLayoutProperty(layerId: string, name: any, value: any): unknown;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  setFilter(layerId: string, filter?: any): unknown;
  moveLayer(id: string, beforeId?: string): unknown;
  removeLayer(id: string): unknown;
  removeSource(id: string): unknown;
  resize(): unknown;
  remove(): unknown;
}

export interface GLFlyToParams {
  center: [number, number];
  zoom?: number;
  bearing?: number;
  pitch?: number;
  duration?: number;
  essential?: boolean;
}

export interface GLFitBoundsParams {
  bounds: [[number, number], [number, number]];
  options: {
    padding: number | Record<string, number>;
    duration?: number;
    maxZoom?: number;
  };
}

/**
 * Build normalized `flyTo` options from Python JS-call args/kwargs.
 */
export function buildFlyToOptions(
  args: unknown[],
  kwargs: Record<string, unknown>,
): GLFlyToParams | null {
  let lng: number | undefined;
  let lat: number | undefined;

  if (args.length >= 2 && typeof args[0] === 'number' && typeof args[1] === 'number') {
    lng = args[0];
    lat = args[1];
  } else if (Array.isArray(kwargs.center) && kwargs.center.length >= 2) {
    lng = Number(kwargs.center[0]);
    lat = Number(kwargs.center[1]);
  } else if (typeof kwargs.lng === 'number' && typeof kwargs.lat === 'number') {
    lng = kwargs.lng;
    lat = kwargs.lat;
  }

  if (lng === undefined || lat === undefined || !Number.isFinite(lng) || !Number.isFinite(lat)) {
    return null;
  }

  const opts: GLFlyToParams = {
    center: [lng, lat],
  };
  if (typeof kwargs.essential === 'boolean') opts.essential = kwargs.essential;
  if (typeof kwargs.zoom === 'number') opts.zoom = kwargs.zoom;
  if (typeof kwargs.bearing === 'number') opts.bearing = kwargs.bearing;
  if (typeof kwargs.pitch === 'number') opts.pitch = kwargs.pitch;
  if (typeof kwargs.duration === 'number') opts.duration = kwargs.duration;
  return opts;
}

/**
 * Normalize a 4-number `[west, south, east, north]` or nested `[[w, s], [e, n]]`
 * bounding box along with padding/duration/maxZoom options.
 */
export function buildFitBoundsOptions(
  args: unknown[],
  kwargs: Record<string, unknown>,
): GLFitBoundsParams | null {
  const raw = args[0] ?? kwargs.bounds;
  let bounds: [[number, number], [number, number]] | null = null;

  if (Array.isArray(raw)) {
    if (
      raw.length === 4 &&
      raw.every((v) => typeof v === 'number' && Number.isFinite(v))
    ) {
      bounds = [
        [raw[0] as number, raw[1] as number],
        [raw[2] as number, raw[3] as number],
      ];
    } else if (
      raw.length === 2 &&
      Array.isArray(raw[0]) &&
      Array.isArray(raw[1]) &&
      raw[0].length >= 2 &&
      raw[1].length >= 2
    ) {
      const sw = [Number(raw[0][0]), Number(raw[0][1])] as [number, number];
      const ne = [Number(raw[1][0]), Number(raw[1][1])] as [number, number];
      if (sw.every(Number.isFinite) && ne.every(Number.isFinite)) {
        bounds = [sw, ne];
      }
    }
  }

  if (!bounds) return null;

  const options: GLFitBoundsParams['options'] = {
    padding:
      typeof kwargs.padding === 'number' ||
      (typeof kwargs.padding === 'object' && kwargs.padding !== null)
        ? (kwargs.padding as number | Record<string, number>)
        : 50,
  };
  if (typeof kwargs.duration === 'number') options.duration = kwargs.duration;
  if (typeof kwargs.maxZoom === 'number') options.maxZoom = kwargs.maxZoom;

  return { bounds, options };
}

/**
 * Snapshot the current GL map camera state for syncing back to Python traitlets.
 */
export function extractCameraState(map: GLMapLike): {
  center: [number, number];
  zoom: number;
  bearing: number;
  pitch: number;
  bounds: [number, number, number, number] | null;
} {
  const center = map.getCenter();
  const rawBounds = map.getBounds();
  return {
    center: [center.lng, center.lat],
    zoom: map.getZoom(),
    bearing: map.getBearing(),
    pitch: map.getPitch(),
    bounds: rawBounds
      ? [rawBounds.getWest(), rawBounds.getSouth(), rawBounds.getEast(), rawBounds.getNorth()]
      : null,
  };
}
