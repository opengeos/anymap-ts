/**
 * Standalone UI controls, layer control panel, tooltip, and popup manager
 * for the pure DeckGL renderer (zero MapLibre dependency).
 */

import type { PickingInfo } from '@deck.gl/core';
import { escapeHtml, sanitizeHtml } from '../utils/html';
import type {
  ControlPosition,
  DeckLayerMeta,
  DeckTooltipConfig,
  DeckViewState,
} from '../types/deckgl';

export interface DeckGLUIActions {
  zoomIn: () => void;
  zoomOut: () => void;
  resetNorth: () => void;
  togglePitch: () => void;
  resetView: () => void;
  toggleLayerVisibility: (id: string, visible: boolean) => void;
  setLayerOpacity: (id: string, opacity: number) => void;
}

const VALID_POSITIONS: ControlPosition[] = [
  'top-left',
  'top-right',
  'bottom-left',
  'bottom-right',
];

function normalizePosition(pos?: string, fallback: ControlPosition = 'top-right'): ControlPosition {
  if (pos && (VALID_POSITIONS as string[]).includes(pos)) {
    return pos as ControlPosition;
  }
  return fallback;
}

function shortLayerType(type: string): string {
  return type.replace(/Layer$/, '');
}

/**
 * Compute a clean rounded scale distance and bar width in pixels for WebMercator.
 */
export function computeScaleBar(
  latitude: number,
  zoom: number,
  maxWidthPx: number = 100,
  unit: 'metric' | 'imperial' = 'metric',
): { label: string; widthPx: number } {
  const clampedLat = Math.max(-85, Math.min(85, latitude));
  const metersPerPixel =
    (156543.03392 * Math.cos((clampedLat * Math.PI) / 180)) / Math.pow(2, zoom);
  const maxMeters = Math.max(metersPerPixel * maxWidthPx, 1e-6);

  const pickNice = (value: number): number => {
    const pow10 = Math.pow(10, Math.floor(Math.log10(value)));
    const d = value / pow10;
    const nice = d >= 5 ? 5 : d >= 2 ? 2 : 1;
    return nice * pow10;
  };

  if (unit === 'imperial') {
    const maxFeet = maxMeters * 3.28084;
    if (maxFeet >= 5280) {
      const miles = pickNice(maxFeet / 5280);
      const widthPx = Math.round(((miles * 5280) / maxFeet) * maxWidthPx);
      return { label: `${miles} mi`, widthPx: Math.max(16, Math.min(maxWidthPx, widthPx)) };
    }
    if (maxFeet < 1) {
      const inches = pickNice(maxFeet * 12);
      const widthPx = Math.round((inches / (maxFeet * 12)) * maxWidthPx);
      const formatted = inches >= 1 ? `${Math.round(inches)} in` : `${Number(inches.toPrecision(2))} in`;
      return { label: formatted, widthPx: Math.max(16, Math.min(maxWidthPx, widthPx)) };
    }
    const feet = pickNice(maxFeet);
    const widthPx = Math.round((feet / maxFeet) * maxWidthPx);
    return { label: `${Math.round(feet)} ft`, widthPx: Math.max(16, Math.min(maxWidthPx, widthPx)) };
  }

  const niceMeters = pickNice(maxMeters);
  const widthPx = Math.round((niceMeters / maxMeters) * maxWidthPx);
  let label: string;
  if (niceMeters >= 1000) {
    label = `${niceMeters / 1000} km`;
  } else if (niceMeters >= 1) {
    label = `${Math.round(niceMeters)} m`;
  } else if (niceMeters >= 0.01) {
    label = `${Math.round(niceMeters * 100)} cm`;
  } else {
    label = `${Number((niceMeters * 1000).toPrecision(2))} mm`;
  }
  return { label, widthPx: Math.max(16, Math.min(maxWidthPx, widthPx)) };
}

export interface FormattedTooltip {
  content: string;
  isHtml: boolean;
}

/**
 * Format picked object fields into either HTML or plain text for the hover tooltip.
 */
