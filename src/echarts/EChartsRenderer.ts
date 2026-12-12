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

interface LayerRecord {
  id: string;
  kind: 'choropleth' | 'flow_lines' | 'effect_scatter' | 'scatter' | 'heatmap' | 'geojson';
  visible: boolean;
  series: Record<string, unknown>;
  visualMap?: Record<string, unknown>;
}

interface MarkerItem {
  id: string;
  lng: number;
  lat: number;
  title: string;
  popup: string;
  color: string;
  size: number;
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

interface GeoJsonFeatureLike {
  type?: string;
  id?: string | number;
  properties?: Record<string, unknown> | null;
  geometry?: {
    type?: string;
    coordinates?: unknown;
  } | null;
}

interface GeoJsonCollectionLike {
  type?: string;
  features?: GeoJsonFeatureLike[];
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

function escapeHtml(value: unknown): string {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function sanitizeCssColor(color: unknown, fallback: string): string {
  if (typeof color !== 'string') return fallback;
  const trimmed = color.trim();
  if (/^#[0-9a-fA-F]{3,8}$/.test(trimmed)) return trimmed;
  if (/^(?:rgb|rgba|hsl|hsla)\([0-9.,%\s/+-]+\)$/.test(trimmed)) return trimmed;
  if (/^[a-zA-Z]{2,24}$/.test(trimmed)) return trimmed;
  return fallback;
}

function normalizePosition(pos: unknown, fallback: string): string {
  const allowed = new Set(['top-left', 'top-right', 'bottom-left', 'bottom-right']);
  const p = typeof pos === 'string' ? pos : fallback;
  return allowed.has(p) ? p : fallback;
}

function resolveColorScale(cmap: unknown, colors: unknown): string[] {
  if (Array.isArray(colors) && colors.length >= 2) {
    return colors.map((c) => sanitizeCssColor(c, '#38bdf8'));
  }
  const key = typeof cmap === 'string' ? cmap.toLowerCase() : 'viridis';
  if (Object.prototype.hasOwnProperty.call(ECHARTS_COLOR_SCALES, key)) {
    return ECHARTS_COLOR_SCALES[key];
  }
  return ECHARTS_COLOR_SCALES.viridis;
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
    const lng = Number(item.value[0]);
    const lat = Number(item.value[1]);
    if (Number.isFinite(lng) && Number.isFinite(lat)) return [lng, lat];
  }
  const lng = Number(item.lng ?? item.lon ?? item.longitude);
  const lat = Number(item.lat ?? item.latitude);
  if (Number.isFinite(lng) && Number.isFinite(lat)) return [lng, lat];
  return null;
}

export class EChartsRenderer extends BaseMapRenderer<ECharts> {
  private rootEl: HTMLDivElement | null = null;
  private canvasEl: HTMLDivElement | null = null;
  private resizeObserver: ResizeObserver | null = null;
  private registeredMaps = new Set<string>();
  private layers = new Map<string, LayerRecord>();
  private layerOrder: string[] = [];
  private markers = new Map<string, MarkerItem>();
  private legends = new Map<string, LegendConfig>();
  private legendEls = new Map<string, HTMLDivElement>();
  private layerControlEl: HTMLDivElement | null = null;
  private layerControlPosition: string | null = null;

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
  private toolboxConfig: Record<string, unknown> | null = null;
  private customOption: Record<string, unknown> | null = null;
  private currentCenter: [number, number] | null = null;
  private currentZoom = 1.15;
  private geoAspectScale = 0.75;

  constructor(model: MapWidgetModel, el: HTMLElement) {
    super(model, el);
    this.registerMethodHandlers();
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
    this.registerMethod('removeLayer', (args) => this.handleRemoveLayer(String(args[0] ?? '')));
    this.registerMethod('setTheme', (args, kwargs) =>
      this.handleSetTheme(String(kwargs.theme ?? args[0] ?? 'dark'))
    );
    this.registerMethod('setTitle', (_args, kwargs) => this.handleSetTitle(kwargs));
    this.registerMethod('addToolbox', (_args, kwargs) => this.handleAddToolbox(kwargs));
    this.registerMethod('addLayerControl', (_args, kwargs) =>
      this.handleAddLayerControl(String(kwargs.position ?? 'top-right'))
    );
    this.registerMethod('addLegend', (_args, kwargs) => this.handleAddLegend(kwargs));
    this.registerMethod('setOption', (_args, kwargs) => this.handleSetOption(kwargs));
    this.registerMethod('flyTo', (_args, kwargs) => this.handleFlyTo(kwargs));
    this.registerMethod('setCenter', (args) => {
      const lng = Number(args[0]);
      const lat = Number(args[1]);
      if (Number.isFinite(lng) && Number.isFinite(lat)) {
        this.currentCenter = [lng, lat];
        this.renderOption();
      }
    });
    this.registerMethod('setZoom', (args) => {
      const z = Number(args[0]);
      if (Number.isFinite(z) && z > 0) {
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
    this.activeMapName = String(this.model.get('map_name') || '');
    const centerVal = this.model.get('center');
    if (Array.isArray(centerVal) && centerVal.length >= 2) {
      const lng = Number(centerVal[0]);
      const lat = Number(centerVal[1]);
      if (Number.isFinite(lng) && Number.isFinite(lat) && (lng !== 0 || lat !== 0)) {
        this.currentCenter = [lng, lat];
      }
    }
    const zoomVal = Number(this.model.get('zoom'));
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
        const lng = Number(val[0]);
        const lat = Number(val[1]);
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
    return chart;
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
      const lng = Number(center[0]);
      const lat = Number(center[1]);
      if (Number.isFinite(lng) && Number.isFinite(lat)) {
        this.currentCenter = [lng, lat];
        this.renderOption();
      }
    }
  }

  protected onZoomChange(): void {
    const z = Number(this.model.get('zoom'));
    if (Number.isFinite(z) && z > 0) {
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
    const svg = typeof kwargs.svg === 'string' ? kwargs.svg : null;
    const geoJson = kwargs.geoJson as GeoJsonCollectionLike | undefined;
    const specialAreas = kwargs.specialAreas as
      | Record<string, { left: number; top: number; width: number }>
      | undefined;

    if (svg) {
      echarts.registerMap(name, { svg });
      this.registeredMaps.add(name);
    } else if (geoJson && typeof geoJson === 'object') {
      const nameCol = String(kwargs.nameColumn || 'name');
      const normalized = normalizeGeoJsonForECharts(geoJson, nameCol);
      echarts.registerMap(
        name,
        normalized as unknown as Parameters<typeof echarts.registerMap>[1],
        specialAreas
      );
      this.registeredMaps.add(name);
    }

    if (!this.activeMapName || kwargs.setActive !== false) {
      this.activeMapName = name;
    }
    if (typeof kwargs.aspectScale === 'number' && Number.isFinite(kwargs.aspectScale)) {
      this.geoAspectScale = kwargs.aspectScale;
    }
    this.renderOption();
  }

  private handleAddChoropleth(kwargs: Record<string, unknown>): void {
    const id = String(kwargs.name || `choropleth-${this.layers.size + 1}`);
    const mapName = String(kwargs.mapName || this.activeMapName || `${id}_map`);
    const nameColumn = String(kwargs.nameColumn || 'name');
    const valueColumn = String(kwargs.valueColumn || 'value');
    const geoJson = kwargs.geoJson as GeoJsonCollectionLike | undefined;

    let items: Array<{ name: string; value: number }> = [];
    if (geoJson && typeof geoJson === 'object' && Array.isArray(geoJson.features)) {
      const normalized = normalizeGeoJsonForECharts(geoJson, nameColumn);
      echarts.registerMap(
        mapName,
        normalized as unknown as Parameters<typeof echarts.registerMap>[1]
      );
      this.registeredMaps.add(mapName);
      this.activeMapName = mapName;

      for (const feat of normalized.features || []) {
        const props = feat.properties || {};
        const regionName = String(props.name ?? '');
        const rawVal = props[valueColumn];
        const num = Number(rawVal);
        if (regionName && Number.isFinite(num)) {
          items.push({ name: regionName, value: num });
        }
      }
    }

    if (Array.isArray(kwargs.data) && kwargs.data.length > 0) {
      items = [];
      for (const row of kwargs.data as Array<Record<string, unknown>>) {
        if (!row || typeof row !== 'object') continue;
        const regionName = String(row.name ?? '');
        const num = Number(row.value);
        if (regionName && Number.isFinite(num)) {
          items.push({ name: regionName, value: num });
        }
      }
    }

    if (!this.activeMapName && this.registeredMaps.has(mapName)) {
      this.activeMapName = mapName;
    }

    const nums = items.map((d) => d.value);
    const computedMin = nums.length ? Math.min(...nums) : 0;
    const computedMax = nums.length ? Math.max(...nums) : 100;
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
    const borderCol = sanitizeCssColor(
      kwargs.borderColor,
      this.theme === 'dark' ? '#334155' : '#cbd5e1'
    );
    const emphasisCol = sanitizeCssColor(kwargs.emphasisColor, '#f59e0b');
    const showLabels = Boolean(kwargs.showLabels);
    const visible = kwargs.visible !== false;

    const bindToGeo = this.activeMapName === mapName;
    const series: Record<string, unknown> = {
      id,
      name: id,
      type: 'map',
      ...(bindToGeo ? { geoIndex: 0 } : { map: mapName, roam: this.roam }),
      selectedMode: false,
      label: {
        show: showLabels,
        color: this.theme === 'dark' ? '#e2e8f0' : '#1e293b',
        fontSize: 10,
      },
      itemStyle: {
        borderColor: borderCol,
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
        textStyle: {
          color: this.theme === 'dark' ? '#e2e8f0' : '#0f172a',
          fontSize: 11,
        },
      };
    }

    this.upsertLayer({
      id,
      kind: 'choropleth',
      visible,
      series,
      visualMap,
    });
    this.renderOption();
  }

  private handleAddFlowLines(kwargs: Record<string, unknown>): void {
    const id = String(kwargs.name || `flows-${this.layers.size + 1}`);
    const rawData = Array.isArray(kwargs.data) ? (kwargs.data as Array<Record<string, unknown>>) : [];
    const color = sanitizeCssColor(kwargs.color, '#38bdf8');
    const effectColor = sanitizeCssColor(kwargs.effectColor, '#ffffff');
    const width = Number.isFinite(Number(kwargs.width)) ? Number(kwargs.width) : 1.8;
    const opacity = Number.isFinite(Number(kwargs.opacity)) ? Number(kwargs.opacity) : 0.72;
    const curveness = Number.isFinite(Number(kwargs.curveness)) ? Number(kwargs.curveness) : 0.25;
    const showEffect = kwargs.effect !== false;
    const period = Number.isFinite(Number(kwargs.effectPeriod)) ? Number(kwargs.effectPeriod) : 4.0;
    const trailLength = Number.isFinite(Number(kwargs.trailLength))
      ? Number(kwargs.trailLength)
      : 0.25;
    const symbolSize = Number.isFinite(Number(kwargs.effectSymbolSize))
      ? Number(kwargs.effectSymbolSize)
      : 6;
    const symbol = String(kwargs.effectSymbol || 'arrow');

    const lineItems: Array<Record<string, unknown>> = [];
    for (const row of rawData) {
      if (!row || typeof row !== 'object') continue;
      let coords: [[number, number], [number, number]] | null = null;
      if (Array.isArray(row.coords) && row.coords.length >= 2) {
        const a = row.coords[0];
        const b = row.coords[1];
        if (Array.isArray(a) && Array.isArray(b)) {
          coords = [
            [Number(a[0]), Number(a[1])],
            [Number(b[0]), Number(b[1])],
          ];
        }
      } else if (Array.isArray(row.from) && Array.isArray(row.to)) {
        coords = [
          [Number(row.from[0]), Number(row.from[1])],
          [Number(row.to[0]), Number(row.to[1])],
        ];
      } else if (
        row.startLng !== undefined &&
        row.startLat !== undefined &&
        row.endLng !== undefined &&
        row.endLat !== undefined
      ) {
        coords = [
          [Number(row.startLng), Number(row.startLat)],
          [Number(row.endLng), Number(row.endLat)],
        ];
      }
      if (!coords) continue;
      if (
        !Number.isFinite(coords[0][0]) ||
        !Number.isFinite(coords[0][1]) ||
        !Number.isFinite(coords[1][0]) ||
        !Number.isFinite(coords[1][1])
      ) {
        continue;
      }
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
        curveness,
      },
      data: lineItems,
    };

    this.upsertLayer({
      id,
      kind: 'flow_lines',
      visible: kwargs.visible !== false,
      series,
    });
    this.renderOption();
  }

  private handleAddEffectScatter(kwargs: Record<string, unknown>): void {
    const id = String(kwargs.name || `hubs-${this.layers.size + 1}`);
    const rawData = Array.isArray(kwargs.data) ? (kwargs.data as Array<Record<string, unknown>>) : [];
    const color = sanitizeCssColor(kwargs.color, '#f472b6');
    const symbolSize = Number.isFinite(Number(kwargs.symbolSize)) ? Number(kwargs.symbolSize) : 12;
    const rippleScale = Number.isFinite(Number(kwargs.rippleScale)) ? Number(kwargs.rippleScale) : 4.0;
    const ripplePeriod = Number.isFinite(Number(kwargs.ripplePeriod))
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
        color: this.theme === 'dark' ? '#f8fafc' : '#0f172a',
        fontSize: 11,
        fontWeight: 500,
      },
      data: pts,
    };

    this.upsertLayer({
      id,
      kind: 'effect_scatter',
      visible: kwargs.visible !== false,
      series,
    });
    this.renderOption();
  }

  private handleAddScatter(kwargs: Record<string, unknown>): void {
    const id = String(kwargs.name || `scatter-${this.layers.size + 1}`);
    const rawData = Array.isArray(kwargs.data) ? (kwargs.data as Array<Record<string, unknown>>) : [];
    const color = sanitizeCssColor(kwargs.color, '#38bdf8');
    const symbol = String(kwargs.symbol || 'circle');
    const symbolSize = Number.isFinite(Number(kwargs.symbolSize)) ? Number(kwargs.symbolSize) : 10;
    const opacity = Number.isFinite(Number(kwargs.opacity)) ? Number(kwargs.opacity) : 0.88;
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
        color: this.theme === 'dark' ? '#e2e8f0' : '#0f172a',
        fontSize: 11,
      },
      data: pts,
    };

    this.upsertLayer({
      id,
      kind: 'scatter',
      visible: kwargs.visible !== false,
      series,
    });
    this.renderOption();
  }

