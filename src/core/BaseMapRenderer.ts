/**
 * Abstract base class for all map renderer implementations.
 * Handles anywidget model communication and state management.
 */

import type { FeatureCollection } from 'geojson';
import type { MapWidgetModel, JsCall, JsEvent } from '../types/anywidget';

/**
 * Default HTTP Referrer-Policy for raster tile requests so tile providers such
 * as OpenStreetMap receive the host origin even inside iframes served with
 * `Referrer-Policy: no-referrer` (for example Google Colab output frames).
 */
export const DEFAULT_TILE_REFERRER_POLICY: ReferrerPolicy =
  'strict-origin-when-cross-origin';

const VALID_REFERRER_POLICIES: ReadonlySet<string> = new Set([
  'no-referrer',
  'no-referrer-when-downgrade',
  'origin',
  'origin-when-cross-origin',
  'same-origin',
  'strict-origin',
  'strict-origin-when-cross-origin',
  'unsafe-url',
]);

/**
 * Resolve a caller-provided referrer policy string with fallback to
 * {@link DEFAULT_TILE_REFERRER_POLICY}. Unknown values fall back to the default
 * so `fetch()` (DeckGL) never throws a TypeError on typos.
 */
export function resolveTileReferrerPolicy(value: unknown): ReferrerPolicy {
  if (typeof value === 'string') {
    const normalized = value.trim().toLowerCase();
    if (VALID_REFERRER_POLICIES.has(normalized)) {
      return normalized as ReferrerPolicy;
    }
  }
  return DEFAULT_TILE_REFERRER_POLICY;
}
import { createIndoorControl, type IndoorControlHandle } from './indoorControl';
import { createSunControl, type SunControlHandle } from './sunControl';
import {
  createSelectionControl,
  type ScreenSelectionGeometry,
  type SelectionControlHandle,
  type SelectionMode,
} from './selectionControl';
import {
  createAttributeTableControl,
  createSqlConsoleControl,
  normalizeTableRows,
  type AttributeTableRow,
  type WorkbenchControlHandle,
} from './workbenchControl';
import {
  createZarrScrubberControl,
  type ZarrDimensionAxis,
  type ZarrScrubberHandle,
} from './zarrScrubberControl';
import {
  createStacSearchControl,
  type StacSearchControlHandle,
} from './stacSearchControl';

/**
 * Method handler function type.
 * Optionally receives binary buffers transferred alongside the comm message.
 */
export type MethodHandler = (
  args: unknown[],
  kwargs: Record<string, unknown>,
  buffers?: DataView[],
) => void | Promise<void>;

/**
 * RPC handler function type returning a JSON-serializable result to Python.
 */
export type RpcHandler = (
  args: unknown[],
  kwargs: Record<string, unknown>,
) => unknown | Promise<unknown>;

/**
 * Abstract base class for map renderers.
 */
export abstract class BaseMapRenderer<TMap> {
  protected model: MapWidgetModel;
  protected el: HTMLElement;
  protected map: TMap | null = null;
  protected mapContainer: HTMLDivElement | null = null;
  protected lastProcessedCallId: number = 0;
  protected processedCallIds: Set<number> = new Set();
  protected pendingCalls: JsCall[] = [];
  protected eventQueue: JsEvent[] = [];
  /** Monotonic counter that makes every sent event unique. */
  protected eventSeq: number = 0;
  protected isMapReady: boolean = false;
  protected methodHandlers: Map<string, MethodHandler> = new Map();
  protected rpcHandlers: Map<string, RpcHandler> = new Map();
  protected pendingCallBuffers: Map<number, DataView[]> = new Map();
  protected modelListeners: Array<() => void> = [];
  private timelineEl: HTMLDivElement | null = null;
  private timelineTimer: ReturnType<typeof setInterval> | null = null;
  protected indoorControlHandle: IndoorControlHandle | null = null;
  protected indoorTargetLayers: string[] = [];
  protected sunControlHandle: SunControlHandle | null = null;
  protected selectionControlHandle: SelectionControlHandle | null = null;
  protected attributeTableHandle: WorkbenchControlHandle | null = null;
  protected sqlConsoleHandle: WorkbenchControlHandle | null = null;
  protected zarrScrubberHandle: ZarrScrubberHandle | null = null;
  protected stacSearchHandle: StacSearchControlHandle | null = null;
  protected pendingRpcsByPosition: Map<number, Array<() => void>> = new Map();
  protected replayRequested: boolean = false;
  /** Tail of the serialized async handler chain, or null when idle. */
  private callChain: Promise<void> | null = null;
  /** Set when model listeners are torn down during destroy() to skip queued calls. */
  private callQueueClosed: boolean = false;
  /** Warn if a queued async handler remains pending longer than this duration. */
  protected asyncCallWarnMs: number = 30_000;

