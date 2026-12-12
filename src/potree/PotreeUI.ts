/**
 * Self-contained overlay UI for the Potree point cloud viewer.
 *
 * Renders:
 * - Compact floating camera toolbar + settings drawer toggle (top-right)
 * - Collapsible settings drawer (point budget, size, shape, color mode, gradient,
 *   EDL controls, background color, and point cloud layer list)
 * - Compact status HUD pill (bottom-left: visible point count, picked coordinates)
 * - Loading spinner & dismissible error toast
 * - 3D-projected annotation markers
 */

import type {
  AnnotationConfig,
  CameraViewPreset,
  GradientName,
  PickedPointInfo,
  PointColorTypeName,
  PointShapeName,
  PointSizeTypeName,
  PotreeStats,
} from '../types/potree';
import { escapeHtml } from '../utils/html';

export interface PotreeUIState {
  pointBudget: number;
  pointSize: number;
  pointSizeType: PointSizeTypeName;
  shape: PointShapeName;
  pointColorType: PointColorTypeName;
  color: string;
  gradient: GradientName;
  edlEnabled: boolean;
  edlRadius: number;
  edlStrength: number;
  background: string;
  clouds: Array<{ name: string; visible: boolean; loaded: boolean }>;
}

export interface PotreeUICallbacks {
  onPointBudgetChange: (budget: number) => void;
  onPointSizeChange: (size: number) => void;
  onPointSizeTypeChange: (type: PointSizeTypeName) => void;
  onPointShapeChange: (shape: PointShapeName) => void;
  onPointColorTypeChange: (colorType: PointColorTypeName) => void;
  onSolidColorChange: (hex: string) => void;
  onGradientChange: (gradient: GradientName) => void;
  onEDLChange: (enabled: boolean, radius: number, strength: number) => void;
  onBackgroundChange: (hex: string) => void;
  onCloudVisibilityChange: (name: string, visible: boolean) => void;
  onCloudFlyTo: (name: string) => void;
  onCameraViewPreset: (preset: CameraViewPreset) => void;
  onResetCamera: () => void;
  onAnnotationClick: (annotation: AnnotationConfig) => void;
}