  private handleAddHeatmap(kwargs: Record<string, unknown>): void {
    const id = String(kwargs.name || `heatmap-${this.layers.size + 1}`);
    const rawData = Array.isArray(kwargs.data) ? (kwargs.data as Array<Record<string, unknown>>) : [];
    const pointSize = Number.isFinite(Number(kwargs.radius)) ? Number(kwargs.radius) : 18;
    const blurSize = Number.isFinite(Number(kwargs.blur)) ? Number(kwargs.blur) : 16;
    const minOpacity = Number.isFinite(Number(kwargs.minOpacity)) ? Number(kwargs.minOpacity) : 0.2;

    const pts: Array<[number, number, number]> = [];
    for (const row of rawData) {
      if (!row || typeof row !== 'object') continue;
      const pair = parseCoordsPair(row);
      if (!pair) continue;
      const weight = Number(
        row.weight ?? (Array.isArray(row.value) && row.value.length >= 3 ? row.value[2] : row.value ?? 1)
      );
      pts.push([pair[0], pair[1], Number.isFinite(weight) ? weight : 1]);
    }

    const scale = resolveColorScale(kwargs.cmap || 'plasma', kwargs.colors);
    const maxWeight = pts.reduce((acc, p) => Math.max(acc, p[2]), 1);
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

    const visualMap =
      kwargs.visualMap !== false
        ? {
            min: 0,
            max: maxWeight,
            calculable: true,
            left: 16,
            bottom: 20,
            inRange: { color: scale },
            textStyle: { color: this.theme === 'dark' ? '#e2e8f0' : '#0f172a', fontSize: 11 },
          }
        : undefined;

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

    for (const feat of fc.features) {
      const gtype = feat.geometry?.type;
      const coords = feat.geometry?.coordinates;
      const props = feat.properties || {};
      const label = String(props.name ?? props.NAME ?? props.ADMIN ?? props.title ?? '');
      if (gtype === 'Polygon' || gtype === 'MultiPolygon') {
        polygons.push(feat);
      } else if (gtype === 'Point' && Array.isArray(coords) && coords.length >= 2) {
        points.push({ lng: Number(coords[0]), lat: Number(coords[1]), name: label });
      } else if (gtype === 'LineString' && Array.isArray(coords) && coords.length >= 2) {
        const first = coords[0];
        const last = coords[coords.length - 1];
        if (Array.isArray(first) && Array.isArray(last)) {
          lines.push({
            from: [Number(first[0]), Number(first[1])],
            to: [Number(last[0]), Number(last[1])],
            name: label,
          });
        }
      }
    }

    if (polygons.length > 0) {
      const mapName = String(kwargs.mapName || `${id}_map`);
      const normalized = normalizeGeoJsonForECharts(
        { type: 'FeatureCollection', features: polygons },
        String(kwargs.nameColumn || 'name')
      );
      echarts.registerMap(
        mapName,
        normalized as unknown as Parameters<typeof echarts.registerMap>[1]
      );
      this.registeredMaps.add(mapName);
      this.activeMapName = mapName;

      const fillColor = sanitizeCssColor(
        kwargs.fillColor,
        this.theme === 'dark' ? '#1e293b' : '#e2e8f0'
      );
      const borderCol = sanitizeCssColor(
        kwargs.borderColor,
        this.theme === 'dark' ? '#475569' : '#64748b'
      );
      const emphasisCol = sanitizeCssColor(kwargs.emphasisColor, '#38bdf8');
      this.areaColor = fillColor;
      this.borderColor = borderCol;
      this.emphasisColor = emphasisCol;

      const series: Record<string, unknown> = {
        id,
        name: id,
        type: 'map',
        geoIndex: 0,
        data: [],
      };
      this.upsertLayer({
        id,
        kind: 'geojson',
        visible: kwargs.visible !== false,
        series,
      });
    }

    if (points.length > 0) {
      this.handleAddScatter({
        name: polygons.length > 0 ? `${id}-points` : id,
        data: points,
        color: kwargs.fillColor || '#38bdf8',
        symbolSize: kwargs.symbolSize || 10,
        showLabels: Boolean(kwargs.showLabels),
        visible: kwargs.visible !== false,
      });
    }

    if (lines.length > 0) {
      this.handleAddFlowLines({
        name: polygons.length > 0 || points.length > 0 ? `${id}-lines` : id,
        data: lines,
        color: kwargs.borderColor || kwargs.fillColor || '#38bdf8',
        effect: false,
        curveness: 0,
        visible: kwargs.visible !== false,
      });
    }

    this.renderOption();
  }

