/**
 * Unified, collapsible, MapLibre-grade layer control for all non-MapLibre
 * anymap-ts backends.
 *
 * Features:
 * - Compact floating layers toggle button with layer count badge
 * - Collapsible, edge-resizable floating panel anchored to any corner
 * - Automatic search filter for large layer lists (>= 6 layers)
 * - Show All / Hide All bulk actions
 * - Grouped Basemaps (radio or checkbox) and Layers sections
 * - Geometry / layer-type SVG symbols with color swatches & compact type badges
 * - Live opacity slider with filled track progress and double-click exact entry
 * - Zoom-to-layer action and inline-confirmed remove action
 * - Pointer-event drag-and-drop layer reordering
 * - Light & dark theme support immune to JupyterLab / VS Code dark-mode overrides
 * - Zero innerHTML (100% safe DOM APIs) and focus-preserving in-place updates
 */

import './layerControl.css';
import { sanitizeCssColor } from '../utils/html';
import { normalizeCornerPosition, type CornerPosition } from './overlayUi';

export type LayerSymbolKind =
  | 'point'
  | 'line'
  | 'polygon'
  | 'raster'
  | 'heatmap'
  | '3d'
  | 'arc'
  | 'marker'
  | 'vector'
  | 'basemap'
  | 'layer';

export interface LayerControlEntry {
  id: string;
  label?: string;
  visible: boolean;
  /** Opacity in [0, 1]. When omitted, opacity slider is hidden unless `hasOpacity` is true. */
  opacity?: number;
  /** Explicitly toggle whether an opacity slider is shown for this entry. */
  hasOpacity?: boolean;
  /** Compact type badge (e.g. 'GeoJSON', 'Tile', 'WMS', '3D', 'Heatmap'). */
  badge?: string;
  /** SVG symbol style for the layer row. */
  symbol?: LayerSymbolKind;
  /** Optional accent/swatch CSS color for the layer symbol. */
  color?: string;
  /** Section grouping: 'layer' (default) or 'basemap'. */
  group?: 'layer' | 'basemap';
  /** If true and group === 'basemap', render as mutually exclusive radio buttons. */
  exclusive?: boolean;
  /** Allow removing this layer via the UI (default true when onRemove is provided). */
  removable?: boolean;
  /** Allow zooming to this layer via the UI (default true when onZoomTo is provided). */
  zoomable?: boolean;
  /** Allow drag-reordering this layer (default true for non-basemaps when onReorder is provided). */
  reorderable?: boolean;
}

export interface AnymapLayerControlOptions {
  title?: string;
  position?: CornerPosition | string;
  collapsed?: boolean;
  theme?: 'light' | 'dark';
  /**
   * When true (default), the control uses `position: absolute` anchored to `position`.
   * Set false when mounting inside a library's own corner control container
   * (Mapbox, Leaflet, DeckGL, ArcGIS).
   */
  positioned?: boolean;
  /** Additional class names to attach to the root element (for backend selector compatibility). */
  className?: string;
  emptyText?: string;
  filterLayers?: string[] | null;
  panelWidth?: number;
  panelMinWidth?: number;
  panelMaxWidth?: number;
  onToggle: (id: string, visible: boolean) => void;
  onSelectBasemap?: (id: string) => void;
  onOpacityChange?: (id: string, opacity: number) => void;
  onRemove?: (id: string) => void;
  onZoomTo?: (id: string) => void;
  onReorder?: (orderedIds: string[]) => void;
  onToggleAll?: (visible: boolean, ids: string[]) => void;
}

const SVG_NS = 'http://www.w3.org/2000/svg';
const SEARCH_THRESHOLD = 6;
let controlInstanceSeq = 0;

type SvgChildSpec = [string, Record<string, string>];

function createSvg(
  viewBox: string,
  children: SvgChildSpec[],
  attrs?: Record<string, string>,
): SVGSVGElement {
  const svg = document.createElementNS(SVG_NS, 'svg');
  svg.setAttribute('viewBox', viewBox);
  svg.setAttribute('aria-hidden', 'true');
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      svg.setAttribute(k, v);
    }
  }
  for (const [tag, childAttrs] of children) {
    const el = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(childAttrs)) {
      el.setAttribute(k, v);
    }
    svg.appendChild(el);
  }
  return svg;
}

function createLayersIcon(): SVGSVGElement {
  return createSvg('0 0 24 24', [
    ['polygon', { points: '12 2 2 7 12 12 22 7 12 2' }],
    ['polyline', { points: '2 17 12 22 22 17' }],
    ['polyline', { points: '2 12 12 17 22 12' }],
  ]);
}

function createCloseIcon(): SVGSVGElement {
  return createSvg('0 0 24 24', [
    ['line', { x1: '18', y1: '6', x2: '6', y2: '18' }],
    ['line', { x1: '6', y1: '6', x2: '18', y2: '18' }],
  ]);
}

function createSearchIcon(): SVGSVGElement {
  return createSvg('0 0 24 24', [
    ['circle', { cx: '11', cy: '11', r: '7' }],
    ['line', { x1: '21', y1: '21', x2: '16.65', y2: '16.65' }],
  ]);
}