const POTREE_UI_CSS = `
.anymap-potree-root {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  user-select: none;
  overflow: hidden;
}
.anymap-potree-toolbar {
  position: absolute;
  top: 12px;
  right: 12px;
  z-index: 20;
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 4px;
  border-radius: 8px;
  background: rgba(15, 20, 32, 0.82);
  backdrop-filter: blur(8px);
  border: 1px solid rgba(255, 255, 255, 0.14);
  box-shadow: 0 4px 16px rgba(0, 0, 0, 0.35);
}
.anymap-potree-btn {
  appearance: none;
  border: 1px solid transparent;
  background: transparent;
  color: #e2e8f0;
  font-size: 11px;
  font-weight: 500;
  padding: 5px 8px;
  border-radius: 5px;
  cursor: pointer;
  line-height: 1.2;
  transition: background 0.15s, color 0.15s, border-color 0.15s;
}
.anymap-potree-btn:hover {
  background: rgba(255, 255, 255, 0.12);
  color: #ffffff;
}
.anymap-potree-btn.active {
  background: rgba(56, 189, 248, 0.22);
  border-color: rgba(56, 189, 248, 0.55);
  color: #7dd3fc;
}
.anymap-potree-sep {
  width: 1px;
  height: 16px;
  background: rgba(255, 255, 255, 0.14);
  margin: 0 2px;
}
.anymap-potree-drawer {
  position: absolute;
  top: 52px;
  right: 12px;
  z-index: 20;
  width: 264px;
  max-height: calc(100% - 76px);
  overflow-y: auto;
  padding: 12px 14px;
  border-radius: 10px;
  background: rgba(15, 20, 32, 0.88);
  backdrop-filter: blur(10px);
  border: 1px solid rgba(255, 255, 255, 0.14);
  box-shadow: 0 8px 28px rgba(0, 0, 0, 0.45);
  color: #e2e8f0;
  font-size: 12px;
  display: none;
}
.anymap-potree-drawer.open {
  display: block;
}
.anymap-potree-section {
  margin-bottom: 12px;
  padding-bottom: 10px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
}
.anymap-potree-section:last-child {
  margin-bottom: 0;
  padding-bottom: 0;
  border-bottom: none;
}
.anymap-potree-section-title {
  font-size: 10px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: #94a3b8;
  margin-bottom: 8px;
}
.anymap-potree-field {
  margin-bottom: 8px;
}
.anymap-potree-field:last-child {
  margin-bottom: 0;
}
.anymap-potree-label {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 4px;
  font-size: 11px;
  color: #cbd5e1;
}
.anymap-potree-val {
  font-variant-numeric: tabular-nums;
  color: #7dd3fc;
  font-weight: 500;
}
.anymap-potree-range {
  width: 100%;
  accent-color: #38bdf8;
  cursor: pointer;
}
.anymap-potree-select {
  width: 100%;
  padding: 5px 8px;
  border-radius: 5px;
  background: rgba(30, 41, 59, 0.95);
  color: #f1f5f9;
  border: 1px solid rgba(255, 255, 255, 0.16);
  font-size: 12px;
  outline: none;
}
.anymap-potree-select:focus {
  border-color: #38bdf8;
}
.anymap-potree-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.anymap-potree-color {
  width: 36px;
  height: 24px;
  border: 1px solid rgba(255, 255, 255, 0.2);
  border-radius: 4px;
  background: transparent;
  cursor: pointer;
  padding: 0;
}
.anymap-potree-checkbox {
  display: flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
  font-size: 12px;
  color: #e2e8f0;
}
.anymap-potree-checkbox input {
  accent-color: #38bdf8;
  cursor: pointer;
}
.anymap-potree-cloud-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 4px 6px;
  border-radius: 5px;
  background: rgba(255, 255, 255, 0.04);
  margin-bottom: 4px;
}
.anymap-potree-cloud-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 11px;
  flex: 1;
}
.anymap-potree-hud {
  position: absolute;
  bottom: 12px;
  left: 12px;
  z-index: 15;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 6px 10px;
  border-radius: 7px;
  background: rgba(15, 20, 32, 0.78);
  backdrop-filter: blur(8px);
  border: 1px solid rgba(255, 255, 255, 0.12);
  color: #cbd5e1;
  font-size: 11px;
  font-variant-numeric: tabular-nums;
  pointer-events: none;
}
.anymap-potree-hud-accent {
  color: #7dd3fc;
  font-weight: 600;
}
.anymap-potree-loading {
  position: absolute;
  inset: 0;
  z-index: 25;
  display: none;
  align-items: center;
  justify-content: center;
  background: rgba(10, 14, 24, 0.45);
  pointer-events: none;
}
.anymap-potree-loading.visible {
  display: flex;
}
.anymap-potree-loading-card {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 16px;
  border-radius: 8px;
  background: rgba(15, 20, 32, 0.92);
  border: 1px solid rgba(255, 255, 255, 0.16);
  color: #f1f5f9;
  font-size: 12px;
  box-shadow: 0 6px 20px rgba(0, 0, 0, 0.4);
}
.anymap-potree-spinner {
  width: 16px;
  height: 16px;
  border: 2px solid rgba(125, 211, 252, 0.25);
  border-top-color: #38bdf8;
  border-radius: 50%;
  animation: anymap-potree-spin 0.8s linear infinite;
}
@keyframes anymap-potree-spin {
  to { transform: rotate(360deg); }
}
.anymap-potree-error {
  position: absolute;
  top: 12px;
  left: 12px;
  max-width: 380px;
  z-index: 30;
  display: none;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 12px;
  border-radius: 8px;
  background: rgba(127, 29, 29, 0.94);
  border: 1px solid rgba(248, 113, 113, 0.45);
  color: #fee2e2;
  font-size: 12px;
  line-height: 1.4;
  box-shadow: 0 6px 20px rgba(0, 0, 0, 0.45);
}
.anymap-potree-error.visible {
  display: flex;
}
.anymap-potree-error-close {
  background: transparent;
  border: none;
  color: #fecaca;
  cursor: pointer;
  font-size: 14px;
  line-height: 1;
  padding: 0 2px;
}
.anymap-potree-annotations {
  position: absolute;
  inset: 0;
  z-index: 10;
  pointer-events: none;
  overflow: hidden;
}
.anymap-potree-annotation {
  position: absolute;
  transform: translate(-50%, -100%);
  pointer-events: auto;
  cursor: pointer;
}
.anymap-potree-annotation-pin {
  appearance: none;
  background: rgba(15, 20, 32, 0.88);
  color: #f8fafc;
  border: 1px solid rgba(56, 189, 248, 0.65);
  border-radius: 6px;
  padding: 4px 8px;
  font-size: 11px;
  font-weight: 500;
  font-family: inherit;
  cursor: pointer;
  white-space: nowrap;
  box-shadow: 0 3px 10px rgba(0, 0, 0, 0.4);
  transition: background 0.15s, border-color 0.15s;
}
.anymap-potree-annotation-pin:hover,
.anymap-potree-annotation-pin:focus-visible {
  background: rgba(30, 41, 59, 0.96);
  border-color: #7dd3fc;
  outline: 2px solid rgba(125, 211, 252, 0.6);
  outline-offset: 1px;
}
.anymap-potree-annotation-desc {
  display: none;
  margin-top: 4px;
  max-width: 220px;
  padding: 6px 8px;
  border-radius: 6px;
  background: rgba(15, 20, 32, 0.94);
  border: 1px solid rgba(255, 255, 255, 0.15);
  color: #cbd5e1;
  font-size: 11px;
  line-height: 1.35;
  white-space: normal;
  box-shadow: 0 4px 14px rgba(0, 0, 0, 0.45);
}
.anymap-potree-annotation.expanded .anymap-potree-annotation-desc {
  display: block;
}
`;

