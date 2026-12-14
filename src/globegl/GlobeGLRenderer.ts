/**
 * Globe.gl (Three.js) 3D storytelling globe renderer for anymap-ts.
 *
 * Supports animated 3D arcs, extruded points/spikes, pulsing rings, 3D elevated
 * GeoJSON polygons and choropleths, 3D hex-bins, animated paths, 3D surface
 * labels, atmosphere glow, auto-rotation, and interactive camera control with
 * zero API key required.
 */

import Globe, { type GlobeInstance } from 'globe.gl';
import type { Feature, FeatureCollection } from 'geojson';
import { BaseMapRenderer } from '../core/BaseMapRenderer';
import {
  AnymapLayerControl,
  type LayerControlEntry,
  type LayerSymbolKind,
} from '../core/LayerControl';
import {
  CORNER_POSITION_STYLES,
  createErrorBanner,
  createLegendPanel,
  normalizeCornerPosition,
} from '../core/overlayUi';
import { COLOR_RAMPS } from '../utils/colors';
import { escapeHtml, sanitizeCssColor } from '../utils/html';
import type { MapWidgetModel } from '../types/anywidget';

const THREE_GLOBE_ASSET_BASE = 'https://unpkg.com/three-globe@2.45.7/example/img';

export const GLOBE_TEXTURE_PRESETS: Record<string, { globe: string; bump: string; bg: string }> = {
  'blue-marble': {
    globe: `${THREE_GLOBE_ASSET_BASE}/earth-blue-marble.jpg`,
    bump: `${THREE_GLOBE_ASSET_BASE}/earth-topology.png`,
    bg: `${THREE_GLOBE_ASSET_BASE}/night-sky.png`,
  },
  night: {
    globe: `${THREE_GLOBE_ASSET_BASE}/earth-night.jpg`,
    bump: `${THREE_GLOBE_ASSET_BASE}/earth-topology.png`,
    bg: `${THREE_GLOBE_ASSET_BASE}/night-sky.png`,
  },
  day: {
    globe: `${THREE_GLOBE_ASSET_BASE}/earth-day.jpg`,
    bump: `${THREE_GLOBE_ASSET_BASE}/earth-topology.png`,
    bg: `${THREE_GLOBE_ASSET_BASE}/night-sky.png`,
  },
  dark: {
    globe: `${THREE_GLOBE_ASSET_BASE}/earth-dark.jpg`,
    bump: '',
    bg: `${THREE_GLOBE_ASSET_BASE}/night-sky.png`,
  },
  topology: {
    globe: `${THREE_GLOBE_ASSET_BASE}/earth-topology.png`,
    bump: `${THREE_GLOBE_ASSET_BASE}/earth-topology.png`,
    bg: `${THREE_GLOBE_ASSET_BASE}/night-sky.png`,
  },
  none: {
    globe: '',
    bump: '',
    bg: '',
  },
};

function getOwn<T>(record: Record<string, T>, key: string): T | undefined {
  return Object.prototype.hasOwnProperty.call(record, key) ? record[key] : undefined;
}

function toFiniteNumber(value: unknown): number {
  if (typeof value === 'number') return Number.isFinite(value) ? value : NaN;
  if (typeof value === 'string' && value.trim() !== '') {
    const n = Number(value);
    return Number.isFinite(n) ? n : NaN;
  }
  return NaN;
}

function finiteOr(value: unknown, fallback: number): number {
  const n = toFiniteNumber(value);
  return Number.isFinite(n) ? n : fallback;
}

/**
 * Convert a web-map zoom level `[0..12]` into a Globe.gl camera altitude `[0.15..4.0]`.
 */
export function zoomToAltitude(zoom: number): number {
  const z = Number.isFinite(zoom) ? Math.max(0, Math.min(12, zoom)) : 2.0;
  return Math.max(0.15, Math.min(4.0, 2.5 * Math.pow(0.76, z - 2)));
}

/**
 * Convert a Globe.gl camera altitude back to an approximate zoom level.
 */
export function altitudeToZoom(altitude: number): number {
  if (!Number.isFinite(altitude) || altitude <= 0) return 2.0;
  return Math.max(0, Math.min(12, 2 + Math.log(altitude / 2.5) / Math.log(0.76)));
}

const PRELOADED_FACTORY_KEY = Symbol.for('anymap-ts.globegl.factory');

type GlobeFactory = (el: HTMLElement, config?: Record<string, unknown>) => GlobeInstance;

interface LayerEntry {
  id: string;
  kind: 'arcs' | 'points' | 'rings' | 'polygons' | 'hexbins' | 'paths' | 'labels';
  visible: boolean;
  items: Record<string, unknown>[];
  options: Record<string, unknown>;
  autoLegendId?: string;
  companionIds?: string[];
  hiddenFromControl?: boolean;
}

/**
 * Globe.gl renderer extending BaseMapRenderer.
 */
export class GlobeGLRenderer extends BaseMapRenderer<GlobeInstance> {
  private stageEl: HTMLDivElement | null = null;
  private resizeObserver: ResizeObserver | null = null;
  private layerControl: AnymapLayerControl | null = null;
  private layerControlEl: HTMLDivElement | null = null;
  private legendElements: globalThis.Map<string, HTMLDivElement> = new globalThis.Map();
  private trackedLayers: globalThis.Map<string, LayerEntry> = new globalThis.Map();
  private markers: globalThis.Map<string, Record<string, unknown>> = new globalThis.Map();
  private controlsEndListener: (() => void) | null = null;
  private isDestroyed = false;

  constructor(model: MapWidgetModel, el: HTMLElement) {
    super(model, el);
    this.registerMethods();
  }

