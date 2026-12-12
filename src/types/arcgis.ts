/**
 * Narrow TypeScript interfaces for the ArcGIS Maps SDK for JavaScript (4.x),
 * loaded dynamically from Esri's CDN at runtime.
 */

export interface ArcGISHandle {
  remove(): void;
}

export interface ArcGISLayer {
  id?: string;
  title?: string;
  visible: boolean;
  opacity: number;
  fullExtent?: ArcGISExtent | null;
  when?: () => Promise<ArcGISLayer>;
}

export interface ArcGISExtent {
  xmin: number;
  ymin: number;
  xmax: number;
  ymax: number;
  spatialReference?: { wkid?: number };
}

export interface ArcGISPoint {
  longitude?: number;
  latitude?: number;
  x?: number;
  y?: number;
}

export interface ArcGISGraphicsLayer extends ArcGISLayer {
  add(graphic: unknown): void;
  remove(graphic: unknown): void;
  removeAll(): void;
}

export interface ArcGISMapInstance {
  basemap: string | unknown;
  ground?: string | unknown;
  add(layer: ArcGISLayer, index?: number): void;
  remove(layer: ArcGISLayer): void;
  findLayerById?(id: string): ArcGISLayer | undefined;
}

export interface ArcGISViewInstance {
  map: ArcGISMapInstance;
  center?: ArcGISPoint;
  zoom?: number;
  extent?: ArcGISExtent;
  camera?: { tilt?: number; heading?: number };
  ui: {
    add(component: unknown, position?: string): void;
    remove(component: unknown): void;
  };
  when(cb?: () => void): Promise<ArcGISViewInstance>;
  goTo(target: unknown, options?: Record<string, unknown>): Promise<void>;
  on(eventName: string, handler: (event: Record<string, unknown>) => void): ArcGISHandle;
  watch(property: string, handler: (newVal: unknown) => void): ArcGISHandle;
  destroy(): void;
}

export interface ArcGISModules {
  esriConfig: { apiKey?: string; portalUrl?: string };
  Map: new (props: Record<string, unknown>) => ArcGISMapInstance;
  WebMap?: new (props: Record<string, unknown>) => ArcGISMapInstance;
  WebScene?: new (props: Record<string, unknown>) => ArcGISMapInstance;
  MapView: new (props: Record<string, unknown>) => ArcGISViewInstance;
  SceneView?: new (props: Record<string, unknown>) => ArcGISViewInstance;
  GeoJSONLayer: new (props: Record<string, unknown>) => ArcGISLayer;
  FeatureLayer: new (props: Record<string, unknown>) => ArcGISLayer;
  MapImageLayer?: new (props: Record<string, unknown>) => ArcGISLayer;
  TileLayer?: new (props: Record<string, unknown>) => ArcGISLayer;
  WebTileLayer: new (props: Record<string, unknown>) => ArcGISLayer;
  WMSLayer?: new (props: Record<string, unknown>) => ArcGISLayer;
  VectorTileLayer?: new (props: Record<string, unknown>) => ArcGISLayer;
  GraphicsLayer: new (props: Record<string, unknown>) => ArcGISGraphicsLayer;
  Graphic: new (props: Record<string, unknown>) => Record<string, unknown>;
  Legend?: new (props: Record<string, unknown>) => { destroy?(): void };
  LayerList?: new (props: Record<string, unknown>) => { destroy?(): void };
  BasemapGallery?: new (props: Record<string, unknown>) => { destroy?(): void };
  Search?: new (props: Record<string, unknown>) => { destroy?(): void };
  Expand?: new (props: Record<string, unknown>) => { destroy?(): void };
}