function createZoomIcon(): SVGSVGElement {
  return createSvg('0 0 24 24', [
    ['circle', { cx: '12', cy: '12', r: '7' }],
    ['line', { x1: '12', y1: '2', x2: '12', y2: '5' }],
    ['line', { x1: '12', y1: '19', x2: '12', y2: '22' }],
    ['line', { x1: '2', y1: '12', x2: '5', y2: '12' }],
    ['line', { x1: '19', y1: '12', x2: '22', y2: '12' }],
  ]);
}

function createTrashIcon(): SVGSVGElement {
  return createSvg('0 0 24 24', [
    ['polyline', { points: '3 6 5 6 21 6' }],
    ['path', { d: 'M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6' }],
    ['path', { d: 'M10 11v6' }],
    ['path', { d: 'M14 11v6' }],
    ['path', { d: 'M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2' }],
  ]);
}

function createDragHandleIcon(): SVGSVGElement {
  return createSvg('0 0 16 16', [
    ['circle', { cx: '5.5', cy: '3.5', r: '1.2' }],
    ['circle', { cx: '10.5', cy: '3.5', r: '1.2' }],
    ['circle', { cx: '5.5', cy: '8', r: '1.2' }],
    ['circle', { cx: '10.5', cy: '8', r: '1.2' }],
    ['circle', { cx: '5.5', cy: '12.5', r: '1.2' }],
    ['circle', { cx: '10.5', cy: '12.5', r: '1.2' }],
  ]);
}

function createLayerSymbol(kind: LayerSymbolKind = 'layer', color?: string): SVGSVGElement {
  const safeColor = color ? sanitizeCssColor(color, 'currentColor') : 'currentColor';
  switch (kind) {
    case 'point':
      return createSvg('0 0 16 16', [
        ['circle', { cx: '8', cy: '8', r: '4.5', fill: safeColor, 'fill-opacity': '0.3', stroke: safeColor, 'stroke-width': '1.8' }],
      ]);
    case 'marker':
      return createSvg('0 0 16 16', [
        [
          'path',
          {
            d: 'M8 14.2S3.2 9.9 3.2 6.2a4.8 4.8 0 1 1 9.6 0c0 3.7-4.8 8-4.8 8z',
            fill: safeColor,
            'fill-opacity': '0.25',
            stroke: safeColor,
            'stroke-width': '1.5',
          },
        ],
        ['circle', { cx: '8', cy: '6.2', r: '1.5', fill: safeColor }],
      ]);
    case 'line':
      return createSvg('0 0 16 16', [
        [
          'polyline',
          {
            points: '2,12 6,5 10,10 14,3',
            fill: 'none',
            stroke: safeColor,
            'stroke-width': '2',
            'stroke-linecap': 'round',
            'stroke-linejoin': 'round',
          },
        ],
      ]);
    case 'arc':
      return createSvg('0 0 16 16', [
        [
          'path',
          {
            d: 'M2.2 12.2C4.5 3.6 11.5 3.6 13.8 12.2',
            fill: 'none',
            stroke: safeColor,
            'stroke-width': '1.9',
            'stroke-linecap': 'round',
          },
        ],
        ['circle', { cx: '2.2', cy: '12.2', r: '1.5', fill: safeColor }],
        ['circle', { cx: '13.8', cy: '12.2', r: '1.5', fill: safeColor }],
      ]);
    case 'polygon':
      return createSvg('0 0 16 16', [
        [
          'polygon',
          {
            points: '3,4 12,2.5 13.5,11 7,13.5 2.5,10',
            fill: safeColor,
            'fill-opacity': '0.28',
            stroke: safeColor,
            'stroke-width': '1.6',
            'stroke-linejoin': 'round',
          },
        ],
      ]);
    case 'raster':
      return createSvg('0 0 16 16', [
        ['rect', { x: '2', y: '2', width: '5.5', height: '5.5', rx: '0.8', fill: safeColor, 'fill-opacity': '0.75' }],
        ['rect', { x: '8.5', y: '2', width: '5.5', height: '5.5', rx: '0.8', fill: safeColor, 'fill-opacity': '0.28' }],
        ['rect', { x: '2', y: '8.5', width: '5.5', height: '5.5', rx: '0.8', fill: safeColor, 'fill-opacity': '0.35' }],
        ['rect', { x: '8.5', y: '8.5', width: '5.5', height: '5.5', rx: '0.8', fill: safeColor, 'fill-opacity': '0.6' }],
      ]);
    case 'heatmap':
      return createSvg('0 0 16 16', [
        ['circle', { cx: '8', cy: '8', r: '6', fill: safeColor, 'fill-opacity': '0.2' }],
        ['circle', { cx: '8', cy: '8', r: '3.8', fill: safeColor, 'fill-opacity': '0.45' }],
        ['circle', { cx: '8', cy: '8', r: '1.8', fill: safeColor }],
      ]);
    case '3d':
      return createSvg('0 0 16 16', [
        [
          'polygon',
          {
            points: '8,2 14,5.2 8,8.4 2,5.2',
            fill: safeColor,
            'fill-opacity': '0.35',
            stroke: safeColor,
            'stroke-width': '1.3',
            'stroke-linejoin': 'round',
          },
        ],
        [
          'polyline',
          {
            points: '2,5.2 2,11 8,14.2 14,11 14,5.2',
            fill: 'none',
            stroke: safeColor,
            'stroke-width': '1.3',
            'stroke-linejoin': 'round',
          },
        ],
        ['line', { x1: '8', y1: '8.4', x2: '8', y2: '14.2', stroke: safeColor, 'stroke-width': '1.3' }],
      ]);
    case 'basemap':
      return createSvg('0 0 16 16', [
        [
          'polygon',
          {
            points: '1.8,3.6 5.8,2.2 10.2,3.8 14.2,2.4 14.2,12.4 10.2,13.8 5.8,12.2 1.8,13.6',
            fill: safeColor,
            'fill-opacity': '0.2',
            stroke: safeColor,
            'stroke-width': '1.4',
            'stroke-linejoin': 'round',
          },
        ],
        ['line', { x1: '5.8', y1: '2.2', x2: '5.8', y2: '12.2', stroke: safeColor, 'stroke-width': '1.1' }],
        ['line', { x1: '10.2', y1: '3.8', x2: '10.2', y2: '13.8', stroke: safeColor, 'stroke-width': '1.1' }],
      ]);
    case 'vector':
      return createSvg('0 0 16 16', [
        ['rect', { x: '2.5', y: '3', width: '11', height: '10', rx: '2', fill: safeColor, 'fill-opacity': '0.2', stroke: safeColor, 'stroke-width': '1.5' }],
        ['circle', { cx: '6', cy: '7', r: '1.3', fill: safeColor }],
        ['polyline', { points: '5,11 8,8.5 11.5,10', fill: 'none', stroke: safeColor, 'stroke-width': '1.4', 'stroke-linecap': 'round' }],
      ]);
    default:
      return createSvg('0 0 16 16', [
        [
          'polygon',
          {
            points: '8,2 14,5.5 8,9 2,5.5',
            fill: safeColor,
            'fill-opacity': '0.28',
            stroke: safeColor,
            'stroke-width': '1.4',
            'stroke-linejoin': 'round',
          },
        ],
        [
          'polyline',
          {
            points: '2,9.2 8,12.7 14,9.2',
            fill: 'none',
            stroke: safeColor,
            'stroke-width': '1.4',
            'stroke-linecap': 'round',
            'stroke-linejoin': 'round',
          },
        ],
      ]);
  }
}

