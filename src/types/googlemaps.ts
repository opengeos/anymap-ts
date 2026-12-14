/**
 * Narrow TypeScript type definitions for the Google Maps JavaScript API
 * surface consumed by GoogleMapsRenderer.
 *
 * Google Maps JavaScript API is loaded dynamically from Google's CDN at runtime
 * and is never bundled into anymap-ts builds.
 */

export type GoogleMapTypeId = 'roadmap' | 'satellite' | 'hybrid' | 'terrain';

export interface GoogleLatLngLiteral {
  lat: number;
  lng: number;
}

export interface GoogleLatLng {
  lat(): number;
  lng(): number;
}

export interface GoogleLatLngBoundsLiteral {
  north: number;
  south: number;
  east: number;
  west: number;
}

export interface GoogleLatLngBounds {
  getNorthEast(): GoogleLatLng;
  getSouthWest(): GoogleLatLng;
  extend(point: GoogleLatLngLiteral | GoogleLatLng): GoogleLatLngBounds;
  contains(point: GoogleLatLngLiteral | GoogleLatLng): boolean;
}

export interface GoogleMapsEventListener {
  remove(): void;
}

export interface GoogleMapMouseEvent {
  latLng?: GoogleLatLng | null;
  domEvent?: Event;
}

export interface GoogleDataFeature {
  getId(): string | number | undefined;
  getGeometry(): {
    getType(): string;
    forEachLatLng?(cb: (latLng: GoogleLatLng) => void): void;
  } | null;
  forEachProperty(cb: (value: unknown, name: string) => void): void;
  toGeoJson(cb: (geoJson: Record<string, unknown>) => void): void;
}

export interface GoogleDataMouseEvent extends GoogleMapMouseEvent {
  feature: GoogleDataFeature;
}

export interface GoogleDataStyleOptions {
  clickable?: boolean;
  fillColor?: string;
  fillOpacity?: number;
  opacity?: number;
  strokeColor?: string;
  strokeOpacity?: number;
  strokeWeight?: number;
  visible?: boolean;
  icon?: unknown;
  zIndex?: number;
}

export interface GoogleDataLayer {
  addGeoJson(geoJson: object): GoogleDataFeature[];
  setStyle(
    style: GoogleDataStyleOptions | ((feature: GoogleDataFeature) => GoogleDataStyleOptions),
  ): void;
  setMap(map: GoogleMapInstance | null): void;
  forEach(cb: (feature: GoogleDataFeature) => void): void;
  addListener(eventName: string, handler: (e: GoogleDataMouseEvent) => void): GoogleMapsEventListener;
}

export interface GoogleMarkerInstance {
  setMap(map: GoogleMapInstance | null): void;
  getPosition(): GoogleLatLng | null;
  setPosition(pos: GoogleLatLngLiteral): void;
  setVisible(visible: boolean): void;
  setOpacity?(opacity: number): void;
  addListener(eventName: string, handler: (e: GoogleMapMouseEvent) => void): GoogleMapsEventListener;
}

export interface GoogleInfoWindowInstance {
  setContent(content: string | Node): void;
  setPosition(position: GoogleLatLngLiteral): void;
  open(options: { map?: GoogleMapInstance; anchor?: GoogleMarkerInstance } | GoogleMapInstance, anchor?: GoogleMarkerInstance): void;
  close(): void;
}

export interface GoogleOverlayInstance {
  setMap(map: GoogleMapInstance | null): void;
  setOptions?(options: Record<string, unknown>): void;
  setVisible?(visible: boolean): void;
  setOpacity?(opacity: number): void;
  addListener?(eventName: string, handler: (e: GoogleMapMouseEvent) => void): GoogleMapsEventListener;
}

export interface GoogleImageMapType {
  name?: string;
  setOpacity?(opacity: number): void;
  getOpacity?(): number;
}

export interface GoogleMvcArray<T> {
  getLength(): number;
  getAt(index: number): T;
  push(elem: T): number;
  removeAt(index: number): T;
  indexOf?(elem: T): number;
  getArray?(): T[];
}

