/**
 * D3-Geo pure-SVG multi-projection cartographic renderer for anymap-ts.
 *
 * Renders 100% offline native vector SVG maps across 20+ geographic
 * projections (`d3-geo` + `d3-geo-projection`) with TopoJSON support,
 * choropleths, proportional bubbles, graticules, interactive pan/zoom/globe
 * rotation, XSS-safe hover tooltips, layer controls, legends, and clean SVG
 * serialization.
 */

import {
  geoAlbers,
  geoAlbersUsa,
  geoArea,
  geoAzimuthalEqualArea,
  geoAzimuthalEquidistant,
  geoConicConformal,
  geoConicEqualArea,
  geoConicEquidistant,
  geoEqualEarth,
  geoEquirectangular,
  geoGnomonic,
  geoGraticule,
  geoMercator,
  geoNaturalEarth1,
  geoOrthographic,
  geoPath,
  geoStereographic,
  geoTransverseMercator,
  type GeoPermissibleObjects,
  type GeoProjection,
} from 'd3-geo';
import * as d3GeoProj from 'd3-geo-projection';
import { feature as topojsonFeature } from 'topojson-client';
import type { GeometryCollection, Topology } from 'topojson-specification';
import type { Feature, FeatureCollection, Geometry, Position } from 'geojson';
import { BaseMapRenderer } from '../core/BaseMapRenderer';
import {
  AnymapLayerControl,
  type LayerControlEntry,
  type LayerSymbolKind,
} from '../core/LayerControl';
import {
  CORNER_POSITION_STYLES,
  createLegendPanel,
  normalizeCornerPosition,
} from '../core/overlayUi';
import { COLOR_RAMPS } from '../utils/colors';
import { sanitizeCssColor } from '../utils/html';
import type { MapWidgetModel } from '../types/anywidget';

const SVG_NS = 'http://www.w3.org/2000/svg';

type ProjectionFactory = () => GeoProjection;

const PROJECTION_FACTORIES: Record<string, ProjectionFactory> = {
  naturalearth1: geoNaturalEarth1,
  equalearth: geoEqualEarth,
  mercator: geoMercator,
  equirectangular: geoEquirectangular,
  orthographic: geoOrthographic,
  globe: geoOrthographic,
  stereographic: geoStereographic,
  azimuthalequalarea: geoAzimuthalEqualArea,
  azimuthalequidistant: geoAzimuthalEquidistant,
  gnomonic: geoGnomonic,
  conicequalarea: geoConicEqualArea,
  conicconformal: geoConicConformal,
  conicequidistant: geoConicEquidistant,
  albers: geoAlbers,
  albersusa: geoAlbersUsa,
  transversemercator: geoTransverseMercator,
  robinson: d3GeoProj.geoRobinson,
  winkel3: d3GeoProj.geoWinkel3,
  mollweide: d3GeoProj.geoMollweide,
  eckert4: d3GeoProj.geoEckert4,
  sinusoidal: d3GeoProj.geoSinusoidal,
  kavrayskiy7: d3GeoProj.geoKavrayskiy7,
  hammer: d3GeoProj.geoHammer,
  homolosine: d3GeoProj.geoInterruptedHomolosine,
};

export const SUPPORTED_D3GEO_PROJECTIONS = Object.keys(PROJECTION_FACTORIES);

const TWO_PI = 2 * Math.PI;

/**
 * Normalize RFC 7946 GeoJSON polygon winding order for d3-geo spherical paths.
 *
 * RFC 7946 specifies counterclockwise exterior rings, whereas d3-geo treats
 * clockwise rings as interior and counterclockwise rings as spherical
 * complements (area > 2*pi). Rewinding exterior rings with spherical area
 * greater than 2*pi (and interior holes with area less than 2*pi) ensures
 * standard GeoJSON datasets render cleanly across all projections.
 */
function rewindRingsForD3(rings: Position[][]): Position[][] {
  return rings.map((ring, idx) => {
    const area = geoArea({ type: 'Polygon', coordinates: [ring] } as GeoPermissibleObjects);
    const shouldReverse = idx === 0 ? area > TWO_PI : area < TWO_PI;
    return shouldReverse ? [...ring].reverse() : ring;
  });
}

function rewindGeometryForD3(geometry: Geometry | null | undefined): Geometry | null | undefined {
  if (!geometry) return geometry;
  if (geometry.type === 'Polygon') {
    return { ...geometry, coordinates: rewindRingsForD3(geometry.coordinates) };
  }
  if (geometry.type === 'MultiPolygon') {
    return {
      ...geometry,
      coordinates: geometry.coordinates.map((poly) => rewindRingsForD3(poly)),
    };
  }
  if (geometry.type === 'GeometryCollection') {
    return {
      ...geometry,
      geometries: geometry.geometries.map((g) => rewindGeometryForD3(g) as Geometry),
    };
  }
  return geometry;
}

export function rewindFeatureCollectionForD3(fc: FeatureCollection): FeatureCollection {
  return {
    ...fc,
    features: fc.features.map((f) => ({
      ...f,
      geometry: rewindGeometryForD3(f.geometry) as Feature['geometry'],
    })),
  };
}

function toFiniteNumber(value: unknown): number {
  if (typeof value === 'number') {
    return Number.isFinite(value) ? value : NaN;
  }
  if (typeof value === 'string' && value.trim() !== '') {
    const n = Number(value);
    return Number.isFinite(n) ? n : NaN;
  }
  return NaN;
}

function getOwn<T>(record: Record<string, T>, key: string): T | undefined {
  return Object.prototype.hasOwnProperty.call(record, key) ? record[key] : undefined;
}

export function createD3Projection(name: string): GeoProjection {
  const key = String(name || 'naturalEarth1')
    .trim()
    .toLowerCase()
    .replace(/[\s_-]+/g, '');
  const factory = getOwn(PROJECTION_FACTORIES, key) ?? geoNaturalEarth1;
  return factory();
}

