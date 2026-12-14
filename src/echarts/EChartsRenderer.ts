/**
 * Apache ECharts geographic & thematic map renderer (tree-shaken echarts/core).
 */

import * as echarts from 'echarts/core';
import {
  MapChart,
  LinesChart,
  EffectScatterChart,
  ScatterChart,
  HeatmapChart,
} from 'echarts/charts';
import {
  GeoComponent,
  TooltipComponent,
  VisualMapComponent,
  TitleComponent,
  LegendComponent,
  ToolboxComponent,
} from 'echarts/components';
import { CanvasRenderer, SVGRenderer } from 'echarts/renderers';
import type { ECharts, EChartsCoreOption } from 'echarts/core';
import { BaseMapRenderer } from '../core/BaseMapRenderer';
import {
  AnymapLayerControl,
  type LayerControlEntry,
  type LayerSymbolKind,
} from '../core/LayerControl';
import {
  createLegendPanel,
  normalizeCornerPosition,
} from '../core/overlayUi';
import { getColorRamp } from '../utils/colors';
import { escapeHtml, sanitizeCssColor } from '../utils/html';
import type { MapWidgetModel } from '../types/anywidget';
import './echarts.css';

echarts.use([
  MapChart,
  LinesChart,
  EffectScatterChart,
  ScatterChart,
  HeatmapChart,
  GeoComponent,
  TooltipComponent,
  VisualMapComponent,
  TitleComponent,
  LegendComponent,
  ToolboxComponent,
  CanvasRenderer,
  SVGRenderer,
]);

export type EChartsThemeName = 'dark' | 'light';
export type EChartsRendererMode = 'canvas' | 'svg';

let echartsInstanceCounter = 0;

interface LayerRecord {
  id: string;
  kind: 'choropleth' | 'flow_lines' | 'effect_scatter' | 'scatter' | 'heatmap' | 'geojson';
  visible: boolean;
  opacity?: number;
  mapName?: string;
  series: Record<string, unknown>;
  visualMap?: Record<string, unknown>;
  companionIds?: string[];
  hiddenFromControl?: boolean;
  customBorderColor?: string;
}

interface MarkerItem {
  id: string;
  lng: number;
  lat: number;
  title: string;
  popup: string;
  color: string;
  size: number;
  visible: boolean;
  opacity?: number;
}

interface LegendItem {
  label: string;
  color: string;
}

interface LegendConfig {
  id: string;
  title: string;
  items: LegendItem[];
  position: string;
}

interface GeoJsonGeometryLike {
  type?: string;
  coordinates?: unknown;
  geometries?: GeoJsonGeometryLike[];
}

interface GeoJsonFeatureLike {
  type?: string;
  id?: string | number;
  properties?: Record<string, unknown> | null;
  geometry?: GeoJsonGeometryLike | null;
}

interface GeoJsonCollectionLike {
  type?: string;
  features?: GeoJsonFeatureLike[];
}

function computeGeoJsonBounds(
  fc: GeoJsonCollectionLike
): [number, number, number, number] | null {
  let minLng = Infinity;
  let minLat = Infinity;
  let maxLng = -Infinity;
  let maxLat = -Infinity;

  const visitCoords = (coords: unknown): void => {
    if (!Array.isArray(coords) || coords.length === 0) return;
    if (typeof coords[0] === 'number' && typeof coords[1] === 'number') {
      const lng = coords[0];
      const lat = coords[1];
      if (Number.isFinite(lng) && Number.isFinite(lat)) {
        if (lng < minLng) minLng = lng;
        if (lng > maxLng) maxLng = lng;
        if (lat < minLat) minLat = lat;
        if (lat > maxLat) maxLat = lat;
      }
      return;
    }
    for (const child of coords) {
      visitCoords(child);
    }
  };

  const visitGeom = (geom: GeoJsonGeometryLike | null | undefined): void => {
    if (!geom || typeof geom !== 'object') return;
    if (geom.type === 'GeometryCollection' && Array.isArray(geom.geometries)) {
      for (const child of geom.geometries) {
        visitGeom(child);
      }
    } else if (geom.coordinates !== undefined) {
      visitCoords(geom.coordinates);
    }
  };

  for (const feat of fc.features || []) {
    visitGeom(feat?.geometry);
  }
  if (!Number.isFinite(minLng) || !Number.isFinite(minLat)) return null;
  return [minLng, minLat, maxLng, maxLat];
}

export const ECHARTS_COLOR_SCALES: Record<string, string[]> = {
  viridis: ['#440154', '#3b528b', '#21918c', '#5ec962', '#fde725'],
  plasma: ['#0d0887', '#7e03a8', '#cc4778', '#f89540', '#f0f921'],
  blues: ['#eff6ff', '#bfdbfe', '#60a5fa', '#2563eb', '#1e3a8a'],
  reds: ['#fef2f2', '#fecaca', '#f87171', '#dc2626', '#7f1d1d'],
  greens: ['#f0fdf4', '#bbf7d0', '#4ade80', '#16a34a', '#14532d'],
  ylorrd: ['#ffffcc', '#fed976', '#fd8d3c', '#e31a1c', '#800026'],
  spectral: ['#3288bd', '#66c2a5', '#fee08b', '#f46d43', '#d53e4f'],
  teal: ['#0f172a', '#155e75', '#0891b2', '#22d3ee', '#cffafe'],
};

const FALLBACK_WORLD_BOUNDS_GEOJSON: GeoJsonCollectionLike = {
  type: 'FeatureCollection',
  features: [
    {
      type: 'Feature',
      properties: { name: 'World' },
      geometry: {
        type: 'Polygon',
        coordinates: [
          [
            [-180, -60],
            [180, -60],
            [180, 80],
            [-180, 80],
            [-180, -60],
          ],
        ],
      },
    },
  ],
};

function resolveColorScale(cmap: unknown, colors: unknown): string[] {
  if (Array.isArray(colors) && colors.length >= 2) {
    return colors.map((c) => sanitizeCssColor(c, '#38bdf8'));
  }
  return getColorRamp(cmap, 'viridis', ECHARTS_COLOR_SCALES);
}

function toStrictFiniteNumber(value: unknown): number {
  if (value === null || value === undefined || typeof value === 'boolean') return NaN;
  if (typeof value === 'string' && value.trim() === '') return NaN;
  const n = Number(value);
  return Number.isFinite(n) ? n : NaN;
}

function normalizeGeoJsonForECharts(
  fc: GeoJsonCollectionLike,
  nameColumn = 'name'
): GeoJsonCollectionLike {
  const features = Array.isArray(fc.features) ? fc.features : [];
  const normalized: GeoJsonFeatureLike[] = features.map((f, idx) => {
    const props = f && typeof f.properties === 'object' && f.properties ? { ...f.properties } : {};
    const rawName =
      props[nameColumn] ??
      props.name ??
      props.NAME ??
      props.ADMIN ??
      props.admin ??
      f.id ??
      `Feature ${idx + 1}`;
    props.name = String(rawName);
    return {
      ...f,
      properties: props,
    };
  });
  return {
    type: 'FeatureCollection',
    features: normalized,
  };
}

function parseCoordsPair(item: Record<string, unknown>): [number, number] | null {
  if (Array.isArray(item.value) && item.value.length >= 2) {
    const lng = toStrictFiniteNumber(item.value[0]);
    const lat = toStrictFiniteNumber(item.value[1]);
    if (Number.isFinite(lng) && Number.isFinite(lat)) return [lng, lat];
    return null;
  }
  const lng = toStrictFiniteNumber(item.lng ?? item.lon ?? item.longitude);
  const lat = toStrictFiniteNumber(item.lat ?? item.latitude);
  if (Number.isFinite(lng) && Number.isFinite(lat)) return [lng, lat];
  return null;
}

