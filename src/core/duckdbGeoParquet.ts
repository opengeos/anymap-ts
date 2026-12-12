/**
 * Browser-side GeoParquet & spatial SQL execution via lazy-loaded DuckDB-Wasm.
 *
 * Dynamically imports `@duckdb/duckdb-wasm` only on first use so maps that do
 * not load remote GeoParquet pay zero startup cost.
 *
 * Security note: default bundles and the DuckDB worker are fetched at runtime
 * from jsDelivr via `duckdb.getJsDelivrBundles()` without Subresource Integrity
 * hashes (Web Workers loaded via `importScripts` do not support SRI). Only use
 * remote browser GeoParquet / SQL querying when jsDelivr is a trusted origin.
 */

import type { Feature, FeatureCollection, Geometry } from 'geojson';

interface DuckDBInstance {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  db: any;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  conn: any;
}

let cachedDuckDB: Promise<DuckDBInstance> | null = null;
let configuredDuckDBBaseUrl: string | null = null;

/**
 * Configure an optional local/offline base URL serving DuckDB-Wasm bundles
 * (for example, from `anymap-ts serve ./offline-assets`), avoiding jsDelivr.
 */
export function configureDuckDBBaseUrl(baseUrl: string | null): void {
  const normalized = baseUrl ? baseUrl.replace(/\/+$/, '') : null;
  if (normalized !== configuredDuckDBBaseUrl) {
    configuredDuckDBBaseUrl = normalized;
    cachedDuckDB = null;
  }
}

function getEffectiveDuckDBBaseUrl(): string | null {
  if (configuredDuckDBBaseUrl) return configuredDuckDBBaseUrl;
  const globalUrl = (globalThis as { __anymapDuckDBBaseUrl?: unknown }).__anymapDuckDBBaseUrl;
  return typeof globalUrl === 'string' && globalUrl.trim()
    ? globalUrl.trim().replace(/\/+$/, '')
    : null;
}

async function getDuckDB(): Promise<DuckDBInstance> {
  if (!cachedDuckDB) {
    cachedDuckDB = (async () => {
      const duckdb = await import('@duckdb/duckdb-wasm');
      const localBase = getEffectiveDuckDBBaseUrl();
      const bundles = localBase
        ? {
            mvp: {
              mainModule: `${localBase}/duckdb/duckdb-mvp.wasm`,
              mainWorker: `${localBase}/duckdb/duckdb-browser-mvp.worker.js`,
            },
            eh: {
              mainModule: `${localBase}/duckdb/duckdb-eh.wasm`,
              mainWorker: `${localBase}/duckdb/duckdb-browser-eh.worker.js`,
            },
          }
        : duckdb.getJsDelivrBundles();
      const bundle = await duckdb.selectBundle(bundles);
      const workerUrl = URL.createObjectURL(
        new Blob([`importScripts(${JSON.stringify(bundle.mainWorker)});`], {
          type: 'text/javascript',
        }),
      );
      const worker = new Worker(workerUrl);
      const logger = new duckdb.ConsoleLogger(duckdb.LogLevel.WARNING);
      const db = new duckdb.AsyncDuckDB(logger, worker);
      await db.instantiate(bundle.mainModule, bundle.pthreadWorker);
      URL.revokeObjectURL(workerUrl);
      const conn = await db.connect();
      try {
        await conn.query('INSTALL spatial; LOAD spatial;');
      } catch {
        // Spatial extension may already be loaded or unavailable offline
      }
      return { db, conn };
    })().catch((err) => {
      // Clear cached promise so subsequent calls can retry after transient/offline failure
      cachedDuckDB = null;
      throw err;
    });
  }
  return cachedDuckDB;
}