interface VectorLayerRecord {
  id: string;
  kind: 'geojson' | 'choropleth' | 'bubbles';
  fc: FeatureCollection;
  visible: boolean;
  opacity: number;
  fillColor: string;
  strokeColor: string;
  strokeWidth: number;
  pointRadius: number;
  column?: string;
  colors?: string[];
  minVal?: number;
  maxVal?: number;
  minRadius?: number;
  maxRadius?: number;
  tooltipFields?: string[] | boolean;
  autoLegendId?: string;
}

interface MarkerRecord {
  id: string;
  lng: number;
  lat: number;
  color: string;
  radius: number;
  label: string;
  visible: boolean;
  opacity?: number;
}

/**
 * Pure-SVG D3-Geo renderer extending BaseMapRenderer.
 */
export class D3GeoRenderer extends BaseMapRenderer<SVGSVGElement> {
  private layers: globalThis.Map<string, VectorLayerRecord> = new globalThis.Map();
  private markers: globalThis.Map<string, MarkerRecord> = new globalThis.Map();
  private tooltipEl: HTMLDivElement | null = null;
  private layerControl: AnymapLayerControl | null = null;
  private layerControlEl: HTMLDivElement | null = null;
  private legendElements: globalThis.Map<string, HTMLDivElement> = new globalThis.Map();
  private resizeObserver: ResizeObserver | null = null;
  private projectionName = 'naturalEarth1';
  private rotation: [number, number, number] = [0, 0, 0];
  private zoomScale = 1.0;
  private panOffset: [number, number] = [0, 0];
  private showGraticule = true;
  private graticuleStep: [number, number] = [20, 20];
  private showSphere = true;
  private backgroundColor = '#f8fafc';
  private oceanColor = '#dbeafe';
  private sphereStroke = '#94a3b8';
  private fitFeatureCollection: FeatureCollection | null = null;
  private fitLayerId: string | null = null;
  private fitPadding = 16;
  private isDragging = false;
  private hasCapturedPointer = false;
  private dragPointerId: number | null = null;
  private dragStart: [number, number] = [0, 0];
  private dragBasePan: [number, number] = [0, 0];
  private dragBaseRot: [number, number, number] = [0, 0, 0];
  private rafId: number | null = null;
  private svgSyncTimer: ReturnType<typeof setTimeout> | null = null;
  private lastHoveredFeature: Feature | null = null;
  private isInitializing = false;
  private isDestroyed = false;

  constructor(model: MapWidgetModel, el: HTMLElement) {
    super(model, el);
    this.registerMethods();
  }

  async initialize(): Promise<void> {
    this.createMapContainer();
    if (!this.mapContainer) return;
    this.mapContainer.classList.add('anymap-d3geo-container');

    this.projectionName = String(this.model.get('projection') || 'naturalEarth1');
    const rot = this.model.get('rotate') as number[] | undefined;
    if (Array.isArray(rot) && rot.length >= 2) {
      this.rotation = [Number(rot[0] ?? 0), Number(rot[1] ?? 0), Number(rot[2] ?? 0)];
    }
    const initZoom = Number(this.model.get('zoom') ?? 1);
    if (Number.isFinite(initZoom) && initZoom !== 1) {
      this.zoomScale = Math.max(0.5, Math.min(20, Math.pow(1.4, initZoom - 1)));
    }
    this.showGraticule = this.model.get('graticule') !== false;
    this.showSphere = this.model.get('sphere') !== false;
    this.backgroundColor = sanitizeCssColor(String(this.model.get('background') || '#f8fafc'));
    this.oceanColor = sanitizeCssColor(String(this.model.get('ocean_color') || '#dbeafe'));

    this.map = this.createMap();
    this.setupInteractions();
    this.setupModelListeners();
    this.isMapReady = true;

    this.isInitializing = true;
    try {
      this.processJsCalls();
      this.processPendingCalls();
      await this.flushCallQueue();
    } finally {
      this.isInitializing = false;
    }
    if (this.isDestroyed || !this.map) return;

    this.redraw(true);
    this.sendEvent('load', { projection: this.projectionName });
  }

  protected createMap(): SVGSVGElement {
    if (!this.mapContainer) throw new Error('Map container not initialized');
    this.mapContainer.style.background = this.backgroundColor;

    const svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('class', 'anymap-d3geo-svg');
    svg.setAttribute('xmlns', SVG_NS);
    this.mapContainer.appendChild(svg);

    const tooltip = document.createElement('div');
    tooltip.className = 'anymap-d3geo-tooltip';
    this.mapContainer.appendChild(tooltip);
    this.tooltipEl = tooltip;

    if (typeof ResizeObserver !== 'undefined') {
      this.resizeObserver = new ResizeObserver(() => {
        if (!this.isDestroyed) this.scheduleInteractiveRedraw();
      });
      this.resizeObserver.observe(this.mapContainer);
    }

    return svg;
  }

  private scheduleInteractiveRedraw(): void {
    if (this.isDestroyed) return;
    if (typeof requestAnimationFrame === 'function') {
      if (this.rafId === null) {
        this.rafId = requestAnimationFrame(() => {
          this.rafId = null;
          this.redraw(false);
        });
      }
    } else {
      this.redraw(false);
    }
    this.scheduleSvgSync();
  }

  private scheduleSvgSync(): void {
    if (this.svgSyncTimer !== null) {
      clearTimeout(this.svgSyncTimer);
    }
    this.svgSyncTimer = setTimeout(() => {
      this.svgSyncTimer = null;
      this.syncSvgToModel();
    }, 250);
  }

  private syncSvgToModel(): void {
    if (!this.map || this.isDestroyed) return;
    this.model.set('_last_svg', this.map.outerHTML);
    this.model.save_changes();
  }

  private isGlobeProjection(): boolean {
    const key = this.projectionName.toLowerCase().replace(/[\s_-]+/g, '');
    return key === 'orthographic' || key === 'globe';
  }