export class EChartsRenderer extends BaseMapRenderer<ECharts> {
  private readonly instancePrefix: string;
  private rootEl: HTMLDivElement | null = null;
  private canvasEl: HTMLDivElement | null = null;
  private resizeObserver: ResizeObserver | null = null;
  private registeredMaps = new Map<string, string>();
  private mapAspectScales = new Map<string, number>();
  private mapBounds = new Map<string, [number, number, number, number]>();
  private layers = new Map<string, LayerRecord>();
  private layerOrder: string[] = [];
  private markers = new Map<string, MarkerItem>();
  private legends = new Map<string, LegendConfig>();
  private legendEls = new Map<string, HTMLDivElement>();
  private layerControl: AnymapLayerControl | null = null;
  private layerControlEl: HTMLDivElement | null = null;

  private activeMapName = '';
  private theme: EChartsThemeName = 'dark';
  private rendererMode: EChartsRendererMode = 'canvas';
  private backgroundColor = '';
  private roam: boolean | 'scale' | 'move' = true;
  private titleText = '';
  private subtitleText = '';
  private areaColor = '';
  private borderColor = '';
  private emphasisColor = '';
  private toolboxConfig: { saveAsImage: boolean; restore: boolean } | null = null;
  private customOption: Record<string, unknown> | null = null;
  private rawReplaceOption: Record<string, unknown> | null = null;
  private rawReplaceMode = false;
  private georoamRafId: number | null = null;
  private currentCenter: [number, number] | null = null;
  private currentZoom = 1.15;

  constructor(model: MapWidgetModel, el: HTMLElement) {
    super(model, el);
    echartsInstanceCounter += 1;
    this.instancePrefix = `anymap_ec_${echartsInstanceCounter}_`;
    this.registerMethodHandlers();
  }

  private toRegistryName(name: string): string {
    return `${this.instancePrefix}${name}`;
  }

  private ensureFallbackGeoMap(): void {
    if (this.activeMapName && this.registeredMaps.has(this.activeMapName)) return;
    const fallbackName = '__default_bounds';
    const regName = this.toRegistryName(fallbackName);
    echarts.registerMap(
      regName,
      FALLBACK_WORLD_BOUNDS_GEOJSON as unknown as Parameters<typeof echarts.registerMap>[1]
    );
    this.registeredMaps.set(fallbackName, regName);
    this.mapAspectScales.set(fallbackName, 0.75);
    this.mapBounds.set(fallbackName, [-180, -60, 180, 80]);
    this.activeMapName = fallbackName;
  }

  private registerMethodHandlers(): void {
    this.registerMethod('registerMap', (_args, kwargs) => this.handleRegisterMap(kwargs));
    this.registerMethod('addChoropleth', (_args, kwargs) => this.handleAddChoropleth(kwargs));
    this.registerMethod('addFlowLines', (_args, kwargs) => this.handleAddFlowLines(kwargs));
    this.registerMethod('addEffectScatter', (_args, kwargs) => this.handleAddEffectScatter(kwargs));
    this.registerMethod('addScatter', (_args, kwargs) => this.handleAddScatter(kwargs));
    this.registerMethod('addHeatmap', (_args, kwargs) => this.handleAddHeatmap(kwargs));
    this.registerMethod('addGeoJSON', (_args, kwargs) => this.handleAddGeoJSON(kwargs));
    this.registerMethod('addSvgMap', (_args, kwargs) => this.handleAddSvgMap(kwargs));
    this.registerMethod('addMarker', (_args, kwargs) => this.handleAddMarker(kwargs));
    this.registerMethod('removeMarker', (args) => this.handleRemoveMarker(String(args[0] ?? '')));
    this.registerMethod('setVisibility', (args) =>
      this.handleSetVisibility(String(args[0] ?? ''), Boolean(args[1]))
    );
    this.registerMethod('setOpacity', (args) =>
      this.handleSetOpacity(String(args[0] ?? ''), Number(args[1]))
    );
    this.registerMethod('removeLayer', (args) => this.handleRemoveLayer(String(args[0] ?? '')));
    this.registerMethod('setTheme', (args, kwargs) =>
      this.handleSetTheme(String(kwargs.theme ?? args[0] ?? 'dark'))
    );
    this.registerMethod('setTitle', (_args, kwargs) => this.handleSetTitle(kwargs));
    this.registerMethod('addToolbox', (_args, kwargs) => this.handleAddToolbox(kwargs));
    this.registerMethod('addLayerControl', (_args, kwargs) =>
      this.handleAddLayerControl(kwargs)
    );
    this.registerMethod('removeLayerControl', () => this.handleRemoveLayerControl());
    this.registerMethod('addLegend', (_args, kwargs) => this.handleAddLegend(kwargs));
    this.registerMethod('setOption', (_args, kwargs) => this.handleSetOption(kwargs));
    this.registerMethod('flyTo', (args, kwargs) => this.handleFlyTo(args, kwargs));
    this.registerMethod('fitBounds', (args, kwargs) => this.handleFitBounds(args, kwargs));
    this.registerMethod('setCenter', (args) => {
      const lng = toStrictFiniteNumber(args[0]);
      const lat = toStrictFiniteNumber(args[1]);
      if (Number.isFinite(lng) && Number.isFinite(lat)) {
        this.rawReplaceMode = false;
        this.currentCenter = [lng, lat];
        this.renderOption();
      }
    });
    this.registerMethod('setZoom', (args) => {
      const z = toStrictFiniteNumber(args[0]);
      if (Number.isFinite(z) && z > 0) {
        this.rawReplaceMode = false;
        this.currentZoom = z;
        this.renderOption();
      }
    });
  }

  async initialize(): Promise<void> {
    this.createMapContainer();
    const themeVal = String(this.model.get('theme') || 'dark').toLowerCase();
    this.theme = themeVal === 'light' ? 'light' : 'dark';
    const rendererVal = String(this.model.get('renderer') || 'canvas').toLowerCase();
    this.rendererMode = rendererVal === 'svg' ? 'svg' : 'canvas';
    this.backgroundColor = String(this.model.get('background_color') || '');
    const roamVal = this.model.get('roam');
    if (roamVal === false || roamVal === 'scale' || roamVal === 'move' || roamVal === true) {
      this.roam = roamVal;
    }
    this.titleText = String(this.model.get('title_text') || '');
    this.subtitleText = String(this.model.get('subtitle_text') || '');
    this.activeMapName = String(this.model.get('map_name') || '').trim();
    const centerVal = this.model.get('center');
    if (Array.isArray(centerVal) && centerVal.length >= 2) {
      const lng = toStrictFiniteNumber(centerVal[0]);
      const lat = toStrictFiniteNumber(centerVal[1]);
      if (Number.isFinite(lng) && Number.isFinite(lat) && (lng !== 0 || lat !== 0)) {
        this.currentCenter = [lng, lat];
      }
    }
    const zoomVal = toStrictFiniteNumber(this.model.get('zoom'));
    if (Number.isFinite(zoomVal) && zoomVal > 0) {
      this.currentZoom = zoomVal;
    }

    this.rootEl = document.createElement('div');
    this.rootEl.className = 'anymap-echarts-root';
    this.rootEl.dataset.theme = this.theme;
    this.rootEl.style.background = this.resolveBackground();

    this.canvasEl = document.createElement('div');
    this.canvasEl.className = 'anymap-echarts-canvas';
    this.rootEl.appendChild(this.canvasEl);
    this.mapContainer?.appendChild(this.rootEl);

    this.map = this.createMap();
    this.setupModelListeners();
    this.setupResizeObserver();
    this.isMapReady = true;
    this.processJsCalls();
    this.processPendingCalls();
    this.renderOption();
    this.sendEvent('ready', { backend: 'echarts', renderer: this.rendererMode });
  }

