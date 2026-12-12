/**
 * Core Potree point cloud viewer widget using potree-core + Three.js.
 *
 * Uses native Potree Z-up coordinates (`camera.up.set(0, 0, 1)`) so elevation
 * shading, camera coordinates, and OrbitControls all align naturally with LiDAR
 * point clouds in both Potree 1.x (`cloud.js`) and Potree 2.0 (`metadata.json`).
 */

import type { AnyModel } from '@anywidget/types';
import {
  AmbientLight,
  Box3,
  BoxGeometry,
  Color,
  EdgesGeometry,
  Group,
  LineBasicMaterial,
  LineSegments,
  PerspectiveCamera,
  Raycaster,
  Scene,
  Sphere,
  Vector2,
  Vector3,
  WebGLRenderer,
} from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import {
  ClipMode,
  GRAYSCALE,
  INFERNO,
  PLASMA,
  PointCloudOctree,
  PointColorType,
  PointShape,
  PointSizeType,
  Potree,
  PotreeRenderer,
  RAINBOW,
  SPECTRAL,
  VIRIDIS,
  YELLOW_GREEN,
  createClipBox,
} from 'potree-core';
import type {
  AnnotationConfig,
  CameraViewPreset,
  ClipBoxConfig,
  ClipModeName,
  GradientName,
  PickedPointInfo,
  PointCloudMaterial as PointCloudMaterialConfig,
  PointColorTypeName,
  PointShapeName,
  PointSizeTypeName,
  PotreeStats,
} from '../types/potree';
import { PotreeRequestManager, parsePointCloudUrl } from './PotreeRequestManager';
import { PotreeUI } from './PotreeUI';

export interface PotreeJsCall {
  id: number;
  method: string;
  args: unknown[];
  kwargs: Record<string, unknown>;
}

export interface PotreeModel extends AnyModel {
  get(key: 'width'): string;
  get(key: 'height'): string;
  get(key: 'point_budget'): number;
  get(key: 'point_size'): number;
  get(key: 'fov'): number;
  get(key: 'background'): string;
  get(key: 'edl_enabled'): boolean;
  get(key: 'edl_radius'): number;
  get(key: 'edl_strength'): number;
  get(key: 'show_controls'): boolean;
  get(key: 'point_clouds'): Record<
    string,
    {
      url: string;
      name: string;
      visible: boolean;
      material: PointCloudMaterialConfig;
      fit_to_screen?: boolean;
    }
  >;
  get(key: 'annotations'): Record<string, AnnotationConfig>;
  get(key: 'clip_boxes'): ClipBoxConfig[];
  get(key: 'clip_mode'): ClipModeName;
  get(key: 'camera_position'): [number, number, number];
  get(key: 'camera_target'): [number, number, number];
  get(key: '_js_calls'): PotreeJsCall[];
}

interface PointCloudSource {
  url: string;
  material: PointCloudMaterialConfig;
  visible: boolean;
  fitToScreen: boolean;
}

interface CameraAnimation {
  startPos: Vector3;
  endPos: Vector3;
  startTarget: Vector3;
  endTarget: Vector3;
  startTime: number;
  duration: number;
}

const POINT_SIZE_TYPE_MAP: Record<PointSizeTypeName, PointSizeType> = {
  fixed: PointSizeType.FIXED,
  attenuated: PointSizeType.ATTENUATED,
  adaptive: PointSizeType.ADAPTIVE,
};

const POINT_SHAPE_MAP: Record<PointShapeName, PointShape> = {
  square: PointShape.SQUARE,
  circle: PointShape.CIRCLE,
  paraboloid: PointShape.PARABOLOID,
};

const POINT_COLOR_TYPE_MAP: Record<string, PointColorType> = {
  rgb: PointColorType.RGB,
  rgba: PointColorType.RGB,
  color: PointColorType.COLOR,
  depth: PointColorType.DEPTH,
  height: PointColorType.HEIGHT,
  elevation: PointColorType.ELEVATION,
  intensity: PointColorType.INTENSITY,
  intensity_gradient: PointColorType.INTENSITY_GRADIENT,
  lod: PointColorType.LOD,
  level_of_detail: PointColorType.LEVEL_OF_DETAIL,
  point_index: PointColorType.POINT_INDEX,
  classification: PointColorType.CLASSIFICATION,
  return_number: PointColorType.RETURN_NUMBER,
  source: PointColorType.SOURCE,
  normal: PointColorType.NORMAL,
  normals: PointColorType.NORMAL,
  phong: PointColorType.PHONG,
  rgb_height: PointColorType.RGB_HEIGHT,
  composite: PointColorType.COMPOSITE,
};

const GRADIENT_MAP: Record<GradientName, typeof SPECTRAL> = {
  spectral: SPECTRAL,
  viridis: VIRIDIS,
  plasma: PLASMA,
  inferno: INFERNO,
  rainbow: RAINBOW,
  grayscale: GRAYSCALE,
  yellow_green: YELLOW_GREEN,
};

const CLIP_MODE_MAP: Record<ClipModeName, ClipMode> = {
  disabled: ClipMode.DISABLED,
  clip_outside: ClipMode.CLIP_OUTSIDE,
  clip_inside: ClipMode.CLIP_INSIDE,
  highlight_inside: ClipMode.HIGHLIGHT_INSIDE,
};

const CAMERA_PRESET_DIRECTIONS: Record<CameraViewPreset, Vector3> = {
  isometric: new Vector3(0.45, -0.8, 0.45).normalize(),
  front: new Vector3(0, -1, 0.05).normalize(),
  back: new Vector3(0, 1, 0.05).normalize(),
  left: new Vector3(-1, 0, 0.05).normalize(),
  right: new Vector3(1, 0, 0.05).normalize(),
  top: new Vector3(0, -0.01, 1).normalize(),
  bottom: new Vector3(0, -0.01, -1).normalize(),
};

const DEFAULT_CAMERA_POSITION: [number, number, number] = [0, 0, 100];
const DEFAULT_CAMERA_TARGET: [number, number, number] = [0, 0, 0];

/**
 * Interactive Potree point cloud viewer widget.
 */
export class PotreeViewerWidget {
  private readonly model: PotreeModel;
  private readonly el: HTMLElement;
  private container: HTMLDivElement | null = null;
  private canvas: HTMLCanvasElement | null = null;
  private ui: PotreeUI | null = null;

  private scene: Scene | null = null;
  private camera: PerspectiveCamera | null = null;
  private renderer: WebGLRenderer | null = null;
  private controls: OrbitControls | null = null;
  private potree: Potree | null = null;
  private potreeRenderer: PotreeRenderer | null = null;
  private clipHelperGroup: Group | null = null;

  private readonly pointClouds = new Map<string, PointCloudOctree>();
  private readonly pointCloudSources = new Map<string, PointCloudSource>();
  private readonly requestManagers = new Map<string, PotreeRequestManager>();
  private readonly loadingPromises = new Map<string, Promise<PointCloudOctree | null>>();
  private pointCloudList: PointCloudOctree[] = [];

  private readonly annotations = new Map<string, AnnotationConfig>();
  private clipBoxes: ClipBoxConfig[] = [];
  private clipMode: ClipModeName = 'disabled';

  // Active global visualization state (mirrored to UI)
  private currentPointBudget = 1_000_000;
  private currentPointSize = 1.0;
  private currentPointSizeType: PointSizeTypeName = 'adaptive';
  private currentShape: PointShapeName = 'circle';
  private currentColorType: PointColorTypeName = 'rgb';
  private currentSolidColor = '#38bdf8';
  private currentGradient: GradientName = 'spectral';
  private hasGlobalColorTypeOverride = false;
  private hasGlobalSolidColorOverride = false;
  private hasGlobalGradientOverride = false;
  private currentEdlEnabled = true;
  private currentEdlRadius = 1.4;
  private currentEdlStrength = 0.4;
  private currentBackground = '#000000';

  private hasUserCameraOverride = false;
  private cameraCommandVersion = 0;
  private lastErrorCloudName: string | null = null;
  private cameraAnimation: CameraAnimation | null = null;
  private lastSceneRadius = 10;

  private lastProcessedCallId = 0;
  private readonly processedCallIds = new Set<number>();
  private animationId = 0;
  private lastStatsUpdate = 0;
  private disposed = false;