function escapeSqlString(value: string): string {
  return value.replace(/'/g, "''");
}

function quoteIdent(identifier: string): string {
  return `"${identifier.replace(/"/g, '""')}"`;
}

export function rowsToFeatureCollection(rows: Array<Record<string, unknown>>): FeatureCollection {
  const features: Feature[] = [];
  for (const row of rows) {
    let geometry: Geometry | null = null;
    const properties: Record<string, unknown> = {};

    for (const [key, val] of Object.entries(row)) {
      if (key === '__anymap_geom_json' && typeof val === 'string') {
        try {
          geometry = JSON.parse(val) as Geometry;
        } catch {
          geometry = null;
        }
        continue;
      }
      if (
        !geometry &&
        (key === 'geometry' || key === 'geom' || key === 'wkb_geometry') &&
        val != null
      ) {
        if (typeof val === 'string' && val.trim().startsWith('{')) {
          try {
            const parsed = JSON.parse(val) as Geometry;
            if (parsed && typeof parsed.type === 'string') {
              geometry = parsed;
              continue;
            }
          } catch {
            // Leave as regular property if not valid GeoJSON
          }
        } else if (
          typeof val === 'object' &&
          'type' in (val as Record<string, unknown>) &&
          'coordinates' in (val as Record<string, unknown>)
        ) {
          geometry = val as Geometry;
          continue;
        }
      }
      if (typeof val === 'bigint') {
        properties[key] = Number(val);
      } else {
        properties[key] = val;
      }
    }

    if (!geometry) {
      const rawLng = row.lng ?? row.lon ?? row.longitude ?? row.x;
      const rawLat = row.lat ?? row.latitude ?? row.y;
      if (rawLng != null && rawLat != null && rawLng !== '' && rawLat !== '') {
        const lng = Number(rawLng);
        const lat = Number(rawLat);
        if (Number.isFinite(lng) && Number.isFinite(lat)) {
          geometry = { type: 'Point', coordinates: [lng, lat] };
        }
      }
    }

    if (geometry) {
      features.push({
        type: 'Feature',
        geometry,
        properties,
      });
    }
  }
  return { type: 'FeatureCollection', features };
}

export interface RemoteGeoParquetOptions {
  url: string;
  /**
   * Optional full trusted SQL statement executed directly in the browser
   * DuckDB-Wasm session. When provided, overrides `url`, `where`, `columns`,
   * and `geometryColumn`.
   */
  sql?: string;
  /** Trusted SQL WHERE predicate clause. */
  where?: string;
  limit?: number;
  columns?: string[];
  geometryColumn?: string;
}

/**
 * Query a remote GeoParquet URL via DuckDB-Wasm and return a GeoJSON FeatureCollection.
 */
export async function queryRemoteGeoParquet(
  options: RemoteGeoParquetOptions,
): Promise<FeatureCollection> {
  const { conn } = await getDuckDB();
  const safeUrl = escapeSqlString(options.url);

  if (options.sql) {
    let userSql = options.sql.trim().replace(/;+$/, '');
    if (options.limit !== undefined && Number.isFinite(options.limit)) {
      userSql = `SELECT * FROM (${userSql}) AS _q LIMIT ${Math.max(1, Math.floor(options.limit))}`;
    }
    return executeDuckDBSpatialSql(userSql);
  }

  // Inspect columns to detect geometry column and column type automatically
  const desc = await conn.query(
    `DESCRIBE SELECT * FROM read_parquet('${safeUrl}') LIMIT 0`,
  );
  const descRows: Array<Record<string, unknown>> = desc.toArray().map(
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    (r: any) => (typeof r.toJSON === 'function' ? r.toJSON() : r),
  );
  const geomCol =
    options.geometryColumn ||
    (descRows.find((r) => {
      const name = String(r.column_name || '').toLowerCase();
      const colType = String(r.column_type || '').toUpperCase();
      return (
        colType.includes('GEOMETRY') ||
        name === 'geometry' ||
        name === 'geom' ||
        name === 'wkb_geometry'
      );
    })?.column_name as string | undefined);

  const requestedCols = options.columns && options.columns.length > 0 ? new Set(options.columns) : null;
  const selectCols: string[] = [];
  for (const r of descRows) {
    const colName = String(r.column_name);
    const colType = String(r.column_type || '').toUpperCase();
    const quoted = quoteIdent(colName);
    if (geomCol && colName === geomCol) {
      // Avoid DuckDB CASE branch type mismatches between BLOB and GEOMETRY
      const geomExpr = colType.includes('BLOB')
        ? `ST_AsGeoJSON(ST_GeomFromWKB(${quoted}))`
        : `ST_AsGeoJSON(${quoted})`;
      selectCols.push(`${geomExpr} AS __anymap_geom_json`);
    } else if (!requestedCols || requestedCols.has(colName)) {
      selectCols.push(quoted);
    }
  }

  const projection = selectCols.length > 0 ? selectCols.join(', ') : '*';
  let query = `SELECT ${projection} FROM read_parquet('${safeUrl}')`;
  if (options.where) {
    query += ` WHERE ${options.where}`;
  }
  if (options.limit !== undefined && Number.isFinite(options.limit)) {
    query += ` LIMIT ${Math.max(1, Math.floor(options.limit))}`;
  }

  const result = await conn.query(query);
  const rows: Array<Record<string, unknown>> = result.toArray().map(
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    (r: any) => (typeof r.toJSON === 'function' ? r.toJSON() : r),
  );
  return rowsToFeatureCollection(rows);
}

/**
 * Execute an arbitrary trusted DuckDB spatial SQL query in the browser and convert to GeoJSON.
 */
export async function executeDuckDBSpatialSql(sql: string): Promise<FeatureCollection> {
  const { conn } = await getDuckDB();
  const result = await conn.query(sql);
  const rows: Array<Record<string, unknown>> = result.toArray().map(
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    (r: any) => (typeof r.toJSON === 'function' ? r.toJSON() : r),
  );
  return rowsToFeatureCollection(rows);
}