  async initialize(): Promise<void> {
    this.createMapContainer();
    if (!this.mapContainer) return;
    this.mapContainer.classList.add('anymap-globegl-container');

    const stage = document.createElement('div');
    stage.className = 'anymap-globegl-stage';
    this.mapContainer.appendChild(stage);
    this.stageEl = stage;

    try {
      this.map = this.createMap();
    } catch (err) {
      if (this.isDestroyed) return;
      const msg = err instanceof Error ? err.message : String(err);
      this.renderErrorBanner(msg);
      this.sendEvent('error', { message: msg });
      return;
    }

    this.applyAppearance();
    this.applyInitialPov();
    this.setupModelListeners();
    this.setupGlobeEvents();
    this.setupResizeObserver();

    this.isMapReady = true;
    this.processJsCalls();
    this.processPendingCalls();
    await this.flushCallQueue();
    if (this.isDestroyed || !this.map) return;

    this.syncAllDataLayers();
    this.sendEvent('load', { backend: 'globegl' });
  }

  protected createMap(): GlobeInstance {
    if (!this.stageEl) throw new Error('Globe stage element not initialized');
    const preloaded = (globalThis as unknown as Record<symbol, GlobeFactory | undefined>)[
      PRELOADED_FACTORY_KEY
    ];
    const config = {
      rendererConfig: { antialias: true, preserveDrawingBuffer: true },
    };
    const instance = preloaded
      ? preloaded(this.stageEl, config)
      : new Globe(this.stageEl, config);

    const rect = this.stageEl.getBoundingClientRect();
    const width = Math.max(320, Math.round(rect.width || 800));
    const height = Math.max(280, Math.round(rect.height || 520));
    instance.width(width).height(height);
    return instance;
  }

  private applyAppearance(): void {
    if (!this.map) return;
    const presetKey = String(this.model.get('globe_texture') || 'blue-marble').toLowerCase();
    const preset = getOwn(GLOBE_TEXTURE_PRESETS, presetKey) ?? GLOBE_TEXTURE_PRESETS['blue-marble'];

    const globeImg = String(this.model.get('globe_image_url') || '') || preset.globe;
    const bumpImg = String(this.model.get('bump_image_url') || '') || preset.bump;
    const bgImg = String(this.model.get('background_image_url') || '') || preset.bg;
    const bgColor = sanitizeCssColor(String(this.model.get('background_color') || '#020617'));
    const showAtmo = this.model.get('show_atmosphere') !== false;
    const atmoColor = sanitizeCssColor(String(this.model.get('atmosphere_color') || '#38bdf8'));
    const atmoAlt = Number(this.model.get('atmosphere_altitude') ?? 0.18);
    const showGrat = Boolean(this.model.get('show_graticules'));

    this.map.globeImageUrl(globeImg);
    this.map.bumpImageUrl(bumpImg);
    this.map.backgroundImageUrl(bgImg || null);
    this.map.backgroundColor(bgColor);
    this.map.showAtmosphere(showAtmo);
    this.map.atmosphereColor(atmoColor);
    this.map.atmosphereAltitude(Number.isFinite(atmoAlt) ? Math.max(0, Math.min(1, atmoAlt)) : 0.18);
    this.map.showGraticules(showGrat);

    this.applyAutoRotate();
  }

  private applyInitialPov(): void {
    if (!this.map) return;
    const center = (this.model.get('center') as [number, number] | undefined) ?? [0, 20];
    const altRaw = toFiniteNumber(this.model.get('altitude'));
    const zoom = finiteOr(this.model.get('zoom'), 2.0);
    const altitude = Number.isFinite(altRaw) && altRaw > 0 ? altRaw : zoomToAltitude(zoom);
    this.map.pointOfView({ lat: Number(center[1] ?? 20), lng: Number(center[0] ?? 0), altitude }, 0);
  }

  private applyAutoRotate(): void {
    if (!this.map || typeof this.map.controls !== 'function') return;
    const controls = this.map.controls();
    if (!controls) return;
    controls.autoRotate = Boolean(this.model.get('auto_rotate'));
    const speed = Number(this.model.get('auto_rotate_speed') ?? 0.6);
    controls.autoRotateSpeed = Number.isFinite(speed) ? speed : 0.6;
  }

  private setupGlobeEvents(): void {
    if (!this.map) return;
    if (typeof this.map.onGlobeClick === 'function') {
      this.map.onGlobeClick((coords: { lat: number; lng: number }) => {
        if (this.isDestroyed) return;
        this.model.set('clicked', { lng: coords.lng, lat: coords.lat });
        this.sendEvent('click', { lng: coords.lng, lat: coords.lat });
        this.model.save_changes();
      });
    }
    if (typeof this.map.controls === 'function') {
      const controls = this.map.controls();
      if (controls && typeof controls.addEventListener === 'function') {
        this.controlsEndListener = () => {
          if (this.isDestroyed || !this.map) return;
          const pov = this.map.pointOfView();
          if (pov && Number.isFinite(pov.lng) && Number.isFinite(pov.lat)) {
            this.model.set('current_center', [pov.lng, pov.lat]);
            this.model.set('current_zoom', altitudeToZoom(pov.altitude));
            this.model.save_changes();
          }
        };
        controls.addEventListener('end', this.controlsEndListener);
      }
    }
  }