export interface GoogleStreetViewPanorama {
  setPosition(pos: GoogleLatLngLiteral): void;
  setPov(pov: { heading: number; pitch: number }): void;
  setVisible(visible: boolean): void;
  getVisible(): boolean;
}

export interface GoogleMapInstance {
  getCenter(): GoogleLatLng | undefined;
  setCenter(latLng: GoogleLatLngLiteral): void;
  panTo(latLng: GoogleLatLngLiteral): void;
  getZoom(): number | undefined;
  setZoom(zoom: number): void;
  getBounds(): GoogleLatLngBounds | undefined;
  fitBounds(
    bounds: GoogleLatLngBounds | GoogleLatLngBoundsLiteral,
    padding?: number | { top: number; right: number; bottom: number; left: number },
  ): void;
  getMapTypeId(): string | undefined;
  setMapTypeId(mapTypeId: GoogleMapTypeId | string): void;
  getTilt(): number | undefined;
  setTilt(tilt: number): void;
  getHeading(): number | undefined;
  setHeading(heading: number): void;
  setOptions(options: Record<string, unknown>): void;
  getStreetView(): GoogleStreetViewPanorama;
  overlayMapTypes: GoogleMvcArray<GoogleImageMapType | null>;
  addListener(eventName: string, handler: (e: GoogleMapMouseEvent) => void): GoogleMapsEventListener;
}

export interface GoogleMapCanvasProjection {
  fromLatLngToDivPixel(latLng: GoogleLatLng): { x: number; y: number } | null;
  fromLatLngToContainerPixel?(latLng: GoogleLatLng): { x: number; y: number } | null;
}

export interface GoogleMapPanes {
  overlayLayer: HTMLElement;
  overlayMouseTarget?: HTMLElement;
}

export interface GoogleOverlayViewInstance extends GoogleOverlayInstance {
  onAdd(): void;
  draw(): void;
  onRemove(): void;
  getPanes(): GoogleMapPanes | null;
  getProjection(): GoogleMapCanvasProjection | null;
}

export interface GoogleMapsNamespace {
  Map: new (el: HTMLElement, options: Record<string, unknown>) => GoogleMapInstance;
  LatLng: new (lat: number, lng: number) => GoogleLatLng;
  LatLngBounds: new (
    sw?: GoogleLatLngLiteral,
    ne?: GoogleLatLngLiteral,
  ) => GoogleLatLngBounds;
  Data: new (options?: { map?: GoogleMapInstance }) => GoogleDataLayer;
  Marker: new (options: Record<string, unknown>) => GoogleMarkerInstance;
  InfoWindow: new (options?: Record<string, unknown>) => GoogleInfoWindowInstance;
  Polyline: new (options: Record<string, unknown>) => GoogleOverlayInstance;
  Polygon: new (options: Record<string, unknown>) => GoogleOverlayInstance;
  Circle: new (options: Record<string, unknown>) => GoogleOverlayInstance;
  Rectangle: new (options: Record<string, unknown>) => GoogleOverlayInstance;
  GroundOverlay: new (
    url: string,
    bounds: GoogleLatLngBoundsLiteral,
    options?: Record<string, unknown>,
  ) => GoogleOverlayInstance;
  ImageMapType: new (options: {
    getTileUrl: (coord: { x: number; y: number }, zoom: number) => string | null;
    tileSize: unknown;
    maxZoom?: number;
    minZoom?: number;
    opacity?: number;
    name?: string;
  }) => GoogleImageMapType;
  Size: new (width: number, height: number) => unknown;
  TrafficLayer: new () => GoogleOverlayInstance;
  TransitLayer: new () => GoogleOverlayInstance;
  BicyclingLayer: new () => GoogleOverlayInstance;
  OverlayView?: new () => GoogleOverlayViewInstance;
  event?: {
    clearInstanceListeners(instance: unknown): void;
    trigger(instance: unknown, eventName: string): void;
  };
  importLibrary?: (name: string) => Promise<Record<string, unknown>>;
  visualization?: {
    HeatmapLayer: new (options: Record<string, unknown>) => GoogleOverlayInstance;
  };
}
