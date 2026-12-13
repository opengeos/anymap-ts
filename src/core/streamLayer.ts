/**
 * Real-time streaming geospatial layer buffer & WebSocket/SSE transport manager.
 *
 * Maintains a bounded ring buffer (`maxFeatures`) and optional per-entity
 * coordinate trails (`trailLength`) when `idField` is configured.
 */

import type { Feature, FeatureCollection, Point } from 'geojson';

export interface StreamLayerOptions {
  id: string;
  url?: string;
  protocol?: 'push' | 'websocket' | 'sse';
  maxFeatures?: number;
  trailLength?: number;
  idField?: string;
  onUpdate: (features: FeatureCollection, trails: FeatureCollection) => void;
  onError?: (err: unknown) => void;
}

/**
 * Normalize an incoming JSON payload into an array of GeoJSON Features.
 */
export function normalizeIncomingStreamPayload(raw: unknown): Feature[] {
  if (!raw) return [];
  if (typeof raw === 'string') {
    try {
      return normalizeIncomingStreamPayload(JSON.parse(raw));
    } catch {
      return [];
    }
  }
  if (Array.isArray(raw)) {
    const out: Feature[] = [];
    for (const item of raw) {
      out.push(...normalizeIncomingStreamPayload(item));
    }
    return out;
  }
  if (typeof raw === 'object') {
    const obj = raw as Record<string, unknown>;
    if (obj.type === 'FeatureCollection' && Array.isArray(obj.features)) {
      return normalizeIncomingStreamPayload(obj.features);
    }
    if (obj.type === 'Feature' && obj.geometry && typeof obj.geometry === 'object') {
      return [
        {
          type: 'Feature',
          id: (obj.id as string | number | undefined),
          geometry: obj.geometry as Feature['geometry'],
          properties:
            obj.properties && typeof obj.properties === 'object'
              ? { ...(obj.properties as Record<string, unknown>) }
              : {},
        },
      ];
    }
    const lng = obj.lng ?? obj.lon ?? obj.longitude;
    const lat = obj.lat ?? obj.latitude;
    if (typeof lng === 'number' && typeof lat === 'number' && Number.isFinite(lng) && Number.isFinite(lat)) {
      const props: Record<string, unknown> = {};
      for (const [k, v] of Object.entries(obj)) {
        if (!['lng', 'lon', 'longitude', 'lat', 'latitude'].includes(k)) {
          props[k] = v;
        }
      }
      return [
        {
          type: 'Feature',
          id: (obj.id as string | number | undefined),
          geometry: { type: 'Point', coordinates: [lng, lat] },
          properties: props,
        },
      ];
    }
  }
  return [];
}

/**
 * Ring-buffered streaming layer state with optional entity upsert and trails.
 */
export class StreamLayerInstance {
  public readonly id: string;
  private readonly maxFeatures: number;
  private readonly trailLength: number;
  private readonly idField?: string;
  private readonly onUpdate: (features: FeatureCollection, trails: FeatureCollection) => void;
  private readonly onError?: (err: unknown) => void;

  private ring: Feature[] = [];
  private byId = new Map<string, Feature>();
  private trails = new Map<string, [number, number][]>();
  private ws: WebSocket | null = null;
  private eventSource: EventSource | null = null;
  private pendingRafId: number | null = null;
  private disposed = false;

  constructor(options: StreamLayerOptions) {
    this.id = options.id;
    this.maxFeatures = Math.max(1, Math.floor(options.maxFeatures ?? 1000));
    this.trailLength = Math.max(0, Math.floor(options.trailLength ?? 0));
    this.idField = options.idField;
    this.onUpdate = options.onUpdate;
    this.onError = options.onError;

    if (options.url) {
      if (options.protocol === 'websocket' || options.url.startsWith('ws://') || options.url.startsWith('wss://')) {
        this.connectWebSocket(options.url);
      } else if (options.protocol === 'sse' || options.url.startsWith('http://') || options.url.startsWith('https://')) {
        this.connectSSE(options.url);
      }
    }
  }

  private connectWebSocket(url: string): void {
    if (typeof WebSocket === 'undefined') return;
    try {
      const ws = new WebSocket(url);
      ws.onmessage = (evt) => {
        if (!this.disposed) {
          this.push(evt.data);
        }
      };
      ws.onerror = (err) => {
        this.onError?.(err);
      };
      this.ws = ws;
    } catch (err) {
      this.onError?.(err);
    }
  }