  private setupResizeObserver(): void {
    if (!this.stageEl || typeof ResizeObserver === 'undefined') return;
    this.resizeObserver = new ResizeObserver(() => {
      if (this.isDestroyed || !this.map || !this.stageEl) return;
      const rect = this.stageEl.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0) {
        this.map.width(Math.round(rect.width)).height(Math.round(rect.height));
      }
    });
    this.resizeObserver.observe(this.stageEl);
  }

  protected override setupModelListeners(): void {
    super.setupModelListeners();
    const bind = (ev: string, fn: () => void): void => {
      this.model.on(ev, fn);
      this.modelListeners.push(() => this.model.off(ev, fn));
    };
    bind('change:auto_rotate', () => this.applyAutoRotate());
    bind('change:auto_rotate_speed', () => this.applyAutoRotate());
    bind('change:show_atmosphere', () => {
      if (this.map) this.map.showAtmosphere(this.model.get('show_atmosphere') !== false);
    });
    bind('change:show_graticules', () => {
      if (this.map) this.map.showGraticules(Boolean(this.model.get('show_graticules')));
    });
    for (const trait of [
      'globe_texture',
      'globe_image_url',
      'bump_image_url',
      'background_image_url',
      'background_color',
      'atmosphere_color',
      'atmosphere_altitude',
    ]) {
      bind(`change:${trait}`, () => this.applyAppearance());
    }
  }

  protected onCenterChange(): void {
    if (!this.map) return;
    const c = this.model.get('center') as [number, number] | undefined;
    if (Array.isArray(c) && c.length >= 2) {
      this.map.pointOfView({ lng: Number(c[0]), lat: Number(c[1]) }, 400);
    }
  }

  protected onZoomChange(): void {
    if (!this.map) return;
    const z = Number(this.model.get('zoom') ?? 2);
    if (Number.isFinite(z)) {
      this.map.pointOfView({ altitude: zoomToAltitude(z) }, 400);
    }
  }

  protected onStyleChange(): void {
    this.applyAppearance();
  }

  // -------------------------------------------------------------------------
  // Data Synchronization (Composes multiple named layers per Globe.gl channel)
  // -------------------------------------------------------------------------

  private syncAllDataLayers(): void {
    if (!this.map || this.isDestroyed) return;
    this.syncArcs();
    this.syncPoints();
    this.syncRings();
    this.syncPolygons();
    this.syncHexBins();
    this.syncPaths();
    this.syncLabels();
  }

  private collectVisible(kind: LayerEntry['kind']): LayerEntry[] {
    const out: LayerEntry[] = [];
    for (const entry of this.trackedLayers.values()) {
      if (entry.kind === kind && entry.visible) out.push(entry);
    }
    return out;
  }

  private syncArcs(): void {
    if (!this.map) return;
    const entries = this.collectVisible('arcs');
    const combined = entries.flatMap((e) => e.items);
    const opts = entries[entries.length - 1]?.options || {};
    this.map
      .arcsData(combined)
      .arcStartLat((d: object) => Number((d as Record<string, unknown>).startLat ?? 0))
      .arcStartLng((d: object) => Number((d as Record<string, unknown>).startLng ?? 0))
      .arcEndLat((d: object) => Number((d as Record<string, unknown>).endLat ?? 0))
      .arcEndLng((d: object) => Number((d as Record<string, unknown>).endLng ?? 0))
      .arcColor((d: object) => {
        const rec = d as Record<string, unknown>;
        const c = rec.color ?? rec.__color ?? ['#38bdf8', '#f43f5e'];
        return Array.isArray(c)
          ? c.map((x) => sanitizeCssColor(String(x)))
          : sanitizeCssColor(String(c));
      })
      .arcAltitude((d: object) => {
        const rec = d as Record<string, unknown>;
        const a = toFiniteNumber(rec.altitude);
        if (Number.isFinite(a)) return a;
        const fallback = toFiniteNumber(rec.__altitude);
        return Number.isFinite(fallback) ? fallback : null;
      })
      .arcStroke((d: object) => {
        const rec = d as Record<string, unknown>;
        return finiteOr(rec.stroke, finiteOr(rec.__stroke, 0.6));
      })
      .arcDashLength((d: object) => {
        const rec = d as Record<string, unknown>;
        return finiteOr(rec.dashLength, finiteOr(rec.__dashLength, finiteOr(opts.dashLength, 0.45)));
      })
      .arcDashGap((d: object) => {
        const rec = d as Record<string, unknown>;
        return finiteOr(rec.dashGap, finiteOr(rec.__dashGap, finiteOr(opts.dashGap, 0.25)));
      })
      .arcDashAnimateTime((d: object) => {
        const rec = d as Record<string, unknown>;
        return finiteOr(rec.dashAnimateTime, finiteOr(rec.__dashAnimateTime, finiteOr(opts.dashAnimateTime, 2200)));
      })
      .arcLabel((d: object) => escapeHtml(String((d as Record<string, unknown>).label || '')));
  }

  private syncPoints(): void {
    if (!this.map) return;
    const entries = this.collectVisible('points');
    const combined = [
      ...entries.flatMap((e) => e.items),
      ...Array.from(this.markers.values()).filter((m) => m.visible !== false),
    ];
    this.map
      .pointsData(combined)
      .pointLat((d: object) => Number((d as Record<string, unknown>).lat ?? 0))
      .pointLng((d: object) => Number((d as Record<string, unknown>).lng ?? 0))
      .pointAltitude((d: object) => {
        const rec = d as Record<string, unknown>;
        return finiteOr(rec.altitude, finiteOr(rec.__altitude, 0.1));
      })
      .pointRadius((d: object) => {
        const rec = d as Record<string, unknown>;
        return finiteOr(rec.radius, finiteOr(rec.__radius, 0.4));
      })
      .pointColor((d: object) => {
        const rec = d as Record<string, unknown>;
        return sanitizeCssColor(String(rec.color ?? rec.__color ?? '#f59e0b'));
      })
      .pointLabel((d: object) => escapeHtml(String((d as Record<string, unknown>).label || '')));
  }

  private syncRings(): void {
    if (!this.map) return;
    const entries = this.collectVisible('rings');
    const combined = entries.flatMap((e) => e.items);
    this.map
      .ringsData(combined)
      .ringLat((d: object) => Number((d as Record<string, unknown>).lat ?? 0))
      .ringLng((d: object) => Number((d as Record<string, unknown>).lng ?? 0))
      .ringColor((d: object) => {
        const rec = d as Record<string, unknown>;
        const c = sanitizeCssColor(String(rec.color ?? rec.__color ?? '#38bdf8'));
        return () => c;
      })
      .ringMaxRadius((d: object) => {
        const rec = d as Record<string, unknown>;
        return finiteOr(rec.maxRadius, finiteOr(rec.__maxRadius, 4));
      })
      .ringPropagationSpeed((d: object) => {
        const rec = d as Record<string, unknown>;
        return finiteOr(rec.propagationSpeed, finiteOr(rec.__propagationSpeed, 2));
      })
      .ringRepeatPeriod((d: object) => {
        const rec = d as Record<string, unknown>;
        return finiteOr(rec.repeatPeriod, finiteOr(rec.__repeatPeriod, 1200));
      });
  }

  private syncPolygons(): void {
    if (!this.map) return;
    const entries = this.collectVisible('polygons');
    const combined = entries.flatMap((e) => e.items);
    this.map
      .polygonsData(combined)
      .polygonCapColor((d: object) =>
        sanitizeCssColor(String((d as Record<string, unknown>).__capColor || 'rgba(56,189,248,0.75)')),
      )
      .polygonSideColor((d: object) =>
        sanitizeCssColor(String((d as Record<string, unknown>).__sideColor || 'rgba(15,23,42,0.55)')),
      )
      .polygonStrokeColor((d: object) =>
        sanitizeCssColor(String((d as Record<string, unknown>).__strokeColor || '#e2e8f0')),
      )
      .polygonAltitude((d: object) => {
        const a = toFiniteNumber((d as Record<string, unknown>).__altitude);
        return Number.isFinite(a) ? a : 0.02;
      })
      .polygonLabel((d: object) => {
        const lbl = String((d as Record<string, unknown>).__label || '');
        return lbl ? `<div style="background:rgba(15,23,42,0.92);color:#f8fafc;padding:4px 8px;border-radius:4px;font-size:12px;">${escapeHtml(lbl)}</div>` : '';
      });
  }

  private syncHexBins(): void {
    if (!this.map) return;
    const entries = this.collectVisible('hexbins');
    const combined = entries.flatMap((e) => e.items);
    const opts = entries[entries.length - 1]?.options || {};
    const topColor = sanitizeCssColor(String(opts.topColor || '#f59e0b'));
    const sideColor = sanitizeCssColor(String(opts.sideColor || '#b45309'));
    const altScale = finiteOr(opts.altitudeScale, 0.005);
    this.map
      .hexBinPointsData(combined)
      .hexBinPointLat((d: object) => Number((d as Record<string, unknown>).lat ?? 0))
      .hexBinPointLng((d: object) => Number((d as Record<string, unknown>).lng ?? 0))
      .hexBinPointWeight((d: object) => finiteOr((d as Record<string, unknown>).weight, 1))
      .hexBinResolution(Math.max(1, Math.min(6, Math.round(finiteOr(opts.resolution, 3)))))
      .hexMargin(finiteOr(opts.margin, 0.25))
      .hexAltitude((bin: { sumWeight: number }) => Math.min(1.0, bin.sumWeight * altScale))
      .hexTopColor(() => topColor)
      .hexSideColor(() => sideColor);
  }

  private syncPaths(): void {
    if (!this.map) return;
    const entries = this.collectVisible('paths');
    const combined = entries.flatMap((e) => e.items);
    const opts = entries[entries.length - 1]?.options || {};
    this.map
      .pathsData(combined)
      .pathPoints((d: object) => ((d as Record<string, unknown>).points as unknown[]) || [])
      .pathPointLat((pt: unknown) => Number((pt as number[])[0] ?? 0))
      .pathPointLng((pt: unknown) => Number((pt as number[])[1] ?? 0))
      .pathPointAlt((pt: unknown) => finiteOr((pt as number[])[2], 0.02))
      .pathColor((d: object) => {
        const rec = d as Record<string, unknown>;
        return sanitizeCssColor(String(rec.color ?? rec.__color ?? '#34d399'));
      })
      .pathStroke((d: object) => {
        const rec = d as Record<string, unknown>;
        return finiteOr(rec.stroke, finiteOr(rec.__stroke, finiteOr(opts.stroke, 1.5)));
      })
      .pathDashLength((d: object) => {
        const rec = d as Record<string, unknown>;
        return finiteOr(rec.dashLength, finiteOr(rec.__dashLength, finiteOr(opts.dashLength, 0.1)));
      })
      .pathDashGap((d: object) => {
        const rec = d as Record<string, unknown>;
        return finiteOr(rec.dashGap, finiteOr(rec.__dashGap, finiteOr(opts.dashGap, 0.02)));
      })
      .pathDashAnimateTime((d: object) => {
        const rec = d as Record<string, unknown>;
        return finiteOr(rec.dashAnimateTime, finiteOr(rec.__dashAnimateTime, finiteOr(opts.dashAnimateTime, 4000)));
      })
      .pathLabel((d: object) => escapeHtml(String((d as Record<string, unknown>).label || '')));
  }

  private syncLabels(): void {
    if (!this.map) return;
    const entries = this.collectVisible('labels');
    const combined = entries.flatMap((e) => e.items);
    this.map
      .labelsData(combined)
      .labelLat((d: object) => Number((d as Record<string, unknown>).lat ?? 0))
      .labelLng((d: object) => Number((d as Record<string, unknown>).lng ?? 0))
      .labelText((d: object) => String((d as Record<string, unknown>).text || ''))
      .labelSize((d: object) => {
        const rec = d as Record<string, unknown>;
        return finiteOr(rec.size, finiteOr(rec.__size, 0.8));
      })
      .labelDotRadius((d: object) => {
        const rec = d as Record<string, unknown>;
        return finiteOr(rec.dotRadius, finiteOr(rec.__dotRadius, 0.35));
      })
      .labelColor((d: object) => {
        const rec = d as Record<string, unknown>;
        return sanitizeCssColor(String(rec.color ?? rec.__color ?? '#f8fafc'));
      })
      .labelAltitude((d: object) => {
        const rec = d as Record<string, unknown>;
        return finiteOr(rec.altitude, finiteOr(rec.__altitude, 0.015));
      });
  }

  // -------------------------------------------------------------------------
  // Method Registry & Handlers
  // -------------------------------------------------------------------------

  private registerMethods(): void {
    this.registerMethod('setCenter', this.handleSetCenter.bind(this));
    this.registerMethod('setZoom', this.handleSetZoom.bind(this));
    this.registerMethod('flyTo', this.handleFlyTo.bind(this));
    this.registerMethod('fitBounds', this.handleFitBounds.bind(this));
    this.registerMethod('setPointOfView', this.handleSetPointOfView.bind(this));
    this.registerMethod('setAutoRotate', this.handleSetAutoRotate.bind(this));
    this.registerMethod('setGlobeTexture', this.handleSetGlobeTexture.bind(this));
    this.registerMethod('setAtmosphere', this.handleSetAtmosphere.bind(this));

    this.registerMethod('addArcs', this.handleAddArcs.bind(this));
    this.registerMethod('addPoints', this.handleAddPoints.bind(this));
    this.registerMethod('addRings', this.handleAddRings.bind(this));
    this.registerMethod('addPolygons', this.handleAddPolygons.bind(this));
    this.registerMethod('addGeoJSON', this.handleAddGeoJSON.bind(this));
    this.registerMethod('addChoropleth', this.handleAddChoropleth.bind(this));
    this.registerMethod('addHexBins', this.handleAddHexBins.bind(this));
    this.registerMethod('addPaths', this.handleAddPaths.bind(this));
    this.registerMethod('addLabels', this.handleAddLabels.bind(this));
    this.registerMethod('addMarker', this.handleAddMarker.bind(this));
    this.registerMethod('removeMarker', this.handleRemoveMarker.bind(this));

    this.registerMethod('setVisibility', this.handleSetVisibility.bind(this));
    this.registerMethod('removeLayer', this.handleRemoveLayer.bind(this));
    this.registerMethod('addLayerControl', this.handleAddLayerControl.bind(this));
    this.registerMethod('removeLayerControl', this.handleRemoveLayerControl.bind(this));
    this.registerMethod('addLegend', this.handleAddLegend.bind(this));
    this.registerMethod('removeLegend', this.handleRemoveLegend.bind(this));
  }

  private handleSetCenter(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const lng = Number(args[0] ?? kwargs.lng ?? 0);
    const lat = Number(args[1] ?? kwargs.lat ?? 0);
    this.map.pointOfView({ lng, lat }, 600);
  }

  private handleSetZoom(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const z = Number(args[0] ?? kwargs.zoom ?? 2);
    this.map.pointOfView({ altitude: zoomToAltitude(z) }, 600);
  }

  private handleFlyTo(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const lng = Number(args[0] ?? kwargs.lng ?? 0);
    const lat = Number(args[1] ?? kwargs.lat ?? 0);
    const pov: { lng: number; lat: number; altitude?: number } = { lng, lat };
    const alt = toFiniteNumber(kwargs.altitude);
    if (Number.isFinite(alt) && alt > 0) {
      pov.altitude = alt;
    } else if (kwargs.zoom !== undefined && kwargs.zoom !== null) {
      pov.altitude = zoomToAltitude(Number(kwargs.zoom));
    }
    const duration = Number.isFinite(toFiniteNumber(kwargs.duration)) ? toFiniteNumber(kwargs.duration) : 1200;
    this.map.pointOfView(pov, duration);
  }

  private handleFitBounds(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const raw = (kwargs.bounds ?? args[0]) as unknown;
    let west: number;
    let south: number;
    let east: number;
    let north: number;
    if (Array.isArray(raw) && raw.length >= 4) {
      [west, south, east, north] = raw.slice(0, 4).map(Number);
    } else if (
      Array.isArray(raw) &&
      raw.length === 2 &&
      Array.isArray(raw[0]) &&
      Array.isArray(raw[1])
    ) {
      [west, south] = (raw[0] as unknown[]).map(Number);
      [east, north] = (raw[1] as unknown[]).map(Number);
    } else {
      return;
    }
    if (![west, south, east, north].every((v) => Number.isFinite(v))) return;
    const eastN = east < west ? east + 360 : east;
    let lng = (west + eastN) / 2;
    if (lng > 180 || lng < -180) {
      lng = ((((lng + 180) % 360) + 360) % 360) - 180;
    }
    const lat = (south + north) / 2;
    const maxSpan = Math.max(Math.abs(eastN - west), Math.abs(north - south), 0.01);
    const zoom = Math.max(0, Math.min(12, Math.log2(360 / maxSpan)));
    const altitude = zoomToAltitude(zoom);
    const duration = Number.isFinite(toFiniteNumber(kwargs.duration))
      ? toFiniteNumber(kwargs.duration)
      : 1000;
    this.map.pointOfView({ lng, lat, altitude }, duration);
  }

  private handleSetPointOfView(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const pov: { lat?: number; lng?: number; altitude?: number } = {};
    if (kwargs.lat !== undefined) pov.lat = Number(kwargs.lat);
    if (kwargs.lng !== undefined) pov.lng = Number(kwargs.lng);
    if (kwargs.altitude !== undefined) pov.altitude = Number(kwargs.altitude);
    const duration = Number.isFinite(toFiniteNumber(kwargs.duration)) ? toFiniteNumber(kwargs.duration) : 1000;
    this.map.pointOfView(pov, duration);
  }

  private handleSetAutoRotate(args: unknown[], kwargs: Record<string, unknown>): void {
    const enabled = Boolean(args[0] ?? kwargs.enabled ?? true);
    const speed = toFiniteNumber(kwargs.speed);
    this.model.set('auto_rotate', enabled);
    if (Number.isFinite(speed)) this.model.set('auto_rotate_speed', speed);
    this.applyAutoRotate();
  }

  private handleSetGlobeTexture(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    const name = String(args[0] ?? kwargs.texture ?? 'blue-marble').toLowerCase();
    const preset = getOwn(GLOBE_TEXTURE_PRESETS, name);
    const globeUrl = String(kwargs.globeImageUrl || preset?.globe || '');
    const bumpUrl = String(kwargs.bumpImageUrl || preset?.bump || '');
    const bgUrl = String(kwargs.backgroundImageUrl || preset?.bg || '');
    this.map.globeImageUrl(globeUrl);
    this.map.bumpImageUrl(bumpUrl);
    if (name === 'none' || bgUrl) {
      this.map.backgroundImageUrl(bgUrl || null);
    }
  }

  private handleSetAtmosphere(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.map) return;
    if (kwargs.show !== undefined) this.map.showAtmosphere(Boolean(kwargs.show));
    if (typeof kwargs.color === 'string') this.map.atmosphereColor(sanitizeCssColor(kwargs.color));
    const alt = toFiniteNumber(kwargs.altitude);
    if (Number.isFinite(alt)) this.map.atmosphereAltitude(Math.max(0, Math.min(1, alt)));
  }

  private handleAddArcs(_args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(kwargs.name || kwargs.id || `arcs-${Date.now()}`);
    const rawItems = Array.isArray(kwargs.data) ? (kwargs.data as Record<string, unknown>[]) : [];
    const items = rawItems.map((it) => ({
      ...it,
      __color: kwargs.color,
      __stroke: kwargs.stroke,
      __altitude: kwargs.altitude,
      __dashLength: kwargs.dashLength,
      __dashGap: kwargs.dashGap,
      __dashAnimateTime: kwargs.dashAnimateTime,
    }));
    this.trackedLayers.set(id, { id, kind: 'arcs', visible: kwargs.visible !== false, items, options: kwargs });
    this.syncArcs();
    this.refreshLayerControl();
  }

  private handleAddPoints(_args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(kwargs.name || kwargs.id || `points-${Date.now()}`);
    const rawItems = Array.isArray(kwargs.data) ? (kwargs.data as Record<string, unknown>[]) : [];
    const items = rawItems.map((it) => ({
      ...it,
      __color: kwargs.color,
      __radius: kwargs.radius,
      __altitude: kwargs.altitude,
    }));
    this.trackedLayers.set(id, {
      id,
      kind: 'points',
      visible: kwargs.visible !== false,
      items,
      options: kwargs,
      hiddenFromControl: Boolean(kwargs.__hiddenFromControl),
    });
    this.syncPoints();
    this.refreshLayerControl();
  }

  private handleAddRings(_args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(kwargs.name || kwargs.id || `rings-${Date.now()}`);
    const rawItems = Array.isArray(kwargs.data) ? (kwargs.data as Record<string, unknown>[]) : [];
    const items = rawItems.map((it) => ({
      ...it,
      __color: kwargs.color,
      __maxRadius: kwargs.maxRadius,
      __propagationSpeed: kwargs.propagationSpeed,
      __repeatPeriod: kwargs.repeatPeriod,
    }));
    this.trackedLayers.set(id, { id, kind: 'rings', visible: kwargs.visible !== false, items, options: kwargs });
    this.syncRings();
    this.refreshLayerControl();
  }

  private normalizeFeatures(data: unknown): Feature[] {
    if (!data || typeof data !== 'object') return [];
    const obj = data as Record<string, unknown>;
    if (obj.type === 'FeatureCollection' && Array.isArray(obj.features)) {
      return obj.features as Feature[];
    }
    if (obj.type === 'Feature') {
      return [obj as unknown as Feature];
    }
    if (typeof obj.type === 'string' && 'coordinates' in obj) {
      return [{ type: 'Feature', properties: {}, geometry: obj as unknown as Feature['geometry'] }];
    }
    return [];
  }

  private handleAddPolygons(_args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(kwargs.name || kwargs.id || `polygons-${Date.now()}`);
    const features = this.normalizeFeatures(kwargs.data).filter(
      (f) => f.geometry && (f.geometry.type === 'Polygon' || f.geometry.type === 'MultiPolygon'),
    );
    const capColor = String(kwargs.capColor || kwargs.color || 'rgba(56,189,248,0.75)');
    const sideColor = String(kwargs.sideColor || 'rgba(15,23,42,0.55)');
    const strokeColor = String(kwargs.strokeColor || '#e2e8f0');
    const altitude = toFiniteNumber(kwargs.altitude);
    const labelProp = String(kwargs.labelProperty || 'name');

    const decorated = features.map((f) => {
      const props = (f.properties || {}) as Record<string, unknown>;
      return {
        ...f,
        __capColor: capColor,
        __sideColor: sideColor,
        __strokeColor: strokeColor,
        __altitude: Number.isFinite(altitude) ? altitude : 0.02,
        __label: props[labelProp] !== undefined ? String(props[labelProp]) : '',
      };
    });
    this.trackedLayers.set(id, {
      id,
      kind: 'polygons',
      visible: kwargs.visible !== false,
      items: decorated,
      options: kwargs,
    });
    this.syncPolygons();
    this.refreshLayerControl();
  }

  private handleAddGeoJSON(_args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(kwargs.name || kwargs.id || `geojson-${Date.now()}`);
    const features = this.normalizeFeatures(kwargs.data);
    const polys = features.filter(
      (f) => f.geometry && (f.geometry.type === 'Polygon' || f.geometry.type === 'MultiPolygon'),
    );
    const lines = features.filter(
      (f) => f.geometry && (f.geometry.type === 'LineString' || f.geometry.type === 'MultiLineString'),
    );
    const pts = features.filter(
      (f) => f.geometry && (f.geometry.type === 'Point' || f.geometry.type === 'MultiPoint'),
    );

    // Validate and prepare all geometry groups before mutating trackedLayers
    const pathItems: Record<string, unknown>[] = [];
    const optAlt = toFiniteNumber(kwargs.altitude);
    for (const f of lines) {
      const props = (f.properties || {}) as Record<string, unknown>;
      const label = String(props.name || props.title || '');
      const rawCoords = (f.geometry as { coordinates?: unknown }).coordinates;
      const rawLines =
        f.geometry.type === 'LineString'
          ? Array.isArray(rawCoords)
            ? [rawCoords]
            : []
          : Array.isArray(rawCoords)
            ? rawCoords
            : [];
      for (const coords of rawLines) {
        if (!Array.isArray(coords) || coords.length < 2) continue;
        const points: number[][] = [];
        for (const c of coords) {
          if (
            !Array.isArray(c) ||
            c.length < 2 ||
            typeof c[0] !== 'number' ||
            typeof c[1] !== 'number' ||
            !Number.isFinite(c[0]) ||
            !Number.isFinite(c[1])
          ) {
            continue;
          }
          const ptAlt = Number.isFinite(optAlt)
            ? optAlt
            : c.length >= 3 && typeof c[2] === 'number' && Number.isFinite(c[2])
              ? c[2]
              : 0.02;
          points.push([c[1], c[0], ptAlt]);
        }
        if (points.length >= 2) {
          pathItems.push({
            points,
            color: String(kwargs.color || '#34d399'),
            label,
          });
        }
      }
    }

    const ptItems: Record<string, unknown>[] = [];
    for (const f of pts) {
      const props = (f.properties || {}) as Record<string, unknown>;
      const rawCoords = (f.geometry as { coordinates?: unknown }).coordinates;
      const rawPts =
        f.geometry.type === 'Point'
          ? Array.isArray(rawCoords)
            ? [rawCoords]
            : []
          : Array.isArray(rawCoords)
            ? rawCoords
            : [];
      for (const coords of rawPts) {
        if (
          !Array.isArray(coords) ||
          coords.length < 2 ||
          typeof coords[0] !== 'number' ||
          typeof coords[1] !== 'number' ||
          !Number.isFinite(coords[0]) ||
          !Number.isFinite(coords[1])
        ) {
          continue;
        }
        ptItems.push({
          lng: coords[0],
          lat: coords[1],
          altitude: finiteOr(kwargs.altitude, 0.08),
          radius: finiteOr(kwargs.radius, 0.45),
          color: String(kwargs.color || '#f59e0b'),
          label: String(props.name || props.title || ''),
        });
      }
    }

    if (this.trackedLayers.has(id)) {
      this.handleRemoveLayer([id], {});
    }

    let primaryId: string | null = null;
    const companions: string[] = [];

    if (polys.length > 0) {
      primaryId = id;
      this.handleAddPolygons([], {
        ...kwargs,
        name: id,
        data: { type: 'FeatureCollection', features: polys } as FeatureCollection,
      });
    }

    if (pathItems.length > 0) {
      const lineId = primaryId ? `__geojson_companion__:${id}:lines` : id;
      this.handleAddPaths([], {
        ...kwargs,
        name: lineId,
        data: pathItems,
        __hiddenFromControl: Boolean(primaryId),
      });
      if (primaryId) {
        companions.push(lineId);
      } else {
        primaryId = lineId;
      }
    }

    if (ptItems.length > 0) {
      const ptId = primaryId ? `__geojson_companion__:${id}:points` : id;
      this.handleAddPoints([], {
        ...kwargs,
        name: ptId,
        data: ptItems,
        __hiddenFromControl: Boolean(primaryId),
      });
      if (primaryId) {
        companions.push(ptId);
      } else {
        primaryId = ptId;
      }
    }

    if (primaryId && companions.length > 0) {
      const primaryEntry = this.trackedLayers.get(primaryId);
      if (primaryEntry) {
        primaryEntry.companionIds = [...(primaryEntry.companionIds || []), ...companions];
      }
    }
  }

  private handleAddChoropleth(_args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(kwargs.name || kwargs.id || `choropleth-${Date.now()}`);
    const column = String(kwargs.column || '');
    const features = this.normalizeFeatures(kwargs.data).filter(
      (f) => f.geometry && (f.geometry.type === 'Polygon' || f.geometry.type === 'MultiPolygon'),
    );
    const cmapKey = String(kwargs.cmap || 'viridis').toLowerCase();
    const ramp = getOwn(COLOR_RAMPS, cmapKey);
    const colors = Array.isArray(kwargs.colors) ? (kwargs.colors as string[]) : ramp ?? COLOR_RAMPS.viridis;

    let minVal = Infinity;
    let maxVal = -Infinity;
    for (const f of features) {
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

    const span = Math.max(1e-9, maxVal - minVal);
    const baseAlt = finiteOr(kwargs.baseAltitude, 0.01);
    const maxAlt = finiteOr(kwargs.maxAltitude, 0.14);
    const extrude = kwargs.extrude !== false;
    const labelProp = String(kwargs.labelProperty || 'name');
    const strokeColor = String(kwargs.strokeColor || '#e2e8f0');
    const sideColor = String(kwargs.sideColor || 'rgba(15,23,42,0.5)');

    const decorated = features.map((f) => {
      const props = (f.properties || {}) as Record<string, unknown>;
      const v = toFiniteNumber(props[column]);
      let color = '#64748b';
      let alt = baseAlt;
      if (Number.isFinite(v)) {
        const t = Math.max(0, Math.min(1, (v - minVal) / span));
        const idx = Math.min(colors.length - 1, Math.floor(t * colors.length));
        color = colors[idx];
        if (extrude) alt = baseAlt + t * (maxAlt - baseAlt);
      }
      const nameStr = props[labelProp] !== undefined ? String(props[labelProp]) : '';
      const valStr = Number.isFinite(v) ? `${column}: ${v}` : `${column}: N/A`;
      return {
        ...f,
        __capColor: color,
        __sideColor: sideColor,
        __strokeColor: strokeColor,
        __altitude: alt,
        __label: nameStr ? `${nameStr} (${valStr})` : valStr,
      };
    });

    const autoLegendId = kwargs.legend !== false ? `__choropleth-${id}` : undefined;
    this.trackedLayers.set(id, {
      id,
      kind: 'polygons',
      visible: kwargs.visible !== false,
      items: decorated,
      options: kwargs,
      autoLegendId,
    });
    if (autoLegendId) {
      const valSpan = Math.abs(maxVal - minVal);
      const decimals = valSpan === 0 ? 1 : valSpan < 0.1 ? 3 : valSpan < 1 ? 2 : 1;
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
    this.syncPolygons();
    this.refreshLayerControl();
  }

  private handleAddHexBins(_args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(kwargs.name || kwargs.id || `hexbins-${Date.now()}`);
    const items = Array.isArray(kwargs.data) ? (kwargs.data as Record<string, unknown>[]) : [];
    this.trackedLayers.set(id, { id, kind: 'hexbins', visible: kwargs.visible !== false, items, options: kwargs });
    this.syncHexBins();
    this.refreshLayerControl();
  }

  private handleAddPaths(_args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(kwargs.name || kwargs.id || `paths-${Date.now()}`);
    const rawItems = Array.isArray(kwargs.data) ? (kwargs.data as Record<string, unknown>[]) : [];
    const items = rawItems.map((it) => ({
      ...it,
      __color: kwargs.color,
      __stroke: kwargs.stroke,
      __dashLength: kwargs.dashLength,
      __dashGap: kwargs.dashGap,
      __dashAnimateTime: kwargs.dashAnimateTime,
    }));
    this.trackedLayers.set(id, {
      id,
      kind: 'paths',
      visible: kwargs.visible !== false,
      items,
      options: kwargs,
      hiddenFromControl: Boolean(kwargs.__hiddenFromControl),
    });
    this.syncPaths();
    this.refreshLayerControl();
  }

  private handleAddLabels(_args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(kwargs.name || kwargs.id || `labels-${Date.now()}`);
    const rawItems = Array.isArray(kwargs.data) ? (kwargs.data as Record<string, unknown>[]) : [];
    const items = rawItems.map((it) => ({
      ...it,
      __color: kwargs.color,
      __size: kwargs.size,
      __dotRadius: kwargs.dotRadius,
      __altitude: kwargs.altitude,
    }));
    this.trackedLayers.set(id, { id, kind: 'labels', visible: kwargs.visible !== false, items, options: kwargs });
    this.syncLabels();
    this.refreshLayerControl();
  }

  private handleAddMarker(_args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(kwargs.id || `marker-${Date.now()}`);
    this.markers.set(id, {
      id,
      lng: Number(kwargs.lng ?? 0),
      lat: Number(kwargs.lat ?? 0),
      altitude: finiteOr(kwargs.altitude, 0.08),
      radius: finiteOr(kwargs.radius, 0.5),
      color: String(kwargs.color || '#ef4444'),
      label: String(kwargs.popup || kwargs.title || ''),
      visible: kwargs.visible !== false,
    });
    this.syncPoints();
  }

  private handleRemoveMarker(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(args[0] ?? kwargs.id ?? '');
    this.markers.delete(id);
    this.syncPoints();
  }

  private handleSetVisibility(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(args[0] ?? kwargs.id ?? kwargs.name ?? '');
    const visible = Boolean(args[1] ?? kwargs.visible ?? true);
    const entry = this.trackedLayers.get(id);
    if (entry) {
      entry.visible = visible;
      for (const cid of entry.companionIds || []) {
        const comp = this.trackedLayers.get(cid);
        if (comp) comp.visible = visible;
      }
      this.syncAllDataLayers();
      this.refreshLayerControl();
      return;
    }
    const marker = this.markers.get(id);
    if (marker) {
      marker.visible = visible;
      this.syncPoints();
    }
  }

  private handleRemoveLayer(args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(args[0] ?? kwargs.id ?? kwargs.name ?? '');
    const entry = this.trackedLayers.get(id);
    this.trackedLayers.delete(id);
    for (const cid of entry?.companionIds || []) {
      this.trackedLayers.delete(cid);
    }
    if (entry?.autoLegendId) {
      this.handleRemoveLegend([], { id: entry.autoLegendId });
    }
    this.syncAllDataLayers();
    this.refreshLayerControl();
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
      theme: 'dark',
      positioned: true,
      className: 'anymap-globegl-layer-control',
      filterLayers: Array.isArray(kwargs.layers) ? (kwargs.layers as string[]) : undefined,
      onToggle: (id, visible) => {
        this.handleSetVisibility([id, visible], {});
      },
      onRemove: (id) => {
        this.handleRemoveLayer([id], {});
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

  private globeLayerMeta(kind: LayerEntry['kind']): { symbol: LayerSymbolKind; badge: string; color: string } {
    switch (kind) {
      case 'arcs':
        return { symbol: 'arc', badge: 'Arcs', color: '#38bdf8' };
      case 'points':
        return { symbol: 'point', badge: 'Points', color: '#f59e0b' };
      case 'rings':
        return { symbol: 'heatmap', badge: 'Rings', color: '#38bdf8' };
      case 'polygons':
        return { symbol: 'polygon', badge: 'Polygons', color: '#34d399' };
      case 'hexbins':
        return { symbol: '3d', badge: 'HexBins', color: '#a78bfa' };
      case 'paths':
        return { symbol: 'line', badge: 'Paths', color: '#60a5fa' };
      default:
        return { symbol: 'marker', badge: 'Labels', color: '#f8fafc' };
    }
  }

  private refreshLayerControl(): void {
    if (!this.layerControl) return;
    const entries: LayerControlEntry[] = Array.from(this.trackedLayers.values())
      .filter((entry) => !entry.hiddenFromControl)
      .map((entry) => {
        const meta = this.globeLayerMeta(entry.kind);
        return {
          id: entry.id,
          label: entry.id,
          visible: entry.visible,
          hasOpacity: false,
          badge: meta.badge,
          symbol: meta.symbol,
          color: meta.color,
          group: 'layer' as const,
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
      className: 'anymap-legend anymap-globegl-legend',
      styleText: CORNER_POSITION_STYLES[pos],
      titleClassName: 'anymap-globegl-panel-title',
      rowClassName: 'anymap-globegl-legend-item',
      swatchClassName: 'anymap-globegl-swatch',
      defaultColor: '#38bdf8',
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

  private renderErrorBanner(message: string): void {
    if (!this.mapContainer) return;
    const banner = createErrorBanner({
      title: 'Globe.gl could not initialize WebGL',
      message,
      className: 'anymap-globegl-error',
    });
    this.mapContainer.appendChild(banner);
  }

  destroy(): void {
    this.isDestroyed = true;
    this.removeModelListeners();
    this.resizeObserver?.disconnect();
    this.resizeObserver = null;
    if (this.map && this.controlsEndListener && typeof this.map.controls === 'function') {
      try {
        this.map.controls()?.removeEventListener('end', this.controlsEndListener);
      } catch {
        // ignore teardown errors
      }
    }
    this.controlsEndListener = null;
    if (this.map && typeof this.map._destructor === 'function') {
      try {
        this.map._destructor();
      } catch {
        // ignore teardown errors
      }
    }
    this.map = null;
    this.trackedLayers.clear();
    this.markers.clear();
    this.handleRemoveLayerControl([], {});
    for (const el of this.legendElements.values()) el.remove();
    this.legendElements.clear();
    this.stageEl?.remove();
    this.stageEl = null;
    if (this.mapContainer) {
      this.mapContainer.remove();
      this.mapContainer = null;
    }
  }
}
