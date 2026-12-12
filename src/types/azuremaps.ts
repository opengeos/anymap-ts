/**
 * Minimal ambient TypeScript interfaces for the Microsoft Azure Maps Web SDK v3 (`atlas`).
 */

export interface AtlasNamespace {
  AuthenticationType: {
    subscriptionKey: string;
    anonymous: string;
  };
  Map: new (container: HTMLElement | string, options?: Record<string, unknown>) => AtlasMap;
  source: {
    DataSource: new (id?: string, options?: Record<string, unknown>) => AtlasDataSource;
  };
  layer: {
    TileLayer: new (options?: Record<string, unknown>, id?: string) => AtlasLayer;
    PolygonLayer: new (
      source: AtlasDataSource,
      id?: string,
      options?: Record<string, unknown>
    ) => AtlasLayer;
    LineLayer: new (
      source: AtlasDataSource,
      id?: string,
      options?: Record<string, unknown>
    ) => AtlasLayer;
    BubbleLayer: new (
      source: AtlasDataSource,
      id?: string,
      options?: Record<string, unknown>
    ) => AtlasLayer;
    SymbolLayer: new (
      source: AtlasDataSource,
      id?: string,
      options?: Record<string, unknown>
    ) => AtlasLayer;
    HeatMapLayer: new (
      source: AtlasDataSource,
      id?: string,
      options?: Record<string, unknown>
    ) => AtlasLayer;
  };
  HtmlMarker: new (options?: Record<string, unknown>) => AtlasHtmlMarker;
  Popup: new (options?: Record<string, unknown>) => AtlasPopup;
  control: {
    ZoomControl: new (options?: Record<string, unknown>) => AtlasControl;
    CompassControl: new (options?: Record<string, unknown>) => AtlasControl;
    PitchControl: new (options?: Record<string, unknown>) => AtlasControl;
    StyleControl: new (options?: Record<string, unknown>) => AtlasControl;
    ScaleControl?: new (options?: Record<string, unknown>) => AtlasControl;
    FullscreenControl?: new (options?: Record<string, unknown>) => AtlasControl;
  };
}

export interface AtlasMap {
  events: {
    add: (
      eventType: string,
      targetOrHandler: unknown,
      handler?: (e: Record<string, unknown>) => void
    ) => void;
    remove: (
      eventType: string,
      targetOrHandler: unknown,
      handler?: (e: Record<string, unknown>) => void
    ) => void;
  };
  sources: {
    add: (source: AtlasDataSource) => void;
    remove: (source: AtlasDataSource | string) => void;
  };
  layers: {
    add: (layer: AtlasLayer | AtlasLayer[], before?: string) => void;
    remove: (layer: AtlasLayer | AtlasLayer[] | string) => void;
  };
  markers: {
    add: (marker: AtlasHtmlMarker) => void;
    remove: (marker: AtlasHtmlMarker) => void;
  };
  controls: {
    add: (control: AtlasControl, options?: Record<string, unknown>) => void;
    remove: (control: AtlasControl) => void;
  };
  popups: {
    add: (popup: AtlasPopup) => void;
    remove: (popup: AtlasPopup) => void;
  };
  setCamera: (options: Record<string, unknown>) => void;
  getCamera: () => {
    center?: [number, number];
    zoom?: number;
    pitch?: number;
    bearing?: number;
    bounds?: [number, number, number, number];
  };
  setStyle: (options: Record<string, unknown>) => void;
  setTraffic: (options: Record<string, unknown>) => void;
  resize: () => void;
  dispose: () => void;
}

export interface AtlasDataSource {
  add: (data: unknown) => void;
  clear: () => void;
  getId?: () => string;
}

export interface AtlasLayer {
  setOptions: (options: Record<string, unknown>) => void;
  getId?: () => string;
}

export interface AtlasHtmlMarker {
  setOptions: (options: Record<string, unknown>) => void;
  getElement: () => HTMLElement;
  togglePopup?: () => void;
}

export interface AtlasPopup {
  open: (map: AtlasMap) => void;
  close: () => void;
  setOptions: (options: Record<string, unknown>) => void;
}

export type AtlasControl = Record<string, unknown>;
