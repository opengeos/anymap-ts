/**
 * Abstract base class for MapLibre GL JS and Mapbox GL JS renderers.
 *
 * Encapsulates shared GL camera sync, viewport helpers, paint/layout/filter
 * mutation helpers, and lazy plugin inspection so MapLibreRenderer and
 * MapboxRenderer avoid duplicating GL boilerplate.
 */

import { BaseMapRenderer } from '../core/BaseMapRenderer';
import {
  type GLMapLike,
  buildFitBoundsOptions,
  buildFlyToOptions,
  extractCameraState,
} from './cameraHelpers';
import {
  computeLayerVisibilityValue,
  defaultOpacityPropertyForLayerType,
} from './layerHelpers';
import { getLoadedPlugins } from './lazyPlugins';

export abstract class BaseGLRenderer<TMap extends GLMapLike> extends BaseMapRenderer<TMap> {
  /**
   * Synchronize the current GL camera state (`current_center`, `current_zoom`,
   * `current_bounds`, `viewport_bounds`) back to the Python widget model and
   * return the extracted snapshot.
   */
  protected syncGLCameraToModel(): ReturnType<typeof extractCameraState> | null {
    if (!this.map) return null;
    const state = extractCameraState(this.map);
    this.model.set('current_center', state.center);
    this.model.set('current_zoom', state.zoom);
    if (state.bounds) {
      this.model.set('current_bounds', state.bounds);
      this.model.set('viewport_bounds', state.bounds);
    }
    this.model.save_changes();
    return state;
  }

  /**
   * Apply a `flyTo` JS method call onto the underlying GL map.
   */
  protected applyGLFlyTo(args: unknown[], kwargs: Record<string, unknown>): boolean {
    if (!this.map) return false;
    const opts = buildFlyToOptions(args, kwargs);
    if (!opts) return false;
    this.map.flyTo(opts as unknown as Record<string, unknown>);
    return true;
  }

  /**
   * Apply a `fitBounds` JS method call onto the underlying GL map.
   */
  protected applyGLFitBounds(args: unknown[], kwargs: Record<string, unknown>): boolean {
    if (!this.map) return false;
    const params = buildFitBoundsOptions(args, kwargs);
    if (!params) return false;
    this.map.fitBounds(params.bounds, params.options);
    return true;
  }

  /**
   * Apply layer visibility (`visible` / `none`) to a native GL layer if present.
   */
  protected applyGLSetVisibility(layerId: string, visible: boolean): boolean {
    if (!this.map || !this.map.getLayer(layerId)) return false;
    this.map.setLayoutProperty(layerId, 'visibility', computeLayerVisibilityValue(visible));
    return true;
  }

  /**
   * Apply scalar opacity to a native GL layer by resolving its type-specific
   * opacity paint property.
   */
  protected applyGLSetOpacity(layerId: string, opacity: number): boolean {
    if (!this.map) return false;
    const layer = this.map.getLayer(layerId);
    if (!layer) return false;
    const prop = defaultOpacityPropertyForLayerType(layer.type);
    if (!prop) return false;
    this.map.setPaintProperty(layerId, prop, opacity);
    if (layer.type === 'symbol') {
      this.map.setPaintProperty(layerId, 'text-opacity', opacity);
    }
    return true;
  }

  /**
   * Apply a paint property update to a native GL layer.
   */
  protected applyGLPaintProperty(layerId: string, name: string, value: unknown): boolean {
    if (!this.map || !this.map.getLayer(layerId)) return false;
    this.map.setPaintProperty(layerId, name, value);
    return true;
  }

  /**
   * Apply a layout property update to a native GL layer.
   */
  protected applyGLLayoutProperty(layerId: string, name: string, value: unknown): boolean {
    if (!this.map || !this.map.getLayer(layerId)) return false;
    this.map.setLayoutProperty(layerId, name, value);
    return true;
  }

  /**
   * Apply a filter expression to a native GL layer.
   */
  protected applyGLFilter(layerId: string, filter: unknown): boolean {
    if (!this.map || !this.map.getLayer(layerId)) return false;
    this.map.setFilter(layerId, filter);
    return true;
  }

  /**
   * Reorder a native GL layer before an optional sibling layer ID.
   */
  protected applyGLMoveLayer(layerId: string, beforeId?: string): boolean {
    if (!this.map || !this.map.getLayer(layerId)) return false;
    this.map.moveLayer(layerId, beforeId);
    return true;
  }

  /**
   * Whitelist valid MapLibre/Mapbox style-spec layer keys so non-spec metadata
   * (such as visible, opacity, bounds, beforeId, or null filter) never fails
   * style validation during addLayer or restoreState.
   */
  protected sanitizeStyleLayerSpec(kwargs: Record<string, unknown>): Record<string, unknown> {
    const specKeys = [
      'id',
      'type',
      'source',
      'source-layer',
      'slot',
      'ref',
      'minzoom',
      'maxzoom',
      'layout',
      'paint',
      'metadata',
    ] as const;
    const layerSpec: Record<string, unknown> = {};
    for (const key of specKeys) {
      if (kwargs[key] !== undefined && kwargs[key] !== null) {
        layerSpec[key] = kwargs[key];
      }
    }
    if (Array.isArray(kwargs.filter)) {
      layerSpec.filter = kwargs.filter;
    }
    if (kwargs.visible === false) {
      const existingLayout =
        layerSpec.layout && typeof layerSpec.layout === 'object'
          ? { ...(layerSpec.layout as Record<string, unknown>) }
          : {};
      existingLayout.visibility = 'none';
      layerSpec.layout = existingLayout;
    }
    return layerSpec;
  }

  /**
   * Return the list of lazy-loaded plugins currently active in this runtime.
   */
  public getLoadedPlugins(): string[] {
    return getLoadedPlugins();
  }
}
