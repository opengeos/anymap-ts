/**
 * Interactive dockable Attribute Table & DuckDB Spatial SQL Console controls.
 *
 * Works across all map backends (both Jupyter notebooks and standalone HTML exports)
 * using safe DOM construction (`textContent`, never raw `innerHTML` for data values).
 */

import type { Feature, FeatureCollection } from 'geojson';

export interface AttributeTableRow {
  _index: number;
  _bounds?: [number, number, number, number] | null;
  _center?: [number, number] | null;
  values: Record<string, unknown>;
}

export interface AttributeTableOptions {
  title?: string;
  rows: AttributeTableRow[];
  columns?: string[];
  collapsed?: boolean;
  maxVisibleRows?: number;
  onRowClick?: (row: AttributeTableRow) => void;
  onFilterChange?: (filteredIndices: number[]) => void;
}

export interface WorkbenchControlHandle {
  element: HTMLElement;
  destroy: () => void;
  setRows?: (rows: AttributeTableRow[]) => void;
}

function computeGeometryCenterAndBounds(
  geom: Feature['geometry'] | null | undefined,
): { center: [number, number] | null; bounds: [number, number, number, number] | null } {
  if (!geom || !('coordinates' in geom)) return { center: null, bounds: null };
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  const walk = (node: unknown): void => {
    if (Array.isArray(node) && node.length > 0) {
      if (typeof node[0] === 'number' && typeof node[1] === 'number') {
        const x = node[0];
        const y = node[1];
        if (Number.isFinite(x) && Number.isFinite(y)) {
          if (x < minX) minX = x;
          if (y < minY) minY = y;
          if (x > maxX) maxX = x;
          if (y > maxY) maxY = y;
        }
      } else {
        for (const child of node) walk(child);
      }
    }
  };
  walk(geom.coordinates);
  if (!Number.isFinite(minX)) return { center: null, bounds: null };
  return {
    center: [(minX + maxX) / 2, (minY + maxY) / 2],
    bounds: [minX, minY, maxX, maxY],
  };
}

/**
 * Convert a GeoJSON FeatureCollection or plain row array into `AttributeTableRow[]`.
 */
export function normalizeTableRows(data: unknown): AttributeTableRow[] {
  if (!data) return [];
  if (typeof data === 'object' && !Array.isArray(data)) {
    const fc = data as FeatureCollection;
    if (fc.type === 'FeatureCollection' && Array.isArray(fc.features)) {
      return fc.features.map((feat, idx) => {
        const { center, bounds } = computeGeometryCenterAndBounds(feat.geometry);
        return {
          _index: idx,
          _center: center,
          _bounds: bounds,
          values: { ...(feat.properties || {}) },
        };
      });
    }
    const maybeFeat = data as Partial<Feature>;
    if (maybeFeat.type === 'Feature') {
      const { center, bounds } = computeGeometryCenterAndBounds(maybeFeat.geometry);
      return [
        {
          _index: 0,
          _center: center,
          _bounds: bounds,
          values: { ...(maybeFeat.properties || {}) },
        },
      ];
    }
  }
  if (Array.isArray(data)) {
    return data.map((item, idx) => {
      const obj = (item && typeof item === 'object' ? item : { value: item }) as Record<
        string,
        unknown
      >;
      const lng = obj.lng ?? obj.lon ?? obj.longitude;
      const lat = obj.lat ?? obj.latitude;
      const center: [number, number] | null =
        typeof lng === 'number' && typeof lat === 'number' ? [lng, lat] : null;
      return {
        _index: idx,
        _center: center,
        _bounds: center ? [center[0], center[1], center[0], center[1]] : null,
        values: { ...obj },
      };
    });
  }
  return [];
}

/**
 * Serialize table rows and columns to RFC 4180 CSV text.
 */
