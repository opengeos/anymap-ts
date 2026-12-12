/**
 * Browser-side GeoParquet & spatial SQL execution via lazy-loaded DuckDB-Wasm.
 *
 * Dynamically imports `@duckdb/duckdb-wasm` only on first use so maps that do
 * not load remote GeoParquet pay zero startup cost. Note: default bundles and
 * the DuckDB worker are loaded from jsDelivr at runtime, so network access is
 * required when querying remote URLs in the browser.
 */

import type { Feature, FeatureCollection, Geometry } from 'geojson';

interface DuckDBInstance {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  db: any;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  conn: any;
}

let cachedDuckDB: Promise<DuckDBInstance> | null = null;

async function getDuckDB(): Promise<DuckDBInstance> {
  if (!cachedDuckDB) {
    cachedDuckDB = (async () => {
      const duckdb = await import('@duckdb/duckdb-wasm');
      const bundles = duckdb.getJsDelivrBundles();
      const bundle = await duckdb.selectBundle(bundles);
      const workerUrl = URL.createObjectURL(
        new Blob([`importScripts("${bundle.mainWorker}");`], {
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
  /** Trusted SQL statement executed directly in the browser DuckDB-Wasm session. */
  sql?: string;
  /** Trusted SQL WHERE predicate clause. */
  where?: string;
  limit?: number;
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
    return executeDuckDBSpatialSql(options.sql);
  }

  // Inspect columns to detect geometry column automatically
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

  const selectCols: string[] = [];
  for (const r of descRows) {
    const colName = String(r.column_name);
    const quoted = quoteIdent(colName);
    if (geomCol && colName === geomCol) {
      selectCols.push(
        `ST_AsGeoJSON(CASE WHEN typeof(${quoted}) = 'BLOB' THEN ST_GeomFromWKB(${quoted}) ELSE ${quoted} END) AS __anymap_geom_json`,
      );
    } else {
      selectCols.push(quoted);
    }
  }

  let query = `SELECT ${selectCols.join(', ')} FROM read_parquet('${safeUrl}')`;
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