  private setupInteractions(): void {
    if (!this.map) return;
    const svg = this.map;

    svg.addEventListener('pointerdown', (e) => {
      if (this.isDragging) return;
      this.isDragging = true;
      this.hasCapturedPointer = false;
      this.dragPointerId = e.pointerId;
      this.dragStart = [e.clientX, e.clientY];
      this.dragBasePan = [...this.panOffset] as [number, number];
      this.dragBaseRot = [...this.rotation] as [number, number, number];
    });

    svg.addEventListener('pointermove', (e) => {
      if (!this.isDragging || e.pointerId !== this.dragPointerId) return;
      const dx = e.clientX - this.dragStart[0];
      const dy = e.clientY - this.dragStart[1];
      if (!this.hasCapturedPointer) {
        if (Math.hypot(dx, dy) < 4) return;
        this.hasCapturedPointer = true;
        if (typeof svg.setPointerCapture === 'function' && this.dragPointerId !== null) {
          try {
            svg.setPointerCapture(this.dragPointerId);
          } catch {
            // jsdom may not implement pointer capture
          }
        }
      }
      if (this.isGlobeProjection()) {
        this.rotation = [
          this.dragBaseRot[0] + dx * 0.4,
          Math.max(-85, Math.min(85, this.dragBaseRot[1] - dy * 0.4)),
          this.dragBaseRot[2],
        ];
      } else {
        this.panOffset = [this.dragBasePan[0] + dx, this.dragBasePan[1] + dy];
      }
      this.scheduleInteractiveRedraw();
    });

    const stopDrag = (e: PointerEvent): void => {
      if (!this.isDragging || e.pointerId !== this.dragPointerId) return;
      const wasDragging = this.hasCapturedPointer;
      this.isDragging = false;
      this.hasCapturedPointer = false;
      this.dragPointerId = null;
      if (wasDragging) {
        if (this.isGlobeProjection()) {
          this.model.set('rotate', [...this.rotation]);
        }
        this.syncSvgToModel();
      }
    };
    svg.addEventListener('pointerup', stopDrag);
    svg.addEventListener('pointercancel', stopDrag);

    svg.addEventListener(
      'wheel',
      (e) => {
        e.preventDefault();
        const factor = e.deltaY < 0 ? 1.15 : 1 / 1.15;
        this.zoomScale = Math.max(0.5, Math.min(20, this.zoomScale * factor));
        this.scheduleInteractiveRedraw();
      },
      { passive: false },
    );
  }

  private buildActiveProjection(width: number, height: number): GeoProjection {
    const proj = createD3Projection(this.projectionName);
    const maxPad = Math.max(0, Math.floor(Math.min(width, height) / 2) - 10);
    const pad = Math.max(0, Math.min(maxPad, this.fitPadding));
    const key = this.projectionName.toLowerCase().replace(/[\s_-]+/g, '');
    if (key !== 'albersusa' && typeof proj.rotate === 'function') {
      proj.rotate(this.rotation);
    }

    const extent: [[number, number], [number, number]] = [
      [pad, pad],
      [Math.max(pad + 10, width - pad), Math.max(pad + 10, height - pad)],
    ];
    const fitObj: GeoPermissibleObjects =
      this.fitFeatureCollection && this.fitFeatureCollection.features.length > 0
        ? this.fitFeatureCollection
        : ({ type: 'Sphere' } as GeoPermissibleObjects);

    proj.fitExtent(extent, fitObj);
    // Guard against zero-area fits (e.g. a single Point) which yield Infinite/NaN scale
    if (!Number.isFinite(proj.scale()) || proj.scale() <= 0) {
      proj.fitExtent(extent, { type: 'Sphere' } as GeoPermissibleObjects);
    }

    if (this.zoomScale !== 1.0) {
      proj.scale(proj.scale() * this.zoomScale);
    }
    if (this.panOffset[0] !== 0 || this.panOffset[1] !== 0) {
      const [tx, ty] = proj.translate();
      proj.translate([tx + this.panOffset[0], ty + this.panOffset[1]]);
    }
    return proj;
  }

  private colorForValue(val: unknown, colors: string[], minVal: number, maxVal: number): string {
    const num = toFiniteNumber(val);
    if (!Number.isFinite(num) || colors.length === 0) return '#cbd5e1';
    const span = Math.max(1e-9, maxVal - minVal);
    const t = Math.max(0, Math.min(1, (num - minVal) / span));
    const idx = Math.min(colors.length - 1, Math.floor(t * colors.length));
    return colors[idx];
  }

  private showTooltip(e: MouseEvent, text: string): void {
    if (!this.tooltipEl || !this.mapContainer || !text) return;
    const rect = this.mapContainer.getBoundingClientRect();
    this.tooltipEl.textContent = text;
    this.tooltipEl.style.display = 'block';
    this.tooltipEl.style.left = `${Math.min(rect.width - 180, Math.max(8, e.clientX - rect.left + 12))}px`;
    this.tooltipEl.style.top = `${Math.max(8, e.clientY - rect.top - 12)}px`;
  }

  private hideTooltip(): void {
    if (this.tooltipEl) this.tooltipEl.style.display = 'none';
  }

  private formatFeatureTooltip(feat: Feature, fields?: string[] | boolean): string {
    if (fields === false) return '';
    const props = feat.properties || {};
    const keys = Array.isArray(fields) ? fields : Object.keys(props).slice(0, 6);
    const lines: string[] = [];
    for (const k of keys) {
      if (props[k] !== undefined && props[k] !== null) {
        lines.push(`${k}: ${String(props[k])}`);
      }
    }
    return lines.join('\n');
  }