  protected createMap(): ECharts {
    if (!this.canvasEl) {
      throw new Error('ECharts canvas container was not initialized.');
    }
    const chart = echarts.init(this.canvasEl, undefined, {
      renderer: this.rendererMode,
    });
    chart.on('click', (params: Record<string, unknown>) => {
      const val = params.value;
      let lngLat: [number, number] | null = null;
      if (Array.isArray(val) && val.length >= 2) {
        const lng = toStrictFiniteNumber(val[0]);
        const lat = toStrictFiniteNumber(val[1]);
        if (Number.isFinite(lng) && Number.isFinite(lat)) {
          lngLat = [lng, lat];
        }
      }
      this.sendEvent('click', {
        lngLat,
        name: params.name ?? '',
        seriesName: params.seriesName ?? '',
        seriesType: params.seriesType ?? '',
        value: val ?? null,
      });
    });
    chart.on('georoam', () => {
      if (this.georoamRafId !== null) return;
      const schedule =
        typeof requestAnimationFrame === 'function'
          ? requestAnimationFrame
          : (fn: () => void) => {
              fn();
              return 0;
            };
      this.georoamRafId = schedule(() => {
        this.georoamRafId = null;
        this.syncCameraFromChart();
      });
    });
    return chart;
  }

  private syncCameraFromChart(): void {
    if (!this.map || typeof this.map.getOption !== 'function') return;
    try {
      const opt = this.map.getOption() as Record<string, unknown> | undefined;
      const geos = Array.isArray(opt?.geo) ? (opt.geo as Array<Record<string, unknown>>) : [];
      const firstGeo = geos[0];
      if (!firstGeo) return;
      if (Array.isArray(firstGeo.center) && firstGeo.center.length >= 2) {
        const lng = toStrictFiniteNumber(firstGeo.center[0]);
        const lat = toStrictFiniteNumber(firstGeo.center[1]);
        if (Number.isFinite(lng) && Number.isFinite(lat)) {
          this.currentCenter = [lng, lat];
        }
      }
      const z = toStrictFiniteNumber(firstGeo.zoom);
      if (Number.isFinite(z) && z > 0) {
        this.currentZoom = z;
      }
    } catch {
      // ignore if chart has no geo component yet
    }
  }

  private setupResizeObserver(): void {
    if (!this.rootEl || typeof ResizeObserver === 'undefined') return;
    this.resizeObserver = new ResizeObserver(() => {
      this.map?.resize();
    });
    this.resizeObserver.observe(this.rootEl);
  }

  protected onCenterChange(): void {
    const center = this.model.get('center');
    if (Array.isArray(center) && center.length >= 2) {
      const lng = toStrictFiniteNumber(center[0]);
      const lat = toStrictFiniteNumber(center[1]);
      if (Number.isFinite(lng) && Number.isFinite(lat)) {
        this.rawReplaceMode = false;
        this.currentCenter = [lng, lat];
        this.renderOption();
      }
    }
  }

  protected onZoomChange(): void {
    const z = toStrictFiniteNumber(this.model.get('zoom'));
    if (Number.isFinite(z) && z > 0) {
      this.rawReplaceMode = false;
      this.currentZoom = z;
      this.renderOption();
    }
  }

  protected onStyleChange(): void {
    const s = String(this.model.get('style') || '').toLowerCase();
    if (s === 'dark' || s === 'light') {
      this.handleSetTheme(s);
    }
  }

  private resolveBackground(): string {
    if (this.backgroundColor) {
      return sanitizeCssColor(this.backgroundColor, this.theme === 'dark' ? '#0b1120' : '#f8fafc');
    }
    return this.theme === 'dark' ? '#0b1120' : '#f8fafc';
  }

  private handleRegisterMap(kwargs: Record<string, unknown>): void {
    const name = String(kwargs.name || '').trim();
    if (!name) return;
    const regName = this.toRegistryName(name);
    const svg = typeof kwargs.svg === 'string' ? kwargs.svg : null;
    const geoJson = kwargs.geoJson as GeoJsonCollectionLike | undefined;
    const specialAreas = kwargs.specialAreas as
      | Record<string, { left: number; top: number; width: number }>
      | undefined;

    if (svg) {
      echarts.registerMap(regName, { svg });
      this.registeredMaps.set(name, regName);
      this.mapAspectScales.set(name, 1.0);
      this.mapBounds.delete(name);
    } else if (geoJson && typeof geoJson === 'object') {
      const nameCol = String(kwargs.nameColumn || 'name');
      const normalized = normalizeGeoJsonForECharts(geoJson, nameCol);
      echarts.registerMap(
        regName,
        normalized as unknown as Parameters<typeof echarts.registerMap>[1],
        specialAreas
      );
      this.registeredMaps.set(name, regName);
      const b = computeGeoJsonBounds(normalized);
      if (b) {
        this.mapBounds.set(name, b);
      }
    }

    if (typeof kwargs.aspectScale === 'number' && Number.isFinite(kwargs.aspectScale)) {
      this.mapAspectScales.set(name, kwargs.aspectScale);
    }
    if (!this.activeMapName || kwargs.setActive !== false) {
      this.activeMapName = name;
    }
    this.rawReplaceMode = false;
    this.renderOption();
  }

  private handleAddChoropleth(kwargs: Record<string, unknown>): void {
    const id = String(kwargs.name || `choropleth-${this.layers.size + 1}`);
    const mapName = String(kwargs.mapName || this.activeMapName || `${id}_map`).trim();
    const regName = this.toRegistryName(mapName);
    const nameColumn = String(kwargs.nameColumn || 'name');
    const valueColumn = String(kwargs.valueColumn || 'value');
    const geoJson = kwargs.geoJson as GeoJsonCollectionLike | undefined;

    let items: Array<{ name: string; value: number }> = [];
    if (geoJson && typeof geoJson === 'object' && Array.isArray(geoJson.features)) {
      const normalized = normalizeGeoJsonForECharts(geoJson, nameColumn);
      echarts.registerMap(
        regName,
        normalized as unknown as Parameters<typeof echarts.registerMap>[1]
      );
      this.registeredMaps.set(mapName, regName);
      const b = computeGeoJsonBounds(normalized);
      if (b) {
        this.mapBounds.set(mapName, b);
      }
      this.activeMapName = mapName;

      for (const feat of normalized.features || []) {
        const props = feat.properties || {};
        const regionName = String(props.name ?? '');
        const num = toStrictFiniteNumber(props[valueColumn]);
        if (regionName && Number.isFinite(num)) {
          items.push({ name: regionName, value: num });
        }
      }
    }

    if (Array.isArray(kwargs.data)) {
      items = [];
      for (const row of kwargs.data as Array<Record<string, unknown>>) {
        if (!row || typeof row !== 'object') continue;
        const regionName = String(row.name ?? '');
        const num = toStrictFiniteNumber(row.value);
        if (regionName && Number.isFinite(num)) {
          items.push({ name: regionName, value: num });
        }
      }
    }

    if (!this.activeMapName && this.registeredMaps.has(mapName)) {
      this.activeMapName = mapName;
    }

    let computedMin = Infinity;
    let computedMax = -Infinity;
    for (const d of items) {
      if (d.value < computedMin) computedMin = d.value;
      if (d.value > computedMax) computedMax = d.value;
    }
    if (!Number.isFinite(computedMin)) {
      computedMin = 0;
      computedMax = 100;
    }
    const minVal =
      typeof kwargs.minVal === 'number' && Number.isFinite(kwargs.minVal)
        ? kwargs.minVal
        : computedMin;
    const maxVal =
      typeof kwargs.maxVal === 'number' && Number.isFinite(kwargs.maxVal)
        ? kwargs.maxVal
        : computedMax === minVal
          ? minVal + 1
          : computedMax;

    const scale = resolveColorScale(kwargs.cmap, kwargs.colors);
    const customBorder =
      typeof kwargs.borderColor === 'string' && kwargs.borderColor.trim()
        ? sanitizeCssColor(kwargs.borderColor, '#475569')
        : undefined;
    const emphasisCol = sanitizeCssColor(kwargs.emphasisColor, '#f59e0b');
    const showLabels = Boolean(kwargs.showLabels);
    const visible = kwargs.visible !== false;

    const series: Record<string, unknown> = {
      id,
      name: id,
      type: 'map',
      selectedMode: false,
      label: {
        show: showLabels,
        fontSize: 10,
      },
      itemStyle: {
        borderWidth: 0.7,
      },
      emphasis: {
        label: { show: true, color: '#ffffff' },
        itemStyle: { areaColor: emphasisCol },
      },
      data: items,
    };

    let visualMap: Record<string, unknown> | undefined;
    if (kwargs.visualMap !== false) {
      const pos = String(kwargs.visualMapPosition || 'left');
      const isRight = pos === 'right';
      const title = String(kwargs.visualMapTitle || valueColumn || '');
      visualMap = {
        min: minVal,
        max: maxVal,
        calculable: true,
        left: isRight ? undefined : 16,
        right: isRight ? 16 : undefined,
        bottom: 20,
        text: title ? [title, ''] : ['High', 'Low'],
        inRange: { color: scale },
      };
    }

    this.rawReplaceMode = false;
    this.upsertLayer({
      id,
      kind: 'choropleth',
      visible,
      mapName,
      series,
      visualMap,
      customBorderColor: customBorder,
    });
    this.renderOption();
  }