export function formatTooltipContent(
  info: PickingInfo,
  tooltipConfig: boolean | string | DeckTooltipConfig,
): FormattedTooltip | null {
  if (!tooltipConfig || !info.picked || !info.object) return null;
  if (typeof tooltipConfig === 'object' && tooltipConfig.enabled === false) {
    return null;
  }

  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const obj = info.object as Record<string, any>;
  const layerId = info.layer?.id || '';

  // Extract flat display record (prefer GeoJSON properties or aggregation summary)
  const fields: Record<string, unknown> = {};
  if (obj.properties && typeof obj.properties === 'object') {
    for (const [k, v] of Object.entries(obj.properties as Record<string, unknown>)) {
      if (v === null || (v !== undefined && typeof v !== 'object' && typeof v !== 'function')) {
        fields[k] = v;
      }
    }
  } else if (Array.isArray(obj.points)) {
    fields.count = obj.points.length;
    if (obj.elevationValue !== undefined) fields.elevation = obj.elevationValue;
    if (obj.colorValue !== undefined) fields.value = obj.colorValue;
  } else {
    for (const [key, val] of Object.entries(obj)) {
      if (
        val === null ||
        val === undefined ||
        typeof val === 'function' ||
        key === 'coordinates' ||
        key === 'position' ||
        key === 'polygon' ||
        key === 'path' ||
        key === 'waypoints' ||
        key === 'timestamps' ||
        key === 'geometry'
      ) {
        continue;
      }
      if (typeof val === 'object') {
        if (Array.isArray(val) && val.length <= 4 && val.every((v) => typeof v === 'number')) {
          fields[key] = `[${val.map((v) => Number(v.toFixed(3))).join(', ')}]`;
        }
        continue;
      }
      fields[key] = val;
    }
  }

  const resolveFieldRaw = (key: string): string => {
    const k = key.trim();
    if (k in fields) return fields[k] == null ? '' : String(fields[k]);
    if (k in obj) return obj[k] == null ? '' : String(obj[k]);
    if (k === 'layer') return layerId;
    return '';
  };

  // Explicit plain-text mode (`{ text: ... }`) renders literally without HTML parsing
  if (typeof tooltipConfig === 'object' && typeof tooltipConfig.text === 'string' && !tooltipConfig.html) {
    const rendered = tooltipConfig.text.replace(/\{([^}]+)\}/g, (_match, key: string) =>
      resolveFieldRaw(key),
    );
    return rendered.trim() ? { content: rendered, isHtml: false } : null;
  }

  // Explicit HTML template mode (`string` or `{ html: ... }`) escapes interpolated values
  const htmlTemplate =
    typeof tooltipConfig === 'string'
      ? tooltipConfig
      : typeof tooltipConfig === 'object'
        ? tooltipConfig.html
        : undefined;

  if (htmlTemplate) {
    const rendered = sanitizeHtml(
      htmlTemplate.replace(/\{([^}]+)\}/g, (_match, key: string) =>
        escapeHtml(resolveFieldRaw(key)),
      ),
      { allowSafeStyle: true },
    );
    return rendered.trim() ? { content: rendered, isHtml: true } : null;
  }

  // Optional field allow-list
  const allowedFields =
    typeof tooltipConfig === 'object' && Array.isArray(tooltipConfig.fields)
      ? tooltipConfig.fields
      : null;

  const entries = Object.entries(fields).filter(([key]) =>
    allowedFields ? allowedFields.includes(key) : true,
  );

  if (entries.length === 0) {
    if (!layerId) return null;
    return {
      content: `<div class="anymap-deckgl-tooltip-title">${escapeHtml(layerId)}</div>`,
      isHtml: true,
    };
  }

  const rows = entries
    .slice(0, 12)
    .map(
      ([k, v]) =>
        `<tr><td>${escapeHtml(k)}</td><td>${escapeHtml(v)}</td></tr>`,
    )
    .join('');

  const header = layerId
    ? `<div class="anymap-deckgl-tooltip-title">${escapeHtml(layerId)}</div>`
    : '';
  return { content: `${header}<table>${rows}</table>`, isHtml: true };
}

/**
 * Format picked object fields into a safe HTML string for the hover tooltip.
 */
export function formatTooltipHtml(
  info: PickingInfo,
  tooltipConfig: boolean | string | DeckTooltipConfig,
): string | null {
  const formatted = formatTooltipContent(info, tooltipConfig);
  if (!formatted) return null;
  return formatted.isHtml ? formatted.content : escapeHtml(formatted.content);
}