function escapeSelectorAttr(value: string): string {
  if (typeof CSS !== 'undefined' && typeof CSS.escape === 'function') {
    return CSS.escape(value);
  }
  return value.replace(/["\\]/g, '\\$&');
}

function clamp(val: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, val));
}

export class AnymapLayerControl {
  private options: AnymapLayerControlOptions;
  private position: CornerPosition;
  private collapsed: boolean;
  private theme: 'light' | 'dark';
  private filterSet: Set<string> | null;
  private panelMinWidth: number;
  private panelMaxWidth: number;
  private panelWidth: number;
  private radioGroupName: string;

  private rootEl: HTMLDivElement;
  private toggleBtn: HTMLButtonElement;
  private toggleBadge: HTMLSpanElement;
  private panelEl: HTMLDivElement;
  private countEl: HTMLSpanElement;
  private searchWrap: HTMLDivElement;
  private searchInput: HTMLInputElement;
  private searchClearBtn: HTMLButtonElement;
  private actionsEl: HTMLDivElement;
  private listEl: HTMLDivElement;

  private layers: LayerControlEntry[] = [];
  private searchQuery = '';
  private lastStructureSignature = '';
  private pendingRemoveId: string | null = null;
  private activeCleanups: Array<() => void> = [];
  private destroyed = false;