  private handleAddFlowLines(kwargs: Record<string, unknown>): void {
    this.ensureFallbackGeoMap();
    const id = String(kwargs.name || `flows-${this.layers.size + 1}`);
    const rawData = Array.isArray(kwargs.data) ? (kwargs.data as Array<Record<string, unknown>>) : [];
    const color = sanitizeCssColor(kwargs.color, '#38bdf8');
    const effectColor = sanitizeCssColor(kwargs.effectColor, '#ffffff');
    const width = Number.isFinite(toStrictFiniteNumber(kwargs.width)) ? Number(kwargs.width) : 1.8;
    const opacity = Number.isFinite(toStrictFiniteNumber(kwargs.opacity))
      ? Number(kwargs.opacity)
      : 0.72;
    const curveness = Number.isFinite(toStrictFiniteNumber(kwargs.curveness))
      ? Number(kwargs.curveness)
      : 0.25;
    const showEffect = kwargs.effect !== false;
    const period = Number.isFinite(toStrictFiniteNumber(kwargs.effectPeriod))
      ? Number(kwargs.effectPeriod)
      : 4.0;
    const trailLength = Number.isFinite(toStrictFiniteNumber(kwargs.trailLength))
      ? Number(kwargs.trailLength)
      : 0.25;
    const symbolSize = Number.isFinite(toStrictFiniteNumber(kwargs.effectSymbolSize))
      ? Number(kwargs.effectSymbolSize)
      : 6;
    const symbol = String(kwargs.effectSymbol || 'arrow');

    let isPolyline = Boolean(kwargs.polyline);
    const lineItems: Array<Record<string, unknown>> = [];
    for (const row of rawData) {
      if (!row || typeof row !== 'object') continue;
      let coords: Array<[number, number]> | null = null;
      if (Array.isArray(row.coords) && row.coords.length >= 2) {
        const parsed: Array<[number, number]> = [];
        for (const pt of row.coords) {
          if (Array.isArray(pt) && pt.length >= 2) {
            const x = toStrictFiniteNumber(pt[0]);
            const y = toStrictFiniteNumber(pt[1]);
            if (Number.isFinite(x) && Number.isFinite(y)) parsed.push([x, y]);
          }
        }
        if (parsed.length >= 2) {
          coords = parsed;
          if (parsed.length > 2) isPolyline = true;
        }
      } else if (Array.isArray(row.from) && Array.isArray(row.to)) {
        const x1 = toStrictFiniteNumber(row.from[0]);
        const y1 = toStrictFiniteNumber(row.from[1]);
        const x2 = toStrictFiniteNumber(row.to[0]);
        const y2 = toStrictFiniteNumber(row.to[1]);
        if ([x1, y1, x2, y2].every(Number.isFinite)) {
          coords = [
            [x1, y1],
            [x2, y2],
          ];
        }
      } else {
        const x1 = toStrictFiniteNumber(row.startLng);
        const y1 = toStrictFiniteNumber(row.startLat);
        const x2 = toStrictFiniteNumber(row.endLng);
        const y2 = toStrictFiniteNumber(row.endLat);
        if ([x1, y1, x2, y2].every(Number.isFinite)) {
          coords = [
            [x1, y1],
            [x2, y2],
          ];
        }
      }
      if (!coords) continue;
      const item: Record<string, unknown> = {
        coords,
        fromName: String(row.fromName ?? row.from_name ?? ''),
        toName: String(row.toName ?? row.to_name ?? ''),
        name:
          String(row.name ?? '') ||
          (row.fromName && row.toName ? `${row.fromName} -> ${row.toName}` : ''),
        value: row.value ?? null,
      };
      if (typeof row.color === 'string') {
        item.lineStyle = { color: sanitizeCssColor(row.color, color) };
      }
      lineItems.push(item);
    }

    const series: Record<string, unknown> = {
      id,
      name: id,
      type: 'lines',
      coordinateSystem: 'geo',
      geoIndex: 0,
      polyline: isPolyline,
      zlevel: 2,
      effect: showEffect
        ? {
            show: true,
            period,
            trailLength,
            color: effectColor,
            symbol,
            symbolSize,
          }
        : { show: false },
      lineStyle: {
        color,
        width,
        opacity,
        curveness: isPolyline ? 0 : curveness,
      },
      data: lineItems,
    };

    this.rawReplaceMode = false;
    this.upsertLayer({
      id,
      kind: 'flow_lines',
      visible: kwargs.visible !== false,
      series,
      hiddenFromControl: Boolean(kwargs.__hiddenFromControl),
    });
    this.renderOption();
  }

  private handleAddEffectScatter(kwargs: Record<string, unknown>): void {
    this.ensureFallbackGeoMap();
    const id = String(kwargs.name || `hubs-${this.layers.size + 1}`);
    const rawData = Array.isArray(kwargs.data) ? (kwargs.data as Array<Record<string, unknown>>) : [];
    const color = sanitizeCssColor(kwargs.color, '#f472b6');
    const symbolSize = Number.isFinite(toStrictFiniteNumber(kwargs.symbolSize))
      ? Number(kwargs.symbolSize)
      : 12;
    const rippleScale = Number.isFinite(toStrictFiniteNumber(kwargs.rippleScale))
      ? Number(kwargs.rippleScale)
      : 4.0;
    const ripplePeriod = Number.isFinite(toStrictFiniteNumber(kwargs.ripplePeriod))
      ? Number(kwargs.ripplePeriod)
      : 4.0;
    const brushType = kwargs.brushType === 'fill' ? 'fill' : 'stroke';
    const showLabels = kwargs.showLabels !== false;
    const labelPosition = String(kwargs.labelPosition || 'right');

    const pts = rawData
      .map((row) => {
        if (!row || typeof row !== 'object') return null;
        const pair = parseCoordsPair(row);
        if (!pair) return null;
        const val = row.metric ?? row.magnitude ?? (Array.isArray(row.value) ? row.value[2] : row.value);
        const item: Record<string, unknown> = {
          name: String(row.name ?? row.label ?? ''),
          value: val !== undefined && val !== null ? [pair[0], pair[1], val] : [pair[0], pair[1]],
        };
        if (typeof row.color === 'string') {
          item.itemStyle = { color: sanitizeCssColor(row.color, color) };
        }
        if (typeof row.size === 'number' && Number.isFinite(row.size)) {
          item.symbolSize = row.size;
        }
        return item;
      })
      .filter((x): x is Record<string, unknown> => x !== null);

    const series: Record<string, unknown> = {
      id,
      name: id,
      type: 'effectScatter',
      coordinateSystem: 'geo',
      geoIndex: 0,
      zlevel: 3,
      showEffectOn: 'render',
      rippleEffect: {
        brushType,
        scale: rippleScale,
        period: ripplePeriod,
      },
      symbolSize,
      itemStyle: {
        color,
        shadowBlur: 10,
        shadowColor: color,
      },
      label: {
        show: showLabels,
        formatter: '{b}',
        position: labelPosition,
        fontSize: 11,
        fontWeight: 500,
      },
      data: pts,
    };

    this.rawReplaceMode = false;
    this.upsertLayer({
      id,
      kind: 'effect_scatter',
      visible: kwargs.visible !== false,
      series,
    });
    this.renderOption();
  }