export function formatPointCount(count: number): string {
  if (count >= 1_000_000) {
    return `${(count / 1_000_000).toFixed(2)}M`;
  }
  if (count >= 1_000) {
    return `${(count / 1_000).toFixed(1)}K`;
  }
  return String(Math.round(count));
}

export class PotreeUI {
  private readonly container: HTMLElement;
  private readonly callbacks: PotreeUICallbacks;
  private styleEl: HTMLStyleElement | null = null;
  private toolbarEl: HTMLDivElement | null = null;
  private drawerEl: HTMLDivElement | null = null;
  private settingsBtnEl: HTMLButtonElement | null = null;
  private hudEl: HTMLDivElement | null = null;
  private hudPointsEl: HTMLSpanElement | null = null;
  private hudPickEl: HTMLSpanElement | null = null;
  private loadingEl: HTMLDivElement | null = null;
  private loadingTextEl: HTMLSpanElement | null = null;
  private errorEl: HTMLDivElement | null = null;
  private errorTextEl: HTMLSpanElement | null = null;
  private annotationsEl: HTMLDivElement | null = null;
  private annotationNodes = new Map<string, HTMLDivElement>();

  // Drawer input refs
  private cloudListEl: HTMLDivElement | null = null;
  private budgetInput: HTMLInputElement | null = null;
  private budgetValEl: HTMLSpanElement | null = null;
  private sizeInput: HTMLInputElement | null = null;
  private sizeValEl: HTMLSpanElement | null = null;
  private sizeTypeSelect: HTMLSelectElement | null = null;
  private shapeSelect: HTMLSelectElement | null = null;
  private colorTypeSelect: HTMLSelectElement | null = null;
  private solidColorRow: HTMLDivElement | null = null;
  private solidColorInput: HTMLInputElement | null = null;
  private gradientRow: HTMLDivElement | null = null;
  private gradientSelect: HTMLSelectElement | null = null;
  private edlCheckbox: HTMLInputElement | null = null;
  private edlRadiusInput: HTMLInputElement | null = null;
  private edlRadiusValEl: HTMLSpanElement | null = null;
  private edlStrengthInput: HTMLInputElement | null = null;
  private edlStrengthValEl: HTMLSpanElement | null = null;
  private bgColorInput: HTMLInputElement | null = null;

  private isDrawerOpen = false;
  private isVisible = true;
  private lastState: PotreeUIState;

  constructor(
    container: HTMLElement,
    initialState: PotreeUIState,
    callbacks: PotreeUICallbacks,
    visible = true
  ) {
    this.container = container;
    this.callbacks = callbacks;
    this.lastState = { ...initialState };
    this.isVisible = visible;
    this.mount();
  }

  private mount(): void {
    this.container.classList.add('anymap-potree-root');

    // Scoped style tag inside container so it works cleanly in Shadow DOM and standard DOM
    this.styleEl = document.createElement('style');
    this.styleEl.textContent = POTREE_UI_CSS;
    this.container.appendChild(this.styleEl);

    // 3D Annotations overlay
    this.annotationsEl = document.createElement('div');
    this.annotationsEl.className = 'anymap-potree-annotations';
    this.container.appendChild(this.annotationsEl);

    // Floating toolbar
    this.toolbarEl = document.createElement('div');
    this.toolbarEl.className = 'anymap-potree-toolbar';
    this.toolbarEl.dataset.testid = 'potree-toolbar';
    this.stopCanvasPropagation(this.toolbarEl);

    const presets: Array<{ label: string; action: () => void; testId: string }> = [
      { label: 'Fit', action: () => this.callbacks.onResetCamera(), testId: 'potree-btn-fit' },
      { label: 'Iso', action: () => this.callbacks.onCameraViewPreset('isometric'), testId: 'potree-btn-iso' },
      { label: 'Top', action: () => this.callbacks.onCameraViewPreset('top'), testId: 'potree-btn-top' },
      { label: 'Front', action: () => this.callbacks.onCameraViewPreset('front'), testId: 'potree-btn-front' },
      { label: 'Side', action: () => this.callbacks.onCameraViewPreset('right'), testId: 'potree-btn-side' },
    ];

    for (const preset of presets) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'anymap-potree-btn';
      btn.textContent = preset.label;
      btn.dataset.testid = preset.testId;
      btn.addEventListener('click', preset.action);
      this.toolbarEl.appendChild(btn);
    }

    const sep = document.createElement('div');
    sep.className = 'anymap-potree-sep';
    this.toolbarEl.appendChild(sep);

    this.settingsBtnEl = document.createElement('button');
    this.settingsBtnEl.type = 'button';
    this.settingsBtnEl.className = 'anymap-potree-btn';
    this.settingsBtnEl.textContent = 'Controls';
    this.settingsBtnEl.dataset.testid = 'potree-btn-controls';
    this.settingsBtnEl.addEventListener('click', () => this.toggleDrawer());
    this.toolbarEl.appendChild(this.settingsBtnEl);

    this.container.appendChild(this.toolbarEl);

    // Collapsible settings drawer
    this.drawerEl = document.createElement('div');
    this.drawerEl.className = 'anymap-potree-drawer';
    this.drawerEl.dataset.testid = 'potree-drawer';
    this.stopCanvasPropagation(this.drawerEl);
    this.buildDrawerContent();
    this.container.appendChild(this.drawerEl);

