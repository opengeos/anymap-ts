/**
 * Local in-memory state manager for tracking layers, sources, and controls.
 *
 * Python owns the synced ``_layers``, ``_sources``, and ``_controls`` traits.
 * Keeping StateManager local to the frontend renderer prevents GeoJSON/FlatGeobuf
 * data from being serialized back to the kernel, eliminates O(N²) redisplay
 * round-trips, and avoids frontend writes racing with busy Python cells.
 */

import type { MapWidgetModel, LayerState, SourceState, ControlState } from '../types/anywidget';
import type { LayerConfig, SourceConfig } from '../types/maplibre';

/**
 * Manages frontend map state locally (for style switches, split maps, and
 * layer/control tracking) without writing back to Python-owned traits.
 */
export class StateManager {
  private layers: Map<string, LayerState> = new Map();
  private sources: Map<string, SourceState> = new Map();
  private controls: Map<string, ControlState> = new Map();

  constructor(_model: MapWidgetModel) {
    // Model parameter kept for API compatibility; Python owns synced state dicts.
  }

  /**
   * Add or update a layer in local state, preserving stack order when ``beforeId`` is given.
   */
  addLayer(
    layerId: string,
    config: LayerConfig | { id?: string; type: string; source?: string },
    beforeId?: string,
  ): void {
    const extra = config as unknown as Record<string, unknown>;
    const layout = extra.layout as Record<string, unknown> | undefined;
    const isUserTarget = Boolean(
      beforeId && beforeId !== layerId && this.layers.has(beforeId),
    );
    const layerState: LayerState = {
      ...extra,
      id: (extra.id as string) || layerId,
      type: String(extra.type ?? ''),
      source: String(extra.source ?? ''),
      paint: extra.paint as Record<string, unknown> | undefined,
      layout,
      visible: extra.visible !== false && layout?.visibility !== 'none',
      opacity: typeof extra.opacity === 'number' ? extra.opacity : 1,
      // Only persist beforeId for external base-style layers; user-layer stack order
      // is already encoded by this.layers Map insertion order.
      ...(beforeId && !isUserTarget ? { beforeId } : {}),
    };
    if (isUserTarget && beforeId) {
      const reordered = new Map<string, LayerState>();
      for (const [existingId, existingState] of this.layers.entries()) {
        if (existingId === layerId) continue;
        if (existingId === beforeId) {
          reordered.set(layerId, layerState);
        }
        reordered.set(existingId, existingState);
      }
      this.layers = reordered;
    } else {
      this.layers.set(layerId, layerState);
    }
  }

  /**
   * Remove a layer from local state.
   */
  removeLayer(layerId: string): void {
    this.layers.delete(layerId);
  }

  /**
   * Update layer visibility.
   */
  setLayerVisibility(layerId: string, visible: boolean): void {
    const existing = this.layers.get(layerId);
    if (existing) {
      const updatedLayout = existing.layout
        ? { ...existing.layout, visibility: visible ? 'visible' : 'none' }
        : undefined;
      this.layers.set(layerId, {
        ...existing,
        visible,
        ...(updatedLayout ? { layout: updatedLayout } : {}),
      });
    }
  }

  /**
   * Update layer opacity.
   */
  setLayerOpacity(layerId: string, opacity: number): void {
    const existing = this.layers.get(layerId);
    if (existing) {
      this.layers.set(layerId, { ...existing, opacity });
    }
  }

  /**
   * Update layer filter.
   */
  setLayerFilter(layerId: string, filter: unknown[] | null): void {
    const existing = this.layers.get(layerId);
    if (existing) {
      const { filter: _oldFilter, ...rest } = existing;
      this.layers.set(layerId, filter ? { ...rest, filter } : { ...rest });
    }
  }

  /**
   * Get layer state.
   */
  getLayer(layerId: string): LayerState | undefined {
    return this.layers.get(layerId);
  }

  /**
   * Get all layers in insertion order.
   */
  getLayers(): Record<string, LayerState> {
    const out: Record<string, LayerState> = {};
    for (const [id, state] of this.layers.entries()) {
      out[id] = state;
    }
    return out;
  }

  /**
   * Add or update a source in local state.
   */
  addSource(sourceId: string, config: SourceConfig | { type: string }): void {
    const extra = config as unknown as Record<string, unknown>;
    const sourceState: SourceState = {
      ...extra,
      type: String(extra.type ?? ''),
    };
    this.sources.set(sourceId, sourceState);
  }

  /**
   * Remove a source from local state.
   */
  removeSource(sourceId: string): void {
    this.sources.delete(sourceId);
  }

  /**
   * Get source state.
   */
  getSource(sourceId: string): SourceState | undefined {
    return this.sources.get(sourceId);
  }

  /**
   * Get all sources in insertion order.
   */
  getSources(): Record<string, SourceState> {
    const out: Record<string, SourceState> = {};
    for (const [id, state] of this.sources.entries()) {
      out[id] = state;
    }
    return out;
  }

  /**
   * Add or update a control in local state.
   */
  addControl(controlId: string, type: string, position: string, options?: Record<string, unknown>): void {
    this.controls.set(controlId, {
      type,
      position,
      options,
    });
  }

  /**
   * Remove a control from local state.
   */
  removeControl(controlId: string): void {
    this.controls.delete(controlId);
  }

  /**
   * Get control state.
   */
  getControl(controlId: string): ControlState | undefined {
    return this.controls.get(controlId);
  }

  /**
   * Get all controls.
   */
  getControls(): Record<string, ControlState> {
    const out: Record<string, ControlState> = {};
    for (const [id, state] of this.controls.entries()) {
      out[id] = state;
    }
    return out;
  }
}