  private handleAddSvgMap(kwargs: Record<string, unknown>): void {
    const svg = String(kwargs.svg || '');
    if (!svg) return;
    const mapName = String(kwargs.mapName || 'custom_svg');
    const id = String(kwargs.name || mapName);
    echarts.registerMap(mapName, { svg });
    this.registeredMaps.add(mapName);
    this.activeMapName = mapName;
    this.geoAspectScale = 1.0;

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
    const id = String(kwargs.id || `marker-${this.markers.size + 1}`);
    const lng = Number(kwargs.lng);
    const lat = Number(kwargs.lat);
    if (!Number.isFinite(lng) || !Number.isFinite(lat)) return;
    this.markers.set(id, {
      id,
      lng,
      lat,
      title: String(kwargs.title || id),
      popup: String(kwargs.popup || kwargs.title || ''),
      color: sanitizeCssColor(kwargs.color, '#ef4444'),
      size: Number.isFinite(Number(kwargs.size)) ? Number(kwargs.size) : 28,
    });
    this.renderOption();
  }

  private handleRemoveMarker(id: string): void {
    if (this.markers.delete(id)) {
      this.renderOption();
    }
  }

  private handleSetVisibility(id: string, visible: boolean): void {
    const rec = this.layers.get(id);
    if (!rec) return;
    rec.visible = visible;
    this.renderOption();
    this.renderLayerControl();
  }