    // Bottom-left HUD
    this.hudEl = document.createElement('div');
    this.hudEl.className = 'anymap-potree-hud';
    this.hudEl.dataset.testid = 'potree-hud';
    this.hudPointsEl = document.createElement('span');
    this.hudPointsEl.innerHTML = 'Points: <span class="anymap-potree-hud-accent">0</span>';
    this.hudPickEl = document.createElement('span');
    this.hudPickEl.style.display = 'none';
    this.hudEl.appendChild(this.hudPointsEl);
    this.hudEl.appendChild(this.hudPickEl);
    this.container.appendChild(this.hudEl);

    // Loading overlay
    this.loadingEl = document.createElement('div');
    this.loadingEl.className = 'anymap-potree-loading';
    this.loadingEl.dataset.testid = 'potree-loading';
    const loadingCard = document.createElement('div');
    loadingCard.className = 'anymap-potree-loading-card';
    const spinner = document.createElement('div');
    spinner.className = 'anymap-potree-spinner';
    this.loadingTextEl = document.createElement('span');
    this.loadingTextEl.textContent = 'Loading point cloud...';
    loadingCard.appendChild(spinner);
    loadingCard.appendChild(this.loadingTextEl);
    this.loadingEl.appendChild(loadingCard);
    this.container.appendChild(this.loadingEl);

    // Error toast
    this.errorEl = document.createElement('div');
    this.errorEl.className = 'anymap-potree-error';
    this.errorEl.dataset.testid = 'potree-error';
    this.stopCanvasPropagation(this.errorEl);
    this.errorTextEl = document.createElement('div');
    this.errorTextEl.style.flex = '1';
    const closeBtn = document.createElement('button');
    closeBtn.type = 'button';
    closeBtn.className = 'anymap-potree-error-close';
    closeBtn.textContent = 'x';
    closeBtn.setAttribute('aria-label', 'Dismiss error');
    closeBtn.addEventListener('click', () => this.clearError());
    this.errorEl.appendChild(this.errorTextEl);
    this.errorEl.appendChild(closeBtn);
    this.container.appendChild(this.errorEl);