  private handleAddScatter(kwargs: Record<string, unknown>): void {
    this.ensureFallbackGeoMap();
    const id = String(kwargs.name || `scatter-${this.layers.size + 1}`);
    const rawData = Array.isArray(kwargs.data) ? (kwargs.data as Array<Record<string, unknown>>) : [];
    const color = sanitizeCssColor(kwargs.color, '#38bdf8');
    const symbol = String(kwargs.symbol || 'circle');
    const symbolSize = Number.isFinite(toStrictFiniteNumber(kwargs.symbolSize))
      ? Number(kwargs.symbolSize)
      : 10;
    const opacity = Number.isFinite(toStrictFiniteNumber(kwargs.opacity))
      ? Number(kwargs.opacity)
      : 0.88;
    const showLabels = Boolean(kwargs.showLabels);

    const pts = rawData
      .map((row) => {
        if (!row || typeof row !== 'object') return null;
        const pair = parseCoordsPair(row);
        if (!pair) return null;
        const val = row.metric ?? (Array.isArray(row.value) ? row.value[2] : row.value);
        const item: Record<string, unknown> = {
          name: String(row.name ?? row.label ?? ''),
          value: val !== undefined && val !== null ? [pair[0], pair[1], val] : [pair[0], pair[1]],
        };
        if (typeof row.color === 'string') {
          item.itemStyle = { color: sanitizeCssColor(row.color, color) };
        }
        if (typeof row.size === 'number' && Number.isFinite(row.size)) {
          item.symbolSize = row.size;
        }
        return item;
      })
      .filter((x): x is Record<string, unknown> => x !== null);

    const series: Record<string, unknown> = {
      id,
      name: id,
      type: 'scatter',
      coordinateSystem: 'geo',
      geoIndex: 0,
      zlevel: 2,
      symbol,
      symbolSize,
      itemStyle: { color, opacity },
      label: {
        show: showLabels,
        formatter: '{b}',
        position: 'top',
        fontSize: 11,
      },
      data: pts,
    };

    this.rawReplaceMode = false;
    this.upsertLayer({
      id,
      kind: 'scatter',
      visible: kwargs.visible !== false,
      series,
      hiddenFromControl: Boolean(kwargs.__hiddenFromControl),
    });
    this.renderOption();
  }

  private handleAddHeatmap(kwargs: Record<string, unknown>): void {
    this.ensureFallbackGeoMap();
    const id = String(kwargs.name || `heatmap-${this.layers.size + 1}`);
    const rawData = Array.isArray(kwargs.data) ? (kwargs.data as Array<Record<string, unknown>>) : [];
    const pointSize = Number.isFinite(toStrictFiniteNumber(kwargs.radius))
      ? Number(kwargs.radius)
      : 18;
    const blurSize = Number.isFinite(toStrictFiniteNumber(kwargs.blur)) ? Number(kwargs.blur) : 16;
    const minOpacity = Number.isFinite(toStrictFiniteNumber(kwargs.minOpacity))
      ? Number(kwargs.minOpacity)
      : 0.2;

    const pts: Array<[number, number, number]> = [];
    for (const row of rawData) {
      if (!row || typeof row !== 'object') continue;
      const pair = parseCoordsPair(row);
      if (!pair) continue;
      const wRaw =
        row.weight ??
        (Array.isArray(row.value) && row.value.length >= 3 ? row.value[2] : row.value ?? 1);
      const weight = toStrictFiniteNumber(wRaw);
      pts.push([pair[0], pair[1], Number.isFinite(weight) ? weight : 1]);
    }

    const scale = resolveColorScale(kwargs.cmap || 'plasma', kwargs.colors);
    let maxWeight = 1;
    for (const p of pts) {
      if (p[2] > maxWeight) maxWeight = p[2];
    }
    const series: Record<string, unknown> = {
      id,
      name: id,
      type: 'heatmap',
      coordinateSystem: 'geo',
      geoIndex: 0,
      pointSize,
      blurSize,
      minOpacity,
      data: pts,
    };

    // Always emit a visualMap for heatmap (show: false when hidden) so ECharts 6 color mapping works
    const visualMap: Record<string, unknown> = {
      show: kwargs.visualMap !== false,
      min: 0,
      max: maxWeight,
      calculable: true,
      left: 16,
      bottom: 20,
      inRange: { color: scale },
    };

    this.rawReplaceMode = false;
    this.upsertLayer({
      id,
      kind: 'heatmap',
      visible: kwargs.visible !== false,
      series,
      visualMap,
    });
    this.renderOption();
  }

  private handleAddGeoJSON(kwargs: Record<string, unknown>): void {
    const id = String(kwargs.name || `geojson-${this.layers.size + 1}`);
    const fc = kwargs.data as GeoJsonCollectionLike | undefined;
    if (!fc || !Array.isArray(fc.features)) return;

    const polygons: GeoJsonFeatureLike[] = [];
    const points: Array<Record<string, unknown>> = [];
    const lines: Array<Record<string, unknown>> = [];

    const dispatchGeometry = (
      geom: GeoJsonGeometryLike | null | undefined,
      props: Record<string, unknown>,
      featId?: string | number
    ): void => {
      if (!geom || typeof geom !== 'object') return;
      const gtype = geom.type;
      const coords = geom.coordinates;
      const label = String(props.name ?? props.NAME ?? props.ADMIN ?? props.title ?? '');
      if (gtype === 'GeometryCollection' && Array.isArray(geom.geometries)) {
        for (const child of geom.geometries) {
          dispatchGeometry(child, props, featId);
        }
        return;
      }
      if (gtype === 'Polygon' || gtype === 'MultiPolygon') {
        polygons.push({ type: 'Feature', id: featId, properties: props, geometry: geom });
      } else if (gtype === 'Point' && Array.isArray(coords) && coords.length >= 2) {
        const x = toStrictFiniteNumber(coords[0]);
        const y = toStrictFiniteNumber(coords[1]);
        if (Number.isFinite(x) && Number.isFinite(y)) {
          points.push({ lng: x, lat: y, name: label });
        }
      } else if (gtype === 'MultiPoint' && Array.isArray(coords)) {
        for (const pt of coords) {
          if (Array.isArray(pt) && pt.length >= 2) {
            const x = toStrictFiniteNumber(pt[0]);
            const y = toStrictFiniteNumber(pt[1]);
            if (Number.isFinite(x) && Number.isFinite(y)) {
              points.push({ lng: x, lat: y, name: label });
            }
          }
        }
      } else if (gtype === 'LineString' && Array.isArray(coords) && coords.length >= 2) {
        lines.push({ coords, name: label });
      } else if (gtype === 'MultiLineString' && Array.isArray(coords)) {
        for (const line of coords) {
          if (Array.isArray(line) && line.length >= 2) {
            lines.push({ coords: line, name: label });
          }
        }
      }
    };

    for (const feat of fc.features) {
      dispatchGeometry(feat.geometry, feat.properties || {}, feat.id);
    }

    // Retire any previous companion layers before replacing this dataset ID
    this.retireCompanions(id);

    const companionIds: string[] = [];
    let primaryId = id;

    if (polygons.length > 0) {
      const mapName = String(kwargs.mapName || `${id}_map`).trim();
      const regName = this.toRegistryName(mapName);
      const normalized = normalizeGeoJsonForECharts(
        { type: 'FeatureCollection', features: polygons },
        String(kwargs.nameColumn || 'name')
      );
      echarts.registerMap(
        regName,
        normalized as unknown as Parameters<typeof echarts.registerMap>[1]
      );
      this.registeredMaps.set(mapName, regName);
      const b = computeGeoJsonBounds(normalized);
      if (b) {
        this.mapBounds.set(mapName, b);
      }
      this.activeMapName = mapName;

      if (typeof kwargs.fillColor === 'string' && kwargs.fillColor) {
        this.areaColor = sanitizeCssColor(kwargs.fillColor, '#1e293b');
      }
      if (typeof kwargs.borderColor === 'string' && kwargs.borderColor) {
        this.borderColor = sanitizeCssColor(kwargs.borderColor, '#475569');
      }
      if (typeof kwargs.emphasisColor === 'string' && kwargs.emphasisColor) {
        this.emphasisColor = sanitizeCssColor(kwargs.emphasisColor, '#38bdf8');
      }

      const series: Record<string, unknown> = {
        id,
        name: id,
        type: 'map',
        data: [],
      };
      this.rawReplaceMode = false;
      this.upsertLayer({
        id,
        kind: 'geojson',
        visible: kwargs.visible !== false,
        mapName,
        series,
      });
    }

    if (points.length > 0) {
      const ptId = polygons.length > 0 ? `${id}-points` : id;
      if (polygons.length > 0) {
        companionIds.push(ptId);
      } else {
        primaryId = ptId;
      }
      this.handleAddScatter({
        name: ptId,
        data: points,
        color: kwargs.fillColor || '#38bdf8',
        symbolSize: kwargs.symbolSize || 10,
        showLabels: Boolean(kwargs.showLabels),
        visible: kwargs.visible !== false,
        __hiddenFromControl: polygons.length > 0,
      });
    }

    if (lines.length > 0) {
      const lineId = polygons.length > 0 || points.length > 0 ? `${id}-lines` : id;
      if (polygons.length > 0 || points.length > 0) {
        companionIds.push(lineId);
      }
      this.handleAddFlowLines({
        name: lineId,
        data: lines,
        color: kwargs.borderColor || kwargs.fillColor || '#38bdf8',
        effect: false,
        curveness: 0,
        polyline: true,
        visible: kwargs.visible !== false,
        __hiddenFromControl: polygons.length > 0 || points.length > 0,
      });
    }

    if (companionIds.length > 0) {
      const primary = this.layers.get(primaryId);
      if (primary) {
        primary.companionIds = [...(primary.companionIds || []), ...companionIds];
      }
    }

    this.renderOption();
  }