  public redraw(syncSvg = true): void {
    if (!this.map || !this.mapContainer || this.isDestroyed) return;
    if (this.isInitializing) return;
    const rect = this.mapContainer.getBoundingClientRect();
    const width = Math.max(320, Math.round(rect.width || 800));
    const height = Math.max(240, Math.round(rect.height || 500));

    const svg = this.map;
    svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
    svg.textContent = '';
    this.hideTooltip();
    if (this.lastHoveredFeature !== null) {
      this.lastHoveredFeature = null;
      this.setHoveredFeature(null);
    }

    const bg = document.createElementNS(SVG_NS, 'rect');
    bg.setAttribute('width', String(width));
    bg.setAttribute('height', String(height));
    bg.setAttribute('fill', this.backgroundColor);
    svg.appendChild(bg);

    const proj = this.buildActiveProjection(width, height);
    const pathGen = geoPath(proj);

    // 1. Sphere backdrop (skip on albersUsa which does not clip cleanly to Sphere)
    const projKey = this.projectionName.toLowerCase().replace(/[\s_-]+/g, '');
    if (this.showSphere && projKey !== 'albersusa') {
      const d = pathGen({ type: 'Sphere' });
      if (d) {
        const sphere = document.createElementNS(SVG_NS, 'path');
        sphere.setAttribute('d', d);
        sphere.setAttribute('fill', this.oceanColor);
        sphere.setAttribute('stroke', this.sphereStroke);
        sphere.setAttribute('stroke-width', '1');
        sphere.setAttribute('class', 'anymap-d3geo-sphere');
        svg.appendChild(sphere);
      }
    }

    // 2. Graticule
    if (this.showGraticule && projKey !== 'albersusa') {
      const graticuleGeom = geoGraticule().step(this.graticuleStep)();
      const d = pathGen(graticuleGeom);
      if (d) {
        const gPath = document.createElementNS(SVG_NS, 'path');
        gPath.setAttribute('d', d);
        gPath.setAttribute('fill', 'none');
        gPath.setAttribute('stroke', 'rgba(100,116,139,0.28)');
        gPath.setAttribute('stroke-width', '0.6');
        gPath.setAttribute('class', 'anymap-d3geo-graticule');
        svg.appendChild(gPath);
      }
    }

    // 3. Vector / Choropleth / Bubble Layers
    for (const layer of this.layers.values()) {
      if (!layer.visible) continue;
      const g = document.createElementNS(SVG_NS, 'g');
      g.setAttribute('data-layer', layer.id);
      g.setAttribute('opacity', String(layer.opacity));

      if (layer.kind === 'bubbles') {
        const minV = layer.minVal ?? 0;
        const maxV = layer.maxVal ?? 1;
        const minR = layer.minRadius ?? 4;
        const maxR = layer.maxRadius ?? 28;
        const span = Math.max(1e-9, maxV - minV);
        for (const feat of layer.fc.features) {
          const centroid = pathGen.centroid(feat);
          if (!centroid || !Number.isFinite(centroid[0]) || !Number.isFinite(centroid[1])) continue;
          const raw = layer.column ? toFiniteNumber(feat.properties?.[layer.column]) : 1;
          const t = Number.isFinite(raw) ? Math.max(0, Math.min(1, (raw - minV) / span)) : 0.3;
          const r = minR + Math.sqrt(t) * (maxR - minR);
          const circle = document.createElementNS(SVG_NS, 'circle');
          circle.setAttribute('cx', centroid[0].toFixed(2));
          circle.setAttribute('cy', centroid[1].toFixed(2));
          circle.setAttribute('r', r.toFixed(2));
          circle.setAttribute('fill', sanitizeCssColor(layer.fillColor));
          circle.setAttribute('stroke', sanitizeCssColor(layer.strokeColor));
          circle.setAttribute('stroke-width', String(layer.strokeWidth));
          this.attachFeatureHandlers(circle, layer, feat);
          g.appendChild(circle);
        }
      } else {
        const layerPath = geoPath(proj).pointRadius(layer.pointRadius);
        for (const feat of layer.fc.features) {
          const d = layerPath(feat);
          if (!d) continue;
          const path = document.createElementNS(SVG_NS, 'path');
          path.setAttribute('d', d);
          const isLine =
            feat.geometry?.type === 'LineString' || feat.geometry?.type === 'MultiLineString';
          let fill = isLine ? 'none' : sanitizeCssColor(layer.fillColor);
          if (layer.kind === 'choropleth' && layer.column && layer.colors) {
            fill = sanitizeCssColor(
              this.colorForValue(
                feat.properties?.[layer.column],
                layer.colors,
                layer.minVal ?? 0,
                layer.maxVal ?? 1,
              ),
            );
          }
          path.setAttribute('fill', fill);
          path.setAttribute('stroke', sanitizeCssColor(layer.strokeColor));
          path.setAttribute('stroke-width', String(layer.strokeWidth));
          this.attachFeatureHandlers(path, layer, feat);
          g.appendChild(path);
        }
      }
      svg.appendChild(g);
    }

    // 4. Markers
    if (this.markers.size > 0) {
      const mg = document.createElementNS(SVG_NS, 'g');
      mg.setAttribute('data-layer', '__markers');
      for (const m of this.markers.values()) {
        if (!m.visible) continue;
        // Use geoPath clipping so markers on the back hemisphere of orthographic globes are omitted
        if (!pathGen({ type: 'Point', coordinates: [m.lng, m.lat] })) continue;
        const pt = proj([m.lng, m.lat]);
        if (!pt || !Number.isFinite(pt[0]) || !Number.isFinite(pt[1])) continue;
        const c = document.createElementNS(SVG_NS, 'circle');
        c.setAttribute('cx', pt[0].toFixed(2));
        c.setAttribute('cy', pt[1].toFixed(2));
        c.setAttribute('r', String(m.radius));
        c.setAttribute('fill', sanitizeCssColor(m.color));
        c.setAttribute('stroke', '#ffffff');
        c.setAttribute('stroke-width', '1.5');
        if (m.opacity !== undefined && m.opacity < 1) {
          c.setAttribute('opacity', String(m.opacity));
        }
        if (m.label) {
          c.addEventListener('mousemove', (e) => this.showTooltip(e, m.label));
          c.addEventListener('mouseleave', () => this.hideTooltip());
        }
        mg.appendChild(c);
      }
      svg.appendChild(mg);
    }

    // Persist rendered SVG markup for Python `to_svg()` export when not in an interactive/init frame
    if (syncSvg && !this.isInitializing) {
      this.syncSvgToModel();
    }
  }