  constructor(options: AnymapLayerControlOptions) {
    controlInstanceSeq += 1;
    this.radioGroupName = `anymap-lc-basemap-${controlInstanceSeq}`;
    this.options = options;
    this.position = normalizeCornerPosition(options.position, 'top-right');
    this.collapsed = options.collapsed ?? true;
    this.theme = options.theme ?? 'light';
    this.filterSet =
      Array.isArray(options.filterLayers) && options.filterLayers.length > 0
        ? new Set(options.filterLayers)
        : null;
    this.panelMinWidth = options.panelMinWidth ?? 220;
    this.panelMaxWidth = options.panelMaxWidth ?? 420;
    this.panelWidth = clamp(options.panelWidth ?? 268, this.panelMinWidth, this.panelMaxWidth);

    // Root container
    this.rootEl = document.createElement('div');
    const positioned = options.positioned !== false;
    const classes = [
      'anymap-lc',
      positioned ? 'anymap-lc-positioned' : 'anymap-lc-inline',
      `anymap-lc-pos-${this.position}`,
    ];
    if (options.className) {
      classes.push(options.className);
    }
    this.rootEl.className = classes.join(' ');
    this.rootEl.dataset.theme = this.theme;
    this.rootEl.setAttribute('data-control', 'layer-control');

    // Prevent clicks/drags/scrolls inside the control from bubbling to the map canvas
    const stopPropagation = (e: Event) => {
      e.stopPropagation();
    };
    for (const evt of ['mousedown', 'pointerdown', 'dblclick', 'wheel', 'touchstart', 'click']) {
      this.rootEl.addEventListener(evt, stopPropagation);
    }

    // Compact icon toggle button
    this.toggleBtn = document.createElement('button');
    this.toggleBtn.type = 'button';
    this.toggleBtn.className = 'anymap-lc-toggle';
    this.toggleBtn.title = options.title || 'Layers';
    this.toggleBtn.setAttribute('aria-label', options.title || 'Toggle layers panel');
    this.toggleBtn.setAttribute('aria-expanded', String(!this.collapsed));
    this.toggleBtn.appendChild(createLayersIcon());

    this.toggleBadge = document.createElement('span');
    this.toggleBadge.className = 'anymap-lc-toggle-badge';
    this.toggleBadge.hidden = true;
    this.toggleBtn.appendChild(this.toggleBadge);

    this.toggleBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      this.setCollapsed(!this.collapsed);
    });

    // Floating panel
    this.panelEl = document.createElement('div');
    this.panelEl.className = `anymap-lc-panel${this.collapsed ? ' anymap-lc-collapsed' : ''}`;
    this.panelEl.style.width = `${this.panelWidth}px`;
    this.panelEl.setAttribute('role', 'region');
    this.panelEl.setAttribute('aria-label', options.title || 'Layers');

    // Edge resize handle (inner edge relative to corner)
    const resizeSide = this.position.endsWith('right') ? 'left' : 'right';
    const resizeHandle = document.createElement('div');
    resizeHandle.className = `anymap-lc-resize-handle anymap-lc-resize-handle-${resizeSide}`;
    resizeHandle.title = 'Drag to resize';
    this.wireResizeHandle(resizeHandle, resizeSide);
    this.panelEl.appendChild(resizeHandle);

    // Header
    const header = document.createElement('div');
    header.className = 'anymap-lc-header';

    const headerLeft = document.createElement('div');
    headerLeft.className = 'anymap-lc-header-left';

    const headerIcon = document.createElement('span');
    headerIcon.className = 'anymap-lc-header-icon';
    headerIcon.appendChild(createLayersIcon());

    const titleEl = document.createElement('span');
    titleEl.className = 'anymap-lc-title';
    titleEl.textContent = options.title || 'Layers';

    this.countEl = document.createElement('span');
    this.countEl.className = 'anymap-lc-count';
    this.countEl.textContent = '0';

    headerLeft.appendChild(headerIcon);
    headerLeft.appendChild(titleEl);
    headerLeft.appendChild(this.countEl);

    const closeBtn = document.createElement('button');
    closeBtn.type = 'button';
    closeBtn.className = 'anymap-lc-close';
    closeBtn.title = 'Collapse layers panel';
    closeBtn.setAttribute('aria-label', 'Collapse layers panel');
    closeBtn.appendChild(createCloseIcon());
    closeBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      this.setCollapsed(true);
    });

    header.appendChild(headerLeft);
    header.appendChild(closeBtn);
    this.panelEl.appendChild(header);

    // Search bar
    this.searchWrap = document.createElement('div');
    this.searchWrap.className = 'anymap-lc-search-wrap';
    this.searchWrap.hidden = true;

    const searchIcon = document.createElement('span');
    searchIcon.className = 'anymap-lc-search-icon';
    searchIcon.appendChild(createSearchIcon());

    this.searchInput = document.createElement('input');
    this.searchInput.type = 'text';
    this.searchInput.className = 'anymap-lc-search';
    this.searchInput.placeholder = 'Filter layers...';
    this.searchInput.setAttribute('aria-label', 'Filter layers');

    this.searchClearBtn = document.createElement('button');
    this.searchClearBtn.type = 'button';
    this.searchClearBtn.className = 'anymap-lc-search-clear';
    this.searchClearBtn.textContent = '\u00d7';
    this.searchClearBtn.title = 'Clear filter';
    this.searchClearBtn.setAttribute('aria-label', 'Clear filter');
    this.searchClearBtn.hidden = true;

    this.searchInput.addEventListener('input', () => {
      this.searchQuery = this.searchInput.value;
      this.searchClearBtn.hidden = this.searchQuery.length === 0;
      this.renderList(true);
    });

    this.searchClearBtn.addEventListener('click', () => {
      this.searchQuery = '';
      this.searchInput.value = '';
      this.searchClearBtn.hidden = true;
      this.renderList(true);
      this.searchInput.focus();
    });

    this.searchWrap.appendChild(searchIcon);
    this.searchWrap.appendChild(this.searchInput);
    this.searchWrap.appendChild(this.searchClearBtn);
    this.panelEl.appendChild(this.searchWrap);

    // Quick bulk actions (Show All / Hide All)
    this.actionsEl = document.createElement('div');
    this.actionsEl.className = 'anymap-lc-actions';
    this.actionsEl.hidden = true;

    const showAllBtn = document.createElement('button');
    showAllBtn.type = 'button';
    showAllBtn.className = 'anymap-lc-action-btn';
    showAllBtn.textContent = 'Show All';
    showAllBtn.addEventListener('click', () => this.toggleAllDataLayers(true));

    const hideAllBtn = document.createElement('button');
    hideAllBtn.type = 'button';
    hideAllBtn.className = 'anymap-lc-action-btn anymap-lc-action-secondary';
    hideAllBtn.textContent = 'Hide All';
    hideAllBtn.addEventListener('click', () => this.toggleAllDataLayers(false));

    this.actionsEl.appendChild(showAllBtn);
    this.actionsEl.appendChild(hideAllBtn);
    this.panelEl.appendChild(this.actionsEl);

    // Scrollable list body
    this.listEl = document.createElement('div');
    this.listEl.className = 'anymap-lc-list';
    this.panelEl.appendChild(this.listEl);

    // Escape key closes confirm or collapses panel
    this.panelEl.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        if (this.pendingRemoveId) {
          this.pendingRemoveId = null;
          this.renderList(true);
        } else if (document.activeElement === this.searchInput && this.searchQuery) {
          this.searchQuery = '';
          this.searchInput.value = '';
          this.searchClearBtn.hidden = true;
          this.renderList(true);
        } else {
          this.setCollapsed(true);
          this.toggleBtn.focus();
        }
      }
    });

    this.rootEl.appendChild(this.toggleBtn);
    this.rootEl.appendChild(this.panelEl);
  }

  getElement(): HTMLDivElement {
    return this.rootEl;
  }

  isCollapsed(): boolean {
    return this.collapsed;
  }

  setCollapsed(collapsed: boolean): void {
    this.collapsed = collapsed;
    this.panelEl.classList.toggle('anymap-lc-collapsed', collapsed);
    this.toggleBtn.setAttribute('aria-expanded', String(!collapsed));
    this.updateCounts();
  }

  setTheme(theme: 'light' | 'dark'): void {
    this.theme = theme;
    this.rootEl.dataset.theme = theme;
  }

  setFilterLayers(filterLayers: string[] | null | undefined): void {
    this.filterSet =
      Array.isArray(filterLayers) && filterLayers.length > 0 ? new Set(filterLayers) : null;
    this.renderList(true);
  }

  update(entries: LayerControlEntry[]): void {
    if (this.destroyed) return;
    this.layers = entries.map((e) => ({ ...e }));
    this.renderList(false);
  }

  destroy(): void {
    this.destroyed = true;
    for (const cleanup of this.activeCleanups) {
      cleanup();
    }
    this.activeCleanups = [];
    this.rootEl.remove();
  }

  private getFilteredEntries(): LayerControlEntry[] {
    let items = this.filterSet
      ? this.layers.filter((l) => this.filterSet!.has(l.id))
      : this.layers;

    const q = this.searchQuery.trim().toLowerCase();
    if (q) {
      items = items.filter((l) => {
        const name = (l.label ?? l.id).toLowerCase();
        const badge = (l.badge ?? '').toLowerCase();
        return name.includes(q) || l.id.toLowerCase().includes(q) || badge.includes(q);
      });
    }
    return items;
  }

  private getUnsearchedEntries(): LayerControlEntry[] {
    return this.filterSet
      ? this.layers.filter((l) => this.filterSet!.has(l.id))
      : this.layers;
  }

  private updateCounts(): void {
    const all = this.getUnsearchedEntries();
    const visibleCount = all.filter((l) => l.visible).length;
    this.countEl.textContent = all.length > 0 ? `${visibleCount}/${all.length}` : '0';

    if (this.collapsed && all.length > 0) {
      this.toggleBadge.textContent = String(all.length);
      this.toggleBadge.hidden = false;
    } else {
      this.toggleBadge.hidden = true;
    }
  }

  private toggleAllDataLayers(visible: boolean): void {
    const dataLayers = this.getFilteredEntries().filter((l) => l.group !== 'basemap');
    const ids = dataLayers.map((l) => l.id);
    if (ids.length === 0) return;

    if (this.options.onToggleAll) {
      this.options.onToggleAll(visible, ids);
    } else {
      for (const layer of dataLayers) {
        if (layer.visible !== visible) {
          layer.visible = visible;
          this.options.onToggle(layer.id, visible);
        }
      }
    }
    // Sync local mirror & UI in case backend doesn't immediately call update()
    for (const layer of this.layers) {
      if (ids.includes(layer.id)) {
        layer.visible = visible;
      }
    }
    this.renderList(false);
  }

  private renderList(forceRebuild: boolean): void {
    const unsearched = this.getUnsearchedEntries();
    const visibleEntries = this.getFilteredEntries();
    this.updateCounts();

    // Show search bar when >= SEARCH_THRESHOLD total layers (or an active query exists)
    this.searchWrap.hidden = unsearched.length < SEARCH_THRESHOLD && this.searchQuery.length === 0;

    // Show Show All / Hide All when >= 2 data layers
    const dataCount = unsearched.filter((l) => l.group !== 'basemap').length;
    this.actionsEl.hidden = dataCount < 2;

    if (this.pendingRemoveId && !visibleEntries.some((l) => l.id === this.pendingRemoveId)) {
      this.pendingRemoveId = null;
    }

    const signature = [
      this.pendingRemoveId ?? '',
      ...visibleEntries.map((l) =>
        [
          l.id,
          l.label ?? '',
          l.badge ?? '',
          l.symbol ?? '',
          l.color ?? '',
          l.group ?? 'layer',
          l.exclusive ? '1' : '0',
          this.entryHasOpacity(l) ? '1' : '0',
          this.entryIsRemovable(l) ? '1' : '0',
          this.entryIsZoomable(l) ? '1' : '0',
          this.entryIsReorderable(l) ? '1' : '0',
        ].join('|'),
      ),
    ].join(';;');

    if (!forceRebuild && signature === this.lastStructureSignature && visibleEntries.length > 0) {
      this.patchEntriesInPlace(visibleEntries);
      return;
    }

    this.lastStructureSignature = signature;
    this.listEl.textContent = '';

    if (visibleEntries.length === 0) {
      const empty = document.createElement('div');
      empty.className = 'anymap-lc-empty';
      empty.textContent = this.searchQuery.trim()
        ? 'No matching layers'
        : this.options.emptyText || 'No layers added';
      this.listEl.appendChild(empty);
      return;
    }

    const dataLayers = visibleEntries.filter((l) => l.group !== 'basemap');
    const basemaps = visibleEntries.filter((l) => l.group === 'basemap');
    const showSections = dataLayers.length > 0 && basemaps.length > 0;

    if (dataLayers.length > 0) {
      if (showSections) {
        const heading = document.createElement('div');
        heading.className = 'anymap-lc-section-title';
        heading.textContent = 'Layers';
        this.listEl.appendChild(heading);
      }
      for (const entry of dataLayers) {
        this.listEl.appendChild(this.buildItemCard(entry));
      }
    }

    if (basemaps.length > 0) {
      const heading = document.createElement('div');
      heading.className = 'anymap-lc-section-title';
      heading.textContent = 'Basemaps';
      this.listEl.appendChild(heading);
      for (const entry of basemaps) {
        this.listEl.appendChild(this.buildItemCard(entry));
      }
    }
  }

  private patchEntriesInPlace(entries: LayerControlEntry[]): void {
    for (const entry of entries) {
      const card = this.listEl.querySelector<HTMLElement>(
        `[data-layer-id="${escapeSelectorAttr(entry.id)}"]`,
      );
      if (!card) continue;

      card.classList.toggle('is-hidden', !entry.visible);

      const input = card.querySelector<HTMLInputElement>('.anymap-lc-check');
      if (input && input.checked !== entry.visible) {
        input.checked = entry.visible;
      }

      const slider = card.querySelector<HTMLInputElement>('.anymap-lc-slider');
      if (slider && entry.opacity !== undefined) {
        const pct = Math.round(clamp(entry.opacity, 0, 1) * 100);
        if (document.activeElement !== slider && Number(slider.value) !== pct) {
          slider.value = String(pct);
          slider.style.setProperty('--lc-pct', `${pct}%`);
          const valEl = card.querySelector<HTMLElement>('.anymap-lc-opacity-val');
          if (valEl) valEl.textContent = `${pct}%`;
        }
      }
    }
  }

  private entryHasOpacity(entry: LayerControlEntry): boolean {
    if (!this.options.onOpacityChange) return false;
    if (entry.hasOpacity !== undefined) return entry.hasOpacity;
    return entry.opacity !== undefined;
  }

  private entryIsRemovable(entry: LayerControlEntry): boolean {
    if (!this.options.onRemove) return false;
    if (entry.group === 'basemap' && entry.removable === undefined) return false;
    return entry.removable !== false;
  }

  private entryIsZoomable(entry: LayerControlEntry): boolean {
    if (!this.options.onZoomTo) return false;
    if (entry.group === 'basemap' && entry.zoomable === undefined) return false;
    return entry.zoomable !== false;
  }

  private entryIsReorderable(entry: LayerControlEntry): boolean {
    if (!this.options.onReorder) return false;
    if (entry.group === 'basemap') return false;
    if (this.searchQuery.trim().length > 0) return false;
    const dataCount = this.getUnsearchedEntries().filter((l) => l.group !== 'basemap').length;
    if (dataCount < 2) return false;
    return entry.reorderable !== false;
  }

  private buildItemCard(entry: LayerControlEntry): HTMLDivElement {
    const card = document.createElement('div');
    card.className = `anymap-lc-item${entry.visible ? '' : ' is-hidden'}`;
    card.setAttribute('data-layer-id', entry.id);
    card.setAttribute('data-layer-group', entry.group ?? 'layer');

    const row = document.createElement('div');
    row.className = 'anymap-lc-row';

    // Drag handle for reorderable layers
    if (this.entryIsReorderable(entry)) {
      const handle = document.createElement('span');
      handle.className = 'anymap-lc-drag';
      handle.title = 'Drag to reorder';
      handle.setAttribute('aria-label', `Reorder ${entry.label ?? entry.id}`);
      handle.appendChild(createDragHandleIcon());
      this.wireDragReorder(handle, card, entry.id);
      row.appendChild(handle);
    }

    // Visibility checkbox or basemap radio button
    const isRadio = entry.group === 'basemap' && Boolean(entry.exclusive);
    const input = document.createElement('input');
    input.type = isRadio ? 'radio' : 'checkbox';
    if (isRadio) {
      input.name = this.radioGroupName;
    }
    input.className = 'anymap-lc-check';
    input.checked = entry.visible;
    input.setAttribute('aria-label', `Toggle ${entry.label ?? entry.id}`);
    input.addEventListener('change', () => {
      if (isRadio) {
        if (input.checked) {
          for (const item of this.layers) {
            if (item.group === 'basemap' && item.exclusive) {
              item.visible = item.id === entry.id;
            }
          }
          if (this.options.onSelectBasemap) {
            this.options.onSelectBasemap(entry.id);
          } else {
            this.options.onToggle(entry.id, true);
          }
          this.renderList(false);
        }
      } else {
        entry.visible = input.checked;
        const stored = this.layers.find((l) => l.id === entry.id);
        if (stored) stored.visible = input.checked;
        card.classList.toggle('is-hidden', !input.checked);
        this.updateCounts();
        this.options.onToggle(entry.id, input.checked);
      }
    });
    row.appendChild(input);

    // Layer symbol icon
    const symbolWrap = document.createElement('span');
    symbolWrap.className = 'anymap-lc-symbol';
    const symbolKind: LayerSymbolKind =
      entry.symbol ?? (entry.group === 'basemap' ? 'basemap' : 'layer');
    symbolWrap.appendChild(createLayerSymbol(symbolKind, entry.color));
    row.appendChild(symbolWrap);

    // Label text (clicking toggles input)
    const displayName = entry.label ?? entry.id;
    const nameEl = document.createElement('span');
    nameEl.className = 'anymap-lc-name';
    nameEl.textContent = displayName;
    nameEl.title = displayName;
    nameEl.addEventListener('click', () => {
      input.click();
    });
    row.appendChild(nameEl);

    // Compact badge
    if (entry.badge) {
      const badge = document.createElement('span');
      badge.className = 'anymap-lc-badge';
      badge.textContent = entry.badge;
      row.appendChild(badge);
    }

    // Action icons (zoom-to, remove)
    const canZoom = this.entryIsZoomable(entry);
    const canRemove = this.entryIsRemovable(entry);
    if (canZoom || canRemove) {
      const actions = document.createElement('div');
      actions.className = 'anymap-lc-row-actions';

      if (canZoom) {
        const zoomBtn = document.createElement('button');
        zoomBtn.type = 'button';
        zoomBtn.className = 'anymap-lc-icon-btn anymap-lc-zoom-btn';
        zoomBtn.title = `Zoom to ${displayName}`;
        zoomBtn.setAttribute('aria-label', `Zoom to ${displayName}`);
        zoomBtn.appendChild(createZoomIcon());
        zoomBtn.addEventListener('click', (e) => {
          e.stopPropagation();
          this.options.onZoomTo?.(entry.id);
        });
        actions.appendChild(zoomBtn);
      }

      if (canRemove) {
        const removeBtn = document.createElement('button');
        removeBtn.type = 'button';
        removeBtn.className = 'anymap-lc-icon-btn anymap-lc-remove-btn';
        removeBtn.title = `Remove ${displayName}`;
        removeBtn.setAttribute('aria-label', `Remove ${displayName}`);
        removeBtn.appendChild(createTrashIcon());
        removeBtn.addEventListener('click', (e) => {
          e.stopPropagation();
          this.pendingRemoveId = this.pendingRemoveId === entry.id ? null : entry.id;
          this.renderList(true);
        });
        actions.appendChild(removeBtn);
      }

      row.appendChild(actions);
    }

    card.appendChild(row);

    // Opacity slider row
    if (this.entryHasOpacity(entry)) {
      const opacity = clamp(entry.opacity ?? 1, 0, 1);
      const pct = Math.round(opacity * 100);

      const opacityRow = document.createElement('div');
      opacityRow.className = 'anymap-lc-opacity-row';

      const slider = document.createElement('input');
      slider.type = 'range';
      slider.className = 'anymap-lc-slider';
      slider.min = '0';
      slider.max = '100';
      slider.step = '1';
      slider.value = String(pct);
      slider.style.setProperty('--lc-pct', `${pct}%`);
      slider.setAttribute('aria-label', `${displayName} opacity`);

      const valueLabel = document.createElement('span');
      valueLabel.className = 'anymap-lc-opacity-val';
      valueLabel.textContent = `${pct}%`;
      valueLabel.title = 'Double-click to type exact opacity';

      const applyPct = (nextPct: number) => {
        const clampedPct = Math.round(clamp(nextPct, 0, 100));
        slider.value = String(clampedPct);
        slider.style.setProperty('--lc-pct', `${clampedPct}%`);
        valueLabel.textContent = `${clampedPct}%`;
        const stored = this.layers.find((l) => l.id === entry.id);
        if (stored) stored.opacity = clampedPct / 100;
        this.options.onOpacityChange?.(entry.id, clampedPct / 100);
      };

      slider.addEventListener('input', () => {
        applyPct(Number(slider.value));
      });

      valueLabel.addEventListener('dblclick', (e) => {
        e.stopPropagation();
        const numInput = document.createElement('input');
        numInput.type = 'number';
        numInput.className = 'anymap-lc-opacity-edit';
        numInput.min = '0';
        numInput.max = '100';
        numInput.value = slider.value;
        numInput.setAttribute('aria-label', `${displayName} exact opacity percent`);

        let finished = false;
        const finish = (commit: boolean) => {
          if (finished) return;
          finished = true;
          if (commit) {
            const parsed = numInput.value.trim() === '' ? NaN : Number(numInput.value);
            if (Number.isFinite(parsed)) {
              applyPct(parsed);
            }
          }
          numInput.replaceWith(valueLabel);
        };

        numInput.addEventListener('keydown', (ke) => {
          if (ke.key === 'Enter') {
            ke.preventDefault();
            finish(true);
          } else if (ke.key === 'Escape') {
            ke.preventDefault();
            ke.stopPropagation();
            finish(false);
          }
        });
        numInput.addEventListener('blur', () => finish(true));

        valueLabel.replaceWith(numInput);
        numInput.focus();
        numInput.select();
      });

      opacityRow.appendChild(slider);
      opacityRow.appendChild(valueLabel);
      card.appendChild(opacityRow);
    }

    // Inline remove confirmation strip
    if (this.pendingRemoveId === entry.id) {
      const confirm = document.createElement('div');
      confirm.className = 'anymap-lc-confirm';

      const msg = document.createElement('span');
      msg.className = 'anymap-lc-confirm-text';
      msg.textContent = `Remove "${displayName}"?`;

      const btns = document.createElement('div');
      btns.className = 'anymap-lc-confirm-btns';

      const cancelBtn = document.createElement('button');
      cancelBtn.type = 'button';
      cancelBtn.className = 'anymap-lc-confirm-cancel';
      cancelBtn.textContent = 'Cancel';
      cancelBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        this.pendingRemoveId = null;
        this.renderList(true);
      });

      const okBtn = document.createElement('button');
      okBtn.type = 'button';
      okBtn.className = 'anymap-lc-confirm-ok';
      okBtn.textContent = 'Remove';
      okBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        const targetId = entry.id;
        this.pendingRemoveId = null;
        this.layers = this.layers.filter((l) => l.id !== targetId);
        this.renderList(true);
        this.options.onRemove?.(targetId);
      });

      btns.appendChild(cancelBtn);
      btns.appendChild(okBtn);
      confirm.appendChild(msg);
      confirm.appendChild(btns);
      card.appendChild(confirm);
    }

    return card;
  }

  private wireResizeHandle(handle: HTMLDivElement, side: 'left' | 'right'): void {
    handle.addEventListener('pointerdown', (startEvt) => {
      startEvt.preventDefault();
      startEvt.stopPropagation();
      const startX = startEvt.clientX;
      const startWidth = this.panelEl.getBoundingClientRect().width || this.panelWidth;
      this.panelEl.classList.add('anymap-lc-resizing');

      const onMove = (moveEvt: PointerEvent) => {
        const delta = side === 'left' ? startX - moveEvt.clientX : moveEvt.clientX - startX;
        this.panelWidth = clamp(Math.round(startWidth + delta), this.panelMinWidth, this.panelMaxWidth);
        this.panelEl.style.width = `${this.panelWidth}px`;
      };

      const cleanup = () => {
        this.panelEl.classList.remove('anymap-lc-resizing');
        window.removeEventListener('pointermove', onMove);
        window.removeEventListener('pointerup', onUp);
        window.removeEventListener('pointercancel', onUp);
        this.activeCleanups = this.activeCleanups.filter((fn) => fn !== cleanup);
      };

      const onUp = () => cleanup();
      this.activeCleanups.push(cleanup);
      window.addEventListener('pointermove', onMove);
      window.addEventListener('pointerup', onUp);
      window.addEventListener('pointercancel', onUp);
    });
  }

  private wireDragReorder(handle: HTMLElement, card: HTMLDivElement, layerId: string): void {
    handle.addEventListener('pointerdown', (startEvt) => {
      startEvt.preventDefault();
      startEvt.stopPropagation();

      card.classList.add('is-dragging');
      let targetCard: HTMLElement | null = null;
      let insertAfter = false;

      const clearIndicators = () => {
        this.listEl.querySelectorAll('.drop-before, .drop-after').forEach((el) => {
          el.classList.remove('drop-before', 'drop-after');
        });
      };

      const onMove = (moveEvt: PointerEvent) => {
        clearIndicators();
        targetCard = null;
        const cards = Array.from(
          this.listEl.querySelectorAll<HTMLElement>('.anymap-lc-item[data-layer-group="layer"]'),
        );
        for (const candidate of cards) {
          if (candidate === card) continue;
          const rect = candidate.getBoundingClientRect();
          if (moveEvt.clientY >= rect.top && moveEvt.clientY <= rect.bottom) {
            targetCard = candidate;
            insertAfter = moveEvt.clientY > rect.top + rect.height / 2;
            candidate.classList.add(insertAfter ? 'drop-after' : 'drop-before');
            break;
          }
        }
      };

      const cleanup = () => {
        card.classList.remove('is-dragging');
        clearIndicators();
        window.removeEventListener('pointermove', onMove);
        window.removeEventListener('pointerup', onUp);
        window.removeEventListener('pointercancel', onUp);
        this.activeCleanups = this.activeCleanups.filter((fn) => fn !== cleanup);
      };

      const onUp = () => {
        const dropTargetId = targetCard?.getAttribute('data-layer-id') ?? null;
        const after = insertAfter;
        cleanup();

        if (!dropTargetId || dropTargetId === layerId) return;

        const dataIds = this.layers
          .filter((l) => l.group !== 'basemap')
          .map((l) => l.id);
        const fromIdx = dataIds.indexOf(layerId);
        if (fromIdx === -1) return;
        dataIds.splice(fromIdx, 1);

        let toIdx = dataIds.indexOf(dropTargetId);
        if (toIdx === -1) return;
        if (after) toIdx += 1;
        dataIds.splice(toIdx, 0, layerId);

        // Reorder internal mirror immediately
        const byId = new Map(this.layers.map((l) => [l.id, l]));
        const basemaps = this.layers.filter((l) => l.group === 'basemap');
        this.layers = [
          ...dataIds.map((id) => byId.get(id)!).filter(Boolean),
          ...basemaps,
        ];
        this.renderList(true);
        this.options.onReorder?.(dataIds);
      };

      this.activeCleanups.push(cleanup);
      window.addEventListener('pointermove', onMove);
      window.addEventListener('pointerup', onUp);
      window.addEventListener('pointercancel', onUp);
    });
  }
}
