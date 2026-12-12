/**
 * anywidget type definitions for Python-JavaScript communication.
 */

import type { AnyModel } from '@anywidget/types';
import type { FeatureCollection } from 'geojson';

/**
 * JavaScript method call queued from Python.
 */
export interface JsCall {
  /** Unique call identifier */
  id: number;
  /** Method name to execute */
  method: string;
  /** Positional arguments */
  args: unknown[];
  /** Keyword arguments */
  kwargs: Record<string, unknown>;
}

/**
 * Event sent from JavaScript to Python.
 */
export interface JsEvent {
  /** Event type (e.g., 'click', 'moveend') */
  type: string;
  /** Event data payload */
  data: unknown;
  /** Event timestamp */
  timestamp: number;
  /** Per-renderer sequence number, so identical events still sync */
  seq?: number;
}

/**
 * Clicked point information.
 */
export interface ClickedPoint {
  lng: number;
  lat: number;
  point: [number, number];
}

/**
 * Layer state for persistence.
 */
export interface LayerState {
  id: string;
  type: string;
  source: string;
  paint?: Record<string, unknown>;
  layout?: Record<string, unknown>;
  filter?: unknown[];
  visible?: boolean;
  opacity?: number;
}

/**
 * Source state for persistence.
 */
export interface SourceState {
  type: string;
  data?: unknown;
  url?: string;
  urls?: string[];
  tiles?: string[];
  tileSize?: number;
  attribution?: string;
  coordinates?: number[][];
}

/**
 * Control state for persistence.
 */
export interface ControlState {
  type: string;
  position: string;
  options?: Record<string, unknown>;
}

/**
 * Plugin descriptor for dynamic plugin loading.
 */
export interface PluginDescriptor {
  name: string;
  js_url?: string;
  js_code?: string;
  css_url?: string;
  css_code?: string;
  module?: boolean;
  init_function?: string;
  config?: Record<string, unknown>;
}

/**
 * MapWidget model interface for anywidget.
 */
export interface MapWidgetModel extends AnyModel {
  // Getters
  get(key: 'center'): [number, number];
  get(key: 'zoom'): number;
  get(key: 'width'): string;
  get(key: 'height'): string;
  get(key: 'style'): string | Record<string, unknown>;
  get(key: 'bearing'): number;
  get(key: 'pitch'): number;
  get(key: '_js_calls'): JsCall[];
  get(key: '_js_events'): JsEvent[];
  get(key: '_layers'): Record<string, LayerState>;
  get(key: '_sources'): Record<string, SourceState>;
  get(key: '_controls'): Record<string, ControlState>;
  get(key: '_draw_data'): FeatureCollection | null;
  get(key: '_plugins'): Record<string, PluginDescriptor>;
  get(key: '_queried_features'): Record<string, unknown>;
  get(key: 'clicked'): ClickedPoint | null;
  get(key: 'hovered_feature'): Record<string, unknown> | null;
  get(key: 'selected_features'): Array<Record<string, unknown>>;
  get(key: 'viewport_bounds'): [number, number, number, number] | null;
  get(key: 'current_bounds'): [number, number, number, number] | null;
  get(key: string): unknown;

  // Setters
  set(key: 'center', value: [number, number]): void;
  set(key: 'zoom', value: number): void;
  set(key: 'clicked', value: ClickedPoint): void;
  set(key: '_js_events', value: JsEvent[]): void;
  set(key: '_draw_data', value: FeatureCollection): void;
  set(key: '_queried_features', value: Record<string, unknown>): void;
  set(key: 'current_bounds', value: [number, number, number, number]): void;
  set(key: 'current_center', value: [number, number]): void;
  set(key: 'current_zoom', value: number): void;
  set(key: string, value: unknown): void;

  // Methods
  save_changes(): void;
  on(event: string, callback: (...args: any[]) => void): void;
  off(event: string, callback?: (...args: any[]) => void): void;
}

/**
 * Alias for JsCall for backwards compatibility.
 */
export type JsCallMessage = JsCall;

/**
 * Render context provided by anywidget.
 */
export interface RenderContext {
  model: MapWidgetModel;
  el: HTMLElement;
}