  // Pointer tracking to distinguish click (point pick) from OrbitControls drag
  private pointerDownPos: { x: number; y: number } | null = null;

  private resizeObserver: ResizeObserver | null = null;
  private readonly methodHandlers = new Map<
    string,
    (args: unknown[], kwargs: Record<string, unknown>) => void
  >();

  private readonly onJsCallsChange = (): void => this.processJsCalls();
  private readonly onCustomMessage = (msg: unknown): void => this.handleCustomMessage(msg);
  private readonly onTraitBudgetChange = (): void => {
    const budget = this.model.get('point_budget');
    if (typeof budget === 'number') this.setPointBudget(budget);
  };
  private readonly onTraitSizeChange = (): void => {
    const size = this.model.get('point_size');
    if (typeof size === 'number') this.setPointSize(size);
  };
  private readonly onTraitFovChange = (): void => {
    const fov = this.model.get('fov');
    if (typeof fov === 'number') this.setFOV(fov);
  };
  private readonly onTraitBackgroundChange = (): void => {
    const bg = this.model.get('background');
    if (typeof bg === 'string') this.setBackground(bg);
  };
  private readonly onTraitControlsChange = (): void => {
    const show = this.model.get('show_controls');
    if (typeof show === 'boolean') this.setControlsVisible(show);
  };

  private readonly onPointerDown = (e: PointerEvent): void => {
    if (e.button === 0) {
      this.pointerDownPos = { x: e.clientX, y: e.clientY };
    }
    this.cameraAnimation = null;
  };

  private readonly onPointerUp = (e: PointerEvent): void => {
    if (e.button !== 0 || !this.pointerDownPos) return;
    const dx = e.clientX - this.pointerDownPos.x;
    const dy = e.clientY - this.pointerDownPos.y;
    this.pointerDownPos = null;
    if (dx * dx + dy * dy <= 25) {
      this.pickPointAtClient(e.clientX, e.clientY);
    }
  };

  private readonly onControlsStart = (): void => {
    this.cameraAnimation = null;
  };

  private readonly onControlsEnd = (): void => {
    if (!this.camera || !this.controls) return;
    this.updateCameraClippingPlanes();
    this.sendEvent('camera_change', {
      position: [this.camera.position.x, this.camera.position.y, this.camera.position.z],
      target: [this.controls.target.x, this.controls.target.y, this.controls.target.z],
    });
  };

  constructor(model: PotreeModel, el: HTMLElement) {
    this.model = model;
    this.el = el;
    this.registerMethods();
  }

  private registerMethods(): void {
    this.methodHandlers.set('loadPointCloud', (_a, kw) => {
      void this.loadPointCloud(
        kw.url as string,
        kw.name as string,
        (kw.material as PointCloudMaterialConfig | undefined) ?? {},
        kw.visible as boolean | undefined,
        kw.fitToScreen as boolean | undefined
      );
    });
    this.methodHandlers.set('removePointCloud', (_a, kw) => {
      this.removePointCloud(kw.name as string);
    });
    this.methodHandlers.set('setPointCloudVisibility', (_a, kw) => {
      this.setPointCloudVisibility(kw.name as string, Boolean(kw.visible));
    });
    this.methodHandlers.set('setCameraPosition', (_a, kw) => {
      this.setCameraPosition(kw.x as number, kw.y as number, kw.z as number);
    });
    this.methodHandlers.set('setCameraTarget', (_a, kw) => {
      this.setCameraTarget(kw.x as number, kw.y as number, kw.z as number);
    });
    this.methodHandlers.set('setCameraView', (_a, kw) => {
      this.setCameraView(kw.preset as CameraViewPreset, kw.duration as number | undefined);
    });
    this.methodHandlers.set('flyTo', (args, kw) => this.handleFlyTo(args, kw));
    this.methodHandlers.set('fitBounds', (args, _kw) => this.handleFitBounds(args));
    this.methodHandlers.set('flyToPointCloud', (_a, kw) => {
      void this.flyToPointCloud(
        (kw.name as string | null | undefined) ?? undefined,
        kw.duration as number | undefined
      );
    });
    this.methodHandlers.set('resetCamera', () => this.resetCamera());
    this.methodHandlers.set('setPointBudget', (_a, kw) => {
      this.setPointBudget(kw.budget as number);
    });
    this.methodHandlers.set('setPointSize', (_a, kw) => {
      this.setPointSize(kw.size as number, kw.name as string | undefined);
    });
    this.methodHandlers.set('setPointSizeType', (_a, kw) => {
      this.setPointSizeType(kw.sizeType as PointSizeTypeName, kw.name as string | undefined);
    });
    this.methodHandlers.set('setPointShape', (_a, kw) => {
      this.setPointShape(kw.shape as PointShapeName, kw.name as string | undefined);
    });
    this.methodHandlers.set('setPointColorType', (_a, kw) => {
      this.setPointColorType(kw.colorType as PointColorTypeName, kw.name as string | undefined);
    });
    this.methodHandlers.set('setSolidColor', (_a, kw) => {
      this.setSolidColor(kw.color as string, kw.name as string | undefined);
    });
    this.methodHandlers.set('setGradient', (_a, kw) => {
      this.setGradient(kw.gradient as GradientName, kw.name as string | undefined);
    });
    this.methodHandlers.set('setElevationRange', (_a, kw) => {
      this.setElevationRange(
        kw.min as number,
        kw.max as number,
        kw.name as string | undefined
      );
    });
    this.methodHandlers.set('setOpacity', (_a, kw) => {
      this.setOpacity(kw.opacity as number, kw.name as string | undefined);
    });
    this.methodHandlers.set('setFOV', (_a, kw) => {
      this.setFOV(kw.fov as number);
    });
    this.methodHandlers.set('setBackground', (_a, kw) => {
      this.setBackground(kw.color as string);
    });
    this.methodHandlers.set('setEDL', (_a, kw) => {
      this.setEDL(
        kw.enabled !== false,
        (kw.radius as number | undefined) ?? this.currentEdlRadius,
        (kw.strength as number | undefined) ?? this.currentEdlStrength
      );
    });
    this.methodHandlers.set('addAnnotation', (_a, kw) => {
      this.addAnnotation({
        id: kw.id as string,
        position: kw.position as [number, number, number],
        title: kw.title as string,
        description: kw.description as string | undefined,
        cameraPosition: kw.cameraPosition as [number, number, number] | undefined,
        cameraTarget: kw.cameraTarget as [number, number, number] | undefined,
      });
    });
    this.methodHandlers.set('removeAnnotation', (_a, kw) => {
      this.removeAnnotation(kw.id as string);
    });
    this.methodHandlers.set('clearAnnotations', () => {
      this.clearAnnotations();
    });
    this.methodHandlers.set('addClipBox', (_a, kw) => {
      this.addClipBox({
        id: kw.id as string,
        center: kw.center as [number, number, number],
        size: kw.size as [number, number, number],
        mode: kw.mode as ClipBoxConfig['mode'],
      });
    });
    this.methodHandlers.set('setClipMode', (_a, kw) => {
      this.setClipMode(kw.mode as ClipModeName);
    });
    this.methodHandlers.set('clearClipBoxes', () => {
      this.clearClipBoxes();
    });
    this.methodHandlers.set('setControlsVisible', (_a, kw) => {
      this.setControlsVisible(Boolean(kw.visible));
    });
  }