  private connectSSE(url: string): void {
    if (typeof EventSource === 'undefined') return;
    try {
      const es = new EventSource(url);
      es.onmessage = (evt) => {
        if (!this.disposed) {
          this.push(evt.data);
        }
      };
      es.onerror = (err) => {
        this.onError?.(err);
      };
      this.eventSource = es;
    } catch (err) {
      this.onError?.(err);
    }
  }

  /**
   * Push one or more features (or raw JSON payload) and schedule an update.
   *
   * When `requestAnimationFrame` is available, `onUpdate` is coalesced onto the
   * next animation frame to avoid redundant source rebuilds under high-frequency
   * streams. Call {@link flush} to dispatch any pending update synchronously.
   */
  public push(payload: unknown): number {
    if (this.disposed) return 0;
    const incoming = normalizeIncomingStreamPayload(payload);
    if (incoming.length === 0) return 0;

    for (const feat of incoming) {
      if (this.idField) {
        const keyVal = feat.properties?.[this.idField] ?? feat.id;
        if (keyVal !== undefined && keyVal !== null) {
          const key = String(keyVal);
          this.byId.delete(key);
          this.byId.set(key, feat);
          if (this.byId.size > this.maxFeatures) {
            const oldest = this.byId.keys().next().value;
            if (oldest !== undefined) {
              this.byId.delete(oldest);
              this.trails.delete(oldest);
            }
          }
          if (this.trailLength > 1 && feat.geometry.type === 'Point') {
            const coords = (feat.geometry as Point).coordinates;
            if (coords.length >= 2) {
              let trail = this.trails.get(key);
              if (!trail) {
                trail = [];
                this.trails.set(key, trail);
              }
              trail.push([Number(coords[0]), Number(coords[1])]);
              if (trail.length > this.trailLength) {
                trail.splice(0, trail.length - this.trailLength);
              }
            }
          }
          continue;
        }
        // Skip keyless features when idField is configured so they do not sit
        // invisibly in the fallback ring buffer.
        continue;
      }
      this.ring.push(feat);
      if (this.ring.length > this.maxFeatures) {
        this.ring.splice(0, this.ring.length - this.maxFeatures);
      }
    }

    this.scheduleUpdate();
    return incoming.length;
  }

  private scheduleUpdate(): void {
    if (this.disposed) return;
    if (typeof requestAnimationFrame === 'function') {
      if (this.pendingRafId !== null) return;
      this.pendingRafId = requestAnimationFrame(() => {
        this.pendingRafId = null;
        if (!this.disposed) {
          this.onUpdate(this.getFeatureCollection(), this.getTrailsCollection());
        }
      });
    } else {
      this.onUpdate(this.getFeatureCollection(), this.getTrailsCollection());
    }
  }

  /** Immediately flush any queued animation-frame update callback. */
  public flush(): void {
    if (this.pendingRafId !== null && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(this.pendingRafId);
      this.pendingRafId = null;
    }
    if (!this.disposed) {
      this.onUpdate(this.getFeatureCollection(), this.getTrailsCollection());
    }
  }

  public getFeatureCollection(): FeatureCollection {
    return {
      type: 'FeatureCollection',
      features: this.idField ? Array.from(this.byId.values()) : [...this.ring],
    };
  }

  public getTrailsCollection(): FeatureCollection {
    const features: Feature[] = [];
    for (const [key, coords] of this.trails.entries()) {
      if (coords.length >= 2) {
        features.push({
          type: 'Feature',
          geometry: { type: 'LineString', coordinates: [...coords] },
          properties: { [this.idField || 'id']: key },
        });
      }
    }
    return { type: 'FeatureCollection', features };
  }

  /**
   * Clear buffered features and trails and schedule an update (or call
   * {@link flush} to notify immediately).
   */
  public clear(): void {
    this.ring = [];
    this.byId.clear();
    this.trails.clear();
    if (!this.disposed) {
      this.scheduleUpdate();
    }
  }

  public dispose(): void {
    this.disposed = true;
    if (this.pendingRafId !== null && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(this.pendingRafId);
      this.pendingRafId = null;
    }
    try {
      this.ws?.close();
    } catch {
      // Ignore close errors
    }
    try {
      this.eventSource?.close();
    } catch {
      // Ignore close errors
    }
    this.ws = null;
    this.eventSource = null;
    this.ring = [];
    this.byId.clear();
    this.trails.clear();
  }
}