/**
 * Manages DOM controls, layer control panel, tooltip, and popup overlays.
 */
export class DeckGLUI {
  private root: HTMLElement;
  private actions: DeckGLUIActions;
  private corners: Map<ControlPosition, HTMLDivElement> = new Map();
  private controls: Map<string, HTMLElement> = new Map();
  private compassSvg: SVGElement | null = null;
  private scaleEl: HTMLDivElement | null = null;
  private scaleUnit: 'metric' | 'imperial' = 'metric';
  private attributionEl: HTMLDivElement | null = null;
  private layerControlPanel: HTMLDivElement | null = null;
  private layerControlFilter: Set<string> | null = null;
  private tooltipEl: HTMLDivElement;
  private popupEl: HTMLDivElement;
  private popupContentEl: HTMLDivElement;
  private currentLayers: DeckLayerMeta[] = [];
  private lastLayerControlSignature: string = '';
  private appliedTooltipStyleKeys: string[] = [];

  constructor(root: HTMLElement, actions: DeckGLUIActions) {
    this.root = root;
    this.actions = actions;

    for (const pos of VALID_POSITIONS) {
      const corner = document.createElement('div');
      corner.className = `anymap-deckgl-corner anymap-deckgl-corner-${pos}`;
      this.root.appendChild(corner);
      this.corners.set(pos, corner);
    }

    // Hover tooltip element
    this.tooltipEl = document.createElement('div');
    this.tooltipEl.className = 'anymap-deckgl-tooltip';
    this.root.appendChild(this.tooltipEl);

    // Click popup element
    this.popupEl = document.createElement('div');
    this.popupEl.className = 'anymap-deckgl-popup';
    const closeBtn = document.createElement('button');
    closeBtn.type = 'button';
    closeBtn.className = 'anymap-deckgl-popup-close';
    closeBtn.setAttribute('aria-label', 'Close popup');
    closeBtn.textContent = '\u00d7';
    closeBtn.addEventListener('click', () => this.hidePopup());
    this.popupContentEl = document.createElement('div');
    this.popupEl.appendChild(closeBtn);
    this.popupEl.appendChild(this.popupContentEl);
    this.root.appendChild(this.popupEl);
  }

  private mountControl(id: string, element: HTMLElement, position: ControlPosition): void {
    this.removeControl(id);
    const corner = this.corners.get(position);
    if (!corner) return;
    corner.appendChild(element);
    this.controls.set(id, element);
  }

  addControl(
    controlType: string,
    position?: string,
    options: Record<string, unknown> = {},
  ): void {
    const key = controlType.toLowerCase();
    switch (key) {
      case 'navigation':
      case 'zoom':
        this.addNavigationControl(normalizePosition(position, 'top-right'), options);
        break;
      case 'fullscreen':
        this.addFullscreenControl(normalizePosition(position, 'top-right'));
        break;
      case 'scale':
        this.addScaleControl(normalizePosition(position, 'bottom-left'), options);
        break;
      case 'attribution':
        this.addAttributionControl(normalizePosition(position, 'bottom-right'));
        break;
      case 'layer-control':
      case 'layers':
        this.addLayerControl(
          normalizePosition(position, 'top-right'),
          (options.collapsed as boolean) ?? true,
          options.layers as string[] | undefined,
        );
        break;
      default:
        console.warn(`Unknown DeckGL control type: ${controlType}`);
    }
  }

  removeControl(controlId: string): void {
    const existing = this.controls.get(controlId);
    if (existing) {
      existing.remove();
      this.controls.delete(controlId);
    }
    if (controlId === 'navigation') this.compassSvg = null;
    if (controlId === 'scale') this.scaleEl = null;
    if (controlId === 'attribution') this.attributionEl = null;
    if (controlId === 'layer-control') {
      this.layerControlPanel = null;
      this.layerControlFilter = null;
      this.lastLayerControlSignature = '';
    }
  }