  async initialize(): Promise<void> {
    this.el.style.width = '100%';
    this.el.style.display = 'block';

    // Container
    this.container = document.createElement('div');
    this.container.style.width = this.model.get('width') || '100%';
    this.container.style.height = this.model.get('height') || '600px';
    this.container.style.position = 'relative';
    this.container.style.minWidth = '200px';
    this.container.style.minHeight = '200px';
    this.el.appendChild(this.container);

    // Canvas
    this.canvas = document.createElement('canvas');
    this.canvas.style.width = '100%';
    this.canvas.style.height = '100%';
    this.canvas.style.display = 'block';
    this.container.appendChild(this.canvas);

    // Read initial traits (use nullish coalescing so explicit 0 values like edl_strength=0.0 are preserved)
    const fov = this.model.get('fov') ?? 60;
    this.currentBackground = this.model.get('background') || '#000000';
    this.currentPointBudget = this.model.get('point_budget') ?? 1_000_000;
    this.currentPointSize = this.model.get('point_size') ?? 1.0;
    this.currentEdlEnabled = this.model.get('edl_enabled') !== false;
    this.currentEdlRadius = this.model.get('edl_radius') ?? 1.4;
    this.currentEdlStrength = this.model.get('edl_strength') ?? 0.4;
    const showControls = this.model.get('show_controls') !== false;

    const camPos = this.model.get('camera_position') || DEFAULT_CAMERA_POSITION;
    const camTarget = this.model.get('camera_target') || DEFAULT_CAMERA_TARGET;
    const hasCustomInitialCamera =
      camPos[0] !== DEFAULT_CAMERA_POSITION[0] ||
      camPos[1] !== DEFAULT_CAMERA_POSITION[1] ||
      camPos[2] !== DEFAULT_CAMERA_POSITION[2] ||
      camTarget[0] !== DEFAULT_CAMERA_TARGET[0] ||
      camTarget[1] !== DEFAULT_CAMERA_TARGET[1] ||
      camTarget[2] !== DEFAULT_CAMERA_TARGET[2];
    if (hasCustomInitialCamera) {
      this.hasUserCameraOverride = true;
    }

    // Three.js scene (native Potree Z-up)
    this.scene = new Scene();
    this.scene.background = new Color(this.currentBackground);
    this.scene.add(new AmbientLight(0xffffff, 1.0));

    this.clipHelperGroup = new Group();
    this.clipHelperGroup.name = 'anymap-potree-clip-helpers';
    this.scene.add(this.clipHelperGroup);

    const rect = this.container.getBoundingClientRect();
    const width = rect.width || 800;
    const height = rect.height || 600;

    this.camera = new PerspectiveCamera(fov, width / height, 0.1, 100000);
    // CRITICAL: set Z-up BEFORE creating OrbitControls so orbiting rotates around Z!
    this.camera.up.set(0, 0, 1);
    this.camera.position.set(camPos[0], camPos[1], camPos[2]);

    this.renderer = new WebGLRenderer({
      canvas: this.canvas,
      alpha: false,
      antialias: true,
      precision: 'highp',
      powerPreference: 'high-performance',
      preserveDrawingBuffer: false,
    });
    this.renderer.setSize(width, height, false);
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));

    // OrbitControls configured for Z-up LiDAR navigation
    this.controls = new OrbitControls(this.camera, this.canvas);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.08;
    this.controls.screenSpacePanning = true;
    this.controls.target.set(camTarget[0], camTarget[1], camTarget[2]);
    this.controls.update();
    this.controls.addEventListener('start', this.onControlsStart);
    this.controls.addEventListener('end', this.onControlsEnd);

    // Canvas click picking
    this.canvas.addEventListener('pointerdown', this.onPointerDown);
    this.canvas.addEventListener('pointerup', this.onPointerUp);

    // Potree core setup
    this.potree = new Potree();
    this.potree.pointBudget = this.currentPointBudget;

    this.potreeRenderer = new PotreeRenderer({
      edl: {
        enabled: this.currentEdlEnabled,
        strength: this.currentEdlStrength,
        radius: this.currentEdlRadius,
        opacity: 1.0,
      },
    });

    // Mount overlay UI
    this.ui = new PotreeUI(
      this.container,
      {
        pointBudget: this.currentPointBudget,
        pointSize: this.currentPointSize,
        pointSizeType: this.currentPointSizeType,
        shape: this.currentShape,
        pointColorType: this.currentColorType,
        color: this.currentSolidColor,
        gradient: this.currentGradient,
        edlEnabled: this.currentEdlEnabled,
        edlRadius: this.currentEdlRadius,
        edlStrength: this.currentEdlStrength,
        background: this.currentBackground,
        clouds: [],
      },
      {
        onPointBudgetChange: (budget) => this.setPointBudget(budget),
        onPointSizeChange: (size) => this.setPointSize(size),
        onPointSizeTypeChange: (type) => this.setPointSizeType(type),
        onPointShapeChange: (shape) => this.setPointShape(shape),
        onPointColorTypeChange: (colorType) => this.setPointColorType(colorType),
        onSolidColorChange: (hex) => this.setSolidColor(hex),
        onGradientChange: (grad) => this.setGradient(grad),
        onEDLChange: (enabled, radius, strength) => this.setEDL(enabled, radius, strength),
        onBackgroundChange: (hex) => this.setBackground(hex),
        onCloudVisibilityChange: (name, visible) => this.setPointCloudVisibility(name, visible),
        onCloudFlyTo: (name) => void this.flyToPointCloud(name),
        onCameraViewPreset: (preset) => this.setCameraView(preset),
        onResetCamera: () => this.resetCamera(),
        onAnnotationClick: (ann) => this.handleAnnotationClick(ann),
      },
      showControls
    );

    // Start animation loop BEFORE awaiting network fetches so UI/loading spinner renders immediately
    this.loop();

    // Resize observer
    if (typeof ResizeObserver !== 'undefined') {
      this.resizeObserver = new ResizeObserver(() => this.onResize());
      this.resizeObserver.observe(this.container);
    }

    // Restore annotations and clip boxes from initial state
    const initialAnnotations = this.model.get('annotations') || {};
    for (const ann of Object.values(initialAnnotations)) {
      if (ann && ann.id) {
        this.annotations.set(ann.id, ann);
      }
    }
    if (this.annotations.size > 0) {
      this.ui.syncAnnotations(Array.from(this.annotations.values()));
    }

    const initialClipMode = this.model.get('clip_mode');
    if (initialClipMode) {
      this.clipMode = initialClipMode;
    }
    const initialClipBoxes = this.model.get('clip_boxes') || [];
    if (Array.isArray(initialClipBoxes) && initialClipBoxes.length > 0) {
      this.clipBoxes = [...initialClipBoxes];
      this.rebuildClipBoxHelpers();
    }

    // Kick off initial-state clouds without blocking listener subscription so a
    // slow remote fetch cannot stall Python->JS commands or render() cleanup.
    // Pending loads respect user camera overrides, material updates, and flyTo.
    const pointCloudsState = this.model.get('point_clouds') || {};
    for (const [name, config] of Object.entries(pointCloudsState)) {
      if (config && config.url) {
        void this.loadPointCloud(
          config.url,
          name,
          config.material ?? {},
          config.visible,
          config.fit_to_screen
        );
      }
    }

    if (this.disposed) return;

    // Listen for model changes and custom comm messages
    this.model.on('change:_js_calls', this.onJsCallsChange);
    this.model.on('msg:custom', this.onCustomMessage);
    this.model.on('change:point_budget', this.onTraitBudgetChange);
    this.model.on('change:point_size', this.onTraitSizeChange);
    this.model.on('change:fov', this.onTraitFovChange);
    this.model.on('change:background', this.onTraitBackgroundChange);
    this.model.on('change:show_controls', this.onTraitControlsChange);

    // Process pending JS calls from trait and request replay from kernel
    this.processJsCalls();
    if (typeof this.model.send === 'function') {
      try {
        this.model.send({ type: 'request_replay', after_id: this.lastProcessedCallId });
      } catch {
        // Offline / mock model
      }
    }
  }

  private onResize(): void {
    if (!this.container || !this.renderer || !this.camera) return;
    const rect = this.container.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) return;
    this.renderer.setSize(rect.width, rect.height, false);
    this.camera.aspect = rect.width / rect.height;
    this.camera.updateProjectionMatrix();
  }

  private loop = (): void => {
    if (this.disposed) return;
    this.animationId = requestAnimationFrame(this.loop);
    if (
      !this.potree ||
      !this.camera ||
      !this.renderer ||
      !this.scene ||
      !this.controls ||
      !this.potreeRenderer
    ) {
      return;
    }

    this.stepCameraAnimation();
    this.controls.update();

    if (this.pointCloudList.length > 0) {
      this.potree.updatePointClouds(this.pointCloudList, this.camera, this.renderer);
    }

    this.potreeRenderer.render({
      renderer: this.renderer,
      scene: this.scene,
      camera: this.camera,
      pointClouds: this.pointCloudList,
    });

    this.updateAnnotationProjections();

    const now = performance.now();
    if (now - this.lastStatsUpdate > 250) {
      this.lastStatsUpdate = now;
      this.ui?.updateStats(this.getStats());
    }
  };

  private stepCameraAnimation(): void {
    if (!this.cameraAnimation || !this.camera || !this.controls) return;
    const anim = this.cameraAnimation;
    const elapsed = performance.now() - anim.startTime;
    const rawT = anim.duration > 0 ? Math.min(1, elapsed / anim.duration) : 1;
    // Smooth ease-out cubic
    const t = 1 - Math.pow(1 - rawT, 3);

    this.camera.position.lerpVectors(anim.startPos, anim.endPos, t);
    this.controls.target.lerpVectors(anim.startTarget, anim.endTarget, t);
    this.updateCameraClippingPlanes();

    if (rawT >= 1) {
      this.cameraAnimation = null;
    }
  }

  private updateAnnotationProjections(): void {
    if (!this.ui || !this.camera || !this.container || this.annotations.size === 0) return;
    const width = this.container.clientWidth;
    const height = this.container.clientHeight;
    if (width === 0 || height === 0) return;

    const proj = new Vector3();
    for (const ann of this.annotations.values()) {
      proj.set(ann.position[0], ann.position[1], ann.position[2]);
      proj.project(this.camera);
      const isInFront = proj.z >= -1 && proj.z <= 1;
      const sx = (proj.x * 0.5 + 0.5) * width;
      const sy = (-proj.y * 0.5 + 0.5) * height;
      const inBounds = isInFront && sx >= -50 && sx <= width + 50 && sy >= -50 && sy <= height + 50;
      this.ui.updateAnnotationPosition(ann.id, sx, sy, inBounds);
    }
  }

  private sendEvent(type: string, data: unknown): void {
    if (this.disposed) return;
    try {
      const event = { type, data, timestamp: Date.now() };
      if (typeof this.model.set === 'function') {
        this.model.set('_js_events', [event]);
        this.model.save_changes?.();
      }
    } catch {
      // Standalone / mock model
    }
  }

  private handleCustomMessage(msg: unknown): void {
    if (!msg || typeof msg !== 'object') return;
    const payload = msg as {
      type?: string;
      call?: PotreeJsCall;
      calls?: PotreeJsCall[];
    };
    if (payload.type === 'js_call' && payload.call) {
      this.dispatchCall(payload.call);
    } else if (payload.type === 'js_calls_replay' && Array.isArray(payload.calls)) {
      for (const call of payload.calls) {
        this.dispatchCall(call);
      }
    }
  }

  private dispatchCall(call: PotreeJsCall): void {
    if (!call || typeof call.id !== 'number') return;
    if (this.processedCallIds.has(call.id)) return;
    this.processedCallIds.add(call.id);
    if (call.id > this.lastProcessedCallId) {
      this.lastProcessedCallId = call.id;
    }
    this.executeMethod(call);
  }

  private processJsCalls(): void {
    const jsCalls = this.model.get('_js_calls') || [];
    for (const call of jsCalls) {
      if (call && call.id > this.lastProcessedCallId && !this.processedCallIds.has(call.id)) {
        this.dispatchCall(call);
      }
    }
  }

  private executeMethod(call: { method: string; args: unknown[]; kwargs: Record<string, unknown> }): void {
    const { method, args, kwargs } = call;
    const handler = this.methodHandlers.get(method);
    if (handler) {
      try {
        handler(args ?? [], kwargs ?? {});
      } catch (error) {
        console.error(`Error executing Potree method ${method}:`, error);
      }
    } else {
      console.warn(`Unknown Potree method: ${method}`);
    }
  }

  // ---------------------------------------------------------------------------
  // Point Cloud Lifecycle
  // ---------------------------------------------------------------------------

  async loadPointCloud(
    url: string,
    name: string,
    material: PointCloudMaterialConfig = {},
    visible = true,
    fitToScreen = true
  ): Promise<PointCloudOctree | null> {
    if (!this.potree || !this.scene || this.disposed) return null;

    // Deduplicate replay of an already loaded (or loading) cloud at the same URL
    const current = this.pointCloudSources.get(name);
    if (current && current.url === url) {
      current.material = { ...material };
      current.visible = visible;
      current.fitToScreen = fitToScreen;
      const existing = this.pointClouds.get(name);
      if (existing) {
        const effectiveMaterial = this.buildEffectiveMaterial(current.material);
        this.applyPointCloudConfig(existing, effectiveMaterial, current.visible);
        this.syncCloudListUI();
      }
      return existing ?? (this.loadingPromises.get(name) ?? null);
    }

    // Same name, different URL: replace cleanly
    if (current) {
      this.removePointCloud(name);
    }

    const loadCameraVersion = this.cameraCommandVersion;
    const source: PointCloudSource = {
      url,
      material: { ...material },
      visible,
      fitToScreen,
    };
    this.pointCloudSources.set(name, source);
    if (this.lastErrorCloudName === name) {
      this.ui?.clearError();
      this.lastErrorCloudName = null;
    }
    this.ui?.setLoading(true, `Loading ${name}...`);
    this.syncCloudListUI();

    const loadPromise = (async (): Promise<PointCloudOctree | null> => {
      try {
        const parsed = parsePointCloudUrl(url);
        let filename = parsed.filename;

        // If user supplied a directory URL ending with '/', detect metadata.json or cloud.js
        const requestManager = new PotreeRequestManager(
          parsed.baseUrl,
          parsed.search,
          (errMsg) => {
            if (!this.disposed && this.pointCloudSources.get(name) === source) {
              this.lastErrorCloudName = name;
              this.ui?.showError(errMsg);
            }
          }
        );
        this.requestManagers.set(name, requestManager);

        if (!filename) {
          filename = await this.detectEntryFile(requestManager);
        }

        const pco = await this.potree!.loadPointCloud(filename, requestManager);

        // Guard against removal, replacement, or destroy while loading
        if (this.disposed || this.pointCloudSources.get(name) !== source || !this.scene) {
          pco.dispose();
          requestManager.dispose();
          return null;
        }

        // Keep native Potree Z-up coordinates (no X-rotation!).
        // Update matrixWorld immediately so bounding box & height range are accurate.
        pco.name = name;
        pco.updateMatrixWorld(true);

        // Color encoding: keep sRGB pass-through so RGB point colors match source
        pco.material.inputColorEncoding = 1;
        pco.material.outputColorEncoding = 1;

        // Compute tight elevation range in world Z coordinates
        const worldBox = this.getCloudWorldBounds(pco);
        if (worldBox && !worldBox.isEmpty()) {
          pco.material.heightMin = worldBox.min.z;
          pco.material.heightMax = worldBox.max.z;
        }

        // Auto-detect intensity range from Potree 2.0 metadata if present
        this.applyAutoIntensityRange(pco);

        // Apply latest material & visibility config (may have been updated while loading).
        const effectiveMaterial = this.buildEffectiveMaterial(source.material);
        this.applyPointCloudConfig(pco, effectiveMaterial, source.visible);

        // Apply any active clip boxes and clip mode
        this.applyClipBoxesToCloud(pco);

        this.scene.add(pco);
        this.pointClouds.set(name, pco);
        this.pointCloudList = Array.from(this.pointClouds.values());
        if (this.lastErrorCloudName === name) {
          this.ui?.clearError();
          this.lastErrorCloudName = null;
        }

        // Frame camera smartly unless caller opted out or moved the camera since load began
        if (
          source.fitToScreen &&
          !this.hasUserCameraOverride &&
          this.cameraCommandVersion === loadCameraVersion
        ) {
          this.autoFrameAfterLoad(name);
        }

        this.syncUIWithCloudMaterial(effectiveMaterial);
        this.syncCloudListUI();
        this.sendEvent('point_cloud_loaded', {
          name,
          url,
          boundingBox: worldBox
            ? {
                min: [worldBox.min.x, worldBox.min.y, worldBox.min.z],
                max: [worldBox.max.x, worldBox.max.y, worldBox.max.z],
              }
            : null,
        });

        return pco;
      } catch (error) {
        const isCurrentSource = this.pointCloudSources.get(name) === source;
        if (isCurrentSource) {
          this.pointCloudSources.delete(name);
          this.requestManagers.get(name)?.dispose();
          this.requestManagers.delete(name);
        }
        const msg = error instanceof Error ? error.message : String(error);
        if (isCurrentSource && !this.disposed) {
          console.error(`Error loading point cloud "${name}" from ${url}:`, error);
          this.lastErrorCloudName = name;
          this.ui?.showError(`Failed to load "${name}": ${msg}`);
          this.syncCloudListUI();
          this.sendEvent('point_cloud_error', { name, url, error: msg });
        }
        return null;
      }
    })();

    this.loadingPromises.set(name, loadPromise);
    void loadPromise.finally(() => {
      if (this.loadingPromises.get(name) === loadPromise) {
        this.loadingPromises.delete(name);
      }
      if (this.loadingPromises.size === 0) {
        this.ui?.setLoading(false);
      }
    });
    return loadPromise;
  }

  private buildEffectiveMaterial(sourceMaterial: PointCloudMaterialConfig): PointCloudMaterialConfig {
    const definedSourceMaterial = Object.fromEntries(
      Object.entries(sourceMaterial).filter(([, v]) => v != null)
    ) as PointCloudMaterialConfig;
    // If the cloud supplies an explicit solid color without a color mode, do not
    // let a global mode like 'elevation' prevent applyPointCloudConfig from using COLOR.
    const hasExplicitColorOnly =
      Boolean(definedSourceMaterial.color) &&
      !definedSourceMaterial.pointColorType &&
      !definedSourceMaterial.activeAttributeName;
    return {
      size: this.currentPointSize,
      pointSizeType: this.currentPointSizeType,
      shape: this.currentShape,
      ...(this.hasGlobalColorTypeOverride && !hasExplicitColorOnly
        ? { pointColorType: this.currentColorType }
        : {}),
      ...(this.hasGlobalSolidColorOverride ? { color: this.currentSolidColor } : {}),
      ...(this.hasGlobalGradientOverride ? { gradient: this.currentGradient } : {}),
      ...definedSourceMaterial,
    };
  }

  private async detectEntryFile(requestManager: PotreeRequestManager): Promise<string> {
    for (const candidate of ['metadata.json', 'cloud.js']) {
      if (await requestManager.probeExists(candidate)) {
        return candidate;
      }
    }
    return 'cloud.js';
  }

  private applyAutoIntensityRange(pco: PointCloudOctree): void {
    const geom = pco.pcoGeometry as unknown as {
      pointAttributes?: {
        attributes?: Array<{ name?: string; range?: [number, number] }>;
      };
    };
    const attrs = geom?.pointAttributes?.attributes;
    if (!Array.isArray(attrs)) return;
    const intensityAttr = attrs.find(
      (a) => typeof a?.name === 'string' && a.name.toLowerCase() === 'intensity'
    );
    if (
      intensityAttr?.range &&
      Number.isFinite(intensityAttr.range[0]) &&
      Number.isFinite(intensityAttr.range[1]) &&
      intensityAttr.range[1] > intensityAttr.range[0]
    ) {
      pco.material.intensityRange = [intensityAttr.range[0], intensityAttr.range[1]];
    }
  }

  private hasRgbAttribute(pco: PointCloudOctree): boolean {
    const pa = pco.pcoGeometry?.pointAttributes as unknown as
      | {
          hasColors?: () => boolean;
          attributes?: Array<{ name?: string | number }>;
        }
      | undefined;
    if (!pa) return true;
    if (typeof pa.hasColors === 'function') {
      return pa.hasColors();
    }
    const attrs = pa.attributes;
    if (!Array.isArray(attrs) || attrs.length === 0) return true;
    return attrs.some((a) => {
      if (typeof a?.name === 'number') {
        return a.name === 1 || a.name === 2 || a.name === 3;
      }
      if (typeof a?.name === 'string') {
        const n = a.name.toLowerCase();
        return n === 'rgb' || n === 'rgba' || n === 'color_packed' || n.includes('color');
      }
      return false;
    });
  }

  private applyPointCloudConfig(
    pco: PointCloudOctree,
    material?: PointCloudMaterialConfig,
    visible?: boolean
  ): void {
    if (material) {
      if (typeof material.size === 'number') {
        pco.material.size = material.size;
      }
      if (typeof material.minSize === 'number') {
        pco.material.minSize = material.minSize;
      }
      if (typeof material.maxSize === 'number') {
        pco.material.maxSize = material.maxSize;
      }
      if (
        material.pointSizeType &&
        Object.prototype.hasOwnProperty.call(POINT_SIZE_TYPE_MAP, material.pointSizeType)
      ) {
        pco.material.pointSizeType = POINT_SIZE_TYPE_MAP[material.pointSizeType];
      }
      if (
        material.shape &&
        Object.prototype.hasOwnProperty.call(POINT_SHAPE_MAP, material.shape)
      ) {
        pco.material.shape = POINT_SHAPE_MAP[material.shape];
      }
      if (typeof material.opacity === 'number') {
        pco.material.opacity = material.opacity;
      }
      if (
        material.gradient &&
        Object.prototype.hasOwnProperty.call(GRADIENT_MAP, material.gradient)
      ) {
        pco.material.gradient = GRADIENT_MAP[material.gradient];
      }
      if (
        Array.isArray(material.elevationRange) &&
        material.elevationRange.length === 2
      ) {
        pco.material.heightMin = material.elevationRange[0];
        pco.material.heightMax = material.elevationRange[1];
      }
      if (
        Array.isArray(material.intensityRange) &&
        material.intensityRange.length === 2
      ) {
        pco.material.intensityRange = [material.intensityRange[0], material.intensityRange[1]];
      }
      if (typeof material.rgbBrightness === 'number') {
        pco.material.rgbBrightness = material.rgbBrightness;
      }
      if (typeof material.rgbContrast === 'number') {
        pco.material.rgbContrast = material.rgbContrast;
      }
      if (typeof material.rgbGamma === 'number') {
        pco.material.rgbGamma = material.rgbGamma;
      }

      // Color mode resolution:
      // 1. Explicit pointColorType / activeAttributeName
      // 2. Explicit solid color hex -> PointColorType.COLOR
      // 3. Fallback to ELEVATION if point cloud lacks RGB attributes
      const requestedColorMode = (
        material.pointColorType ?? material.activeAttributeName
      )?.toLowerCase();

      if (requestedColorMode && Object.prototype.hasOwnProperty.call(POINT_COLOR_TYPE_MAP, requestedColorMode)) {
        pco.material.pointColorType = POINT_COLOR_TYPE_MAP[requestedColorMode];
      } else if (material.color) {
        pco.material.pointColorType = PointColorType.COLOR;
      } else if (!this.hasRgbAttribute(pco)) {
        pco.material.pointColorType = PointColorType.ELEVATION;
      } else {
        pco.material.pointColorType = PointColorType.RGB;
      }

      if (material.color) {
        pco.material.color = new Color(material.color);
      }
    }

    pco.visible = visible !== false;
  }

  removePointCloud(name: string): void {
    this.pointCloudSources.delete(name);
    this.requestManagers.get(name)?.dispose();
    this.requestManagers.delete(name);

    const pco = this.pointClouds.get(name);
    if (pco) {
      this.scene?.remove(pco);
      pco.dispose();
      this.pointClouds.delete(name);
      this.pointCloudList = Array.from(this.pointClouds.values());
    }
    this.syncCloudListUI();
  }

  setPointCloudVisibility(name: string, visible: boolean): void {
    const source = this.pointCloudSources.get(name);
    if (source) {
      source.visible = visible;
    }
    const pco = this.pointClouds.get(name);
    if (pco) {
      pco.visible = visible;
    }
    this.syncCloudListUI();
  }

  // ---------------------------------------------------------------------------
  // Bounding Box & Smart Camera Framing
  // ---------------------------------------------------------------------------

  getCloudWorldBounds(pco: PointCloudOctree): Box3 | null {
    const geom = pco.pcoGeometry;
    if (!geom) return null;
    pco.updateMatrixWorld(true);
    const localBox =
      geom.tightBoundingBox && !geom.tightBoundingBox.isEmpty()
        ? geom.tightBoundingBox
        : geom.boundingBox;
    if (!localBox || localBox.isEmpty()) return null;
    return localBox.clone().applyMatrix4(pco.matrixWorld);
  }

  private getCombinedBounds(onlyVisible = true): Box3 | null {
    const combined = new Box3();
    for (const pco of this.pointCloudList) {
      if (onlyVisible && !pco.visible) continue;
      const box = this.getCloudWorldBounds(pco);
      if (box && !box.isEmpty()) {
        combined.union(box);
      }
    }
    return combined.isEmpty() ? null : combined;
  }

  /**
   * Frame a newly loaded cloud cleanly: if multiple clouds are spatially close
   * (same CRS / region), frame all of them; if they are in completely unrelated
   * coordinate systems (e.g., local origin + UTM 600km away), frame the newly
   * loaded cloud so the camera does not pull back hundreds of kilometers.
   */
  private autoFrameAfterLoad(newCloudName: string): void {
    const newPco = this.pointClouds.get(newCloudName);
    if (!newPco) return;
    const newBox = this.getCloudWorldBounds(newPco);
    if (!newBox) return;

    if (this.pointCloudList.length === 1) {
      this.frameBox(newBox, CAMERA_PRESET_DIRECTIONS.isometric, 0);
      return;
    }

    const combined = this.getCombinedBounds(true);
    if (!combined) {
      this.frameBox(newBox, CAMERA_PRESET_DIRECTIONS.isometric, 0);
      return;
    }

    const newRadius = Math.max(newBox.getBoundingSphere(new Sphere()).radius, 0.1);
    const combinedRadius = combined.getBoundingSphere(new Sphere()).radius;
    if (combinedRadius <= newRadius * 12) {
      this.frameBox(combined, CAMERA_PRESET_DIRECTIONS.isometric, 0);
    } else {
      this.frameBox(newBox, CAMERA_PRESET_DIRECTIONS.isometric, 0);
    }
  }

  private frameBox(box: Box3, viewDirection: Vector3, durationMs = 350): void {
    if (!this.camera || !this.controls || box.isEmpty()) return;

    const center = box.getCenter(new Vector3());
    const sphere = box.getBoundingSphere(new Sphere());
    const radius = Math.max(sphere.radius, 0.1);
    this.lastSceneRadius = radius;

    const vFovRad = (this.camera.fov * Math.PI) / 180;
    const aspect = Math.max(this.camera.aspect || 1, 0.01);
    const hFovRad = 2 * Math.atan(Math.tan(vFovRad / 2) * aspect);
    const minFov = Math.min(vFovRad, hFovRad);
    const distance = (radius / Math.sin(minFov / 2)) * 1.15;

    const dir = viewDirection.clone().normalize();
    const targetPos = center.clone().addScaledVector(dir, distance);

    this.controls.minDistance = Math.max(0.01, radius * 0.02);
    this.controls.maxDistance = Math.max(distance * 20, radius * 50);

    if (durationMs <= 0) {
      this.cameraAnimation = null;
      this.camera.position.copy(targetPos);
      this.controls.target.copy(center);
      this.controls.update();
      this.updateCameraClippingPlanes(radius);
    } else {
      this.cameraAnimation = {
        startPos: this.camera.position.clone(),
        endPos: targetPos,
        startTarget: this.controls.target.clone(),
        endTarget: center,
        startTime: performance.now(),
        duration: durationMs,
      };
    }
  }

  private updateCameraClippingPlanes(referenceRadius?: number): void {
    if (!this.camera || !this.controls) return;
    const dist = Math.max(this.camera.position.distanceTo(this.controls.target), 0.1);
    const radius = referenceRadius ?? this.lastSceneRadius;
    const near = Math.max(1e-3, Math.min(dist * 0.002, radius * 0.01));
    const far = Math.max(dist * 25, radius * 100, 10000);
    if (
      Math.abs(this.camera.near - near) / Math.max(this.camera.near, 1e-6) > 0.05 ||
      Math.abs(this.camera.far - far) / Math.max(this.camera.far, 1) > 0.05
    ) {
      this.camera.near = near;
      this.camera.far = far;
      this.camera.updateProjectionMatrix();
    }
  }

  // ---------------------------------------------------------------------------
  // Camera Control Methods
  // ---------------------------------------------------------------------------

  setCameraPosition(x: number, y: number, z: number): void {
    if (!this.camera) return;
    this.cameraCommandVersion++;
    this.hasUserCameraOverride = true;
    this.cameraAnimation = null;
    this.camera.position.set(x, y, z);
    this.controls?.update();
    this.updateCameraClippingPlanes();
  }

  setCameraTarget(x: number, y: number, z: number): void {
    if (!this.controls) return;
    this.cameraCommandVersion++;
    this.hasUserCameraOverride = true;
    this.cameraAnimation = null;
    this.controls.target.set(x, y, z);
    this.controls.update();
    this.updateCameraClippingPlanes();
  }

  setCameraView(preset: CameraViewPreset, durationMs = 350): void {
    this.cameraCommandVersion++;
    const dir = CAMERA_PRESET_DIRECTIONS[preset] ?? CAMERA_PRESET_DIRECTIONS.isometric;
    const box = this.getTargetFocusBox();
    if (box) {
      this.frameBox(box, dir, durationMs);
    }
  }

  private getTargetFocusBox(): Box3 | null {
    // If multiple clouds are in different CRS, prefer the cloud closest to the current camera target
    if (this.pointCloudList.length > 1 && this.controls) {
      const combined = this.getCombinedBounds(true);
      const visibleClouds = this.pointCloudList.filter((p) => p.visible);
      if (visibleClouds.length > 0 && combined) {
        let bestCloud = visibleClouds[0];
        let bestDist = Infinity;
        let maxSingleRadius = 0.1;
        for (const pco of visibleClouds) {
          const b = this.getCloudWorldBounds(pco);
          if (!b) continue;
          const r = b.getBoundingSphere(new Sphere()).radius;
          if (r > maxSingleRadius) maxSingleRadius = r;
          const d = b.getCenter(new Vector3()).distanceTo(this.controls.target);
          if (d < bestDist) {
            bestDist = d;
            bestCloud = pco;
          }
        }
        const combinedRadius = combined.getBoundingSphere(new Sphere()).radius;
        if (combinedRadius > maxSingleRadius * 12) {
          return this.getCloudWorldBounds(bestCloud);
        }
        return combined;
      }
    }
    return this.getCombinedBounds(true) ?? this.getCombinedBounds(false);
  }

  async flyToPointCloud(name?: string, durationMs = 350): Promise<void> {
    const commandVersion = ++this.cameraCommandVersion;
    if (name) {
      // Wait if this cloud is currently loading
      const pending = this.loadingPromises.get(name);
      if (pending) {
        await pending;
      }
      if (this.disposed || this.cameraCommandVersion !== commandVersion) return;
      const pco = this.pointClouds.get(name);
      if (pco) {
        const box = this.getCloudWorldBounds(pco);
        if (box) {
          this.frameBox(box, CAMERA_PRESET_DIRECTIONS.isometric, durationMs);
        }
      }
    } else {
      if (this.loadingPromises.size > 0) {
        await Promise.allSettled(this.loadingPromises.values());
      }
      if (this.disposed || this.cameraCommandVersion !== commandVersion) return;
      const box = this.getTargetFocusBox();
      if (box) {
        this.frameBox(box, CAMERA_PRESET_DIRECTIONS.isometric, durationMs);
      }
    }
  }

  resetCamera(): void {
    this.cameraCommandVersion++;
    this.hasUserCameraOverride = false;
    const box = this.getTargetFocusBox();
    if (box) {
      this.frameBox(box, CAMERA_PRESET_DIRECTIONS.isometric, 350);
    }
  }

  private handleFlyTo(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.camera || !this.controls) return;
    this.cameraCommandVersion++;
    this.hasUserCameraOverride = true;
    const x = (args[0] as number | undefined) ?? (kwargs.x as number | undefined) ?? 0;
    const y = (args[1] as number | undefined) ?? (kwargs.y as number | undefined) ?? 0;
    const z = (args[2] as number | undefined) ?? (kwargs.z as number | undefined) ?? this.controls.target.z;

    const target = new Vector3(x, y, z);
    const offset = this.camera.position.clone().sub(this.controls.target);
    if (offset.lengthSq() === 0) {
      offset.copy(CAMERA_PRESET_DIRECTIONS.isometric).multiplyScalar(50);
    }
    if (typeof kwargs.zoom === 'number' && kwargs.zoom > 0) {
      const distance = Math.max(1, 1000 / Math.pow(2, kwargs.zoom));
      offset.setLength(distance);
    }
    this.cameraAnimation = null;
    this.controls.target.copy(target);
    this.camera.position.copy(target).add(offset);
    this.controls.update();
    this.updateCameraClippingPlanes();
  }

  private handleFitBounds(args: unknown[]): void {
    if (!this.camera || !this.controls) return;
    const bounds = args[0] as number[] | undefined;
    if (!Array.isArray(bounds) || bounds.length < 4) {
      this.resetCamera();
      return;
    }
    const min =
      bounds.length >= 6
        ? new Vector3(bounds[0], bounds[1], bounds[2])
        : new Vector3(bounds[0], bounds[1], 0);
    const max =
      bounds.length >= 6
        ? new Vector3(bounds[3], bounds[4], bounds[5])
        : new Vector3(bounds[2], bounds[3], 0);
    this.cameraCommandVersion++;
    this.hasUserCameraOverride = true;
    this.frameBox(new Box3(min, max), CAMERA_PRESET_DIRECTIONS.isometric, 0);
  }

  // ---------------------------------------------------------------------------
  // Visualization Settings
  // ---------------------------------------------------------------------------

  private forEachTargetCloud(
    name: string | undefined,
    fn: (pco: PointCloudOctree) => void
  ): void {
    if (name) {
      const pco = this.pointClouds.get(name);
      if (pco) {
        fn(pco);
      }
    } else {
      for (const pco of this.pointClouds.values()) {
        fn(pco);
      }
    }
  }

  private updatePendingSources(
    name: string | undefined,
    patch: Partial<PointCloudMaterialConfig>
  ): void {
    if (name) {
      const src = this.pointCloudSources.get(name);
      if (src) {
        src.material = { ...src.material, ...patch };
      }
    } else {
      for (const src of this.pointCloudSources.values()) {
        src.material = { ...src.material, ...patch };
      }
    }
  }

  setPointBudget(budget: number): void {
    this.currentPointBudget = budget;
    if (this.potree) {
      this.potree.pointBudget = budget;
    }
    this.ui?.syncState({ pointBudget: budget });
  }

  setPointSize(size: number, name?: string): void {
    if (!name) this.currentPointSize = size;
    this.updatePendingSources(name, { size });
    this.forEachTargetCloud(name, (pco) => {
      pco.material.size = size;
    });
    this.ui?.syncState({ pointSize: size });
  }

  setPointSizeType(sizeType: PointSizeTypeName, name?: string): void {
    if (!Object.prototype.hasOwnProperty.call(POINT_SIZE_TYPE_MAP, sizeType)) return;
    const mapped = POINT_SIZE_TYPE_MAP[sizeType];
    if (!name) this.currentPointSizeType = sizeType;
    this.updatePendingSources(name, { pointSizeType: sizeType });
    this.forEachTargetCloud(name, (pco) => {
      pco.material.pointSizeType = mapped;
    });
    this.ui?.syncState({ pointSizeType: sizeType });
  }

  setPointShape(shape: PointShapeName, name?: string): void {
    if (!Object.prototype.hasOwnProperty.call(POINT_SHAPE_MAP, shape)) return;
    const mapped = POINT_SHAPE_MAP[shape];
    if (!name) this.currentShape = shape;
    this.updatePendingSources(name, { shape });
    this.forEachTargetCloud(name, (pco) => {
      pco.material.shape = mapped;
    });
    this.ui?.syncState({ shape });
  }

  setPointColorType(colorType: PointColorTypeName, name?: string): void {
    const key = colorType.toLowerCase();
    if (!Object.prototype.hasOwnProperty.call(POINT_COLOR_TYPE_MAP, key)) return;
    const mapped = POINT_COLOR_TYPE_MAP[key];
    if (!name) {
      this.currentColorType = colorType;
      this.hasGlobalColorTypeOverride = true;
    }
    this.updatePendingSources(name, { pointColorType: colorType });
    this.forEachTargetCloud(name, (pco) => {
      pco.material.pointColorType = mapped;
      if (mapped === PointColorType.COLOR) {
        const cloudColor = this.pointCloudSources.get(pco.name)?.material.color;
        if (!cloudColor && !pco.material.color) {
          pco.material.color = new Color(this.currentSolidColor);
        } else if (cloudColor) {
          pco.material.color = new Color(cloudColor);
        }
      }
    });
    this.ui?.syncState({ pointColorType: colorType });
  }

  setSolidColor(hex: string, name?: string): void {
    if (!name) {
      this.currentSolidColor = hex;
      this.currentColorType = 'color';
      this.hasGlobalSolidColorOverride = true;
      this.hasGlobalColorTypeOverride = true;
    }
    this.updatePendingSources(name, { color: hex, pointColorType: 'color' });
    this.forEachTargetCloud(name, (pco) => {
      pco.material.color = new Color(hex);
      pco.material.pointColorType = PointColorType.COLOR;
    });
    this.ui?.syncState({ color: hex, pointColorType: 'color' });
  }

  setGradient(gradient: GradientName, name?: string): void {
    if (!Object.prototype.hasOwnProperty.call(GRADIENT_MAP, gradient)) return;
    const mapped = GRADIENT_MAP[gradient];
    if (!name) {
      this.currentGradient = gradient;
      this.hasGlobalGradientOverride = true;
    }
    this.updatePendingSources(name, { gradient });
    this.forEachTargetCloud(name, (pco) => {
      pco.material.gradient = mapped;
    });
    this.ui?.syncState({ gradient });
  }

  setElevationRange(minHeight: number, maxHeight: number, name?: string): void {
    this.updatePendingSources(name, { elevationRange: [minHeight, maxHeight] });
    this.forEachTargetCloud(name, (pco) => {
      pco.material.heightMin = minHeight;
      pco.material.heightMax = maxHeight;
    });
  }

  setOpacity(opacity: number, name?: string): void {
    const clamped = Math.max(0, Math.min(1, opacity));
    this.updatePendingSources(name, { opacity: clamped });
    this.forEachTargetCloud(name, (pco) => {
      pco.material.opacity = clamped;
    });
  }

  setFOV(fov: number): void {
    if (!this.camera) return;
    this.camera.fov = fov;
    this.camera.updateProjectionMatrix();
  }

  setBackground(color: string): void {
    this.currentBackground = color;
    if (this.scene) {
      this.scene.background = new Color(color);
    }
    this.ui?.syncState({ background: color });
  }

  setEDL(enabled: boolean, radius = 1.4, strength = 0.4): void {
    this.currentEdlEnabled = enabled;
    this.currentEdlRadius = radius;
    this.currentEdlStrength = strength;
    if (this.potreeRenderer) {
      this.potreeRenderer.setEDL({
        enabled,
        radius,
        strength,
        opacity: 1.0,
      });
    }
    this.ui?.syncState({
      edlEnabled: enabled,
      edlRadius: radius,
      edlStrength: strength,
    });
  }

  setControlsVisible(visible: boolean): void {
    this.ui?.setVisible(visible);
  }

  // ---------------------------------------------------------------------------
  // Annotations
  // ---------------------------------------------------------------------------

  addAnnotation(annotation: AnnotationConfig): void {
    this.annotations.set(annotation.id, annotation);
    this.ui?.syncAnnotations(Array.from(this.annotations.values()));
  }

  removeAnnotation(id: string): void {
    this.annotations.delete(id);
    this.ui?.syncAnnotations(Array.from(this.annotations.values()));
  }

  clearAnnotations(): void {
    this.annotations.clear();
    this.ui?.syncAnnotations([]);
  }

  private handleAnnotationClick(ann: AnnotationConfig): void {
    if (!this.camera || !this.controls) return;
    this.cameraCommandVersion++;
    const target = ann.cameraTarget
      ? new Vector3(...ann.cameraTarget)
      : new Vector3(...ann.position);
    let endPos: Vector3;
    if (ann.cameraPosition) {
      endPos = new Vector3(...ann.cameraPosition);
    } else {
      const offset = this.camera.position.clone().sub(this.controls.target);
      const desiredDist = Math.min(offset.length(), Math.max(this.lastSceneRadius * 0.6, 2));
      if (offset.lengthSq() === 0) {
        offset.copy(CAMERA_PRESET_DIRECTIONS.isometric);
      }
      offset.setLength(desiredDist);
      endPos = target.clone().add(offset);
    }
    this.cameraAnimation = {
      startPos: this.camera.position.clone(),
      endPos,
      startTarget: this.controls.target.clone(),
      endTarget: target,
      startTime: performance.now(),
      duration: 450,
    };
    this.sendEvent('annotation_click', ann);
  }

  // ---------------------------------------------------------------------------
  // Clip Boxes
  // ---------------------------------------------------------------------------

  addClipBox(box: ClipBoxConfig): void {
    const idx = this.clipBoxes.findIndex((b) => b.id === box.id);
    if (idx >= 0) {
      this.clipBoxes[idx] = box;
    } else {
      this.clipBoxes.push(box);
    }
    if (this.clipMode === 'disabled') {
      this.clipMode = 'clip_outside';
    }
    this.applyClipBoxesToAll();
    this.rebuildClipBoxHelpers();
  }

  setClipMode(mode: ClipModeName): void {
    if (!Object.prototype.hasOwnProperty.call(CLIP_MODE_MAP, mode)) return;
    this.clipMode = mode;
    this.applyClipBoxesToAll();
    this.rebuildClipBoxHelpers();
  }

  clearClipBoxes(): void {
    this.clipBoxes = [];
    this.clipMode = 'disabled';
    this.applyClipBoxesToAll();
    this.rebuildClipBoxHelpers();
  }

  private applyClipBoxesToCloud(pco: PointCloudOctree): void {
    const mappedMode = CLIP_MODE_MAP[this.clipMode] ?? ClipMode.DISABLED;
    pco.material.clipMode = mappedMode;
    const boxes = this.clipBoxes.map((cfg) =>
      createClipBox(
        new Vector3(cfg.size[0], cfg.size[1], cfg.size[2]),
        new Vector3(cfg.center[0], cfg.center[1], cfg.center[2]),
        cfg.mode
      )
    );
    pco.material.setClipBoxes(boxes);
  }

  private applyClipBoxesToAll(): void {
    for (const pco of this.pointCloudList) {
      this.applyClipBoxesToCloud(pco);
    }
  }

  private rebuildClipBoxHelpers(): void {
    if (!this.clipHelperGroup) return;
    while (this.clipHelperGroup.children.length > 0) {
      const child = this.clipHelperGroup.children[0] as LineSegments;
      this.clipHelperGroup.remove(child);
      child.geometry?.dispose();
      if (child.material && !Array.isArray(child.material)) {
        child.material.dispose();
      }
    }

    if (this.clipMode === 'disabled' || this.clipBoxes.length === 0) return;

    for (const cfg of this.clipBoxes) {
      const geom = new BoxGeometry(cfg.size[0], cfg.size[1], cfg.size[2]);
      const edges = new EdgesGeometry(geom);
      geom.dispose();
      const mat = new LineBasicMaterial({
        color: cfg.mode === 'exclude' ? 0xf87171 : 0x38bdf8,
        transparent: true,
        opacity: 0.75,
      });
      const wire = new LineSegments(edges, mat);
      wire.position.set(cfg.center[0], cfg.center[1], cfg.center[2]);
      // Layer 0 so EDLPass renders helpers cleanly with non-pointcloud pass
      wire.layers.set(0);
      this.clipHelperGroup.add(wire);
    }
  }

  // ---------------------------------------------------------------------------
  // Point Picking & Diagnostics
  // ---------------------------------------------------------------------------

  private pickPointAtClient(clientX: number, clientY: number): void {
    if (!this.canvas || !this.camera || !this.renderer) return;
    const visibleClouds = this.pointCloudList.filter((p) => p.visible);
    if (visibleClouds.length === 0) return;

    const rect = this.canvas.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) return;

    const ndcX = ((clientX - rect.left) / rect.width) * 2 - 1;
    const ndcY = -((clientY - rect.top) / rect.height) * 2 + 1;
    const raycaster = new Raycaster();
    raycaster.setFromCamera(new Vector2(ndcX, ndcY), this.camera);

    try {
      const hit = Potree.pick(visibleClouds, this.renderer, this.camera, raycaster.ray, {
        pickWindowSize: 17,
      });
      if (hit && hit.position) {
        const info: PickedPointInfo = {
          position: [hit.position.x, hit.position.y, hit.position.z],
          pointCloud: hit.pointCloud?.name || '',
        };
        this.ui?.updatePickedPoint(info);
        if (typeof this.model.set === 'function') {
          this.model.set('clicked', info);
          this.model.save_changes?.();
        }
        this.sendEvent('click', info);
      }
    } catch {
      // Picking can fail on unsupported WebGL drivers; ignore gracefully
    }
  }

  getStats(): PotreeStats {
    let visiblePoints = 0;
    for (const pco of this.pointCloudList) {
      if (!pco.visible) continue;
      if (Array.isArray(pco.visibleNodes) && pco.visibleNodes.length > 0) {
        for (const node of pco.visibleNodes) {
          const n = node as unknown as {
            sceneNode?: { geometry?: unknown };
            geometryNode?: { numPoints?: number };
            numPoints?: number;
          };
          if (n.sceneNode?.geometry) {
            visiblePoints += n.geometryNode?.numPoints ?? n.numPoints ?? 0;
          }
        }
      } else if (typeof pco.numVisiblePoints === 'number') {
        visiblePoints += pco.numVisiblePoints;
      }
    }
    return {
      visiblePoints,
      loadedClouds: this.pointClouds.size,
      totalClouds: this.pointCloudSources.size,
    };
  }

  private syncCloudListUI(): void {
    const clouds = Array.from(this.pointCloudSources.entries()).map(([name, src]) => ({
      name,
      visible: src.visible,
      loaded: this.pointClouds.has(name),
    }));
    this.ui?.syncState({ clouds });
  }

  private syncUIWithCloudMaterial(material: PointCloudMaterialConfig): void {
    const patch: Partial<Parameters<PotreeUI['syncState']>[0]> = {};
    if (typeof material.size === 'number') patch.pointSize = material.size;
    if (material.pointSizeType) patch.pointSizeType = material.pointSizeType;
    if (material.shape) patch.shape = material.shape;
    if (material.pointColorType) patch.pointColorType = material.pointColorType;
    else if (material.color) patch.pointColorType = 'color';
    if (material.color) patch.color = material.color;
    if (material.gradient) patch.gradient = material.gradient;
    this.ui?.syncState(patch);
  }

  // ---------------------------------------------------------------------------
  // Cleanup
  // ---------------------------------------------------------------------------

  destroy(): void {
    this.disposed = true;
    cancelAnimationFrame(this.animationId);

    this.model.off('change:_js_calls', this.onJsCallsChange);
    this.model.off('msg:custom', this.onCustomMessage);
    this.model.off('change:point_budget', this.onTraitBudgetChange);
    this.model.off('change:point_size', this.onTraitSizeChange);
    this.model.off('change:fov', this.onTraitFovChange);
    this.model.off('change:background', this.onTraitBackgroundChange);
    this.model.off('change:show_controls', this.onTraitControlsChange);

    if (this.canvas) {
      this.canvas.removeEventListener('pointerdown', this.onPointerDown);
      this.canvas.removeEventListener('pointerup', this.onPointerUp);
    }

    if (this.controls) {
      this.controls.removeEventListener('start', this.onControlsStart);
      this.controls.removeEventListener('end', this.onControlsEnd);
      this.controls.dispose();
      this.controls = null;
    }

    if (this.resizeObserver) {
      this.resizeObserver.disconnect();
      this.resizeObserver = null;
    }

    for (const rm of this.requestManagers.values()) {
      rm.dispose();
    }
    this.requestManagers.clear();
    this.loadingPromises.clear();

    for (const pco of this.pointClouds.values()) {
      pco.dispose();
    }
    this.pointClouds.clear();
    this.pointCloudSources.clear();
    this.pointCloudList = [];

    this.annotations.clear();
    this.clipBoxes = [];
    this.rebuildClipBoxHelpers();
    this.clipHelperGroup = null;

    this.potreeRenderer?.dispose();
    this.potreeRenderer = null;

    this.ui?.dispose();
    this.ui = null;

    this.renderer?.dispose();
    this.renderer = null;

    this.scene = null;
    this.camera = null;
    this.potree = null;

    if (this.container && this.container.parentNode) {
      this.container.parentNode.removeChild(this.container);
    }
    this.container = null;
    this.canvas = null;
  }
}