  constructor(model: MapWidgetModel, el: HTMLElement) {
    this.model = model;
    this.el = el;
    this.registerRpc('rpcGetCanvasDataUrl', (_args, kwargs) => {
      const mimeType = (kwargs.mimeType as string) || 'image/png';
      const canvas = this.el.querySelector('canvas');
      if (!canvas) {
        return '';
      }
      try {
        return canvas.toDataURL(mimeType);
      } catch {
        return '';
      }
    });
    this.registerMethod('addUnifiedTimeControl', this.handleAddUnifiedTimeControl.bind(this));
    this.registerMethod('removeUnifiedTimeControl', this.handleRemoveUnifiedTimeControl.bind(this));
    this.registerMethod('setTimeControlStep', this.handleSetTimeControlStep.bind(this));
    this.registerMethod('addIndoorControl', this.handleAddIndoorControl.bind(this));
    this.registerMethod('removeIndoorControl', this.handleRemoveIndoorControl.bind(this));
    this.registerMethod('addSunControl', this.handleAddSunControl.bind(this));
    this.registerMethod('removeSunControl', this.handleRemoveSunControl.bind(this));
    this.registerMethod('setSunPosition', this.handleSetSunPosition.bind(this));
    this.registerMethod('addSelectionControl', this.handleAddSelectionControl.bind(this));
    this.registerMethod('removeSelectionControl', this.handleRemoveSelectionControl.bind(this));
    this.registerMethod('addAttributeTable', this.handleAddAttributeTable.bind(this));
    this.registerMethod('removeAttributeTable', this.handleRemoveAttributeTable.bind(this));
    this.registerMethod('addSqlConsole', this.handleAddSqlConsole.bind(this));
    this.registerMethod('removeSqlConsole', this.handleRemoveSqlConsole.bind(this));
    this.registerMethod('addZarrScrubber', this.handleAddZarrScrubber.bind(this));
    this.registerMethod('removeZarrScrubber', this.handleRemoveZarrScrubber.bind(this));
    this.registerMethod('addStacSearch', this.handleAddStacSearch.bind(this));
    this.registerMethod('removeStacSearch', this.handleRemoveStacSearch.bind(this));
    this.registerMethod('setSelectedFeatures', (_args, kwargs) => {
      // Selection state is synchronized via the selected_features trait;
      // emit a local event without writing back into the model on replay.
      const features = Array.isArray(kwargs.features)
        ? (kwargs.features as Array<Record<string, unknown>>)
        : [];
      this.onSelectedFeaturesChanged(features);
    });
    if (typeof window !== 'undefined') {
      const win = window as unknown as {
        __anymapRenderers?: Array<BaseMapRenderer<unknown>>;
      };
      if (!Array.isArray(win.__anymapRenderers)) {
        win.__anymapRenderers = [];
      }
      win.__anymapRenderers.push(this as unknown as BaseMapRenderer<unknown>);
    }
  }

  /**
   * Public helper allowing embedded bridges (such as StoryMap HTML exports) to
   * invoke registered renderer methods safely even before the map is ready.
   */
  public invokeMethod(
    method: string,
    args: unknown[] = [],
    kwargs: Record<string, unknown> = {},
  ): void {
    if (this.callQueueClosed) return;
    if (this.isMapReady) {
      this.executeMethod(method, args, kwargs);
    } else {
      this.pendingCalls.push({ id: -1, method, args, kwargs });
    }
  }

  /**
   * Initialize the map renderer.
   */
  abstract initialize(): Promise<void>;

  /**
   * Destroy the map renderer and clean up resources.
   */
  abstract destroy(): void;

  /**
   * Create the map instance.
   */
  protected abstract createMap(): TMap;

  /**
   * Handle changes to the center trait.
   */
  protected abstract onCenterChange(): void;

  /**
   * Handle changes to the zoom trait.
   */
  protected abstract onZoomChange(): void;

  /**
   * Handle changes to the style trait.
   */
  protected abstract onStyleChange(): void;

  /**
   * Create the map container element.
   */
  protected createMapContainer(): HTMLDivElement {
    const width = this.model.get('width') || '100%';
    const height = this.model.get('height') || '400px';

    // Ensure parent element takes full width
    this.el.style.width = '100%';
    this.el.style.display = 'block';

    // If height is percentage-based, parent must also have explicit height
    if (height.endsWith('%')) {
      this.el.style.height = '100%';
    }

    const container = document.createElement('div');
    container.style.width = width;
    container.style.height = height;
    container.style.position = 'relative';
    container.style.minWidth = '200px';
    this.el.appendChild(container);
    this.mapContainer = container;
    return container;
  }