  private handleAddSvgMap(kwargs: Record<string, unknown>): void {
    const svg = String(kwargs.svg || '');
    if (!svg) return;
    const mapName = String(kwargs.mapName || 'custom_svg').trim();
    const regName = this.toRegistryName(mapName);
    const id = String(kwargs.name || mapName);
    echarts.registerMap(regName, { svg });
    this.registeredMaps.set(mapName, regName);
    this.mapAspectScales.set(mapName, 1.0);
    this.activeMapName = mapName;
    this.rawReplaceMode = false;

    if (Array.isArray(kwargs.data) && kwargs.data.length > 0) {
      this.handleAddChoropleth({
        name: id,
        mapName,
        data: kwargs.data,
        cmap: kwargs.cmap || 'blues',
        colors: kwargs.colors,
        minVal: kwargs.minVal,
        maxVal: kwargs.maxVal,
        visualMap: kwargs.visualMap !== false,
        visualMapTitle: kwargs.visualMapTitle || '',
        visualMapPosition: kwargs.visualMapPosition || 'left',
        emphasisColor: kwargs.emphasisColor || '#f59e0b',
        showLabels: Boolean(kwargs.showLabels),
        visible: kwargs.visible !== false,
      });
      return;
    }

    this.renderOption();
  }

  private handleAddMarker(kwargs: Record<string, unknown>): void {
    this.ensureFallbackGeoMap();
    const id = String(kwargs.id || `marker-${this.markers.size + 1}`);
    const lng = toStrictFiniteNumber(kwargs.lng);
    const lat = toStrictFiniteNumber(kwargs.lat);
    if (!Number.isFinite(lng) || !Number.isFinite(lat)) return;
    this.markers.set(id, {
      id,
      lng,
      lat,
      title: String(kwargs.title || id),
      popup: String(kwargs.popup || kwargs.title || ''),
      color: sanitizeCssColor(kwargs.color, '#ef4444'),
      size: Number.isFinite(toStrictFiniteNumber(kwargs.size)) ? Number(kwargs.size) : 28,
      visible: kwargs.visible !== false,
    });
    this.rawReplaceMode = false;
    this.renderOption();
  }

  private handleRemoveMarker(id: string): void {
    if (this.markers.delete(id)) {
      this.rawReplaceMode = false;
      this.renderOption();
    }
  }

  private handleSetVisibility(id: string, visible: boolean): void {
    const rec = this.layers.get(id);
    if (rec) {
      this.syncCameraFromChart();
      rec.visible = visible;
      for (const cid of rec.companionIds || []) {
        const comp = this.layers.get(cid);
        if (comp) comp.visible = visible;
      }
      this.rawReplaceMode = false;
      this.renderOption();
      this.renderLayerControl();
      return;
    }
    const marker = this.markers.get(id);
    if (marker) {
      this.syncCameraFromChart();
      marker.visible = visible;
      this.rawReplaceMode = false;
      this.renderOption();
    }
  }

  private handleRemoveLayer(id: string): void {
    const rec = this.layers.get(id);
    if (!rec) return;
    this.syncCameraFromChart();
    this.layers.delete(id);
    const removed = new Set([id, ...(rec.companionIds || [])]);
    for (const cid of rec.companionIds || []) {
      this.layers.delete(cid);
    }
    this.layerOrder = this.layerOrder.filter((k) => !removed.has(k));
    this.rawReplaceMode = false;
    this.renderOption();
    this.renderLayerControl();
  }

  private handleSetOpacity(id: string, opacity: number): void {
    if (!Number.isFinite(opacity)) return;
    const clamped = Math.max(0, Math.min(1, opacity));
    const rec = this.layers.get(id);
    if (rec) {
      rec.opacity = clamped;
      if (rec.companionIds) {
        for (const cid of rec.companionIds) {
          const comp = this.layers.get(cid);
          if (comp) comp.opacity = clamped;
        }
      }
      this.rawReplaceMode = false;
      this.renderOption();
      this.renderLayerControl();
      return;
    }
    const marker = this.markers.get(id);
    if (marker) {
      marker.opacity = clamped;
      this.rawReplaceMode = false;
      this.renderOption();
    }
  }

  private handleSetTheme(theme: string): void {
    this.syncCameraFromChart();
    this.theme = theme.toLowerCase() === 'light' ? 'light' : 'dark';
    if (this.rootEl) {
      this.rootEl.dataset.theme = this.theme;
      this.rootEl.style.background = this.resolveBackground();
    }
    this.layerControl?.setTheme(this.theme);
    this.rawReplaceMode = false;
    this.renderOption();
  }

  private handleSetTitle(kwargs: Record<string, unknown>): void {
    this.syncCameraFromChart();
    this.titleText = String(kwargs.title ?? '');
    this.subtitleText = String(kwargs.subtitle ?? '');
    this.rawReplaceMode = false;
    this.renderOption();
  }

  private handleAddToolbox(kwargs: Record<string, unknown>): void {
    this.toolboxConfig = {
      saveAsImage: kwargs.saveAsImage !== false,
      restore: kwargs.restore !== false,
    };
    this.rawReplaceMode = false;
    this.renderOption();
  }

  private handleAddLayerControl(kwargs: Record<string, unknown>): void {
    this.handleRemoveLayerControl();
    const position = normalizeCornerPosition(kwargs.position, 'top-right');
    const collapsed = kwargs.collapsed !== undefined ? Boolean(kwargs.collapsed) : false;

    if (!this.rootEl) return;
    const lc = new AnymapLayerControl({
      title: 'Layers',
      position,
      collapsed,
      theme: this.theme,
      positioned: true,
      className: 'anymap-echarts-panel anymap-echarts-layer-control',
      filterLayers: Array.isArray(kwargs.layers) ? (kwargs.layers as string[]) : undefined,
      onToggle: (id, visible) => {
        this.handleSetVisibility(id, visible);
      },
      onToggleAll: (visible, ids) => {
        let changed = false;
        for (const id of ids) {
          const rec = this.layers.get(id);
          if (!rec) continue;
          if (rec.visible !== visible) {
            rec.visible = visible;
            changed = true;
          }
          if (rec.companionIds) {
            for (const cid of rec.companionIds) {
              const comp = this.layers.get(cid);
              if (comp && comp.visible !== visible) {
                comp.visible = visible;
                changed = true;
              }
            }
          }
        }
        if (changed) {
          this.rawReplaceMode = false;
          this.renderOption();
          this.renderLayerControl();
        }
      },
      onOpacityChange: (id, opacity) => {
        this.handleSetOpacity(id, opacity);
      },
      onRemove: (id) => {
        this.handleRemoveLayer(id);
      },
    });
    this.layerControl = lc;
    this.layerControlEl = lc.getElement();
    this.rootEl.appendChild(this.layerControlEl);
    this.renderLayerControl();
  }