  private addNavigationControl(
    position: ControlPosition,
    options: Record<string, unknown>,
  ): void {
    const group = document.createElement('div');
    group.className = 'anymap-deckgl-ctrl-group';
    group.setAttribute('data-control', 'navigation');

    const makeBtn = (
      title: string,
      content: string,
      onClick: () => void,
      isHtml = false,
    ): HTMLButtonElement => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'anymap-deckgl-ctrl-btn';
      btn.title = title;
      btn.setAttribute('aria-label', title);
      if (isHtml) {
        btn.innerHTML = content;
      } else {
        btn.textContent = content;
      }
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        onClick();
      });
      return btn;
    };

    if (options.showZoom !== false) {
      group.appendChild(makeBtn('Zoom in', '+', () => this.actions.zoomIn()));
      group.appendChild(makeBtn('Zoom out', '\u2212', () => this.actions.zoomOut()));
    }

    if (options.showCompass !== false) {
      const compassBtn = makeBtn(
        'Reset bearing to north',
        '<svg class="anymap-deckgl-compass-arrow" viewBox="0 0 24 24" aria-hidden="true">' +
          '<polygon points="12,3 16,12 12,10 8,12" fill="#f85149"/>' +
          '<polygon points="12,21 16,12 12,14 8,12" fill="#c9d1d9"/>' +
          '</svg>',
        () => this.actions.resetNorth(),
        true,
      );
      group.appendChild(compassBtn);
    }

    if (options.showPitch !== false) {
      group.appendChild(
        makeBtn('Toggle 2D/3D pitch', '3D', () => this.actions.togglePitch()),
      );
    }

    if (options.showReset !== false) {
      group.appendChild(
        makeBtn(
          'Reset view',
          '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">' +
            '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/>' +
            '</svg>',
          () => this.actions.resetView(),
          true,
        ),
      );
    }

    this.mountControl('navigation', group, position);
    this.compassSvg = group.querySelector('.anymap-deckgl-compass-arrow');
  }

  private addFullscreenControl(position: ControlPosition): void {
    const group = document.createElement('div');
    group.className = 'anymap-deckgl-ctrl-group';
    group.setAttribute('data-control', 'fullscreen');

    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'anymap-deckgl-ctrl-btn';
    btn.title = 'Toggle fullscreen';
    btn.setAttribute('aria-label', 'Toggle fullscreen');
    btn.innerHTML =
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">' +
      '<path d="M8 3H5a2 2 0 0 0-2 2v3m18 0V5a2 2 0 0 0-2-2h-3m0 18h3a2 2 0 0 0 2-2v-3M3 16v3a2 2 0 0 0 2 2h3"/>' +
      '</svg>';

    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      if (document.fullscreenElement) {
        document.exitFullscreen?.().catch(() => {});
      } else {
        this.root.requestFullscreen?.().catch(() => {});
      }
    });

    group.appendChild(btn);
    this.mountControl('fullscreen', group, position);
  }

  private addScaleControl(
    position: ControlPosition,
    options: Record<string, unknown>,
  ): void {
    this.scaleUnit = options.unit === 'imperial' ? 'imperial' : 'metric';
    const el = document.createElement('div');
    el.className = 'anymap-deckgl-scale';
    el.setAttribute('data-control', 'scale');
    el.textContent = '';
    this.mountControl('scale', el, position);
    this.scaleEl = el;
  }

  private addAttributionControl(position: ControlPosition): void {
    const el = document.createElement('div');
    el.className = 'anymap-deckgl-attribution';
    el.setAttribute('data-control', 'attribution');
    this.mountControl('attribution', el, position);
    this.attributionEl = el;
    this.renderAttribution();
  }

  addLayerControl(
    position: ControlPosition = 'top-right',
    collapsed: boolean = true,
    filterLayers?: string[],
  ): void {
    const wrapper = document.createElement('div');
    wrapper.className = 'anymap-deckgl-layer-control';
    wrapper.setAttribute('data-control', 'layer-control');

    const toggleBtn = document.createElement('button');
    toggleBtn.type = 'button';
    toggleBtn.className = 'anymap-deckgl-layer-toggle';
    toggleBtn.setAttribute('aria-expanded', String(!collapsed));
    toggleBtn.innerHTML =
      '<span>Layers</span><span aria-hidden="true">' + (collapsed ? '\u25be' : '\u25b4') + '</span>';

    const panel = document.createElement('div');
    panel.className = `anymap-deckgl-layer-panel${collapsed ? ' collapsed' : ''}`;

    toggleBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      const isNowCollapsed = panel.classList.toggle('collapsed');
      toggleBtn.setAttribute('aria-expanded', String(!isNowCollapsed));
      const arrow = toggleBtn.querySelector('span:last-child');
      if (arrow) arrow.textContent = isNowCollapsed ? '\u25be' : '\u25b4';
    });

    wrapper.appendChild(toggleBtn);
    wrapper.appendChild(panel);

    this.mountControl('layer-control', wrapper, position);
    this.layerControlPanel = panel;
    this.layerControlFilter =
      Array.isArray(filterLayers) && filterLayers.length > 0 ? new Set(filterLayers) : null;
    this.lastLayerControlSignature = '';
    this.renderLayerControl();
  }

  addLegend(
    id: string,
    title: string,
    items: Array<{ label: string; color: string }>,
    position?: string,
  ): void {
    const el = document.createElement('div');
    el.className = 'anymap-deckgl-legend';
    el.setAttribute('data-control', id);

    if (title) {
      const titleEl = document.createElement('div');
      titleEl.className = 'anymap-deckgl-legend-title';
      titleEl.textContent = title;
      el.appendChild(titleEl);
    }

    const list = document.createElement('div');
    list.className = 'anymap-deckgl-legend-items';
    for (const item of items) {
      const row = document.createElement('div');
      row.className = 'anymap-deckgl-legend-item';

      const swatch = document.createElement('span');
      swatch.className = 'anymap-deckgl-legend-swatch';
      swatch.style.backgroundColor = item.color;

      const label = document.createElement('span');
      label.textContent = item.label;

      row.appendChild(swatch);
      row.appendChild(label);
      list.appendChild(row);
    }
    el.appendChild(list);

    this.mountControl(id, el, normalizePosition(position, 'bottom-right'));
  }

  addColorbar(
    id: string,
    colors: string[],
    vmin: number,
    vmax: number,
    label: string = '',
    position?: string,
  ): void {
    const el = document.createElement('div');
    el.className = 'anymap-deckgl-colorbar';
    el.setAttribute('data-control', id);

    if (label) {
      const titleEl = document.createElement('div');
      titleEl.className = 'anymap-deckgl-colorbar-title';
      titleEl.textContent = label;
      el.appendChild(titleEl);
    }

    const bar = document.createElement('div');
    bar.className = 'anymap-deckgl-colorbar-bar';
    if (colors.length > 0) {
      bar.style.background = `linear-gradient(to right, ${colors.join(', ')})`;
    }
    el.appendChild(bar);

    const labels = document.createElement('div');
    labels.className = 'anymap-deckgl-colorbar-labels';
    const mid = (vmin + vmax) / 2;
    for (const val of [vmin, mid, vmax]) {
      const span = document.createElement('span');
      span.textContent = Number.isInteger(val) ? String(val) : val.toFixed(2);
      labels.appendChild(span);
    }
    el.appendChild(labels);

    this.mountControl(id, el, normalizePosition(position, 'bottom-right'));
  }

  updateViewState(viewState: DeckViewState): void {
    if (this.compassSvg) {
      const bearing = viewState.bearing || 0;
      this.compassSvg.style.transform = `rotate(${-bearing}deg)`;
    }
    if (this.scaleEl) {
      const { label, widthPx } = computeScaleBar(
        viewState.latitude ?? 0,
        viewState.zoom ?? 2,
        100,
        this.scaleUnit,
      );
      this.scaleEl.textContent = label;
      this.scaleEl.style.width = `${widthPx}px`;
    }
  }

  updateLayers(layers: DeckLayerMeta[]): void {
    this.currentLayers = layers;
    this.renderLayerControl();
    this.renderAttribution();
  }

  private renderAttribution(): void {
    if (!this.attributionEl) return;
    const parts = ['deck.gl'];
    const seen = new Set<string>(['deck.gl']);
    for (const layer of this.currentLayers) {
      if (layer.visible && layer.attribution) {
        const clean =
          typeof DOMParser !== 'undefined'
            ? (new DOMParser().parseFromString(layer.attribution, 'text/html').body.textContent?.trim() ??
              '')
            : layer.attribution.replace(/<[^>]*>/g, '').trim();
        if (clean && !seen.has(clean)) {
          seen.add(clean);
          parts.push(clean);
        }
      }
    }
    this.attributionEl.textContent = parts.join(' | ');
  }

  private renderLayerControl(): void {
    if (!this.layerControlPanel) return;

    const visibleLayers = this.layerControlFilter
      ? this.currentLayers.filter((l) => this.layerControlFilter!.has(l.id))
      : this.currentLayers;

    const signature = visibleLayers
      .map((l) => `${l.id}|${l.label}|${l.type}|${l.isBasemap ? 1 : 0}`)
      .join(';;');

    // If the set/order of layers is unchanged, update controls in-place so active
    // checkboxes and opacity sliders never lose focus or detach mid-interaction.
    if (signature === this.lastLayerControlSignature && signature !== '') {
      for (const meta of visibleLayers) {
        const escapedId =
          typeof CSS !== 'undefined' && typeof CSS.escape === 'function'
            ? CSS.escape(meta.id)
            : meta.id.replace(/["\\]/g, '\\$&');
        const card = this.layerControlPanel.querySelector(`[data-layer-id="${escapedId}"]`);
        if (!card) continue;
        const checkbox = card.querySelector<HTMLInputElement>('input[type="checkbox"]');
        if (checkbox && checkbox.checked !== meta.visible) {
          checkbox.checked = meta.visible;
        }
        const slider = card.querySelector<HTMLInputElement>('input[type="range"]');
        const pct = Math.round(meta.opacity * 100);
        if (slider && document.activeElement !== slider && Number(slider.value) !== pct) {
          slider.value = String(pct);
          const valueLabel = card.querySelector('.anymap-deckgl-layer-opacity span');
          if (valueLabel) valueLabel.textContent = `${pct}%`;
        }
      }
      return;
    }

    this.lastLayerControlSignature = signature;
    this.layerControlPanel.innerHTML = '';

    if (visibleLayers.length === 0) {
      const empty = document.createElement('div');
      empty.className = 'anymap-deckgl-layer-empty';
      empty.textContent = 'No layers added';
      this.layerControlPanel.appendChild(empty);
      return;
    }

    const dataLayers = visibleLayers.filter((l) => !l.isBasemap);
    const basemaps = visibleLayers.filter((l) => l.isBasemap);

    const appendSection = (title: string, items: DeckLayerMeta[]) => {
      if (items.length === 0) return;
      const heading = document.createElement('div');
      heading.className = 'anymap-deckgl-layer-section-title';
      heading.textContent = title;
      this.layerControlPanel!.appendChild(heading);

      for (const meta of items) {
        const card = document.createElement('div');
        card.className = 'anymap-deckgl-layer-item';
        card.setAttribute('data-layer-id', meta.id);

        const row = document.createElement('div');
        row.className = 'anymap-deckgl-layer-row';

        const checkbox = document.createElement('input');
        checkbox.type = 'checkbox';
        checkbox.checked = meta.visible;
        checkbox.setAttribute('aria-label', `Toggle ${meta.label}`);
        checkbox.addEventListener('change', () => {
          this.actions.toggleLayerVisibility(meta.id, checkbox.checked);
        });

        const nameSpan = document.createElement('span');
        nameSpan.className = 'anymap-deckgl-layer-name';
        nameSpan.textContent = meta.label;
        nameSpan.title = meta.label;

        const badge = document.createElement('span');
        badge.className = 'anymap-deckgl-layer-badge';
        badge.textContent = shortLayerType(meta.type);

        row.appendChild(checkbox);
        row.appendChild(nameSpan);
        row.appendChild(badge);
        card.appendChild(row);

        const opacityRow = document.createElement('div');
        opacityRow.className = 'anymap-deckgl-layer-opacity';
        const slider = document.createElement('input');
        slider.type = 'range';
        slider.min = '0';
        slider.max = '100';
        slider.value = String(Math.round(meta.opacity * 100));
        slider.setAttribute('aria-label', `${meta.label} opacity`);

        const valueLabel = document.createElement('span');
        valueLabel.textContent = `${Math.round(meta.opacity * 100)}%`;

        slider.addEventListener('input', () => {
          const pct = Number(slider.value);
          valueLabel.textContent = `${pct}%`;
          this.actions.setLayerOpacity(meta.id, pct / 100);
        });

        slider.addEventListener('blur', () => {
          const latest = this.currentLayers.find((l) => l.id === meta.id);
          if (!latest) return;
          const pct = Math.round(latest.opacity * 100);
          if (Number(slider.value) !== pct) {
            slider.value = String(pct);
            valueLabel.textContent = `${pct}%`;
          }
        });

        opacityRow.appendChild(slider);
        opacityRow.appendChild(valueLabel);
        card.appendChild(opacityRow);

        this.layerControlPanel!.appendChild(card);
      }
    };

    appendSection('Layers', dataLayers);
    appendSection('Basemaps', basemaps);
  }

  private clearTooltipStyleOverrides(): void {
    for (const prevKey of this.appliedTooltipStyleKeys) {
      this.tooltipEl.style.removeProperty(prevKey);
    }
    this.appliedTooltipStyleKeys = [];
  }

  private positionTooltip(x: number, y: number): void {
    this.tooltipEl.style.display = 'block';
    const rootRect = this.root.getBoundingClientRect();
    const tipWidth = this.tooltipEl.offsetWidth || 160;
    const tipHeight = this.tooltipEl.offsetHeight || 60;
    const maxW = rootRect.width || 800;
    const maxH = rootRect.height || 600;

    let left = x + 12;
    let top = y + 12;
    if (left + tipWidth > maxW - 8) {
      left = Math.max(8, x - tipWidth - 12);
    }
    if (top + tipHeight > maxH - 8) {
      top = Math.max(8, y - tipHeight - 12);
    }

    this.tooltipEl.style.left = `${left}px`;
    this.tooltipEl.style.top = `${top}px`;
  }

  showTextTooltip(text: string, x: number, y: number): void {
    if (!text || x < 0 || y < 0) {
      this.tooltipEl.style.display = 'none';
      return;
    }
    this.clearTooltipStyleOverrides();
    this.tooltipEl.textContent = text;
    this.positionTooltip(x, y);
  }

  updateTooltip(
    info: PickingInfo,
    tooltipConfig: boolean | string | DeckTooltipConfig,
  ): void {
    const formatted = formatTooltipContent(info, tooltipConfig);
    if (!formatted || info.x < 0 || info.y < 0) {
      this.tooltipEl.style.display = 'none';
      return;
    }

    this.clearTooltipStyleOverrides();

    if (formatted.isHtml) {
      this.tooltipEl.innerHTML = formatted.content;
    } else {
      this.tooltipEl.textContent = formatted.content;
    }

    if (
      typeof tooltipConfig === 'object' &&
      tooltipConfig &&
      tooltipConfig.style
    ) {
      for (const [k, v] of Object.entries(tooltipConfig.style)) {
        this.tooltipEl.style.setProperty(k, v);
        this.appliedTooltipStyleKeys.push(k);
      }
    }

    this.positionTooltip(info.x, info.y);
  }

  hideTooltip(): void {
    this.tooltipEl.style.display = 'none';
  }

  showPopup(x: number, y: number, text: string): void {
    this.popupContentEl.innerHTML = escapeHtml(text).replace(/\n/g, '<br>');
    this.popupEl.style.display = 'block';

    const rootRect = this.root.getBoundingClientRect();
    const maxW = rootRect.width || 800;
    const maxH = rootRect.height || 600;
    const popupW = this.popupEl.offsetWidth || 180;
    const popupH = this.popupEl.offsetHeight || 48;
    const margin = 8;
    const offset = 12;

    const left = Math.max(margin, Math.min(maxW - popupW - margin, x - popupW / 2));
    let top = y - popupH - offset;
    if (top < margin) {
      top = Math.min(maxH - popupH - margin, y + offset);
    }

    this.popupEl.style.left = `${left}px`;
    this.popupEl.style.top = `${Math.max(margin, top)}px`;
  }

  hidePopup(): void {
    this.popupEl.style.display = 'none';
  }

  destroy(): void {
    this.controls.clear();
    for (const corner of this.corners.values()) {
      corner.remove();
    }
    this.corners.clear();
    this.tooltipEl.remove();
    this.popupEl.remove();
    this.compassSvg = null;
    this.scaleEl = null;
    this.attributionEl = null;
    this.layerControlPanel = null;
  }
}