  /**
   * Set up model trait listeners and custom-message transport.
   */
  protected setupModelListeners(): void {
    const onJsCallsChange = () => this.processJsCalls();
    const onCustomMessage = (msg: unknown, buffers?: DataView[]) =>
      this.handleCustomMessage(msg, buffers);
    const onCenterChange = () => this.onCenterChange();
    const onZoomChange = () => this.onZoomChange();
    const onStyleChange = () => this.onStyleChange();

    this.model.on('change:_js_calls', onJsCallsChange);
    this.callQueueClosed = false;
    this.model.on('msg:custom', onCustomMessage);
    this.model.on('change:center', onCenterChange);
    this.model.on('change:zoom', onZoomChange);
    this.model.on('change:style', onStyleChange);

    this.modelListeners.push(
      () => this.model.off('change:_js_calls', onJsCallsChange),
      () => this.model.off('msg:custom', onCustomMessage),
      () => this.model.off('change:center', onCenterChange),
      () => this.model.off('change:zoom', onZoomChange),
      () => this.model.off('change:style', onStyleChange)
    );

    this.requestReplay();
  }

  /**
   * Request missed JS calls from Python when a view mounts.
   */
  protected requestReplay(): void {
    if (this.replayRequested) return;
    if (typeof this.model.send === 'function') {
      this.replayRequested = true;
      try {
        this.model.send({
          type: 'request_replay',
          after_id: this.lastProcessedCallId,
        });
      } catch {
        // Mock or offline models may not support send()
      }
    }
  }

  /**
   * Handle custom messages sent from Python via ``self.send(...)``.
   */
  protected handleCustomMessage(msg: unknown, buffers?: DataView[]): void {
    if (!msg || typeof msg !== 'object') return;
    const payload = msg as {
      type?: string;
      call?: JsCall;
      calls?: JsCall[];
      request_id?: string;
      method?: string;
      args?: unknown[];
      kwargs?: Record<string, unknown>;
    };
    if (payload.type === 'js_call' && payload.call) {
      this.enqueueOrExecuteCall(payload.call, buffers);
    } else if (payload.type === 'js_calls_replay' && Array.isArray(payload.calls)) {
      for (const call of payload.calls) {
        this.enqueueOrExecuteCall(call);
      }
    } else if (payload.type === 'js_rpc' && payload.request_id && payload.method) {
      this.handleRpcRequest(
        payload.request_id,
        payload.method,
        payload.args || [],
        payload.kwargs || {},
      );
    }
  }

  /**
   * Register a request/response RPC handler callable via ``_call_js_rpc_async``.
   */
  protected registerRpc(name: string, handler: RpcHandler): void {
    this.rpcHandlers.set(name, handler);
  }

  /**
   * Execute an RPC call and send the correlated response back to Python.
   */
  protected handleRpcRequest(
    requestId: string,
    method: string,
    args: unknown[],
    kwargs: Record<string, unknown>,
  ): void {
    const respond = (result: unknown, error?: string) => {
      const hasError = error !== undefined;
      if (typeof this.model.send === 'function') {
        try {
          this.model.send({
            type: 'js_rpc_response',
            request_id: requestId,
            result: hasError ? null : result,
            error: hasError ? (error || 'RPC failed') : null,
          });
        } catch {
          // Offline / mock models may not support send()
        }
      }
    };

    if (this.callQueueClosed) {
      respond(null, 'Map renderer has been destroyed');
      return;
    }

    const handler = this.rpcHandlers.get(method);
    if (!handler) {
      respond(null, `Unknown RPC method: ${method}`);
      return;
    }

    const runHandler = () => {
      if (this.callQueueClosed) {
        respond(null, 'Map renderer has been destroyed');
        return;
      }
      const prev = this.callChain;
      const rpcPromise: Promise<void> = Promise.resolve(prev)
        .catch(() => undefined)
        .then(() => {
          if (this.callQueueClosed) {
            throw new Error('Map renderer has been destroyed');
          }
          return handler(args, kwargs);
        })
        .then((res) => respond(res))
        .catch((err) => respond(null, err instanceof Error ? err.message : String(err)))
        .finally(() => {
          if (this.callChain === rpcPromise) {
            this.callChain = null;
          }
        });
      this.callChain = rpcPromise;
    };

    if (!this.isMapReady) {
      const pos = this.pendingCalls.length;
      const bucket = this.pendingRpcsByPosition.get(pos) || [];
      bucket.push(runHandler);
      this.pendingRpcsByPosition.set(pos, bucket);
    } else {
      runHandler();
    }
  }

  /**
   * Optional hook for subclasses to react when Python updates selected features.
   */
  protected onSelectedFeaturesChanged(_features: Array<Record<string, unknown>>): void {
    // Subclasses may highlight selected features on the map.
  }

  /**
   * Update reactive brushing/cross-filtering traits on the widget model.
   */
  protected setHoveredFeature(feature: Record<string, unknown> | null): void {
    this.model.set('hovered_feature', feature || {});
    this.model.save_changes();
  }

  protected setSelectedFeatures(features: Array<Record<string, unknown>>): void {
    this.model.set('selected_features', features);
    this.model.save_changes();
  }

  protected updateViewportBounds(bounds: number[]): void {
    this.model.set('viewport_bounds', bounds);
    this.model.set('current_bounds', bounds);
    this.model.save_changes();
  }