  private handleRemoveLayerControl(): void {
    if (this.layerControl) {
      this.layerControl.destroy();
      this.layerControl = null;
      this.layerControlEl = null;
    } else if (this.layerControlEl) {
      this.layerControlEl.remove();
      this.layerControlEl = null;
    }
  }

  private handleAddLegend(kwargs: Record<string, unknown>): void {
    const id = String(kwargs.id || 'legend');
    const title = String(kwargs.title || 'Legend');
    const position = normalizeCornerPosition(kwargs.position, 'bottom-right');
    const rawItems = Array.isArray(kwargs.items) ? (kwargs.items as Array<Record<string, unknown>>) : [];
    const items: LegendItem[] = rawItems.map((it) => ({
      label: String(it.label ?? ''),
      color: sanitizeCssColor(it.color, '#38bdf8'),
    }));
    this.legends.set(id, { id, title, items, position });
    this.renderLegends();
  }

  private handleSetOption(kwargs: Record<string, unknown>): void {
    const option = kwargs.option;
    if (!option || typeof option !== 'object') return;
    if (kwargs.notMerge) {
      this.rawReplaceMode = true;
      this.rawReplaceOption = { ...(option as Record<string, unknown>) };
      this.customOption = null;
      this.map?.setOption(this.rawReplaceOption as EChartsCoreOption, true);
      return;
    }
    this.rawReplaceMode = false;
    this.rawReplaceOption = null;
    this.customOption = { ...(this.customOption || {}), ...(option as Record<string, unknown>) };
    this.renderOption();
  }

  private handleFlyTo(args: unknown[], kwargs: Record<string, unknown>): void {
    const lng = toStrictFiniteNumber(kwargs.lng ?? args[0]);
    const lat = toStrictFiniteNumber(kwargs.lat ?? args[1]);
    if (Number.isFinite(lng) && Number.isFinite(lat)) {
      this.currentCenter = [lng, lat];
    }
    const z = toStrictFiniteNumber(kwargs.zoom ?? args[2]);
    if (Number.isFinite(z) && z > 0) {
      this.currentZoom = z;
    }
    this.rawReplaceMode = false;
    this.renderOption();
  }

  private handleFitBounds(args: unknown[], kwargs: Record<string, unknown>): void {
    const raw = (kwargs.bounds ?? args[0]) as unknown;
    if (!Array.isArray(raw) || raw.length < 4) return;
    const west = toStrictFiniteNumber(raw[0]);
    const south = toStrictFiniteNumber(raw[1]);
    const east = toStrictFiniteNumber(raw[2]);
    const north = toStrictFiniteNumber(raw[3]);
    if (![west, south, east, north].every(Number.isFinite)) return;
    this.currentCenter = [(west + east) / 2, (south + north) / 2];

    const reqLngSpan = Math.abs(east - west);
    const reqLatSpan = Math.abs(north - south);
    const activeBounds = this.activeMapName ? this.mapBounds.get(this.activeMapName) : undefined;
    if (activeBounds) {
      const [regW, regS, regE, regN] = activeBounds;
      const regLngSpan = Math.max(Math.abs(regE - regW), 1e-6);
      const regLatSpan = Math.max(Math.abs(regN - regS), 1e-6);
      const zoomX = reqLngSpan > 1e-6 ? regLngSpan / reqLngSpan : 1.0;
      const zoomY = reqLatSpan > 1e-6 ? regLatSpan / reqLatSpan : 1.0;
      const computed = Math.min(zoomX, zoomY);
      this.currentZoom = Math.max(1.0, Math.min(20.0, computed));
    } else {
      const span = Math.max(reqLngSpan, reqLatSpan, 0.1);
      this.currentZoom = Math.max(1.0, Math.min(20.0, 120 / span));
    }
    this.rawReplaceMode = false;
    this.renderOption();
  }

  private retireCompanions(id: string, keep: Set<string> = new Set()): void {
    const prev = this.layers.get(id);
    if (!prev?.companionIds || prev.companionIds.length === 0) return;
    const toRemove = new Set(prev.companionIds.filter((cid) => !keep.has(cid)));
    if (toRemove.size === 0) return;
    for (const cid of toRemove) {
      this.layers.delete(cid);
    }
    this.layerOrder = this.layerOrder.filter((k) => !toRemove.has(k));
  }

  private upsertLayer(record: LayerRecord): void {
    this.retireCompanions(record.id, new Set(record.companionIds || []));
    if (!this.layers.has(record.id)) {
      this.layerOrder.push(record.id);
    }
    this.layers.set(record.id, record);
    if (this.layerControl) {
      this.renderLayerControl();
    }
  }

