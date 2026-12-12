/**
 * Abstract base class for all map renderer implementations.
 * Handles anywidget model communication and state management.
 */

import type { MapWidgetModel, JsCall, JsEvent } from '../types/anywidget';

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
      if (typeof this.model.send === 'function') {
        try {
          this.model.send({
            type: 'js_rpc_response',
            request_id: requestId,
            result: error ? null : result,
            error: error || null,
          });
        } catch {
          // Offline / mock models may not support send()
        }
      }
    };

    const handler = this.rpcHandlers.get(method);
    if (!handler) {
      respond(null, `Unknown RPC method: ${method}`);
      return;
    }

    Promise.resolve()
      .then(() => handler(args, kwargs))
      .then((res) => respond(res))
      .catch((err) => respond(null, err instanceof Error ? err.message : String(err)));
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
   * Remove model trait listeners and close the async call queue so queued,
   * unstarted calls do not run after destruction.
   */
  protected removeModelListeners(): void {
    this.callQueueClosed = true;
    this.modelListeners.forEach(unsubscribe => unsubscribe());
    this.modelListeners = [];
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
    for (const call of this.pendingCalls) {
      const buffers = this.pendingCallBuffers.get(call.id);
      if (buffers) {
        this.pendingCallBuffers.delete(call.id);
      }
      this.executeMethod(call.method, call.args, call.kwargs, buffers);
    }
    this.pendingCalls = [];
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
