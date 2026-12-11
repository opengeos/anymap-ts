/**
 * The deck.gl COGLayer anymap-ts uses, with CRS lookups resolved locally.
 *
 * deck.gl-geotiff resolves a COG's EPSG code from proj4's few built-in
 * definitions and otherwise fetches `https://epsg.io/<code>.json`. Most
 * projected COGs (EPSG:5070 for NLCD, UTM, state planes) would then need the
 * network, and fail offline, in exported HTML under a strict CSP, or wherever
 * epsg.io is blocked. geotiff-geokeys-to-proj4 carries the EPSG tables, so
 * codes it knows are registered with proj4 first and never leave the page.
 */

import proj4 from 'proj4';
import { COGLayer as BaseCOGLayer, COGSource } from '@developmentseed/deck.gl-geotiff';
import { epsgResolver as defaultEpsgResolver } from '@developmentseed/proj';
import type { ProjectionDefinition } from '@developmentseed/proj';
import type { TextureDataT } from '@developmentseed/deck.gl-geotiff';
import { toProj4 } from 'geotiff-geokeys-to-proj4';

/** What geotiff-geokeys-to-proj4 returns for a code its tables lack. */
const UNKNOWN_CRS = '+proj=longlat +no_defs';

/**
 * Returns a proj4 definition for an EPSG code from local tables.
 *
 * @param epsg The EPSG code.
 * @returns The proj4 string, or null when the tables do not know the code.
 */
export function localProj4Definition(epsg: number): string | null {
  let definition: string;
  try {
    definition = toProj4({ ProjectedCSTypeGeoKey: epsg } as Parameters<typeof toProj4>[0]).proj4;
  } catch {
    return null;
  }
  definition = definition?.trim();
  if (!definition || definition === UNKNOWN_CRS) return null;
  // GeoTIFF coordinates are always easting/northing; an axis swap breaks them.
  return definition.replace(/\s*\+axis=\w+/g, '');
}

/**
 * Resolves an EPSG code locally when possible, else as deck.gl-geotiff does.
 *
 * Registering the definition with proj4 makes deck.gl-geotiff's own resolver
 * take its built-in path, so its caching and return shape are kept.
 *
 * @param epsg The EPSG code from the COG.
 * @returns The projection definition.
 */
export async function localFirstEpsgResolver(epsg: number): Promise<ProjectionDefinition> {
  const key = `EPSG:${epsg}`;
  if (proj4.defs(key) === undefined) {
    const definition = localProj4Definition(epsg);
    if (definition) proj4.defs(key, definition);
  }
  return defaultEpsgResolver(epsg);
}

/** COGLayer that opens its source with {@link localFirstEpsgResolver}. */
export class COGLayer<DataT extends TextureDataT = TextureDataT> extends BaseCOGLayer<DataT> {
  static layerName = 'AnymapCOGLayer';

  protected _openSource(
    input: Parameters<BaseCOGLayer<DataT>['_openSource']>[0],
    signal: AbortSignal,
  ): Promise<COGSource> {
    return COGSource.open(input, { signal, epsgResolver: localFirstEpsgResolver });
  }
}

export type { COGSource };