  private handleRemoveLayer(id: string): void {
    if (!this.layers.delete(id)) return;
    this.layerOrder = this.layerOrder.filter((k) => k !== id);
    this.renderOption();
    this.renderLayerControl();
  }

  private handleSetTheme(theme: string): void {
    this.theme = theme.toLowerCase() === 'light' ? 'light' : 'dark';
    if (this.rootEl) {
      this.rootEl.dataset.theme = this.theme;
      this.rootEl.style.background = this.resolveBackground();
    }
    this.renderOption();
  }

  private handleSetTitle(kwargs: Record<string, unknown>): void {
    this.titleText = String(kwargs.title ?? '');
    this.subtitleText = String(kwargs.subtitle ?? '');
    this.renderOption();
  }

  private handleAddToolbox(kwargs: Record<string, unknown>): void {
    const feature: Record<string, unknown> = {};
    if (kwargs.saveAsImage !== false) {
      feature.saveAsImage = {
        pixelRatio: 2,
        backgroundColor: this.resolveBackground(),
      };
    }
    if (kwargs.restore !== false) {
      feature.restore = {};
    }
    this.toolboxConfig = {
      show: true,
      right: 16,
      bottom: 16,
      iconStyle: {
        borderColor: this.theme === 'dark' ? '#cbd5e1' : '#334155',
      },
      feature,
    };
    this.renderOption();
  }