  /**
   * Execute or queue a single JS call in O(1), deduplicating by call id.
   */
  protected enqueueOrExecuteCall(call: JsCall, buffers?: DataView[]): void {
    if (!call || typeof call.id !== 'number') return;
    if (this.processedCallIds.has(call.id)) return;
    this.processedCallIds.add(call.id);
    if (call.id > this.lastProcessedCallId) {
      this.lastProcessedCallId = call.id;
    }
    if (this.isMapReady) {
      this.executeMethod(call.method, call.args, call.kwargs, buffers);
    } else {
      if (buffers && buffers.length > 0) {
        this.pendingCallBuffers.set(call.id, buffers);
      }
      this.pendingCalls.push(call);
    }
  }

  /**
   * Unified spatiotemporal playback control rendered as an accessible overlay.
   */
  protected handleAddUnifiedTimeControl(
    _args: unknown[],
    kwargs: Record<string, unknown>,
  ): void {
    if (!this.mapContainer) return;
    this.handleRemoveUnifiedTimeControl([], {});

    const steps = (kwargs.steps as unknown[]) || [];
    const labels = (kwargs.labels as string[]) || steps.map((s) => String(s));
    const intervalMs = Math.max(50, Number(kwargs.intervalMs ?? 500));
    const loop = kwargs.loop !== false;
    const position = String(kwargs.position || 'bottom-left');
    if (steps.length === 0) return;

    const div = document.createElement('div');
    div.className = 'anymap-unified-timeline';
    div.style.cssText =
      'position:absolute;z-index:1000;background:rgba(15,23,42,0.9);color:#f8fafc;' +
      'padding:8px 12px;border-radius:8px;display:flex;align-items:center;gap:8px;' +
      'font-size:12px;font-family:system-ui,sans-serif;box-shadow:0 2px 10px rgba(0,0,0,0.35);';
    if (position.includes('top')) div.style.top = '12px';
    else div.style.bottom = '16px';
    if (position.includes('right')) div.style.right = '12px';
    else div.style.left = '12px';

    const playBtn = document.createElement('button');
    playBtn.type = 'button';
    playBtn.textContent = 'Play';
    playBtn.style.cssText =
      'background:#2563eb;color:#fff;border:0;border-radius:4px;padding:4px 8px;cursor:pointer;font-size:12px;';

    const slider = document.createElement('input');
    slider.type = 'range';
    slider.min = '0';
    slider.max = String(Math.max(0, steps.length - 1));
    slider.value = '0';
    slider.setAttribute('aria-label', 'Timeline step');
    slider.style.cssText = 'width:180px;cursor:pointer;';

    const labelEl = document.createElement('span');
    labelEl.className = 'anymap-timeline-label';
    labelEl.textContent = labels[0] || '';
    labelEl.style.cssText = 'min-width:64px;text-align:right;font-variant-numeric:tabular-nums;';

    const emitStep = (idx: number) => {
      slider.value = String(idx);
      labelEl.textContent = labels[idx] || String(steps[idx] ?? '');
      this.sendEvent('time_control_change', {
        index: idx,
        value: steps[idx],
        label: labels[idx],
      });
    };

    slider.addEventListener('input', () => {
      emitStep(Number(slider.value));
    });

    playBtn.addEventListener('click', () => {
      if (this.timelineTimer !== null) {
        clearInterval(this.timelineTimer);
        this.timelineTimer = null;
        playBtn.textContent = 'Play';
      } else {
        playBtn.textContent = 'Pause';
        this.timelineTimer = setInterval(() => {
          const cur = Number(slider.value);
          const next = cur + 1;
          if (next >= steps.length) {
            if (loop) {
              emitStep(0);
            } else if (this.timelineTimer !== null) {
              clearInterval(this.timelineTimer);
              this.timelineTimer = null;
              playBtn.textContent = 'Play';
            }
          } else {
            emitStep(next);
          }
        }, intervalMs);
      }
    });

    div.appendChild(playBtn);
    div.appendChild(slider);
    div.appendChild(labelEl);
    this.mapContainer.appendChild(div);
    this.timelineEl = div;
  }

  protected handleSetTimeControlStep(
    _args: unknown[],
    kwargs: Record<string, unknown>,
  ): void {
    if (!this.timelineEl) return;
    const slider = this.timelineEl.querySelector('input[type="range"]') as HTMLInputElement | null;
    const labelEl = this.timelineEl.querySelector('.anymap-timeline-label') as HTMLSpanElement | null;
    if (slider && typeof kwargs.index === 'number') {
      slider.value = String(kwargs.index);
    }
    if (labelEl && kwargs.label !== undefined) {
      labelEl.textContent = String(kwargs.label);
    }
  }

  protected handleRemoveUnifiedTimeControl(
    _args: unknown[],
    _kwargs: Record<string, unknown>,
  ): void {
    if (this.timelineTimer !== null) {
      clearInterval(this.timelineTimer);
      this.timelineTimer = null;
    }
    if (this.timelineEl) {
      this.timelineEl.remove();
      this.timelineEl = null;
    }
  }

  /** Optional subclass hook: filter indoor layers to the chosen floor level. */
  protected onIndoorFloorChange(
    _floor: string | number,
    _targetLayers: string[],
    _floorProperty: string,
  ): void {}

