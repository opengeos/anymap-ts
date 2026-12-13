/**
 * Geographic coordinate conversion utilities.
 */

/**
 * Convert Leaflet [lat, lng] to MapLibre/Mapbox [lng, lat].
 */
export function toLngLat(latLng: [number, number]): [number, number] {
  return [latLng[1], latLng[0]];
}

/**
 * Convert MapLibre/Mapbox [lng, lat] to Leaflet [lat, lng].
 */
export function toLatLng(lngLat: [number, number]): [number, number] {
  return [lngLat[1], lngLat[0]];
}

export const WEB_MERCATOR_HALF_WORLD = 20037508.342789244;
export const EARTH_RADIUS_M = 6378137.0;

/**
 * Convert Web Mercator meters `(x, y)` to `[lng, lat]` WGS84 degrees.
 *
 * @param x - Easting in Web Mercator meters.
 * @param y - Northing in Web Mercator meters.
 * @param clamp - If true, clamp longitude to `[-180, 180]` and latitude to
 *   `[-85.05112878, 85.05112878]`.
 */
export function mercatorToLngLat(
  x: number,
  y: number,
  clamp: boolean = false,
): [number, number] {
  let lng = (x / WEB_MERCATOR_HALF_WORLD) * 180.0;
  let lat =
    (2.0 * Math.atan(Math.exp(y / EARTH_RADIUS_M)) - Math.PI / 2.0) *
    (180.0 / Math.PI);
  if (clamp) {
    lng = Math.max(-180, Math.min(180, lng));
    lat = Math.max(-85.05112878, Math.min(85.05112878, lat));
  }
  return [lng, lat];
}

/**
 * Infer geometry type from GeoJSON geometry type string.
 */
export function inferGeometryType(geometryType: string): string {
  switch (geometryType) {
    case 'Point':
    case 'MultiPoint':
      return 'point';
    case 'LineString':
    case 'MultiLineString':
      return 'line';
    case 'Polygon':
    case 'MultiPolygon':
      return 'polygon';
    default:
      return 'point';
  }
}