  private handleAddLayerControl(position: string): void {
    this.layerControlPosition = normalizePosition(position, 'top-right');
    this.renderLayerControl();
  }

  private handleAddLegend(kwargs: Record<string, unknown>): void {
    const id = String(kwargs.id || 'legend');
    const title = String(kwargs.title || 'Legend');
    const position = normalizePosition(kwargs.position, 'bottom-right');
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
      this.customOption = { ...(option as Record<string, unknown>) };
      this.map?.setOption(this.customOption as EChartsCoreOption, true);
      return;
    }
    this.customOption = { ...(this.customOption || {}), ...(option as Record<string, unknown>) };
    this.renderOption();
  }

  private handleFlyTo(kwargs: Record<string, unknown>): void {
    const lng = Number(kwargs.lng);
    const lat = Number(kwargs.lat);
    if (Number.isFinite(lng) && Number.isFinite(lat)) {
      this.currentCenter = [lng, lat];
    }
    if (kwargs.zoom !== undefined) {
      const z = Number(kwargs.zoom);
      if (Number.isFinite(z) && z > 0) this.currentZoom = z;
    }
    this.renderOption();
  }

  private upsertLayer(record: LayerRecord): void {
    if (!this.layers.has(record.id)) {
      this.layerOrder.push(record.id);
    }
    this.layers.set(record.id, record);
    if (this.layerControlPosition) {
      this.renderLayerControl();
    }
  }