  /** Optional subclass hook: restore layer filters when indoor control is removed. */
  protected onIndoorFloorReset(_targetLayers: string[]): void {}

  /** Optional subclass hook: update 3D lighting from solar azimuth & altitude. */
  protected onSunPositionChange(_azimuth: number, _altitude: number): void {}

  /** Optional subclass hook: select features inside drawn box/lasso geometry. */
  protected onSpatialSelection(
    _selection: ScreenSelectionGeometry,
    _targetLayers?: string[],
  ): void {}

  protected handleAddIndoorControl(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.mapContainer) return;
    this.handleRemoveIndoorControl([], {});
    const floors = Array.isArray(kwargs.floors)
      ? (kwargs.floors as Array<string | number>)
      : [1, 2, 3];
    const targetLayers = Array.isArray(kwargs.targetLayers)
      ? (kwargs.targetLayers as string[])
      : [];
    const floorProperty = String(kwargs.floorProperty || 'level');
    this.indoorTargetLayers = [...targetLayers];
    this.indoorControlHandle = createIndoorControl({
      floors,
      activeFloor: kwargs.activeFloor as string | number | undefined,
      title: (kwargs.title as string) || 'Floor',
      position: kwargs.position as 'top-left' | 'top-right' | 'bottom-left' | 'bottom-right' | undefined,
      onFloorChange: (floor) => {
        this.onIndoorFloorChange(floor, targetLayers, floorProperty);
        this.sendEvent('indoor_floor_change', { floor, targetLayers, floorProperty });
      },
    });
    this.mapContainer.appendChild(this.indoorControlHandle.element);
    this.onIndoorFloorChange(this.indoorControlHandle.getActiveFloor(), targetLayers, floorProperty);
  }

  protected handleRemoveIndoorControl(_args: unknown[], _kwargs: Record<string, unknown>): void {
    if (this.indoorTargetLayers.length > 0) {
      this.onIndoorFloorReset(this.indoorTargetLayers);
      this.indoorTargetLayers = [];
    }
    this.indoorControlHandle?.destroy();
    this.indoorControlHandle = null;
  }

  protected handleAddSunControl(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.mapContainer) return;
    this.handleRemoveSunControl([], {});
    this.sunControlHandle = createSunControl({
      lat: typeof kwargs.lat === 'number' ? kwargs.lat : undefined,
      lng: typeof kwargs.lng === 'number' ? kwargs.lng : undefined,
      initialHour: typeof kwargs.initialHour === 'number' ? kwargs.initialHour : 14.0,
      dayOfYear: typeof kwargs.dayOfYear === 'number' ? kwargs.dayOfYear : 172,
      position: kwargs.position as 'top-left' | 'top-right' | 'bottom-left' | 'bottom-right' | undefined,
      onSunChange: (sun) => {
        this.onSunPositionChange(sun.azimuth, sun.altitude);
        this.sendEvent('sun_change', sun);
      },
    });
    this.mapContainer.appendChild(this.sunControlHandle.element);
  }

  protected handleRemoveSunControl(_args: unknown[], _kwargs: Record<string, unknown>): void {
    this.sunControlHandle?.destroy();
    this.sunControlHandle = null;
  }

  protected handleSetSunPosition(_args: unknown[], kwargs: Record<string, unknown>): void {
    const azimuth = typeof kwargs.azimuth === 'number' ? kwargs.azimuth : 180;
    const altitude = typeof kwargs.altitude === 'number' ? kwargs.altitude : 45;
    this.onSunPositionChange(azimuth, altitude);
  }

  protected handleAddSelectionControl(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.mapContainer) return;
    this.handleRemoveSelectionControl([], {});
    const targetLayers = Array.isArray(kwargs.targetLayers)
      ? (kwargs.targetLayers as string[])
      : undefined;
    this.selectionControlHandle = createSelectionControl({
      container: this.mapContainer,
      initialMode: (kwargs.mode as SelectionMode) || 'none',
      position: kwargs.position as 'top-left' | 'top-right' | 'bottom-left' | 'bottom-right' | undefined,
      onSelect: (sel) => {
        this.onSpatialSelection(sel, targetLayers);
        this.sendEvent('spatial_selection', { mode: sel.mode, bbox: sel.bbox });
      },
      onClear: () => {
        this.setSelectedFeatures([]);
        this.sendEvent('spatial_selection_clear', {});
      },
    });
    this.mapContainer.appendChild(this.selectionControlHandle.element);
  }

  protected handleRemoveSelectionControl(_args: unknown[], _kwargs: Record<string, unknown>): void {
    this.selectionControlHandle?.destroy();
    this.selectionControlHandle = null;
  }

  /** Optional subclass hook: zoom map to a clicked Attribute Table row. */
  protected onWorkbenchZoomTo(_row: AttributeTableRow): void {
    // Subclasses may flyTo / fitBounds on row click.
  }

  /** Optional subclass hook: execute a DuckDB spatial SQL query from SQL Console. */
  protected async executeWorkbenchSql(_sql: string): Promise<FeatureCollection> {
    throw new Error('Browser DuckDB SQL execution is currently implemented only for the MapLibre backend.');
  }

  /** Optional subclass hook: add a GeoJSON FeatureCollection returned by SQL or STAC. */
  protected onWorkbenchResultLayer(_layerId: string, _fc: FeatureCollection): void {
    // Subclasses may render the returned FeatureCollection on the map.
  }

  /** Optional subclass hook: update Zarr selector when scrubber slider moves. */
  protected onZarrScrubberChange(
    _layerId: string,
    _selector: Record<string, string | number>,
  ): void {
    // Subclasses may update Zarr layer selector.
  }

  /** Optional subclass hook: return current viewport bbox [w, s, e, n] for STAC search. */
  protected getWorkbenchViewportBbox(): [number, number, number, number] | null {
    const b = this.model.get('current_bounds');
    if (Array.isArray(b) && b.length === 4) {
      return [Number(b[0]), Number(b[1]), Number(b[2]), Number(b[3])];
    }
    return null;
  }

  protected handleAddAttributeTable(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.mapContainer) return;
    this.handleRemoveAttributeTable([], {});
    const rows = normalizeTableRows(kwargs.data);
    this.attributeTableHandle = createAttributeTableControl({
      title: (kwargs.title as string) || (kwargs.name as string) || 'Attribute Table',
      rows,
      columns: Array.isArray(kwargs.columns) ? (kwargs.columns as string[]) : undefined,
      collapsed: Boolean(kwargs.collapsed),
      maxVisibleRows: typeof kwargs.maxVisibleRows === 'number' ? kwargs.maxVisibleRows : 200,
      onRowClick: (row) => {
        this.onWorkbenchZoomTo(row);
        this.setSelectedFeatures([{ id: row._index, properties: row.values }]);
        this.sendEvent('attribute_row_click', { index: row._index, properties: row.values });
      },
    });
    this.mapContainer.appendChild(this.attributeTableHandle.element);
  }

  protected handleRemoveAttributeTable(_args: unknown[], _kwargs: Record<string, unknown>): void {
    this.attributeTableHandle?.destroy();
    this.attributeTableHandle = null;
  }

  protected handleAddSqlConsole(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.mapContainer) return;
    this.handleRemoveSqlConsole([], {});
    const targetId = (kwargs.layerId as string) || 'sql-console-result';
    this.sqlConsoleHandle = createSqlConsoleControl({
      title: (kwargs.title as string) || 'DuckDB Spatial SQL',
      defaultSql: kwargs.defaultSql as string | undefined,
      presets: Array.isArray(kwargs.presets)
        ? (kwargs.presets as Array<{ label: string; sql: string }>)
        : undefined,
      collapsed: Boolean(kwargs.collapsed),
      onExecute: (sql) => this.executeWorkbenchSql(sql),
      onResultLayer: (fc, sql) => {
        this.onWorkbenchResultLayer(targetId, fc);
        this.sendEvent('sql_result', { layerId: targetId, sql, count: fc.features.length });
      },
    });
    this.mapContainer.appendChild(this.sqlConsoleHandle.element);
  }

  protected handleRemoveSqlConsole(_args: unknown[], _kwargs: Record<string, unknown>): void {
    this.sqlConsoleHandle?.destroy();
    this.sqlConsoleHandle = null;
  }

  protected handleAddZarrScrubber(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.mapContainer) return;
    this.handleRemoveZarrScrubber([], {});
    const layerId = String(kwargs.layerId || 'zarr-layer');
    const dimensions = Array.isArray(kwargs.dimensions)
      ? (kwargs.dimensions as ZarrDimensionAxis[])
      : [];
    if (dimensions.length === 0) return;
    this.zarrScrubberHandle = createZarrScrubberControl({
      layerId,
      dimensions,
      title: kwargs.title as string | undefined,
      position: kwargs.position as 'top-left' | 'top-right' | 'bottom-left' | 'bottom-right' | undefined,
      onSelectorChange: (selector) => {
        this.onZarrScrubberChange(layerId, selector);
        this.sendEvent('zarr_selector_change', { layerId, selector });
      },
    });
    this.mapContainer.appendChild(this.zarrScrubberHandle.element);
  }

  protected handleRemoveZarrScrubber(_args: unknown[], _kwargs: Record<string, unknown>): void {
    this.zarrScrubberHandle?.destroy();
    this.zarrScrubberHandle = null;
  }

  protected handleAddStacSearch(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.mapContainer) return;
    this.handleRemoveStacSearch([], {});
    const targetId = (kwargs.layerId as string) || 'stac-search-results';
    this.stacSearchHandle = createStacSearchControl({
      catalogUrl: kwargs.catalogUrl as string | undefined,
      collections: Array.isArray(kwargs.collections) ? (kwargs.collections as string[]) : undefined,
      datetime: kwargs.datetime as string | undefined,
      limit: typeof kwargs.limit === 'number' ? kwargs.limit : 15,
      position: kwargs.position as 'top-left' | 'top-right' | 'bottom-left' | 'bottom-right' | undefined,
      getCurrentBbox: () => this.getWorkbenchViewportBbox(),
      onResults: (fc) => {
        this.onWorkbenchResultLayer(targetId, fc);
        this.sendEvent('stac_results', { layerId: targetId, count: fc.features.length });
      },
      onItemSelect: (feat) => {
        this.sendEvent('stac_item_select', { id: feat.id, properties: feat.properties });
      },
    });
    this.mapContainer.appendChild(this.stacSearchHandle.element);
  }

  protected handleRemoveStacSearch(_args: unknown[], _kwargs: Record<string, unknown>): void {
    this.stacSearchHandle?.destroy();
    this.stacSearchHandle = null;
  }

  /**
   * Remove model trait listeners and close the async call queue so queued,
   * unstarted calls do not run after destruction.
   */
  protected removeModelListeners(): void {
    this.handleRemoveUnifiedTimeControl([], {});
    this.handleRemoveIndoorControl([], {});
    this.handleRemoveSunControl([], {});
    this.handleRemoveSelectionControl([], {});
    this.handleRemoveAttributeTable([], {});
    this.handleRemoveSqlConsole([], {});
    this.handleRemoveZarrScrubber([], {});
    this.handleRemoveStacSearch([], {});
    this.callQueueClosed = true;
    this.pendingCalls = [];
    this.pendingCallBuffers.clear();
    if (this.pendingRpcsByPosition.size > 0) {
      const queuedBuckets = Array.from(this.pendingRpcsByPosition.values());
      this.pendingRpcsByPosition.clear();
      for (const bucket of queuedBuckets) {
        for (const run of bucket) {
          run();
        }
      }
    }
    this.modelListeners.forEach(unsubscribe => unsubscribe());
    this.modelListeners = [];
    if (typeof window !== 'undefined') {
      const win = window as unknown as {
        __anymapRenderers?: Array<BaseMapRenderer<unknown>>;
      };
      if (Array.isArray(win.__anymapRenderers)) {
        const idx = win.__anymapRenderers.indexOf(this as unknown as BaseMapRenderer<unknown>);
        if (idx >= 0) {
          win.__anymapRenderers.splice(idx, 1);
        }
      }
    }
  }

  /**
   * Register a method handler.
   */
  protected registerMethod(name: string, handler: MethodHandler): void {
    this.methodHandlers.set(name, handler);
  }

  /**
   * Execute a method by name.
   *
   * Synchronous handlers run immediately when no async call is in flight.
   * When a handler returns a Promise (for example while dynamically importing
   * an optional plugin chunk), subsequent calls are chained onto it in strict
   * FIFO order so mutations never race ahead of a pending creation call.
   * Queued async handlers must always settle; long-running or cancellable
   * network I/O should opt out via ``runDetached()``.
   */
  protected executeMethod(
    method: string,
    args: unknown[],
    kwargs: Record<string, unknown>,
    buffers?: DataView[],
  ): void {
    if (this.callQueueClosed) {
      return;
    }
    const handler = this.methodHandlers.get(method);
    if (!handler) {
      console.warn(`Unknown method: ${method}`);
      return;
    }

    const invoke = (): void | Promise<void> => {
      try {
        return buffers && buffers.length > 0
          ? handler(args, kwargs, buffers)
          : handler(args, kwargs);
      } catch (error) {
        console.error(`Error executing method ${method}:`, error);
        return undefined;
      }
    };

    if (this.callChain === null) {
      const result = invoke();
      if (result && typeof (result as Promise<void>).then === 'function') {
        const chain: Promise<void> = this.monitorSlowCall(Promise.resolve(result), method)
          .catch((error) => {
            console.error(`Error executing method ${method}:`, error);
          })
          .finally(() => {
            if (this.callChain === chain) {
              this.callChain = null;
            }
          });
        this.callChain = chain;
      }
      return;
    }

    const chain: Promise<void> = this.callChain
      .then(() => {
        if (this.callQueueClosed) {
          return undefined;
        }
        const result = invoke();
        if (result && typeof (result as Promise<void>).then === 'function') {
          return this.monitorSlowCall(Promise.resolve(result), method);
        }
        return undefined;
      })
      .catch((error) => {
        console.error(`Error executing method ${method}:`, error);
      })
      .finally(() => {
        if (this.callChain === chain) {
          this.callChain = null;
        }
      });
    this.callChain = chain;
  }

  /**
   * Log a warning if a queued async method handler stays pending longer than
   * ``asyncCallWarnMs`` while preserving strict FIFO ordering until settlement.
   */
  private monitorSlowCall(promise: Promise<void>, method: string): Promise<void> {
    if (this.asyncCallWarnMs <= 0) {
      return promise;
    }
    const timer = setTimeout(() => {
      console.warn(`Method ${method} is still pending after ${this.asyncCallWarnMs}ms`);
    }, this.asyncCallWarnMs);
    return promise.finally(() => {
      clearTimeout(timer);
    });
  }

  /**
   * Run a long-running async handler (such as a remote data download) without
   * blocking subsequent calls in the serialized method queue, while still
   * catching and logging any rejection.
   */
  protected runDetached(method: string, promise: Promise<void>): void {
    promise.catch((error) => {
      console.error(`Error executing method ${method}:`, error);
    });
  }

  /**
   * Helper for subclasses and unit tests to wait until all queued async
   * method handlers have settled.
   */
  protected async flushCallQueue(): Promise<void> {
    while (this.callChain !== null) {
      await this.callChain;
    }
  }

  /**
   * Process queued JavaScript calls from the ``_js_calls`` trait (used by
   * standalone HTML exports and unit tests).
   */
  protected processJsCalls(): void {
    const calls = this.model.get('_js_calls') || [];
    for (let i = 0; i < calls.length; i++) {
      const call = calls[i];
      if (call && call.id > this.lastProcessedCallId && !this.processedCallIds.has(call.id)) {
        this.enqueueOrExecuteCall(call);
      }
    }
  }

  /**
   * Process pending calls after map is ready.
   */
  protected processPendingCalls(): void {
    const calls = this.pendingCalls;
    const rpcMap = this.pendingRpcsByPosition;
    this.pendingCalls = [];
    this.pendingRpcsByPosition = new Map();

    for (let i = 0; i < calls.length; i++) {
      const rpcsBefore = rpcMap.get(i);
      if (rpcsBefore) {
        for (const run of rpcsBefore) {
          run();
        }
      }
      const call = calls[i];
      const buffers = this.pendingCallBuffers.get(call.id);
      if (buffers) {
        this.pendingCallBuffers.delete(call.id);
      }
      this.executeMethod(call.method, call.args, call.kwargs, buffers);
    }
    const trailingRpcs = rpcMap.get(calls.length);
    if (trailingRpcs) {
      for (const run of trailingRpcs) {
        run();
      }
    }
    this.pendingCallBuffers.clear();
  }

  /**
   * Send an event to Python.
   *
   * Python runs its handlers for every event in each `_js_events` update, so
   * only events that have not been sent yet are synced and the queue is
   * cleared afterwards; resending earlier events would fire their handlers
   * again. Each event carries a sequence number so two otherwise identical
   * events in the same millisecond still produce a changed trait value.
   */
  protected sendEvent(type: string, data: unknown): void {
    const event: JsEvent = {
      type,
      data,
      timestamp: Date.now(),
      seq: ++this.eventSeq,
    };
    this.eventQueue.push(event);
    const pending = this.eventQueue;
    this.eventQueue = [];
    this.model.set('_js_events', pending);
    this.model.save_changes();
  }

  /**
   * Restore persisted state (layers, sources) from model traits when no JS
   * calls are queued to create them. Only native layers whose source is
   * present in ``_sources`` are added, avoiding errors on layers whose source
   * is created by replayed calls (e.g. addGeoJSON / addBasemap).
   */
  protected restoreState(): void {
    // Restore sources first
    const sources = this.model.get('_sources') || {};
    const sourceIds = new Set(Object.keys(sources));
    for (const [sourceId, sourceConfig] of Object.entries(sources)) {
      this.executeMethod('addSource', [sourceId], sourceConfig as unknown as Record<string, unknown>);
    }

    // Then restore native layers whose source is available, ensuring basemaps sit below vector layers.
    const NATIVE_LAYER_TYPES = new Set([
      'fill', 'line', 'symbol', 'circle', 'heatmap',
      'fill-extrusion', 'raster', 'hillshade', 'color-relief', 'background',
    ]);
    const layers = this.model.get('_layers') || {};
    const entries = Object.entries(layers).filter(([, cfg]) => {
      if (!cfg || !NATIVE_LAYER_TYPES.has(cfg.type)) return false;
      if (cfg.type === 'background') return true;
      if (cfg.source && typeof cfg.source === 'string') {
        return sourceIds.has(cfg.source);
      }
      return false;
    });
    const basemapEntries = entries.filter(([id, cfg]) => {
      return id.startsWith('basemap-') || cfg.type === 'raster';
    });
    const otherEntries = entries.filter(([id, cfg]) => {
      return !(id.startsWith('basemap-') || cfg.type === 'raster');
    });
    const orderedEntries = [...basemapEntries, ...otherEntries];
    for (const [_layerId, layerConfig] of orderedEntries) {
      this.executeMethod('addLayer', [], layerConfig as unknown as Record<string, unknown>);
    }
  }

  /**
   * Get the map instance.
   */
  getMap(): TMap | null {
    return this.map;
  }

  /**
   * Check if map is ready.
   */
  getIsMapReady(): boolean {
    return this.isMapReady;
  }

  /**
   * Get the model.
   */
  getModel(): MapWidgetModel {
    return this.model;
  }
}