  private attachFeatureHandlers(
    el: SVGElement,
    layer: VectorLayerRecord,
    feat: Feature,
  ): void {
    const tipText = this.formatFeatureTooltip(feat, layer.tooltipFields);
    if (tipText) {
      el.addEventListener('mouseenter', () => {
        if (this.lastHoveredFeature !== feat) {
          this.lastHoveredFeature = feat;
          this.setHoveredFeature({
            layer: layer.id,
            properties: feat.properties || {},
          });
        }
      });
      el.addEventListener('mousemove', (e) => {
        this.showTooltip(e as MouseEvent, tipText);
      });
      el.addEventListener('mouseleave', () => {
        this.hideTooltip();
        if (this.lastHoveredFeature === feat) {
          this.lastHoveredFeature = null;
          this.setHoveredFeature(null);
        }
      });
    }
    el.addEventListener('click', () => {
      this.model.set('clicked', {
        layer: layer.id,
        properties: feat.properties || {},
      });
      this.sendEvent('click', { layer: layer.id, properties: feat.properties || {} });
      this.model.save_changes();
    });
  }

  protected override setupModelListeners(): void {
    super.setupModelListeners();
    const bind = (event: string, fn: () => void): void => {
      this.model.on(event, fn);
      this.modelListeners.push(() => this.model.off(event, fn));
    };
    bind('change:projection', () => {
      this.projectionName = String(this.model.get('projection') || 'naturalEarth1');
      this.redraw();
    });
    bind('change:rotate', () => {
      const rot = this.model.get('rotate') as number[] | undefined;
      if (Array.isArray(rot) && rot.length >= 2) {
        this.rotation = [Number(rot[0] ?? 0), Number(rot[1] ?? 0), Number(rot[2] ?? 0)];
        this.redraw();
      }
    });
    bind('change:graticule', () => {
      this.showGraticule = this.model.get('graticule') !== false;
      this.redraw();
    });
    bind('change:sphere', () => {
      this.showSphere = this.model.get('sphere') !== false;
      this.redraw();
    });
    bind('change:background', () => {
      this.backgroundColor = sanitizeCssColor(String(this.model.get('background') || '#f8fafc'));
      if (this.mapContainer) this.mapContainer.style.background = this.backgroundColor;
      this.redraw();
    });
    bind('change:ocean_color', () => {
      this.oceanColor = sanitizeCssColor(String(this.model.get('ocean_color') || '#dbeafe'));
      this.redraw();
    });
  }

  protected onCenterChange(): void {
    const c = this.model.get('center') as [number, number] | undefined;
    if (Array.isArray(c) && c.length >= 2) {
      this.rotation = [-Number(c[0]), -Number(c[1]), this.rotation[2]];
      this.panOffset = [0, 0];
      this.redraw();
    }
  }

  protected onZoomChange(): void {
    const z = Number(this.model.get('zoom') ?? 1);
    if (Number.isFinite(z)) {
      this.zoomScale = Math.max(0.5, Math.min(20, Math.pow(1.4, z - 1)));
      this.redraw();
    }
  }

  protected onStyleChange(): void {
    this.redraw();
  }

  // -------------------------------------------------------------------------
  // Method Registry & Handlers
  // -------------------------------------------------------------------------

  private registerMethods(): void {
    this.registerMethod('setProjection', this.handleSetProjection.bind(this));
    this.registerMethod('setRotate', this.handleSetRotate.bind(this));
    this.registerMethod('setGraticule', this.handleSetGraticule.bind(this));
    this.registerMethod('setSphere', this.handleSetSphere.bind(this));
    this.registerMethod('setCenter', this.handleSetCenter.bind(this));
    this.registerMethod('setZoom', this.handleSetZoom.bind(this));
    this.registerMethod('flyTo', this.handleFlyTo.bind(this));
    this.registerMethod('fitBounds', this.handleFitBounds.bind(this));

    this.registerMethod('addGeoJSON', this.handleAddGeoJSON.bind(this));
    this.registerMethod('addTopoJSON', this.handleAddTopoJSON.bind(this));
    this.registerMethod('addChoropleth', this.handleAddChoropleth.bind(this));
    this.registerMethod('addBubbles', this.handleAddBubbles.bind(this));
    this.registerMethod('addMarker', this.handleAddMarker.bind(this));
    this.registerMethod('removeMarker', this.handleRemoveMarker.bind(this));

    this.registerMethod('setVisibility', this.handleSetVisibility.bind(this));
    this.registerMethod('setOpacity', this.handleSetOpacity.bind(this));
    this.registerMethod('removeLayer', this.handleRemoveLayer.bind(this));

    this.registerMethod('addLayerControl', this.handleAddLayerControl.bind(this));
    this.registerMethod('removeLayerControl', this.handleRemoveLayerControl.bind(this));
    this.registerMethod('addLegend', this.handleAddLegend.bind(this));
    this.registerMethod('removeLegend', this.handleRemoveLegend.bind(this));
  }

  private handleSetProjection(args: unknown[], kwargs: Record<string, unknown>): void {
    this.projectionName = String(args[0] ?? kwargs.projection ?? 'naturalEarth1');
    if (Array.isArray(kwargs.rotate) && kwargs.rotate.length >= 2) {
      this.rotation = [
        Number(kwargs.rotate[0] ?? 0),
        Number(kwargs.rotate[1] ?? 0),
        Number(kwargs.rotate[2] ?? 0),
      ];
    } else {
      const c = this.model.get('center') as [number, number] | undefined;
      this.rotation =
        Array.isArray(c) && c.length >= 2 ? [-Number(c[0]), -Number(c[1]), 0] : [0, 0, 0];
    }
    this.panOffset = [0, 0];
    this.redraw();
  }