export function rowsToCsv(rows: AttributeTableRow[], columns: string[]): string {
  const esc = (v: unknown): string => {
    let s = v === null || v === undefined ? '' : String(v);
    // Neutralize spreadsheet formula injection for non-numeric strings starting with = + - @ tab CR
    if (typeof v !== 'number' && /^[=+\-@\t\r]/.test(s)) {
      s = `'${s}`;
    }
    return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const header = columns.map(esc).join(',');
  const lines = rows.map((r) => columns.map((c) => esc(r.values[c])).join(','));
  return [header, ...lines].join('\n');
}

/**
 * Compute basic numeric column statistics (count, min, max, mean, 6-bin histogram).
 */
export function computeNumericColumnStats(
  rows: AttributeTableRow[],
  column: string,
): { count: number; min: number; max: number; mean: number; bins: number[] } | null {
  const nums: number[] = [];
  for (const r of rows) {
    const v = r.values[column];
    if (typeof v === 'number' && Number.isFinite(v)) {
      nums.push(v);
    }
  }
  if (nums.length === 0) return null;
  let min = Infinity;
  let max = -Infinity;
  let sum = 0;
  for (const n of nums) {
    if (n < min) min = n;
    if (n > max) max = n;
    sum += n;
  }
  const bins = new Array<number>(6).fill(0);
  const span = max > min ? max - min : 1;
  for (const n of nums) {
    const idx = Math.min(5, Math.floor(((n - min) / span) * 6));
    bins[idx] += 1;
  }
  return { count: nums.length, min, max, mean: sum / nums.length, bins };
}

/**
 * Create a dockable, collapsible Attribute Table drawer with sorting, search
 * filtering, inline numeric histograms, click-to-zoom, and CSV export.
 */
export function createAttributeTableControl(
  options: AttributeTableOptions,
): WorkbenchControlHandle {
  let allRows = [...options.rows];
  let columns =
    options.columns && options.columns.length > 0
      ? [...options.columns]
      : Array.from(
          new Set(allRows.flatMap((r) => Object.keys(r.values))),
        );
  let filterText = '';
  let sortCol: string | null = null;
  let sortAsc = true;
  let collapsed = Boolean(options.collapsed);
  const maxVisible = Math.max(10, options.maxVisibleRows ?? 200);

  const root = document.createElement('div');
  root.className = 'anymap-workbench-drawer anymap-attribute-table';
  root.style.cssText = [
    'position:absolute',
    'left:10px',
    'right:10px',
    'bottom:10px',
    'z-index:1000',
    'background:rgba(15,23,42,0.94)',
    'color:#f1f5f9',
    'border:1px solid rgba(148,163,184,0.35)',
    'border-radius:10px',
    'box-shadow:0 8px 24px rgba(0,0,0,0.35)',
    'font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif',
    'font-size:12px',
    'overflow:hidden',
    'pointer-events:auto',
  ].join(';');

  const header = document.createElement('div');
  header.style.cssText =
    'display:flex;align-items:center;justify-content:space-between;gap:8px;padding:7px 10px;background:rgba(30,41,59,0.95);border-bottom:1px solid rgba(148,163,184,0.2);';

  const titleEl = document.createElement('strong');
  titleEl.className = 'anymap-attr-title';
  titleEl.textContent = options.title || 'Attribute Table';

  const countBadge = document.createElement('span');
  countBadge.className = 'anymap-attr-count';
  countBadge.style.cssText =
    'font-size:11px;color:#94a3b8;background:rgba(148,163,184,0.15);padding:2px 6px;border-radius:999px;';

  const leftGroup = document.createElement('div');
  leftGroup.style.cssText = 'display:flex;align-items:center;gap:8px;';
  leftGroup.appendChild(titleEl);
  leftGroup.appendChild(countBadge);

  const rightGroup = document.createElement('div');
  rightGroup.style.cssText = 'display:flex;align-items:center;gap:6px;';

  const searchInput = document.createElement('input');
  searchInput.type = 'search';
  searchInput.placeholder = 'Filter rows...';
  searchInput.className = 'anymap-attr-search';
  searchInput.style.cssText =
    'background:#0f172a;color:#f8fafc;border:1px solid rgba(148,163,184,0.35);border-radius:6px;padding:3px 7px;font-size:11px;width:150px;';

  const csvBtn = document.createElement('button');
  csvBtn.type = 'button';
  csvBtn.className = 'anymap-attr-csv';
  csvBtn.textContent = 'CSV';
  csvBtn.style.cssText =
    'background:#334155;color:#f8fafc;border:none;border-radius:6px;padding:3px 8px;font-size:11px;cursor:pointer;';

  const toggleBtn = document.createElement('button');
  toggleBtn.type = 'button';
  toggleBtn.className = 'anymap-attr-toggle';
  toggleBtn.style.cssText =
    'background:#334155;color:#f8fafc;border:none;border-radius:6px;padding:3px 8px;font-size:11px;cursor:pointer;';

  rightGroup.appendChild(searchInput);
  rightGroup.appendChild(csvBtn);
  rightGroup.appendChild(toggleBtn);
  header.appendChild(leftGroup);
  header.appendChild(rightGroup);
  root.appendChild(header);

  const bodyWrap = document.createElement('div');
  bodyWrap.className = 'anymap-attr-body';
  bodyWrap.style.cssText = 'max-height:220px;overflow:auto;';

  const statsBar = document.createElement('div');
  statsBar.className = 'anymap-attr-stats';
  statsBar.style.cssText =
    'display:flex;flex-wrap:wrap;gap:10px;padding:5px 10px;background:rgba(15,23,42,0.75);border-bottom:1px solid rgba(148,163,184,0.15);font-size:11px;color:#cbd5e1;';
  bodyWrap.appendChild(statsBar);

  const table = document.createElement('table');
  table.style.cssText = 'width:100%;border-collapse:collapse;text-align:left;';
  const thead = document.createElement('thead');
  const tbody = document.createElement('tbody');
  table.appendChild(thead);
  table.appendChild(tbody);
  bodyWrap.appendChild(table);
  root.appendChild(bodyWrap);

  let currentFiltered: AttributeTableRow[] = [];

  const render = (): void => {
    toggleBtn.textContent = collapsed ? 'Expand' : 'Collapse';
    bodyWrap.style.display = collapsed ? 'none' : 'block';

    const needle = filterText.trim().toLowerCase();
    let rows = allRows.filter((r) => {
      if (!needle) return true;
      return columns.some((c) => {
        const val = r.values[c];
        return val !== null && val !== undefined && String(val).toLowerCase().includes(needle);
      });
    });

    if (sortCol) {
      const col = sortCol;
      rows = [...rows].sort((a, b) => {
        const av = a.values[col];
        const bv = b.values[col];
        if (typeof av === 'number' && typeof bv === 'number') {
          return sortAsc ? av - bv : bv - av;
        }
        return sortAsc
          ? String(av ?? '').localeCompare(String(bv ?? ''))
          : String(bv ?? '').localeCompare(String(av ?? ''));
      });
    }

    currentFiltered = rows;
    countBadge.textContent = `${rows.length} / ${allRows.length} rows`;
    options.onFilterChange?.(rows.map((r) => r._index));

    // Render numeric summary stats & sparkbar histograms
    statsBar.textContent = '';
    let statCount = 0;
    for (const col of columns) {
      const st = computeNumericColumnStats(rows, col);
      if (!st) continue;
      statCount++;
      const chip = document.createElement('div');
      chip.style.cssText = 'display:inline-flex;align-items:center;gap:5px;';
      const lbl = document.createElement('span');
      lbl.textContent = `${col}: min ${st.min.toFixed(1)}, mean ${st.mean.toFixed(1)}, max ${st.max.toFixed(1)}`;
      chip.appendChild(lbl);

      const spark = document.createElement('span');
      spark.style.cssText = 'display:inline-flex;align-items:flex-end;gap:1px;height:14px;';
      const peak = Math.max(1, ...st.bins);
      for (const b of st.bins) {
        const bar = document.createElement('span');
        const h = Math.max(2, Math.round((b / peak) * 14));
        bar.style.cssText = `width:4px;height:${h}px;background:#38bdf8;border-radius:1px;display:inline-block;`;
        spark.appendChild(bar);
      }
      chip.appendChild(spark);
      statsBar.appendChild(chip);
      if (statCount >= 4) break;
    }
    statsBar.style.display = statCount > 0 ? 'flex' : 'none';

    // Render header
    thead.textContent = '';
    const trHead = document.createElement('tr');
    for (const col of columns) {
      const th = document.createElement('th');
      th.style.cssText =
        'padding:5px 8px;position:sticky;top:0;background:#1e293b;cursor:pointer;user-select:none;border-bottom:1px solid rgba(148,163,184,0.25);white-space:nowrap;';
      const arrow = sortCol === col ? (sortAsc ? ' ▲' : ' ▼') : '';
      th.textContent = `${col}${arrow}`;
      th.addEventListener('click', () => {
        if (sortCol === col) {
          sortAsc = !sortAsc;
        } else {
          sortCol = col;
          sortAsc = true;
        }
        render();
      });
      trHead.appendChild(th);
    }
    thead.appendChild(trHead);

    // Render body rows
    tbody.textContent = '';
    for (const row of rows.slice(0, maxVisible)) {
      const tr = document.createElement('tr');
      tr.style.cssText =
        'cursor:pointer;border-bottom:1px solid rgba(148,163,184,0.12);';
      tr.addEventListener('click', () => options.onRowClick?.(row));
      for (const col of columns) {
        const td = document.createElement('td');
        td.style.cssText = 'padding:4px 8px;white-space:nowrap;max-width:220px;overflow:hidden;text-overflow:ellipsis;';
        const val = row.values[col];
        td.textContent = val === null || val === undefined ? '' : String(val);
        tr.appendChild(td);
      }
      tbody.appendChild(tr);
    }
  };

  searchInput.addEventListener('input', () => {
    filterText = searchInput.value;
    render();
  });

  toggleBtn.addEventListener('click', () => {
    collapsed = !collapsed;
    render();
  });

  csvBtn.addEventListener('click', () => {
    const csv = rowsToCsv(currentFiltered, columns);
    if (typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function') {
      const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${(options.title || 'attributes').replace(/\s+/g, '_').toLowerCase()}.csv`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    }
  });

  render();

  return {
    element: root,
    destroy: () => root.remove(),
    setRows: (nextRows: AttributeTableRow[]) => {
      allRows = [...nextRows];
      if (!options.columns || options.columns.length === 0) {
        columns = Array.from(new Set(allRows.flatMap((r) => Object.keys(r.values))));
      }
      render();
    },
  };
}

export interface SqlConsoleOptions {
  title?: string;
  defaultSql?: string;
  presets?: Array<{ label: string; sql: string }>;
  collapsed?: boolean;
  onExecute?: (sql: string) => Promise<FeatureCollection>;
  onResultLayer?: (fc: FeatureCollection, sql: string) => void;
}

/**
 * Create a dockable DuckDB Spatial SQL Console drawer.
 */
export function createSqlConsoleControl(options: SqlConsoleOptions): WorkbenchControlHandle {
  let collapsed = Boolean(options.collapsed);

  const root = document.createElement('div');
  root.className = 'anymap-workbench-drawer anymap-sql-console';
  root.style.cssText = [
    'position:absolute',
    'top:10px',
    'left:10px',
    'width:360px',
    'max-width:calc(100% - 20px)',
    'z-index:1001',
    'background:rgba(15,23,42,0.94)',
    'color:#f1f5f9',
    'border:1px solid rgba(148,163,184,0.35)',
    'border-radius:10px',
    'box-shadow:0 8px 24px rgba(0,0,0,0.35)',
    'font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif',
    'font-size:12px',
    'overflow:hidden',
    'pointer-events:auto',
  ].join(';');

  const header = document.createElement('div');
  header.style.cssText =
    'display:flex;align-items:center;justify-content:space-between;padding:7px 10px;background:rgba(30,41,59,0.95);border-bottom:1px solid rgba(148,163,184,0.2);';

  const titleEl = document.createElement('strong');
  titleEl.textContent = options.title || 'DuckDB Spatial SQL';
  const toggleBtn = document.createElement('button');
  toggleBtn.type = 'button';
  toggleBtn.style.cssText =
    'background:#334155;color:#f8fafc;border:none;border-radius:6px;padding:3px 8px;font-size:11px;cursor:pointer;';

  header.appendChild(titleEl);
  header.appendChild(toggleBtn);
  root.appendChild(header);

  const body = document.createElement('div');
  body.style.cssText = 'padding:8px 10px;display:flex;flex-direction:column;gap:8px;';

  const textarea = document.createElement('textarea');
  textarea.className = 'anymap-sql-input';
  textarea.rows = 4;
  textarea.value =
    options.defaultSql ||
    "SELECT 'San Francisco' AS city, -122.4194 AS lng, 37.7749 AS lat";
  textarea.style.cssText =
    'width:100%;box-sizing:border-box;background:#020617;color:#e2e8f0;border:1px solid rgba(148,163,184,0.35);border-radius:6px;padding:6px;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:11px;resize:vertical;';
  body.appendChild(textarea);

  if (options.presets && options.presets.length > 0) {
    const presetRow = document.createElement('div');
    presetRow.style.cssText = 'display:flex;flex-wrap:wrap;gap:4px;';
    for (const preset of options.presets) {
      const chip = document.createElement('button');
      chip.type = 'button';
      chip.textContent = preset.label;
      chip.style.cssText =
        'background:rgba(56,189,248,0.18);color:#7dd3fc;border:1px solid rgba(56,189,248,0.35);border-radius:999px;padding:2px 8px;font-size:11px;cursor:pointer;';
      chip.addEventListener('click', () => {
        textarea.value = preset.sql;
      });
      presetRow.appendChild(chip);
    }
    body.appendChild(presetRow);
  }

  const actionRow = document.createElement('div');
  actionRow.style.cssText = 'display:flex;align-items:center;justify-content:space-between;gap:8px;';

  const runBtn = document.createElement('button');
  runBtn.type = 'button';
  runBtn.className = 'anymap-sql-run';
  runBtn.textContent = 'Run SQL';
  runBtn.style.cssText =
    'background:#2563eb;color:#ffffff;border:none;border-radius:6px;padding:5px 12px;font-size:11px;font-weight:600;cursor:pointer;';

  const statusEl = document.createElement('span');
  statusEl.className = 'anymap-sql-status';
  statusEl.style.cssText = 'font-size:11px;color:#94a3b8;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;';
  statusEl.textContent = 'Ready';

  actionRow.appendChild(runBtn);
  actionRow.appendChild(statusEl);
  body.appendChild(actionRow);
  root.appendChild(body);

  const syncCollapse = (): void => {
    toggleBtn.textContent = collapsed ? 'Expand' : 'Collapse';
    body.style.display = collapsed ? 'none' : 'flex';
  };
  syncCollapse();

  toggleBtn.addEventListener('click', () => {
    collapsed = !collapsed;
    syncCollapse();
  });

  runBtn.addEventListener('click', async () => {
    const sql = textarea.value.trim();
    if (!sql) return;
    runBtn.disabled = true;
    statusEl.textContent = 'Running...';
    statusEl.style.color = '#fbbf24';
    try {
      if (!options.onExecute) {
        throw new Error('SQL execution is not configured for this backend');
      }
      const fc = await options.onExecute(sql);
      statusEl.textContent = `${fc.features.length} features returned`;
      statusEl.style.color = '#4ade80';
      options.onResultLayer?.(fc, sql);
    } catch (err) {
      statusEl.textContent = err instanceof Error ? err.message : String(err);
      statusEl.style.color = '#f87171';
    } finally {
      runBtn.disabled = false;
    }
  });

  return {
    element: root,
    destroy: () => root.remove(),
  };
}