  private buildOption(): EChartsCoreOption {
    const isDark = this.theme === 'dark';
    const textColor = isDark ? '#f8fafc' : '#0f172a';
    const subtextColor = isDark ? '#94a3b8' : '#475569';
    const defaultArea = this.areaColor || (isDark ? '#1e293b' : '#e2e8f0');
    const defaultBorder = this.borderColor || (isDark ? '#475569' : '#94a3b8');
    const defaultEmphasis = this.emphasisColor || (isDark ? '#334155' : '#cbd5e1');

    const series: Array<Record<string, unknown>> = [];
    let activeVisualMap: Record<string, unknown> | undefined;

    for (const id of this.layerOrder) {
      const rec = this.layers.get(id);
      if (!rec || !rec.visible) continue;
      series.push(rec.series);
      if (rec.visualMap) {
        activeVisualMap = rec.visualMap;
      }
    }

    if (this.markers.size > 0) {
      const markerData = Array.from(this.markers.values()).map((m) => ({
        name: m.title,
        value: [m.lng, m.lat, m.popup],
        itemStyle: { color: m.color },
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

    if (this.activeMapName && this.registeredMaps.has(this.activeMapName)) {
      const geo: Record<string, unknown> = {
        map: this.activeMapName,
        roam: this.roam,
        zoom: this.currentZoom,
        aspectScale: this.geoAspectScale,
        itemStyle: {
          areaColor: defaultArea,
          borderColor: defaultBorder,
          borderWidth: 0.7,
        },
        emphasis: {
          label: { show: false },
          itemStyle: { areaColor: defaultEmphasis },
        },
      };
      if (this.currentCenter) {
        geo.center = this.currentCenter;
      }
      option.geo = geo;
    }

    if (activeVisualMap) {
      option.visualMap = activeVisualMap;
    }

    if (this.toolboxConfig) {
      option.toolbox = this.toolboxConfig;
    }

    if (this.customOption) {
      return { ...option, ...this.customOption } as EChartsCoreOption;
    }
    return option as EChartsCoreOption;
  }

  private renderOption(): void {
    if (!this.map) return;
    this.map.setOption(this.buildOption(), true);
  }

  private renderLayerControl(): void {
    if (!this.rootEl || !this.layerControlPosition) return;
    if (this.layerControlEl) {
      this.layerControlEl.remove();
      this.layerControlEl = null;
    }
    const panel = document.createElement('div');
    panel.className = `anymap-echarts-panel anymap-echarts-pos-${this.layerControlPosition}`;
    const header = document.createElement('div');
    header.className = 'anymap-echarts-panel-title';
    header.textContent = 'Layers';
    panel.appendChild(header);

    for (const id of this.layerOrder) {
      const rec = this.layers.get(id);
      if (!rec) continue;
      const row = document.createElement('label');
      row.className = 'anymap-echarts-layer-row';
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.checked = rec.visible;
      cb.addEventListener('change', () => {
        rec.visible = cb.checked;
        this.renderOption();
      });
      const span = document.createElement('span');
      span.textContent = rec.id;
      row.appendChild(cb);
      row.appendChild(span);
      panel.appendChild(row);
    }

    this.rootEl.appendChild(panel);
    this.layerControlEl = panel;
  }

  private renderLegends(): void {
    if (!this.rootEl) return;
    for (const el of this.legendEls.values()) {
      el.remove();
    }
    this.legendEls.clear();

    for (const cfg of this.legends.values()) {
      const panel = document.createElement('div');
      panel.className = `anymap-echarts-panel anymap-echarts-pos-${cfg.position}`;
      const title = document.createElement('div');
      title.className = 'anymap-echarts-panel-title';
      title.textContent = cfg.title;
      panel.appendChild(title);

      for (const item of cfg.items) {
        const row = document.createElement('div');
        row.className = 'anymap-echarts-legend-row';
        const swatch = document.createElement('span');
        swatch.className = 'anymap-echarts-legend-swatch';
        swatch.style.backgroundColor = item.color;
        const label = document.createElement('span');
        label.textContent = item.label;
        row.appendChild(swatch);
        row.appendChild(label);
        panel.appendChild(row);
      }

      this.rootEl.appendChild(panel);
      this.legendEls.set(cfg.id, panel);
    }
  }

  destroy(): void {
    this.removeModelListeners();
    if (this.resizeObserver) {
      this.resizeObserver.disconnect();
      this.resizeObserver = null;
    }
    if (this.map) {
      this.map.dispose();
      this.map = null;
    }
    if (this.layerControlEl) {
      this.layerControlEl.remove();
      this.layerControlEl = null;
    }
    for (const el of this.legendEls.values()) {
      el.remove();
    }
    this.legendEls.clear();
    if (this.rootEl) {
      this.rootEl.remove();
      this.rootEl = null;
    }
    this.canvasEl = null;
  }
}