  private handleSetRotate(args: unknown[], kwargs: Record<string, unknown>): void {
    const lambda = Number(args[0] ?? kwargs.lambda ?? 0);
    const phi = Number(args[1] ?? kwargs.phi ?? 0);
    const gamma = Number(args[2] ?? kwargs.gamma ?? 0);
    this.rotation = [lambda, phi, gamma];
    this.redraw();
  }

  private handleSetGraticule(args: unknown[], kwargs: Record<string, unknown>): void {
    this.showGraticule = Boolean(args[0] ?? kwargs.visible ?? true);
    if (Array.isArray(kwargs.step) && kwargs.step.length >= 2) {
      const lonStep = toFiniteNumber(kwargs.step[0]);
      const latStep = toFiniteNumber(kwargs.step[1]);
      if (Number.isFinite(lonStep) && Number.isFinite(latStep)) {
        this.graticuleStep = [
          Math.max(1, Math.min(90, lonStep)),
          Math.max(1, Math.min(90, latStep)),
        ];
      }
    }
    this.redraw();
  }

  private handleSetSphere(args: unknown[], kwargs: Record<string, unknown>): void {
    this.showSphere = Boolean(args[0] ?? kwargs.visible ?? true);
    if (typeof kwargs.fill === 'string') this.oceanColor = sanitizeCssColor(kwargs.fill);
    if (typeof kwargs.stroke === 'string') this.sphereStroke = sanitizeCssColor(kwargs.stroke);
    this.redraw();
  }

  private handleSetCenter(args: unknown[], kwargs: Record<string, unknown>): void {
    const lng = Number(args[0] ?? kwargs.lng ?? 0);
    const lat = Number(args[1] ?? kwargs.lat ?? 0);
    this.rotation = [-lng, -lat, this.rotation[2]];
    this.panOffset = [0, 0];
    this.redraw();
  }

  private handleSetZoom(args: unknown[], kwargs: Record<string, unknown>): void {
    const z = Number(args[0] ?? kwargs.zoom ?? 1);
    this.zoomScale = Math.max(0.5, Math.min(20, Math.pow(1.4, z - 1)));
    this.redraw();
  }

  private handleFlyTo(args: unknown[], kwargs: Record<string, unknown>): void {
    const lng = Number(args[0] ?? kwargs.lng ?? 0);
    const lat = Number(args[1] ?? kwargs.lat ?? 0);
    this.rotation = [-lng, -lat, this.rotation[2]];
    this.panOffset = [0, 0];
    if (kwargs.zoom !== undefined && kwargs.zoom !== null) {
      this.zoomScale = Math.max(0.5, Math.min(20, Math.pow(1.4, Number(kwargs.zoom) - 1)));
    }
    this.redraw();
  }

  private handleFitBounds(args: unknown[], kwargs: Record<string, unknown>): void {
    const b = (args[0] || kwargs.bounds) as number[] | undefined;
    if (!Array.isArray(b) || b.length < 4) return;
    const [w, s, e, n] = b.map(Number);
    const pad = toFiniteNumber(kwargs.padding);
    this.fitPadding = Number.isFinite(pad) && pad >= 0 ? pad : 16;
    this.fitLayerId = null;
    this.fitFeatureCollection = {
      type: 'FeatureCollection',
      features: [
        {
          type: 'Feature',
          properties: {},
          geometry: {
            type: 'Polygon',
            coordinates: [
              [
                [w, s],
                [w, n],
                [e, n],
                [e, s],
                [w, s],
              ],
            ],
          },
        },
      ],
    };
    this.zoomScale = 1.0;
    this.panOffset = [0, 0];
    this.redraw();
  }

  private normalizeFC(data: unknown): FeatureCollection {
    if (data && typeof data === 'object') {
      const obj = data as Record<string, unknown>;
      if (obj.type === 'FeatureCollection' && Array.isArray(obj.features)) {
        return rewindFeatureCollectionForD3(obj as unknown as FeatureCollection);
      }
      if (obj.type === 'Feature') {
        return rewindFeatureCollectionForD3({
          type: 'FeatureCollection',
          features: [obj as unknown as Feature],
        });
      }
      if (
        typeof obj.type === 'string' &&
        ('coordinates' in obj || (obj.type === 'GeometryCollection' && Array.isArray(obj.geometries)))
      ) {
        return rewindFeatureCollectionForD3({
          type: 'FeatureCollection',
          features: [{ type: 'Feature', properties: {}, geometry: obj as unknown as Feature['geometry'] }],
        });
      }
    }
    return { type: 'FeatureCollection', features: [] };
  }

  private handleAddGeoJSON(_args: unknown[], kwargs: Record<string, unknown>): void {
    const fc = this.normalizeFC(kwargs.data);
    const id = String(kwargs.name || kwargs.id || `geojson-${Date.now()}`);
    this.layers.set(id, {
      id,
      kind: 'geojson',
      fc,
      visible: kwargs.visible !== false,
      opacity: kwargs.opacity !== undefined ? Number(kwargs.opacity) : 0.9,
      fillColor: String(kwargs.color || '#60a5fa'),
      strokeColor: String(kwargs.strokeColor || '#1e3a8a'),
      strokeWidth: Number(kwargs.strokeWidth ?? 0.8),
      pointRadius: Number(kwargs.pointRadius ?? 4),
      tooltipFields: kwargs.tooltipProperties as string[] | boolean | undefined,
    });
    if (kwargs.fitBounds) {
      this.fitFeatureCollection = fc;
      this.fitLayerId = id;
      this.zoomScale = 1.0;
      this.panOffset = [0, 0];
    }
    this.refreshLayerControl();
    this.redraw();
  }