  private buildOption(): EChartsCoreOption {
    const isDark = this.theme === 'dark';
    const textColor = isDark ? '#f8fafc' : '#0f172a';
    const subtextColor = isDark ? '#94a3b8' : '#475569';
    const labelColor = isDark ? '#e2e8f0' : '#0f172a';
    const defaultArea = this.areaColor || (isDark ? '#1e293b' : '#e2e8f0');
    const defaultBorder = this.borderColor || (isDark ? '#475569' : '#94a3b8');
    const defaultEmphasis = this.emphasisColor || (isDark ? '#334155' : '#cbd5e1');

    const series: Array<Record<string, unknown>> = [];
    const visualMaps: Array<Record<string, unknown>> = [];
    let anyActiveGeoLayer = false;
    let hasGeoPolygonLayers = false;

    for (const id of this.layerOrder) {
      const rec = this.layers.get(id);
      if (!rec) continue;
      if (rec.kind === 'geojson' && rec.mapName === this.activeMapName) {
        hasGeoPolygonLayers = true;
      }
      if (!rec.visible) continue;
      if (rec.mapName === this.activeMapName || rec.kind !== 'geojson') {
        anyActiveGeoLayer = true;
      }

      const seriesCopy: Record<string, unknown> = { ...rec.series };
      if (seriesCopy.label && typeof seriesCopy.label === 'object') {
        seriesCopy.label = { ...(seriesCopy.label as Record<string, unknown>), color: labelColor };
      }
      if (rec.kind === 'choropleth' || rec.kind === 'geojson') {
        const regName = rec.mapName ? this.registeredMaps.get(rec.mapName) : undefined;
        if (rec.mapName === this.activeMapName) {
          seriesCopy.geoIndex = 0;
          delete seriesCopy.map;
        } else if (regName) {
          seriesCopy.map = regName;
          seriesCopy.roam = this.roam;
          delete seriesCopy.geoIndex;
        }
        if (rec.kind === 'choropleth' && seriesCopy.itemStyle && typeof seriesCopy.itemStyle === 'object') {
          seriesCopy.itemStyle = {
            ...(seriesCopy.itemStyle as Record<string, unknown>),
            borderColor: rec.customBorderColor || (isDark ? '#334155' : '#cbd5e1'),
          };
        }
      }

      if (rec.opacity !== undefined) {
        seriesCopy.itemStyle = {
          ...(typeof seriesCopy.itemStyle === 'object' && seriesCopy.itemStyle !== null
            ? (seriesCopy.itemStyle as Record<string, unknown>)
            : {}),
          opacity: rec.opacity,
        };
        if (rec.kind === 'flow_lines') {
          seriesCopy.lineStyle = {
            ...(typeof seriesCopy.lineStyle === 'object' && seriesCopy.lineStyle !== null
              ? (seriesCopy.lineStyle as Record<string, unknown>)
              : {}),
            opacity: rec.opacity,
          };
        }
      }

      const seriesIndex = series.length;
      series.push(seriesCopy);

      if (rec.visualMap) {
        visualMaps.push({
          ...rec.visualMap,
          seriesIndex,
          bottom: Number(rec.visualMap.bottom ?? 20) + visualMaps.length * 64,
          textStyle: { color: labelColor, fontSize: 11 },
        });
      }
    }

    const visibleMarkers = Array.from(this.markers.values()).filter((m) => m.visible);
    if (visibleMarkers.length > 0) {
      anyActiveGeoLayer = true;
      const markerData = visibleMarkers.map((m) => ({
        name: m.title,
        value: [m.lng, m.lat, m.popup],
        itemStyle: { color: m.color, ...(m.opacity !== undefined ? { opacity: m.opacity } : {}) },
        symbolSize: m.size,
      }));
      series.push({
        id: '__markers',
        name: 'Markers',
        type: 'scatter',
        coordinateSystem: 'geo',
        geoIndex: 0,
        zlevel: 4,
        symbol: 'pin',
        data: markerData,
      });
    }

    const option: Record<string, unknown> = {
      backgroundColor: this.resolveBackground(),
      tooltip: {
        trigger: 'item',
        backgroundColor: isDark ? 'rgba(15, 23, 42, 0.94)' : 'rgba(255, 255, 255, 0.96)',
        borderColor: isDark ? 'rgba(148, 163, 184, 0.35)' : 'rgba(15, 23, 42, 0.15)',
        textStyle: { color: textColor, fontSize: 12 },
        formatter: (params: Record<string, unknown>) => {
          const title = escapeHtml(params.name || params.seriesName || '');
          const seriesName = escapeHtml(params.seriesName || '');
          const val = params.value;
          if (Array.isArray(val) && val.length >= 3 && val[2] !== undefined && val[2] !== null) {
            return `<strong>${title}</strong><br/>${seriesName}: ${escapeHtml(val[2])}`;
          }
          if (typeof val === 'number' && Number.isFinite(val)) {
            return `<strong>${title}</strong><br/>${seriesName}: ${escapeHtml(val.toLocaleString())}`;
          }
          if (title && seriesName && title !== seriesName) {
            return `<strong>${title}</strong><br/>${seriesName}`;
          }
          return `<strong>${title || seriesName}</strong>`;
        },
      },
      series,
    };

    if (this.titleText || this.subtitleText) {
      option.title = {
        text: this.titleText,
        subtext: this.subtitleText,
        left: 16,
        top: 14,
        textStyle: { color: textColor, fontSize: 16, fontWeight: 600 },
        subtextStyle: { color: subtextColor, fontSize: 12 },
      };
    }

    const activeRegName = this.activeMapName ? this.registeredMaps.get(this.activeMapName) : undefined;
    if (activeRegName) {
      const showGeo = !(hasGeoPolygonLayers && !anyActiveGeoLayer);
      const isFallback = this.activeMapName === '__default_bounds';
      const geo: Record<string, unknown> = {
        map: activeRegName,
        show: showGeo,
        roam: this.roam,
        zoom: this.currentZoom,
        aspectScale: this.mapAspectScales.get(this.activeMapName) ?? 0.75,
        itemStyle: isFallback
          ? { areaColor: 'transparent', borderColor: 'transparent', borderWidth: 0 }
          : {
              areaColor: defaultArea,
              borderColor: defaultBorder,
              borderWidth: 0.7,
            },
        emphasis: {
          label: { show: false },
          itemStyle: { areaColor: isFallback ? 'transparent' : defaultEmphasis },
        },
      };
      if (this.currentCenter) {
        geo.center = this.currentCenter;
      }
      option.geo = geo;
    }

    if (visualMaps.length === 1) {
      option.visualMap = visualMaps[0];
    } else if (visualMaps.length > 1) {
      option.visualMap = visualMaps;
    }

    if (this.toolboxConfig) {
      const feature: Record<string, unknown> = {};
      if (this.toolboxConfig.saveAsImage) {
        feature.saveAsImage = {
          pixelRatio: 2,
          backgroundColor: this.resolveBackground(),
        };
      }
      if (this.toolboxConfig.restore) {
        feature.restore = {};
      }
      option.toolbox = {
        show: true,
        right: 16,
        bottom: 16,
        iconStyle: {
          borderColor: isDark ? '#cbd5e1' : '#334155',
        },
        feature,
      };
    }

    return option as EChartsCoreOption;
  }

  private renderOption(): void {
    if (!this.map) return;
    if (this.rawReplaceMode && this.rawReplaceOption) {
      this.map.setOption(this.rawReplaceOption as EChartsCoreOption, true);
      return;
    }
    this.map.setOption(this.buildOption(), true);
    if (this.customOption) {
      this.map.setOption(this.customOption as EChartsCoreOption, false);
    }
  }

  private echartsLayerMeta(kind: LayerRecord['kind']): { symbol: LayerSymbolKind; badge: string; color: string } {
    switch (kind) {
      case 'choropleth':
        return { symbol: 'polygon', badge: 'Choropleth', color: '#14b8a6' };
      case 'flow_lines':
        return { symbol: 'arc', badge: 'Flows', color: '#38bdf8' };
      case 'effect_scatter':
        return { symbol: 'point', badge: 'Hubs', color: '#f59e0b' };
      case 'scatter':
        return { symbol: 'point', badge: 'Scatter', color: '#60a5fa' };
      case 'heatmap':
        return { symbol: 'heatmap', badge: 'Heatmap', color: '#f97316' };
      default:
        return { symbol: 'vector', badge: 'GeoJSON', color: '#38bdf8' };
    }
  }

  private renderLayerControl(): void {
    if (!this.layerControl) return;
    const items: LayerControlEntry[] = this.layerOrder
      .map((id) => this.layers.get(id))
      .filter((rec): rec is LayerRecord => Boolean(rec && !rec.hiddenFromControl))
      .map((rec) => {
        const meta = this.echartsLayerMeta(rec.kind);
        return {
          id: rec.id,
          label: rec.id,
          visible: rec.visible,
          opacity: rec.opacity ?? 1,
          hasOpacity: true,
          badge: meta.badge,
          symbol: meta.symbol,
          color: meta.color,
          group: 'layer' as const,
          removable: true,
        };
      });
    this.layerControl.setTheme(this.theme);
    this.layerControl.update(items);
  }

  private renderLegends(): void {
    if (!this.rootEl) return;
    for (const el of this.legendEls.values()) {
      el.remove();
    }
    this.legendEls.clear();

    for (const cfg of this.legends.values()) {
      const panel = createLegendPanel({
        title: cfg.title,
        items: cfg.items,
        className: `anymap-echarts-panel anymap-echarts-pos-${cfg.position}`,
        titleClassName: 'anymap-echarts-panel-title',
        rowClassName: 'anymap-echarts-legend-row',
        swatchClassName: 'anymap-echarts-legend-swatch',
        defaultColor: '#38bdf8',
      });
      this.rootEl.appendChild(panel);
      this.legendEls.set(cfg.id, panel);
    }
  }

  destroy(): void {
    this.removeModelListeners();
    if (this.georoamRafId !== null && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(this.georoamRafId);
      this.georoamRafId = null;
    }
    if (this.resizeObserver) {
      this.resizeObserver.disconnect();
      this.resizeObserver = null;
    }
    if (this.map) {
      this.map.dispose();
      this.map = null;
    }
    this.handleRemoveLayerControl();
    for (const el of this.legendEls.values()) {
      el.remove();
    }
    this.legendEls.clear();
    if (this.rootEl) {
      this.rootEl.remove();
      this.rootEl = null;
    }
    if (this.mapContainer) {
      this.mapContainer.remove();
      this.mapContainer = null;
    }
    this.canvasEl = null;
  }
}