    this.syncState(this.lastState);
    this.setVisible(this.isVisible);
  }

  private stopCanvasPropagation(el: HTMLElement): void {
    const stop = (e: Event): void => {
      e.stopPropagation();
    };
    el.addEventListener('pointerdown', stop);
    el.addEventListener('mousedown', stop);
    el.addEventListener('wheel', stop, { passive: true });
    el.addEventListener('click', stop);
  }

  private buildDrawerContent(): void {
    if (!this.drawerEl) return;

    // Section 1: Point Clouds
    const cloudsSec = this.createSection('Point Clouds');
    this.cloudListEl = document.createElement('div');
    this.cloudListEl.dataset.testid = 'potree-cloud-list';
    cloudsSec.appendChild(this.cloudListEl);
    this.drawerEl.appendChild(cloudsSec);

    // Section 2: Appearance
    const appearSec = this.createSection('Appearance');

    // Color mode
    const colorField = document.createElement('div');
    colorField.className = 'anymap-potree-field';
    const colorLabel = document.createElement('div');
    colorLabel.className = 'anymap-potree-label';
    colorLabel.textContent = 'Color Mode';
    this.colorTypeSelect = document.createElement('select');
    this.colorTypeSelect.className = 'anymap-potree-select';
    this.colorTypeSelect.dataset.testid = 'potree-color-mode';
    const colorModes: Array<[PointColorTypeName, string]> = [
      ['rgb', 'RGB'],
      ['elevation', 'Elevation'],
      ['rgb_height', 'RGB + Elevation'],
      ['intensity', 'Intensity'],
      ['intensity_gradient', 'Intensity Gradient'],
      ['classification', 'Classification'],
      ['normal', 'Normal'],
      ['phong', 'Phong'],
      ['lod', 'Level of Detail'],
      ['point_index', 'Point Index'],
      ['depth', 'Depth'],
      ['color', 'Solid Color'],
      ['return_number', 'Return Number'],
      ['source', 'Source ID'],
      ['composite', 'Composite'],
    ];
    for (const [val, text] of colorModes) {
      const opt = document.createElement('option');
      opt.value = val;
      opt.textContent = text;
      this.colorTypeSelect.appendChild(opt);
    }
    this.colorTypeSelect.addEventListener('change', () => {
      const val = this.colorTypeSelect!.value as PointColorTypeName;
      this.updateColorSubfields(val);
      this.callbacks.onPointColorTypeChange(val);
    });
    colorField.appendChild(colorLabel);
    colorField.appendChild(this.colorTypeSelect);
    appearSec.appendChild(colorField);

    // Solid color picker (visible when color mode == 'color')
    this.solidColorRow = document.createElement('div');
    this.solidColorRow.className = 'anymap-potree-field anymap-potree-row';
    const solidLabel = document.createElement('span');
    solidLabel.textContent = 'Point Color';
    solidLabel.style.fontSize = '11px';
    solidLabel.style.color = '#cbd5e1';
    this.solidColorInput = document.createElement('input');
    this.solidColorInput.type = 'color';
    this.solidColorInput.className = 'anymap-potree-color';
    this.solidColorInput.dataset.testid = 'potree-solid-color';
    this.solidColorInput.addEventListener('input', () => {
      this.callbacks.onSolidColorChange(this.solidColorInput!.value);
    });
    this.solidColorRow.appendChild(solidLabel);
    this.solidColorRow.appendChild(this.solidColorInput);
    appearSec.appendChild(this.solidColorRow);

    // Gradient selector (visible when color mode == 'elevation' | 'height' | 'intensity_gradient')
    this.gradientRow = document.createElement('div');
    this.gradientRow.className = 'anymap-potree-field';
    const gradLabel = document.createElement('div');
    gradLabel.className = 'anymap-potree-label';
    gradLabel.textContent = 'Color Gradient';
    this.gradientSelect = document.createElement('select');
    this.gradientSelect.className = 'anymap-potree-select';
    this.gradientSelect.dataset.testid = 'potree-gradient';
    const gradients: Array<[GradientName, string]> = [
      ['spectral', 'Spectral'],
      ['viridis', 'Viridis'],
      ['plasma', 'Plasma'],
      ['inferno', 'Inferno'],
      ['rainbow', 'Rainbow'],
      ['yellow_green', 'Yellow-Green'],
      ['grayscale', 'Grayscale'],
    ];
    for (const [val, text] of gradients) {
      const opt = document.createElement('option');
      opt.value = val;
      opt.textContent = text;
      this.gradientSelect.appendChild(opt);
    }
    this.gradientSelect.addEventListener('change', () => {
      this.callbacks.onGradientChange(this.gradientSelect!.value as GradientName);
    });
    this.gradientRow.appendChild(gradLabel);
    this.gradientRow.appendChild(this.gradientSelect);
    appearSec.appendChild(this.gradientRow);

    // Point Budget
    const budgetControl = this.createRangeField('Point Budget', '100000', '5000000', '100000', 'potree-budget');
    this.budgetInput = budgetControl.input;
    this.budgetValEl = budgetControl.valEl;
    this.budgetInput.addEventListener('input', () => {
      const val = parseInt(this.budgetInput!.value, 10);
      this.budgetValEl!.textContent = formatPointCount(val);
      this.callbacks.onPointBudgetChange(val);
    });
    appearSec.appendChild(budgetControl.el);

    // Point Size
    const sizeControl = this.createRangeField('Point Size', '0.1', '5.0', '0.1', 'potree-size');
    this.sizeInput = sizeControl.input;
    this.sizeValEl = sizeControl.valEl;
    this.sizeInput.addEventListener('input', () => {
      const val = parseFloat(this.sizeInput!.value);
      this.sizeValEl!.textContent = val.toFixed(1);
      this.callbacks.onPointSizeChange(val);
    });
    appearSec.appendChild(sizeControl.el);

    // Point Size Type
    const sizeTypeField = document.createElement('div');
    sizeTypeField.className = 'anymap-potree-field';
    const sizeTypeLabel = document.createElement('div');
    sizeTypeLabel.className = 'anymap-potree-label';
    sizeTypeLabel.textContent = 'Point Sizing';
    this.sizeTypeSelect = document.createElement('select');
    this.sizeTypeSelect.className = 'anymap-potree-select';
    this.sizeTypeSelect.dataset.testid = 'potree-size-type';
    for (const [val, text] of [['adaptive', 'Adaptive'], ['attenuated', 'Attenuated'], ['fixed', 'Fixed']] as const) {
      const opt = document.createElement('option');
      opt.value = val;
      opt.textContent = text;
      this.sizeTypeSelect.appendChild(opt);
    }
    this.sizeTypeSelect.addEventListener('change', () => {
      this.callbacks.onPointSizeTypeChange(this.sizeTypeSelect!.value as PointSizeTypeName);
    });
    sizeTypeField.appendChild(sizeTypeLabel);
    sizeTypeField.appendChild(this.sizeTypeSelect);
    appearSec.appendChild(sizeTypeField);

    // Point Shape
    const shapeField = document.createElement('div');
    shapeField.className = 'anymap-potree-field';
    const shapeLabel = document.createElement('div');
    shapeLabel.className = 'anymap-potree-label';
    shapeLabel.textContent = 'Point Shape';
    this.shapeSelect = document.createElement('select');
    this.shapeSelect.className = 'anymap-potree-select';
    this.shapeSelect.dataset.testid = 'potree-shape';
    for (const [val, text] of [['circle', 'Circle'], ['square', 'Square'], ['paraboloid', 'Paraboloid']] as const) {
      const opt = document.createElement('option');
      opt.value = val;
      opt.textContent = text;
      this.shapeSelect.appendChild(opt);
    }
    this.shapeSelect.addEventListener('change', () => {
      this.callbacks.onPointShapeChange(this.shapeSelect!.value as PointShapeName);
    });
    shapeField.appendChild(shapeLabel);
    shapeField.appendChild(this.shapeSelect);
    appearSec.appendChild(shapeField);

    this.drawerEl.appendChild(appearSec);

    // Section 3: Eye Dome Lighting & Scene
    const edlSec = this.createSection('Lighting & Scene');

    const edlToggleField = document.createElement('div');
    edlToggleField.className = 'anymap-potree-field';
    const edlLabel = document.createElement('label');
    edlLabel.className = 'anymap-potree-checkbox';
    this.edlCheckbox = document.createElement('input');
    this.edlCheckbox.type = 'checkbox';
    this.edlCheckbox.dataset.testid = 'potree-edl-toggle';
    const edlText = document.createElement('span');
    edlText.textContent = 'Eye Dome Lighting (EDL)';
    edlLabel.appendChild(this.edlCheckbox);
    edlLabel.appendChild(edlText);
    edlToggleField.appendChild(edlLabel);
    edlSec.appendChild(edlToggleField);

    const radiusControl = this.createRangeField('EDL Radius', '0.5', '4.0', '0.1', 'potree-edl-radius');
    this.edlRadiusInput = radiusControl.input;
    this.edlRadiusValEl = radiusControl.valEl;
    edlSec.appendChild(radiusControl.el);

    const strengthControl = this.createRangeField('EDL Strength', '0.0', '2.0', '0.1', 'potree-edl-strength');
    this.edlStrengthInput = strengthControl.input;
    this.edlStrengthValEl = strengthControl.valEl;
    edlSec.appendChild(strengthControl.el);

    this.edlCheckbox.addEventListener('change', () => {
      const enabled = this.edlCheckbox!.checked;
      this.lastState.edlEnabled = enabled;
      this.callbacks.onEDLChange(enabled, this.lastState.edlRadius, this.lastState.edlStrength);
    });
    this.edlRadiusInput.addEventListener('input', () => {
      const radius = parseFloat(this.edlRadiusInput!.value);
      this.lastState.edlRadius = radius;
      this.edlRadiusValEl!.textContent = radius.toFixed(1);
      this.callbacks.onEDLChange(this.lastState.edlEnabled, radius, this.lastState.edlStrength);
    });
    this.edlStrengthInput.addEventListener('input', () => {
      const strength = parseFloat(this.edlStrengthInput!.value);
      this.lastState.edlStrength = strength;
      this.edlStrengthValEl!.textContent = strength.toFixed(1);
      this.callbacks.onEDLChange(this.lastState.edlEnabled, this.lastState.edlRadius, strength);
    });

    // Background color
    const bgRow = document.createElement('div');
    bgRow.className = 'anymap-potree-field anymap-potree-row';
    const bgLabel = document.createElement('span');
    bgLabel.textContent = 'Background';
    bgLabel.style.fontSize = '11px';
    bgLabel.style.color = '#cbd5e1';
    this.bgColorInput = document.createElement('input');
    this.bgColorInput.type = 'color';
    this.bgColorInput.className = 'anymap-potree-color';
    this.bgColorInput.dataset.testid = 'potree-bg-color';
    this.bgColorInput.addEventListener('input', () => {
      this.callbacks.onBackgroundChange(this.bgColorInput!.value);
    });
    bgRow.appendChild(bgLabel);
    bgRow.appendChild(this.bgColorInput);
    edlSec.appendChild(bgRow);

    this.drawerEl.appendChild(edlSec);
  }

  private createSection(title: string): HTMLDivElement {
    const sec = document.createElement('div');
    sec.className = 'anymap-potree-section';
    const header = document.createElement('div');
    header.className = 'anymap-potree-section-title';
    header.textContent = title;
    sec.appendChild(header);
    return sec;
  }

  private createRangeField(
    label: string,
    min: string,
    max: string,
    step: string,
    testId: string
  ): { el: HTMLDivElement; input: HTMLInputElement; valEl: HTMLSpanElement } {
    const field = document.createElement('div');
    field.className = 'anymap-potree-field';
    const labelRow = document.createElement('div');
    labelRow.className = 'anymap-potree-label';
    const titleSpan = document.createElement('span');
    titleSpan.textContent = label;
    const valEl = document.createElement('span');
    valEl.className = 'anymap-potree-val';
    labelRow.appendChild(titleSpan);
    labelRow.appendChild(valEl);

    const input = document.createElement('input');
    input.type = 'range';
    input.min = min;
    input.max = max;
    input.step = step;
    input.className = 'anymap-potree-range';
    input.dataset.testid = testId;

    field.appendChild(labelRow);
    field.appendChild(input);
    return { el: field, input, valEl };
  }

  private updateColorSubfields(mode: PointColorTypeName): void {
    if (this.solidColorRow) {
      this.solidColorRow.style.display = mode === 'color' ? 'flex' : 'none';
    }
    if (this.gradientRow) {
      const showGradient = mode === 'elevation' || mode === 'height' || mode === 'intensity_gradient';
      this.gradientRow.style.display = showGradient ? 'block' : 'none';
    }
  }

  toggleDrawer(open?: boolean): void {
    this.isDrawerOpen = open !== undefined ? open : !this.isDrawerOpen;
    if (this.drawerEl) {
      this.drawerEl.classList.toggle('open', this.isDrawerOpen);
    }
    if (this.settingsBtnEl) {
      this.settingsBtnEl.classList.toggle('active', this.isDrawerOpen);
    }
  }

  setVisible(visible: boolean): void {
    this.isVisible = visible;
    if (this.toolbarEl) {
      this.toolbarEl.style.display = visible ? 'flex' : 'none';
    }
    if (this.hudEl) {
      this.hudEl.style.display = visible ? 'flex' : 'none';
    }
    if (!visible && this.drawerEl) {
      this.drawerEl.classList.remove('open');
      this.isDrawerOpen = false;
      this.settingsBtnEl?.classList.remove('active');
    }
  }

  syncState(partial: Partial<PotreeUIState>): void {
    this.lastState = { ...this.lastState, ...partial };
    const s = this.lastState;

    if (this.budgetInput && this.budgetValEl) {
      this.budgetInput.value = String(Math.min(5_000_000, Math.max(100_000, s.pointBudget)));
      this.budgetValEl.textContent = formatPointCount(s.pointBudget);
    }
    if (this.sizeInput && this.sizeValEl) {
      this.sizeInput.value = String(Math.min(5.0, Math.max(0.1, s.pointSize)));
      this.sizeValEl.textContent = s.pointSize.toFixed(1);
    }
    if (this.sizeTypeSelect) {
      this.sizeTypeSelect.value = s.pointSizeType;
    }
    if (this.shapeSelect) {
      this.shapeSelect.value = s.shape;
    }
    if (this.colorTypeSelect) {
      const rawMode = String(s.pointColorType).toLowerCase();
      let normalized: PointColorTypeName = rawMode as PointColorTypeName;
      if (rawMode === 'height') normalized = 'elevation';
      else if (rawMode === 'level_of_detail') normalized = 'lod';
      else if (rawMode === 'rgba') normalized = 'rgb';
      else if (rawMode === 'normals') normalized = 'normal';
      this.colorTypeSelect.value = normalized;
      this.updateColorSubfields(normalized);
    }
    if (this.solidColorInput && /^#[0-9a-fA-F]{6}$/.test(s.color)) {
      this.solidColorInput.value = s.color;
    }
    if (this.gradientSelect) {
      this.gradientSelect.value = s.gradient;
    }
    if (this.edlCheckbox) {
      this.edlCheckbox.checked = s.edlEnabled;
    }
    if (this.edlRadiusInput && this.edlRadiusValEl) {
      this.edlRadiusInput.value = String(s.edlRadius);
      this.edlRadiusValEl.textContent = s.edlRadius.toFixed(1);
    }
    if (this.edlStrengthInput && this.edlStrengthValEl) {
      this.edlStrengthInput.value = String(s.edlStrength);
      this.edlStrengthValEl.textContent = s.edlStrength.toFixed(1);
    }
    if (this.bgColorInput && /^#[0-9a-fA-F]{6}$/.test(s.background)) {
      this.bgColorInput.value = s.background;
    }
    if (partial.clouds !== undefined) {
      this.renderCloudList(s.clouds);
    }
  }

  private renderCloudList(clouds: Array<{ name: string; visible: boolean; loaded: boolean }>): void {
    if (!this.cloudListEl) return;

    // Remember keyboard focus inside the cloud list (supports Shadow DOM roots)
    const rootNode = this.container.getRootNode() as Document | ShadowRoot;
    const active = (rootNode.activeElement ?? document.activeElement) as HTMLElement | null;
    const focusedCloud = active?.dataset.cloudName;
    const focusedRole = active?.dataset.cloudRole;

    this.cloudListEl.innerHTML = '';

    if (clouds.length === 0) {
      const empty = document.createElement('div');
      empty.style.color = '#64748b';
      empty.style.fontSize = '11px';
      empty.textContent = 'No point clouds loaded';
      this.cloudListEl.appendChild(empty);
      return;
    }

    let restoreTarget: HTMLElement | null = null;
    for (const cloud of clouds) {
      const item = document.createElement('div');
      item.className = 'anymap-potree-cloud-item';

      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.checked = cloud.visible;
      cb.dataset.cloudName = cloud.name;
      cb.dataset.cloudRole = 'visibility';
      cb.setAttribute('aria-label', `Toggle visibility for ${cloud.name}`);
      cb.style.accentColor = '#38bdf8';
      cb.style.cursor = 'pointer';
      cb.addEventListener('change', () => {
        this.callbacks.onCloudVisibilityChange(cloud.name, cb.checked);
      });
      if (focusedCloud === cloud.name && focusedRole === 'visibility') {
        restoreTarget = cb;
      }

      const nameEl = document.createElement('span');
      nameEl.className = 'anymap-potree-cloud-name';
      nameEl.title = cloud.name;
      nameEl.textContent = cloud.loaded ? cloud.name : `${cloud.name} (loading...)`;

      const flyBtn = document.createElement('button');
      flyBtn.type = 'button';
      flyBtn.className = 'anymap-potree-btn';
      flyBtn.textContent = 'Fly';
      flyBtn.dataset.cloudName = cloud.name;
      flyBtn.dataset.cloudRole = 'fly';
      flyBtn.style.padding = '2px 6px';
      flyBtn.addEventListener('click', () => {
        this.callbacks.onCloudFlyTo(cloud.name);
      });
      if (focusedCloud === cloud.name && focusedRole === 'fly') {
        restoreTarget = flyBtn;
      }

      item.appendChild(cb);
      item.appendChild(nameEl);
      item.appendChild(flyBtn);
      this.cloudListEl.appendChild(item);
    }

    restoreTarget?.focus();
  }

  updateStats(stats: PotreeStats): void {
    if (!this.hudPointsEl) return;
    const ptsText = formatPointCount(stats.visiblePoints);
    const cloudSuffix = stats.loadedClouds > 1 ? ` (${stats.loadedClouds} clouds)` : '';
    this.hudPointsEl.innerHTML = `Points: <span class="anymap-potree-hud-accent">${ptsText}</span>${cloudSuffix}`;
  }

  updatePickedPoint(info: PickedPointInfo | null): void {
    if (!this.hudPickEl) return;
    if (!info) {
      this.hudPickEl.style.display = 'none';
      return;
    }
    const [x, y, z] = info.position;
    this.hudPickEl.style.display = 'inline';
    this.hudPickEl.innerHTML = `XYZ: <span class="anymap-potree-hud-accent">${x.toFixed(2)}, ${y.toFixed(2)}, ${z.toFixed(2)}</span>`;
  }

  setLoading(loading: boolean, message = 'Loading point cloud...'): void {
    if (!this.loadingEl || !this.loadingTextEl) return;
    this.loadingTextEl.textContent = message;
    this.loadingEl.classList.toggle('visible', loading);
  }

  showError(message: string): void {
    if (!this.errorEl || !this.errorTextEl) return;
    this.errorTextEl.innerHTML = `<strong>Potree Error:</strong> ${escapeHtml(message)}`;
    this.errorEl.classList.add('visible');
  }

  clearError(): void {
    this.errorEl?.classList.remove('visible');
  }

  syncAnnotations(annotations: AnnotationConfig[]): void {
    if (!this.annotationsEl) return;
    const activeIds = new Set(annotations.map((a) => a.id));

    for (const [id, el] of this.annotationNodes.entries()) {
      if (!activeIds.has(id)) {
        el.remove();
        this.annotationNodes.delete(id);
      }
    }

    for (const ann of annotations) {
      let el = this.annotationNodes.get(ann.id);
      let pinBtn: HTMLButtonElement | null = null;
      let descEl: HTMLDivElement | null = null;
      if (!el) {
        el = document.createElement('div');
        el.className = 'anymap-potree-annotation';
        el.dataset.annotationId = ann.id;
        this.stopCanvasPropagation(el);

        pinBtn = document.createElement('button');
        pinBtn.type = 'button';
        pinBtn.className = 'anymap-potree-annotation-pin';
        el.appendChild(pinBtn);

        this.annotationsEl.appendChild(el);
        this.annotationNodes.set(ann.id, el);
      } else {
        pinBtn = el.querySelector('.anymap-potree-annotation-pin');
        descEl = el.querySelector('.anymap-potree-annotation-desc');
      }

      if (pinBtn) {
        pinBtn.textContent = ann.title;
        const nodeRef = el;
        const annCopy = ann;
        pinBtn.onclick = (e: MouseEvent) => {
          e.stopPropagation();
          if (annCopy.description) {
            nodeRef.classList.toggle('expanded');
          }
          this.callbacks.onAnnotationClick(annCopy);
        };
      }

      if (ann.description) {
        if (!descEl) {
          descEl = document.createElement('div');
          descEl.className = 'anymap-potree-annotation-desc';
          el.appendChild(descEl);
        }
        descEl.textContent = ann.description;
      } else if (descEl) {
        descEl.remove();
        el.classList.remove('expanded');
      }
    }
  }

  updateAnnotationPosition(id: string, x: number, y: number, visible: boolean): void {
    const el = this.annotationNodes.get(id);
    if (!el) return;
    if (!visible) {
      el.style.display = 'none';
      return;
    }
    el.style.display = 'block';
    el.style.left = `${x.toFixed(1)}px`;
    el.style.top = `${y.toFixed(1)}px`;
  }

  dispose(): void {
    this.annotationNodes.clear();
    this.toolbarEl?.remove();
    this.drawerEl?.remove();
    this.hudEl?.remove();
    this.loadingEl?.remove();
    this.errorEl?.remove();
    this.annotationsEl?.remove();
    this.styleEl?.remove();
    this.toolbarEl = null;
    this.drawerEl = null;
    this.hudEl = null;
    this.loadingEl = null;
    this.errorEl = null;
    this.annotationsEl = null;
    this.styleEl = null;
  }
}