  private handleAddTopoJSON(_args: unknown[], kwargs: Record<string, unknown>): void {
    const topo = kwargs.topology as Topology | undefined;
    if (!topo || !topo.objects) return;
    const objName = String(kwargs.objectName || Object.keys(topo.objects)[0] || '');
    const geomObj = topo.objects[objName] as GeometryCollection | undefined;
    if (!geomObj) return;
    const fc = topojsonFeature(topo, geomObj) as unknown as FeatureCollection;
    this.handleAddGeoJSON([], { ...kwargs, data: fc, name: kwargs.name || objName });
  }

  private handleAddChoropleth(_args: unknown[], kwargs: Record<string, unknown>): void {
    const fc = this.normalizeFC(kwargs.data);
    const id = String(kwargs.name || kwargs.id || `choropleth-${Date.now()}`);
    const column = String(kwargs.column || '');
    const cmapKey = String(kwargs.cmap || 'viridis').toLowerCase();
    const ramp = getOwn(COLOR_RAMPS, cmapKey);
    const colors = Array.isArray(kwargs.colors)
      ? (kwargs.colors as string[])
      : ramp ?? COLOR_RAMPS.viridis;

    let minVal = Infinity;
    let maxVal = -Infinity;
    for (const f of fc.features) {
      const v = toFiniteNumber(f.properties?.[column]);
      if (Number.isFinite(v)) {
        if (v < minVal) minVal = v;
        if (v > maxVal) maxVal = v;
      }
    }
    if (!Number.isFinite(minVal)) {
      minVal = 0;
      maxVal = 1;
    }

    const autoLegendId = kwargs.legend !== false ? `__choropleth-${id}` : undefined;
    this.layers.set(id, {
      id,
      kind: 'choropleth',
      fc,
      visible: kwargs.visible !== false,
      opacity: kwargs.opacity !== undefined ? Number(kwargs.opacity) : 0.92,
      fillColor: '#60a5fa',
      strokeColor: String(kwargs.strokeColor || '#ffffff'),
      strokeWidth: Number(kwargs.strokeWidth ?? 0.7),
      pointRadius: 4,
      column,
      colors,
      minVal,
      maxVal,
      tooltipFields: kwargs.tooltipProperties as string[] | boolean | undefined,
      autoLegendId,
    });
    if (kwargs.fitBounds) {
      this.fitFeatureCollection = fc;
      this.fitLayerId = id;
      this.fitPadding = 16;
      this.zoomScale = 1.0;
      this.panOffset = [0, 0];
    }
    if (autoLegendId) {
      const span = Math.abs(maxVal - minVal);
      const decimals = span === 0 ? 1 : span < 0.1 ? 3 : span < 1 ? 2 : 1;
      const items = colors.map((c, i) => {
        const lo = minVal + ((maxVal - minVal) * i) / colors.length;
        const hi = minVal + ((maxVal - minVal) * (i + 1)) / colors.length;
        return { label: `${lo.toFixed(decimals)} - ${hi.toFixed(decimals)}`, color: c };
      });
      this.handleAddLegend([], {
        id: autoLegendId,
        title: String(kwargs.legendTitle || column || id),
        items,
        position: kwargs.legendPosition || 'bottom-right',
      });
    } else {
      this.handleRemoveLegend([], { id: `__choropleth-${id}` });
    }
    this.refreshLayerControl();
    this.redraw();
  }

  private handleAddBubbles(_args: unknown[], kwargs: Record<string, unknown>): void {
    const fc = this.normalizeFC(kwargs.data);
    const id = String(kwargs.name || kwargs.id || `bubbles-${Date.now()}`);
    const column = String(kwargs.column || '');
    let minVal = Infinity;
    let maxVal = -Infinity;
    for (const f of fc.features) {
      const v = toFiniteNumber(f.properties?.[column]);
      if (Number.isFinite(v)) {
        if (v < minVal) minVal = v;
        if (v > maxVal) maxVal = v;
      }
    }
    if (!Number.isFinite(minVal)) {
      minVal = 0;
      maxVal = 1;
    }
    this.layers.set(id, {
      id,
      kind: 'bubbles',
      fc,
      visible: kwargs.visible !== false,
      opacity: kwargs.opacity !== undefined ? Number(kwargs.opacity) : 0.78,
      fillColor: String(kwargs.color || '#ef4444'),
      strokeColor: String(kwargs.strokeColor || '#ffffff'),
      strokeWidth: Number(kwargs.strokeWidth ?? 1.0),
      pointRadius: 6,
      column,
      minVal,
      maxVal,
      minRadius: Number(kwargs.minRadius ?? 4),
      maxRadius: Number(kwargs.maxRadius ?? 28),
      tooltipFields: kwargs.tooltipProperties as string[] | boolean | undefined,
    });
    this.refreshLayerControl();
    this.redraw();
  }

  private handleAddMarker(_args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(kwargs.id || `marker-${Date.now()}`);
    this.markers.set(id, {
      id,
      lng: Number(kwargs.lng ?? 0),
      lat: Number(kwargs.lat ?? 0),
      color: String(kwargs.color || '#ef4444'),
      radius: Number(kwargs.radius ?? 5),
      label: String(kwargs.popup || kwargs.title || ''),
      visible: kwargs.visible !== false,
    });
    this.redraw();
  }

  private handleRemoveMarker(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(args[0] ?? kwargs.id ?? '');
    this.markers.delete(id);
    this.redraw();
  }

  private handleSetVisibility(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(args[0] ?? kwargs.id ?? kwargs.name ?? '');
    const visible = Boolean(args[1] ?? kwargs.visible ?? true);
    const lyr = this.layers.get(id);
    if (lyr) {
      lyr.visible = visible;
      this.refreshLayerControl();
      this.redraw();
      return;
    }
    const marker = this.markers.get(id);
    if (marker) {
      marker.visible = visible;
      this.redraw();
    }
  }

  private handleSetOpacity(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(args[0] ?? kwargs.id ?? kwargs.name ?? '');
    const opacity = Math.max(0, Math.min(1, Number(args[1] ?? kwargs.opacity ?? 1)));
    const lyr = this.layers.get(id);
    if (lyr) {
      lyr.opacity = opacity;
      this.refreshLayerControl();
      this.redraw();
      return;
    }
    const marker = this.markers.get(id);
    if (marker) {
      marker.opacity = opacity;
      this.redraw();
    }
  }

  private handleRemoveLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(args[0] ?? kwargs.id ?? kwargs.name ?? '');
    const existing = this.layers.get(id);
    this.layers.delete(id);
    if (this.fitLayerId === id) {
      this.fitFeatureCollection = null;
      this.fitLayerId = null;
    }
    if (existing?.autoLegendId) {
      this.handleRemoveLegend([], { id: existing.autoLegendId });
    }
    this.refreshLayerControl();
    this.redraw();
  }

  private handleAddLayerControl(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.mapContainer) return;
    this.handleRemoveLayerControl([], {});
    const pos = normalizeCornerPosition(kwargs.position, 'top-right');
    const collapsed = kwargs.collapsed !== undefined ? Boolean(kwargs.collapsed) : false;

    const lc = new AnymapLayerControl({
      title: 'Layers',
      position: pos,
      collapsed,
      theme: 'light',
      positioned: true,
      className: 'anymap-d3geo-layer-control',
      filterLayers: Array.isArray(kwargs.layers) ? (kwargs.layers as string[]) : undefined,
      onToggle: (id, visible) => {
        this.handleSetVisibility([id, visible], {});
      },
      onOpacityChange: (id, opacity) => {
        this.handleSetOpacity([id, opacity], {});
      },
      onZoomTo: (id) => {
        const lyr = this.layers.get(id);
        if (lyr) {
          this.fitFeatureCollection = lyr.fc;
          this.fitLayerId = lyr.id;
          this.zoomScale = 1.0;
          this.panOffset = [0, 0];
          this.redraw();
        }
      },
      onRemove: (id) => {
        this.handleRemoveLayer([id], {});
      },
      onReorder: (orderedIds) => {
        // UI topmost -> last rendered in SVG
        const renderOrder = [...orderedIds].reverse();
        const next = new globalThis.Map<string, VectorLayerRecord>();
        for (const id of renderOrder) {
          const rec = this.layers.get(id);
          if (rec) next.set(id, rec);
        }
        for (const [id, rec] of this.layers.entries()) {
          if (!next.has(id)) next.set(id, rec);
        }
        this.layers = next;
        this.refreshLayerControl();
        this.redraw();
      },
    });

    this.layerControl = lc;
    this.layerControlEl = lc.getElement();
    this.mapContainer.appendChild(this.layerControlEl);
    this.refreshLayerControl();
  }

  private handleRemoveLayerControl(_args: unknown[], _kwargs: Record<string, unknown>): void {
    if (this.layerControl) {
      this.layerControl.destroy();
      this.layerControl = null;
      this.layerControlEl = null;
    } else if (this.layerControlEl) {
      this.layerControlEl.remove();
      this.layerControlEl = null;
    }
  }

  private d3LayerMeta(layer: VectorLayerRecord): { symbol: LayerSymbolKind; badge: string; color?: string } {
    if (layer.kind === 'bubbles') {
      return { symbol: 'point', badge: 'Bubbles', color: layer.fillColor };
    }
    if (layer.kind === 'choropleth') {
      const midColor = layer.colors?.[Math.floor((layer.colors?.length ?? 0) / 2)] || layer.fillColor;
      return { symbol: 'polygon', badge: 'Choropleth', color: midColor };
    }
    return { symbol: 'vector', badge: 'GeoJSON', color: layer.fillColor };
  }

  private refreshLayerControl(): void {
    if (!this.layerControl) return;
    const entries: LayerControlEntry[] = Array.from(this.layers.values())
      .reverse()
      .map((layer) => {
        const meta = this.d3LayerMeta(layer);
        return {
          id: layer.id,
          label: layer.id,
          visible: layer.visible,
          opacity: layer.opacity,
          hasOpacity: true,
          badge: meta.badge,
          symbol: meta.symbol,
          color: meta.color,
          group: 'layer' as const,
          zoomable: true,
          removable: true,
        };
      });
    this.layerControl.update(entries);
  }

  private handleAddLegend(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.mapContainer) return;
    const id = String(kwargs.id || 'legend');
    this.handleRemoveLegend([], { id });
    const pos = normalizeCornerPosition(kwargs.position, 'bottom-right');
    const titleText = String(kwargs.title || 'Legend');
    const items = (kwargs.items as Array<{ label: string; color: string }>) || [];

    const el = createLegendPanel({
      title: titleText,
      items,
      className: 'anymap-legend anymap-d3geo-legend',
      styleText: CORNER_POSITION_STYLES[pos],
      titleClassName: 'anymap-d3geo-panel-title',
      rowClassName: 'anymap-d3geo-legend-item',
      swatchClassName: 'anymap-d3geo-swatch',
      defaultColor: '#60a5fa',
    });

    this.mapContainer.appendChild(el);
    this.legendElements.set(id, el);
  }

  private handleRemoveLegend(_args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(kwargs.id || 'legend');
    const el = this.legendElements.get(id);
    if (el) {
      el.remove();
      this.legendElements.delete(id);
    }
  }

  destroy(): void {
    this.isDestroyed = true;
    if (this.rafId !== null && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
    if (this.svgSyncTimer !== null) {
      clearTimeout(this.svgSyncTimer);
      this.svgSyncTimer = null;
    }
    this.lastHoveredFeature = null;
    this.removeModelListeners();
    this.resizeObserver?.disconnect();
    this.resizeObserver = null;
    this.layers.clear();
    this.markers.clear();
    this.handleRemoveLayerControl([], {});
    for (const el of this.legendElements.values()) el.remove();
    this.legendElements.clear();
    this.tooltipEl?.remove();
    this.tooltipEl = null;
    if (this.map) {
      this.map.remove();
      this.map = null;
    }
    if (this.mapContainer) {
      this.mapContainer.remove();
      this.mapContainer = null;
    }
  }
}
